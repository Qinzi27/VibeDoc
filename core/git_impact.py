"""Compare two bounded Git snapshots without importing workspace modules."""

import time
from collections import defaultdict
from pathlib import PurePosixPath
from typing import Optional

from core import project_map
from core.review_crossfile import _module_index

_MAX_INDIRECT_PER_FILE = 120
_MAX_INDIRECT_TOTAL = 2048
_MAX_AT_RISK = 120


def _incoming(calls):
    """Index same-file and cross-file callers separately, preserving scan order."""
    incoming = defaultdict(dict)
    for edge in calls:
        source = edge["source"], edge["caller"]
        target = edge["target"], edge["callee"]
        if source != target:
            incoming[target, source[0] != target[0]][source] = None
    return incoming


def _add_indirect(files, affected, before, after):
    """Join each snapshot independently. Never infer status from a capped list."""
    old, new = _incoming(before), _incoming(after)
    remaining = _MAX_INDIRECT_TOTAL
    targets = sorted(affected)
    # Prefer two cross-file hops, then one, then local paths. The partitions
    # avoid materializing a high-fan-in hub's complete Cartesian product.
    for first, second in ((True, True), (True, False), (False, True), (False, False)):
        for graph, other, status in ((old, new, "removed"), (new, old, "added")):
            for target in targets:
                row = files[target[0]]
                for via in graph.get((target, second), ()):
                    if row["indirect_truncated"]:
                        break
                    shared = via in other.get((target, second), ())
                    for source in graph.get((via, first), ()):
                        if source == target:
                            continue
                        retained = shared and source in other.get((via, first), ())
                        if retained and graph is new:
                            continue  # Already emitted from the complete old path.
                        if not remaining or len(row["indirect"]) >= _MAX_INDIRECT_PER_FILE:
                            row["indirect_truncated"] = True
                            break
                        row["indirect"].append({
                            "source": source[0], "caller": source[1],
                            "via_path": via[0], "via": via[1],
                            "target": target[0], "callee": target[1],
                            "status": "unchanged" if retained else status,
                        })
                        remaining -= 1


def _index(snapshot, changed):
    # Each side has its own module names and package initializers. A new module
    # can change the resolution of a call even in an untouched file.
    deadline = time.monotonic() + project_map._MAX_SECONDS
    graph = {"truncated": False}
    sources = {}
    remaining = project_map._MAX_BYTES
    # Prioritize direct edits when a large project exceeds the graph budget.
    for path in sorted(snapshot, key=lambda p: (p not in changed, p)):
        if len(sources) >= project_map._MAX_FILES or time.monotonic() >= deadline:
            graph["truncated"] = True
            break
        raw = snapshot[path]
        if len(raw) > min(remaining, project_map._MAX_SOURCE_CHARS):
            graph["truncated"] = True
            continue
        sources[path] = raw
        remaining -= len(raw)
    modules = _module_index(snapshot)
    graph["ambiguous"] = {name: paths for name, paths in modules.items() if len(paths) > 1}
    project_map._index_sources(sources, modules, deadline, graph, changed=changed)
    if time.monotonic() >= deadline:
        graph["truncated"] = True
    return graph


def analyze(before: dict[str, bytes], after: dict[str, bytes], *, partial: bool = False,
            include_graphs: bool = False) -> dict:
    """Return semantic edits and one- and two-hop callers for changed Python files.

    A missing path means an addition or deletion. The snapshot reader must
    omit skipped paths from *both* sides and set partial if coverage was lost.
    Function comparisons are local to each readable pair. Relationships need
    two complete graphs so an unresolved peer cannot mimic a removed call.
    """
    if max(len(before), len(after)) > project_map._MAX_ENTRIES:
        return {"status": "incomplete", "files": {}}
    # Git paths are case-sensitive and slash-separated even on Windows.
    old = {PurePosixPath(p): raw for p, raw in before.items() if p.lower().endswith(".py")}
    new = {PurePosixPath(p): raw for p, raw in after.items() if p.lower().endswith(".py")}
    changed = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
    files = {}
    result = {"status": "partial" if partial else "ok", "files": files}
    if not changed and not include_graphs:
        return result

    # The optional map also needs untouched imports. Share one Python pass
    # for a non-Python edit, even if the module grouping changed on disk.
    left = _index(old, changed)
    right = _index(new, changed) if changed else left
    issues = {**left["issues"], **right["issues"]}
    if left["truncated"] or right["truncated"]:
        result["status"] = "incomplete"
    elif issues or left["ambiguous"] != right["ambiguous"]:
        # An import that became ambiguous is not a proven removal.
        result["status"] = "partial"

    if include_graphs:
        result["graphs"] = {
            side: {"imports": graph["imports"], "function_counts": graph["function_counts"]}
            for side, graph in (("before", left), ("after", right))
        }
    if not changed:
        return result

    # An empty module has a valid empty fingerprint map. A missing map for
    # an existing module indicates a failed or skipped parse, never a deletion.
    affected = set()
    for path in sorted(changed):
        key = path.as_posix()
        row = {"status": "ok", "functions": [], "imports": [], "calls": [], "callers": [],
               "indirect": [], "indirect_truncated": False}
        files[key] = row
        a = left["fingerprints"].get(path) if path in old else {}
        b = right["fingerprints"].get(path) if path in new else {}
        if a is None or b is None:
            row["status"] = issues.get(path, "incomplete")
            continue
        row["functions"] = project_map._function_changes(a, b)
        affected.update((key, fn["name"]) for fn in row["functions"])

    if result["status"] != "ok":
        return result
    for edge in project_map._edge_changes(left["imports"], right["imports"], ("source", "target")):
        if edge["source"] in files:
            files[edge["source"]]["imports"].append(edge)
    fields = ("source", "caller", "target", "callee")
    for edge in project_map._edge_changes(left["calls"], right["calls"], fields, include_unchanged=True):
        if edge["source"] in files and edge["status"] != "unchanged":
            files[edge["source"]]["calls"].append(edge)
        # Existing callers of a modified function are still potential impacts.
        if (edge["target"], edge["callee"]) in affected:
            files[edge["target"]]["callers"].append(edge)
    _add_indirect(files, affected, left["calls"], right["calls"])
    return result


def removal_risks(impact, path):
    """Flag only previously resolved calls from byte-for-byte unchanged peers."""
    result = {"at_risk": [], "at_risk_truncated": False}
    row = impact["files"].get(path)
    if impact["status"] != "ok" or not row or row["status"] != "ok":
        return result
    removed = {fn["name"] for fn in row["functions"] if fn["status"] == "removed"}
    for edge in row["callers"]:
        # analyze() indexes every Python path with different bytes, including
        # deleted files. A removed edge's source existed on the earlier side.
        if (edge["source"] in impact["files"] or edge["status"] != "removed"
                or edge["callee"] not in removed):
            continue
        if len(result["at_risk"]) >= _MAX_AT_RISK:
            result["at_risk_truncated"] = True
            break
        result["at_risk"].append({k: edge[k] for k in ("source", "caller", "target", "callee")})
    return result


def preview(saved: dict[str, bytes], path: str, candidate: str, *, partial: bool = False) -> Optional[dict]:
    """Compare the saved workspace with one proposed restore, keeping every peer fixed.

    An unchanged peer that used to call a removed definition merits inspection.
    The static index cannot tell whether a replacement binding works at runtime.
    """
    if not path.endswith(".py"):
        return None
    if path not in saved or len(saved) > project_map._MAX_ENTRIES:
        return {"status": "incomplete", "analysis": None, "at_risk": [], "at_risk_truncated": False}
    # A cleared __init__.py retains its BOM in review. Its size affects whether
    # the resolver treats imports from that package as unambiguous submodules.
    encoding = "utf-8-sig" if saved[path].startswith(b"\xef\xbb\xbf") else "utf-8"
    proposed = {**saved, path: candidate.encode(encoding)}
    impact = analyze(saved, proposed, partial=partial)
    return {"status": impact["status"], "analysis": impact["files"].get(path),
            **removal_risks(impact, path)}
