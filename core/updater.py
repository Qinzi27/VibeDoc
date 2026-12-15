# -*- coding: utf-8 -*-
"""
VibeDoc 跨平台软件内自动更新与后台下载引擎 (In-App Auto-Updater)

设计原则：
1. 零第三方依赖（100% Python 标准库），兼容 macOS (arm64/x64) 与 Windows (x64)
2. 完整用户可控开关：
   - auto_check: 自动检查更新（默认开启）
   - auto_download: 发现新版本后自动在后台下载安装包（默认开启，可随时关闭）
   - include_prerelease: 是否接收预发布版本（默认关闭）
3. 严格安全边界：
   - 仅允许 HTTPS 访问 GitHub Releases 官方白名单域名（本地测试可通过 VIBEDOC_UPDATE_FEED_URL 指定 loopback）
   - 重定向目标逐跳校验域名白名单
   - 支持 SHA256SUMS.txt 与 asset digest 完整性校验，校验失败自动删除临时文件
   - 下载路径与安装包打开均受 is_path_within(updates_dir) 路径越界保护
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.platform_utils import get_user_data_dir, is_path_within

DEFAULT_UPDATE_REPO = "Qinzi27/VibeDoc"
DEFAULT_CHECK_INTERVAL_HOURS = 24
MIN_CHECK_INTERVAL_HOURS = 1
MAX_CHECK_INTERVAL_HOURS = 720
DOWNLOAD_CHUNK_SIZE = 64 * 1024
API_TIMEOUT_SEC = 15
DOWNLOAD_TIMEOUT_SEC = 30

ALLOWED_GITHUB_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "codeload.github.com",
})

ALLOWED_INSTALLER_SUFFIXES = (
    ".dmg",
    ".zip",
    ".pkg",
    ".exe",
    ".msi",
    ".appimage",
    ".tar.gz",
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "auto_check": True,
    "auto_download": True,
    "include_prerelease": False,
    "check_interval_hours": DEFAULT_CHECK_INTERVAL_HOURS,
    "skipped_version": "",
    "last_checked_at": 0.0,
}

_SEMVER_RE = re.compile(
    r"^\s*v?(?P<major>\d+)\.(?P<minor>\d+)(?:\.(?P<patch>\d+))?"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$"
)


def normalize_version(version_str: str) -> str:
    """规范化版本号字符串，去除前缀 v 与首尾空白。"""
    raw = str(version_str or "").strip()
    if raw.lower().startswith("v") and len(raw) > 1 and raw[1].isdigit():
        return raw[1:]
    return raw


def parse_semver(version_str: str) -> Optional[Tuple[int, int, int, int, Tuple[Tuple[int, Any], ...]]]:
    """
    解析语义化版本号为可比较元组：
    (major, minor, patch, is_stable_flag, prerelease_identifiers)
    其中正式版 is_stable_flag=1，预发布版 is_stable_flag=0（确保 0.7.0 > 0.7.0-rc.1）。
    """
    m = _SEMVER_RE.match(str(version_str or ""))
    if not m:
        return None
    major = int(m.group("major"))
    minor = int(m.group("minor"))
    patch = int(m.group("patch") or 0)
    pre_raw = m.group("pre")
    if not pre_raw:
        return (major, minor, patch, 1, ())
    parts: List[Tuple[int, Any]] = []
    for token in pre_raw.split("."):
        if token.isdigit():
            parts.append((0, int(token)))
        else:
            parts.append((1, token.lower()))
    return (major, minor, patch, 0, tuple(parts))


def is_newer_version(latest: str, current: str) -> bool:
    """判断 latest 是否严格高于 current。"""
    p_latest = parse_semver(latest)
    p_current = parse_semver(current)
    if p_latest is None or p_current is None:
        return False
    return p_latest > p_current


def _is_prerelease(release: Dict[str, Any]) -> bool:
    """A preview tag stays on the preview channel even if the feed omits its flag."""
    tag = normalize_version(release.get("tag_name") or release.get("name"))
    match = _SEMVER_RE.match(tag)
    return bool(release.get("prerelease") or (match and match.group("pre")))


def detect_platform_info(
    plat: Optional[str] = None,
    machine: Optional[str] = None,
) -> Dict[str, str]:
    """返回当前运行平台与 CPU 架构信息，匹配 GitHub Release 产物命名约定。"""
    raw_plat = (plat or sys.platform).lower()
    raw_machine = (machine or platform.machine() or "").lower()

    if raw_plat.startswith("darwin"):
        os_name = "macos"
        if raw_machine in ("arm64", "aarch64"):
            arch = "arm64"
            label = "macOS (Apple Silicon)"
        else:
            arch = "x64"
            label = "macOS (Intel x64)"
    elif raw_plat.startswith("win"):
        os_name = "windows"
        if raw_machine in ("arm64", "aarch64"):
            arch = "arm64"
            label = "Windows (ARM64)"
        else:
            arch = "x64"
            label = "Windows (x64)"
    else:
        os_name = "linux"
        arch = "arm64" if raw_machine in ("arm64", "aarch64") else "x64"
        label = f"Linux ({arch})"

    return {
        "os": os_name,
        "arch": arch,
        "label": label,
        "raw_platform": raw_plat,
        "raw_machine": raw_machine,
    }


def _safe_filename(name: str) -> str:
    base = Path(str(name or "")).name
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", base).strip("._")
    return cleaned or "vibedoc_update"


def _has_allowed_installer_suffix(filename: str) -> bool:
    lower = str(filename or "").lower()
    return any(lower.endswith(sfx) for sfx in ALLOWED_INSTALLER_SUFFIXES)


def parse_sha256sums(text: str) -> Dict[str, str]:
    """解析 sha256sum 生成的 SHA256SUMS.txt，返回 {filename: lower_sha256}。"""
    mapping: Dict[str, str] = {}
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if not m:
            continue
        digest = m.group(1).lower()
        fname = Path(m.group(2).strip()).name
        if fname:
            mapping[fname] = digest
            mapping[fname.lower()] = digest
    return mapping


def _extract_asset_digest(asset: Dict[str, Any]) -> str:
    """提取 GitHub Release Asset 自带 digest 字段（若为 sha256:<hex>）。"""
    raw = str(asset.get("digest") or "").strip().lower()
    if raw.startswith("sha256:"):
        cand = raw.split(":", 1)[1].strip()
        if re.fullmatch(r"[0-9a-f]{64}", cand):
            return cand
    return ""


def select_release_asset(
    assets: List[Dict[str, Any]],
    plat_info: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    从 GitHub Release assets 列表中选出最匹配当前平台的安装包，以及可选的 SHA256SUMS.txt。
    返回 (matched_asset, checksum_asset)。
    """
    info = plat_info or detect_platform_info()
    os_name = info["os"]
    arch = info["arch"]

    checksum_asset: Optional[Dict[str, Any]] = None
    candidates: List[Dict[str, Any]] = []

    for item in assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or "").strip()
        if not name or not url:
            continue
        if name.lower() in ("sha256sums.txt", "checksums.txt", "sha256sums"):
            checksum_asset = item
            continue
        if not _has_allowed_installer_suffix(name):
            continue
        candidates.append(item)

    def _score(item: Dict[str, Any]) -> int:
        n = str(item.get("name") or "").lower()
        if os_name == "macos":
            if "macos" not in n and "darwin" not in n and not n.endswith(".dmg"):
                return -1
            if arch == "arm64":
                if ("arm64" in n or "aarch64" in n) and n.endswith(".dmg"):
                    return 100
                if ("arm64" in n or "aarch64" in n) and n.endswith(".zip"):
                    return 90
                if "universal" in n and n.endswith(".dmg"):
                    return 80
                if "universal" in n and n.endswith(".zip"):
                    return 75
                return -1
            else:
                if ("x64" in n or "x86_64" in n or "intel" in n) and n.endswith(".dmg"):
                    return 100
                if ("x64" in n or "x86_64" in n or "intel" in n) and n.endswith(".zip"):
                    return 90
                if "universal" in n and n.endswith(".dmg"):
                    return 80
                if "universal" in n and n.endswith(".zip"):
                    return 75
                return -1
        if os_name == "windows":
            if "windows" not in n and "win" not in n and not n.endswith((".exe", ".msi")):
                return -1
            if arch == "arm64":
                if "arm64" in n and n.endswith(".exe"):
                    return 100
                if "arm64" in n and n.endswith(".zip"):
                    return 90
            # Windows x64 安装包优先于便携压缩包（也可在 ARM64 上作为回退）
            if ("x64" in n or "win64" in n or "windows" in n) and "setup" in n and n.endswith(".exe"):
                return 95 if arch == "x64" else 70
            if n.endswith(".exe"):
                return 85 if arch == "x64" else 65
            if n.endswith(".msi"):
                return 80 if arch == "x64" else 60
            if ("portable" in n or "windows" in n) and n.endswith(".zip"):
                return 75 if arch == "x64" else 55
            return -1
        # Linux
        if "linux" in n or n.endswith(".appimage"):
            if arch in n and n.endswith(".appimage"):
                return 100
            if arch in n and n.endswith(".tar.gz"):
                return 90
            if n.endswith(".appimage"):
                return 80
            if n.endswith(".tar.gz"):
                return 70
        return -1

    best_asset: Optional[Dict[str, Any]] = None
    best_score = -1
    for cand in candidates:
        sc = _score(cand)
        if sc > best_score:
            best_score = sc
            best_asset = cand

    return best_asset, checksum_asset


def is_allowed_update_url(url: str, allowed_loopback_origin: Optional[str] = None) -> bool:
    """校验更新接口与下载链接是否符合严格安全白名单。"""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False

    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        return False

    if allowed_loopback_origin:
        origin = f"{scheme}://{parsed.netloc.lower()}"
        if origin == allowed_loopback_origin.lower() and host in ("127.0.0.1", "localhost"):
            return True

    if scheme != "https":
        return False

    if host in ALLOWED_GITHUB_HOSTS:
        return True
    if host.endswith(".githubusercontent.com") or host.endswith(".github.com"):
        return True
    return False


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """确保每一次 HTTP 30x 跳转都仍落在白名单域名内，防止开放重定向劫持。"""

    def __init__(self, allowed_loopback_origin: Optional[str] = None):
        super().__init__()
        self._allowed_loopback_origin = allowed_loopback_origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        if not is_allowed_update_url(abs_url, self._allowed_loopback_origin):
            raise urllib.error.URLError(f"Blocked redirect to untrusted update host: {abs_url}")
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(DOWNLOAD_CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


class UpdateManager:
    """
    线程安全的跨平台软件内更新管理器。

    状态机：
      idle -> checking -> up_to_date | available | downloaded | error
      available -> downloading -> downloaded | available (cancelled) | error
    """

    def __init__(
        self,
        current_version: str,
        repo: Optional[str] = None,
        data_dir: Optional[Path] = None,
        feed_url: Optional[str] = None,
        platform_info: Optional[Dict[str, str]] = None,
    ):
        self.current_version = normalize_version(current_version)
        self.repo = (repo or os.environ.get("VIBEDOC_UPDATE_REPO") or DEFAULT_UPDATE_REPO).strip()
        self.data_dir = Path(data_dir) if data_dir is not None else get_user_data_dir()
        self.settings_path = self.data_dir / "update_settings.json"
        self.updates_dir = self.data_dir / "updates"
        self.platform_info = platform_info or detect_platform_info()

        env_feed = (feed_url if feed_url is not None else os.environ.get("VIBEDOC_UPDATE_FEED_URL", "")).strip()
        self.feed_url_override = env_feed or None
        self._allowed_loopback_origin = self._extract_loopback_origin(self.feed_url_override)

        self._lock = threading.RLock()
        self._settings: Dict[str, Any] = self._load_settings()

        self._status: str = "idle"
        self._error: str = ""
        self._no_releases_yet: bool = False
        self._clear_release()

        self._check_thread: Optional[threading.Thread] = None
        self._download_thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()

    def _clear_release(self) -> None:
        """Forget in-memory release details without removing any downloaded files."""
        self._latest_release: Optional[Dict[str, Any]] = None
        self._matched_asset: Optional[Dict[str, Any]] = None
        self._expected_sha256: str = ""
        self._downloaded_path: str = ""
        self._sha256_verified: bool = False
        self._sha256_actual: str = ""
        self._downloaded_bytes: int = 0
        self._total_bytes: int = 0
        self._progress_pct: float = 0.0
        self._speed_bps: int = 0
        self._download_started_at: float = 0.0

    @staticmethod
    def _extract_loopback_origin(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() in ("http", "https") and host in ("127.0.0.1", "localhost"):
            return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        return None

    def _load_settings(self) -> Dict[str, Any]:
        settings = dict(DEFAULT_SETTINGS)
        try:
            if self.settings_path.is_file():
                raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if "auto_check" in raw:
                        settings["auto_check"] = bool(raw["auto_check"])
                    if "auto_download" in raw:
                        settings["auto_download"] = bool(raw["auto_download"])
                    if "include_prerelease" in raw:
                        settings["include_prerelease"] = bool(raw["include_prerelease"])
                    if "check_interval_hours" in raw:
                        try:
                            hrs = int(raw["check_interval_hours"])
                            settings["check_interval_hours"] = max(
                                MIN_CHECK_INTERVAL_HOURS, min(MAX_CHECK_INTERVAL_HOURS, hrs)
                            )
                        except (TypeError, ValueError):
                            pass
                    if "skipped_version" in raw:
                        settings["skipped_version"] = normalize_version(str(raw["skipped_version"] or ""))
                    if "last_checked_at" in raw:
                        try:
                            settings["last_checked_at"] = float(raw["last_checked_at"] or 0.0)
                        except (TypeError, ValueError):
                            pass
        except Exception:
            pass
        return settings

    def _save_settings(self) -> None:
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.settings_path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._settings, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.settings_path)
        except OSError:
            pass

    def _build_opener(self) -> urllib.request.OpenerDirector:
        handlers: List[Any] = [_SafeRedirectHandler(self._allowed_loopback_origin)]
        if hasattr(ssl, "create_default_context"):
            ctx = ssl.create_default_context()
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        return urllib.request.build_opener(*handlers)

    def _http_get_bytes(self, url: str, timeout: int = API_TIMEOUT_SEC, accept: str = "*/*") -> bytes:
        if not is_allowed_update_url(url, self._allowed_loopback_origin):
            raise ValueError(f"Blocked untrusted update URL: {url}")
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": f"VibeDoc/{self.current_version} ({self.platform_info['os']}; {self.platform_info['arch']})",
                "Accept": accept,
            },
        )
        opener = self._build_opener()
        with opener.open(req, timeout=timeout) as resp:
            return resp.read()

    def _resolve_feed_url(self, include_prerelease: bool) -> str:
        if self.feed_url_override:
            return self.feed_url_override
        if include_prerelease:
            return f"https://api.github.com/repos/{self.repo}/releases?per_page=10"
        return f"https://api.github.com/repos/{self.repo}/releases/latest"

    def _releases_page_url(self) -> str:
        if self._latest_release and self._latest_release.get("html_url"):
            return str(self._latest_release["html_url"])
        return f"https://github.com/{self.repo}/releases"

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            downloaded_exists = bool(self._downloaded_path and Path(self._downloaded_path).is_file())
            if self._status == "downloaded" and not downloaded_exists:
                self._status = "available" if self._latest_release else "idle"
                self._downloaded_path = ""
                self._sha256_verified = False

            latest_ver = self._latest_release["version"] if self._latest_release else ""
            has_update = bool(latest_ver and is_newer_version(latest_ver, self.current_version))
            is_skipped = bool(
                has_update and self._settings.get("skipped_version") == latest_ver
            )

            return {
                "ok": True,
                "status": self._status,
                "current_version": self.current_version,
                "latest_version": latest_ver,
                "has_update": has_update,
                "is_skipped": is_skipped,
                "no_releases_yet": self._no_releases_yet,
                "repo": self.repo,
                "releases_url": self._releases_page_url(),
                "platform": dict(self.platform_info),
                "settings": dict(self._settings),
                "release": dict(self._latest_release) if self._latest_release else None,
                "asset": dict(self._matched_asset) if self._matched_asset else None,
                "download": {
                    "downloaded_bytes": self._downloaded_bytes,
                    "total_bytes": self._total_bytes,
                    "progress_pct": round(self._progress_pct, 1),
                    "speed_bps": self._speed_bps,
                    "path": self._downloaded_path if downloaded_exists else "",
                    "filename": Path(self._downloaded_path).name if downloaded_exists else (
                        self._matched_asset["name"] if self._matched_asset else ""
                    ),
                    "expected_sha256": self._expected_sha256,
                    "sha256_actual": self._sha256_actual,
                    "sha256_verified": self._sha256_verified,
                },
                "error": self._error,
            }

    def update_settings(self, patch: Dict[str, Any], auto_start_if_available: bool = True) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            return {"ok": False, "error": "Invalid settings payload"}

        should_kick_download = False
        with self._lock:
            prev_auto_download = bool(self._settings.get("auto_download", True))

            if "auto_check" in patch:
                self._settings["auto_check"] = bool(patch["auto_check"])
            if "auto_download" in patch:
                self._settings["auto_download"] = bool(patch["auto_download"])
            if "include_prerelease" in patch:
                self._settings["include_prerelease"] = bool(patch["include_prerelease"])
                if (not self._settings["include_prerelease"] and self._latest_release
                        and self._latest_release["prerelease"] and self._status != "downloading"):
                    self._clear_release()
                    if self._status != "checking":
                        self._status = "idle"
                        self._error = ""
            if "check_interval_hours" in patch:
                try:
                    hrs = int(patch["check_interval_hours"])
                    self._settings["check_interval_hours"] = max(
                        MIN_CHECK_INTERVAL_HOURS, min(MAX_CHECK_INTERVAL_HOURS, hrs)
                    )
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Invalid check_interval_hours"}
            if "skipped_version" in patch:
                self._settings["skipped_version"] = normalize_version(str(patch["skipped_version"] or ""))

            self._save_settings()

            # 当用户将“自动下载更新”从关闭切换为开启，且当前已有可用新版本未下载时，立即启动后台下载
            if (
                auto_start_if_available
                and not prev_auto_download
                and self._settings["auto_download"]
                and self._status == "available"
                and self._matched_asset is not None
                and self._latest_release is not None
                and self._latest_release["version"] != self._settings.get("skipped_version", "")
            ):
                should_kick_download = True

        if should_kick_download:
            self.start_download(async_mode=True)

        return self.get_status()

    def _pick_release_from_payload(self, payload: Any, include_prerelease: bool) -> Optional[Dict[str, Any]]:
        if isinstance(payload, dict):
            if payload.get("draft"):
                return None
            if not include_prerelease and _is_prerelease(payload):
                return None
            return payload

        if isinstance(payload, list):
            valid: List[Dict[str, Any]] = []
            for item in payload:
                if not isinstance(item, dict) or item.get("draft"):
                    continue
                if not include_prerelease and _is_prerelease(item):
                    continue
                tag = normalize_version(str(item.get("tag_name") or item.get("name") or ""))
                if parse_semver(tag) is None:
                    continue
                valid.append(item)
            if not valid:
                return None
            valid.sort(
                key=lambda r: parse_semver(normalize_version(str(r.get("tag_name") or r.get("name") or ""))) or (0, 0, 0, 0, ()),
                reverse=True,
            )
            return valid[0]
        return None

    def _resolve_target_file(self, version: str, asset_name: str) -> Path:
        safe_ver = _safe_filename(normalize_version(version))
        safe_name = _safe_filename(asset_name)
        dest = (self.updates_dir / safe_ver / safe_name).resolve()
        updates_root = self.updates_dir.resolve()
        if not is_path_within(dest, updates_root):
            raise ValueError("Resolved update path escapes updates directory")
        return dest

    def _check_existing_download(self, dest: Path, expected_sha256: str, expected_size: int) -> Tuple[bool, str, bool]:
        """检查目标版本安装包是否已经完整下载在本地。返回 (ready, actual_sha256, verified)。"""
        if not dest.is_file():
            return (False, "", False)
        try:
            actual_size = dest.stat().st_size
            if actual_size <= 0:
                return (False, "", False)
            if expected_size > 0 and actual_size != expected_size:
                return (False, "", False)
            actual_sha = compute_file_sha256(dest)
            if expected_sha256:
                if actual_sha == expected_sha256.lower():
                    return (True, actual_sha, True)
                return (False, "", False)
            return (True, actual_sha, False)
        except OSError:
            return (False, "", False)

    def check_for_updates(
        self,
        force: bool = False,
        async_mode: bool = False,
        trigger_auto_download: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            if not force and not self._settings.get("auto_check", True):
                snap = self.get_status()
                snap["skipped_reason"] = "auto_check_disabled"
                return snap

            if self._status in ("checking", "downloading"):
                return self.get_status()

            interval_sec = int(self._settings.get("check_interval_hours", DEFAULT_CHECK_INTERVAL_HOURS)) * 3600
            last_checked = float(self._settings.get("last_checked_at", 0.0) or 0.0)
            if (
                not force
                and last_checked > 0
                and (time.time() - last_checked) < interval_sec
                and self._status in ("up_to_date", "available", "downloaded")
            ):
                snap = self.get_status()
                snap["skipped_reason"] = "within_interval"
                return snap

            self._status = "checking"
            self._error = ""
            self._no_releases_yet = False

        if async_mode:
            t = threading.Thread(
                target=self._run_check_worker,
                args=(trigger_auto_download, force),
                daemon=True,
                name="vibedoc-update-check",
            )
            with self._lock:
                self._check_thread = t
            t.start()
            return self.get_status()

        self._run_check_worker(trigger_auto_download, force)
        return self.get_status()

    @staticmethod
    def _format_network_error(err: Exception) -> str:
        msg = str(err or "")
        low = msg.lower()
        if (
            isinstance(err, urllib.error.URLError)
            or "nodename nor servname" in low
            or "name or service not known" in low
            or "temporary failure in name resolution" in low
            or "timed out" in low
            or "connection refused" in low
        ):
            return "无法连接 GitHub Releases（当前离线或网络受限）"
        return msg or "更新检查失败"

    def _run_check_worker(self, trigger_auto_download: bool, force: bool = True) -> None:
        with self._lock:
            include_pre = bool(self._settings.get("include_prerelease", False))
            url = self._resolve_feed_url(include_pre)

        should_auto_download = False
        try:
            raw = self._http_get_bytes(url, timeout=API_TIMEOUT_SEC, accept="application/vnd.github+json")
            payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as err:
            # 仓库尚未发布正式 Release 时 GitHub /releases/latest 返回 404，按已是最新处理
            if err.code == 404 and "/releases/latest" in url:
                with self._lock:
                    self._clear_release()
                    self._settings["last_checked_at"] = time.time()
                    self._save_settings()
                    self._status = "up_to_date"
                    self._no_releases_yet = True
                    self._error = ""
                return
            with self._lock:
                self._status = "error" if force else "idle"
                self._error = f"HTTP {err.code}: {err.reason}" if force else ""
            return
        except Exception as err:
            with self._lock:
                # 启动静默检查遇到离线/无网时保持 idle，不弹出刺眼报错；用户手动点击“检查更新”时展示清晰中文提示
                if not force:
                    self._status = "idle"
                    self._error = ""
                else:
                    self._status = "error"
                    self._error = self._format_network_error(err)
            return

        rel = self._pick_release_from_payload(payload, include_pre)
        if not rel:
            with self._lock:
                self._clear_release()
                self._settings["last_checked_at"] = time.time()
                self._save_settings()
                self._status = "up_to_date"
                self._no_releases_yet = True
                self._error = ""
            return

        latest_ver = normalize_version(str(rel.get("tag_name") or rel.get("name") or ""))
        if not latest_ver or parse_semver(latest_ver) is None:
            with self._lock:
                self._status = "error"
                self._error = f"Invalid release version tag: {rel.get('tag_name')}"
            return

        release_summary = {
            "version": latest_ver,
            "tag_name": str(rel.get("tag_name") or f"v{latest_ver}"),
            "name": str(rel.get("name") or f"VibeDoc v{latest_ver}"),
            "body": str(rel.get("body") or "").strip(),
            "published_at": str(rel.get("published_at") or ""),
            "prerelease": _is_prerelease(rel),
            "html_url": str(rel.get("html_url") or f"https://github.com/{self.repo}/releases/tag/v{latest_ver}"),
        }

        has_update = is_newer_version(latest_ver, self.current_version)
        assets = rel.get("assets") if isinstance(rel.get("assets"), list) else []
        matched_raw, checksum_raw = select_release_asset(assets, self.platform_info) if has_update else (None, None)

        matched_asset: Optional[Dict[str, Any]] = None
        expected_sha256 = ""
        if matched_raw:
            matched_asset = {
                "name": str(matched_raw.get("name") or ""),
                "size": int(matched_raw.get("size") or 0),
                "download_url": str(matched_raw.get("browser_download_url") or ""),
                "content_type": str(matched_raw.get("content_type") or "application/octet-stream"),
            }
            expected_sha256 = _extract_asset_digest(matched_raw)
            if not expected_sha256 and checksum_raw:
                sum_url = str(checksum_raw.get("browser_download_url") or "")
                if sum_url and is_allowed_update_url(sum_url, self._allowed_loopback_origin):
                    try:
                        sum_bytes = self._http_get_bytes(sum_url, timeout=API_TIMEOUT_SEC)
                        sums = parse_sha256sums(sum_bytes.decode("utf-8", errors="replace"))
                        expected_sha256 = (
                            sums.get(matched_asset["name"])
                            or sums.get(matched_asset["name"].lower())
                            or ""
                        )
                    except Exception:
                        pass

        already_ready = False
        actual_sha = ""
        verified = False
        dest_str = ""
        existing_size = 0
        if matched_asset:
            try:
                dest = self._resolve_target_file(latest_ver, matched_asset["name"])
                already_ready, actual_sha, verified = self._check_existing_download(
                    dest, expected_sha256, matched_asset["size"]
                )
                if already_ready:
                    dest_str = str(dest)
                    existing_size = dest.stat().st_size
            except Exception:
                already_ready = False

        with self._lock:
            self._clear_release()
            # The user may have left the preview channel during the network request.
            if release_summary["prerelease"] and not self._settings["include_prerelease"]:
                self._status = "idle"
                return
            self._settings["last_checked_at"] = time.time()
            self._save_settings()
            self._latest_release = release_summary
            self._matched_asset = matched_asset
            self._expected_sha256 = expected_sha256
            self._error = ""

            if not has_update:
                self._status = "up_to_date"
            elif already_ready:
                self._status = "downloaded"
                self._downloaded_path = dest_str
                self._sha256_actual = actual_sha
                self._sha256_verified = verified
                self._downloaded_bytes = existing_size
                self._total_bytes = matched_asset["size"] or existing_size
                self._progress_pct = 100.0
            else:
                self._status = "available"
                self._total_bytes = matched_asset["size"] if matched_asset else 0

                is_skipped = self._settings.get("skipped_version", "") == latest_ver
                if (
                    trigger_auto_download
                    and self._settings.get("auto_download", True)
                    and matched_asset is not None
                    and not is_skipped
                ):
                    should_auto_download = True

        if should_auto_download:
            self.start_download(async_mode=True)

    def start_download(self, async_mode: bool = True) -> Dict[str, Any]:
        with self._lock:
            if self._status == "downloading":
                return self.get_status()
            if not self._latest_release or not self._matched_asset:
                return {"ok": False, "error": "No downloadable update asset available for this platform"}

            url = self._matched_asset["download_url"]
            if not is_allowed_update_url(url, self._allowed_loopback_origin):
                self._status = "error"
                self._error = f"Blocked untrusted download URL: {url}"
                return self.get_status()

            version = self._latest_release["version"]
            asset_name = self._matched_asset["name"]
            expected_size = int(self._matched_asset.get("size") or 0)
            expected_sha = self._expected_sha256

            dest = self._resolve_target_file(version, asset_name)
            already_ready, actual_sha, verified = self._check_existing_download(dest, expected_sha, expected_size)
            if already_ready:
                self._status = "downloaded"
                self._downloaded_path = str(dest)
                self._sha256_actual = actual_sha
                self._sha256_verified = verified
                self._downloaded_bytes = dest.stat().st_size
                self._total_bytes = expected_size or self._downloaded_bytes
                self._progress_pct = 100.0
                self._speed_bps = 0
                self._error = ""
                return self.get_status()

            self._cancel_event.clear()
            self._status = "downloading"
            self._error = ""
            self._downloaded_path = ""
            self._sha256_actual = ""
            self._sha256_verified = False
            self._downloaded_bytes = 0
            self._total_bytes = expected_size
            self._progress_pct = 0.0
            self._speed_bps = 0
            self._download_started_at = time.time()

        if async_mode:
            t = threading.Thread(
                target=self._run_download_worker,
                args=(url, dest, expected_size, expected_sha),
                daemon=True,
                name="vibedoc-update-download",
            )
            with self._lock:
                self._download_thread = t
            t.start()
            return self.get_status()

        self._run_download_worker(url, dest, expected_size, expected_sha)
        return self.get_status()

    def _run_download_worker(
        self,
        url: str,
        dest: Path,
        expected_size: int,
        expected_sha256: str,
    ) -> None:
        part_path = dest.with_name(dest.name + ".part")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": f"VibeDoc/{self.current_version} ({self.platform_info['os']}; {self.platform_info['arch']})",
                    "Accept": "application/octet-stream",
                },
            )
            opener = self._build_opener()
            hasher = hashlib.sha256()
            downloaded = 0
            started = time.time()

            with opener.open(req, timeout=DOWNLOAD_TIMEOUT_SEC) as resp:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if cl and cl.isdigit() else expected_size
                with self._lock:
                    if total > 0:
                        self._total_bytes = total

                with part_path.open("wb") as out_f:
                    while True:
                        if self._cancel_event.is_set():
                            break
                        chunk = resp.read(DOWNLOAD_CHUNK_SIZE)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        elapsed = max(0.05, time.time() - started)
                        speed = int(downloaded / elapsed)
                        pct = (downloaded * 100.0 / total) if total > 0 else 0.0
                        with self._lock:
                            self._downloaded_bytes = downloaded
                            if total > 0:
                                self._total_bytes = total
                                self._progress_pct = min(99.9, pct)
                            self._speed_bps = speed

            if self._cancel_event.is_set():
                try:
                    if part_path.exists():
                        part_path.unlink()
                except OSError:
                    pass
                with self._lock:
                    self._status = "available"
                    self._downloaded_bytes = 0
                    self._progress_pct = 0.0
                    self._speed_bps = 0
                    self._error = ""
                return

            actual_sha = hasher.hexdigest().lower()
            verified = False
            if expected_sha256:
                if actual_sha != expected_sha256.lower():
                    try:
                        if part_path.exists():
                            part_path.unlink()
                    except OSError:
                        pass
                    with self._lock:
                        self._status = "error"
                        self._error = (
                            f"SHA-256 校验失败（文件可能已损坏或被篡改）："
                            f"expected {expected_sha256[:12]}…, got {actual_sha[:12]}…"
                        )
                        self._downloaded_bytes = 0
                        self._progress_pct = 0.0
                        self._speed_bps = 0
                    return
                verified = True

            os.replace(part_path, dest)
            with self._lock:
                self._status = "downloaded"
                self._downloaded_path = str(dest)
                self._sha256_actual = actual_sha
                self._sha256_verified = verified
                self._downloaded_bytes = downloaded
                self._total_bytes = max(downloaded, self._total_bytes)
                self._progress_pct = 100.0
                self._speed_bps = 0
                self._error = ""
        except Exception as err:
            try:
                if part_path.exists():
                    part_path.unlink()
            except OSError:
                pass
            with self._lock:
                self._status = "error"
                self._error = f"下载失败: {err}"
                self._speed_bps = 0

    def cancel_download(self) -> Dict[str, Any]:
        with self._lock:
            if self._status == "downloading":
                self._cancel_event.set()
            thread = self._download_thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        return self.get_status()

    def wait_for_background_tasks(self, timeout: float = 10.0) -> None:
        """供测试等待后台检查或下载线程结束。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                ct = self._check_thread
                dt = self._download_thread
            alive = False
            if ct and ct.is_alive():
                ct.join(timeout=0.05)
                alive = True
            if dt and dt.is_alive():
                dt.join(timeout=0.05)
                alive = True
            if not alive:
                return

    def open_downloaded_installer(
        self,
        reveal_only: bool = False,
        launcher: Optional[Callable[[Path, bool], None]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            raw_path = self._downloaded_path

        if not raw_path:
            return {"ok": False, "error": "尚未下载任何更新安装包"}

        target = Path(raw_path).resolve()
        updates_root = self.updates_dir.resolve()
        if not is_path_within(target, updates_root):
            return {"ok": False, "error": "拒绝打开更新目录之外的文件"}
        if not target.is_file():
            return {"ok": False, "error": "下载的安装包文件不存在，请重新下载"}
        if not _has_allowed_installer_suffix(target.name):
            return {"ok": False, "error": "不支持的安装包格式"}

        try:
            if launcher is not None:
                launcher(target, reveal_only)
            elif sys.platform == "darwin":
                cmd = ["/usr/bin/open", "-R", str(target)] if reveal_only else ["/usr/bin/open", str(target)]
                subprocess.Popen(cmd)
            elif sys.platform == "win32":
                if reveal_only:
                    subprocess.Popen(["explorer.exe", f"/select,{target}"])
                else:
                    os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                arg = str(target.parent) if reveal_only else str(target)
                subprocess.Popen(["xdg-open", arg])
        except Exception as err:
            return {"ok": False, "error": f"打开安装包失败: {err}"}

        return {
            "ok": True,
            "path": str(target),
            "reveal_only": bool(reveal_only),
        }
