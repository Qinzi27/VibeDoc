# -*- coding: utf-8 -*-
"""
VibeDoc 跨平台运行与桌面集成工具集 (Cross-Platform Runtime & Desktop Utilities)

统一封装 macOS / Windows / Linux 之间的系统差异：
1. 应用版本号与打包态探测 (VERSION / VIBEDOC_PACKAGED)
2. 跨平台用户数据目录、状态文件路径与只读安装目录的示例工作区引导
3. 大小写与盘符安全的路径包含校验 (is_path_within)
4. 跨平台原生文件夹选择弹窗 (/api/workspace/pick 浏览器模式兜底)
5. 跨平台外链打开、独立浏览器窗口 (--app) 探测与父进程守护 (parent PID watchdog)
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit


DEFAULT_VERSION = "0.9.0-preview.20"


def get_app_version(app_root: Path) -> str:
    """读取项目根目录 VERSION 文件，缺失时回退到默认版本号。"""
    try:
        vfile = app_root / "VERSION"
        if vfile.is_file():
            val = vfile.read_text(encoding="utf-8").strip()
            if val:
                return val
    except OSError:
        pass
    return DEFAULT_VERSION


def is_packaged_runtime() -> bool:
    """判断当前是否运行于独立打包的桌面应用（macOS .app / Windows 安装版或便携版）。"""
    return os.environ.get("VIBEDOC_PACKAGED") == "1" or bool(getattr(sys, "frozen", False))


def configure_stdio_utf8() -> None:
    """在 Windows GBK/CP936 终端或重定向管道中安全启用 UTF-8，避免打印中文/Emoji 报错。"""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def get_user_data_dir(app_name: str = "VibeDoc") -> Path:
    """返回当前操作系统的可写用户数据目录。"""
    override = os.environ.get("VIBEDOC_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()

    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / app_name
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / app_name
        return home / "AppData" / "Local" / app_name

    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg:
        return Path(xdg) / app_name.lower()
    return home / ".local" / "share" / app_name.lower()


def get_state_file_path() -> Path:
    """返回保存最近打开工作区路径的跨平台状态文件位置（不再硬编码 /tmp）。"""
    override = os.environ.get("VIBEDOC_STATE_FILE", "").strip()
    if override:
        return Path(override).expanduser()

    data_dir = get_user_data_dir()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / "active_workspace.txt"
    except OSError:
        return Path(tempfile.gettempdir()) / "vibedoc_active_workspace.txt"


def _seed_example_directories(source: Path, destination: Path) -> None:
    """Install a missing example tree atomically, including new cases inside existing projects."""
    try:
        current = destination.lstat()
    except FileNotFoundError:
        with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
            staged = Path(staging) / source.name
            shutil.copytree(source, staged)
            try:
                staged.rename(destination)
            except OSError:
                if not os.path.lexists(destination):
                    raise
        return

    if not stat.S_ISDIR(current.st_mode) or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return
    for child in source.iterdir():
        if child.is_dir() and not child.is_symlink():
            _seed_example_directories(child, destination / child.name)


def ensure_default_workspace(app_root: Path) -> Path:
    """
    返回默认工作区目录：
    - 开发模式（源码仓库直接运行）：直接返回 app_root，保持原行为与测试兼容。
    - 独立打包模式（/Applications/VibeDoc.app 或 Program Files\\VibeDoc）：
      将内置 examples/ 与 README.md 引导复制到可写用户目录，避免只读安装目录无法保存编辑或待定事项。
    """
    resolved_root = app_root.resolve()
    if not is_packaged_runtime():
        return resolved_root

    override = os.environ.get("VIBEDOC_WORKSPACE_DIR", "").strip()
    ws_dir = Path(override).expanduser() if override else (get_user_data_dir() / "workspace")

    try:
        ws_dir.mkdir(parents=True, exist_ok=True)
        src_examples = resolved_root / "examples"
        dst_examples = ws_dir / "examples"
        if src_examples.is_dir():
            _seed_example_directories(src_examples, dst_examples)

        src_readme = resolved_root / "README.md"
        dst_readme = ws_dir / "README.md"
        if src_readme.is_file() and not dst_readme.exists():
            shutil.copy2(src_readme, dst_readme)
        return ws_dir.resolve()
    except OSError:
        return resolved_root


def is_path_within(target: Path, base: Path) -> bool:
    """
    跨平台安全校验 target 是否位于 base 目录内部（或等于 base）。
    相比 str(target).startswith(str(base))：
    - 防止同前缀目录绕过（如 /tmp/ws2 绕过 /tmp/ws）
    - 兼容 Windows 盘符大小写（C:\\ vs c:\\）与跨盘符比较（C:\\ vs D:\\）
    """
    try:
        target_norm = os.path.normcase(os.path.abspath(str(target.resolve())))
        base_norm = os.path.normcase(os.path.abspath(str(base.resolve())))
        return os.path.commonpath([target_norm, base_norm]) == base_norm
    except (ValueError, OSError):
        return False


def format_display_path(target: Path) -> str:
    """将用户主目录前缀格式化为 ~（跨平台兼容 Windows 盘符与大小写）。"""
    resolved = target.resolve()
    home = Path.home().resolve()
    if is_path_within(resolved, home):
        try:
            rel = resolved.relative_to(home)
            rel_str = str(rel)
            if rel_str in ("", "."):
                return "~"
            return f"~{os.sep}{rel_str}"
        except ValueError:
            pass
    return str(resolved)


def _escape_applescript_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _escape_powershell_single_quoted(text: str) -> str:
    return text.replace("'", "''")


def pick_folder_native(
    initial_dir: str = "",
    prompt: str = "选择要使用 VibeDoc 阅读的项目或 Skills 文件夹",
) -> Tuple[str, Optional[Path], str]:
    """
    弹出本机原生文件夹选择对话框（用于浏览器模式 /api/workspace/pick）。
    返回 (status, picked_path, error_message)，status 为 'ok' | 'cancelled' | 'error'。
    """
    init_path: Optional[Path] = None
    if initial_dir:
        try:
            cand = Path(initial_dir).expanduser().resolve()
            if cand.is_dir():
                init_path = cand
        except OSError:
            init_path = None

    if sys.platform == "darwin":
        safe_prompt = _escape_applescript_string(prompt)
        default_clause = ""
        if init_path is not None:
            safe_dir = _escape_applescript_string(str(init_path))
            default_clause = f' default location (POSIX file "{safe_dir}")'
        script = (
            'tell application "System Events"\n'
            "  activate\n"
            f'  set theFolder to choose folder with prompt "{safe_prompt}:"{default_clause}\n'
            "  return POSIX path of theFolder\n"
            "end tell"
        )
        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
        except Exception as err:
            return ("error", None, str(err))
        if proc.returncode != 0 or not proc.stdout.strip():
            return ("cancelled", None, "")
        picked = Path(proc.stdout.strip()).resolve()
        if picked.is_dir():
            return ("ok", picked, "")
        return ("error", None, "Invalid folder selected")

    if sys.platform == "win32":
        safe_prompt = _escape_powershell_single_quoted(prompt)
        init_stmt = ""
        if init_path is not None:
            safe_dir = _escape_powershell_single_quoted(str(init_path))
            init_stmt = f"$dlg.SelectedPath = '{safe_dir}'; "
        ps_script = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            f"$dlg.Description = '{safe_prompt}'; "
            "$dlg.UseDescriptionForTitle = $true; "
            "$dlg.ShowNewFolderButton = $true; "
            f"{init_stmt}"
            "$owner = New-Object System.Windows.Forms.Form; "
            "$owner.TopMost = $true; "
            "$res = $dlg.ShowDialog($owner); "
            "$owner.Dispose(); "
            "if ($res -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"
        )
        ps_exe = shutil.which("powershell.exe") or shutil.which("pwsh.exe") or "powershell.exe"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-STA", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                creationflags=creationflags,
            )
        except Exception as err:
            return ("error", None, str(err))
        out = (proc.stdout or "").strip()
        if proc.returncode != 0 or not out:
            return ("cancelled", None, "")
        picked = Path(out).resolve()
        if picked.is_dir():
            return ("ok", picked, "")
        return ("error", None, "Invalid folder selected")

    # Linux / other POSIX fallbacks: zenity -> kdialog -> tkinter
    zenity = shutil.which("zenity")
    if zenity:
        cmd = [zenity, "--file-selection", "--directory", f"--title={prompt}"]
        if init_path is not None:
            cmd.append(f"--filename={init_path}/")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out:
                picked = Path(out).resolve()
                if picked.is_dir():
                    return ("ok", picked, "")
            return ("cancelled", None, "")
        except Exception as err:
            return ("error", None, str(err))

    kdialog = shutil.which("kdialog")
    if kdialog:
        cmd = [kdialog, "--getexistingdirectory", str(init_path or Path.home()), "--title", prompt]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out:
                picked = Path(out).resolve()
                if picked.is_dir():
                    return ("ok", picked, "")
            return ("cancelled", None, "")
        except Exception as err:
            return ("error", None, str(err))

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        selected = filedialog.askdirectory(
            title=prompt,
            initialdir=str(init_path) if init_path else None,
        )
        root.destroy()
        if not selected:
            return ("cancelled", None, "")
        picked = Path(selected).resolve()
        if picked.is_dir():
            return ("ok", picked, "")
        return ("error", None, "Invalid folder selected")
    except Exception as err:
        return ("error", None, f"当前环境不支持原生文件夹弹窗，请直接粘贴路径: {err}")


EXTERNAL_URL_SCHEMES = ("http", "https", "mailto")


def is_safe_external_url(url: str) -> bool:
    """
    只允许交给系统打开的外部链接：http(s)://host/... 与 mailto:。
    本地路径、file://、UNC 共享 (\\\\host\\share)、应用 bundle、自定义 URL scheme 等一律拒绝——
    macOS `open` 会直接启动 .app，Windows `os.startfile` 会直接运行 .exe/.bat。
    """
    if not isinstance(url, str):
        return False
    text = url.strip()
    if not text or text != url or any(ord(ch) < 0x20 or ch == "\x7f" for ch in text):
        return False
    try:
        parts = urlsplit(text)
    except ValueError:
        return False
    scheme = parts.scheme.lower()
    if scheme not in EXTERNAL_URL_SCHEMES:
        return False
    if scheme == "mailto":
        return bool(parts.path)
    return bool(parts.hostname)


def open_external_url(url: str) -> None:
    """使用系统默认程序打开外部 http(s) / mailto 链接（其他目标一律拒绝）。"""
    if not is_safe_external_url(url):
        raise ValueError("Only http(s) and mailto links can be opened externally")
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", url])
        return
    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if callable(startfile):
            try:
                startfile(url)
                return
            except OSError:
                pass
    webbrowser.open(url)


def find_desktop_browser_command(url: str, width: int = 1240, height: int = 800) -> Optional[List[str]]:
    """探测可用于独立应用窗口 (--app) 模式的本机 Chromium/Edge/Chrome 浏览器。"""
    app_args = [f"--app={url}", f"--window-size={width},{height}"]

    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        for exe in candidates:
            if os.path.exists(exe):
                return [exe] + app_args
        return None

    if sys.platform == "win32":
        env = os.environ
        roots = [
            env.get("PROGRAMFILES(X86)", ""),
            env.get("PROGRAMFILES", ""),
            env.get("LOCALAPPDATA", ""),
        ]
        rel_candidates = [
            ("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe"),
            ("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ]
        for root in roots:
            if not root:
                continue
            for rel_parts in rel_candidates:
                cand = os.path.join(root, *rel_parts)
                if os.path.isfile(cand):
                    return [cand] + app_args
        for name in ("msedge.exe", "chrome.exe", "brave.exe"):
            found = shutil.which(name)
            if found:
                return [found] + app_args
        return None

    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(name)
        if found:
            return [found] + app_args
    return None


def _is_posix_pid_alive(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def start_parent_watchdog(parent_pid: int, on_parent_exit: Callable[[], None]) -> Optional[threading.Thread]:
    """
    启动后台守护线程监听桌面启动器父进程；当父进程异常退出时自动触发优雅关闭。
    """
    if parent_pid <= 0:
        return None

    if sys.platform == "win32":
        def _win_watch() -> None:
            try:
                import ctypes

                SYNCHRONIZE = 0x00100000
                INFINITE = 0xFFFFFFFF
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(parent_pid))
                if not handle:
                    on_parent_exit()
                    return
                try:
                    kernel32.WaitForSingleObject(handle, INFINITE)
                finally:
                    kernel32.CloseHandle(handle)
                on_parent_exit()
            except Exception:
                pass

        t = threading.Thread(target=_win_watch, name="vibedoc-parent-watchdog", daemon=True)
        t.start()
        return t

    def _posix_watch() -> None:
        while True:
            time.sleep(1.5)
            ppid = os.getppid()
            if ppid == 1 or not _is_posix_pid_alive(parent_pid):
                on_parent_exit()
                return

    t = threading.Thread(target=_posix_watch, name="vibedoc-parent-watchdog", daemon=True)
    t.start()
    return t
