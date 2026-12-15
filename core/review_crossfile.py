"""Bounded direct Python calls between one reviewed file and workspace files.

Only the reviewed file has two versions. Other files are read once from disk,
without importing or executing them. Their exact byte digests accompany links.
"""

import ast
import hashlib
import os
import time
from collections import defaultdict
from itertools import islice
from pathlib import Path

from core.project import IGNORED_DIRS
from core.review_impact import _FUNCTIONS, _MAX_AST_NODES, _MAX_SOURCE_CHARS, _Scope, _targets

_MAX_FILES = 192
_MAX_BYTES = 4 * 1024 * 1024
_MAX_ENTRIES = 6000
_MAX_DEPTH = 8
_MAX_SECONDS = 1.5
_MAX_EDGES = 120
_SKIP = IGNORED_DIRS | {"site-packages", "vendor", "virtualenv", "target", "venv3"}


def _inventory(root, target, deadline, result):
    """Index names before resolving imports, so duplicate modules can be rejected."""
    remaining = _MAX_ENTRIES
    pending = [Path(".")]
    files = {target}
    empty_packages = set()
    while pending:
        if not remaining or time.monotonic() >= deadline:
            result["truncated"] = True
            break
        folder = pending.pop()
        try:
            if (root / folder).resolve(strict=True) != root / folder:
                continue
            with os.scandir(root / folder) as entries:
                batch = list(islice(entries, remaining + 1))
            if len(batch) > remaining:
                result["truncated"] = True
            for entry in batch[:remaining]:
                remaining -= 1
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                path = folder / entry.name
                if entry.is_dir(follow_symlinks=False):
                    if entry.name in _SKIP or entry.name.endswith((".app", ".egg-info")):
                        continue
                    if len(path.parts) > _MAX_DEPTH:
                        result["truncated"] = True
                    else:
                        pending.append(path)
                elif entry.name.endswith(".py") and entry.is_file(follow_symlinks=False):
                    files.add(path)
                    if (entry.name == "__init__.py" and path != target
                            and not entry.stat(follow_symlinks=False).st_size):
                        empty_packages.add(path)
        except (OSError, RuntimeError):
            result["truncated"] = True

    return files - {target}, _module_index(files, empty_packages)


def _module_index(files, empty_packages=()):
    """Map qualified/root-src aliases to all candidate files, including conflicts."""
    modules = defaultdict(set)
    for path in files:
        key = path.parent if path.name == "__init__.py" else path.with_suffix("")
        if key.parts and all(part.isidentifier() for part in key.parts):
            modules[".".join(key.parts)].add(path)
            if key.parts[0] == "src" and len(key.parts) > 1:
                modules[".".join(key.parts[1:])].add(path)
    # Empty initializers cannot re-export attributes or override a submodule.
    # Keep ambiguous entries ambiguous, even if just one of them is empty.
    for name in list(modules):
        if len(modules[name]) == 1 and next(iter(modules[name])) in empty_packages:
            del modules[name]
    return modules


def _from_module(stmt, path):
    parts = path.parent.parts
    if stmt.level > len(parts):
        return None
    prefix = parts[:len(parts) - stmt.level + 1] if stmt.level else ()
    return ".".join((*prefix, stmt.module) if stmt.module else prefix)


def _imports(body, path):
    """Direct imports only. Conditional imports, wildcard exports and aliases
    assigned by executable statements are deliberately not resolved."""
    imports = {}
    for stmt in body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                prefix = (alias.asname,) if alias.asname else tuple(alias.name.split("."))
                imports[prefix[0]] = prefix, alias.name, ""
        elif isinstance(stmt, ast.ImportFrom):
            module = _from_module(stmt, path)
            if module is None:
                continue
            for alias in stmt.names:
                key = alias.asname or alias.name
                imports[key] = (key,), module, alias.name
    return imports


def _resolve(func, imports, modules, local_imports, local, params):
    attrs = []
    while isinstance(func, ast.Attribute):
        attrs.append(func.attr)
        func = func.value
    if not isinstance(func, ast.Name) or func.id in params:
        return None
    if func.id in local.bindings:
        if local.bindings[func.id] != 1:
            return None
        imports = local_imports
    if func.id not in imports:
        return None
    prefix, module, symbol = imports[func.id]
    call = (func.id, *reversed(attrs))
    if call[:len(prefix)] != prefix:
        return None
    tail = call[len(prefix):]
    if symbol:
        # "from pkg import mod" may name either an attribute or a submodule.
        submodule = module + "." + symbol
        if tail and submodule in modules:
            if module in modules:
                # pkg/__init__.py may export a class with exactly this name.
                # A static re-export cannot be distinguished from a submodule.
                return None
            module = submodule
        else:
            tail = (symbol, *tail)
    paths = modules.get(module)
    if not paths or len(paths) != 1 or not 1 <= len(tail) <= 2:
        return None
    return next(iter(paths)), ".".join(tail)


def _symbols(text, path, modules):
    _, definitions, calls = _analyze_module(text, path, modules)
    return definitions, calls


def _analyze_module(text, path, modules, *, include_local=False):
    """Share a single bounded parse between symbol, import and call indexing."""
    if len(text) > _MAX_SOURCE_CHARS:
        raise ValueError("source limit")
    tree = ast.parse(text)
    for n, node in enumerate(ast.walk(tree)):
        if n >= _MAX_AST_NODES or len(getattr(node, "name", "") or "") > 200:
            raise ValueError("AST limit")
    scope = _Scope(tree.body)
    definitions, calls = {}, set()
    if "*" in scope.bindings:
        return tree, definitions, calls
    imports = {k: v for k, v in _imports(tree.body, path).items() if scope.bindings[k] == 1}

    def collect(body, namespace, owner=""):
        for fn in body:
            if not isinstance(fn, _FUNCTIONS) or namespace.bindings[fn.name] != 1:
                continue
            name = owner + fn.name
            definitions[name] = fn.lineno
            if include_local:
                calls.update((name, path, target) for target in _targets(fn, owner.rstrip("."), scope))
            local = _Scope(fn.body)
            args = fn.args
            params = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if a}
            local_imports = _imports(fn.body, path)
            for func in local.calls:
                resolved = _resolve(func, imports, modules, local_imports, local, params)
                if resolved and resolved[0] != path:
                    calls.add((name, *resolved))

    collect(tree.body, scope)
    for cls in tree.body:
        if isinstance(cls, ast.ClassDef) and scope.bindings[cls.name] == 1:
            collect(cls.body, _Scope(cls.body), cls.name + ".")
    return tree, definitions, calls


def build_crossfile_impact(workspace_dir: Path, target_path: str, base_text: str,
                           candidate_text: str, impact: dict) -> dict:
    """Return one-hop links relative to a consistent pair of reviewed snapshots."""
    result = {"status": "unavailable", "edges": [], "truncated": bool(impact.get("truncated")), "scanned": 0}
    if impact.get("status") == "empty":
        return dict(result, status="empty")
    if impact.get("status") != "ok":
        return result
    changed = {n["id"] for n in impact["nodes"] if n["status"] != "unchanged"}
    if not changed:
        return dict(result, status="empty")

    deadline = time.monotonic() + _MAX_SECONDS
    target = Path(target_path)
    if target.anchor or ".." in target.parts or target.suffix != ".py":
        return result
    try:
        root = workspace_dir.resolve(strict=True)
        if not root.is_dir() or any((root / p).is_symlink() for p in (target, *target.parents)):
            return result
        files, modules = _inventory(root, target, deadline, result)
        if time.monotonic() >= deadline:
            return dict(result, truncated=True)
        before, old_calls = _symbols(base_text, target, modules)
        after, new_calls = _symbols(candidate_text, target, modules)
    except (OSError, ValueError, SyntaxError, RuntimeError, OverflowError, MemoryError):
        return result

    outgoing = defaultdict(set)
    for caller, path, name in old_calls | new_calls:
        if caller in changed:
            outgoing[path].add((caller, name))

    def add(source, target_name, line, direction, old, new):
        if len(result["edges"]) >= _MAX_EDGES:
            result["truncated"] = True
            return
        result["edges"].append({
            "source": source, "target": target_name, "path": path.as_posix(), "line": line,
            "direction": direction, "digest": digest,
            "status": "unchanged" if old and new else "removed" if old else "added",
        })

    remaining = _MAX_BYTES
    # Outgoing modules are known up front. Give them priority on large projects.
    for path in sorted(files, key=lambda p: (p not in outgoing, p.parent != target.parent, p.as_posix())):
        if (time.monotonic() >= deadline or result["scanned"] >= _MAX_FILES or remaining <= 0
                or len(result["edges"]) >= _MAX_EDGES):
            result["truncated"] = True
            break
        full = root / path
        limit = min(remaining, _MAX_SOURCE_CHARS)
        try:
            if full.resolve(strict=True) != full or not full.is_file() or full.stat().st_size > limit:
                result["truncated"] = True
                continue
            with full.open("rb") as stream:
                raw = stream.read(limit + 1)
            remaining -= len(raw)
            result["scanned"] += 1
            if len(raw) > limit:
                result["truncated"] = True
                continue
            if path not in outgoing and target.stem != "__init__" and target.stem.encode() not in raw:
                continue
            definitions, calls = _symbols(raw.decode("utf-8-sig"), path, modules)
        except (OSError, ValueError, SyntaxError, RuntimeError, OverflowError, MemoryError):
            result["truncated"] = True
            continue
        digest = hashlib.sha256(raw).hexdigest()
        for caller, name in sorted(outgoing.get(path, ())):
            if name in definitions:
                edge = (caller, path, name)
                add(caller, name, definitions[name], "outgoing", edge in old_calls, edge in new_calls)
        for caller, module, name in sorted(calls):
            if module == target and name in changed and (name in before or name in after):
                add(caller, name, definitions[caller], "incoming", name in before, name in after)
    result["status"] = "ok" if result["edges"] else "empty"
    return result
