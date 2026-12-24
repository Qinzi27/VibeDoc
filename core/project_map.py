"""Read-only Python module and function index for the project map.

The workspace supplies the list of visible files. Resolve only those paths,
never import project code and never return source text with the index.
"""

import ast
from collections import OrderedDict
import hashlib
import os
import stat
import threading
import time
from pathlib import Path
from typing import List

from core.project import is_map_directory
from core.review_crossfile import _analyze_module, _from_module, _module_index
from core.review_impact import _FUNCTIONS, _MAX_SOURCE_CHARS

_MAX_FILES = 512
_MAX_BYTES = 8 * 1024 * 1024
_MAX_SECONDS = 2.0
_MAX_FUNCTIONS = 8000
_MAX_EDGES = 4096
_MAX_ENTRIES = 16000
_LIVE_PARSE_CACHE_MAX = 2048
_LIVE_PARSE_CACHE_LOCK = threading.Lock()
_LIVE_PARSE_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()


def clear_parse_cache() -> None:
    """Clear the bounded incremental AST parse cache used by live project map builds."""
    with _LIVE_PARSE_CACHE_LOCK:
        _LIVE_PARSE_CACHE.clear()


def _modules_signature(modules, empty_packages) -> str:
    h = hashlib.sha256()
    for name in sorted(modules):
        paths = sorted(p.as_posix() for p in modules[name])
        h.update(name.encode("utf-8") + b"\0" + "\x1f".join(paths).encode("utf-8") + b"\n")
    h.update(b"--empty--\n")
    for p in sorted(p.as_posix() for p in empty_packages):
        h.update(p.encode("utf-8") + b"\n")
    h.update(str(_MAX_SOURCE_CHARS).encode("ascii"))
    return h.hexdigest()


class _IncrementalParseCache:
    """Thread-safe bounded per-file cache keyed by (path, sha256(bytes), modules_sig)."""

    def __init__(self, sources, modules, empty_packages):
        self._sig = _modules_signature(modules, empty_packages)
        self._digests = {path: hashlib.sha256(raw).hexdigest() for path, raw in sources.items()}

    def _key(self, path):
        return (path.as_posix(), self._digests[path], self._sig)

    def __contains__(self, path):
        key = self._key(path)
        with _LIVE_PARSE_CACHE_LOCK:
            return key in _LIVE_PARSE_CACHE

    def __getitem__(self, path):
        key = self._key(path)
        with _LIVE_PARSE_CACHE_LOCK:
            value = _LIVE_PARSE_CACHE[key]
            _LIVE_PARSE_CACHE.move_to_end(key)
            return value

    def __setitem__(self, path, value):
        key = self._key(path)
        with _LIVE_PARSE_CACHE_LOCK:
            _LIVE_PARSE_CACHE[key] = value
            _LIVE_PARSE_CACHE.move_to_end(key)
            while len(_LIVE_PARSE_CACHE) > _LIVE_PARSE_CACHE_MAX:
                _LIVE_PARSE_CACHE.popitem(last=False)


def _read_source(root, path, limit):
    """Reject redirected paths and special files before opening a bounded stream."""
    full = root / path
    if full.resolve(strict=True) != full:
        raise ValueError("linked path")
    info = full.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("not a regular source file within budget")
    if os.name == "nt":
        for part in (path, *path.parents):
            if (root / part).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("reparse point")
    # If a file was replaced after the check, do not follow the replacement
    # or block on a FIFO. Compare the opened file to the original inode.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(full, flags | getattr(os, "O_BINARY", 0)), "rb") as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise ValueError("source changed")
        return handle.read(limit + 1)


def _import_targets(tree, path, modules, empty_packages, *, lines=None):
    """Track explicit imports even when no calls use their bindings."""
    targets = set()
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Import):
            names = (alias.name for alias in stmt.names)
        elif isinstance(stmt, ast.ImportFrom):
            parent = _from_module(stmt, path)
            if not parent:
                continue
            # With a nonempty initializer 'from pkg import x' can name a
            # re-export, so only the containing package is certain.
            packages = modules.get(parent, set())
            names = []
            for alias in stmt.names:
                child = parent + "." + alias.name
                if child in modules and (not packages or packages <= empty_packages):
                    names.append(child)
                else:
                    names.append(parent)
        else:
            continue
        for name in names:
            paths = modules.get(name, ())
            if len(paths) == 1:
                targets.update(paths)
                if lines is not None:
                    target = next(iter(paths))
                    lines[target] = min(stmt.lineno, lines.get(target, stmt.lineno))
    targets.discard(path)
    return targets


def _read_inputs(workspace_dir, rel_files, deadline, result):
    """Read a single bounded workspace snapshot for the map or both sides of a review."""
    try:
        root = workspace_dir.resolve(strict=True)
    except (OSError, RuntimeError):
        result["truncated"] = True
        return None, {}, {}

    # Index names before applying the read limit. A duplicate module beyond
    # the byte/file budget must still block ambiguous links into the prefix.
    candidates = {}
    complete_inventory = True
    for index, rel in enumerate(rel_files):
        if index >= _MAX_ENTRIES or time.monotonic() >= deadline:
            result["truncated"] = True
            complete_inventory = False
            break
        path = Path(rel)
        if path.suffix.lower() != ".py":
            continue
        if path.anchor or ".." in path.parts or path.as_posix() != rel or "\\" in rel:
            result["truncated"] = True
            continue
        if path.name.startswith(".") or not all(map(is_map_directory, path.parts[:-1])):
            continue
        candidates[path] = None

    sources = {}
    remaining = _MAX_BYTES
    for index, path in enumerate(candidates):
        if index >= _MAX_FILES or remaining <= 0 or time.monotonic() >= deadline:
            result["truncated"] = True
            break
        limit = min(remaining, _MAX_SOURCE_CHARS)
        try:
            raw = _read_source(root, path, limit)
            remaining -= len(raw)
            if len(raw) > limit:
                raise ValueError("source grew while reading")
            sources[path] = raw
        except (OSError, RuntimeError, ValueError):
            result["truncated"] = True

    modules = _module_index(candidates) if complete_inventory else {}
    return root, sources, modules


class _AmbiguousTarget(Exception):
    pass


def _fingerprints(tree, names):
    """Compare function bodies and signatures without treating moved lines as edits."""
    rows = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom) and any(alias.name == "*" for alias in stmt.names):
            raise _AmbiguousTarget
        owner = isinstance(stmt, ast.ClassDef)
        for fn in (stmt.body if owner else (stmt,)):
            if isinstance(fn, _FUNCTIONS):
                name = f"{stmt.name}.{fn.name}" if owner else fn.name
                if name not in names or name in rows:
                    # A rebound function or class is not a confirmed deletion.
                    raise _AmbiguousTarget
                rows[name] = (fn.lineno, ast.dump(fn, include_attributes=False))
    return rows


def _index_sources(sources, modules, deadline, result, *, target_path=None, cache=None, changed=None):
    """Resolve the same static graph for browsing and for proposal comparisons.

    Cache only unfiltered bindings. Calls from untouched files may become
    resolvable or disappear when a definition in the target changes. For a
    multi-file Git snapshot, collect fingerprints for changed paths in the
    same pass and report parse failures per file.
    """
    if changed is not None:
        # A multi-file change can alter the meaning of any import. Never
        # reuse cached bindings from the other side of a Git comparison.
        cache = None
        result["fingerprints"] = {}
        result["issues"] = {}
    empty = {p for p, raw in sources.items() if p.name == "__init__.py" and not raw}
    call_modules = {name: paths for name, paths in modules.items()
                    if len(paths) != 1 or not paths <= empty}
    fingerprints = {}
    definitions = {}
    imports, calls = [], []
    remaining_functions = _MAX_FUNCTIONS
    for path, raw in sources.items():
        if time.monotonic() >= deadline:
            result["truncated"] = True
            break
        try:
            if cache is not None and path in cache:
                names, links, targets = cache[path]
            else:
                tree, names, links = _analyze_module(raw.decode("utf-8-sig"), path, call_modules, include_local=True)
                targets = _import_targets(tree, path, modules, empty)
                if path == target_path:
                    fingerprints = _fingerprints(tree, names)
                elif cache is not None:
                    cache[path] = names, links, targets
            if len(names) > remaining_functions:
                result["truncated"] = True
                break
            if changed is not None and path in changed:
                result["fingerprints"][path] = _fingerprints(tree, names)
        except (SyntaxError, UnicodeError, _AmbiguousTarget) as exc:
            if path == target_path:
                raise
            if changed is not None:
                result["issues"][path] = "unsupported" if isinstance(exc, _AmbiguousTarget) else "invalid"
            else:
                result["truncated"] = True
            continue
        except (ValueError, RuntimeError, OverflowError, MemoryError):
            result["truncated"] = True
            continue
        remaining_functions -= len(names)
        definitions[path] = names
        if target_path is None and changed is None:
            result["files"].append({
                "path": path.as_posix(), "digest": hashlib.sha256(raw).hexdigest(),
                "functions": [{"name": name, "line": line}
                              for name, line in sorted(names.items(), key=lambda item: item[1])],
            })
        for target in sorted(targets):
            if len(imports) + len(calls) >= _MAX_EDGES:
                result["truncated"] = True
                break
            imports.append((path, target))
        for caller, target, callee in sorted(links):
            if target == path and callee not in names:
                continue
            if len(imports) + len(calls) >= _MAX_EDGES:
                result["truncated"] = True
                break
            calls.append((path, caller, target, callee))

    # Targets can be encountered after their callers. Do not emit dangling
    # references for malformed, unavailable or truncated files.
    result["scanned"] = len(definitions)
    if changed is not None:
        # Git compares both inventories, including files with no local edits.
        # Keep only the counts needed for the module cards, never the AST.
        result["function_counts"] = {path.as_posix(): len(names) for path, names in definitions.items()}
    result["imports"] = [{"source": src.as_posix(), "target": dst.as_posix()}
                         for src, dst in imports if dst in definitions
                         and (target_path is None or target_path in (src, dst))]
    result["calls"] = [{"source": src.as_posix(), "caller": caller,
                        "target": dst.as_posix(), "callee": callee}
                       for src, caller, dst, callee in calls if callee in definitions.get(dst, {})
                       and (target_path is None or target_path in (src, dst))]
    return fingerprints


def build_project_map(workspace_dir: Path, rel_files: List[str]) -> dict:
    """Index successful snapshots and links between them, subject to shared budgets."""
    result = {"ok": True, "truncated": False, "scanned": 0, "files": [], "imports": [], "calls": []}
    deadline = time.monotonic() + _MAX_SECONDS
    _, sources, modules = _read_inputs(workspace_dir, rel_files, deadline, result)
    empty = {p for p, raw in sources.items() if p.name == "__init__.py" and not raw}
    cache = _IncrementalParseCache(sources, modules, empty)
    _index_sources(sources, modules, deadline, result, cache=cache)
    return result


def _function_changes(old, new):
    changes = []
    for name in sorted(old.keys() | new.keys()):
        line_a, signature_a = old.get(name, (None, None))
        line_b, signature_b = new.get(name, (None, None))
        if signature_a != signature_b:
            status = "added" if name not in old else "removed" if name not in new else "modified"
            changes.append({"name": name, "status": status, "before_line": line_a, "after_line": line_b})
    return changes


def _edge_changes(before, after, fields, *, include_unchanged=False):
    def keys(rows):
        return {tuple(row[k] for k in fields) for row in rows}

    old, new = keys(before), keys(after)
    return [{**dict(zip(fields, edge)),
             "status": "added" if edge not in old else "removed" if edge not in new else "unchanged"}
            for edge in sorted(old | new if include_unchanged else old ^ new)]


def project_map_example(app_root: Path) -> dict:
    """Run the normal comparison against the two shipped examples, entirely in memory."""
    target = "examples/review_showcase/checkout/summary.py"
    files = [target, "examples/review_showcase/billing_service.py"]
    root = app_root.resolve()
    raw = _read_source(root, Path(target), _MAX_SOURCE_CHARS)
    base = raw.decode("utf-8-sig")
    old = "    savings = calculate_discount(subtotal, tier)\n    return format_invoice_line(order_id, round(subtotal - savings, 2))"
    source = base.replace("\r\n", "\n")
    if old not in source or "import calculate_discount, format_invoice_line" not in source:
        raise ValueError("Bundled checkout example changed")
    candidate = source.replace("import calculate_discount, format_invoice_line",
                               "import invoice_total, format_invoice_line", 1).replace(
        old, "    return format_invoice_line(order_id, invoice_total(subtotal, tier))", 1)
    diff = build_project_map_diff(root, files, target, base, candidate,
                                  base_digest=hashlib.sha256(raw).hexdigest())
    return {"ok": True, "example": True, "target_path": target, "diff": diff}


def build_project_map_diff(workspace_dir: Path, rel_files: List[str], target_path: str,
                           base_text: str, candidate_text: str, *, base_digest=None) -> dict:
    """Compare one in-memory proposal with its current on-disk Python baseline.

    Never combine partial snapshots: exposing a partial graph as a full side
    would make a timeout, parsing error or stale baseline look like a deletion.
    """
    deadline = time.monotonic() + _MAX_SECONDS
    result = {"ok": False, "truncated": False, "scanned": 0, "functions": [], "imports": [], "calls": []}

    def unavailable(status):
        return dict(result, status=status, truncated=status == "incomplete")

    if not isinstance(target_path, str) or not target_path.endswith(".py"):
        return unavailable("unsupported")
    target = Path(target_path)
    if target.anchor or ".." in target.parts or target.as_posix() != target_path or "\\" in target_path:
        return unavailable("unsupported")
    if not isinstance(base_text, str) or not isinstance(candidate_text, str):
        return unavailable("invalid")
    if max(len(base_text), len(candidate_text)) > _MAX_SOURCE_CHARS:
        return unavailable("incomplete")
    root, sources, modules = _read_inputs(workspace_dir, rel_files, deadline, result)
    if result["truncated"]:
        return unavailable("incomplete")
    if target not in sources:
        return unavailable("unsupported")
    raw = sources[target]
    if base_digest is not None and hashlib.sha256(raw).hexdigest() != base_digest:
        return unavailable("stale")
    try:
        # Review snapshots expose normalized text. The digest above protects
        # the original bytes including any BOM or mixed line endings.
        current = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        if current != base_text.replace("\r\n", "\n").replace("\r", "\n"):
            return unavailable("stale")
        # The review service preserves a BOM even if the proposal clears the
        # rest of a package initializer. Its file then still has nonzero size.
        candidate = candidate_text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
        peer_bytes = sum(map(len, sources.values())) - len(raw)
        if len(candidate) > _MAX_SOURCE_CHARS or peer_bytes + len(candidate) > _MAX_BYTES:
            return unavailable("incomplete")
        cache = {}
        before, after = {"truncated": False}, {"truncated": False}
        old = _index_sources(sources, modules, deadline, before, target_path=target, cache=cache)
        result["scanned"] = before["scanned"]
        if before["truncated"] or time.monotonic() >= deadline:
            return unavailable("incomplete")
        if target.name == "__init__.py" and bool(raw) != bool(candidate):
            # Whether a package may re-export a symbol affects import resolution.
            cache.clear()
        sources[target] = candidate
        new = _index_sources(sources, modules, deadline, after, target_path=target, cache=cache)
        if after["truncated"] or time.monotonic() >= deadline:
            return unavailable("incomplete")
    except _AmbiguousTarget:
        return unavailable("unsupported")
    except (SyntaxError, UnicodeError):
        return unavailable("invalid")

    # A save made during the scan invalidates this view. Re-check only the
    # target; all unaffected files use the same bytes on both sides.
    try:
        if _read_source(root, target, _MAX_SOURCE_CHARS) != raw:
            return unavailable("stale")
    except (OSError, RuntimeError, ValueError):
        return unavailable("stale")

    result["functions"] = _function_changes(old, new)
    result["imports"] = _edge_changes(before["imports"], after["imports"], ("source", "target"))
    result["calls"] = _edge_changes(before["calls"], after["calls"], ("source", "caller", "target", "callee"))
    changed = result["functions"] or result["imports"] or result["calls"]
    return dict(result, ok=True, status="ok" if changed else "empty")
