"""Read-only links between managed review revisions, saved bytes and HEAD."""
import time
from pathlib import Path

from core import git_snapshot as snap
from core.project_map import _read_source
from core.review_service import ReviewError
from core.review_store import sha256_bytes

LIMIT = 80  # Match the review queue
AGENTS = ("agent_sandbox", "agent_workspace", "model")


def _head_files(root, paths):
    try:
        git = snap._command(root, time.monotonic() + snap._MAX_SECONDS)
        head = snap._head(git)
        tree = snap._tree(git, head.decode(), False, set())
        chosen, budget = {}, snap._MAX_TOTAL
        for name in paths:
            if name in tree:
                oid, size = tree[name]
                if size <= min(budget, snap._MAX_FILE):
                    chosen[name] = oid, size
                    budget -= size
        blobs = snap._blobs(git, dict(chosen.values()))
        snap._check_head(git, head)
        return head.decode(), {p: sha256_bytes(blobs[oid]) for p, (oid, _) in chosen.items()}
    except (snap._Unavailable, OSError, ValueError, IndexError):
        return "", {}


def _match(digest, revision):
    if not digest:
        return "unknown"
    if digest == revision["candidate_digest"]:
        return "candidate"
    return "base" if digest == revision["base_digest"] else "different"


def _summary(group):
    out = {"label": str(group.get("symbol") or group.get("path") or
                        group.get("group_id", ""))[:150], "protected": bool(group.get("touches_protected"))}
    for key in ("base_span", "cand_span"):
        if key in group:
            start, end = group[key]
            out[key] = [start + 1, end - start]
    return out


def report(service):
    """Never expose prompts, full diffs or arbitrary metadata. Claims do not prove authorship."""
    store = service.store
    proposals = store.list_proposals(limit=LIMIT + 1)
    rows = []
    for p in proposals[:LIMIT]:
        claimed = p["metadata"].get("claimed_source_kind")
        source = p["source_kind"]
        if p["is_demo"] or source == "demo_simulator" or claimed == "demo_simulator":
            continue
        via_mcp = source == "imported" and p["metadata"].get("transport") == "mcp"
        if not via_mcp and source not in AGENTS and claimed not in AGENTS and not p.get("task_auth_id"):
            continue
        rev = store.get_proposal_revision(p["proposal_id"], p["current_revision"])
        if not rev:
            continue
        auth = store.get_task_authorization(p["task_auth_id"]) if p.get("task_auth_id") else None
        groups = rev["change_groups"]
        counts = {}
        if groups and all("base_span" in g and "cand_span" in g for g in groups):
            for key, span in (("added", "cand_span"), ("removed", "base_span")):
                counts[key] = sum(g[span][1] - g[span][0] for g in groups)
        rows.append((rev, {
            "proposal_id": p["proposal_id"], "target_path": p["target_path"],
            "title": p["title"][:180], "revision": rev["revision"], "status": p["status"],
            "binding_digest": rev["binding_digest"], "updated_at": p["updated_at"],
            "source": "mcp" if via_mcp else source if source in AGENTS else "unknown",
            "verified_channel": bool(p["verified_by_host"] and source in AGENTS),
            "task": p["task_auth_id"] if auth else p["proposal_id"],
            "task_title": auth["title"][:180] if auth else p["title"][:180],
            "group_count": len(groups), "groups": [_summary(g) for g in groups[:12]], **counts,
        }))
    paths = dict.fromkeys(r["target_path"] for _, r in rows)
    head, committed = _head_files(service.workspace_dir, paths) if paths else ("", {})
    saved, budget = {}, snap._MAX_TOTAL
    for name in paths:
        try:
            service._resolve_workspace_file(name)
            limit = min(snap._MAX_FILE, budget)
            raw = _read_source(service.workspace_dir, Path(name), limit)
            if len(raw) <= limit:
                saved[name] = sha256_bytes(raw)
                budget -= len(raw)
        except (OSError, ValueError, RuntimeError, ReviewError):
            continue
    for rev, row in rows:
        path = row["target_path"]
        row.update(disk=_match(saved.get(path), rev), head=_match(committed.get(path), rev))
    return {"items": [r for _, r in rows], "head": head, "limit": LIMIT, "more": len(proposals) > LIMIT}
