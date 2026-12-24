# -*- coding: utf-8 -*-
"""
Headless architecture analysis, repo-shareable rule evaluation, impact tracing,
pre-apply architecture preflight, and @AI:* boundary inspection.

Shared by both the VibeDoc stdio MCP server (`core/mcp_server.py`) and
`vibedoc_cli.py`, reusing the exact same static import resolvers and rules
semantics as the desktop Project Map and Change Review views.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from core import (
    collab,
    map_layout,
    map_rules,
    project,
    project_map,
    review_architecture,
    workspace_collab,
)
from core.languages import get_language_by_filename
from core.parser import parse_document
from core.platform_utils import is_path_within
from core.review_store import atomic_write_bytes

REPO_RULES_REL_PATH = ".vibedoc/arch-rules.json"
_MAX_RULES_BYTES = map_rules._MAX_BYTES
_MAX_BOUNDARY_BYTES = 1024 * 1024
_MAX_INDIRECT_CALLERS = 120
_MAX_TRANSITIVE_IMPORTERS = 120
_VALID_SEVERITIES = ("warn", "block")
_DEFAULT_COUPLING_THRESHOLD = 4
_RULE_ALLOWED_KEYS = frozenset({"kind", "from", "to", "severity", "reason"})
_POLICY_ALLOWED_KEYS = frozenset({
    "version",
    "rules",
    "fail_on_cycles",
    "fail_on_module_cycles",
    "coupling_threshold",
})


class ArchEngineError(ValueError):
    """Structured error raised by headless architecture & boundary operations."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_payload(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.code,
            "error": self.message,
            "details": self.details,
        }


def _resolve_workspace(workspace_dir: Path) -> Path:
    try:
        ws = Path(workspace_dir).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ArchEngineError("invalid_workspace", "Workspace directory does not exist / 工作区目录不存在") from exc
    if not ws.is_dir():
        raise ArchEngineError("invalid_workspace", "Workspace path is not a directory / 工作区不是目录")
    return ws


def _normalize_rel_path(target_path: str) -> str:
    if not isinstance(target_path, str):
        raise ArchEngineError("invalid_path", "target_path must be a string / 路径必须为字符串")
    raw = target_path.strip()
    if not raw or "\x00" in raw or "\\" in raw or re.match(r"^[A-Za-z]:", raw):
        raise ArchEngineError("invalid_path", f"Invalid workspace-relative path: {target_path!r}")
    p = Path(raw)
    if p.is_absolute() or p.anchor or ".." in p.parts or "." in p.parts:
        raise ArchEngineError("invalid_path", f"Path must stay inside workspace without traversal: {target_path!r}")
    norm = p.as_posix()
    if not norm or norm == "." or norm.startswith("/"):
        raise ArchEngineError("invalid_path", f"Invalid workspace-relative path: {target_path!r}")
    return norm


def _resolve_workspace_file(ws: Path, target_path: str) -> Tuple[str, Path]:
    """Resolve a workspace-relative regular file while rejecting symlinks and escapes."""
    norm = _normalize_rel_path(target_path)
    rel = Path(norm)
    current = ws
    for part in rel.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError as exc:
            raise ArchEngineError("file_not_found", f"File not found in workspace: {norm}") from exc
        except OSError as exc:
            raise ArchEngineError("io_error", f"Cannot inspect path: {norm}") from exc
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ArchEngineError("invalid_path", f"Symlinked path is not permitted: {norm}")
    try:
        resolved = current.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ArchEngineError("file_not_found", f"File not found in workspace: {norm}") from exc
    if resolved != current or not is_path_within(resolved, ws) or not resolved.is_file():
        raise ArchEngineError("invalid_path", f"Path is not a regular file inside workspace: {norm}")
    return norm, resolved


def _read_regular_file_bytes(path: Path, max_bytes: int) -> bytes:
    """Safely read a regular non-symlink file with bounded size."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise ArchEngineError("io_error", f"Unable to stat file: {path.name}") from exc
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ArchEngineError("invalid_path", f"Refusing non-regular or symlinked file: {path.name}")
    if info.st_size > max_bytes:
        raise ArchEngineError("file_too_large", f"File exceeds size limit ({max_bytes} bytes): {path.name}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ArchEngineError("io_error", f"File changed while opening: {path.name}")
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ArchEngineError("file_too_large", f"File exceeds size limit ({max_bytes} bytes): {path.name}")
    return raw


def _validate_policy_rules(raw_rules: Any) -> List[Dict[str, str]]:
    """Validate architecture rules using map_rules invariants plus optional severity/reason."""
    if not isinstance(raw_rules, list) or len(raw_rules) > 128:
        raise ArchEngineError("invalid_rules", "Rules must be a list of at most 128 items")
    modes: Dict[str, str] = {}
    pairs: Set[Tuple[str, str]] = set()
    normalized: List[Dict[str, str]] = []
    for idx, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            raise ArchEngineError("invalid_rules", f"Rule #{idx} must be an object")
        unknown = set(rule.keys()) - _RULE_ALLOWED_KEYS
        if unknown or not {"kind", "from", "to"}.issubset(rule.keys()):
            raise ArchEngineError("invalid_rules", f"Rule #{idx} has invalid fields")
        try:
            source = map_rules._module(rule["from"])
            target = map_rules._module(rule["to"])
        except ValueError as exc:
            raise ArchEngineError("invalid_rules", f"Rule #{idx}: {exc}") from exc
        kind = rule["kind"]
        if kind not in ("allow", "deny"):
            raise ArchEngineError("invalid_rules", f"Rule #{idx}: kind must be 'allow' or 'deny'")
        if modes.setdefault(source, kind) != kind:
            raise ArchEngineError(
                "invalid_rules",
                f"Source module '{source}' cannot mix allow and deny rules",
            )
        if source == target or (source, target) in pairs:
            raise ArchEngineError("invalid_rules", f"Duplicate or self-directed rule: {source} -> {target}")
        pairs.add((source, target))

        severity = rule.get("severity", "warn")
        if not isinstance(severity, str) or severity not in _VALID_SEVERITIES:
            raise ArchEngineError("invalid_rules", f"Rule #{idx}: severity must be 'warn' or 'block'")
        reason = rule.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 300:
            raise ArchEngineError("invalid_rules", f"Rule #{idx}: reason must be a string (<= 300 chars)")
        normalized.append({
            "kind": kind,
            "from": source,
            "to": target,
            "severity": severity,
            "reason": reason.strip(),
        })
    return normalized


def _parse_rules_document(raw: bytes, source_label: str) -> Dict[str, Any]:
    if len(raw) > _MAX_RULES_BYTES:
        raise ArchEngineError("invalid_rules", f"Rules file too large: {source_label}")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=map_rules._unique_fields)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ArchEngineError("invalid_rules", f"Invalid JSON in rules file ({source_label}): {exc}") from exc

    if isinstance(doc, list):
        return {
            "rules": _validate_policy_rules(doc),
            "fail_on_cycles": False,
            "fail_on_module_cycles": False,
            "coupling_threshold": _DEFAULT_COUPLING_THRESHOLD,
        }

    if not isinstance(doc, dict):
        raise ArchEngineError("invalid_rules", f"Expected JSON object or rule array in {source_label}")
    unknown = set(doc.keys()) - _POLICY_ALLOWED_KEYS
    if unknown:
        raise ArchEngineError("invalid_rules", f"Unknown top-level fields in {source_label}: {sorted(unknown)}")
    if "version" in doc and (type(doc["version"]) is not int or doc["version"] != 1):
        raise ArchEngineError("invalid_rules", f"Unsupported rules version in {source_label} (expected 1)")
    if "rules" not in doc:
        raise ArchEngineError("invalid_rules", f"Missing 'rules' list in {source_label}")

    fail_on_cycles = doc.get("fail_on_cycles", False)
    fail_on_module_cycles = doc.get("fail_on_module_cycles", False)
    if type(fail_on_cycles) is not bool or type(fail_on_module_cycles) is not bool:
        raise ArchEngineError("invalid_rules", "fail_on_cycles and fail_on_module_cycles must be booleans")

    threshold = doc.get("coupling_threshold", _DEFAULT_COUPLING_THRESHOLD)
    if type(threshold) is not int or not 1 <= threshold <= 100:
        raise ArchEngineError("invalid_rules", "coupling_threshold must be an integer between 1 and 100")

    return {
        "rules": _validate_policy_rules(doc["rules"]),
        "fail_on_cycles": fail_on_cycles,
        "fail_on_module_cycles": fail_on_module_cycles,
        "coupling_threshold": threshold,
    }


def load_effective_rules(
    workspace_dir: Path,
    *,
    rules_path: Optional[Path] = None,
    include_local: bool = True,
) -> Dict[str, Any]:
    """Load effective architecture rules with explicit > repo (.vibedoc/arch-rules.json) > local priority."""
    ws = _resolve_workspace(workspace_dir)

    if rules_path is not None:
        target = Path(rules_path)
        if not target.is_absolute():
            target = (ws / target)
        try:
            raw = _read_regular_file_bytes(target, _MAX_RULES_BYTES)
        except FileNotFoundError as exc:
            raise ArchEngineError("rules_not_found", f"Rules file not found: {rules_path}") from exc
        parsed = _parse_rules_document(raw, str(rules_path))
        return {
            "source": "explicit",
            "source_path": str(target.resolve()),
            **parsed,
        }

    repo_dir = ws / ".vibedoc"
    repo_file = ws / REPO_RULES_REL_PATH
    if repo_file.exists() or repo_file.is_symlink():
        # Refuse symlinked .vibedoc or arch-rules.json so a repo file cannot escape workspace.
        for candidate, is_dir_check in ((repo_dir, stat.S_ISDIR), (repo_file, stat.S_ISREG)):
            info = candidate.lstat()
            if not is_dir_check(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise ArchEngineError("invalid_rules", f"Refusing symlinked repo rules path: {REPO_RULES_REL_PATH}")
        if not is_path_within(repo_file.resolve(strict=True), ws):
            raise ArchEngineError("invalid_rules", f"Repo rules path escapes workspace: {REPO_RULES_REL_PATH}")
        raw = _read_regular_file_bytes(repo_file, _MAX_RULES_BYTES)
        parsed = _parse_rules_document(raw, REPO_RULES_REL_PATH)
        return {
            "source": "repo",
            "source_path": REPO_RULES_REL_PATH,
            **parsed,
        }

    if include_local:
        try:
            project_id = map_layout.layout_id(str(ws))
            local = map_rules.load_rules(project_id)
            local_rules = [
                {
                    "kind": r["kind"],
                    "from": r["from"],
                    "to": r["to"],
                    "severity": "warn",
                    "reason": "",
                }
                for r in local.get("rules", [])
            ]
            if local_rules:
                return {
                    "source": "local",
                    "source_path": f"local:{project_id[:12]}",
                    "rules": local_rules,
                    "fail_on_cycles": False,
                    "fail_on_module_cycles": False,
                    "coupling_threshold": _DEFAULT_COUPLING_THRESHOLD,
                }
        except (OSError, ValueError):
            # Local desktop rule store may be unreadable/uninitialized in CI environments; fail-safe to empty unless explicit/repo rules exist.
            pass

    return {
        "source": "none",
        "source_path": "",
        "rules": [],
        "fail_on_cycles": False,
        "fail_on_module_cycles": False,
        "coupling_threshold": _DEFAULT_COUPLING_THRESHOLD,
    }


def save_repo_rules(
    workspace_dir: Path,
    rules: Sequence[Dict[str, Any]],
    *,
    output_path: Optional[Path] = None,
    fail_on_cycles: bool = False,
    fail_on_module_cycles: bool = False,
    coupling_threshold: int = _DEFAULT_COUPLING_THRESHOLD,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Write a clean, Git-shareable architecture rules file (.vibedoc/arch-rules.json)."""
    ws = _resolve_workspace(workspace_dir)
    validated = _validate_policy_rules(list(rules))
    if type(fail_on_cycles) is not bool or type(fail_on_module_cycles) is not bool:
        raise ArchEngineError("invalid_rules", "fail_on_cycles and fail_on_module_cycles must be booleans")
    if type(coupling_threshold) is not int or not 1 <= coupling_threshold <= 100:
        raise ArchEngineError("invalid_rules", "coupling_threshold must be an integer between 1 and 100")

    if output_path is None:
        target = ws / REPO_RULES_REL_PATH
        rel_display = REPO_RULES_REL_PATH
    else:
        cand = Path(output_path)
        target = cand if cand.is_absolute() else (ws / cand)
        rel_display = str(output_path)

    if target.parent.exists():
        pinfo = target.parent.lstat()
        if stat.S_ISLNK(pinfo.st_mode) or not stat.S_ISDIR(pinfo.st_mode):
            raise ArchEngineError("invalid_path", f"Target parent is not a regular directory: {target.parent}")
    if target.exists() or target.is_symlink():
        tinfo = target.lstat()
        if stat.S_ISLNK(tinfo.st_mode) or not stat.S_ISREG(tinfo.st_mode):
            raise ArchEngineError("invalid_path", f"Refusing symlinked output path: {rel_display}")
        if not overwrite:
            raise ArchEngineError(
                "file_exists",
                f"Rules file already exists: {rel_display} (pass --force to overwrite)",
            )

    clean_rules = []
    for r in validated:
        entry: Dict[str, Any] = {"kind": r["kind"], "from": r["from"], "to": r["to"]}
        if r["severity"] != "warn":
            entry["severity"] = r["severity"]
        if r["reason"]:
            entry["reason"] = r["reason"]
        clean_rules.append(entry)

    payload = {
        "version": 1,
        "fail_on_cycles": fail_on_cycles,
        "fail_on_module_cycles": fail_on_module_cycles,
        "coupling_threshold": coupling_threshold,
        "rules": clean_rules,
    }
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write_bytes(target, encoded)
    return {
        "ok": True,
        "path": rel_display,
        "resolved_path": str(target.resolve()),
        "rules_count": len(clean_rules),
        "policy": payload,
    }


def _example_cycle_walk(out_map: Dict[str, List[str]], members: Sequence[str]) -> List[str]:
    """Shortest closed walk starting and ending at members[0], matching ui/map-health.js."""
    start = members[0]
    inside = set(members)
    queue: deque[str] = deque([start])
    parent: Dict[str, Optional[str]] = {start: None}
    while queue:
        node = queue.popleft()
        for nxt in out_map.get(node, ()):
            if nxt == start:
                walk = [start]
                cur: Optional[str] = node
                while cur is not None:
                    walk.append(cur)
                    cur = parent[cur]
                walk.reverse()
                return walk
            if nxt in inside and nxt not in parent:
                parent[nxt] = node
                queue.append(nxt)
    return list(members) + [start]


def _find_cycles(out_map: Dict[str, List[str]], in_map: Dict[str, Set[str]]) -> List[Dict[str, Any]]:
    """Iterative Kosaraju SCC detection matching ui/map-health.js."""
    order: List[str] = []
    seen: Set[str] = set()
    for start in sorted(out_map.keys()):
        if start in seen:
            continue
        stack: List[Tuple[str, bool]] = [(start, False)]
        while stack:
            node, done = stack.pop()
            if done:
                order.append(node)
                continue
            if node in seen:
                continue
            seen.add(node)
            stack.append((node, True))
            for nxt in out_map.get(node, ()):
                if nxt not in seen:
                    stack.append((nxt, False))

    seen.clear()
    groups: List[Dict[str, Any]] = []
    for start in reversed(order):
        if start in seen:
            continue
        stack2 = [start]
        seen.add(start)
        members: List[str] = []
        while stack2:
            node = stack2.pop()
            members.append(node)
            for prev in sorted(in_map.get(node, ())):
                if prev not in seen:
                    seen.add(prev)
                    stack2.append(prev)
        if len(members) > 1:
            members.sort()
            groups.append({
                "members": members,
                "path": _example_cycle_walk(out_map, members),
            })
    groups.sort(key=lambda g: (-len(g["members"]), g["members"][0]))
    return groups


def analyze_import_graph(
    files: Sequence[Dict[str, Any]],
    edges: Sequence[Dict[str, Any]],
    *,
    coupling_threshold: int = _DEFAULT_COUPLING_THRESHOLD,
) -> Dict[str, Any]:
    """Analyze static import graph for cycles and module coupling (mirrors ui/map-health.js)."""
    file_mod: Dict[str, str] = {}
    mod_labels: Dict[str, str] = {}
    mod_file_counts: Dict[str, int] = defaultdict(int)
    for f in files:
        path = f["path"]
        mid = f["module_id"]
        file_mod[path] = mid
        mod_labels.setdefault(mid, f.get("module_label") or mid)
        mod_file_counts[mid] += 1

    file_out_sets: Dict[str, Set[str]] = defaultdict(set)
    file_in: Dict[str, Set[str]] = defaultdict(set)
    mod_out_evidence: Dict[str, Dict[str, Dict[str, str]]] = defaultdict(dict)
    mod_in: Dict[str, Set[str]] = defaultdict(set)

    seen_pairs: Set[Tuple[str, str]] = set()
    for edge in edges:
        if edge.get("kind") != "import":
            continue
        src = edge.get("from", "")
        dst = edge.get("to", "")
        if not src or not dst or src == dst or src not in file_mod or dst not in file_mod:
            continue
        if (src, dst) in seen_pairs:
            continue
        seen_pairs.add((src, dst))

    for src, dst in sorted(seen_pairs):
        file_out_sets[src].add(dst)
        file_out_sets.setdefault(dst, set())
        file_in[dst].add(src)
        file_in.setdefault(src, set())
        a, b = file_mod[src], file_mod[dst]
        if a != b:
            mod_out_evidence[a].setdefault(b, {"from": src, "to": dst})
            mod_out_evidence.setdefault(b, {})
            mod_in[b].add(a)
            mod_in.setdefault(a, set())

    file_out = {k: sorted(v) for k, v in file_out_sets.items()}
    mod_out = {k: sorted(v.keys()) for k, v in mod_out_evidence.items()}

    file_cycles = _find_cycles(file_out, file_in)
    module_cycles = _find_cycles(mod_out, mod_in)
    for group in module_cycles:
        walk = group["path"]
        group["hops"] = [
            mod_out_evidence[walk[i]][walk[i + 1]]
            for i in range(len(walk) - 1)
            if walk[i + 1] in mod_out_evidence.get(walk[i], {})
        ]

    module_degrees = []
    for mid in sorted(mod_labels.keys()):
        incoming = sorted(mod_in.get(mid, ()))
        outgoing = sorted(mod_out_evidence.get(mid, {}).keys())
        degree = len(set(incoming) | set(outgoing))
        module_degrees.append({
            "id": mid,
            "label": mod_labels[mid],
            "file_count": mod_file_counts[mid],
            "incoming": incoming,
            "outgoing": outgoing,
            "degree": degree,
        })
    module_degrees.sort(key=lambda m: (-m["degree"], m["id"]))
    high_coupling = [m for m in module_degrees if m["degree"] >= coupling_threshold]

    return {
        "import_edges_count": len(seen_pairs),
        "file_cycles": file_cycles,
        "module_cycles": module_cycles,
        "modules": module_degrees,
        "high_coupling": high_coupling,
        "coupling_threshold": coupling_threshold,
    }


def evaluate_rules(
    files: Sequence[Dict[str, Any]],
    edges: Sequence[Dict[str, Any]],
    rules: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Evaluate module import rules on static import edges (mirrors ui/map-rules.js)."""
    if not rules:
        return []
    file_mod = {f["path"]: f["module_id"] for f in files}
    policies: Dict[str, Dict[str, Any]] = {}
    for r in rules:
        src = r["from"]
        pol = policies.setdefault(
            src,
            {"kind": r["kind"], "targets": {}, "default_severity": "warn", "default_reason": ""},
        )
        sev = r.get("severity", "warn")
        reason = r.get("reason", "")
        pol["targets"][r["to"]] = {"severity": sev, "reason": reason}
        if r["kind"] == "allow":
            if sev == "block":
                pol["default_severity"] = "block"
            if reason and not pol["default_reason"]:
                pol["default_reason"] = reason

    seen: Set[Tuple[str, str]] = set()
    violations: List[Dict[str, Any]] = []
    for edge in edges:
        if edge.get("kind") != "import":
            continue
        src_file = edge.get("from", "")
        dst_file = edge.get("to", "")
        if not src_file or not dst_file or src_file == dst_file or (src_file, dst_file) in seen:
            continue
        if src_file not in file_mod or dst_file not in file_mod:
            continue
        seen.add((src_file, dst_file))
        src_mod = file_mod[src_file]
        dst_mod = file_mod[dst_file]
        if src_mod == dst_mod:
            continue
        pol = policies.get(src_mod)
        if not pol:
            continue
        listed = dst_mod in pol["targets"]
        violated = listed if pol["kind"] == "deny" else (not listed)
        if not violated:
            continue
        if pol["kind"] == "deny":
            meta = pol["targets"][dst_mod]
            severity = meta["severity"]
            reason = meta["reason"]
        else:
            severity = pol["default_severity"]
            reason = pol["default_reason"]
        item: Dict[str, Any] = {
            "from": src_file,
            "to": dst_file,
            "source": src_mod,
            "target": dst_mod,
            "kind": pol["kind"],
            "severity": severity,
        }
        if reason:
            item["reason"] = reason
        if "line" in edge and edge["line"] is not None:
            item["line"] = edge["line"]
        violations.append(item)

    violations.sort(key=lambda v: (v["from"], v["to"]))
    return violations


def _scan_workspace_graph(ws: Path) -> Tuple[List[str], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], bool]:
    """Scan workspace with the same static import resolvers as Project Map."""
    stats = {"truncated": False}
    rel_files = project.scan_workspace_files(ws, ws.parent, max_depth=8, map_stats=stats, include_app=True)
    index = workspace_collab.scan_workspace_collab_index(ws, rel_files, map_stats=stats)
    py_map = project_map.build_project_map(ws, rel_files)
    truncated = bool(stats["truncated"] or py_map.get("truncated"))

    files = [
        {
            "path": meta["path"],
            "module_id": meta["module_id"],
            "module_label": meta["module_label"],
            "language": meta["language"]["label"],
            "lines": meta["lines"],
            "tag_counts": meta["tag_counts"],
        }
        for meta in index["files_meta"].values()
    ]

    edge_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for edge in index["edges"]:
        if edge.get("kind") == "import":
            edge_map[(edge["from"], edge["to"])] = {"from": edge["from"], "to": edge["to"], "kind": "import"}
    for edge in py_map.get("imports", []):
        edge_map[(edge["source"], edge["target"])] = {"from": edge["source"], "to": edge["target"], "kind": "import"}
    import_edges = [edge_map[k] for k in sorted(edge_map.keys())]
    return rel_files, files, import_edges, py_map, truncated


def analyze_workspace_architecture(
    workspace_dir: Path,
    *,
    rules_path: Optional[Path] = None,
    include_local_rules: bool = True,
    coupling_threshold: Optional[int] = None,
    fail_on_cycles: Optional[bool] = None,
    fail_on_module_cycles: Optional[bool] = None,
    fail_on_any_violation: bool = False,
) -> Dict[str, Any]:
    """Run full static architecture & rules analysis on a workspace."""
    ws = _resolve_workspace(workspace_dir)
    policy = load_effective_rules(ws, rules_path=rules_path, include_local=include_local_rules)
    threshold = coupling_threshold if coupling_threshold is not None else policy["coupling_threshold"]
    check_file_cycles = policy["fail_on_cycles"] if fail_on_cycles is None else bool(fail_on_cycles)
    check_mod_cycles = policy["fail_on_module_cycles"] if fail_on_module_cycles is None else bool(fail_on_module_cycles)

    _, files, import_edges, py_map, truncated = _scan_workspace_graph(ws)
    graph = analyze_import_graph(files, import_edges, coupling_threshold=threshold)
    violations = evaluate_rules(files, import_edges, policy["rules"])
    blocking_violations = [v for v in violations if v["severity"] == "block"]

    failure_reasons: List[str] = []
    if blocking_violations:
        failure_reasons.append(f"{len(blocking_violations)} blocking architecture rule violation(s)")
    if fail_on_any_violation and violations and not blocking_violations:
        failure_reasons.append(f"{len(violations)} architecture rule violation(s)")
    if check_file_cycles and graph["file_cycles"]:
        failure_reasons.append(f"{len(graph['file_cycles'])} circular file dependency group(s)")
    if check_mod_cycles and graph["module_cycles"]:
        failure_reasons.append(f"{len(graph['module_cycles'])} circular module dependency group(s)")

    return {
        "ok": True,
        "workspace": str(ws),
        "truncated": truncated,
        "files_count": len(files),
        "modules_count": len(graph["modules"]),
        "import_edges_count": graph["import_edges_count"],
        "python_scanned": py_map.get("scanned", 0),
        "modules": graph["modules"],
        "file_cycles": graph["file_cycles"],
        "module_cycles": graph["module_cycles"],
        "high_coupling": graph["high_coupling"],
        "coupling_threshold": threshold,
        "rules_source": policy["source"],
        "rules_path": policy["source_path"],
        "rules_count": len(policy["rules"]),
        "rules": policy["rules"],
        "violations": violations,
        "blocking_violations": blocking_violations,
        "passed": len(failure_reasons) == 0,
        "failure_reasons": failure_reasons,
    }


def analyze_file_impact(
    workspace_dir: Path,
    target_path: str,
    *,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute 1-hop and 2-hop importers, affected modules, and Python function callers."""
    ws = _resolve_workspace(workspace_dir)
    norm_path, _ = _resolve_workspace_file(ws, target_path)
    _, files, import_edges, py_map, truncated = _scan_workspace_graph(ws)

    file_mod = {f["path"]: f["module_id"] for f in files}
    out_imports: Dict[str, Set[str]] = defaultdict(set)
    in_imports: Dict[str, Set[str]] = defaultdict(set)
    for edge in import_edges:
        out_imports[edge["from"]].add(edge["to"])
        in_imports[edge["to"]].add(edge["from"])

    direct_deps = sorted(out_imports.get(norm_path, ()))
    direct_importers = sorted(in_imports.get(norm_path, ()))
    direct_set = set(direct_importers) | {norm_path}

    transitive_importers: List[Dict[str, str]] = []
    seen_trans: Set[str] = set()
    for via in direct_importers:
        for upstream in sorted(in_imports.get(via, ())):
            if upstream in direct_set or upstream in seen_trans:
                continue
            seen_trans.add(upstream)
            transitive_importers.append({"path": upstream, "via": via})
            if len(transitive_importers) >= _MAX_TRANSITIVE_IMPORTERS:
                break
        if len(transitive_importers) >= _MAX_TRANSITIVE_IMPORTERS:
            break

    affected_modules = sorted({
        file_mod[p]
        for p in (*direct_importers, *(item["path"] for item in transitive_importers))
        if p in file_mod
    })

    result: Dict[str, Any] = {
        "ok": True,
        "workspace": str(ws),
        "target_path": norm_path,
        "module_id": file_mod.get(norm_path, ""),
        "symbol_filter": symbol or None,
        "truncated": truncated,
        "direct_dependencies": direct_deps,
        "direct_importers": direct_importers,
        "transitive_importers": transitive_importers,
        "affected_modules": affected_modules,
    }

    if norm_path.lower().endswith(".py"):
        file_entry = next((f for f in py_map.get("files", []) if f["path"] == norm_path), None)
        defined_functions = file_entry["functions"] if file_entry else []
        calls = py_map.get("calls", [])

        incoming_by_fn: Dict[Tuple[str, str], List[Tuple[str, str]]] = defaultdict(list)
        for c in calls:
            src_key = (c["source"], c["caller"])
            dst_key = (c["target"], c["callee"])
            if src_key != dst_key:
                incoming_by_fn[dst_key].append(src_key)

        direct_callers: List[Dict[str, str]] = []
        outgoing_calls: List[Dict[str, str]] = []
        for c in calls:
            if c["target"] == norm_path:
                if symbol and c["callee"] != symbol:
                    continue
                direct_callers.append({
                    "source": c["source"],
                    "caller": c["caller"],
                    "callee": c["callee"],
                    "cross_file": c["source"] != norm_path,
                })
            if c["source"] == norm_path:
                if symbol and c["caller"] != symbol:
                    continue
                outgoing_calls.append({
                    "caller": c["caller"],
                    "target": c["target"],
                    "callee": c["callee"],
                    "cross_file": c["target"] != norm_path,
                })

        direct_caller_pairs = {(c["source"], c["caller"]) for c in direct_callers}
        indirect_callers: List[Dict[str, str]] = []
        seen_indirect: Set[Tuple[str, str, str, str, str]] = set()
        for dc in direct_callers:
            via_key = (dc["source"], dc["caller"])
            for up_path, up_caller in sorted(incoming_by_fn.get(via_key, ())):
                if (up_path, up_caller) == (norm_path, dc["callee"]) or (up_path, up_caller) in direct_caller_pairs:
                    continue
                sig = (up_path, up_caller, dc["source"], dc["caller"], dc["callee"])
                if sig in seen_indirect:
                    continue
                seen_indirect.add(sig)
                indirect_callers.append({
                    "source": up_path,
                    "caller": up_caller,
                    "via_path": dc["source"],
                    "via": dc["caller"],
                    "callee": dc["callee"],
                })
                if len(indirect_callers) >= _MAX_INDIRECT_CALLERS:
                    break
            if len(indirect_callers) >= _MAX_INDIRECT_CALLERS:
                break

        result["python"] = {
            "defined_functions": defined_functions,
            "direct_callers": direct_callers,
            "indirect_callers": indirect_callers,
            "outgoing_calls": outgoing_calls,
        }

    return result


def preflight_candidate_architecture(
    workspace_dir: Path,
    target_path: str,
    candidate_text: str,
    *,
    base_text: Optional[str] = None,
    base_digest: Optional[str] = None,
    rules_path: Optional[Path] = None,
    include_local_rules: bool = True,
    coupling_threshold: Optional[int] = None,
    fail_on_new_cycle: bool = False,
    fail_on_new_violation: bool = False,
) -> Dict[str, Any]:
    """Run in-memory pre-apply architecture preflight without modifying any disk file."""
    ws = _resolve_workspace(workspace_dir)
    norm_path, full = _resolve_workspace_file(ws, target_path)
    if not isinstance(candidate_text, str):
        raise ArchEngineError("invalid_input", "candidate_text must be a string")

    policy = load_effective_rules(ws, rules_path=rules_path, include_local=include_local_rules)
    threshold = coupling_threshold if coupling_threshold is not None else policy["coupling_threshold"]

    raw_base = _read_regular_file_bytes(full, project_map._MAX_SOURCE_CHARS)
    disk_digest = hashlib.sha256(raw_base).hexdigest()
    if base_digest is not None:
        if not isinstance(base_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", base_digest):
            raise ArchEngineError("invalid_base_digest", "base_digest must be a 64-char lowercase SHA-256 hex string")
        if base_digest != disk_digest:
            return {
                "ok": False,
                "status": "stale",
                "target_path": norm_path,
                "expected_base_digest": base_digest,
                "actual_base_digest": disk_digest,
                "passed": False,
                "failure_reasons": ["Workspace file changed since base_digest was captured"],
            }
    try:
        resolved_base_text = base_text if base_text is not None else raw_base.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ArchEngineError("unsupported_encoding", f"Target file is not valid UTF-8: {norm_path}") from exc

    stats = {"truncated": False}
    rel_files = project.scan_workspace_files(ws, ws.parent, max_depth=8, map_stats=stats, include_app=True)
    if norm_path not in rel_files:
        rel_files.append(norm_path)

    preview = review_architecture.preview(
        ws, rel_files, norm_path, resolved_base_text, candidate_text, base_digest=disk_digest
    )
    status = preview.get("status", "incomplete")
    if status != "ok":
        return {
            "ok": status in ("unsupported",),
            "status": status,
            "target_path": norm_path,
            "base_digest": disk_digest,
            "rules_source": policy["source"],
            "rules_count": len(policy["rules"]),
            "passed": status == "unsupported",
            "failure_reasons": [] if status == "unsupported" else [f"Architecture preflight status: {status}"],
        }

    before_side = preview["before"]
    after_side = preview["after"]
    before_graph = analyze_import_graph(before_side["files"], before_side["edges"], coupling_threshold=threshold)
    after_graph = analyze_import_graph(after_side["files"], after_side["edges"], coupling_threshold=threshold)

    before_edges = {(e["from"], e["to"]): e for e in before_side["edges"] if e.get("kind") == "import"}
    after_edges = {(e["from"], e["to"]): e for e in after_side["edges"] if e.get("kind") == "import"}
    added_imports = [after_edges[k] for k in sorted(after_edges.keys() - before_edges.keys())]
    removed_imports = [before_edges[k] for k in sorted(before_edges.keys() - after_edges.keys())]

    before_fc_keys = {tuple(c["members"]) for c in before_graph["file_cycles"]}
    after_fc_keys = {tuple(c["members"]) for c in after_graph["file_cycles"]}
    new_file_cycles = [c for c in after_graph["file_cycles"] if tuple(c["members"]) not in before_fc_keys]
    resolved_file_cycles = [c for c in before_graph["file_cycles"] if tuple(c["members"]) not in after_fc_keys]

    before_mc_keys = {tuple(c["members"]) for c in before_graph["module_cycles"]}
    after_mc_keys = {tuple(c["members"]) for c in after_graph["module_cycles"]}
    new_module_cycles = [c for c in after_graph["module_cycles"] if tuple(c["members"]) not in before_mc_keys]
    resolved_module_cycles = [c for c in before_graph["module_cycles"] if tuple(c["members"]) not in after_mc_keys]

    before_viol = {
        (v["from"], v["to"], v["source"], v["target"]): v
        for v in evaluate_rules(before_side["files"], before_side["edges"], policy["rules"])
    }
    after_viol = {
        (v["from"], v["to"], v["source"], v["target"]): v
        for v in evaluate_rules(after_side["files"], after_side["edges"], policy["rules"])
    }
    added_violations = [after_viol[k] for k in sorted(after_viol.keys() - before_viol.keys())]
    removed_violations = [before_viol[k] for k in sorted(before_viol.keys() - after_viol.keys())]
    unchanged_violations = [after_viol[k] for k in sorted(after_viol.keys() & before_viol.keys())]
    blocking_added = [v for v in added_violations if v["severity"] == "block"]

    before_deg = {m["id"]: m["degree"] for m in before_graph["modules"]}
    after_deg = {m["id"]: m["degree"] for m in after_graph["modules"]}
    coupling_changes = []
    for mid in sorted(before_deg.keys() | after_deg.keys()):
        b_d = before_deg.get(mid, 0)
        a_d = after_deg.get(mid, 0)
        if b_d != a_d:
            coupling_changes.append({"module_id": mid, "before_degree": b_d, "after_degree": a_d, "delta": a_d - b_d})

    python_diff = None
    if norm_path.lower().endswith(".py"):
        py_diff = project_map.build_project_map_diff(
            ws, rel_files, norm_path, resolved_base_text, candidate_text, base_digest=disk_digest
        )
        if py_diff.get("ok"):
            python_diff = {
                "status": py_diff["status"],
                "functions": py_diff["functions"],
                "calls": py_diff["calls"],
            }

    failure_reasons: List[str] = []
    if blocking_added:
        failure_reasons.append(f"Introduces {len(blocking_added)} blocking architecture rule violation(s)")
    if fail_on_new_violation and added_violations and not blocking_added:
        failure_reasons.append(f"Introduces {len(added_violations)} new architecture rule violation(s)")
    if (fail_on_new_cycle or policy["fail_on_cycles"]) and new_file_cycles:
        failure_reasons.append(f"Introduces or expands {len(new_file_cycles)} file dependency cycle(s)")
    if (fail_on_new_cycle or policy["fail_on_module_cycles"]) and new_module_cycles:
        failure_reasons.append(f"Introduces or expands {len(new_module_cycles)} module dependency cycle(s)")

    return {
        "ok": True,
        "status": "ok",
        "target_path": norm_path,
        "base_digest": disk_digest,
        "rules_source": policy["source"],
        "rules_count": len(policy["rules"]),
        "added_imports": added_imports,
        "removed_imports": removed_imports,
        "new_file_cycles": new_file_cycles,
        "resolved_file_cycles": resolved_file_cycles,
        "new_module_cycles": new_module_cycles,
        "resolved_module_cycles": resolved_module_cycles,
        "rule_violations": {
            "added": added_violations,
            "removed": removed_violations,
            "unchanged": unchanged_violations,
            "blocking_added": blocking_added,
        },
        "coupling_changes": coupling_changes,
        "python_diff": python_diff,
        "passed": len(failure_reasons) == 0,
        "failure_reasons": failure_reasons,
    }


def read_file_boundaries(workspace_dir: Path, target_path: str) -> Dict[str, Any]:
    """Read @AI:* protocol boundaries, active constraints, and exact on-disk SHA-256 digest."""
    ws = _resolve_workspace(workspace_dir)
    norm_path, full = _resolve_workspace_file(ws, target_path)
    raw = _read_regular_file_bytes(full, _MAX_BOUNDARY_BYTES)
    base_digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as exc:
        raise ArchEngineError("unsupported_encoding", f"File is not valid UTF-8: {norm_path}") from exc

    lang_spec = get_language_by_filename(norm_path)
    parsed = parse_document(text, filename=norm_path)
    counts, rows = collab._build_ownership_view(parsed)
    seg_by_id = {s["id"]: s for s in parsed.get("segments", [])}

    locked_blocks = []
    edit_blocks = []
    constraints = []
    context_blocks = []
    skip_blocks = []
    all_forbid_tokens: List[str] = []
    all_forbid_imports: List[str] = []

    for row in rows:
        tag = row["tag"]
        if tag == "LOCK":
            locked_blocks.append({
                "id": row["block_id"] or row["id"],
                "signature": row["signature"],
                "purpose_comment": row["purpose_comment"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "block_hash": row["block_hash"],
                "has_explicit_end": row["has_explicit_end"],
            })
        elif tag == "EDIT":
            edit_blocks.append({
                "id": row["block_id"] or row["id"],
                "signature": row["signature"],
                "purpose_comment": row["purpose_comment"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "has_explicit_end": row["has_explicit_end"],
            })
        elif tag == "CONSTRAINT":
            seg = seg_by_id.get(row["id"], {})
            forbid_tokens, forbid_imports = collab._extract_forbidden_tokens(seg)
            for tok in forbid_tokens:
                if tok not in all_forbid_tokens:
                    all_forbid_tokens.append(tok)
            for imp in forbid_imports:
                if imp not in all_forbid_imports:
                    all_forbid_imports.append(imp)
            constraints.append({
                "id": row["block_id"] or row["id"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "text": (row["raw_text"] or "").strip(),
                "forbid_tokens": forbid_tokens,
                "forbid_imports": forbid_imports,
            })
        elif tag == "CONTEXT":
            context_blocks.append({
                "id": row["block_id"] or row["id"],
                "signature": row["signature"],
                "purpose_comment": row["purpose_comment"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
            })
        elif tag == "SKIP":
            skip_blocks.append({
                "id": row["block_id"] or row["id"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "line_count": row["line_count"],
            })

    guidance = [
        "Do NOT modify, delete, or rewrite any line inside @AI:LOCK blocks.",
        "Obey all @AI:CONSTRAINT rules (including FORBID and FORBID_IMPORT).",
        "Focus edits on @AI:EDIT blocks when present, and preserve existing @AI:* markers.",
        "Pass base_digest verbatim when submitting a proposal via vibedoc_propose_change.",
    ]

    return {
        "ok": True,
        "workspace": str(ws),
        "path": norm_path,
        "base_digest": base_digest,
        "language": lang_spec.label if lang_spec else "Text",
        "line_count": len(text.splitlines()),
        "counts": counts,
        "has_boundaries": any(counts.get(k, 0) > 0 for k in ("LOCK", "EDIT", "CONSTRAINT", "CONTEXT", "SKIP")),
        "locked_blocks": locked_blocks,
        "edit_blocks": edit_blocks,
        "constraints": constraints,
        "context_blocks": context_blocks,
        "skip_blocks": skip_blocks,
        "forbid_tokens": all_forbid_tokens,
        "forbid_imports": all_forbid_imports,
        "protocol_guidance": guidance,
    }


def format_arch_report_markdown(report: Dict[str, Any]) -> str:
    """Render an arch check or preflight report as compact GitHub-friendly Markdown."""
    lines: List[str] = []
    if "added_imports" in report:
        # Preflight report
        status_badge = "PASS" if report.get("passed") else "FAIL"
        lines.append(f"## VibeDoc Architecture Preflight — {status_badge}")
        lines.append("")
        lines.append(f"- **Target**: `{report.get('target_path', '')}`")
        lines.append(f"- **Status**: `{report.get('status', '')}` | **Rules**: `{report.get('rules_source', 'none')}` ({report.get('rules_count', 0)})")
        if report.get("failure_reasons"):
            lines.append("- **Gate Failures**: " + "; ".join(report["failure_reasons"]))
        added_imp = report.get("added_imports") or []
        removed_imp = report.get("removed_imports") or []
        lines.append(f"- **Import Edge Delta**: `+{len(added_imp)}` / `-{len(removed_imp)}`")
        if added_imp:
            lines.append("")
            lines.append("### Added Static Imports")
            for e in added_imp:
                loc = f" (L{e['line']})" if e.get("line") else ""
                lines.append(f"- `{e['from']}` -> `{e['to']}`{loc}")
        new_mc = report.get("new_module_cycles") or []
        new_fc = report.get("new_file_cycles") or []
        if new_mc or new_fc:
            lines.append("")
            lines.append("### New / Expanded Dependency Cycles")
            for c in new_mc:
                lines.append("- **Module cycle**: `" + " -> ".join(c["path"]) + "`")
            for c in new_fc:
                lines.append("- **File cycle**: `" + " -> ".join(c["path"]) + "`")
        rv = report.get("rule_violations") or {}
        added_v = rv.get("added") or []
        if added_v:
            lines.append("")
            lines.append("### New Architecture Rule Violations")
            lines.append("| Severity | Rule | From | To | Reason |")
            lines.append("| --- | --- | --- | --- | --- |")
            for v in added_v:
                rule_desc = f"{v['kind']} `{v['source']}` -> `{v['target']}`"
                lines.append(f"| `{v['severity']}` | {rule_desc} | `{v['from']}` | `{v['to']}` | {v.get('reason', '')} |")
        return "\n".join(lines) + "\n"

    # Workspace arch check report
    status_badge = "PASS" if report.get("passed") else "FAIL"
    lines.append(f"## VibeDoc Architecture Check — {status_badge}")
    lines.append("")
    lines.append(
        f"- **Files**: {report.get('files_count', 0)} | **Modules**: {report.get('modules_count', 0)} | "
        f"**Static Imports**: {report.get('import_edges_count', 0)}"
    )
    lines.append(
        f"- **Rules Source**: `{report.get('rules_source', 'none')}` ({report.get('rules_count', 0)} rules) | "
        f"**Violations**: {len(report.get('violations', []))} (blocking: {len(report.get('blocking_violations', []))})"
    )
    lines.append(
        f"- **Cycles**: {len(report.get('module_cycles', []))} module cycle(s), {len(report.get('file_cycles', []))} file cycle(s)"
    )
    if report.get("truncated"):
        lines.append("- **Warning**: Workspace scan hit safety budgets (`truncated=true`).")
    if report.get("failure_reasons"):
        lines.append("- **Gate Failures**: " + "; ".join(report["failure_reasons"]))

    violations = report.get("violations") or []
    if violations:
        lines.append("")
        lines.append("### Rule Violations")
        lines.append("| Severity | Rule | From | To | Reason |")
        lines.append("| --- | --- | --- | --- | --- |")
        for v in violations:
            rule_desc = f"{v['kind']} `{v['source']}` -> `{v['target']}`"
            lines.append(f"| `{v['severity']}` | {rule_desc} | `{v['from']}` | `{v['to']}` | {v.get('reason', '')} |")

    mod_cycles = report.get("module_cycles") or []
    file_cycles = report.get("file_cycles") or []
    if mod_cycles or file_cycles:
        lines.append("")
        lines.append("### Circular Dependencies")
        for c in mod_cycles:
            lines.append("- **Module cycle**: `" + " -> ".join(c["path"]) + "`")
        for c in file_cycles:
            lines.append("- **File cycle**: `" + " -> ".join(c["path"]) + "`")

    high = report.get("high_coupling") or []
    if high:
        lines.append("")
        lines.append(f"### High-Coupling Modules (degree >= {report.get('coupling_threshold', 4)})")
        lines.append("| Module | Degree | Incoming | Outgoing |")
        lines.append("| --- | ---: | ---: | ---: |")
        for m in high:
            lines.append(f"| `{m['id']}` | {m['degree']} | {len(m['incoming'])} | {len(m['outgoing'])} |")

    return "\n".join(lines) + "\n"
