"""Local, read-only commit and saved workspace snapshots for the project map.

Read raw blobs and files, never invoking checkout, hooks, diff drivers or clean
filters. Return internal bytes only to the comparison service, not to HTTP.
"""

import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from core.project import SUPPORTED_EXTS, is_map_directory
from core.project_map import _read_source


_MAX_SECONDS = 6
_MAX_FILES = 1600
_MAX_ENTRIES = 16000
_MAX_FILE = 2 * 1024 * 1024
_MAX_TOTAL = 16 * 1024 * 1024
_MAX_LIST = 4 * 1024 * 1024
_MAX_HISTORY_OFFSET = 10000
_MAX_HISTORY_PAGE = 30
_OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_HEAD_ARGS = ("rev-parse", "--verify", "HEAD^{commit}")


class _Unavailable(Exception):
    pass


def _command(root, deadline):
    binary = shutil.which("git")
    if not binary or not os.path.isabs(binary):
        raise _Unavailable("no_git")
    # A parent tool's GIT_DIR, GIT_INDEX_FILE etc. must not redirect the scan.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
               GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    cmd = [binary, "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
           "-c", "core.hooksPath=" + os.devnull]

    def run(*args, stdin=subprocess.DEVNULL, limit=_MAX_LIST, failure="error"):
        left = deadline - time.monotonic()
        if left <= 0:
            raise _Unavailable("incomplete")
        # Bound stdout during the read, even for a very large tree.
        with subprocess.Popen([*cmd, *args], cwd=root, env=env, stdin=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            timer = threading.Timer(left, proc.kill)
            timer.start()
            try:
                data = proc.stdout.read(limit + 1)
                if len(data) > limit:
                    proc.kill()
                    raise _Unavailable("incomplete")
                code = proc.wait()
            finally:
                timer.cancel()
        if time.monotonic() >= deadline:
            raise _Unavailable("incomplete")
        if code:
            raise _Unavailable(failure)
        return data

    return run


def _head(git):
    if git("rev-parse", "--is-inside-work-tree", failure="not_repo").strip() != b"true":
        raise _Unavailable("not_repo")
    head = git(*_HEAD_ARGS, failure="no_head").strip()
    if not _OID.fullmatch(head):
        raise _Unavailable("error")
    return head


def _check_head(git, head):
    if git(*_HEAD_ARGS, failure="stale").strip() != head:
        raise _Unavailable("stale")


def history(root: Path, *, offset=0, limit=_MAX_HISTORY_PAGE) -> dict:
    """List commit subjects reachable from HEAD, even in a subdirectory."""
    if (type(offset) is not int or not 0 <= offset <= _MAX_HISTORY_OFFSET or
            type(limit) is not int or not 1 <= limit <= _MAX_HISTORY_PAGE):
        return {"status": "invalid_page"}
    try:
        git = _command(root.resolve(strict=True), time.monotonic() + _MAX_SECONDS)
        head = _head(git)
        rows = _records(git("log", "-z", "--topo-order", "--no-patch", "--no-notes",
                            "--no-show-signature", "--no-color", "--no-decorate",
                            "--encoding=UTF-8", "--format=%H%x09%cI%x09%s",
                            f"--skip={offset}", f"--max-count={limit + 1}", head.decode(), "--"))
        commits = []
        for row in rows[:limit]:
            oid, date, subject = row.split(b"\t", 2)
            if not _OID.fullmatch(oid):
                raise _Unavailable("error")
            commits.append({"id": oid.decode(), "date": date.decode("ascii"),
                            "subject": subject.decode("utf-8", errors="replace")[:240]})
        _check_head(git, head)
        return {"status": "ok", "head": head.decode(), "commits": commits,
                "more": len(rows) > limit and offset + limit <= _MAX_HISTORY_OFFSET}
    except _Unavailable as exc:
        return {"status": str(exc)}
    except (OSError, RuntimeError, ValueError):
        return {"status": "error"}


def _visible(name, examples_only):
    """Mirror the file scanner for paths that no longer exist on disk."""
    path = Path(name)
    if (path.anchor or "\\" in name or ".." in path.parts or path.as_posix() != name
            or len(path.parts) > 13 or path.suffix.lower() not in SUPPORTED_EXTS):
        return False
    if examples_only and not (name.startswith("examples/") or ("/" not in name and name != "app.py")):
        return False
    if path.name.startswith("."):
        return False
    return all(map(is_map_directory, path.parts[:-1]))


def _records(raw):
    if raw.count(b"\0") > _MAX_ENTRIES:
        raise _Unavailable("incomplete")
    return raw.rstrip(b"\0").split(b"\0") if raw else ()


def _listed_path(raw, examples_only, skip):
    # Git stores arbitrary pathname bytes. Skip undecodable names without
    # losing unrelated files or putting surrogate escapes into JSON.
    try:
        name = raw.decode()
    except UnicodeError:
        skip.add(raw.decode(errors="surrogateescape"))
        return None
    return name if _visible(name, examples_only) else None


def _tree(git, commit, examples_only, skip):
    tree = {}
    for entry in _records(git("ls-tree", "-rlz", commit, "--", ".")):
        header, raw = entry.split(b"\t", 1)
        name = _listed_path(raw, examples_only, skip)
        if not name:
            continue
        mode, kind, oid, size = header.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            skip.add(name)
            continue
        if not _OID.fullmatch(oid):
            raise _Unavailable("error")
        tree[name] = oid, int(size)
    return tree


def _inventory(git, head, visible, examples_only):
    skip = set()
    old = _tree(git, head.decode(), examples_only, skip)
    listing = ("ls-files", "-tz", "--cached", "--others", "--exclude-standard", "--", ".")
    records = git(*listing)
    listed = set()
    for entry in _records(records):
        name = _listed_path(entry[2:], examples_only, skip)
        if name:
            listed.add(name)
            # Sparse checkout omissions are not deletions.
            if entry.startswith(b"S ") and name in old and name not in visible:
                skip.add(name)
    return old, listed, skip, listing, records


def _blobs(git, objects):
    if not objects:
        return {}
    # Only validated hashes are sent to Git, never paths. A seekable input
    # avoids a pipe deadlock with large batches. No source goes to disk.
    with tempfile.TemporaryFile() as ids:
        for oid in objects:
            ids.write(oid + b"\n")
        ids.seek(0)
        data = git("cat-file", "--batch", stdin=ids, limit=_MAX_TOTAL + 100 * len(objects))
    offset, result = 0, {}
    for oid, size in objects.items():
        start = data.index(b"\n", offset) + 1
        if data[offset:start-1].split() != [oid, b"blob", str(size).encode()]:
            raise _Unavailable("error")
        result[oid] = data[start:start+size]
        offset = start + size + 1
        if data[offset-1:offset] != b"\n":
            raise _Unavailable("error")
    return result


def _stamp(path):
    if path.resolve() != path:
        raise ValueError("link")
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino


def _text_pair(before, after, skip):
    # A binary or unreadable file on either side is not a deletion or addition.
    for name in before.keys() | after.keys():
        for side in (before, after):
            raw = side.get(name, b"")
            try:
                raw.decode("utf-8-sig")
                if b"\0" not in raw:
                    continue
            except UnicodeError:
                pass
            skip.add(name)
            before.pop(name, None)
            after.pop(name, None)
            break
    return {"status": "ok", "before": before, "after": after,
            "skipped": len(skip), "skipped_python": any(name.lower().endswith(".py") for name in skip)}


def _capture(root, files, examples_only, deadline):
    git = _command(root, deadline)
    head = _head(git)

    visible = set(files)
    old, listed, skip, listing, records = _inventory(git, head, visible, examples_only)
    names = set(old) | (listed & visible)
    if len(names) > _MAX_FILES:
        raise _Unavailable("incomplete")
    stamps, after, objects = {}, {}, {}
    total_old = total_new = 0
    for name in sorted(names - skip):
        if time.monotonic() >= deadline:
            raise _Unavailable("incomplete")
        try:
            stamp = _stamp(root / name)
            if stamp is not None and (name not in visible or name not in listed):
                # The scanner deliberately left this file out, or a staged
                # deletion was replaced by a new ignored file.
                skip.add(name)
                continue
            if stamp is None and name in visible:
                raise _Unavailable("stale")
            oid, size = old.get(name, (None, 0))
            if size > _MAX_FILE or (stamp and stamp[0] > _MAX_FILE):
                skip.add(name)
                continue
            total_old += size
            total_new += stamp[0] if stamp else 0
            if max(total_old, total_new) > _MAX_TOTAL:
                raise _Unavailable("incomplete")
            if stamp:
                raw = _read_source(root, Path(name), _MAX_FILE)
                if len(raw) != stamp[0]:
                    raise _Unavailable("stale")
                after[name] = raw
            stamps[name] = stamp
            if oid:
                objects[oid] = size
        except (OSError, RuntimeError, ValueError):
            # Never present a symlink, unreadable file or binary as removed.
            skip.add(name)

    blobs = _blobs(git, objects)
    before = {name: blobs[oid] for name, (oid, _) in old.items() if name not in skip}
    for name, stamp in stamps.items():
        try:
            if _stamp(root / name) != stamp:
                raise _Unavailable("stale")
        except (OSError, RuntimeError, ValueError):
            raise _Unavailable("stale")
    pair = _text_pair(before, after, skip)
    if git(*listing) != records:
        raise _Unavailable("stale")
    _check_head(git, head)
    return {**pair, "head": head.decode()}


def capture(root: Path, files: list[str], *, examples_only: bool = False) -> dict:
    """Compare the local HEAD with saved files, regardless of staging state."""
    try:
        return _capture(root.resolve(strict=True), files, examples_only, time.monotonic() + _MAX_SECONDS)
    except _Unavailable as exc:
        return {"status": str(exc)}
    except (OSError, RuntimeError, ValueError):
        return {"status": "error"}


def _commit_pair(git, before, after, examples_only):
    head = _head(git)
    for oid in (before, after):
        # A tag can peel to a reachable commit. Require the commit object itself.
        if len(oid) != len(head) or git("cat-file", "-t", oid, failure="invalid_revision").strip() != b"commit":
            raise _Unavailable("invalid_revision")
        if oid != head.decode():
            git("merge-base", "--is-ancestor", oid, head.decode(), failure="invalid_revision")

    skip = set()
    left = _tree(git, before, examples_only, skip)
    right = _tree(git, after, examples_only, skip)
    if len(left.keys() | right.keys()) > _MAX_FILES:
        raise _Unavailable("incomplete")
    for tree in (left, right):
        skip.update(path for path, (_, size) in tree.items() if size > _MAX_FILE)

    def read(tree):
        if sum(size for path, (_, size) in tree.items() if path not in skip) > _MAX_TOTAL:
            raise _Unavailable("incomplete")
        blobs = _blobs(git, {oid: size for path, (oid, size) in tree.items() if path not in skip})
        return {path: blobs[oid] for path, (oid, _) in tree.items() if path not in skip}

    pair = _text_pair(read(left), read(right), skip)
    _check_head(git, head)
    return {**pair, "base": before, "head": after}


def capture_commits(root: Path, before: str, after: str, *, examples_only: bool = False) -> dict:
    """Compare two exact local commit IDs without consulting saved or staged files."""
    if before == after or not all(isinstance(oid, str) and oid.isascii() and _OID.fullmatch(oid.encode())
                                  for oid in (before, after)):
        return {"status": "invalid_revision"}
    try:
        return _commit_pair(_command(root.resolve(strict=True), time.monotonic() + _MAX_SECONDS),
                            before, after, examples_only)
    except _Unavailable as exc:
        return {"status": str(exc)}
    except (OSError, RuntimeError, ValueError):
        return {"status": "error"}
