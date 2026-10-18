# -*- coding: utf-8 -*-
"""
VibeDoc 极简桌面渲染编辑器主入口 (Zero-Dependency Python Backend + Desktop Window Launcher)

职责边界（面向最终发布的纯净核心版）：
- 仅包含 TXT / MD 文档加载、@AI:* 渲染解析、流程图目录生成与窗口化无损写回
- AI 协议验证与对抗实验已独立拆分至外部 `experiments/protocol_lab/` 目录
"""

import argparse
import json
import mimetypes
import os
import subprocess
import sys
import threading
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from core.parser import parse_document, update_segment_in_document

ROOT_DIR = Path(__file__).resolve().parent
SUPPORTED_EXTS = {".txt", ".md", ".markdown", ".py"}


def list_workspace_files() -> list:
    """扫描 examples/ 与工作区根目录下的文档（排除主程序 app.py）"""
    results = []
    for folder in [ROOT_DIR / "examples", ROOT_DIR]:
        if not folder.exists():
            continue
        for p in sorted(folder.iterdir()):
            if (
                p.is_file()
                and p.suffix.lower() in SUPPORTED_EXTS
                and not p.name.startswith(".")
                and p.name != "app.py"
            ):
                rel = str(p.relative_to(ROOT_DIR)).replace("\\", "/")
                if rel not in results:
                    results.append(rel)
    return results


def safe_resolve_path(rel_path: str) -> Path:
    """安全解析工作区内的文件相对路径"""
    target = (ROOT_DIR / rel_path).resolve()
    if not str(target).startswith(str(ROOT_DIR)):
        raise ValueError("Access outside workspace is forbidden")
    return target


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
            target = safe_resolve_path(route.lstrip("/"))
            self._serve_static(target)
            return

        if route == "/api/files":
            self._send_json({"files": list_workspace_files()})
            return

        if route == "/api/document":
            rel_path = qs.get("path", ["examples/vibe_template.txt"])[0]
            target = safe_resolve_path(rel_path)
            if not target.exists():
                self._send_json({"error": f"File not found: {rel_path}"}, 404)
                return
            raw_text = target.read_text(encoding="utf-8")
            parsed = parse_document(raw_text, filename=target.name)
            self._send_json({
                "path": rel_path,
                "raw_text": raw_text,
                "parsed": parsed,
            })
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed_url = urlparse(self.path)
        route = parsed_url.path
        data = self._read_json_body()

        if route == "/api/segment/update":
            rel_path = data["path"]
            start_line = int(data["start_line"])
            end_line = int(data["end_line"])
            new_raw_text = data["new_raw_text"]

            target = safe_resolve_path(rel_path)
            orig_text = target.read_text(encoding="utf-8")
            updated_text = update_segment_in_document(orig_text, start_line, end_line, new_raw_text)
            target.write_text(updated_text, encoding="utf-8")
            self._send_json({"ok": True, "path": rel_path})
            return

        if route == "/api/document/save":
            rel_path = data["path"]
            content = data["content"]
            target = safe_resolve_path(rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            self._send_json({"ok": True, "path": rel_path})
            return

        self._send_json({"error": "Unknown POST endpoint"}, 404)

    def _serve_static(self, filepath: Path):
        if not filepath.exists():
            self.send_error(404, "File Not Found")
            return
        mime, _ = mimetypes.guess_type(str(filepath))
        mime = mime or "text/plain"
        content = filepath.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


class ReusableHTTPServer(HTTPServer):
    allow_reuse_address = True


def launch_desktop_window(url: str):
    """优先使用 PyWebView 或 macOS 独立无边框感窗口启动"""
    try:
        import webview  # type: ignore
        webview.create_window("VibeDoc · TXT/MD 架构渲染编辑器", url, width=1160, height=760)
        webview.start()
        return
    except ImportError:
        pass

    chrome_mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if sys.platform == "darwin" and os.path.exists(chrome_mac):
        subprocess.Popen([chrome_mac, f"--app={url}", "--window-size=1160,760"])
        return

    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="VibeDoc 极简 TXT/MD 渲染编辑器")
    parser.add_argument("--port", type=int, default=8765, help="本地服务端口 (默认: 8765)")
    parser.add_argument("--no-window", action="store_true", help="仅启动后台服务，不自动弹出桌面窗口")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    try:
        server = ReusableHTTPServer(("127.0.0.1", args.port), VibeDocRequestHandler)
    except OSError:
        # 若端口已由之前的实例监听，直接拉起最新桌面窗口预览
        print(f"VibeDoc 服务已在 {url} 运行，正在打开窗口...")
        if not args.no_window:
            launch_desktop_window(url)
        return

    print(f"VibeDoc 服务已启动: {url}")

    if not args.no_window:
        threading.Timer(0.3, lambda: launch_desktop_window(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nVibeDoc 已停止。")
        server.server_close()


if __name__ == "__main__":
    main()
