# -*- coding: utf-8 -*-
"""
VibeDoc 极简桌面渲染编辑器主入口 (Zero-Dependency Python Backend + Desktop Window Launcher)

职责边界（面向最终发布的纯净核心版）：
- 仅包含 TXT / MD 文档加载、@AI:* 渲染解析、流程图目录生成与窗口化无损写回
- AI 协议验证与对抗实验已独立拆分至外部 `experiments/protocol_lab/` 目录
"""

import argparse
import importlib
import json
import mimetypes
import os
import subprocess
import sys
import threading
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
import core.languages
import core.parser
import core.platform_utils
import core.project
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


def _reload_modules(*mods):
    """开发模式下热重载核心模块；打包发行模式下跳过，避免冻结/只读环境额外开销。"""
    if is_packaged_runtime():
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


def safe_resolve_workspace_path(rel_path: str) -> Path:
    """安全解析当前激活项目文件夹内的文件相对路径"""
    ws_dir = get_active_workspace()
    target = (ws_dir / rel_path).resolve()
    if not is_path_within(target, ws_dir):
        raise ValueError("Access outside active workspace is forbidden")
    return target


def safe_resolve_ui_path(rel_path: str) -> Path:
    """安全解析 VibeDoc 自身 ui/ 静态资源路径"""
    target = (ROOT_DIR / rel_path).resolve()
    if not is_path_within(target, ROOT_DIR):
        raise ValueError("Access outside app root is forbidden")
    return target


def get_workspace_payload(preferred_file: str = "") -> dict:
    _reload_modules(core.languages, core.project, core.workspace_collab)
    ws_dir = get_active_workspace()
    files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
    profile = core.project.detect_project_profile(ws_dir, files, DEFAULT_WORKSPACE)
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


class VibeDocRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args):
        pass

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        return json.loads(body)

    def do_GET(self):
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        qs = parse_qs(parsed_url.query)

        if route == "/" or route == "/index.html":
            self._serve_static(ROOT_DIR / "ui" / "index.html")
            return

        if route.startswith("/ui/"):
            target = safe_resolve_ui_path(route.lstrip("/"))
            self._serve_static(target)
            return

        if route == "/api/health":
            self._send_json({
                "ok": True,
                "version": APP_VERSION,
                "platform": sys.platform,
                "packaged": is_packaged_runtime(),
                "pid": os.getpid(),
            })
            return

        if route in ("/api/files", "/api/workspace"):
            self._send_json(get_workspace_payload())
            return

        if route == "/api/workspace/graph":
            _reload_modules(core.languages, core.project, core.workspace_collab)
            ws_dir = get_active_workspace()
            files = core.project.scan_workspace_files(ws_dir, DEFAULT_WORKSPACE)
            self._send_json(core.workspace_collab.scan_workspace_collab_index(ws_dir, files))
            return

        if route == "/api/asset":
            rel_path = qs.get("path", [""])[0].strip()
            doc_path = qs.get("doc", [""])[0].strip()
            if not rel_path:
                self.send_error(400, "Missing asset path")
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
            self.send_error(404, f"Asset not found: {rel_path}")
            return

        if route == "/api/document":
            rel_path = qs.get("path", ["README.md"])[0]
            try:
                target = safe_resolve_workspace_path(rel_path)
            except ValueError as e:
                self._send_json({"error": str(e)}, 403)
                return
            if not target.exists() or not target.is_file():
                self._send_json({"error": f"File not found: {rel_path}"}, 404)
                return
            _reload_modules(core.languages, core.parser)
            raw_text = target.read_text(encoding="utf-8", errors="replace")
            parsed = core.parser.parse_document(raw_text, filename=rel_path)
            self._send_json({
                "path": rel_path,
                "raw_text": raw_text,
                "parsed": parsed,
            })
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

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        data = self._read_json_body()

        if route == "/api/workspace/open":
            raw_path = str(data.get("path", "")).strip()
            if not raw_path:
                self._send_json({"ok": False, "error": "请输入有效的文件夹路径 / Empty folder path"}, 400)
                return
            if raw_path.lower() in ("default", "@default"):
                _save_active_workspace(DEFAULT_WORKSPACE)
                self._send_json(get_workspace_payload())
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
            self._send_json(get_workspace_payload(preferred_file=preferred_file))
            return

        if route == "/api/workspace/pick":
            cur_dir = str(get_active_workspace())
            status, picked_dir, err_msg = pick_folder_native(initial_dir=cur_dir)
            if status == "cancelled":
                self._send_json({"ok": False, "cancelled": True})
                return
            if status == "ok" and picked_dir is not None and picked_dir.is_dir():
                _save_active_workspace(picked_dir)
                self._send_json(get_workspace_payload())
                return
            self._send_json({"ok": False, "error": err_msg or "Folder picker failed"}, 500)
            return

        if route == "/api/open_external":
            url = str(data.get("url", "")).strip()
            if not url:
                self._send_json({"ok": False, "error": "Empty URL"}, 400)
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

            # 可选快照检查兼容旧弹窗，并阻止行内草稿覆盖已变化的文档或工作区。
            # Optional snapshot checks preserve legacy dialogs and prevent stale inline drafts from overwriting changed documents or workspaces.
            if ("expected_workspace" in data
                    and data["expected_workspace"] != str(get_active_workspace())):
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            try:
                target = safe_resolve_workspace_path(rel_path)
            except ValueError:
                self._send_json({
                    "ok": False,
                    "error": "文件路径超出当前工作区 / File path is outside the active workspace",
                }, 403)
                return
            try:
                orig_text = target.read_text(encoding="utf-8", errors="replace")
            except OSError as error:
                self._send_json({
                    "ok": False,
                    "error": f"无法读取文件 / Cannot read file: {error}",
                }, 404 if isinstance(error, FileNotFoundError) else 500)
                return
            if "expected_content" in data and data["expected_content"] != orig_text:
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            if not 1 <= start_line <= end_line <= len(orig_text.splitlines()):
                self._send_json({
                    "ok": False,
                    "error": "区块行范围无效 / Invalid block line range",
                }, 400)
                return

            # 保存前解析候选全文，使响应能直接恢复区块渲染。
            # Parse the candidate document before saving so the response can restore block rendering directly.
            updated_text = update_segment_in_document(orig_text, start_line, end_line, new_raw_text)
            _reload_modules(core.languages, core.parser)
            parsed = core.parser.parse_document(updated_text, filename=rel_path)
            try:
                target.write_text(updated_text, encoding="utf-8")
            except OSError as error:
                self._send_json({
                    "ok": False,
                    "error": f"无法保存文件 / Cannot save file: {error}",
                }, 500)
                return
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": updated_text,
                "parsed": parsed,
            })
            return

        if route == "/api/document/save":
            rel_path = data["path"]
            content = data["content"]
            target = safe_resolve_workspace_path(rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            self._send_json({"ok": True, "path": rel_path})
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
                        disk_text = target.read_text(encoding="utf-8", errors="replace")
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
                disk_text = target.read_text(encoding="utf-8", errors="replace")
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
            if "expected_workspace" in data and data["expected_workspace"] != str(get_active_workspace()):
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            try:
                target = safe_resolve_workspace_path(rel_path)
                orig_text = target.read_text(encoding="utf-8", errors="replace")
            except (ValueError, OSError) as err:
                self._send_json({"ok": False, "error": str(err)}, 400)
                return
            if "expected_content" in data and data["expected_content"] != orig_text:
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            _reload_modules(core.languages, core.parser, core.collab)
            diff_report = core.collab.compute_boundary_diff(orig_text, new_content, filename=rel_path)
            parsed = core.parser.parse_document(new_content, filename=rel_path)
            try:
                target.write_text(new_content, encoding="utf-8")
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
            import hashlib as _hl, time as _t
            receipt = {
                "timestamp": int(_t.time()),
                "path": rel_path,
                "before_hash": _hl.sha256(orig_text.encode("utf-8")).hexdigest()[:16],
                "after_hash": _hl.sha256(new_content.encode("utf-8")).hexdigest()[:16],
                "added": diff_report["added"],
                "removed": diff_report["removed"],
                "preserved": diff_report["code_integrity"]["preserved"],
            }
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": new_content,
                "parsed": parsed,
                "packet": packet,
                "receipt": receipt,
            })
            return

        if route == "/api/lab/multifile/suggest":
            seed_path = str(data.get("seed_path", "")).strip()
            module_id = str(data.get("module_id", "")).strip()
            limit = int(data.get("limit", 8))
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
                    original_text = target.read_text(encoding="utf-8", errors="replace")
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
                    original_text = target.read_text(encoding="utf-8", errors="replace")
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
                self._send_json({"ok": False, "error": "Invalid apply parameters"}, 400)
                return
            if "expected_workspace" in data and data["expected_workspace"] != str(get_active_workspace()):
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            try:
                target = safe_resolve_workspace_path(rel_path)
                orig_text = target.read_text(encoding="utf-8", errors="replace")
            except (ValueError, OSError) as err:
                self._send_json({"ok": False, "error": str(err)}, 400)
                return
            if "expected_content" in data and data["expected_content"] != orig_text:
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            _reload_modules(core.languages, core.parser, core.collab)
            review = core.collab.review_ai_proposal(
                orig_text, candidate_text, filename=rel_path, auto_restore_locks=auto_restore
            )
            if not review["passed"]:
                self._send_json({"ok": False, "error": "guardrail_blocked", "review": review}, 422)
                return
            final_text = review["final_text"]
            target.write_text(final_text, encoding="utf-8")
            parsed = core.parser.parse_document(final_text, filename=rel_path)
            import hashlib as _hl, time as _t
            receipt = {
                "timestamp": int(_t.time()),
                "path": rel_path,
                "before_hash": _hl.sha256(orig_text.encode("utf-8")).hexdigest()[:16],
                "after_hash": _hl.sha256(final_text.encode("utf-8")).hexdigest()[:16],
                "auto_restored_locks": review["auto_restored_locks"],
                "diff_stats": review["diff_stats"],
            }
            self._send_json({
                "ok": True,
                "path": rel_path,
                "raw_text": final_text,
                "parsed": parsed,
                "review": review,
                "receipt": receipt,
            })
            return

        if route == "/api/lab/add_constraint":
            rel_path = str(data.get("path", "")).strip()
            rule_text = str(data.get("rule_text", "")).strip()
            if not rel_path or not rule_text:
                self._send_json({"ok": False, "error": "Missing path or rule_text"}, 400)
                return
            try:
                target = safe_resolve_workspace_path(rel_path)
                orig_text = target.read_text(encoding="utf-8", errors="replace")
            except (ValueError, OSError) as err:
                self._send_json({"ok": False, "error": str(err)}, 400)
                return
            if "expected_content" in data and data["expected_content"] != orig_text:
                self._send_json({"ok": False, "error": "document_conflict"}, 409)
                return
            _reload_modules(core.languages, core.parser, core.collab)
            updated = core.collab.insert_constraint_block(orig_text, rel_path, rule_text)
            target.write_text(updated, encoding="utf-8")
            parsed = core.parser.parse_document(updated, filename=rel_path)
            self._send_json({"ok": True, "path": rel_path, "raw_text": updated, "parsed": parsed})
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
            out = WATCH_MANAGER.restore_locks_for_file(get_active_workspace(), rel_path)
            self._send_json(out, 200 if out.get("ok") else 400)
            return

        if route == "/api/lab/watch/revert":
            rel_path = str(data.get("path", "")).strip()
            step_num = int(data.get("step_num", 0))
            if not rel_path:
                self._send_json({"ok": False, "error": "Missing path"}, 400)
                return
            out = WATCH_MANAGER.revert_file_to_step(get_active_workspace(), rel_path, step_num=step_num)
            self._send_json(out, 200 if out.get("ok") else 400)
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
            timeout_sec = int(data.get("timeout_sec", 180))
            if not rel_path:
                self._send_json({"ok": False, "error": "Missing target file path"}, 400)
                return
            # 若选择工作区直改模式且尚未开启实时盯盘，自动锁定基线并开启方案 A 监听保护
            if mode.lower() == "workspace":
                cur_watch = WATCH_MANAGER.poll(get_active_workspace(), DEFAULT_WORKSPACE, focus_file=rel_path)
                if not cur_watch.get("active"):
                    WATCH_MANAGER.start_session(
                        get_active_workspace(), DEFAULT_WORKSPACE, focus_file=rel_path, label=f"CLI Agent ({preset_id})"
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

        self._send_json({"error": "Unknown POST endpoint"}, 404)

    def _serve_static(self, filepath: Path):
        if not filepath.exists():
            self.send_error(404, "File Not Found")
            return
        mime, _ = mimetypes.guess_type(str(filepath))
        mime = mime or "application/octet-stream"
        content = filepath.read_bytes()
        self.send_response(200)
        is_text_mime = (
            mime.startswith("text/")
            or mime in ("application/javascript", "application/json", "image/svg+xml")
        )
        content_type = f"{mime}; charset=utf-8" if is_text_mime else mime
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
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
    parser = argparse.ArgumentParser(description="VibeDoc 极简 TXT/MD 渲染编辑器")
    parser.add_argument("--host", default="127.0.0.1", help="本地监听地址 (默认: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="本地服务端口 (默认: 8765)")
    parser.add_argument("--no-window", action="store_true", help="仅启动后台服务，不自动弹出桌面窗口")
    parser.add_argument("--parent-pid", type=int, default=0, help="桌面启动器父进程 PID（退出时自动关闭后端）")
    args = parser.parse_args()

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
    except OSError:
        print(f"VibeDoc 服务已在 {url} 运行，正在打开窗口...")
        if not args.no_window:
            launch_desktop_window(url)
        return

    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"
    print(f"VibeDoc v{APP_VERSION} 服务已启动: {url}", flush=True)

    if args.parent_pid > 0:
        start_parent_watchdog(args.parent_pid, server.shutdown)

    if not args.no_window:
        threading.Timer(0.3, lambda: launch_desktop_window(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nVibeDoc 已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
