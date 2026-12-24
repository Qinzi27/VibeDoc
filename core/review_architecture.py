"""Preview import edges for a single in-memory proposal on a saved workspace."""

import ast
import hashlib
import time
from pathlib import Path

from core import project_map, workspace_collab
from core.project import is_map_directory
from core.review_crossfile import _module_index
from core.review_impact import _MAX_AST_NODES


_SOURCE = (".py", *workspace_collab._JS_EXTENSIONS)


def _stamp(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _imports(path, raw, files, modules, empty_packages, *, locate, path_aliases=None):
    """Resolve the same unambiguous static imports as Project Map, without calls."""
    text = _normalize(raw.decode("utf-8-sig"))
    lines = {} if locate else None
    if path.suffix.lower() == ".py":
        tree = ast.parse(text)
        for n, _ in enumerate(ast.walk(tree)):
            if n >= _MAX_AST_NODES:
                raise ValueError("AST budget")
        targets = project_map._import_targets(tree, path, modules, empty_packages, lines=lines)
        return {p.as_posix(): lines[p] if locate else None for p in targets}
    targets = workspace_collab._js_map_imports(text, path.as_posix(), files, lines=lines, path_aliases=path_aliases)
    return {p: lines[p] if locate else None for p in targets}


def _edges(sources, files, modules, target, deadline, cache, path_aliases=None):
    # A formerly empty __init__.py can now re-export a name. In this case
    # callers must be re-resolved even though their own source did not change.
    empty = {path for path, raw in sources.items() if path.name == "__init__.py" and not raw}
    edges = []
    for path, raw in sources.items():
        if time.monotonic() >= deadline:
            raise ValueError("time budget")
        if path not in cache:
            cache[path] = _imports(path, raw, files, modules, empty, locate=path == target, path_aliases=path_aliases)
        for dest, line in sorted(cache[path].items()):
            if len(edges) >= project_map._MAX_EDGES:
                raise ValueError("edge budget")
            edge = {"from": path.as_posix(), "to": dest, "kind": "import"}
            if line is not None:
                edge["line"] = line
            edges.append(edge)
    return edges


def _compare(sources: dict[str, bytes], target_path: str, candidate: bytes, *, files=None, deadline=None) -> dict:
    """Compare captured code bytes without changing the caller's snapshot or reading disk."""
    if deadline is None:
        deadline = time.monotonic() + project_map._MAX_SECONDS
    if files is None:
        files = set(sources)
    code_count = sum(1 for rel in sources if Path(rel).suffix.lower() in _SOURCE)
    if (target_path not in sources or len(files) > project_map._MAX_ENTRIES
            or code_count > project_map._MAX_FILES):
        return {"status": "incomplete"}
    if Path(target_path).suffix.lower() not in _SOURCE:
        return {"status": "unsupported"}
    original = sources[target_path]
    available = project_map._MAX_BYTES - sum(map(len, sources.values()))
    if (available < 0 or len(candidate) > min(project_map._MAX_SOURCE_CHARS, available + len(original))
            or any(len(raw) > project_map._MAX_SOURCE_CHARS for raw in sources.values())):
        return {"status": "incomplete"}

    # Asset names can disambiguate JS imports and SKILL.md sets a module
    # boundary. Neither requires opening any non-source file.
    folders = workspace_collab._skill_folders(files)
    members = []
    for rel in sorted(files):
        if time.monotonic() >= deadline:
            return {"status": "incomplete"}
        key, label, _ = workspace_collab._infer_module_key(rel, folders)
        members.append({"path": rel, "module_id": key, "module_label": label})
    target = Path(target_path)
    code = {Path(rel): sources[rel] for rel in sorted(sources) if Path(rel).suffix.lower() in _SOURCE}
    modules = _module_index(path for path in code if path.suffix.lower() == ".py")
    path_aliases = workspace_collab._ts_aliases_from_sources(sources)
    cache = {}
    try:
        before = _edges(code, files, modules, target, deadline, cache, path_aliases=path_aliases)
        code[target] = candidate
        del cache[target]
        if target.name == "__init__.py" and bool(candidate) != bool(original):
            cache = {p: links for p, links in cache.items() if p.suffix.lower() != ".py"}
        after = _edges(code, files, modules, target, deadline, cache, path_aliases=path_aliases)
    except (SyntaxError, UnicodeError):
        return {"status": "partial"}
    except (ValueError, RuntimeError, OverflowError, MemoryError):
        return {"status": "incomplete"}
    if time.monotonic() >= deadline:
        return {"status": "incomplete"}
    return {"status": "ok", "before": {"files": members, "edges": before},
            "after": {"files": members, "edges": after}}


def preview(root: Path, files, target_path: str, base_text: str, candidate_text: str, *, base_digest: str) -> dict:
    """Overlay the verified candidate only. Never publish one side of a failed scan."""
    deadline = time.monotonic() + project_map._MAX_SECONDS
    if not isinstance(target_path, str) or Path(target_path).suffix.lower() not in _SOURCE:
        return {"status": "unsupported"}
    if not isinstance(base_text, str) or not isinstance(candidate_text, str):
        return {"status": "partial"}
    if max(len(base_text), len(candidate_text)) > project_map._MAX_SOURCE_CHARS:
        return {"status": "incomplete"}
    try:
        root = root.resolve(strict=True)
        inventory = set()
        for i, rel in enumerate(files):
            if i >= project_map._MAX_ENTRIES or time.monotonic() >= deadline:
                return {"status": "incomplete"}
            if not isinstance(rel, str) or not rel or "\\" in rel or "\0" in rel:
                return {"status": "incomplete"}
            path = Path(rel)
            if path.anchor or ".." in path.parts or path.as_posix() != rel:
                return {"status": "incomplete"}
            if path.name.startswith(".") or not all(map(is_map_directory, path.parts[:-1])):
                continue
            inventory.add(rel)
        if target_path not in inventory:
            return {"status": "incomplete"}

        sources, stamps = {}, {}
        source_count = 0
        remaining = project_map._MAX_BYTES
        has_js_sources = any(Path(rel).suffix.lower() in workspace_collab._JS_EXTENSIONS for rel in inventory)
        active_ts_config = (
            next((cfg for cfg in workspace_collab._TS_CONFIG_NAMES if cfg in inventory), None)
            if has_js_sources else None
        )
        for rel in sorted(inventory):
            if time.monotonic() >= deadline:
                return {"status": "incomplete"}
            path = Path(rel)
            is_ts_cfg = active_ts_config is not None and rel == active_ts_config
            if path.suffix.lower() not in _SOURCE and not is_ts_cfg:
                continue
            if not is_ts_cfg:
                if source_count >= project_map._MAX_FILES:
                    return {"status": "incomplete"}
                source_count += 1
            limit = min(
                workspace_collab._MAX_TS_CONFIG_BYTES if is_ts_cfg else project_map._MAX_SOURCE_CHARS,
                remaining,
            )
            stamps[path] = _stamp(root / path)
            raw = project_map._read_source(root, path, limit)
            if len(raw) > limit:
                return {"status": "incomplete"}
            sources[rel] = raw
            remaining -= len(raw)

        target = Path(target_path)
        original = sources[target_path]
        if hashlib.sha256(original).hexdigest() != base_digest or (
                _normalize(original.decode("utf-8-sig")) != _normalize(base_text)):
            return {"status": "stale"}
        candidate = candidate_text.encode("utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8")
        result = _compare(sources, target_path, candidate, files=inventory, deadline=deadline)
    except (SyntaxError, UnicodeError):
        return {"status": "partial"}
    except (OSError, ValueError, RuntimeError, OverflowError, MemoryError):
        return {"status": "incomplete"}

    # Protect the revision binding even for a save that races the analysis.
    # Peers were read once and their original bytes backed both graphs.
    try:
        if (project_map._read_source(root, target, project_map._MAX_SOURCE_CHARS) != original
                or any(_stamp(root / path) != stamp for path, stamp in stamps.items())):
            return {"status": "stale"}
    except (OSError, ValueError, RuntimeError):
        return {"status": "stale"}
    if time.monotonic() >= deadline:
        return {"status": "incomplete"}
    return result


def example() -> dict:
    """Run the same resolver and diff on a fixed example, with no proposal or workspace I/O."""
    from core.collab import _build_annotated_diff

    target = "billing/prices.py"
    base = "def total(price, quantity=1):\n    return price * quantity\n"
    candidate = ("from checkout.order import DEFAULT_QUANTITY\n\n\n"
                 "def total(price, quantity=DEFAULT_QUANTITY):\n    return price * quantity\n")
    sources = {
        target: base.encode(),
        "checkout/order.py": b"from billing.prices import total\n\nDEFAULT_QUANTITY = 1\n",
    }
    lines, _ = _build_annotated_diff(base, candidate, target, lock_ranges=[])
    return {"ok": True, "target_path": target, "base_text": base, "candidate_text": candidate,
            "revision": {"diff_payload": {"diff_lines": lines}},
            "architecture": _compare(sources, target, candidate.encode())}
