"""Per-project canvas preferences in the local VibeDoc user-data directory."""

import hashlib
import json
import os
import posixpath
import re
import stat
import threading
from pathlib import Path
from typing import Optional

from core.platform_utils import get_user_data_dir
from core.review_store import atomic_write_bytes

_VERSION = 1
_SCOPES = ("workspace", "repo")
_MAX_BYTES = 4 * 1024 * 1024
_LOCK = threading.Lock()


def layout_id(path: str, remote: Optional[dict] = None) -> str:
    """Identify a workspace independently of the local server port and SSH session."""
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if not isinstance(path, str) or not path or "\x00" in path:
        raise ValueError("Invalid workspace path")
    if remote is None:
        identity = ["local", os.path.normcase(str(Path(path).expanduser().resolve()))]
    else:
        if not isinstance(remote, dict):
            raise ValueError("Invalid SSH session")
        user, host, port = remote.get("user", ""), remote.get("host"), remote.get("port", 0)
        if not isinstance(user, str) or not isinstance(host, str) or not host.strip():
            raise ValueError("Invalid SSH target")
        if isinstance(port, str) and port.isdecimal():
            port = int(port)
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("Invalid SSH port")
        identity = ["ssh", user, host.strip().lower(), port or 22, posixpath.normpath(path)]
    return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def _file(layout_id: str) -> Path:
    if not isinstance(layout_id, str) or not re.fullmatch("[0-9a-f]{64}", layout_id):
        raise ValueError("Invalid layout ID")
    folder = get_user_data_dir() / "map_layouts"
    target = folder / (layout_id + ".json")
    for path, expected in ((folder, stat.S_ISDIR), (target, stat.S_ISREG)):
        try:
            info = path.lstat()
        except FileNotFoundError:
            break
        if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("Invalid layout storage location")
    return target


def _module_id(value, *, allow_empty=False):
    if not isinstance(value, str) or (not allow_empty and not value) or "\x00" in value or len(value) > 4096:
        raise ValueError("Invalid module ID")
    value.encode("utf-8")  # Reject lone surrogate code points from malformed JSON.
    return value


def _number(value, low, high):
    # The chained comparison also rejects NaN and infinities.
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError("Invalid canvas coordinate or zoom")


def _validate(layout):
    if not isinstance(layout, dict) or layout.keys() - {"zoom", "x", "y", "nodes", "selected", "trace"}:
        raise ValueError("Invalid layout")
    _number(layout.get("zoom"), 0.5, 3)
    _number(layout.get("x"), -3, 1)
    _number(layout.get("y"), -3, 1)
    if "selected" in layout:
        _module_id(layout["selected"])
    if "trace" in layout:
        trace = layout["trace"]
        if (not isinstance(trace, dict) or trace.keys() != {"from", "to", "refs"}
                or type(trace["refs"]) is not bool):
            raise ValueError("Invalid dependency trace")
        _module_id(trace["from"])
        _module_id(trace["to"], allow_empty=True)
    nodes = layout.get("nodes")
    if not isinstance(nodes, list) or len(nodes) > 256:
        raise ValueError("Invalid node list")
    seen = set()
    for node in nodes:
        if not isinstance(node, dict) or node.keys() != {"id", "x", "y"}:
            raise ValueError("Invalid node")
        key = _module_id(node["id"])
        if key in seen:
            raise ValueError("Duplicate node")
        seen.add(key)
        _number(node["x"], 0, 1)
        _number(node["y"], 0, 1)


def _read(target: Path) -> dict:
    state = {"scope": "workspace", "layouts": {}}
    try:
        with target.open("rb") as stream:
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            return state
        doc = json.loads(raw.decode("utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return state
    if (not isinstance(doc, dict) or type(doc.get("version")) is not int
            or doc["version"] != _VERSION or not isinstance(doc.get("layouts"), dict)):
        return state
    if doc.get("scope") in _SCOPES:
        state["scope"] = doc["scope"]
    # A damaged scope must not discard the other scope's saved positions.
    for scope in _SCOPES:
        if scope in doc["layouts"]:
            layout = doc["layouts"][scope]
            try:
                _validate(layout)
            except ValueError:
                continue
            state["layouts"][scope] = layout
    return state


def load_layout(layout_id: str) -> dict:
    """Load fresh preferences, leaving missing or corrupt files untouched."""
    with _LOCK:
        return _read(_file(layout_id))


def save_layout(layout_id: str, scope: str, layout=...) -> None:
    """Omitting layout selects a scope. Passing None clears only that scope."""
    if scope not in _SCOPES:
        raise ValueError("Invalid layout scope")
    if layout is not ... and layout is not None:
        _validate(layout)
    # Keep read, merge and replacement together for concurrent HTTP requests.
    with _LOCK:
        target = _file(layout_id)
        state = _read(target)
        state["scope"] = scope
        if layout is None:
            state["layouts"].pop(scope, None)
        elif layout is not ...:
            state["layouts"][scope] = layout
        data = json.dumps({"version": _VERSION, **state}, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(data) > _MAX_BYTES:
            raise ValueError("Layout exceeds size limit")
        atomic_write_bytes(target, data)
