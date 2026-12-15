# -*- coding: utf-8 -*-
"""
VibeDoc Remote-SSH 轻量远端代理与隧道引擎 (Zero-Dependency Remote-SSH Engine · Plan A)

架构特点（对齐 VS Code Remote-SSH，同时保持 VibeDoc 极致轻量与零第三方依赖）：
1. 复用本机系统 OpenSSH (`ssh` / `ssh-keyscan` / `ssh-keygen`)、密钥与 `~/.ssh/config`（不落盘存明文密码）
2. 将精简 VibeDoc Python 后端（`app.py` + `VERSION` + `core/*.py`，约 100 KB）按版本号与内容指纹同步到远端 `~/.vibedoc-server/`
3. 远端以 `--remote-agent` 模式绑定 `127.0.0.1:<随机端口>`，通过 stdin 传入 256-bit 会话令牌并监听 stdin EOF 自动退出（零孤儿进程）
4. 本地通过 SSH 加密端口转发 (`-L`) 与远端通信，并支持动态添加多条 Web 预览端口转发、远端目录浏览、主机指纹核验与服务重载命令
"""

from __future__ import annotations

import atexit
import glob
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from core.platform_utils import get_app_version, get_user_data_dir, is_safe_external_url

SSH_CONNECT_TIMEOUT_SEC = 12
AGENT_BOOT_TIMEOUT_SEC = 20
TUNNEL_READY_TIMEOUT_SEC = 12
PROXY_TIMEOUT_SEC = 45
REMOTE_CMD_DEFAULT_TIMEOUT_SEC = 25
REMOTE_CMD_MAX_TIMEOUT_SEC = 120
MAX_PORT_FORWARDS = 8
MAX_PROFILES = 40

# 仅允许安全主机名/别名/IP/IPv6 字面量；拒绝前导 '-' 与任何控制/空白/shell 元字符以防参数注入
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@\[\]-]{0,252}$")
_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")

# 常见的 Ubuntu/Linux 在线网页快捷目录候选（仅返回远端真实存在的目录）
COMMON_REMOTE_WEB_DIRS = (
    "/var/www/html",
    "/var/www",
    "/etc/nginx/sites-available",
    "/etc/nginx/conf.d",
    "/srv/www",
    "/srv",
    "/opt",
)

# 面向在线网页运维的内置只读校验 / 轻量重载命令预设（始终由用户显式点击触发）
REMOTE_QUICK_COMMANDS: List[Dict[str, str]] = [
    {
        "id": "nginx_test",
        "label_zh": "校验 Nginx 配置 (nginx -t)",
        "label_en": "Test Nginx config (nginx -t)",
        "command": "nginx -t 2>&1 || sudo -n nginx -t 2>&1",
        "kind": "check",
    },
    {
        "id": "nginx_reload",
        "label_zh": "平滑重载 Nginx",
        "label_en": "Reload Nginx (graceful)",
        "command": "sudo -n nginx -t && sudo -n systemctl reload nginx",
        "kind": "reload",
    },
    {
        "id": "caddy_reload",
        "label_zh": "平滑重载 Caddy",
        "label_en": "Reload Caddy",
        "command": "sudo -n systemctl reload caddy",
        "kind": "reload",
    },
    {
        "id": "apache_reload",
        "label_zh": "平滑重载 Apache2",
        "label_en": "Reload Apache2",
        "command": "sudo -n apache2ctl configtest && sudo -n systemctl reload apache2",
        "kind": "reload",
    },
    {
        "id": "git_status",
        "label_zh": "查看 Git 状态",
        "label_en": "Git status",
        "command": "git status -sb",
        "kind": "check",
    },
    {
        "id": "ports_listen",
        "label_zh": "查看监听 Web 端口",
        "label_en": "Inspect listening ports",
        "command": "ss -tlnp 2>/dev/null | head -n 30 || netstat -tln 2>/dev/null | head -n 30",
        "kind": "check",
    },
]


class RemoteSSHError(ValueError):
    """结构化 Remote-SSH 错误，携带错误码与 HTTP 状态码。"""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}

    def to_payload(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.code,
            "error": self.message,
            "details": self.details,
        }


def _subprocess_kwargs() -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def find_ssh_binary(name: str = "ssh") -> Optional[str]:
    """跨平台查找 OpenSSH 工具（macOS / Linux / Windows 内置 System32\\OpenSSH）。"""
    found = shutil.which(name)
    if found:
        return found
    if sys.platform == "win32":
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        exe_name = name if name.lower().endswith(".exe") else f"{name}.exe"
        for cand in (
            os.path.join(sys_root, "System32", "OpenSSH", exe_name),
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Git", "usr", "bin", exe_name),
        ):
            if os.path.isfile(cand):
                return cand
    else:
        for cand in (f"/usr/bin/{name}", f"/usr/local/bin/{name}", f"/opt/homebrew/bin/{name}"):
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    return None


def pick_free_local_port(preferred: int = 0) -> int:
    """在 127.0.0.1 上挑选一个可用本地回环端口。"""
    if preferred and 1024 <= preferred <= 65535:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", preferred))
                return int(s.getsockname()[1])
            except OSError:
                pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def validate_host(host: str) -> str:
    clean = str(host or "").strip()
    if not clean:
        raise RemoteSSHError("invalid_host", "请输入服务器主机名、IP 或 ~/.ssh/config 别名 / Host is required", 400)
    if clean.startswith("-") or not _HOST_RE.match(clean):
        raise RemoteSSHError(
            "invalid_host",
            f"非法主机名格式: {clean}（不能以 - 开头或包含空格/特殊字符）",
            400,
        )
    return clean


def validate_user(user: str) -> str:
    clean = str(user or "").strip()
    if not clean:
        return ""
    if clean.startswith("-") or not _USER_RE.match(clean):
        raise RemoteSSHError("invalid_user", f"非法用户名格式: {clean}", 400)
    return clean


def validate_port(port: Any, default: int = 0) -> int:
    if port is None or port == "":
        return default
    if isinstance(port, bool):
        raise RemoteSSHError("invalid_port", "端口号必须为整数 / Port must be an integer", 400)
    try:
        val = int(str(port).strip())
    except (ValueError, TypeError):
        raise RemoteSSHError("invalid_port", "端口号必须为整数 / Port must be an integer", 400)
    if val < 1 or val > 65535:
        raise RemoteSSHError("invalid_port", "端口号必须在 1–65535 之间 / Port must be between 1 and 65535", 400)
    return val


def validate_identity_file(identity_file: str) -> str:
    clean = str(identity_file or "").strip()
    if not clean:
        return ""
    if clean.startswith("-") or any(ord(ch) < 0x20 or ch == "\x7f" for ch in clean):
        raise RemoteSSHError("invalid_identity_file", "无效的私钥路径 / Invalid identity file path", 400)
    return clean


def validate_remote_path(remote_path: str, default: str = "~") -> str:
    clean = str(remote_path or "").strip()
    if not clean:
        return default
    if "\x00" in clean or "\n" in clean or "\r" in clean:
        raise RemoteSSHError("invalid_remote_path", "远端目录路径包含非法控制字符", 400)
    return clean


def validate_preview_url(preview_url: str) -> str:
    clean = str(preview_url or "").strip()
    if not clean:
        return ""
    if not is_safe_external_url(clean) or clean.lower().startswith("mailto:"):
        raise RemoteSSHError(
            "invalid_preview_url",
            "预览 URL 必须以 http:// 或 https:// 开头 / Preview URL must start with http:// or https://",
            400,
        )
    return clean


def _split_ssh_config_tokens(line: str) -> Tuple[str, str]:
    """解析 SSH config 单行 `Key Value` 或 `Key=Value`（忽略行尾注释）。"""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return "", ""
    # 去掉不在引号内的注释
    out_chars: List[str] = []
    in_quote = False
    for ch in stripped:
        if ch == '"':
            in_quote = not in_quote
            out_chars.append(ch)
        elif ch == "#" and not in_quote:
            break
        else:
            out_chars.append(ch)
    cleaned = "".join(out_chars).strip()
    if not cleaned:
        return "", ""
    m = re.match(r"^([A-Za-z][A-Za-z0-9]*)\s*(?:=\s*|\s+)(.*)$", cleaned)
    if not m:
        return "", ""
    key = m.group(1).strip().lower()
    val = m.group(2).strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        val = val[1:-1]
    return key, val


def parse_ssh_config(config_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """
    解析本机 `~/.ssh/config`（支持 `Include` 指令与 `Host *` 默认项继承），
    返回可直接展示和一键连接的主机别名清单（与 VS Code Remote-SSH 共用配置）。
    """
    root_cfg = config_path if config_path is not None else (Path.home() / ".ssh" / "config")
    ssh_dir = root_cfg.parent
    visited: set = set()
    blocks: List[Tuple[List[str], Dict[str, str], str]] = []

    def _read_file(path: Path, depth: int = 0) -> None:
        if depth > 4:
            return
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in visited or not resolved.is_file():
            return
        visited.add(resolved)
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return

        current_patterns: List[str] = []
        current_opts: Dict[str, str] = {}

        def _flush() -> None:
            if current_patterns:
                blocks.append((list(current_patterns), dict(current_opts), str(resolved)))

        for raw_line in text.splitlines():
            key, val = _split_ssh_config_tokens(raw_line)
            if not key:
                continue
            if key == "include":
                _flush()
                current_patterns = []
                current_opts = {}
                for pat in shlex.split(val):
                    pat_expanded = os.path.expanduser(pat)
                    if not os.path.isabs(pat_expanded):
                        pat_expanded = str(ssh_dir / pat_expanded)
                    for matched in sorted(glob.glob(pat_expanded)):
                        _read_file(Path(matched), depth + 1)
                continue
            if key == "host":
                _flush()
                current_patterns = [p for p in re.split(r"\s+", val.strip()) if p]
                current_opts = {}
                continue
            if key == "match":
                _flush()
                current_patterns = []
                current_opts = {}
                continue
            if current_patterns and key not in current_opts:
                current_opts[key] = val

        _flush()

    _read_file(root_cfg)

    # 提取 `Host *` 全局默认值
    wildcard_defaults: Dict[str, str] = {}
    for patterns, opts, _src in blocks:
        if "*" in patterns:
            for k, v in opts.items():
                wildcard_defaults.setdefault(k, v)

    # 聚合具体主机别名（排除含通配符 * / ? 或否定 ! 的模式）
    hosts_by_alias: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for patterns, opts, src in blocks:
        for pat in patterns:
            if any(ch in pat for ch in ("*", "?", "!")):
                continue
            if pat not in hosts_by_alias:
                hosts_by_alias[pat] = {
                    "alias": pat,
                    "hostname": "",
                    "user": "",
                    "port": 0,
                    "identity_file": "",
                    "proxy_jump": "",
                    "source": src,
                }
                order.append(pat)
            entry = hosts_by_alias[pat]
            if not entry["hostname"] and opts.get("hostname"):
                entry["hostname"] = opts["hostname"]
            if not entry["user"] and opts.get("user"):
                entry["user"] = opts["user"]
            if not entry["port"] and opts.get("port"):
                try:
                    p_val = int(opts["port"])
                    if 1 <= p_val <= 65535:
                        entry["port"] = p_val
                except ValueError:
                    pass
            if not entry["identity_file"] and opts.get("identityfile"):
                entry["identity_file"] = opts["identityfile"]
            if not entry["proxy_jump"] and opts.get("proxyjump"):
                entry["proxy_jump"] = opts["proxyjump"]

    result: List[Dict[str, Any]] = []
    for alias in order:
        entry = hosts_by_alias[alias]
        if not entry["user"] and wildcard_defaults.get("user"):
            entry["user"] = wildcard_defaults["user"]
        if not entry["port"] and wildcard_defaults.get("port"):
            try:
                p_val = int(wildcard_defaults["port"])
                if 1 <= p_val <= 65535:
                    entry["port"] = p_val
            except ValueError:
                pass
        if not entry["identity_file"] and wildcard_defaults.get("identityfile"):
            entry["identity_file"] = wildcard_defaults["identityfile"]
        if not entry["proxy_jump"] and wildcard_defaults.get("proxyjump"):
            entry["proxy_jump"] = wildcard_defaults["proxyjump"]
        if not entry["hostname"]:
            entry["hostname"] = alias
        result.append(entry)

    return result


def build_agent_tarball(app_root: Path) -> Tuple[bytes, str, List[str]]:
    """
    将精简 VibeDoc 远端代理源码（仅 `app.py` + `VERSION` + `core/*.py`）打成确定性内存 `.tar.gz`。
    返回 `(tar_gz_bytes, short_sha256_digest, included_rel_paths)`，体积通常仅 ~100 KB。
    """
    root = app_root.resolve()
    rel_files: List[str] = []
    for name in ("app.py", "VERSION"):
        if (root / name).is_file():
            rel_files.append(name)
    core_dir = root / "core"
    if core_dir.is_dir():
        for py in sorted(core_dir.glob("*.py")):
            if py.is_file():
                rel_files.append(f"core/{py.name}")

    rel_files = sorted(set(rel_files))
    if "app.py" not in rel_files:
        raise RemoteSSHError("missing_agent_files", "未找到 VibeDoc 后端入口 app.py，无法构建远端代理包", 500)

    hasher = hashlib.sha256()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for rel in rel_files:
            full = root / rel
            data = full.read_bytes()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\x00")
            hasher.update(data)
            hasher.update(b"\x00")
            info = tarfile.TarInfo(name=rel)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))

    digest = hasher.hexdigest()[:12]
    return buf.getvalue(), digest, rel_files


def _build_ssh_base_args(
    ssh_bin: str,
    host: str,
    user: str = "",
    port: int = 0,
    identity_file: str = "",
    strict_host_key: str = "yes",
    connect_timeout: int = SSH_CONNECT_TIMEOUT_SEC,
) -> List[str]:
    clean_host = validate_host(host)
    clean_user = validate_user(user)
    clean_port = validate_port(port, default=0) if port else 0
    clean_id = validate_identity_file(identity_file)

    args = [
        ssh_bin,
        "-o", "BatchMode=yes",
        "-o", f"ConnectTimeout={max(3, min(30, int(connect_timeout)))}",
        "-o", f"StrictHostKeyChecking={strict_host_key}",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
    ]
    if clean_port:
        args.extend(["-p", str(clean_port)])
    if clean_id:
        args.extend(["-i", os.path.expanduser(clean_id)])
    target = f"{clean_user}@{clean_host}" if clean_user else clean_host
    args.extend(["--", target])
    return args


def _resolve_effective_ssh_target(
    ssh_bin: str, host: str, user: str = "", port: int = 0
) -> Tuple[str, int, str]:
    """利用 `ssh -G` 解析 `~/.ssh/config` 生效后的真实 hostname、port 和 user（不发起网络连接）。"""
    clean_host = validate_host(host)
    clean_user = validate_user(user)
    clean_port = validate_port(port, default=0) if port else 0
    cmd = [ssh_bin, "-G"]
    if clean_port:
        cmd.extend(["-p", str(clean_port)])
    target = f"{clean_user}@{clean_host}" if clean_user else clean_host
    cmd.extend(["--", target])
    eff_host = clean_host
    eff_port = clean_port or 22
    eff_user = clean_user
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            **_subprocess_kwargs(),
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) != 2:
                    continue
                k, v = parts[0].lower(), parts[1].strip()
                if k == "hostname" and v:
                    eff_host = v
                elif k == "port" and v.isdigit() and not clean_port:
                    eff_port = int(v)
                elif k == "user" and v and not clean_user:
                    eff_user = v
    except Exception:
        pass
    return eff_host, eff_port, eff_user


def scan_host_key_fingerprints(
    host: str,
    port: int = 0,
    user: str = "",
) -> Dict[str, Any]:
    """获取远端主机公钥与 SHA-256 指纹，供用户在信任前人工核对。"""
    ssh_bin = find_ssh_binary("ssh")
    keyscan_bin = find_ssh_binary("ssh-keyscan")
    keygen_bin = find_ssh_binary("ssh-keygen")
    if not ssh_bin or not keyscan_bin:
        return {"ok": False, "fingerprints": [], "raw_entries": [], "error": "缺少 ssh-keyscan 工具"}

    eff_host, eff_port, _ = _resolve_effective_ssh_target(ssh_bin, host, user=user, port=port)
    try:
        scan = subprocess.run(
            [keyscan_bin, "-T", "6", "-p", str(eff_port), eff_host],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **_subprocess_kwargs(),
        )
    except Exception as err:
        return {"ok": False, "fingerprints": [], "raw_entries": [], "error": str(err)}

    raw_entries = [
        ln.strip()
        for ln in (scan.stdout or "").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not raw_entries:
        return {
            "ok": False,
            "hostname": eff_host,
            "port": eff_port,
            "fingerprints": [],
            "raw_entries": [],
            "error": (scan.stderr or "无法获取主机公钥指纹").strip(),
        }

    fingerprints: List[str] = []
    if keygen_bin:
        try:
            fp_proc = subprocess.run(
                [keygen_bin, "-lf", "-"],
                input="\n".join(raw_entries) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                **_subprocess_kwargs(),
            )
            if fp_proc.returncode == 0:
                fingerprints = [ln.strip() for ln in fp_proc.stdout.splitlines() if ln.strip()]
        except Exception:
            pass

    if not fingerprints:
        for entry in raw_entries:
            parts = entry.split()
            if len(parts) >= 3:
                fingerprints.append(f"{parts[1]} {parts[2][:24]}…")

    return {
        "ok": True,
        "hostname": eff_host,
        "port": eff_port,
        "fingerprints": fingerprints,
        "raw_entries": raw_entries,
    }


def trust_host_key(
    host: str,
    port: int = 0,
    user: str = "",
    known_hosts_path: Optional[Path] = None,
    raw_entries: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """在用户显式确认指纹后，将主机公钥安全写入 `~/.ssh/known_hosts`（绝不覆盖冲突指纹）。"""
    entries = raw_entries
    meta: Dict[str, Any] = {}
    if not entries:
        scanned = scan_host_key_fingerprints(host, port=port, user=user)
        if not scanned.get("ok"):
            raise RemoteSSHError(
                "host_key_scan_failed",
                scanned.get("error") or "无法获取服务器主机公钥",
                502,
            )
        entries = scanned["raw_entries"]
        meta = scanned

    valid_lines: List[str] = []
    for ln in entries:
        clean = str(ln or "").strip()
        if not clean or "\n" in clean or "\r" in clean or clean.startswith("#"):
            continue
        parts = clean.split()
        if len(parts) >= 3 and parts[1].startswith(("ssh-", "ecdsa-", "sk-")):
            valid_lines.append(" ".join(parts[:3]))

    if not valid_lines:
        raise RemoteSSHError("invalid_host_key_entry", "未检测到有效的 SSH 公钥记录", 400)

    kh_path = known_hosts_path if known_hosts_path is not None else (Path.home() / ".ssh" / "known_hosts")
    kh_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        try:
            os.chmod(kh_path.parent, 0o700)
        except OSError:
            pass

    existing_lines: List[str] = []
    if kh_path.is_file():
        existing_lines = kh_path.read_text(encoding="utf-8", errors="replace").splitlines()
    existing_set = {ln.strip() for ln in existing_lines if ln.strip()}

    added = 0
    with kh_path.open("a", encoding="utf-8") as fh:
        if existing_lines and not kh_path.read_text(encoding="utf-8", errors="replace").endswith("\n"):
            fh.write("\n")
        for line in valid_lines:
            if line not in existing_set:
                fh.write(line + "\n")
                existing_set.add(line)
                added += 1

    if sys.platform != "win32":
        try:
            os.chmod(kh_path, 0o600)
        except OSError:
            pass

    return {
        "ok": True,
        "added_count": added,
        "known_hosts": str(kh_path),
        "fingerprints": meta.get("fingerprints", []),
    }


def _classify_ssh_failure(stderr: str, host: str, port: int = 0, user: str = "") -> RemoteSSHError:
    """将常见 OpenSSH 错误转为清晰可读的双语诊断与可操作错误码。"""
    low = (stderr or "").lower()
    clean_err = (stderr or "").strip()

    if "remote host identification has changed" in low or "offending" in low:
        return RemoteSSHError(
            "host_key_changed",
            "警告：服务器主机指纹与 ~/.ssh/known_hosts 不一致（服务器重装或存在中间人风险），已阻止连接。请先在终端核验后再手动更新 known_hosts。",
            409,
            {"stderr": clean_err[:1000]},
        )

    if "host key verification failed" in low or "are you sure you want to continue connecting" in low:
        scan = scan_host_key_fingerprints(host, port=port, user=user)
        return RemoteSSHError(
            "host_key_unknown",
            "首次连接该服务器，尚未信任其 SSH 主机指纹。请核对指纹后点击「信任主机指纹」。",
            428,
            {
                "host": host,
                "port": scan.get("port") or port or 22,
                "hostname": scan.get("hostname") or host,
                "fingerprints": scan.get("fingerprints", []),
                "raw_entries": scan.get("raw_entries", []),
                "stderr": clean_err[:600],
            },
        )

    if "permission denied" in low or "authentication failed" in low:
        return RemoteSSHError(
            "ssh_auth_failed",
            "SSH 密钥认证失败（VibeDoc 使用非交互 BatchMode，不保存明文密码）。请确认公钥已配置到远端 ~/.ssh/authorized_keys，或已在 ssh-agent 中加载密钥 / 指定私钥路径。",
            401,
            {"stderr": clean_err[:800]},
        )

    if "could not resolve hostname" in low or "name or service not known" in low:
        return RemoteSSHError(
            "ssh_dns_failed",
            f"无法解析主机名「{host}」，请检查 IP、域名或 ~/.ssh/config 别名。",
            502,
            {"stderr": clean_err[:600]},
        )

    if "connection refused" in low:
        return RemoteSSHError(
            "ssh_connection_refused",
            f"服务器拒绝了 SSH 连接（请检查 SSH 端口 {port or 22} 与 sshd 服务状态）。",
            502,
            {"stderr": clean_err[:600]},
        )

    if "timed out" in low or "operation timed out" in low:
        return RemoteSSHError(
            "ssh_timeout",
            f"连接服务器「{host}」超时，请检查网络、防火墙或跳板机配置。",
            504,
            {"stderr": clean_err[:600]},
        )

    return RemoteSSHError(
        "ssh_failed",
        clean_err[:500] or "SSH 连接失败",
        502,
        {"stderr": clean_err[:1000]},
    )


def _extract_last_json_line(stdout: str) -> Optional[Dict[str, Any]]:
    for line in reversed((stdout or "").splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return None


@dataclass
class PortForwardEntry:
    forward_id: str
    remote_port: int
    local_port: int
    remote_host: str = "127.0.0.1"
    label: str = ""
    proc: Optional[subprocess.Popen] = None
    created_at: float = field(default_factory=time.time)

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "forward_id": self.forward_id,
            "remote_port": self.remote_port,
            "local_port": self.local_port,
            "remote_host": self.remote_host,
            "label": self.label or f"Port {self.remote_port}",
            "local_url": f"http://127.0.0.1:{self.local_port}",
            "alive": self.is_alive(),
        }


@dataclass
class RemoteSession:
    session_id: str
    profile_id: str
    host: str
    user: str
    port: int
    identity_file: str
    remote_path: str
    resolved_remote_path: str
    remote_hostname: str
    remote_python: str
    remote_writable: bool
    agent_tag: str
    local_port: int
    remote_port: int
    token: str
    preview_url: str
    reload_cmd: str
    auto_refresh_preview: bool
    latency_ms: int
    connected_at: float
    agent_proc: Optional[subprocess.Popen] = None
    tunnel_proc: Optional[subprocess.Popen] = None
    forwards: Dict[str, PortForwardEntry] = field(default_factory=dict)
    disconnected_reason: str = ""

    def is_alive(self) -> bool:
        if self.agent_proc is not None and self.agent_proc.poll() is not None:
            return False
        if self.tunnel_proc is not None and self.tunnel_proc.poll() is not None:
            return False
        return True

    def display_target(self) -> str:
        base = f"{self.user}@{self.host}" if self.user else self.host
        if self.port and self.port != 22:
            return f"{base}:{self.port}"
        return base

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "connected": self.is_alive(),
            "session_id": self.session_id,
            "profile_id": self.profile_id,
            "host": self.host,
            "user": self.user,
            "port": self.port,
            "identity_file": self.identity_file,
            "display_target": self.display_target(),
            "remote_path": self.resolved_remote_path or self.remote_path,
            "remote_hostname": self.remote_hostname,
            "remote_python": self.remote_python,
            "writable": self.remote_writable,
            "agent_tag": self.agent_tag,
            "local_tunnel_port": self.local_port,
            "remote_agent_port": self.remote_port,
            "preview_url": self.preview_url,
            "reload_cmd": self.reload_cmd,
            "auto_refresh_preview": self.auto_refresh_preview,
            "latency_ms": self.latency_ms,
            "connected_at": int(self.connected_at),
            "forwards": [f.to_public_dict() for f in self.forwards.values()],
            "disconnected_reason": self.disconnected_reason,
        }


def _terminate_proc(proc: Optional[subprocess.Popen], close_stdin: bool = False) -> None:
    if proc is None:
        return
    if close_stdin and proc.stdin is not None:
        # 远端代理以 stdin EOF 为退出信号，留出一次 serve_forever 轮询和 SSH 回传时间。
        try:
            proc.stdin.close()
            proc.wait(timeout=1.2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    # 隧道直接终止。即便升级为强制终止，也要 wait 回收子进程。
    for stop in (proc.terminate, proc.kill):
        if proc.poll() is not None:
            break
        try:
            stop()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.2)
            break
        except (OSError, subprocess.TimeoutExpired):
            pass
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def list_local_directories(raw_path: str = "~") -> Dict[str, Any]:
    """
    列出目录的子目录与常用 Web 目录（供远端代理 `/api/fs/list_dirs` 调用）。
    """
    clean = str(raw_path or "~").strip() or "~"
    target = Path(os.path.expanduser(clean))
    if not target.is_absolute():
        target = Path.home() / target
    try:
        resolved = target.resolve()
    except OSError as err:
        return {"ok": False, "error_code": "invalid_path", "error": str(err)}
    if not resolved.exists() or not resolved.is_dir():
        return {"ok": False, "error_code": "dir_not_found", "error": f"目录不存在: {clean}"}

    dirs: List[Dict[str, Any]] = []
    try:
        for entry in sorted(resolved.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith(".") and entry.name not in (".config",):
                continue
            try:
                if entry.is_dir():
                    dirs.append({
                        "name": entry.name,
                        "path": str(entry),
                        "writable": os.access(entry, os.W_OK),
                    })
            except OSError:
                continue
            if len(dirs) >= 120:
                break
    except PermissionError:
        return {"ok": False, "error_code": "permission_denied", "error": f"无权访问目录: {resolved}"}

    common_web: List[Dict[str, Any]] = []
    for cand in COMMON_REMOTE_WEB_DIRS:
        p = Path(cand)
        if p.is_dir():
            common_web.append({
                "path": str(p),
                "writable": os.access(p, os.W_OK),
            })
    home = Path.home().resolve()
    common_web.append({"path": str(home), "writable": os.access(home, os.W_OK)})

    parent_str = str(resolved.parent) if resolved.parent != resolved else ""
    return {
        "ok": True,
        "path": str(resolved),
        "parent": parent_str,
        "writable": os.access(resolved, os.W_OK),
        "dirs": dirs,
        "common_web_dirs": common_web,
    }


class RemoteSSHManager:
    """进程级 Remote-SSH 连接、隧道转发与透明反代管理器（线程安全）。"""

    def __init__(self, app_root: Path) -> None:
        self._app_root = app_root.resolve()
        self._lock = threading.RLock()
        self._session: Optional[RemoteSession] = None
        self._last_error: str = ""
        self._connecting: bool = False
        self._connect_stage: str = ""
        atexit.register(self.shutdown)

    def _profiles_file(self) -> Path:
        data_dir = get_user_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / "remote_ssh_profiles.json"

    def load_profiles(self) -> List[Dict[str, Any]]:
        try:
            pf = self._profiles_file()
            if not pf.is_file():
                return []
            raw = json.loads(pf.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("profiles"), list):
                return [p for p in raw["profiles"] if isinstance(p, dict)]
        except Exception:
            pass
        return []

    def _write_profiles(self, profiles: List[Dict[str, Any]]) -> None:
        pf = self._profiles_file()
        pf.parent.mkdir(parents=True, exist_ok=True)
        tmp = pf.with_suffix(".json.tmp")
        payload = {"schema": 1, "profiles": profiles[:MAX_PROFILES]}
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, pf)

    def save_profile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        host = validate_host(data.get("host", ""))
        user = validate_user(data.get("user", ""))
        port = validate_port(data.get("port"), default=0) if data.get("port") not in (None, "", 0, "0") else 0
        identity_file = validate_identity_file(data.get("identity_file", ""))
        remote_path = validate_remote_path(data.get("remote_path", "~"), default="~")
        preview_url = validate_preview_url(data.get("preview_url", ""))
        reload_cmd = str(data.get("reload_cmd", "") or "").strip()[:500]
        auto_refresh = bool(data.get("auto_refresh_preview", True))
        name = str(data.get("name", "") or "").strip()[:80] or (f"{user}@{host}" if user else host)

        raw_fwds = data.get("port_forwards")
        port_forwards: List[Dict[str, Any]] = []
        if isinstance(raw_fwds, list):
            for item in raw_fwds[:MAX_PORT_FORWARDS]:
                if not isinstance(item, dict):
                    continue
                try:
                    rp = validate_port(item.get("remote_port"))
                except RemoteSSHError:
                    continue
                lp_raw = item.get("local_port", 0)
                lp = validate_port(lp_raw, default=0) if lp_raw not in (None, "", 0, "0") else 0
                port_forwards.append({
                    "remote_port": rp,
                    "local_port": lp,
                    "label": str(item.get("label", "") or "").strip()[:48] or f"Port {rp}",
                })

        with self._lock:
            profiles = self.load_profiles()
            pid = str(data.get("id", "") or "").strip()
            now = int(time.time())
            existing = next((p for p in profiles if p.get("id") == pid), None) if pid else None
            if existing is None:
                pid = uuid.uuid4().hex[:10]
                rec = {
                    "id": pid,
                    "name": name,
                    "host": host,
                    "user": user,
                    "port": port,
                    "identity_file": identity_file,
                    "remote_path": remote_path,
                    "preview_url": preview_url,
                    "reload_cmd": reload_cmd,
                    "auto_refresh_preview": auto_refresh,
                    "port_forwards": port_forwards,
                    "created_at": now,
                    "updated_at": now,
                    "last_connected_at": int(data.get("last_connected_at") or 0),
                }
                profiles.insert(0, rec)
            else:
                existing.update({
                    "name": name,
                    "host": host,
                    "user": user,
                    "port": port,
                    "identity_file": identity_file,
                    "remote_path": remote_path,
                    "preview_url": preview_url,
                    "reload_cmd": reload_cmd,
                    "auto_refresh_preview": auto_refresh,
                    "port_forwards": port_forwards,
                    "updated_at": now,
                })
                if data.get("last_connected_at"):
                    existing["last_connected_at"] = int(data["last_connected_at"])
                rec = existing
            self._write_profiles(profiles)
            return {"ok": True, "profile": rec, "profiles": profiles}

    def delete_profile(self, profile_id: str) -> Dict[str, Any]:
        pid = str(profile_id or "").strip()
        if not pid:
            raise RemoteSSHError("missing_profile_id", "缺少配置 ID", 400)
        with self._lock:
            profiles = self.load_profiles()
            next_profiles = [p for p in profiles if p.get("id") != pid]
            self._write_profiles(next_profiles)
            return {"ok": True, "deleted": len(next_profiles) != len(profiles), "profiles": next_profiles}

    def _touch_profile_connected(self, profile_id: str, resolved_path: str) -> None:
        if not profile_id:
            return
        try:
            profiles = self.load_profiles()
            changed = False
            for p in profiles:
                if p.get("id") == profile_id:
                    p["last_connected_at"] = int(time.time())
                    if resolved_path:
                        p["remote_path"] = resolved_path
                    changed = True
                    break
            if changed:
                self._write_profiles(profiles)
        except Exception:
            pass

    def is_connected(self) -> bool:
        with self._lock:
            if self._session is None:
                return False
            if not self._session.is_alive():
                self._session.disconnected_reason = "SSH 隧道或远端代理连接已中断"
                self._cleanup_session_locked()
                return False
            return True

    def get_active_session_public(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if self._session is None:
                return None
            if not self._session.is_alive():
                self._session.disconnected_reason = "SSH 隧道或远端代理连接已中断"
                self._cleanup_session_locked()
                return None
            return self._session.to_public_dict()

    def get_status(self) -> Dict[str, Any]:
        ssh_bin = find_ssh_binary("ssh")
        with self._lock:
            sess = self.get_active_session_public()
            return {
                "ok": True,
                "ssh_available": bool(ssh_bin),
                "ssh_binary": ssh_bin or "",
                "connected": bool(sess and sess.get("connected")),
                "connecting": self._connecting,
                "connect_stage": self._connect_stage,
                "session": sess,
                "last_error": self._last_error,
                "profiles": self.load_profiles(),
                "ssh_config_hosts": parse_ssh_config(),
                "quick_commands": REMOTE_QUICK_COMMANDS,
            }

    def get_hosts_inventory(self) -> Dict[str, Any]:
        ssh_bin = find_ssh_binary("ssh")
        return {
            "ok": True,
            "ssh_available": bool(ssh_bin),
            "ssh_binary": ssh_bin or "",
            "ssh_config_hosts": parse_ssh_config(),
            "profiles": self.load_profiles(),
            "quick_commands": REMOTE_QUICK_COMMANDS,
        }

    def _probe_remote_environment(
        self,
        ssh_bin: str,
        host: str,
        user: str,
        port: int,
        identity_file: str,
        remote_path: str,
        agent_tag: str,
    ) -> Dict[str, Any]:
        """单次 SSH 往返探测远端 Python 版本、主机名、目录存在/可写性以及轻代理缓存状态。"""
        py_probe = (
            "import json, os, platform, socket, sys; "
            f"p = os.path.expanduser({remote_path!r}); "
            "rp = os.path.abspath(p); "
            f"agent = os.path.expanduser('~/.vibedoc-server/{agent_tag}/app.py'); "
            "print(json.dumps({"
            "'python': '.'.join(map(str, sys.version_info[:3])), "
            "'python_ok': sys.version_info >= (3, 9), "
            "'hostname': socket.gethostname(), "
            "'os': platform.platform(), "
            "'home': os.path.expanduser('~'), "
            "'resolved_path': rp, "
            "'path_exists': os.path.exists(rp), "
            "'path_is_dir': os.path.isdir(rp), "
            "'writable': os.access(rp, os.W_OK) if os.path.isdir(rp) else False, "
            "'agent_installed': os.path.isfile(agent)"
            "}))"
        )
        remote_shell = (
            "if ! command -v python3 >/dev/null 2>&1; then "
            "echo '__VIBEDOC_NO_PYTHON3__' >&2; exit 127; fi; "
            f"python3 -c {shlex.quote(py_probe)}"
        )
        cmd = _build_ssh_base_args(ssh_bin, host, user=user, port=port, identity_file=identity_file)
        cmd.append(remote_shell)

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=SSH_CONNECT_TIMEOUT_SEC + 8,
                **_subprocess_kwargs(),
            )
        except subprocess.TimeoutExpired:
            raise RemoteSSHError("ssh_timeout", f"探测远端环境超时（{host}）", 504)

        latency_ms = int((time.monotonic() - t0) * 1000)
        if proc.returncode != 0:
            if "__VIBEDOC_NO_PYTHON3__" in (proc.stderr or ""):
                raise RemoteSSHError(
                    "remote_python_missing",
                    "远端服务器未检测到 python3（方案 A 需要 Python 3.9+）。Ubuntu 可执行 `sudo apt update && sudo apt install -y python3`。",
                    422,
                )
            raise _classify_ssh_failure(proc.stderr or proc.stdout, host, port=port, user=user)

        info = _extract_last_json_line(proc.stdout)
        if not info:
            raise RemoteSSHError(
                "probe_parse_error",
                f"无法解析远端探测输出: {(proc.stdout or proc.stderr)[:300]}",
                502,
            )
        info["latency_ms"] = latency_ms
        return info

    def test_connection(
        self,
        host: str,
        user: str = "",
        port: int = 0,
        identity_file: str = "",
        remote_path: str = "~",
    ) -> Dict[str, Any]:
        """非破坏性测试 SSH 连通性、远端 Python 版本、目录状态与主机指纹（不影响现有会话）。"""
        ssh_bin = find_ssh_binary("ssh")
        if not ssh_bin:
            raise RemoteSSHError("ssh_not_found", "未检测到系统 OpenSSH 客户端 (`ssh`)", 500)
        clean_host = validate_host(host)
        clean_user = validate_user(user)
        clean_port = validate_port(port, default=0) if port else 0
        clean_id = validate_identity_file(identity_file)
        clean_path = validate_remote_path(remote_path, default="~")

        ver = get_app_version(self._app_root)
        tar_bytes, digest, files = build_agent_tarball(self._app_root)
        agent_tag = f"v{ver}-{digest}"

        info = self._probe_remote_environment(
            ssh_bin, clean_host, clean_user, clean_port, clean_id, clean_path, agent_tag
        )
        return {
            "ok": True,
            "host": clean_host,
            "user": clean_user,
            "port": clean_port or 22,
            "agent_tag": agent_tag,
            "agent_size_kb": round(len(tar_bytes) / 1024.0, 1),
            "agent_files_count": len(files),
            **info,
        }

    def browse_remote_dir(
        self,
        host: str = "",
        user: str = "",
        port: int = 0,
        identity_file: str = "",
        path: str = "~",
    ) -> Dict[str, Any]:
        """浏览远端服务器目录列表：已连接同一主机时直接走高速隧道，否则发起单次只读 SSH 探测。"""
        clean_path = validate_remote_path(path, default="~")
        with self._lock:
            sess = self._session
            if sess is not None and sess.is_alive() and (not host or host == sess.host):
                status, _hdrs, raw = self.proxy_http("GET", f"/api/fs/list_dirs?path={quote(clean_path)}")
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    raise RemoteSSHError("browse_failed", "远端目录列表响应无效", 502)
                if status >= 400 or not payload.get("ok"):
                    raise RemoteSSHError(
                        payload.get("error_code", "browse_failed"),
                        payload.get("error", "浏览远端目录失败"),
                        status if status >= 400 else 400,
                    )
                return payload

        ssh_bin = find_ssh_binary("ssh")
        if not ssh_bin:
            raise RemoteSSHError("ssh_not_found", "未检测到系统 OpenSSH 客户端 (`ssh`)", 500)
        clean_host = validate_host(host)
        clean_user = validate_user(user)
        clean_port = validate_port(port, default=0) if port else 0
        clean_id = validate_identity_file(identity_file)

        py_code = (
            "import json, os; "
            f"p = os.path.abspath(os.path.expanduser({clean_path!r})); "
            "out = {'ok': False}; "
            "if not os.path.isdir(p): out = {'ok': False, 'error_code': 'dir_not_found', 'error': f'目录不存在: {p}'}\n"
            "else:\n"
            "  dirs = []\n"
            "  try:\n"
            "    for n in sorted(os.listdir(p), key=str.lower):\n"
            "      if n.startswith('.') and n != '.config': continue\n"
            "      fp = os.path.join(p, n)\n"
            "      if os.path.isdir(fp):\n"
            "        dirs.append({'name': n, 'path': fp, 'writable': os.access(fp, os.W_OK)})\n"
            "      if len(dirs) >= 120: break\n"
            "    cw = [{'path': c, 'writable': os.access(c, os.W_OK)} for c in "
            f"{list(COMMON_REMOTE_WEB_DIRS)!r} if os.path.isdir(c)]\n"
            "    hm = os.path.expanduser('~'); cw.append({'path': hm, 'writable': os.access(hm, os.W_OK)})\n"
            "    par = os.path.dirname(p); par = '' if par == p else par\n"
            "    out = {'ok': True, 'path': p, 'parent': par, 'writable': os.access(p, os.W_OK), 'dirs': dirs, 'common_web_dirs': cw}\n"
            "  except PermissionError:\n"
            "    out = {'ok': False, 'error_code': 'permission_denied', 'error': f'无权访问目录: {p}'}\n"
            "print(json.dumps(out))"
        )
        cmd = _build_ssh_base_args(ssh_bin, clean_host, user=clean_user, port=clean_port, identity_file=clean_id)
        cmd.append(f"python3 -c {shlex.quote(py_code)}")
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=SSH_CONNECT_TIMEOUT_SEC + 8,
                **_subprocess_kwargs(),
            )
        except subprocess.TimeoutExpired:
            raise RemoteSSHError("ssh_timeout", "浏览远端目录超时", 504)
        if proc.returncode != 0:
            raise _classify_ssh_failure(proc.stderr or proc.stdout, clean_host, port=clean_port, user=clean_user)
        payload = _extract_last_json_line(proc.stdout)
        if not payload:
            raise RemoteSSHError("browse_parse_failed", "无法解析远端目录输出", 502)
        if not payload.get("ok"):
            raise RemoteSSHError(payload.get("error_code", "browse_failed"), payload.get("error", "浏览目录失败"), 400)
        return payload

    def _upload_agent_tarball(
        self,
        ssh_bin: str,
        host: str,
        user: str,
        port: int,
        identity_file: str,
        agent_tag: str,
        tar_bytes: bytes,
    ) -> None:
        """通过单次 SSH stdin 管道将 ~100 KB 精简后端解压到 `~/.vibedoc-server/<agent_tag>/`。"""
        remote_dir = f"$HOME/.vibedoc-server/{agent_tag}"
        # 仅保留最近 3 个版本的轻代理缓存，避免占用服务器磁盘（兼容 Linux / macOS）
        remote_cmd = (
            f"umask 077 && mkdir -p {remote_dir} $HOME/.vibedoc-server/data && "
            f"tar -xzf - -C {remote_dir} && "
            "for _vd in $(ls -1dt \"$HOME/.vibedoc-server\"/v* 2>/dev/null | tail -n +4); do rm -rf \"$_vd\"; done"
        )
        cmd = _build_ssh_base_args(ssh_bin, host, user=user, port=port, identity_file=identity_file)
        cmd.append(remote_cmd)
        try:
            proc = subprocess.run(
                cmd,
                input=tar_bytes,
                capture_output=True,
                timeout=30,
                **_subprocess_kwargs(),
            )
        except subprocess.TimeoutExpired:
            raise RemoteSSHError("agent_upload_timeout", "上传 VibeDoc 远端轻代理超时", 504)
        if proc.returncode != 0:
            err_text = proc.stderr.decode("utf-8", errors="replace") if isinstance(proc.stderr, bytes) else str(proc.stderr)
            raise _classify_ssh_failure(err_text, host, port=port, user=user)

    def _probe_tunnel_health(self, local_port: int, remote_port: int, token: str) -> Tuple[bool, int]:
        t0 = time.monotonic()
        conn: Optional[http.client.HTTPConnection] = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", local_port, timeout=2.5)
            conn.request(
                "GET",
                "/api/health",
                headers={
                    "Host": f"127.0.0.1:{remote_port}",
                    "X-VibeDoc-Agent-Token": token,
                },
            )
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status == 200:
                obj = json.loads(raw.decode("utf-8"))
                if obj.get("ok"):
                    return True, int((time.monotonic() - t0) * 1000)
        except Exception:
            return False, 0
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return False, 0

    def connect(
        self,
        *,
        host: str,
        user: str = "",
        port: int = 0,
        identity_file: str = "",
        remote_path: str = "~",
        profile_id: str = "",
        preview_url: str = "",
        reload_cmd: str = "",
        auto_refresh_preview: bool = True,
        port_forwards: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """建立 Remote-SSH 会话：探测 → 按需同步轻代理 → 启动零孤儿远端服务 → 开启加密隧道。"""
        ssh_bin = find_ssh_binary("ssh")
        if not ssh_bin:
            raise RemoteSSHError("ssh_not_found", "未检测到系统 OpenSSH 客户端 (`ssh`)", 500)

        clean_host = validate_host(host)
        clean_user = validate_user(user)
        clean_port = validate_port(port, default=0) if port else 0
        clean_id = validate_identity_file(identity_file)
        clean_path = validate_remote_path(remote_path, default="~")
        clean_preview = validate_preview_url(preview_url)
        clean_reload = str(reload_cmd or "").strip()[:500]

        ver = get_app_version(self._app_root)
        tar_bytes, digest, _files = build_agent_tarball(self._app_root)
        agent_tag = f"v{ver}-{digest}"

        with self._lock:
            self._connecting = True
            self._connect_stage = "probing"
            self._last_error = ""

        agent_proc: Optional[subprocess.Popen] = None
        tunnel_proc: Optional[subprocess.Popen] = None
        try:
            # 1. 探测远端 Python 与目录
            probe = self._probe_remote_environment(
                ssh_bin, clean_host, clean_user, clean_port, clean_id, clean_path, agent_tag
            )
            if not probe.get("python_ok"):
                raise RemoteSSHError(
                    "remote_python_too_old",
                    f"远端 Python 版本为 {probe.get('python', 'unknown')}，需要 Python 3.9+（Ubuntu 22.04+ 默认满足）。",
                    422,
                    {"probe": probe},
                )
            if not probe.get("path_exists") or not probe.get("path_is_dir"):
                raise RemoteSSHError(
                    "remote_dir_not_found",
                    f"远端目录不存在或不是文件夹：{probe.get('resolved_path') or clean_path}",
                    404,
                    {"probe": probe},
                )

            # 2. 按需同步精简远端代理（约 100 KB，同版本命中缓存跳过）
            if not probe.get("agent_installed"):
                with self._lock:
                    self._connect_stage = "bootstrapping"
                self._upload_agent_tarball(
                    ssh_bin, clean_host, clean_user, clean_port, clean_id, agent_tag, tar_bytes
                )

            # 3. 启动远端 --remote-agent 进程（通过 stdin 传入会话令牌并绑定 stdin EOF 自动退出）
            with self._lock:
                self._connect_stage = "starting_agent"
            session_token = secrets.token_hex(32)
            resolved_path = probe.get("resolved_path") or clean_path
            remote_launch_cmd = (
                "VIBEDOC_DATA_DIR=\"$HOME/.vibedoc-server/data\" "
                f"python3 -u \"$HOME/.vibedoc-server/{agent_tag}/app.py\" "
                f"--remote-agent --workspace {shlex.quote(resolved_path)} --exit-on-stdin-eof"
            )
            agent_cmd = _build_ssh_base_args(
                ssh_bin, clean_host, user=clean_user, port=clean_port, identity_file=clean_id
            )
            agent_cmd.append(remote_launch_cmd)

            agent_proc = subprocess.Popen(
                agent_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **_subprocess_kwargs(),
            )
            assert agent_proc.stdin is not None and agent_proc.stdout is not None
            stderr_lines: List[str] = []

            def _drain_stderr(stream) -> None:
                try:
                    for ln in stream:
                        stderr_lines.append(ln.rstrip("\r\n"))
                        if len(stderr_lines) > 40:
                            stderr_lines.pop(0)
                except Exception:
                    pass

            stderr_thread = None
            if agent_proc.stderr is not None:
                stderr_thread = threading.Thread(target=_drain_stderr, args=(agent_proc.stderr,), daemon=True)
                stderr_thread.start()

            ready_holder: Dict[str, Any] = {}
            ready_evt = threading.Event()

            def _read_agent_stdout(stream) -> None:
                try:
                    for raw_ln in stream:
                        s = raw_ln.strip()
                        if s.startswith("{") and "vibedoc_agent_ready" in s:
                            try:
                                parsed = json.loads(s)
                                if parsed.get("vibedoc_agent_ready"):
                                    ready_holder["info"] = parsed
                                    ready_evt.set()
                                    continue
                            except json.JSONDecodeError:
                                pass
                except Exception:
                    pass
                finally:
                    ready_evt.set()

            threading.Thread(target=_read_agent_stdout, args=(agent_proc.stdout,), daemon=True).start()

            try:
                agent_proc.stdin.write(f"TOKEN={session_token}\n")
                agent_proc.stdin.flush()
                notified = ready_evt.wait(timeout=AGENT_BOOT_TIMEOUT_SEC)
            except BrokenPipeError:
                # SSH 可能在收到令牌之前就退出，仍需读取其错误信息。
                notified = True
            ready_info = ready_holder.get("info")
            if not ready_info or not ready_info.get("port"):
                # stdout 的 EOF 与 stderr 最后一行由不同线程处理。仅在提前结束时短暂等待读完。
                if notified and stderr_thread is not None:
                    stderr_thread.join(timeout=0.3)
                err_tail = "\n".join(stderr_lines).strip().replace(session_token, "[redacted]")
                reason = "启动超时"
                if notified:
                    code = agent_proc.poll()
                    reason = f"代理提前退出（退出码 {code}）" if code is not None else "代理就绪前通信中断"
                    if ready_info:
                        reason = "代理未返回监听端口"
                raise RemoteSSHError(
                    "remote_agent_start_failed",
                    f"远端 VibeDoc 代理未能就绪：{err_tail[-400:] or reason}",
                    502,
                    {"stderr": err_tail[-1000:]},
                )

            remote_port = int(ready_info["port"])

            # 4. 建立本地加密端口转发隧道
            with self._lock:
                self._connect_stage = "opening_tunnel"
            local_port = pick_free_local_port()
            tunnel_cmd = _build_ssh_base_args(
                ssh_bin, clean_host, user=clean_user, port=clean_port, identity_file=clean_id
            )
            # 在 `--` 之前插入 -N 与 -L 参数
            dash_idx = tunnel_cmd.index("--")
            tunnel_cmd[dash_idx:dash_idx] = [
                "-N",
                "-o", "ExitOnForwardFailure=yes",
                "-L", f"127.0.0.1:{local_port}:127.0.0.1:{remote_port}",
            ]

            tunnel_proc = subprocess.Popen(
                tunnel_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **_subprocess_kwargs(),
            )

            # 5. 等待隧道可通并校验 /api/health
            healthy = False
            rtt_ms = probe.get("latency_ms", 0)
            deadline = time.time() + TUNNEL_READY_TIMEOUT_SEC
            while time.time() < deadline:
                if tunnel_proc.poll() is not None:
                    t_err = tunnel_proc.stderr.read() if tunnel_proc.stderr else ""
                    raise RemoteSSHError(
                        "tunnel_failed",
                        f"SSH 端口转发隧道建立失败：{t_err.strip()[:400] or '隧道提前退出'}",
                        502,
                    )
                ok, ms = self._probe_tunnel_health(local_port, remote_port, session_token)
                if ok:
                    healthy = True
                    rtt_ms = ms
                    break
                time.sleep(0.15)

            if not healthy:
                raise RemoteSSHError("tunnel_timeout", "SSH 隧道建立超时，未能收到远端代理健康响应", 504)

            new_session = RemoteSession(
                session_id=uuid.uuid4().hex[:12],
                profile_id=profile_id,
                host=clean_host,
                user=clean_user,
                port=clean_port,
                identity_file=clean_id,
                remote_path=clean_path,
                resolved_remote_path=str(ready_info.get("workspace") or resolved_path),
                remote_hostname=str(ready_info.get("hostname") or probe.get("hostname") or clean_host),
                remote_python=str(ready_info.get("python") or probe.get("python") or ""),
                remote_writable=bool(ready_info.get("writable", probe.get("writable", True))),
                agent_tag=agent_tag,
                local_port=local_port,
                remote_port=remote_port,
                token=session_token,
                preview_url=clean_preview,
                reload_cmd=clean_reload,
                auto_refresh_preview=bool(auto_refresh_preview),
                latency_ms=rtt_ms,
                connected_at=time.time(),
                agent_proc=agent_proc,
                tunnel_proc=tunnel_proc,
            )

            # 替换旧会话
            with self._lock:
                self._cleanup_session_locked()
                self._session = new_session
                self._connecting = False
                self._connect_stage = ""
                self._last_error = ""

            # 附加启动配置里的自定义端口转发（失败不阻断主连接）
            if isinstance(port_forwards, list):
                for item in port_forwards[:MAX_PORT_FORWARDS]:
                    if not isinstance(item, dict):
                        continue
                    try:
                        self.add_port_forward(
                            remote_port=int(item.get("remote_port", 0)),
                            local_port=int(item.get("local_port", 0) or 0),
                            label=str(item.get("label", "") or ""),
                        )
                    except Exception:
                        pass

            self._touch_profile_connected(profile_id, new_session.resolved_remote_path)
            return {"ok": True, "session": new_session.to_public_dict()}

        except Exception as err:
            _terminate_proc(tunnel_proc)
            _terminate_proc(agent_proc, close_stdin=True)
            with self._lock:
                self._connecting = False
                self._connect_stage = ""
                self._last_error = err.message if isinstance(err, RemoteSSHError) else str(err)
            if isinstance(err, RemoteSSHError):
                raise
            raise RemoteSSHError("connect_error", str(err), 500)

    def _cleanup_session_locked(self) -> None:
        sess = self._session
        self._session = None
        if sess is None:
            return
        for fwd in list(sess.forwards.values()):
            _terminate_proc(fwd.proc)
        sess.forwards.clear()
        _terminate_proc(sess.tunnel_proc)
        _terminate_proc(sess.agent_proc, close_stdin=True)

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            was_connected = self._session is not None
            self._cleanup_session_locked()
            self._connecting = False
            self._connect_stage = ""
            return {"ok": True, "disconnected": was_connected}

    def shutdown(self) -> None:
        try:
            self.disconnect()
        except Exception:
            pass

    def add_port_forward(
        self,
        remote_port: int,
        local_port: int = 0,
        remote_host: str = "127.0.0.1",
        label: str = "",
    ) -> Dict[str, Any]:
        """在活跃会话中动态增加一条 SSH 本地端口转发（用于实时预览远端开发服务器 / Web 服务）。"""
        rp = validate_port(remote_port)
        lp_pref = validate_port(local_port, default=0) if local_port else 0
        rhost = "localhost" if str(remote_host).strip().lower() == "localhost" else "127.0.0.1"
        ssh_bin = find_ssh_binary("ssh")
        if not ssh_bin:
            raise RemoteSSHError("ssh_not_found", "未检测到系统 ssh 客户端", 500)

        with self._lock:
            sess = self._session
            if sess is None or not sess.is_alive():
                raise RemoteSSHError("not_connected", "当前未连接任何 Remote-SSH 会话", 409)
            if len(sess.forwards) >= MAX_PORT_FORWARDS:
                raise RemoteSSHError("too_many_forwards", f"最多同时开启 {MAX_PORT_FORWARDS} 条端口转发", 400)
            for existing in sess.forwards.values():
                if existing.remote_port == rp and existing.is_alive():
                    return {"ok": True, "forward": existing.to_public_dict(), "session": sess.to_public_dict()}

            actual_local = pick_free_local_port(preferred=lp_pref)
            cmd = _build_ssh_base_args(
                ssh_bin, sess.host, user=sess.user, port=sess.port, identity_file=sess.identity_file
            )
            dash_idx = cmd.index("--")
            cmd[dash_idx:dash_idx] = [
                "-N",
                "-o", "ExitOnForwardFailure=yes",
                "-L", f"127.0.0.1:{actual_local}:{rhost}:{rp}",
            ]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **_subprocess_kwargs(),
            )
            # 短暂等待确认本地监听已成功建立
            deadline = time.time() + 4.0
            bound = False
            while time.time() < deadline:
                if proc.poll() is not None:
                    err_txt = proc.stderr.read() if proc.stderr else ""
                    _terminate_proc(proc)
                    raise RemoteSSHError(
                        "port_forward_failed",
                        f"端口转发 {actual_local} → {rhost}:{rp} 失败：{err_txt.strip()[:300] or '连接退出'}",
                        502,
                    )
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe_sock:
                    probe_sock.settimeout(0.2)
                    if probe_sock.connect_ex(("127.0.0.1", actual_local)) == 0:
                        bound = True
                        break
                time.sleep(0.12)

            if not bound and proc.poll() is not None:
                _terminate_proc(proc)
                raise RemoteSSHError("port_forward_failed", f"端口转发 {actual_local} → {rp} 启动超时", 504)

            fid = uuid.uuid4().hex[:8]
            entry = PortForwardEntry(
                forward_id=fid,
                remote_port=rp,
                local_port=actual_local,
                remote_host=rhost,
                label=str(label or "").strip()[:48] or f"Remote :{rp}",
                proc=proc,
            )
            sess.forwards[fid] = entry
            return {"ok": True, "forward": entry.to_public_dict(), "session": sess.to_public_dict()}

    def remove_port_forward(self, forward_id: str) -> Dict[str, Any]:
        fid = str(forward_id or "").strip()
        with self._lock:
            sess = self._session
            if sess is None:
                raise RemoteSSHError("not_connected", "当前未连接任何 Remote-SSH 会话", 409)
            entry = sess.forwards.pop(fid, None)
            if entry is not None:
                _terminate_proc(entry.proc)
            return {"ok": True, "removed": entry is not None, "session": sess.to_public_dict()}

    def update_session_settings(
        self,
        *,
        preview_url: Optional[str] = None,
        reload_cmd: Optional[str] = None,
        auto_refresh_preview: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            sess = self._session
            if sess is None or not sess.is_alive():
                raise RemoteSSHError("not_connected", "当前未连接任何 Remote-SSH 会话", 409)
            if preview_url is not None:
                sess.preview_url = validate_preview_url(preview_url)
            if reload_cmd is not None:
                sess.reload_cmd = str(reload_cmd or "").strip()[:500]
            if auto_refresh_preview is not None:
                sess.auto_refresh_preview = bool(auto_refresh_preview)
            # 若绑定了 profile，同步持久化
            if sess.profile_id:
                profiles = self.load_profiles()
                for p in profiles:
                    if p.get("id") == sess.profile_id:
                        p["preview_url"] = sess.preview_url
                        p["reload_cmd"] = sess.reload_cmd
                        p["auto_refresh_preview"] = sess.auto_refresh_preview
                        p["updated_at"] = int(time.time())
                        self._write_profiles(profiles)
                        break
            return {"ok": True, "session": sess.to_public_dict()}

    def switch_remote_workspace(self, remote_path: str) -> Dict[str, Any]:
        """在已建立的远端会话内秒切目录（免重建 SSH 隧道）。"""
        clean_path = validate_remote_path(remote_path)
        with self._lock:
            sess = self._session
            if sess is None or not sess.is_alive():
                raise RemoteSSHError("not_connected", "当前未连接任何 Remote-SSH 会话", 409)

        body = json.dumps({"path": clean_path}, ensure_ascii=False).encode("utf-8")
        status, _hdrs, raw = self.proxy_http("POST", "/api/workspace/open", body=body, content_type="application/json")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            raise RemoteSSHError("remote_switch_failed", "远端切换目录响应无效", 502)

        if status >= 400 or not payload.get("ok"):
            raise RemoteSSHError(
                payload.get("error_code", "remote_switch_failed"),
                payload.get("error", f"无法打开远端目录: {clean_path}"),
                status if status >= 400 else 400,
            )

        ws = payload.get("workspace") or {}
        with self._lock:
            if self._session is not None:
                new_resolved = str(ws.get("path") or clean_path)
                self._session.remote_path = clean_path
                self._session.resolved_remote_path = new_resolved
                if "writable" in ws:
                    self._session.remote_writable = bool(ws["writable"])
                self._touch_profile_connected(self._session.profile_id, new_resolved)
                payload["remote"] = self._session.to_public_dict()
        return payload

    def run_remote_command(self, command: str, timeout_sec: int = REMOTE_CMD_DEFAULT_TIMEOUT_SEC) -> Dict[str, Any]:
        """在活跃远端工作区内显式执行单次运维/校验/重载命令（如 `nginx -t` / `systemctl reload nginx`）。"""
        cmd_text = str(command or "").strip()
        if not cmd_text:
            raise RemoteSSHError("empty_command", "请输入要执行的远端命令", 400)
        if len(cmd_text) > 1000 or "\x00" in cmd_text:
            raise RemoteSSHError("invalid_command", "远端命令过长或包含非法字符", 400)

        ssh_bin = find_ssh_binary("ssh")
        if not ssh_bin:
            raise RemoteSSHError("ssh_not_found", "未检测到系统 ssh 客户端", 500)

        with self._lock:
            sess = self._session
            if sess is None or not sess.is_alive():
                raise RemoteSSHError("not_connected", "当前未连接任何 Remote-SSH 会话", 409)
            host, user, port, identity_file = sess.host, sess.user, sess.port, sess.identity_file
            cwd = sess.resolved_remote_path or sess.remote_path

        clamped_timeout = max(3, min(REMOTE_CMD_MAX_TIMEOUT_SEC, int(timeout_sec)))
        remote_shell = f"cd {shlex.quote(cwd)} && ({cmd_text})"
        ssh_cmd = _build_ssh_base_args(ssh_bin, host, user=user, port=port, identity_file=identity_file)
        ssh_cmd.append(remote_shell)

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                ssh_cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=clamped_timeout,
                **_subprocess_kwargs(),
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": proc.returncode == 0,
                "exit_code": proc.returncode,
                "command": cmd_text,
                "cwd": cwd,
                "duration_ms": duration_ms,
                "stdout": (proc.stdout or "")[-8000:],
                "stderr": (proc.stderr or "")[-4000:],
            }
        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": False,
                "timed_out": True,
                "exit_code": -1,
                "command": cmd_text,
                "cwd": cwd,
                "duration_ms": duration_ms,
                "stdout": (exc.stdout or "")[-4000:] if isinstance(exc.stdout, str) else "",
                "stderr": f"命令执行超时（超过 {clamped_timeout}s 已中止）",
            }

    def proxy_http(
        self,
        method: str,
        path_with_query: str,
        body: Optional[bytes] = None,
        content_type: str = "",
    ) -> Tuple[int, Dict[str, str], bytes]:
        """将本地 HTTP 请求透明转发到活跃 SSH 隧道另一端的 VibeDoc 远端代理。"""
        with self._lock:
            sess = self._session
            if sess is None or not sess.is_alive():
                if sess is not None:
                    sess.disconnected_reason = "SSH 隧道已断开"
                    self._cleanup_session_locked()
                raise RemoteSSHError(
                    "remote_disconnected",
                    "Remote-SSH 连接已断开，请重新连接或切回本地工作区。",
                    503,
                )
            local_port = sess.local_port
            remote_port = sess.remote_port
            token = sess.token

        headers = {
            "Host": f"127.0.0.1:{remote_port}",
            "X-VibeDoc-Agent-Token": token,
            "Connection": "close",
        }
        if content_type:
            headers["Content-Type"] = content_type
        if body is not None:
            headers["Content-Length"] = str(len(body))

        conn: Optional[http.client.HTTPConnection] = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", local_port, timeout=PROXY_TIMEOUT_SEC)
            conn.request(method, path_with_query, body=body, headers=headers)
            resp = conn.getresponse()
            resp_body = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, resp_body
        except Exception as err:
            with self._lock:
                if self._session is not None and not self._session.is_alive():
                    self._session.disconnected_reason = f"隧道转发失败: {err}"
                    self._cleanup_session_locked()
            raise RemoteSSHError(
                "remote_proxy_error",
                f"与远端 VibeDoc 代理通信失败（请检查 SSH 网络是否中断）：{err}",
                502,
            )
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
