# -*- coding: utf-8 -*-
"""
VibeDoc 极简桌面渲染编辑器主入口 (Zero-Dependency Python Backend + Desktop Window Launcher)

职责边界（面向最终发布的纯净核心版）：
- 仅包含 TXT / MD 文档加载、@AI:* 渲染解析、流程图目录生成与窗口化无损写回
- AI 协议验证与对抗实验已独立拆分至外部 `experiments/protocol_lab/` 目录
"""

import argparse
import errno
import hmac
import importlib
import json
import mimetypes
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import core.agent_runner
import core.backlog
import core.collab
import core.content_adapters
import core.flowchart_blueprint
import core.languages
import core.map_layout
import core.map_rules
import core.parser
import core.platform_utils
import core.project
import core.project_map
import core.protocol_import
import core.qc_preview
import core.remote_ssh
import core.review_service
import core.review_store
import core.updater
import core.watcher
import core.workspace_collab
from core.parser import parse_document, update_segment_in_document
from core.platform_utils import (
    configure_stdio_utf8,
    ensure_default_workspace,
    find_desktop_browser_command,
    get_app_version,
    get_state_file_path,
    is_packaged_runtime,
    is_path_within,
    is_safe_external_url,
    open_external_url,
    pick_folder_native,
    start_parent_watchdog,
)

configure_stdio_utf8()

# 显式注册前端关键 MIME 类型，避免部分 Windows 注册表将 .js 识别为 text/plain 导致脚本无法执行。
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("text/html", ".html")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("image/x-icon", ".ico")
mimetypes.add_type("application/json", ".json")

APP_VERSION = get_app_version(ROOT_DIR)
DEFAULT_WORKSPACE = ensure_default_workspace(ROOT_DIR)
STATE_FILE = get_state_file_path()
WATCH_MANAGER = core.watcher.CollabWatchManager()
AGENT_RUNNER = core.agent_runner.AgentRunnerManager()
UPDATE_MANAGER = core.updater.UpdateManager(APP_VERSION)
REMOTE_SSH_MANAGER = core.remote_ssh.RemoteSSHManager(ROOT_DIR)
REMOTE_AGENT_MODE = False


def _reload_modules(*mods):
    """开发模式下热重载核心模块；打包发行或远端代理模式下跳过，避免只读/远程环境额外开销。"""
    if is_packaged_runtime() or REMOTE_AGENT_MODE:
        return
    for mod in mods:
        importlib.reload(mod)


def _load_saved_workspace() -> Path:
    try:
        if STATE_FILE.exists():
            saved = Path(STATE_FILE.read_text(encoding="utf-8").strip()).expanduser().resolve()
            if saved.exists() and saved.is_dir():
                if is_packaged_runtime() and saved == ROOT_DIR:
                    return DEFAULT_WORKSPACE
                return saved
    except Exception:
        pass
    return DEFAULT_WORKSPACE


def _save_active_workspace(p: Path):
    WORKSPACE_STATE["dir"] = p.resolve()
    if REMOTE_AGENT_MODE:
        return
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(str(p.resolve()), encoding="utf-8")
    except Exception:
        pass


WORKSPACE_STATE = {
    "dir": _load_saved_workspace(),
}


def get_active_workspace() -> Path:
    return WORKSPACE_STATE["dir"].resolve()


def get_active_review_service() -> core.review_service.ReviewService:
    return core.review_service.get_review_service(get_active_workspace())


def _map_scope(ws_dir, repo):
    """Resolve the source visibility without scanning a mutable working tree."""
    can_include_app = ws_dir == ROOT_DIR and not is_packaged_runtime() and not REMOTE_AGENT_MODE
    return can_include_app, can_include_app and repo


def _map_inventory(ws_dir, repo):
    """Use the same visibility and completeness rules for all map snapshots."""
    can_include_app, full = _map_scope(ws_dir, repo)
    stats = {"truncated": False}
    files = core.project.scan_workspace_files(
        ws_dir, DEFAULT_WORKSPACE, max_depth=12, map_stats=stats, include_app=full)
    return files, stats, can_include_app, full


def _map_layout_context():
    """Keep the desktop's canvas preferences local, including for remote workspaces."""
    remote = REMOTE_SSH_MANAGER.get_active_session_public()
    path = str(remote["remote_path"]) if remote else str(get_active_workspace())
    can_expand = not remote and Path(path) == ROOT_DIR and not is_packaged_runtime()
    return {
        "workspace_path": path,
        "layout_id": core.map_layout.layout_id(path, remote),
        "remote_session": remote["session_id"] if remote else "",
    }, can_expand


def safe_resolve_workspace_path(rel_path: str) -> Path:
    """安全解析当前激活项目文件夹内的文件相对路径"""
    ws_dir = get_active_workspace()
    target = (ws_dir / rel_path).resolve()
    if not is_path_within(target, ws_dir):
        raise ValueError("Access outside active workspace is forbidden")
    return target


UI_DIR = ROOT_DIR / "ui"


def safe_resolve_ui_path(rel_path: str) -> Path:
    """
    安全解析 VibeDoc 自身 ui/ 静态资源路径。
    rel_path 为 /ui/ 之后的部分；边界是 ui/ 目录本身（而非整个应用根目录），
    防止 /ui/../app.py、/ui/../.vibedoc/... 读出源码与审查数据。
    """
    target = (UI_DIR / rel_path).resolve()
    if not is_path_within(target, UI_DIR):
        raise ValueError("Access outside ui/ is forbidden")
    return target


# 本机回环主机名。Host / Origin 头只接受这些名字（以及 --host 显式指定的地址），
# 用于阻断 DNS 重绑定与跨站请求伪造 (CSRF)。
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")
HUMAN_CONFIRM_ROUTES = frozenset({
    "/api/workspace/git/action",
    "/api/review/proposals/decision",
    "/api/review/proposals/apply",
    "/api/review/authorizations",
    "/api/review/authorizations/revoke",
})


def get_workspace_payload(preferred_file: str = "") -> dict:
    _reload_modules(core.languages, core.project, core.workspace_collab)
    ws_dir = get_active_workspace()
    files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
    profile = core.project.detect_project_profile(ws_dir, files, DEFAULT_WORKSPACE)
    profile["writable"] = os.access(ws_dir, os.W_OK)
    collab_index = core.workspace_collab.scan_workspace_collab_index(ws_dir, files)

    # 推荐初始打开的文件（优先 preferred_file -> 根目录 SKILL.md/README.md -> 子目录 SKILL.md -> README.md -> 首个 Markdown）
    initial_file = preferred_file if preferred_file in files else ""
    if not initial_file and files:
        for candidate in ("SKILL.md", "README.md", "examples/agent_workflow.md"):
            if candidate in files:
                initial_file = candidate
                break
        if not initial_file:
            skill_mds = [f for f in files if f.upper().endswith("/SKILL.MD") or f.upper() == "SKILL.MD"]
            if skill_mds:
                initial_file = skill_mds[0]
        if not initial_file:
            readmes = [f for f in files if f.upper().endswith("/README.MD") or f.startswith("docs/")]
            if readmes:
                initial_file = readmes[0]
        if not initial_file:
            initial_file = files[0]

    # 自动探测本机常用的项目/Skills 目录作为快捷入口
    presets = [
        {
            "label": "✨ VibeDoc 示例项目 (Default)",
            "label_zh": "✨ VibeDoc 示例项目 (默认)",
            "label_en": "✨ VibeDoc Workspace (Default)",
            "path": str(DEFAULT_WORKSPACE),
        },
    ]
    builtin_skills = Path.home() / ".gemini" / "antigravity" / "builtin" / "skills"
    if builtin_skills.exists():
        presets.append({
            "label": "🧩 Antigravity 内置 Skills 仓库",
            "label_zh": "🧩 Antigravity 内置 Skills 仓库 (~/.gemini/.../builtin/skills)",
            "label_en": "🧩 Antigravity Builtin Skills (~/.gemini/.../builtin/skills)",
            "path": str(builtin_skills),
        })
    user_skills = Path.home() / ".gemini" / "antigravity" / "skills"
    if user_skills.exists():
        presets.append({
            "label": "🧩 用户自定义 Skills 目录",
            "label_zh": "🧩 用户自定义 Skills 目录 (~/.gemini/antigravity/skills)",
            "label_en": "🧩 User Custom Skills (~/.gemini/antigravity/skills)",
            "path": str(user_skills),
        })

    return {
        "ok": True,
        "files": files,
        "workspace": profile,
        "initial_file": initial_file,
        "presets": presets,
        "file_meta": collab_index["files_meta"],
        "modules": collab_index["modules"],
        "edges": collab_index["edges"],
        "collab_summary": collab_index["summary"],
    }


MAX_JSON_BODY_BYTES = 20 * 1024 * 1024  # 20 MB


class _InvalidRequestError(ValueError):
    """结构化客户端请求错误（400 / 413 等），由外层路由统一转为 JSON 响应。"""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _edit_snapshot(rel_path: str, data: dict):
    """Accept both editor LF and original text, but bind the write to exact disk bytes."""
    service = get_active_review_service()
    if "expected_workspace" in data and data["expected_workspace"] != str(service.workspace_dir):
        raise _InvalidRequestError("document_conflict", "document_conflict", 409)
    try:
        _, _, _, meta = service._read_disk_snapshot(rel_path)
    except core.review_service.ReviewError as err:
        raise _InvalidRequestError(err.code, str(err), err.http_status) from err
    except OSError as err:
        raise _InvalidRequestError("read_failed", str(err), 404 if isinstance(err, FileNotFoundError) else 500) from err
    if not meta["encoding_supported"]:
        raise _InvalidRequestError("unsupported_encoding", meta["error"], 422)
    if (("expected_base_digest" in data and data["expected_base_digest"] != meta["byte_digest"])
            or ("expected_content" in data and data["expected_content"] not in (meta["text"], meta["normalized_text"]))):
        raise _InvalidRequestError("document_conflict", "document_conflict", 409)
    return service, meta


def _int_field(
    data: dict,
    key: str,
    default: int,
    lo: int = None,
    hi: int = None,
) -> int:
    """安全解析 JSON 对象中的整数字段，拒绝布尔值、非整数与越界值。"""
    if key not in data or data[key] is None or data[key] == "":
        return default
    raw = data[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise _InvalidRequestError(
            "invalid_request",
            f"字段 '{key}' 必须为整数 / Field '{key}' must be an integer",
            400,
        )
    try:
        val = int(raw.strip()) if isinstance(raw, str) else int(raw)
    except (ValueError, OverflowError):
        raise _InvalidRequestError(
            "invalid_request",
            f"字段 '{key}' 必须为整数 / Field '{key}' must be an integer",
            400,
        )
    if lo is not None and val < lo:
        raise _InvalidRequestError(
            "invalid_request",
            f"字段 '{key}' 不能小于 {lo} / Field '{key}' must be >= {lo}",
            400,
        )
    if hi is not None and val > hi:
        raise _InvalidRequestError(
            "invalid_request",
            f"字段 '{key}' 不能大于 {hi} / Field '{key}' must be <= {hi}",
            400,
        )
    return val


class VibeDocRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self._responded = True
        super().send_error(code, message=message, explain=explain)

    def _send_json(self, payload: dict, status: int = 200):
        self._responded = True
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _fail(self, error_code: str, error: str, status: int = 400):
        self._send_json({"ok": False, "error_code": error_code, "error": error}, status)

    def _reject_untrusted_request(self, is_post: bool) -> bool:
        """
        本地服务的请求来源守卫：任何网页都能向 127.0.0.1:<端口> 发请求，必须在路由前拦截。
        1. Host 必须是本机回环地址 + 当前端口 —— 阻断 DNS 重绑定（恶意域名解析到 127.0.0.1 后读取响应）。
        2. 若带 Origin，必须是本服务自身的 origin —— 阻断其他网站发起的跨站请求。
        3. POST 必须是 application/json —— 让跨站请求必须先过 CORS 预检；本服务不响应预检，
           因此 text/plain 等“简单请求”形式的 CSRF 无法再把 JSON 请求体送进来。
        被拦截时已写出 403/415 响应并返回 True。
        进程内直接构造处理器的单元测试没有 server（真实 socket 请求一定有），此时不做检查。
        """
        server = getattr(self, "server", None)
        if server is None:
            return False
        port = server.server_address[1]
        hosts = getattr(server, "vibedoc_allowed_hosts", LOOPBACK_HOSTS)
        allowed_hosts = {f"{h}:{port}" for h in hosts}
        if port == 80:
            allowed_hosts.update(hosts)

        host = (self.headers.get("Host") or "").strip().lower()
        if host not in allowed_hosts:
            self._send_json({
                "ok": False,
                "error_code": "forbidden_host",
                "error": "请求的 Host 不是本机 VibeDoc 服务 / Host header is not this local VibeDoc server",
            }, 403)
            return True

        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in {f"http://{h}" for h in allowed_hosts}:
            self._send_json({
                "ok": False,
                "error_code": "forbidden_origin",
                "error": "跨站请求已拒绝 / Cross-origin request rejected",
            }, 403)
            return True

        if is_post:
            content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                self._send_json({
                    "ok": False,
                    "error_code": "unsupported_media_type",
                    "error": "POST 请求必须使用 Content-Type: application/json / POST requires application/json",
                }, 415)
                return True

        expected_token = getattr(server, "vibedoc_remote_token", "")
        if expected_token:
            provided_token = (self.headers.get("X-VibeDoc-Agent-Token") or "").strip()
            if not provided_token or not hmac.compare_digest(provided_token, expected_token):
                self._send_json({
                    "ok": False,
                    "error_code": "forbidden_agent_token",
                    "error": "远端代理会话令牌缺失或无效 / Missing or invalid remote agent token",
                }, 403)
                return True
            server.vibedoc_last_activity = time.monotonic()
        return False

    def _verify_human_confirmation(self, route: str, data: dict):
        """
        桌面端原生人工确认通道守卫（安全待办第 4 条方案 3）：
        当后端由桌面壳以 --confirm-secret-stdin 启动时，高权限动作必须携带匹配的
        X-VibeDoc-Confirm-Secret（仅存在于桌面壳与后端内存，绝不暴露给网页 JS 或任何 HTTP 响应）。
        校验通过记录 host_actor='human_ui'；缺失或不匹配一律返回 403，不写入任何审查历史。
        未启用桌面确认密钥（独立 python3 app.py 浏览器模式）时保持向后兼容，如实记为 'local_api'。
        """
        requires_confirm = (
            route in HUMAN_CONFIRM_ROUTES
            or (route == "/api/lab/apply" and isinstance(data, dict) and data.get("confirmed") is True)
        )
        if not requires_confirm:
            return True, "local_api"
        server = getattr(self, "server", None)
        expected = getattr(server, "vibedoc_confirm_secret", "") if server is not None else ""
        if not expected:
            return True, "local_api"
        provided = (self.headers.get("X-VibeDoc-Confirm-Secret") or "").strip()
        if not provided or not hmac.compare_digest(provided, expected):
            self._fail(
                "human_confirmation_required",
                "此操作需在 VibeDoc 桌面应用的原生确认窗口中由人工确认 / Native desktop human confirmation required",
                403,
            )
            return False, ""
        return True, "human_ui"

    def _read_raw_body_bytes(self) -> bytes:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except (TypeError, ValueError):
            raise _InvalidRequestError("invalid_json_body", "无效的 Content-Length / Invalid Content-Length", 400)
        if length < 0:
            raise _InvalidRequestError("invalid_json_body", "无效的 Content-Length / Negative Content-Length", 400)
        if length > MAX_JSON_BODY_BYTES:
            raise _InvalidRequestError(
                "payload_too_large",
                f"请求体超过上限（最大 {MAX_JSON_BODY_BYTES // (1024 * 1024)} MB）/ Request body exceeds size limit",
                413,
            )
        return self.rfile.read(length) if length > 0 else b"{}"

    def _read_json_body(self) -> dict:
        body = self._read_raw_body_bytes().decode("utf-8")
        parsed = json.loads(body)
        if not isinstance(parsed, dict):
            raise ValueError("Request JSON body must be an object")
        return parsed

    def _send_proxied_response(self, status: int, headers: dict, body: bytes, enrich_remote: bool = False):
        content_type = headers.get("content-type", "application/json; charset=utf-8")
        out_body = body
        if enrich_remote and status == 200 and "application/json" in content_type.lower():
            try:
                payload = json.loads(body.decode("utf-8"))
                if isinstance(payload, dict):
                    payload["remote"] = REMOTE_SSH_MANAGER.get_active_session_public()
                    out_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    content_type = "application/json; charset=utf-8"
            except Exception:
                pass
        self._responded = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Content-Length", str(len(out_body)))
        self.end_headers()
        self.wfile.write(out_body)

    def do_GET(self):
        self._responded = False
        try:
            self._handle_get()
        except _InvalidRequestError as err:
            if not self._responded:
                self._fail(err.code, err.message, err.status)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            if not self._responded:
                self._fail("internal_error", "服务器内部错误 / Internal server error", 500)

    def _workspace_git(self, action, params):
        if REMOTE_AGENT_MODE or REMOTE_SSH_MANAGER.is_connected():
            return self._fail("git_local_only", "Git tools require a local workspace", 403)
        root = get_active_workspace()
        if params.get("workspace") != str(root):
            return self._fail("workspace_changed", "工作区已切换 / Workspace changed", 409)
        try:
            if action == "action":
                if not self._verify_human_confirmation("/api/workspace/git/action", params)[0]:
                    return
                from core.git_operations import perform
                result = perform(root, params)
            elif action == "status":
                from core.git_operations import status
                result = status(root)
            elif action == "tasks":
                from core.git_tasks import report
                result = report(core.review_service.get_review_service(root, reconcile_on_init=False))
            else:
                from core.git_history_view import graph, blame
                result = {"graph": graph, "blame": blame}[action](root, params)
            self._send_json({"ok": True, "workspace_path": str(root), **result})
        except core.review_service.ReviewError as err:
            self._send_json(err.to_payload(), err.http_status)

    def _get_map_git(self, route, params):
        """Local, read-only map requests, bound to one workspace per request."""
        if REMOTE_AGENT_MODE or REMOTE_SSH_MANAGER.is_connected():
            self._send_json({"ok": True, "workspace_path": "", "status": "remote"})
            return
        ws_dir = get_active_workspace()

        def send(result):
            self._send_json({"ok": True, "workspace_path": str(ws_dir), **result})

        if route.endswith("/history"):
            from core.git_snapshot import history
            values = params.get("offset", ["0"])
            offset = values[0]
            if len(values) != 1 or len(offset) > 5 or not offset.isascii() or not offset.isdecimal():
                return send({"status": "invalid_page"})
            return send(history(ws_dir, offset=int(offset)))

        from core.git_changes import changes
        target = params.get("path", [None])[0]
        token = params.get("binding", [None])[0]
        if (target is not None or token is not None) and (not target or not token):
            self._fail("missing_binding", "Expected both path and Git snapshot binding", 400)
            return
        repo = params.get("scope") == ["repo"]
        revisions = None
        if "before" in params or "after" in params:
            if any(len(params.get(k, [])) != 1 for k in ("before", "after")):
                return send({"status": "invalid_revision"})
            revisions = (params["before"][0], params["after"][0])
            _, full = _map_scope(ws_dir, repo)
            files = None
        else:
            files, stats, _, full = _map_inventory(ws_dir, repo)
            if stats["truncated"]:
                return send({"status": "incomplete"})
        return send(changes(ws_dir, files, examples_only=ws_dir == DEFAULT_WORKSPACE and not full,
                            path=target, binding=token, revisions=revisions,
                            architecture=target is None and params.get("architecture") == ["1"]))

    def _get_review_architecture(self, params):
        """Read only the revision held by the active workspace, never a caller-supplied source."""
        if REMOTE_AGENT_MODE or REMOTE_SSH_MANAGER.is_connected():
            self._send_json({"ok": True, "workspace_path": "", "architecture": {"status": "remote"}})
            return
        if any(len(params.get(key, [])) != 1 or not params[key][0].strip() for key in ("id", "binding")):
            self._fail("missing_revision", "Expected proposal ID and revision binding", 400)
            return
        scope = params.get("scope", ["workspace"])
        if scope not in (["workspace"], ["repo"]) or set(params) - {"id", "binding", "scope"}:
            self._fail("invalid_request", "Expected only a proposal ID, binding and map scope", 400)
            return
        ws_dir = get_active_workspace()
        files, stats, _, _ = _map_inventory(ws_dir, scope == ["repo"])
        try:
            service = core.review_service.get_review_service(ws_dir, reconcile_on_init=False)
            self._send_json(service.get_review_architecture(
                params["id"][0].strip(), params["binding"][0].strip(), files, truncated=stats["truncated"]))
        except core.review_service.ReviewError as err:
            self._send_json(err.to_payload(), err.http_status)

    def _handle_get(self):
        if self._reject_untrusted_request(is_post=False):
            return
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        qs = parse_qs(parsed_url.query)

        if route == "/" or route == "/index.html":
            self._serve_index_html(UI_DIR / "index.html")
            return

        if route.startswith("/ui/"):
            try:
                target = safe_resolve_ui_path(route[len("/ui/"):])
            except ValueError:
                self.send_error(404, "File Not Found")
                return
            if not target.is_file():
                self.send_error(404, "File Not Found")
                return
            self._serve_static(target)
            return

        if route == "/api/health":
            server = getattr(self, "server", None)
            self._send_json({
                "ok": True,
                "version": APP_VERSION,
                "platform": sys.platform,
                "packaged": is_packaged_runtime(),
                "pid": os.getpid(),
                "remote_agent": REMOTE_AGENT_MODE,
                "human_confirm_required": bool(getattr(server, "vibedoc_confirm_secret", "")) if server is not None else False,
                "remote": None if REMOTE_AGENT_MODE else REMOTE_SSH_MANAGER.get_active_session_public(),
            })
            return

        if route == "/api/fs/list_dirs":
            target_dir = qs.get("path", ["~"])[0]
            self._send_json(core.remote_ssh.list_local_directories(target_dir))
            return

        # =====================================================================
        # Remote-SSH 本地会话与隧道管理 API (GET /api/remote/*)
        # =====================================================================
        if route in ("/api/workspace/git/graph", "/api/workspace/git/blame",
                     "/api/workspace/git/status", "/api/workspace/git/tasks"):
            params = parse_qs(parsed_url.query, keep_blank_values=True)
            if any(len(values) != 1 for values in params.values()):
                return self._fail("invalid_params", "Repeated Git query parameter", 400)
            return self._workspace_git(route.rsplit("/", 1)[1], {k: v[0] for k, v in params.items()})

        if route in ("/api/workspace/project-map/git", "/api/workspace/project-map/git/history"):
            self._get_map_git(route, parse_qs(parsed_url.query, keep_blank_values=True))
            return

        if route == "/api/workspace/project-map/rules":
            self._project_rules(parsed_url.query)
            return

        if route == "/api/workspace/project-map/layout":
            self._project_layout()
            return

        if route == "/api/review/architecture/example":
            from core.review_architecture import example
            self._send_json(example())
            return

        if route == "/api/review/architecture":
            self._get_review_architecture(parse_qs(parsed_url.query, keep_blank_values=True))
            return

        if route.startswith("/api/remote/"):
            if REMOTE_AGENT_MODE:
                self._fail("forbidden_in_remote_agent", "远端代理不支持嵌套 Remote-SSH 管理接口", 403)
                return
            try:
                if route == "/api/remote/status":
                    self._send_json(REMOTE_SSH_MANAGER.get_status())
                    return
                if route == "/api/remote/hosts":
                    self._send_json(REMOTE_SSH_MANAGER.get_hosts_inventory())
                    return
            except core.remote_ssh.RemoteSSHError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            self._fail("not_found", "Unknown remote GET endpoint", 404)
            return

        if route == "/api/update/status":
            if REMOTE_AGENT_MODE:
                self._fail("forbidden_in_remote_agent", "远端代理不支持软件更新接口", 403)
                return
            self._send_json(UPDATE_MANAGER.get_status())
            return

        # 当本地已建立 Remote-SSH 活跃会话时，将全部工作区/文档/审查/Lab/蓝图/资产 GET 请求透明反代到远端
        if not REMOTE_AGENT_MODE and route.startswith("/api/") and REMOTE_SSH_MANAGER.is_connected():
            try:
                st, hdrs, raw = REMOTE_SSH_MANAGER.proxy_http("GET", self.path)
                self._send_proxied_response(
                    st,
                    hdrs,
                    raw,
                    enrich_remote=(route in ("/api/files", "/api/workspace")),
                )
            except core.remote_ssh.RemoteSSHError as err:
                self._send_json(err.to_payload(), err.http_status)
            return

        if route in ("/api/files", "/api/workspace"):
            payload = get_workspace_payload()
            if not REMOTE_AGENT_MODE:
                payload["remote"] = None
            self._send_json(payload)
            return

        if route == "/api/workspace/project-map/example":
            try:
                self._send_json(core.project_map.project_map_example(ROOT_DIR))
            except (OSError, ValueError, RuntimeError):
                self._fail("example_unavailable", "Bundled example unavailable", 404)
            return

        if route in ("/api/workspace/project-map", "/api/workspace/project-map/diff"):
            ws_dir = get_active_workspace()
            compare = route.endswith("/diff")
            if compare:
                pid = qs.get("id", [""])[0].strip()
                binding = qs.get("binding", [""])[0].strip()
                if not pid or not binding:
                    self._fail("missing_revision", "Expected proposal ID and revision binding", 400)
                    return
            files, stats, can_include_app, full = _map_inventory(ws_dir, qs.get("scope") == ["repo"])
            if compare:
                try:
                    service = core.review_service.get_review_service(ws_dir)
                    self._send_json(service.get_project_map_diff(
                        pid, binding, files, truncated=stats["truncated"]))
                except core.review_service.ReviewError as err:
                    self._send_json(err.to_payload(), err.http_status)
                return
            index = core.workspace_collab.scan_workspace_collab_index(ws_dir, files, map_stats=stats)
            python = core.project_map.build_project_map(ws_dir, files)
            fields = ("path", "module_id", "module_label", "lines", "tag_counts")
            self._send_json({
                "ok": True, "workspace_path": str(ws_dir), "can_include_app": can_include_app,
                "truncated": stats["truncated"], "python": python, "edges": index["edges"],
                "files": [{**{key: meta[key] for key in fields}, "language": meta["language"]["label"]}
                          for meta in index["files_meta"].values()],
            })
            return

        if route == "/api/workspace/graph":
            _reload_modules(core.languages, core.project, core.workspace_collab)
            ws_dir = get_active_workspace()
            files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
            self._send_json(core.workspace_collab.scan_workspace_collab_index(ws_dir, files))
            return

        if route == "/api/workspace/protocol/status":
            _reload_modules(core.languages, core.project, core.protocol_import)
            lang_mode = qs.get("lang", ["bilingual"])[0].strip() or "bilingual"
            sync_mode = qs.get("sync_mode", ["pointer"])[0].strip() or "pointer"
            include_diff = qs.get("diff", ["0"])[0].strip() in ("1", "true", "yes")
            out = core.protocol_import.inspect_workspace_protocol(
                get_active_workspace(),
                lang_mode=lang_mode,
                sync_mode=sync_mode,
                include_diff=include_diff,
            )
            self._send_json(out)
            return

        if route == "/api/asset":
            rel_path = qs.get("path", [""])[0].strip()
            doc_path = qs.get("doc", [""])[0].strip()
            if not rel_path:
                self._fail("missing_asset_path", "Missing asset path", 400)
                return
            ws_dir = get_active_workspace()
            candidates = []
            if doc_path and "/" in doc_path:
                doc_dir = doc_path.rsplit("/", 1)[0]
                candidates.append(f"{doc_dir}/{rel_path}")
            candidates.append(rel_path)
            for cand in candidates:
                try:
                    target = safe_resolve_workspace_path(cand)
                    if target.exists() and target.is_file():
                        self._serve_static(target)
                        return
                except ValueError:
                    continue
            self._fail("asset_not_found", f"Asset not found: {rel_path}", 404)
            return

        if route == "/api/document":
            rel_path = qs.get("path", ["README.md"])[0]
            try:
                target = safe_resolve_workspace_path(rel_path)
            except ValueError as e:
                self._fail("forbidden_path", str(e), 403)
                return
            if not target.exists() or not target.is_file():
                self._fail("file_not_found", f"File not found: {rel_path}", 404)
                return
            _reload_modules(core.languages, core.parser)
            raw_bytes = target.read_bytes()
            enc_info = core.content_adapters.inspect_raw_bytes(raw_bytes)
            raw_text = enc_info["text"] if enc_info["encoding_supported"] else raw_bytes.decode("utf-8", errors="replace")
            parsed = core.parser.parse_document(raw_text, filename=rel_path)
            self._send_json({
                "path": rel_path,
                "raw_text": raw_text,
                "parsed": parsed,
                "base_digest": enc_info["byte_digest"],
                "encoding": enc_info["encoding"],
                "has_bom": enc_info["has_bom"],
                "newline_style": enc_info["newline_style"],
                "encoding_supported": enc_info["encoding_supported"],
                "encoding_error": enc_info["error"],
            })
            return

        # =====================================================================
        # 统一变更审查 API (/api/review/*)
        # =====================================================================
        if route == "/api/review/capabilities":
            self._send_json(get_active_review_service().get_capabilities())
            return

        if route == "/api/review/proposals":
            target_filter = qs.get("path", [""])[0].strip() or None
            svc = get_active_review_service()
            self._send_json({
                "ok": True,
                "proposals": svc.list_proposals(target_path=target_filter),
                "authorizations": svc.list_task_authorizations(active_only=False),
            })
            return

        if route == "/api/review/proposal":
            pid = qs.get("id", [""])[0].strip()
            if not pid:
                self._send_json({"ok": False, "error_code": "missing_proposal_id", "error": "Missing proposal id"}, 400)
                return
            try:
                self._send_json(get_active_review_service().get_proposal_detail(pid))
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
            return

        if route == "/api/review/impact":
            pid = qs.get("id", [""])[0].strip()
            binding = qs.get("binding", [""])[0].strip()
            if not pid or not binding:
                self._fail("missing_revision", "Expected proposal ID and revision binding", 400)
                return
            try:
                self._send_json(get_active_review_service().get_crossfile_impact(pid, binding))
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
            return

        if route == "/api/review/authorizations":
            active_only = qs.get("active_only", ["0"])[0].strip() in ("1", "true", "yes")
            self._send_json({
                "ok": True,
                "authorizations": get_active_review_service().list_task_authorizations(active_only=active_only),
            })
            return

        if route == "/api/review/history":
            target_filter = qs.get("path", [""])[0].strip() or None
            pid_filter = qs.get("proposal_id", [""])[0].strip() or None
            et_raw = qs.get("event_types", [""])[0].strip()
            event_types = [x.strip() for x in et_raw.split(",") if x.strip()] if et_raw else None
            try:
                limit = int(qs.get("limit", ["100"])[0])
            except ValueError:
                limit = 100
            self._send_json(
                get_active_review_service().get_history(
                    target_path=target_filter,
                    proposal_id=pid_filter,
                    event_types=event_types,
                    limit=limit,
                )
            )
            return

        if route == "/api/lab/watch/status":
            focus_file = qs.get("file", [""])[0].strip()
            payload = WATCH_MANAGER.poll(get_active_workspace(), DEFAULT_WORKSPACE, focus_file=focus_file or None)
            self._send_json(payload)
            return

        if route == "/api/lab/agent/presets":
            self._send_json({"ok": True, "presets": core.agent_runner.detect_agent_presets()})
            return

        if route == "/api/lab/agent/status":
            run_id = qs.get("run_id", [""])[0].strip() or None
            self._send_json(AGENT_RUNNER.get_status(run_id=run_id))
            return

        if route == "/api/backlog":
            _reload_modules(core.backlog)
            self._send_json(core.backlog.load_backlog(get_active_workspace()))
            return

        if route == "/api/backlog/export":
            _reload_modules(core.backlog)
            lang = qs.get("lang", ["zh"])[0].strip() or "zh"
            self._send_json(core.backlog.export_backlog_markdown(get_active_workspace(), lang=lang))
            return

        if route == "/api/flowchart/blueprints":
            _reload_modules(core.flowchart_blueprint)
            plan_id = qs.get("plan_id", [""])[0].strip() or None
            self._send_json(core.flowchart_blueprint.load_blueprints(get_active_workspace(), plan_id=plan_id))
            return

        if route == "/api/flowchart/file_symbols":
            _reload_modules(core.flowchart_blueprint)
            rel_path = qs.get("path", [""])[0].strip()
            out = core.flowchart_blueprint.list_file_bindable_blocks(get_active_workspace(), rel_path)
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/flowchart/export":
            _reload_modules(core.flowchart_blueprint)
            plan_id = qs.get("plan_id", [""])[0].strip() or None
            lang = qs.get("lang", ["zh"])[0].strip() or "zh"
            out = core.flowchart_blueprint.export_blueprint_markdown(get_active_workspace(), plan_id=plan_id, lang=lang)
            self._send_json(out, 200 if out.get("ok") else 404)
            return

        self._fail("not_found", "Not found", 404)

    def _project_rules(self, query, body=None):
        """Bind rule changes to the current local workspace and last observed revision."""
        if REMOTE_AGENT_MODE or REMOTE_SSH_MANAGER.is_connected():
            self._fail("rules_local_only", "Architecture rules require a local workspace", 403)
            return
        try:
            context, _ = _map_layout_context()
            if context["remote_session"]:
                self._fail("rules_local_only", "Architecture rules require a local workspace", 403)
                return
            if query:
                raise ValueError("Unexpected rule parameters")
            project_id = context["layout_id"]
            if body is None:
                saved = core.map_rules.load_rules(project_id)
            else:
                data = core.map_rules.decode(body)
                if (data.keys() != {"project_id", "revision", "rules"}
                        or not core.map_rules.is_digest(data["project_id"])):
                    raise ValueError("Invalid rule request")
                if data["project_id"] != project_id:
                    self._fail("rules_project_changed", "Project changed before rules were saved", 409)
                    return
                saved = core.map_rules.save_rules(project_id, data["revision"], data["rules"])
            self._send_json({"ok": True, "workspace_path": context["workspace_path"],
                             "project_id": project_id, **saved})
        except core.map_rules.RevisionConflict:
            self._fail("rules_changed", "Rules changed. Reload them before saving.", 409)
        except ValueError:
            self._fail("invalid_rules", "Invalid architecture rules", 400)
        except OSError:
            self._fail("rules_unavailable", "Cannot access local architecture rules", 500)

    def _project_layout(self, data=None):
        if REMOTE_AGENT_MODE:
            self._fail("forbidden_in_remote_agent", "Layouts are local desktop preferences", 403)
            return
        try:
            context, can_expand = _map_layout_context()
            key = context["layout_id"]
            if data is None:
                saved = core.map_layout.load_layout(key)
                if not can_expand:
                    saved["scope"] = "workspace"
                    saved["layouts"].pop("repo", None)
                self._send_json({"ok": True, **context, **saved})
                return
            if data.get("layout_id") != key:
                self._fail("layout_project_changed", "Project changed before the layout was saved", 409)
                return
            scope = data.get("scope")
            if scope not in ("workspace", "repo") or (scope == "repo" and not can_expand):
                raise ValueError("Invalid scope")
            core.map_layout.save_layout(key, scope, data.get("layout", ...))
            self._send_json({"ok": True, "layout_id": key, "scope": scope})
        except ValueError:
            self._fail("invalid_layout", "Invalid project map layout", 400)
        except OSError:
            self._fail("layout_unavailable", "Cannot access local layout settings", 500)

    def do_POST(self):
        self._responded = False
        try:
            self._handle_post()
        except _InvalidRequestError as err:
            if not self._responded:
                self._fail(err.code, err.message, err.status)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            if not self._responded:
                self._fail("internal_error", "服务器内部错误 / Internal server error", 500)

    def _handle_post(self):
        if self._reject_untrusted_request(is_post=True):
            return
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        if route == "/api/workspace/project-map/rules":
            self._project_rules(parsed_url.query, self._read_raw_body_bytes())
            return
        try:
            raw_body = self._read_raw_body_bytes()
            parsed_json = json.loads(raw_body.decode("utf-8"))
            if not isinstance(parsed_json, dict):
                raise ValueError("Request JSON body must be an object")
            data = parsed_json
        except _InvalidRequestError:
            raise
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as err:
            self._fail("invalid_json_body", f"无效的 JSON 请求体: {err}", 400)
            return

        if route == "/api/workspace/git/action":
            return self._workspace_git("action", data)

        if route in ("/api/workspace/project-map/git/preview", "/api/workspace/project-map/git/proposal",
                     "/api/workspace/project-map/git/definition"):
            if REMOTE_AGENT_MODE or REMOTE_SSH_MANAGER.is_connected():
                self._fail("git_local_only", "Git selection requires a local workspace", 403)
                return
            from core.git_changes import definition, selection
            ws_dir = get_active_workspace()
            files, stats, _, full = _map_inventory(ws_dir, data.get("scope") == "repo")
            if stats["truncated"]:
                self._fail("incomplete", "Incomplete Git inventory", 409)
                return
            try:
                examples_only = ws_dir == DEFAULT_WORKSPACE and not full
                if route.endswith("/definition"):
                    result = definition(ws_dir, files, data, examples_only=examples_only)
                else:
                    result = selection(ws_dir, files, data, examples_only=examples_only,
                                       propose=route.endswith("/proposal"))
                self._send_json({"ok": True, "workspace_path": str(ws_dir), **result})
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
            return

        if route == "/api/workspace/project-map/layout":
            self._project_layout(data)
            return

        # Remote-SSH 本地会话与隧道管理 API (POST /api/remote/*)
        if route.startswith("/api/remote/"):
            if REMOTE_AGENT_MODE:
                self._fail("forbidden_in_remote_agent", "远端代理不支持嵌套 Remote-SSH 管理接口", 403)
                return
            try:
                if route == "/api/remote/profiles/save":
                    self._send_json(REMOTE_SSH_MANAGER.save_profile(data))
                    return
                if route == "/api/remote/profiles/delete":
                    self._send_json(REMOTE_SSH_MANAGER.delete_profile(str(data.get("id", ""))))
                    return
                if route == "/api/remote/test":
                    out = REMOTE_SSH_MANAGER.test_connection(
                        host=str(data.get("host", "")),
                        user=str(data.get("user", "")),
                        port=_int_field(data, "port", 0, lo=0, hi=65535),
                        identity_file=str(data.get("identity_file", "")),
                        remote_path=str(data.get("remote_path", "~") or "~"),
                    )
                    self._send_json(out)
                    return
                if route == "/api/remote/trust_host":
                    raw_entries = data.get("raw_entries")
                    entries_list = [str(x) for x in raw_entries] if isinstance(raw_entries, list) else None
                    out = core.remote_ssh.trust_host_key(
                        host=str(data.get("host", "")),
                        port=_int_field(data, "port", 0, lo=0, hi=65535),
                        user=str(data.get("user", "")),
                        raw_entries=entries_list,
                    )
                    self._send_json(out)
                    return
                if route == "/api/remote/browse":
                    out = REMOTE_SSH_MANAGER.browse_remote_dir(
                        host=str(data.get("host", "")),
                        user=str(data.get("user", "")),
                        port=_int_field(data, "port", 0, lo=0, hi=65535),
                        identity_file=str(data.get("identity_file", "")),
                        path=str(data.get("path", "~") or "~"),
                    )
                    self._send_json(out)
                    return
                if route == "/api/remote/connect":
                    conn_out = REMOTE_SSH_MANAGER.connect(
                        host=str(data.get("host", "")),
                        user=str(data.get("user", "")),
                        port=_int_field(data, "port", 0, lo=0, hi=65535),
                        identity_file=str(data.get("identity_file", "")),
                        remote_path=str(data.get("remote_path", "~") or "~"),
                        profile_id=str(data.get("profile_id", "") or ""),
                        preview_url=str(data.get("preview_url", "") or ""),
                        reload_cmd=str(data.get("reload_cmd", "") or ""),
                        auto_refresh_preview=bool(data.get("auto_refresh_preview", True)),
                        port_forwards=data.get("port_forwards") if isinstance(data.get("port_forwards"), list) else None,
                    )
                    ws_st, _ws_hdrs, ws_raw = REMOTE_SSH_MANAGER.proxy_http("GET", "/api/workspace")
                    ws_payload = json.loads(ws_raw.decode("utf-8")) if ws_st == 200 else {"ok": False}
                    ws_payload["remote"] = conn_out["session"]
                    self._send_json({
                        "ok": True,
                        "session": conn_out["session"],
                        "workspace_payload": ws_payload,
                    })
                    return
                if route == "/api/remote/disconnect":
                    disc = REMOTE_SSH_MANAGER.disconnect()
                    local_ws = get_workspace_payload()
                    local_ws["remote"] = None
                    self._send_json({
                        "ok": True,
                        "disconnected": disc["disconnected"],
                        "workspace_payload": local_ws,
                    })
                    return
                if route == "/api/remote/switch_path":
                    out = REMOTE_SSH_MANAGER.switch_remote_workspace(str(data.get("path", "")))
                    self._send_json(out)
                    return
                if route == "/api/remote/forwards/add":
                    out = REMOTE_SSH_MANAGER.add_port_forward(
                        remote_port=_int_field(data, "remote_port", 0, lo=1, hi=65535),
                        local_port=_int_field(data, "local_port", 0, lo=0, hi=65535),
                        remote_host=str(data.get("remote_host", "127.0.0.1") or "127.0.0.1"),
                        label=str(data.get("label", "") or ""),
                    )
                    self._send_json(out)
                    return
                if route == "/api/remote/forwards/remove":
                    out = REMOTE_SSH_MANAGER.remove_port_forward(str(data.get("forward_id", "")))
                    self._send_json(out)
                    return
                if route == "/api/remote/session/update":
                    out = REMOTE_SSH_MANAGER.update_session_settings(
                        preview_url=str(data["preview_url"]) if "preview_url" in data else None,
                        reload_cmd=str(data["reload_cmd"]) if "reload_cmd" in data else None,
                        auto_refresh_preview=bool(data["auto_refresh_preview"]) if "auto_refresh_preview" in data else None,
                    )
                    self._send_json(out)
                    return
                if route == "/api/remote/run_command":
                    out = REMOTE_SSH_MANAGER.run_remote_command(
                        command=str(data.get("command", "")),
                        timeout_sec=_int_field(data, "timeout_sec", 25, lo=3, hi=120),
                    )
                    self._send_json(out)
                    return
                self._fail("not_found", "Unknown remote POST endpoint", 404)
                return
            except core.remote_ssh.RemoteSSHError as err:
                self._send_json(err.to_payload(), err.http_status)
                return

        # 远端代理模式下屏蔽本机管理路由
        if REMOTE_AGENT_MODE and (
            route.startswith("/api/update/") or route in ("/api/open_external", "/api/workspace/pick")
        ):
            self._fail("forbidden_in_remote_agent", "远端代理不支持此本机桌面操作", 403)
            return

        # 桌面壳人工确认守卫：在本地处理与 Remote-SSH 反代之前统一拦截缺密钥的高权限请求
        confirm_ok, confirmed_actor = self._verify_human_confirmation(route, data)
        if not confirm_ok:
            return

        # 当本地处于活跃 Remote-SSH 会话时，透明反代所有非本机管理类 POST 路由到远端代理
        local_only_post = (
            route.startswith("/api/update/")
            or route in ("/api/open_external", "/api/workspace/pick", "/api/workspace/open")
        )
        if not REMOTE_AGENT_MODE and not local_only_post and REMOTE_SSH_MANAGER.is_connected():
            try:
                ct = self.headers.get("Content-Type", "application/json; charset=utf-8")
                st, hdrs, raw = REMOTE_SSH_MANAGER.proxy_http("POST", self.path, body=raw_body, content_type=ct)
                self._send_proxied_response(st, hdrs, raw)
            except core.remote_ssh.RemoteSSHError as err:
                self._send_json(err.to_payload(), err.http_status)
            return

        # =====================================================================
        # 统一变更审查 API (POST /api/review/*)
        # =====================================================================
        if route.startswith("/api/review/"):
            svc = get_active_review_service()
            try:
                if route == "/api/review/proposals":
                    # 不采信 HTTP 请求自报的 source_kind：经 HTTP 提交的提案一律记为未验证外部来源
                    claimed_src = str(data.get("source_kind", "")).strip()
                    meta = dict(data["metadata"]) if isinstance(data.get("metadata"), dict) else {}
                    if claimed_src:
                        meta["claimed_source_kind"] = claimed_src
                    out = svc.create_proposal(
                        target_path=str(data.get("target_path") or data.get("path") or ""),
                        candidate_text=data.get("candidate_text"),
                        field_updates=data.get("field_updates") if isinstance(data.get("field_updates"), dict) else None,
                        title=str(data.get("title", "")),
                        reason=str(data.get("reason", "")),
                        source_kind="external_unknown",
                        verified_by_host=False,
                        is_demo=bool(data.get("is_demo", False)),
                        task_auth_id=str(data.get("task_auth_id", "")).strip(),
                        policy_overrides=data.get("policy_overrides") if isinstance(data.get("policy_overrides"), dict) else None,
                        template_kind=str(data.get("template_kind", "")).strip() or None,
                        metadata=meta or None,
                        run_checks_now=bool(data.get("run_checks_now", True)),
                    )
                    self._send_json(out, 200)
                    return

                if route == "/api/review/fixtures":
                    # 由宿主服务端直接构建内置演示/验收夹具，前端不再自报 source_kind="demo_simulator"
                    kind = str(data.get("kind", "")).strip()
                    base_path = "examples/review_showcase/"
                    if kind in ("pbmc3k", "qc_cand1", "qc_cand2"):
                        is_public = kind == "pbmc3k"
                        cfg_path = base_path + ("pbmc3k/qc_config.json" if is_public else "qc_config.json")
                        csv_path = base_path + ("pbmc3k/qc_metrics.csv" if is_public else "qc_metrics_synthetic.csv")
                        if is_public:
                            updates = {"min_features": 500, "max_mito_pct": 10}
                            title = "PBMC3K 公开数据 · QC 阈值审查"
                            reason = "比较当前配置与候选阈值（至少 500 个基因、线粒体比例至多 10%），核对改变去留的细胞。"
                        elif kind == "qc_cand1":
                            updates = {"max_mito_pct": 10}
                            title = "合成 QC 候选 1：max_mito_pct 15 → 10"
                            reason = "合成验收夹具（第 9.5 节）：验证基线保留 4 → 候选保留 2，新增排除 S1/c3 与 S2/c2"
                        else:
                            updates = {"min_features": 0, "max_mito_pct": 12}
                            title = "合成 QC 候选 2：min_features=0, max_mito_pct=12（同数异集）"
                            reason = "合成验收夹具（第 9.6 节）：验证总数与各样本计数不变（仍为 4），但新增保留 S1/c1、新增排除 S1/c3"
                        out = svc.create_proposal(
                            target_path=cfg_path,
                            field_updates=updates,
                            title=title,
                            reason=reason,
                            source_kind="demo_simulator",
                            verified_by_host=True,
                            is_demo=True,
                            policy_overrides={
                                "json_schema_id": "qc_filter_v1",
                                "require_qc_preview": True,
                                "qc_metrics_path": csv_path,
                                "is_synthetic_fixture": not is_public,
                            },
                            run_checks_now=True,
                        )
                        out["fixture_csv_path"] = csv_path
                        self._send_json(out, 200)
                        return
                    if kind in ("py_compliant", "py_violation"):
                        py_path = base_path + "billing_service.py"
                        target = safe_resolve_workspace_path(py_path)
                        if not target.is_file():
                            self._fail("fixture_file_not_found", f"未找到演示文件: {py_path}", 404)
                            return
                        orig = target.read_text(encoding="utf-8", errors="replace")
                        if kind == "py_compliant":
                            cand = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.18, 2)")
                            title = "源码示例（合规）：调整 calculate_discount VIP 折扣"
                            reason = "仅修改 @AI:EDIT calculate_discount，保持全部 @AI:LOCK 与约束完整"
                        else:
                            cand = (
                                orig.replace("return False", "return True  # unauthorized LOCK tamper")
                                .replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.18, 2)")
                                .replace("[INVOICE]", "[OUT_OF_SCOPE]")
                            )
                            title = "源码示例（越界+LOCK 混合）：测试拦截与部分接受"
                            reason = "同时包含 @AI:EDIT 改动、@AI:LOCK 篡改与未授权越界改动；可在「变化」页取消越界组或一键恢复保护区"
                        out = svc.create_proposal(
                            target_path=py_path,
                            candidate_text=cand,
                            title=title,
                            reason=reason,
                            source_kind="demo_simulator",
                            verified_by_host=True,
                            is_demo=True,
                            run_checks_now=True,
                        )
                        self._send_json(out, 200)
                        return
                    if kind == "r_unsupported":
                        r_path = base_path + "analysis_script.R"
                        target = safe_resolve_workspace_path(r_path)
                        if not target.is_file():
                            self._fail("fixture_file_not_found", f"未找到演示文件: {r_path}", 404)
                            return
                        orig = target.read_text(encoding="utf-8", errors="replace")
                        cand = orig.replace("nrow(df)", "length(unique(df$cell_id))")
                        out = svc.create_proposal(
                            target_path=r_path,
                            candidate_text=cand,
                            title="R 脚本示例（A10）：验证非 Python 语法检查诚实显示不支持",
                            reason="展示行级差异，同时诚实标出 R 语法检查为 UNSUPPORTED",
                            source_kind="demo_simulator",
                            verified_by_host=True,
                            is_demo=True,
                            run_checks_now=True,
                        )
                        self._send_json(out, 200)
                        return
                    self._fail("unknown_fixture_kind", f"未知的演示夹具类型: {kind}", 400)
                    return

                if route == "/api/review/proposals/import":
                    out = svc.import_untrusted_proposal(data)
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/revise":
                    pid = str(data.get("proposal_id", "")).strip()
                    out = svc.revise_proposal(
                        pid,
                        candidate_text=data.get("candidate_text") if isinstance(data.get("candidate_text"), str) else None,
                        field_updates=data.get("field_updates") if isinstance(data.get("field_updates"), dict) else None,
                        selected_group_ids=data.get("selected_group_ids") if isinstance(data.get("selected_group_ids"), list) else None,
                        restore_protected=bool(data.get("restore_protected", False)),
                        rebase_on_disk=bool(data.get("rebase_on_disk", False)),
                        rebase_resolution=data.get("rebase_resolution"),
                        mutation_note=str(data.get("mutation_note", "")),
                        recheck=bool(data.get("recheck", False)),
                        allow_split_dependent=bool(data.get("allow_split_dependent", False)),
                    )
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/check":
                    pid = str(data.get("proposal_id", "")).strip()
                    out = svc.run_checks(pid, run_tests=bool(data.get("run_tests", False)))
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/policy":
                    pid = str(data.get("proposal_id", "")).strip()
                    patch = data.get("policy_patch") if isinstance(data.get("policy_patch"), dict) else {}
                    tpl = str(data.get("template_kind", "")).strip() or None
                    out = svc.update_proposal_policy(pid, patch, template_kind=tpl)
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/attach_auth":
                    pid = str(data.get("proposal_id", "")).strip()
                    aid = str(data.get("task_auth_id", "")).strip()
                    out = svc.attach_task_authorization(pid, aid)
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/preview_qc":
                    pid = str(data.get("proposal_id", "")).strip()
                    out = svc.compute_proposal_qc_preview(
                        pid,
                        metrics_csv_path=str(data.get("metrics_csv_path", "")).strip() or None,
                        baseline_csv_path=str(data.get("baseline_csv_path", "")).strip() or None,
                        is_synthetic_fixture=data.get("is_synthetic_fixture") if isinstance(data.get("is_synthetic_fixture"), bool) else None,
                    )
                    self._send_json(out, 200 if out.get("ok") else 422)
                    return

                if route == "/api/review/proposals/decision":
                    pid = str(data.get("proposal_id", "")).strip()
                    out = svc.record_decision(
                        pid,
                        expected_binding_digest=data.get("expected_binding_digest"),
                        decision=str(data.get("decision", "")).strip(),
                        reason=str(data.get("reason", "")),
                        waived_check_ids=data.get("waived_check_ids") if isinstance(data.get("waived_check_ids"), list) else None,
                        host_actor=confirmed_actor,
                    )
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/observation":
                    pid = str(data.get("proposal_id", "")).strip()
                    src = str(data.get("source_kind", "human")).strip()
                    if src == "rule":
                        self._fail(
                            "forbidden_observation_source",
                            "禁止经 HTTP 自报为确定性规则来源 (rule) / Cannot spoof deterministic 'rule' observation over HTTP",
                            400,
                        )
                        return
                    out = svc.record_observation(
                        pid,
                        source_kind=src,
                        facts=data.get("facts") if isinstance(data.get("facts"), list) else [],
                        interpretation=str(data.get("interpretation", "")),
                        uncertainties=data.get("uncertainties") if isinstance(data.get("uncertainties"), list) else [],
                        suggestions=data.get("suggestions") if isinstance(data.get("suggestions"), list) else [],
                    )
                    self._send_json(out, 200)
                    return

                if route == "/api/review/proposals/apply":
                    pid = str(data.get("proposal_id", "")).strip()
                    exp_rev = data.get("revision")
                    idem_key = str(data.get("idempotency_key", "")).strip()
                    # 绝不采信请求体中的 passed / approved / actor 字段；仅当桌面壳确认密钥校验通过才记为 human_ui
                    out = svc.apply_proposal(
                        pid,
                        expected_revision=int(exp_rev) if exp_rev is not None else None,
                        idempotency_key=idem_key,
                        host_actor=confirmed_actor,
                    )
                    self._send_json(out, 200)
                    return

                if route == "/api/review/authorizations":
                    paths = data.get("allowed_paths") if isinstance(data.get("allowed_paths"), list) else ["*"]
                    objs = data.get("allowed_objects") if isinstance(data.get("allowed_objects"), list) else ["*"]
                    auth = svc.create_task_authorization(
                        title=str(data.get("title", "")),
                        allowed_paths=[str(p) for p in paths],
                        allowed_objects=[str(o) for o in objs],
                        operation=str(data.get("operation", "apply_in_scope")).strip(),
                        policy_id=str(data.get("policy_id", "")).strip(),
                        policy_digest=str(data.get("policy_digest", "")).strip(),
                        expires_at=float(data["expires_at"]) if data.get("expires_at") is not None else None,
                        max_applies=int(data["max_applies"]) if data.get("max_applies") is not None else None,
                        reason=str(data.get("reason", "")),
                        host_actor=confirmed_actor,
                    )
                    self._send_json({"ok": True, "authorization": auth}, 200)
                    return

                if route == "/api/review/authorizations/revoke":
                    aid = str(data.get("auth_id", "")).strip()
                    auth = svc.revoke_task_authorization(aid, host_actor=confirmed_actor)
                    self._send_json({"ok": True, "authorization": auth}, 200)
                    return

                if route == "/api/review/revert":
                    rid = str(data.get("receipt_id", "")).strip()
                    out = svc.create_revert_proposal(rid, reason=str(data.get("reason", "")))
                    self._send_json(out, 200)
                    return

                self._send_json({"ok": False, "error_code": "unknown_review_endpoint", "error": f"Unknown route: {route}"}, 404)
                return
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            except (TypeError, ValueError) as err:
                self._send_json({"ok": False, "error_code": "invalid_request", "error": str(err)}, 400)
                return

        if route == "/api/workspace/open":
            raw_path = str(data.get("path", "")).strip()
            scope = str(data.get("scope", "") or "").strip().lower()
            if not raw_path:
                self._send_json({"ok": False, "error": "请输入有效的文件夹路径 / Empty folder path"}, 400)
                return
            if not REMOTE_AGENT_MODE and REMOTE_SSH_MANAGER.is_connected():
                if scope == "local" or raw_path.lower() in ("default", "@default", "@local"):
                    REMOTE_SSH_MANAGER.disconnect()
                else:
                    try:
                        out = REMOTE_SSH_MANAGER.switch_remote_workspace(raw_path)
                        self._send_json(out)
                    except core.remote_ssh.RemoteSSHError as err:
                        self._send_json(err.to_payload(), err.http_status)
                    return
            if raw_path.lower() in ("default", "@default", "@local"):
                _save_active_workspace(DEFAULT_WORKSPACE)
                payload = get_workspace_payload()
                if not REMOTE_AGENT_MODE:
                    payload["remote"] = None
                self._send_json(payload)
                return
            expanded = Path(os.path.expanduser(raw_path)).resolve()
            preferred_file = ""
            if expanded.is_file():
                preferred_file = expanded.name
                expanded = expanded.parent
            if not expanded.exists() or not expanded.is_dir():
                self._send_json({"ok": False, "error": f"目录不存在: {raw_path}"}, 404)
                return
            _save_active_workspace(expanded)
            payload = get_workspace_payload(preferred_file=preferred_file)
            if not REMOTE_AGENT_MODE:
                payload["remote"] = None
            self._send_json(payload)
            return

        if route == "/api/workspace/pick":
            cur_dir = str(get_active_workspace())
            status, picked_dir, err_msg = pick_folder_native(initial_dir=cur_dir)
            if status == "cancelled":
                self._send_json({"ok": False, "cancelled": True})
                return
            if status == "ok" and picked_dir is not None and picked_dir.is_dir():
                if REMOTE_SSH_MANAGER.is_connected():
                    REMOTE_SSH_MANAGER.disconnect()
                _save_active_workspace(picked_dir)
                payload = get_workspace_payload()
                payload["remote"] = None
                self._send_json(payload)
                return
            self._send_json({"ok": False, "error": err_msg or "Folder picker failed"}, 500)
            return

        if route == "/api/open_external":
            url = str(data.get("url", "")).strip()
            if not url:
                self._send_json({"ok": False, "error": "Empty URL"}, 400)
                return
            if not is_safe_external_url(url):
                self._send_json({
                    "ok": False,
                    "error_code": "unsupported_url_scheme",
                    "error": "只能打开 http(s) 或 mailto 链接 / Only http(s) and mailto links can be opened",
                }, 400)
                return
            try:
                open_external_url(url)
                self._send_json({"ok": True, "url": url})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 500)
            return

        if route == "/api/segment/update":
            try:
                rel_path = data["path"]
                if any(isinstance(data[key], bool) or not isinstance(data[key], (int, str))
                       for key in ("start_line", "end_line")):
                    raise ValueError("Line numbers must be integers")
                start_line = int(data["start_line"])
                end_line = int(data["end_line"])
                new_raw_text = data["new_raw_text"]
                if not isinstance(rel_path, str) or not isinstance(new_raw_text, str):
                    raise ValueError("Path and replacement must be strings")
            except (KeyError, TypeError, ValueError, OverflowError):
                self._send_json({
                    "ok": False,
                    "error": "区块更新参数无效 / Invalid block update parameters",
                }, 400)
                return

            svc, orig_meta = _edit_snapshot(rel_path, data)
            orig_text = orig_meta["text"]
            if not 1 <= start_line <= end_line <= len(orig_text.splitlines()):
                self._send_json({
                    "ok": False,
                    "error": "区块行范围无效 / Invalid block line range",
                }, 400)
                return

            # 保存前解析候选全文，并通过统一服务执行原子替换与历史记录。
            updated_text = update_segment_in_document(orig_text, start_line, end_line, new_raw_text)
            _reload_modules(core.languages, core.parser)
            parsed = core.parser.parse_document(updated_text, filename=rel_path)
            try:
                saved = svc.save_human_edit(
                    rel_path=rel_path,
                    new_text=updated_text,
                    channel="human_segment_save",
                    expected_base_digest=orig_meta["byte_digest"],
                    allow_create=False,
                    note=f"L{start_line}-L{end_line}",
                )
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            except OSError as error:
                self._send_json({
                    "ok": False,
                    "error_code": "write_failed",
                    "error": f"无法保存文件 / Cannot save file: {error}",
                }, 500)
                return
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": saved["raw_text"],
                "base_digest": saved["base_digest"],
                "receipt": saved["receipt"],
                "parsed": parsed,
            })
            return

        if route == "/api/document/save":
            rel_path = data.get("path")
            content = data.get("content")
            if not isinstance(rel_path, str) or not rel_path.strip() or not isinstance(content, str):
                self._send_json({"ok": False, "error_code": "invalid_save_payload", "error": "Invalid path or content"}, 400)
                return
            svc = get_active_review_service()
            if "expected_workspace" in data and data["expected_workspace"] != str(svc.workspace_dir):
                self._send_json({"ok": False, "error_code": "document_conflict", "error": "document_conflict"}, 409)
                return
            parsed = None
            if data.get("include_parsed") is True:
                _reload_modules(core.languages, core.parser)
                parsed = core.parser.parse_document(content, filename=rel_path)
            try:
                saved = svc.save_human_edit(
                    rel_path=rel_path,
                    new_text=content,
                    channel="human_raw_save",
                    expected_content=data.get("expected_content") if "expected_content" in data else None,
                    expected_base_digest=data.get("expected_base_digest") if "expected_base_digest" in data else None,
                    allow_create=bool(data.get("allow_create", False)),
                )
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            except OSError as err:
                self._send_json({"ok": False, "error_code": "write_failed", "error": f"Cannot save file: {err}"}, 500)
                return
            if parsed is not None:
                saved["parsed"] = parsed
            self._send_json(saved)
            return

        # =====================================================================
        # 人机协作实验室 API (/api/lab/*)
        # =====================================================================
        if route == "/api/lab/compile":
            rel_path = str(data.get("path", "")).strip()
            mode = str(data.get("mode", "hard")).strip()
            task = str(data.get("task", ""))
            options = data.get("options") if isinstance(data.get("options"), dict) else {}
            handoff_options = data.get("handoff_options") if isinstance(data.get("handoff_options"), dict) else None
            content = data.get("content")
            disk_text = None
            if rel_path:
                try:
                    target = safe_resolve_workspace_path(rel_path)
                    if target.exists() and target.is_file():
                        disk_text = target.read_text(encoding="utf-8-sig", errors="replace")
                except (ValueError, OSError) as err:
                    if content is None:
                        self._send_json({"ok": False, "error": str(err)}, 400)
                        return
            if content is None:
                if disk_text is None:
                    self._send_json({"ok": False, "error": f"File not found: {rel_path}"}, 404)
                    return
                content = disk_text
            _reload_modules(core.languages, core.parser, core.collab)
            payload = core.collab.compile_collab_packet(
                str(content),
                filename=rel_path or "document.txt",
                mode=mode,
                task=task,
                options=options,
                disk_text=disk_text,
                handoff_options=handoff_options,
            )
            self._send_json(payload)
            return

        if route == "/api/lab/sandbox/mutate":
            rel_path = str(data.get("path", "")).strip()
            action = str(data.get("action", "")).strip()
            if not rel_path or not action:
                self._send_json({"ok": False, "error": "Missing path or action"}, 400)
                return
            try:
                target = safe_resolve_workspace_path(rel_path)
                disk_text = target.read_text(encoding="utf-8-sig", errors="replace")
            except (ValueError, OSError) as err:
                self._send_json({"ok": False, "error": str(err)}, 400)
                return
            sandbox_text = data["content"] if isinstance(data.get("content"), str) else disk_text
            mode = str(data.get("mode", "hard")).strip()
            task = str(data.get("task", ""))
            options = data.get("options") if isinstance(data.get("options"), dict) else {}
            handoff_options = data.get("handoff_options") if isinstance(data.get("handoff_options"), dict) else None
            payload_args = data.get("payload") if isinstance(data.get("payload"), dict) else {}
            _reload_modules(core.languages, core.parser, core.collab)
            try:
                mutation = core.collab.mutate_boundary_sandbox(
                    sandbox_text, rel_path, action=action, payload=payload_args
                )
            except (KeyError, TypeError, ValueError) as err:
                self._send_json({"ok": False, "error": str(err)}, 400)
                return
            packet = core.collab.compile_collab_packet(
                mutation["new_content"],
                filename=rel_path,
                mode=mode,
                task=task,
                options=options,
                disk_text=disk_text,
                handoff_options=handoff_options,
            )
            self._send_json({
                "ok": True,
                "new_content": mutation["new_content"],
                "changed": mutation["changed"],
                "note_zh": mutation["note_zh"],
                "note_en": mutation["note_en"],
                "packet": packet,
            })
            return

        if route == "/api/lab/sandbox/apply":
            rel_path = str(data.get("path", "")).strip()
            new_content = data.get("new_content")
            confirmed = data.get("confirmed") is True
            if not rel_path or not isinstance(new_content, str):
                self._send_json({"ok": False, "error": "Invalid sandbox apply payload"}, 400)
                return
            if not confirmed:
                self._send_json({"ok": False, "error": "confirmation_required"}, 400)
                return
            svc, orig_meta = _edit_snapshot(rel_path, data)
            orig_text = orig_meta["normalized_text"]
            _reload_modules(core.languages, core.parser, core.collab)
            diff_report = core.collab.compute_boundary_diff(orig_text, new_content, filename=rel_path)
            parsed = core.parser.parse_document(new_content, filename=rel_path)
            try:
                saved = svc.save_human_edit(
                    rel_path=rel_path,
                    new_text=new_content,
                    channel="human_boundary_apply",
                    expected_base_digest=orig_meta["byte_digest"],
                    allow_create=False,
                    note="Lab boundary sandbox apply",
                )
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            except OSError as err:
                self._send_json({"ok": False, "error": f"Cannot save file: {err}"}, 500)
                return
            mode = str(data.get("mode", "hard")).strip()
            task = str(data.get("task", ""))
            options = data.get("options") if isinstance(data.get("options"), dict) else {}
            handoff_options = data.get("handoff_options") if isinstance(data.get("handoff_options"), dict) else None
            packet = core.collab.compile_collab_packet(
                new_content,
                filename=rel_path,
                mode=mode,
                task=task,
                options=options,
                disk_text=new_content,
                handoff_options=handoff_options,
            )
            receipt = {
                "receipt_id": saved["receipt"]["receipt_id"],
                "timestamp": int(time.time()),
                "path": rel_path,
                "before_hash": orig_meta["byte_digest"][:16],
                "after_hash": saved["base_digest"][:16],
                "added": diff_report["added"],
                "removed": diff_report["removed"],
                "preserved": diff_report["code_integrity"]["preserved"],
            }
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": saved["raw_text"],
                "base_digest": saved["base_digest"],
                "parsed": parsed,
                "packet": packet,
                "receipt": receipt,
            })
            return

        if route == "/api/lab/multifile/suggest":
            seed_path = str(data.get("seed_path", "")).strip()
            module_id = str(data.get("module_id", "")).strip()
            limit = _int_field(data, "limit", default=8, lo=1, hi=24)
            _reload_modules(core.languages, core.project, core.collab, core.workspace_collab)
            ws_dir = get_active_workspace()
            files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
            idx = core.workspace_collab.scan_workspace_collab_index(ws_dir, files)
            out = core.workspace_collab.suggest_multifile_working_set(
                idx, seed_path=seed_path, module_id=module_id, limit=max(1, min(limit, 24))
            )
            self._send_json(out)
            return

        if route == "/api/lab/multifile/compile":
            file_specs = data.get("files")
            if not isinstance(file_specs, list):
                self._send_json({"ok": False, "error": "Missing files array"}, 400)
                return
            mode = str(data.get("mode", "hard")).strip()
            task = str(data.get("task", ""))
            options = data.get("options") if isinstance(data.get("options"), dict) else {}
            handoff_options = data.get("handoff_options") if isinstance(data.get("handoff_options"), dict) else None
            _reload_modules(core.languages, core.parser, core.project, core.collab, core.workspace_collab)
            ws_dir = get_active_workspace()
            files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
            bundle = core.workspace_collab.compile_multifile_bundle(
                ws_dir,
                files,
                file_specs=file_specs,
                mode=mode,
                task=task,
                options=options,
                handoff_options=handoff_options,
            )
            self._send_json(bundle)
            return

        if route == "/api/lab/review":
            rel_path = str(data.get("path", "")).strip()
            candidate_text = data.get("candidate_text")
            if not isinstance(candidate_text, str):
                self._send_json({"ok": False, "error": "Missing candidate_text"}, 400)
                return
            original_text = data.get("original_text")
            if original_text is None:
                try:
                    target = safe_resolve_workspace_path(rel_path)
                    original_text = target.read_text(encoding="utf-8-sig", errors="replace")
                except (ValueError, OSError) as err:
                    self._send_json({"ok": False, "error": str(err)}, 400)
                    return
            auto_restore = bool(data.get("auto_restore_locks", False))
            _reload_modules(core.languages, core.parser, core.collab)
            report = core.collab.review_ai_proposal(
                str(original_text),
                candidate_text,
                filename=rel_path or "document.txt",
                auto_restore_locks=auto_restore,
            )
            self._send_json(report)
            return

        if route == "/api/lab/simulate":
            rel_path = str(data.get("path", "")).strip()
            scenario = str(data.get("scenario", "compliant")).strip()
            original_text = data.get("original_text")
            if original_text is None:
                try:
                    target = safe_resolve_workspace_path(rel_path)
                    original_text = target.read_text(encoding="utf-8-sig", errors="replace")
                except (ValueError, OSError) as err:
                    self._send_json({"ok": False, "error": str(err)}, 400)
                    return
            _reload_modules(core.languages, core.parser, core.collab)
            result = core.collab.simulate_ai_proposal(
                str(original_text), filename=rel_path or "document.txt", scenario=scenario
            )
            self._send_json(result)
            return

        if route == "/api/lab/apply":
            rel_path = str(data.get("path", "")).strip()
            candidate_text = data.get("candidate_text")
            auto_restore = bool(data.get("auto_restore_locks", False))
            if not rel_path or not isinstance(candidate_text, str):
                self._send_json({"ok": False, "error_code": "invalid_params", "error": "Invalid apply parameters"}, 400)
                return
            # 受管理 AI 候选应用必须提供基线版本，禁止缺少版本信息直接覆写（A11）
            if "expected_content" not in data and "expected_base_digest" not in data:
                self._send_json({
                    "ok": False,
                    "error_code": "missing_baseline_version",
                    "error": "受管理 AI 应用请求缺少基线版本信息 (expected_content 或 expected_base_digest)，请改用统一变更审查入口 /api/review/proposals",
                }, 409)
                return
            svc, orig_meta = _edit_snapshot(rel_path, data)
            orig_text = orig_meta["normalized_text"]
            _reload_modules(core.languages, core.parser, core.collab)
            legacy_review = core.collab.review_ai_proposal(
                orig_text, candidate_text.replace("\r\n", "\n"), filename=rel_path, auto_restore_locks=auto_restore
            )
            effective_cand = legacy_review["final_text"]
            try:
                # 统一经由 ReviewService 创建提案、执行严格检查（越界 Scope Drift 不可再靠 legacy passed=true 绕过）
                prop_detail = svc.create_proposal(
                    target_path=rel_path,
                    candidate_text=effective_cand,
                    expected_base_digest=orig_meta["byte_digest"],
                    title=f"Lab Apply: {Path(rel_path).name}",
                    reason=str(data.get("reason", "Applied via Lab Review")),
                    source_kind="agent_sandbox",
                    verified_by_host=True,
                    is_demo=data.get("is_demo") is True,
                    task_auth_id=str(data.get("task_auth_id", "")).strip(),
                    run_checks_now=True,
                )
                pid = prop_detail["proposal"]["proposal_id"]
                gate = prop_detail["gate"]
                # 若存在任何硬性阻塞项（LOCK/越界/语法/约束/只读观察任务），一律拦截
                if gate["blocking_reasons"]:
                    self._send_json({
                        "ok": False,
                        "error_code": "guardrail_blocked",
                        "error": gate["blocking_reasons"][0]["message_zh"],
                        "review": legacy_review,
                        "proposal": prop_detail,
                        "gate": gate,
                    }, 422)
                    return
                # 未有任务级授权时，仅当人工在宿主 UI 显式确认 (confirmed=True) 才签发修订级批准
                if not gate["can_apply"]:
                    if data.get("confirmed") is True:
                        svc.record_decision(
                            pid,
                            decision="approved",
                            reason="Lab desktop human confirmation" if confirmed_actor == "human_ui" else "Lab local API confirmation",
                            host_actor=confirmed_actor,
                        )
                    else:
                        self._send_json({
                            "ok": False,
                            "error_code": "approval_required",
                            "error": "尚待人工批准或有效任务授权（禁止通过 passed/approved 字段绕过）",
                            "review": legacy_review,
                            "proposal": prop_detail,
                            "gate": gate,
                        }, 422)
                        return
                applied = svc.apply_proposal(
                    pid,
                    idempotency_key=str(data.get("idempotency_key", "")).strip(),
                    host_actor=confirmed_actor,
                )
            except core.review_service.ReviewError as err:
                payload = err.to_payload()
                payload["review"] = legacy_review
                self._send_json(payload, err.http_status)
                return

            # Proposal detail normalizes line endings. Use the exact applied snapshot
            # so the returned text and digest describe the same version as /api/document.
            written = svc.store.read_snapshot_bytes(applied["receipt"]["after_snapshot_id"])
            final_text = written.decode("utf-8-sig") if written is not None else applied["proposal"]["candidate_text"]
            parsed = core.parser.parse_document(final_text, filename=rel_path)
            receipt = {
                "receipt_id": applied["receipt"]["receipt_id"],
                "proposal_id": applied["proposal"]["proposal"]["proposal_id"],
                "timestamp": int(time.time()),
                "path": rel_path,
                "before_hash": applied["receipt"]["before_digest"][:16],
                "after_hash": applied["receipt"]["after_digest"][:16],
                "auto_restored_locks": legacy_review["auto_restored_locks"],
                "diff_stats": legacy_review["diff_stats"],
            }
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": final_text,
                "base_digest": applied["receipt"]["after_digest"],
                "parsed": parsed,
                "review": legacy_review,
                "proposal": applied["proposal"],
                "receipt": receipt,
            })
            return

        if route == "/api/lab/add_constraint":
            rel_path = str(data.get("path", "")).strip()
            rule_text = str(data.get("rule_text", "")).strip()
            if not rel_path or not rule_text:
                self._send_json({"ok": False, "error": "Missing path or rule_text"}, 400)
                return
            svc, orig_meta = _edit_snapshot(rel_path, data)
            _reload_modules(core.languages, core.parser, core.collab)
            updated = core.collab.insert_constraint_block(orig_meta["normalized_text"], rel_path, rule_text)
            try:
                saved = svc.save_human_edit(
                    rel_path=rel_path,
                    new_text=updated,
                    channel="human_add_constraint",
                    expected_base_digest=orig_meta["byte_digest"],
                    allow_create=False,
                    note="Insert @AI:CONSTRAINT",
                )
            except core.review_service.ReviewError as err:
                self._send_json(err.to_payload(), err.http_status)
                return
            parsed = core.parser.parse_document(updated, filename=rel_path)
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": saved["raw_text"],
                "base_digest": saved["base_digest"],
                "receipt": saved["receipt"],
                "parsed": parsed,
            })
            return

        if route == "/api/lab/benchmarks":
            _reload_modules(core.collab)
            self._send_json(core.collab.run_lab_benchmarks())
            return

        # =====================================================================
        # 外部 AI 实时盯盘与轨迹回放 API (/api/lab/watch/*)
        # =====================================================================
        if route == "/api/lab/watch/start":
            focus_file = str(data.get("focus_file", "")).strip()
            label = str(data.get("label", "External AI (Codex / Agent)")).strip()
            payload = WATCH_MANAGER.start_session(
                get_active_workspace(), DEFAULT_WORKSPACE, focus_file=focus_file, label=label
            )
            self._send_json(payload)
            return

        if route == "/api/lab/watch/stop":
            focus_file = str(data.get("focus_file", "")).strip()
            payload = WATCH_MANAGER.stop_session(focus_file=focus_file or None)
            self._send_json(payload)
            return

        if route == "/api/lab/watch/restore_locks":
            rel_path = str(data.get("path", "")).strip()
            if not rel_path:
                self._send_json({"ok": False, "error": "Missing path"}, 400)
                return
            out = WATCH_MANAGER.restore_locks_for_file(
                get_active_workspace(),
                rel_path,
                expected_current_hash=str(data.get("expected_current_hash", "")).strip() or None,
            )
            status = 200 if out.get("ok") else (409 if out.get("error") == "document_conflict" else 400)
            self._send_json(out, status)
            return

        if route == "/api/lab/watch/revert":
            rel_path = str(data.get("path", "")).strip()
            step_num = _int_field(data, "step_num", default=0, lo=0, hi=100000)
            if not rel_path:
                self._send_json({"ok": False, "error": "Missing path"}, 400)
                return
            out = WATCH_MANAGER.revert_file_to_step(
                get_active_workspace(),
                rel_path,
                step_num=step_num,
                expected_current_hash=str(data.get("expected_current_hash", "")).strip() or None,
            )
            status = 200 if out.get("ok") else (409 if out.get("error") == "document_conflict" else 400)
            self._send_json(out, status)
            return

        if route == "/api/lab/watch/rebaseline":
            rel_path = str(data.get("path", "")).strip()
            if not rel_path:
                self._send_json({"ok": False, "error": "Missing path"}, 400)
                return
            out = WATCH_MANAGER.rebaseline_file(get_active_workspace(), rel_path)
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/lab/watch/codex_prompt":
            rel_path = str(data.get("path", "")).strip()
            task = str(data.get("task", ""))
            content = data.get("content")
            if content is None:
                try:
                    target = safe_resolve_workspace_path(rel_path)
                    content = target.read_text(encoding="utf-8", errors="replace")
                except (ValueError, OSError) as err:
                    self._send_json({"ok": False, "error": str(err)}, 400)
                    return
            prompt = core.watcher.build_external_agent_prompt(
                str(content), rel_path or "document.txt", workspace_path=str(get_active_workspace()), task=task
            )
            self._send_json({"ok": True, "prompt": prompt})
            return

        # =====================================================================
        # 方案 B：外部 CLI Agent 直连运行器与流式过程观测 (/api/lab/agent/*)
        # =====================================================================
        if route == "/api/lab/agent/start":
            rel_path = str(data.get("path", "")).strip()
            preset_id = str(data.get("preset_id", "builtin_demo")).strip()
            mode = str(data.get("mode", "sandbox")).strip()
            task = str(data.get("task", ""))
            custom_cmd = str(data.get("custom_cmd", ""))
            timeout_sec = _int_field(data, "timeout_sec", default=180, lo=1, hi=3600)
            task_auth_id = str(data.get("task_auth_id", "")).strip()
            if not rel_path:
                self._send_json({"ok": False, "error_code": "missing_path", "error": "Missing target file path"}, 400)
                return
            # 防止只读观察/仅提案任务绕过先审后写而切换到工作区直写模式（第 10.2 / 11.1 节）
            if mode.lower() == "workspace" and task_auth_id:
                auth = get_active_review_service().store.get_task_authorization(task_auth_id)
                if auth and (auth.get("scope") or {}).get("operation") in ("observe_only", "propose_only"):
                    self._send_json({
                        "ok": False,
                        "error_code": "observation_only_unauthorized",
                        "error": "只读观察/仅提案授权禁止启动工作区直写模式，请使用临时副本候选模式",
                    }, 403)
                    return
            # 若选择工作区直改模式且尚未开启事后文件观察，自动记录基线并开启事后观察（不宣称事前阻断）
            if mode.lower() == "workspace":
                cur_watch = WATCH_MANAGER.poll(get_active_workspace(), DEFAULT_WORKSPACE, focus_file=rel_path)
                if not cur_watch.get("active"):
                    WATCH_MANAGER.start_session(
                        get_active_workspace(), DEFAULT_WORKSPACE, focus_file=rel_path, label=f"Direct Workspace Run ({preset_id}, post-hoc)"
                    )
            out = AGENT_RUNNER.start_run(
                workspace_dir=get_active_workspace(),
                rel_path=rel_path,
                preset_id=preset_id,
                mode=mode,
                task=task,
                custom_cmd=custom_cmd,
                timeout_sec=timeout_sec,
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/lab/agent/cancel":
            run_id = str(data.get("run_id", "")).strip() or None
            out = AGENT_RUNNER.cancel_run(run_id=run_id)
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        # =====================================================================
        # 文件夹待定事项列表 API (/api/backlog/*)
        # =====================================================================
        if route == "/api/backlog/add":
            _reload_modules(core.backlog)
            out = core.backlog.add_item(
                get_active_workspace(),
                title=data.get("title", ""),
                category=data.get("category", "feature"),
                priority=data.get("priority", "medium"),
                status=data.get("status", "todo"),
                notes=data.get("notes", ""),
                linked_file=data.get("linked_file", ""),
                tags=data.get("tags", []),
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/backlog/update":
            _reload_modules(core.backlog)
            item_id = str(data.get("id", "")).strip()
            patch = {k: v for k, v in data.items() if k != "id"}
            out = core.backlog.update_item(get_active_workspace(), item_id, patch)
            status = 200 if out.get("ok") else (404 if "not found" in str(out.get("error", "")).lower() else 400)
            self._send_json(out, status)
            return

        if route == "/api/backlog/delete":
            _reload_modules(core.backlog)
            item_id = str(data.get("id", "")).strip()
            out = core.backlog.delete_item(get_active_workspace(), item_id)
            status = 200 if out.get("ok") else (404 if "not found" in str(out.get("error", "")).lower() else 400)
            self._send_json(out, status)
            return

        if route == "/api/backlog/reorder":
            _reload_modules(core.backlog)
            out = core.backlog.reorder_items(
                get_active_workspace(),
                ordered_ids=data.get("ordered_ids"),
                item_id=data.get("id"),
                direction=data.get("direction"),
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/backlog/clear_done":
            _reload_modules(core.backlog)
            out = core.backlog.clear_done_items(get_active_workspace())
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        # =====================================================================
        # 多视角流程图蓝图与双向骨架 API (/api/flowchart/*)
        # =====================================================================
        if route == "/api/flowchart/blueprints/create":
            _reload_modules(core.flowchart_blueprint)
            out = core.flowchart_blueprint.create_blueprint(
                get_active_workspace(),
                template=str(data.get("template", "architecture")),
                title=str(data.get("title", "")),
                lang=str(data.get("lang", "zh")),
                app_root_dir=DEFAULT_WORKSPACE,
                dsl=data.get("dsl") if isinstance(data.get("dsl"), str) else None,
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/flowchart/blueprints/save":
            _reload_modules(core.flowchart_blueprint)
            out = core.flowchart_blueprint.save_blueprint(
                get_active_workspace(),
                plan=data.get("plan") if isinstance(data.get("plan"), dict) else None,
                plan_id=str(data.get("plan_id", "")),
                dsl=data.get("dsl") if isinstance(data.get("dsl"), str) else None,
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/flowchart/blueprints/select":
            _reload_modules(core.flowchart_blueprint)
            out = core.flowchart_blueprint.set_active_blueprint(
                get_active_workspace(),
                plan_id=str(data.get("plan_id", "")),
            )
            self._send_json(out, 200 if out.get("ok") else 404)
            return

        if route == "/api/flowchart/blueprints/delete":
            _reload_modules(core.flowchart_blueprint)
            out = core.flowchart_blueprint.delete_blueprint(
                get_active_workspace(),
                plan_id=str(data.get("plan_id", "")),
            )
            self._send_json(out, 200 if out.get("ok") else 404)
            return

        if route == "/api/flowchart/dsl/parse":
            _reload_modules(core.flowchart_blueprint)
            dsl_text = data.get("dsl")
            if not isinstance(dsl_text, str):
                self._send_json({"ok": False, "error": "缺少 dsl 文本"}, 400)
                return
            base_plan = data.get("base_plan") if isinstance(data.get("base_plan"), dict) else None
            parsed = core.flowchart_blueprint.parse_dsl_to_plan(dsl_text, base_plan=base_plan)
            enriched = core.flowchart_blueprint.enrich_plan(get_active_workspace(), parsed["plan"])
            self._send_json({"ok": True, "warnings": parsed["warnings"], **enriched})
            return

        # =====================================================================
        # 软件内自动检查与自动下载更新 API (/api/update/*)
        # =====================================================================
        if route == "/api/update/settings":
            auto_start = bool(data.get("auto_start_if_available", True))
            patch = {k: v for k, v in data.items() if k != "auto_start_if_available"}
            out = UPDATE_MANAGER.update_settings(patch, auto_start_if_available=auto_start)
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/update/check":
            out = UPDATE_MANAGER.check_for_updates(
                force=bool(data.get("force", True)),
                async_mode=bool(data.get("async", False)),
                trigger_auto_download=bool(data.get("trigger_auto_download", True)),
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/update/download":
            out = UPDATE_MANAGER.start_download(async_mode=bool(data.get("async", True)))
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/update/cancel":
            out = UPDATE_MANAGER.cancel_download()
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/update/open":
            out = UPDATE_MANAGER.open_downloaded_installer(reveal_only=bool(data.get("reveal", False)))
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        # =====================================================================
        # 工作区 @AI:* 协议规范一键导入 API (/api/workspace/protocol/*)
        # =====================================================================
        if route == "/api/workspace/protocol/preview":
            _reload_modules(core.languages, core.project, core.protocol_import)
            raw_targets = data.get("targets")
            target_ids = [str(x) for x in raw_targets] if isinstance(raw_targets, list) else None
            lang_mode = str(data.get("lang", "bilingual") or "bilingual")
            sync_mode = str(data.get("sync_mode", "pointer") or "pointer")
            out = core.protocol_import.inspect_workspace_protocol(
                get_active_workspace(),
                lang_mode=lang_mode,
                sync_mode=sync_mode,
                target_ids=target_ids,
                include_diff=True,
            )
            self._send_json(out)
            return

        if route == "/api/workspace/protocol/apply":
            _reload_modules(core.languages, core.project, core.protocol_import)
            raw_targets = data.get("targets")
            target_ids = [str(x) for x in raw_targets] if isinstance(raw_targets, list) else None
            lang_mode = str(data.get("lang", "bilingual") or "bilingual")
            sync_mode = str(data.get("sync_mode", "pointer") or "pointer")
            out = core.protocol_import.apply_workspace_protocol(
                get_active_workspace(),
                target_ids=target_ids,
                lang_mode=lang_mode,
                sync_mode=sync_mode,
            )
            self._send_json(out, 200 if (out.get("ok") or out.get("partial_ok")) else 400)
            return

        if route == "/api/workspace/protocol/remove":
            _reload_modules(core.languages, core.project, core.protocol_import)
            raw_targets = data.get("targets")
            target_ids = [str(x) for x in raw_targets] if isinstance(raw_targets, list) else None
            lang_mode = str(data.get("lang", "bilingual") or "bilingual")
            sync_mode = str(data.get("sync_mode", "pointer") or "pointer")
            out = core.protocol_import.remove_workspace_protocol(
                get_active_workspace(),
                target_ids=target_ids,
                lang_mode=lang_mode,
                sync_mode=sync_mode,
            )
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        self._fail("not_found", "Unknown POST endpoint", 404)

    def _serve_index_html(self, filepath: Path):
        """输出入口 HTML 并自动为 /ui/*.css 与 /ui/*.js 附加文件 mtime 版本戳，避免 WKWebView/WebView2 样式旧缓存。"""
        if not filepath.exists():
            self.send_error(404, "File Not Found")
            return
        import re as _re

        html_text = filepath.read_text(encoding="utf-8")

        def _bust(match):
            attr = match.group(1)
            rel = match.group(2)
            asset_path = ROOT_DIR / rel.lstrip("/")
            try:
                ver = asset_path.stat().st_mtime_ns
            except OSError:
                ver = 0
            return f'{attr}="{rel}?v={ver}"'

        stamped = _re.sub(
            r'\b(href|src)="(/ui/[A-Za-z0-9._-]+\.(?:css|js))"',
            _bust,
            html_text,
        )
        content = stamped.encode("utf-8")
        self._responded = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _serve_static(self, filepath: Path):
        if not filepath.exists():
            self.send_error(404, "File Not Found")
            return
        mime, _ = mimetypes.guess_type(str(filepath))
        mime = mime or "application/octet-stream"
        content = filepath.read_bytes()
        self._responded = True
        self.send_response(200)
        is_text_mime = (
            mime.startswith("text/")
            or mime in ("application/javascript", "application/json", "image/svg+xml")
        )
        content_type = f"{mime}; charset=utf-8" if is_text_mime else mime
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True


def _find_native_windows_launcher() -> Path:
    for candidate in (ROOT_DIR / "VibeDoc.exe", ROOT_DIR.parent / "VibeDoc.exe"):
        if candidate.is_file():
            return candidate
    return Path("")


def launch_desktop_window(url: str):
    """优先启动平台原生桌面壳（macOS VibeDoc.app / Windows VibeDoc.exe），其次 PyWebView 或浏览器独立窗口。"""
    mac_app = ROOT_DIR / "VibeDoc.app"
    if sys.platform == "darwin" and mac_app.exists():
        subprocess.run(["/usr/bin/open", "-a", str(mac_app)], check=True)
        return

    if sys.platform == "win32":
        win_exe = _find_native_windows_launcher()
        if str(win_exe) and win_exe.is_file():
            subprocess.Popen([str(win_exe)])
            return

    try:
        import webview  # type: ignore
        webview.create_window("VibeDoc · 多语言架构渲染编辑器", url, width=1240, height=800)
        webview.start()
        return
    except ImportError:
        pass

    browser_cmd = find_desktop_browser_command(url, width=1240, height=800)
    if browser_cmd:
        subprocess.Popen(browser_cmd)
        return

    webbrowser.open(url)


def main():
    global REMOTE_AGENT_MODE
    parser = argparse.ArgumentParser(description="VibeDoc 极简 TXT/MD 渲染编辑器")
    parser.add_argument("--host", default="127.0.0.1", help="本地监听地址 (默认: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="本地服务端口 (默认: 8765)")
    parser.add_argument("--no-window", action="store_true", help="仅启动后台服务，不自动弹出桌面窗口")
    parser.add_argument("--parent-pid", type=int, default=0, help="桌面启动器父进程 PID（退出时自动关闭后端）")
    parser.add_argument("--workspace", default="", help="启动时直接激活指定工作区目录")
    parser.add_argument("--remote-agent", action="store_true", help="以 Remote-SSH 轻量远端代理模式运行")
    parser.add_argument("--confirm-secret-stdin", action="store_true", help="从 stdin 读取桌面壳一次性人工确认密钥")
    parser.add_argument("--exit-on-stdin-eof", action="store_true", help="当 stdin 关闭时自动优雅退出（防远端孤儿进程）")
    parser.add_argument("--idle-timeout", type=int, default=1800, help="远端代理无请求自动退出秒数（0 表示关闭）")
    args = parser.parse_args()

    confirm_secret = ""
    if args.confirm_secret_stdin and not args.remote_agent:
        raw_secret_line = sys.stdin.readline().strip()
        if raw_secret_line.startswith("CONFIRM_SECRET="):
            raw_secret_line = raw_secret_line[len("CONFIRM_SECRET="):].strip()
        if (
            not raw_secret_line
            or len(raw_secret_line) < 32
            or len(raw_secret_line) > 256
            or any(ch.isspace() or ord(ch) < 33 or ord(ch) > 126 for ch in raw_secret_line)
        ):
            print("Invalid or missing confirmation secret on stdin (--confirm-secret-stdin)", file=sys.stderr, flush=True)
            sys.exit(2)
        confirm_secret = raw_secret_line

    remote_token = ""
    if args.remote_agent:
        REMOTE_AGENT_MODE = True
        args.no_window = True
        args.host = "127.0.0.1"
        if args.port == 8765:
            args.port = 0
        env_token = os.environ.get("VIBEDOC_REMOTE_TOKEN", "").strip()
        if env_token:
            remote_token = env_token
        elif args.exit_on_stdin_eof:
            first_line = sys.stdin.readline().strip()
            if first_line.startswith("TOKEN="):
                remote_token = first_line[len("TOKEN="):].strip()
        if not remote_token:
            remote_token = secrets.token_hex(32)

    if args.workspace:
        ws_cand = Path(os.path.expanduser(args.workspace)).resolve()
        if ws_cand.exists() and ws_cand.is_dir():
            _save_active_workspace(ws_cand)
        elif args.remote_agent:
            print(f"Remote workspace directory not found: {args.workspace}", file=sys.stderr, flush=True)
            sys.exit(2)

    url = f"http://{args.host}:{args.port}"
    mac_app = ROOT_DIR / "VibeDoc.app"

    # 在 macOS 源码开发模式下，直接交由原生 VibeDoc.app 托管后端子进程与窗口生命周期
    if not args.no_window and sys.platform == "darwin" and mac_app.exists():
        launch_desktop_window(url)
        print(f"VibeDoc.app 已启动: {url}")
        return

    if not args.no_window and sys.platform == "win32":
        win_exe = _find_native_windows_launcher()
        if str(win_exe) and win_exe.is_file():
            subprocess.Popen([str(win_exe)])
            print(f"VibeDoc.exe 已启动: {url}")
            return

    try:
        server = ReusableHTTPServer((args.host, args.port), VibeDocRequestHandler)
    except OSError as exc:
        # A desktop launcher owns its backend process. A failed bind must be
        # visible to the launcher, even if a different process occupies the port.
        if exc.errno == errno.EADDRINUSE and not args.no_window:
            print(f"端口已占用，正在打开现有地址 {url} ...")
            launch_desktop_window(url)
            return
        service = "Remote-SSH 代理" if args.remote_agent else "VibeDoc 本地服务"
        port = args.port or "自动分配"
        print(f"{service}无法监听 {args.host}:{port} ({exc})", file=sys.stderr, flush=True)
        sys.exit(1)

    # Host / Origin 守卫允许的主机名：本机回环名 + 显式指定的具体监听地址（通配地址不放行任意 Host）。
    allowed_hosts = list(LOOPBACK_HOSTS)
    bind_host = (args.host or "").strip().lower()
    if bind_host and bind_host not in ("0.0.0.0", "::", "[::]"):
        allowed_hosts.append(f"[{bind_host}]" if ":" in bind_host and not bind_host.startswith("[") else bind_host)
    server.vibedoc_allowed_hosts = tuple(dict.fromkeys(allowed_hosts))
    if remote_token:
        server.vibedoc_remote_token = remote_token
        server.vibedoc_last_activity = time.monotonic()
    if confirm_secret:
        server.vibedoc_confirm_secret = confirm_secret

    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"

    if args.remote_agent:
        ws_now = get_active_workspace()
        ready_payload = {
            "vibedoc_agent_ready": True,
            "version": APP_VERSION,
            "port": actual_port,
            "pid": os.getpid(),
            "workspace": str(ws_now),
            "writable": os.access(ws_now, os.W_OK),
            "python": ".".join(map(str, sys.version_info[:3])),
            "hostname": socket.gethostname(),
        }
        print(json.dumps(ready_payload, ensure_ascii=False), flush=True)

        if args.exit_on_stdin_eof:
            def _stdin_eof_watchdog() -> None:
                try:
                    while True:
                        chunk = sys.stdin.read(1)
                        if chunk == "":
                            break
                except Exception:
                    pass
                server.shutdown()

            threading.Thread(target=_stdin_eof_watchdog, name="vibedoc-stdin-eof", daemon=True).start()

        if args.idle_timeout and args.idle_timeout > 0:
            idle_limit = max(30, int(args.idle_timeout))

            def _idle_watchdog() -> None:
                while True:
                    time.sleep(10)
                    last = getattr(server, "vibedoc_last_activity", time.monotonic())
                    if time.monotonic() - last > idle_limit:
                        server.shutdown()
                        return

            threading.Thread(target=_idle_watchdog, name="vibedoc-idle-watchdog", daemon=True).start()
    else:
        print(f"VibeDoc v{APP_VERSION} 服务已启动: {url}", flush=True)

    if args.parent_pid > 0:
        start_parent_watchdog(args.parent_pid, server.shutdown)

    if not args.no_window:
        threading.Timer(0.3, lambda: launch_desktop_window(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if not args.remote_agent:
            print("\nVibeDoc 已停止。")
    finally:
        REMOTE_SSH_MANAGER.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
