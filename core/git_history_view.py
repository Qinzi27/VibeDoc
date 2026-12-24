"""Bounded, read-only branch graph and line attribution for one local workspace."""

import hashlib
import time
from pathlib import Path

from core import git_snapshot as snapshot
from core.project_map import _read_source
from core.review_service import ReviewError

_GRAPH_LIMIT = 600
_REF_LIMIT = 512
_PAGE = 150
_EXCERPT = 1000
_LOG_ARGS = ("log", "-z", "--no-patch", "--no-notes", "--no-show-signature", "--no-color",
             "--no-decorate", "--encoding=UTF-8", "--format=%H%x09%P%x09%aI%x09%an%x09%s")


def _number(query, name, default, maximum):
    value = query.get(name, str(default))
    if not (isinstance(value, str) and len(value) <= 8 and value.isascii() and
            value.isdecimal() and 1 <= int(value) <= maximum):
        raise ReviewError("invalid_page", "Invalid history range.")
    return int(value)


def _read(root, query, callback):
    try:
        root = root.resolve(strict=True)
        git = snapshot._command(root, time.monotonic() + snapshot._MAX_SECONDS)
        head = snapshot._head(git)
        if query.get("head", head.decode()) != head.decode():
            raise snapshot._Unavailable("stale")
        result = callback(root, git, head.decode(), query)
        snapshot._check_head(git, head)
        return {"head": head.decode(), **result}
    except ReviewError:
        raise
    except snapshot._Unavailable as exc:
        raise ReviewError(str(exc), "Cannot read local Git history.", 409) from exc
    except (ValueError, RuntimeError, OSError):
        raise ReviewError("history_error", "Cannot read local Git history.", 422) from None


def _commits(raw):
    rows = []
    for record in snapshot._records(raw):
        oid, parents, date, author, subject = record.split(b"\t", 4)
        parents = parents.split()
        if len(parents) > 64 or not all(snapshot._OID.fullmatch(v) for v in [oid, *parents]):
            raise snapshot._Unavailable("incomplete")
        rows.append({"id": oid.decode(), "parents": [v.decode() for v in parents],
                     "date": date.decode("ascii")[:32], "author": author.decode(errors="replace")[:100],
                     "subject": subject.decode(errors="replace")[:240]})
    return rows


def _graph(root, git, head, query):
    limit = _number(query, "limit", 100, _GRAPH_LIMIT)
    branch = query.get("branch", "all")
    current = git("rev-parse", "--symbolic-full-name", "HEAD").strip().decode(errors="replace")
    refs = git("for-each-ref", "--format=%(objectname)%09%(refname)%09%(symref)",
               "--sort=refname", f"--count={_REF_LIMIT + 1}", "refs/heads/", "refs/remotes/")
    labels = []
    for line in refs.split(b"\n"):
        if not line:
            continue
        oid, name, sym = line.split(b"\t")
        if sym or not snapshot._OID.fullmatch(oid):
            continue
        try:
            name = name.decode()
        except UnicodeDecodeError:
            continue
        labels.append({"id": oid.decode(), "ref": name, "current": name == current})
    tips = {label["ref"]: label["id"] for label in labels[:_REF_LIMIT]}
    if branch == "all":
        revisions = (head, "--branches", "--remotes")
    elif branch == "HEAD":
        revisions = (head,)
    elif isinstance(branch, str) and branch in tips:
        revisions = (tips[branch],)
    else:
        raise ReviewError("invalid_branch", "Choose an existing branch.", 422)
    rows = _commits(git(*_LOG_ARGS, "--topo-order", f"--max-count={limit + 1}", *revisions, "--"))
    # The map's historical comparisons intentionally accept only HEAD ancestry.
    # A bounded sample can under-report eligibility, never grant it to another tip.
    known = set(git("rev-list", "--topo-order", f"--max-count={_GRAPH_LIMIT * 2}",
                    head, "--").decode().splitlines())
    for row in rows:
        row["comparable"] = row["id"] in known
    return {"commits": rows[:limit], "branches": labels[:_REF_LIMIT],
            "branches_limited": refs.count(b"\n") > _REF_LIMIT,
            "more": len(rows) > limit, "maximum": _GRAPH_LIMIT}


def graph(root: Path, query: dict) -> dict:
    """Return actual parent links with local and remote-tracking branch tips."""
    return _read(root, query, _graph)


def _authors(raw, start, count):
    # Read only object IDs and final line numbers. Never send mail addresses,
    # raw porcelain headers or source text from another path to the UI.
    ids = []
    oid = None
    for line in raw.split(b"\n"):
        if not line:
            continue
        if oid is None:
            fields = line.split()
            if (len(fields) not in (3, 4) or not snapshot._OID.fullmatch(fields[0])
                    or int(fields[2]) != start + len(ids)):
                raise snapshot._Unavailable("incomplete")
            oid = fields[0].decode()
        elif line.startswith(b"\t"):
            ids.append(oid)
            oid = None
    if oid is not None or len(ids) != count:
        raise snapshot._Unavailable("incomplete")
    return ids


def _blame(root, git, head, query):
    tree = snapshot._tree(git, head, False, set())
    if "path" not in query:
        files = [p for p, (_, size) in sorted(tree.items()) if size <= snapshot._MAX_FILE]
        return {"files": files[:snapshot._MAX_FILES], "limited": len(files) > snapshot._MAX_FILES,
                "page_size": _PAGE}
    name = query["path"]
    if not isinstance(name, str) or name not in tree:
        raise ReviewError("unknown_file", "Choose a tracked source file from HEAD.", 404)
    oid, size = tree[name]
    if size > snapshot._MAX_FILE:
        raise ReviewError("too_large", "File exceeds the line attribution budget.", 422)
    blob = snapshot._blobs(git, {oid: size})[oid]
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ReviewError("binary_file", "Only UTF-8 text can be annotated.", 422) from None
    if b"\0" in blob:
        raise ReviewError("binary_file", "Only UTF-8 text can be annotated.", 422)

    # Git counts LF delimiters; Python's splitlines() would also split on CR,
    # vertical tabs and Unicode separators, corrupting the attribution.
    total = blob.count(b"\n") + int(bool(blob) and not blob.endswith(b"\n"))
    start = _number(query, "start", 1, max(1, total))
    end = min(total, start + _PAGE - 1)
    digest = None
    try:
        saved = _read_source(root, Path(name), snapshot._MAX_FILE)
        if saved.replace(b"\r\n", b"\n") == blob.replace(b"\r\n", b"\n"):
            digest = hashlib.sha256(saved).hexdigest()
    except (ValueError, RuntimeError, OSError):
        pass

    lines, commits = [], []
    if total:
        raw = git("--literal-pathspecs", "-c", "blame.ignoreRevsFile=", "blame",
                  "--no-textconv", "--root", "--line-porcelain", "--no-progress",
                  "-L", f"{start},{end}", head, "--", name)
        ids = _authors(raw, start, end - start + 1)
        commits = _commits(git(*_LOG_ARGS, "--no-walk=unsorted", *dict.fromkeys(ids), "--"))
        if {c["id"] for c in commits} != set(ids):
            raise snapshot._Unavailable("incomplete")
        pos = 0
        for _ in range(start - 1):
            pos = text.index("\n", pos) + 1
        excerpt = text[pos:].split("\n", end - start + 1)[:len(ids)]
        for n, (author, source) in enumerate(zip(ids, excerpt), start):
            source = source.removesuffix("\r")
            lines.append({"number": n, "id": author, "text": source[:_EXCERPT],
                          "truncated": len(source) > _EXCERPT})
    return {"path": name, "total": total, "start": start, "page_size": _PAGE,
            "matches_saved": digest is not None, "saved_digest": digest,
            "commits": commits, "lines": lines}


def blame(root: Path, query: dict) -> dict:
    """List supported files or attribute a page of lines at a pinned HEAD."""
    return _read(root, query, _blame)
