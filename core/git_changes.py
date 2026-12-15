"""Compare Git snapshots. Only the HEAD to workspace view can propose restores."""

import difflib
import hashlib
import json
from pathlib import Path

from core import content_adapters, git_impact, git_snapshot, workspace_collab
from core.parser import TAG_LINE_RE
from core.review_service import ReviewError

_MAX_HUNKS = 512


def _binding(root, snapshot, examples_only):
    # A function's callers can change even when its own file has not. Bind
    # the detail request to both complete inventories, including missing files.
    digest = hashlib.sha256()
    if "base" in snapshot:
        # Commit pairs can share identical trees. Bind the ordered revision IDs
        # and keep historical detail tokens separate from live restore tokens.
        digest.update(b"history\0" + snapshot["base"].encode("ascii") + b"\0")
    for part in (str(root), snapshot["head"], str(examples_only), str(snapshot["skipped"])):
        digest.update(part.encode() + b"\0")
    for side in ("before", "after"):
        digest.update(side.encode() + b"\0")
        for path, raw in sorted(snapshot[side].items()):
            digest.update(path.encode() + b"\0")
            digest.update(hashlib.sha256(raw).digest())
        digest.update(b"\0")
    return digest.hexdigest()


def _text(raw):
    return raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def _protected_lines(text, path):
    """Use the same baseline objects as change review, including Python comments."""
    if not any(TAG_LINE_RE.match(line) for line in text.splitlines() if "@ai:" in line.lower()):
        return {}
    analyze = (content_adapters._analyze_python_blocks if path.lower().endswith(".py")
               else content_adapters._analyze_generic_source_blocks)
    info = analyze(text, path)
    return {i: obj["tag"] for obj in info["objects"] if obj["tag"] in ("LOCK", "CONSTRAINT")
            for i in range(obj["start_line"] - 1, obj["end_line"])}


def _compare(path, base, saved, *, detail=False, run_tags=None):
    """Return line edits in the shape used by VibeReviewCompare, sans duplicated source."""
    # Preserve final-newline edits so list counts match the two-column view.
    a, b = base.splitlines(keepends=True), saved.splitlines(keepends=True)
    if max(len(a), len(b)) > 12000 or max(len(base), len(saved)) > 1000000:
        return {"limited": True, "protected": []}
    protected = _protected_lines(base, path)
    touched, lines = set(), []
    added = removed = runs = 0
    for op, i, end, j, stop in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if op == "equal":
            continue
        runs += 1
        removed += end - i
        added += stop - j
        # A pure insertion before the opening marker is outside the block.
        tags = {protected[k] for k in range(i, end) if k in protected}
        if op == "insert" and i in protected and protected.get(i - 1) == protected[i]:
            tags.add(protected[i])
        touched.update(tags)
        if run_tags is not None:
            run_tags[i, end, j, stop] = tags
        if detail:
            lines.extend({"type": "del", "orig_line": k + 1, "cand_line": None,
                          "in_lock": protected.get(k) == "LOCK"} for k in range(i, end))
            lines.extend({"type": "add", "orig_line": None, "cand_line": k + 1,
                          "in_lock": "LOCK" in tags} for k in range(j, stop))
    if detail:
        return {"base_text": base, "candidate_text": saved, "change_count": runs,
                "revision": {"diff_payload": {"diff_lines": lines}}}
    return {"added": added, "removed": removed, "protected": sorted(touched)}


def _group_changes(path, detail, run_tags):
    """Keep review dependencies indivisible and internal adapter IDs off the wire."""
    if (not 0 < detail.get("change_count", 0) <= _MAX_HUNKS or path.strip() != path
            or ":" in path.split("/")[0] or "\\" in path):
        return [], []
    hunks, _ = content_adapters.extract_source_change_groups(
        detail["base_text"], detail["candidate_text"], path)
    # The adapter links all hunks sharing a baseline object to each other.
    groups = {}
    for h in hunks:
        key = frozenset([h["group_id"], *h["dependencies"]])
        i, end = h["base_span"]
        j, stop = h["cand_span"]
        group = groups.setdefault(key, {
            "id": len(groups) + 1, "before_line": i + 1, "after_line": j + 1,
            "added": 0, "removed": 0, "protected": [], "parts": [],
        })
        group["added"] += stop - j
        group["removed"] += end - i
        # Review conservatively associates insertions with adjacent objects.
        # Display the same protected spans as the Git list and line comparison.
        group["protected"] = sorted(set(group["protected"]) | run_tags[i, end, j, stop])
        excerpt = h["candidate_text"].strip() or h["base_text"].strip()
        group["parts"].append({"before_line": i + 1, "after_line": j + 1,
                               "removed": end - i, "added": stop - j,
                               "excerpt": excerpt[:120].partition("\n")[0]})
    return hunks, list(groups.items())


def _file_detail(path, base, saved):
    run_tags = {}
    detail = _compare(path, base, saved, detail=True, run_tags=run_tags)
    hunks, groups = _group_changes(path, detail, run_tags)
    detail["groups"] = [group for _, group in groups]
    return detail, hunks, groups


def _bound_snapshot(root, files, data, examples_only):
    """Validate the whole workspace, even when only one caller is being viewed."""
    path, binding = data.get("path"), data.get("binding")
    if not isinstance(path, str) or not path or not isinstance(binding, str) or not binding:
        raise ReviewError("missing_binding", "Expected a file and its Git snapshot binding")
    snapshot = git_snapshot.capture(root, files, examples_only=examples_only)
    if snapshot["status"] != "ok" or binding != _binding(root, snapshot, examples_only):
        raise ReviewError("stale_snapshot", "Files or Git HEAD changed. Refresh before continuing.", 409)
    return snapshot


def _validate_restore(restore):
    if (not isinstance(restore, list) or not 0 < len(restore) <= _MAX_HUNKS
            or any(type(n) is not int or n < 1 for n in restore) or len(set(restore)) != len(restore)):
        raise ReviewError("invalid_selection", "Expected unique change group IDs")


def _reconstruct(snapshot, data, *, require_preview):
    """The proposal and definition preview use the same server-generated text."""
    path, binding, restore = data["path"], data["binding"], data["restore"]
    if path not in snapshot["before"] or path not in snapshot["after"]:
        raise ReviewError("unsupported_selection", "Only existing modified files are selectable", 422)
    raw = snapshot["after"][path]
    base, saved = _text(snapshot["before"][path]), _text(raw)
    _, hunks, groups = _file_detail(path, base, saved)
    if not groups:
        raise ReviewError("unsupported_selection", "No selectable text changes", 422)
    if max(restore) > len(groups):
        raise ReviewError("invalid_selection", "Unknown change group ID")
    keep = [key for keys, group in groups if group["id"] not in restore for key in keys]
    candidate, _ = content_adapters.compose_source_from_selected_groups(base, saved, hunks, keep)
    if saved == candidate:
        raise ReviewError("empty_selection", "Selection makes no change")
    detail = _compare(path, saved, candidate, detail=True)
    if detail.get("limited") or detail["change_count"] > _MAX_HUNKS:
        raise ReviewError("unsupported_selection", "Result exceeds review limits", 422)
    payload = json.dumps([binding, path, sorted(restore), candidate], ensure_ascii=False)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if require_preview and data.get("preview_digest") != digest:
        raise ReviewError("stale_preview", "Preview this selection again before continuing", 409)
    return detail, digest


def definition(root: Path, files, data, *, examples_only=False):
    """Resolve a function in the selected snapshot without reopening the path."""
    side, name = data.get("side"), data.get("name")
    if side not in ("head", "saved", "proposed") or not isinstance(name, str) or not name:
        raise ReviewError("invalid_definition", "Expected a snapshot side and Python function name")
    if side == "proposed":
        _validate_restore(data.get("restore"))
    snapshot = _bound_snapshot(root, files, data, examples_only)
    path = data["path"]
    result = {"binding": data["binding"], "side": side, "path": path, "name": name}
    raw = snapshot["before" if side == "head" else "after"].get(path)
    if raw is None or not path.endswith(".py"):
        raise ReviewError("missing_definition", "File unavailable in this snapshot", 404)
    if side == "proposed":
        detail, result["preview_digest"] = _reconstruct(snapshot, data, require_preview=True)
        raw = detail["candidate_text"].encode()
    excerpt = _definition_excerpt(raw, path, name)
    if excerpt is None:
        raise ReviewError("missing_definition", "No unambiguous function definition in this snapshot", 404)
    return {**result, **excerpt}


def selection(root: Path, files, data, *, examples_only=False, propose=False):
    """Reconstruct both phases from Git and disk. Never trust client-provided source."""
    from core.review_service import get_review_service

    restore = data.get("restore")
    _validate_restore(restore)
    snapshot = _bound_snapshot(root, files, data, examples_only)
    detail, digest = _reconstruct(snapshot, data, require_preview=propose)
    path, candidate = data["path"], detail["candidate_text"]
    result = {"path": path, "binding": data["binding"], "preview_digest": digest}
    if not propose:
        impact = git_impact.preview(snapshot["after"], path, candidate,
                                    partial=snapshot.get("skipped_python", False))
        return {**result, "detail": detail, "impact": impact}
    raw = snapshot["after"][path]
    head = snapshot["head"]
    created = get_review_service(root).create_proposal(
        target_path=path, candidate_text=candidate, expected_base_digest=hashlib.sha256(raw).hexdigest(),
        source_kind="external_unknown", verified_by_host=False, run_checks_now=True,
        policy_overrides={"require_per_revision_approval": True, "allow_task_authorization_apply": False},
        title=f"Git · {path} · {head[:8]}",
        reason=f"将 {len(restore)} 组改动还原到 {head[:8]} / Restore {len(restore)} change groups to {head[:8]}",
        metadata={"git_head": head, "restore": sorted(restore), "preview_digest": digest})
    return {**result, "proposal_id": created["proposal"]["proposal_id"],
            "revision_binding": created["revision"]["binding_digest"]}


def _architecture(snapshot, files, impact):
    """Reconstruct each map from the same bytes used to bind the Git diff."""
    if snapshot["skipped"] or "graphs" not in impact:
        # A skipped file might be the last surviving member of its module.
        return {"status": "incomplete"}

    # A Git-ignored SKILL.md can still define a local project boundary.
    # Preserve those on both sides without leaking ignored files into the
    # inventory. Tracked markers can be added or deleted and belong only
    # to the side in which they occur.
    local = set(files).difference(snapshot["before"], snapshot["after"])
    shared = workspace_collab._skill_folders(local)
    result = {"status": "ok" if impact["status"] == "ok" else "partial"}
    for side in ("before", "after"):
        sources, graph = snapshot[side], impact["graphs"][side]
        folders = shared | workspace_collab._skill_folders(sources)
        members = []
        for path in sorted(sources):
            key, label, _ = workspace_collab._infer_module_key(path, folders)
            members.append({"path": path, "module_id": key, "module_label": label,
                            "functions": graph["function_counts"].get(path, 0)})
        result[side] = {"files": members, "edges": []}

    # Publish edges atomically. Never compare a complete map against a prefix.
    if result["status"] == "ok":
        for side in ("before", "after"):
            if side == "after" and snapshot["before"] == snapshot["after"]:
                result["after"]["edges"] = result["before"]["edges"]
                break
            edges = workspace_collab.snapshot_edges(snapshot[side], impact["graphs"][side]["imports"])
            if edges is None:
                result["status"] = "partial"
                result["before"]["edges"] = []
                break
            result[side]["edges"] = edges
    return result


def changes(root: Path, files, *, examples_only=False, path=None, binding=None, architecture=False,
            revisions=None):
    """Only a second, bound request can return the selected file's source text."""
    if revisions is None:
        snapshot = git_snapshot.capture(root, files, examples_only=examples_only)
    else:
        snapshot = git_snapshot.capture_commits(root, *revisions, examples_only=examples_only)
    if snapshot["status"] != "ok":
        return {"status": snapshot["status"]}
    metadata = {}
    if revisions is not None:
        metadata["history"] = {"before": snapshot["base"], "after": snapshot["head"]}
        # Today's SKILL.md files, including ignored markers, must not rewrite history.
        files = snapshot["after"].keys()
    token = _binding(root, snapshot, examples_only)
    before, after = snapshot["before"], snapshot["after"]
    changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    if path is not None:
        if binding != token or path not in changed:
            return {"status": "stale"}
        base, saved = _text(before.get(path, b"")), _text(after.get(path, b""))
        if revisions is None and path in before and path in after:
            detail, _, _ = _file_detail(path, base, saved)
        else:
            detail = _compare(path, base, saved, detail=True)
        return {"status": "ok", "path": path, "binding": token, "detail": detail, **metadata}

    python_changed = any(p.endswith(".py") for p in changed)
    impact = (git_impact.analyze(before, after, partial=snapshot.get("skipped_python", False),
                                 include_graphs=architecture)
              if python_changed or architecture else {"status": "ok", "files": {}})
    skill_folders = workspace_collab._skill_folders(files)
    rows = []
    for name in changed:
        status = "added" if name not in before else "removed" if name not in after else "modified"
        base, saved = _text(before.get(name, b"")), _text(after.get(name, b""))
        module_id, _, _ = workspace_collab._infer_module_key(name, skill_folders)
        rows.append({"path": name, "module_id": module_id, "status": status,
                     "analysis": impact["files"].get(name), **git_impact.removal_risks(impact, name),
                     "format_only": status == "modified" and base == saved,
                     **_compare(name, base, saved)})
    result = {"status": "ok", "head": snapshot["head"], "binding": token, "files": rows, **metadata,
              "skipped": snapshot["skipped"], "impact_status": impact["status"] if python_changed else "ok"}
    if architecture:
        result["architecture"] = _architecture(snapshot, files, impact)
    return result


def _definition_excerpt(raw: bytes, path: str, name: str):
    """Show only a definition recognized by the project's Python call index."""
    import ast
    from pathlib import PurePosixPath

    from core.review_crossfile import _analyze_module
    from core.review_impact import _FUNCTIONS, _MAX_SOURCE_CHARS

    if not path.endswith(".py") or len(raw) > _MAX_SOURCE_CHARS:
        return None
    try:
        text = _text(raw)
        tree, definitions, _ = _analyze_module(text, PurePosixPath(path), {})
    except (SyntaxError, ValueError, RuntimeError, OverflowError, MemoryError):
        return None
    start = definitions.get(name)
    if start is None:
        return None
    end = next((fn.end_lineno for fn in ast.walk(tree)
                if isinstance(fn, _FUNCTIONS) and fn.lineno == start), None)
    if end is None:
        return None
    # Use physical Python line numbers. splitlines() also splits form feeds
    # and Unicode separators that may occur inside a comment or string.
    stop = min(end, start - 1 + 40)
    rows = text.split("\n")[start - 1:stop]
    return {"start_line": start, "definition_line": start, "end_line": end,
            "lines": [line[:500] for line in rows],
            "truncated": stop < end or any(len(line) > 500 for line in rows)}
