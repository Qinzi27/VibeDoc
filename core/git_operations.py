"""Explicit operations on the current local repository. No implicit network I/O."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import threading

from core.review_service import ReviewError


_LOCK = threading.Lock()
_LIMIT = 4 * 1024 * 1024
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_ACTIONS = ("stage", "unstage", "commit", "pull", "push")
_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
                "rebase-apply", "sequencer", "BISECT_LOG", "index.lock")
_HOOKS = {
    "commit": ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"),
    "push": ("pre-push",), "pull": ("post-merge", "pre-merge-commit")
}
_ERRORS = {
    "not_repo": "请打开本地 Git 仓库 / Open a local Git repository",
    "repo_root": "请打开 Git 仓库根目录再操作 / Open the repository root for Git operations",
    "git_changed": "文件、暂存区或分支已变化，请刷新 / Files, index or branch changed. Refresh first",
    "git_busy": "有其他 Git 操作正在执行 / Another Git operation is in progress",
    "git_action": "操作不适用于当前仓库状态 / Action unavailable for this repository state",
    "git_paths": "请重新选择有效文件 / Select valid files again",
    "git_filter": "文件使用 Git 过滤器，请在终端操作 / Use the terminal for filtered files",
    "git_policy": "仓库有自定义钩子、签名或执行配置，请在终端操作 / Use the terminal for custom hooks, signing or execution settings",
    "git_large": "仓库状态超出面板容量 / Repository status exceeds panel limits",
    "git_timeout": "Git 超时，请检查仓库和远端状态再重试 / Git timed out. Check local and remote state before retrying",
    "git_error": "Git 读取失败，请检查本机 Git 和仓库权限 / Check your Git installation and repository access",
    "git_commit": "提交失败，请检查 Git 用户名、邮箱及权限 / Check Git name, email and permissions",
    "git_network": "同步失败，请检查网络、凭证和上游分支 / Check network, credentials and upstream branch",
    "git_ff": "无法安全快进，请检查分叉、本地文件及远程更新 / Cannot fast-forward safely. Check divergence and local files",
}


def _fail(code):
    raise ReviewError(code, _ERRORS[code], 409 if code != "git_paths" else 400)


class _Git:
    """Run fixed argument lists, discard diagnostics that may contain credentials."""

    def __init__(self, root):
        self.root = root.resolve(strict=True)
        binary = shutil.which("git")
        if not binary or not os.path.isabs(binary):
            _fail("git_error")
        self.cmd = [binary, "--no-pager", "--literal-pathspecs", "--no-optional-locks"]
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(LC_ALL="C", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
                        GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never",
                        GIT_SSH_COMMAND="ssh -o BatchMode=yes", SSH_ASKPASS_REQUIRE="never")
        if self("rev-parse", "--is-inside-work-tree", error="not_repo") != b"true\n":
            _fail("not_repo")
        if self("rev-parse", "--show-prefix") != b"\n":
            _fail("repo_root")
        self.gitdir = Path(self("rev-parse", "--absolute-git-dir").decode().rstrip("\n"))
        hooks = Path(self("rev-parse", "--git-path", "hooks").decode().rstrip("\n"))
        self.hooks = self.root / hooks
        self.remote_safe = True
        self.filters = set()
        entries = self("config", "--show-scope", "-z", "--name-only", "--list").split(b"\0")
        for scope, key in zip(entries[::2], entries[1::2]):
            name = key.decode()
            if name.startswith("filter.") and name.endswith((".clean", ".smudge", ".process")):
                self.filters.add(name.rsplit(".", 1)[0])
            if scope in (b"local", b"worktree") and (
                name.startswith(("credential.", "http.", "url.", "protocol.", "ssh."))
                or name in ("core.sshcommand", "core.askpass", "core.gitproxy")
                or re.match(r"remote\..+\.(uploadpack|receivepack|vcs|proxy|mirror)$", name)
            ):
                self.remote_safe = False
        # Never run custom commands while reading status or writing an index.
        for key in ("core.hooksPath=" + os.devnull, "core.fsmonitor=false", "core.untrackedCache=false",
                    "core.askPass=", "credential.interactive=false", "diff.external=",
                    "submodule.recurse=false", "maintenance.auto=false", "gc.auto=0"):
            self.cmd.extend(("-c", key))
        for prefix in self.filters:
            if not re.fullmatch(r"filter\.[\w.-]+", prefix):
                _fail("git_policy")
            for value in ("clean=", "process=", "smudge=", "required=false"):
                self.cmd.extend(("-c", f"{prefix}.{value}"))

    def __call__(self, *args, data=None, network=False, error="git_error"):
        env = dict(self.env, GIT_ALLOW_PROTOCOL="https:ssh:file" if network else "")
        with tempfile.TemporaryFile() as out:
            try:
                result = subprocess.run([*self.cmd, *args], cwd=self.root, env=env,
                                        input=data if data is not None else b"",
                                        stdout=out, stderr=subprocess.DEVNULL,
                                        timeout=60 if network else 12,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                _fail("git_timeout")
            if result.returncode:
                _fail(error)
            if out.tell() > _LIMIT:
                _fail("git_large")
            out.seek(0)
            return out.read()

    def check_policy(self, op):
        # Do not silently bypass user-defined hooks or signed-commit policies.
        for hook in (*_HOOKS.get(op, ()), "reference-transaction", "post-index-change"):
            path = self.hooks / hook
            if path.is_file() and os.access(path, os.X_OK):
                _fail("git_policy")
        if op in ("commit", "push"):
            setting = "commit.gpgSign" if op == "commit" else "push.gpgSign"
            if self("config", "--default", "false", "--get", setting).strip().lower() not in (
                b"false", b"no", b"off", b"0"
            ):
                _fail("git_policy")

    def check_filters(self, paths, *source):
        if not paths:
            return
        attrs = self("check-attr", "-z", "--stdin", *source, "filter", data=paths, error="git_filter")
        if any(v not in (b"unspecified", b"unset") for v in attrs.split(b"\0")[2::3]):
            _fail("git_filter")


def _remote(git, branch):
    """Use only a normal configured upstream. Never return its URLs to the client."""
    if not git.remote_safe:
        return None
    raw = git("for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)%00%(upstream)",
              "refs/heads/" + branch)
    row = raw.decode().rstrip("\n").split("\0")
    if len(row) != 3:
        return None
    name, ref, tracking = row
    if (not re.fullmatch(r"[\w][\w.-]*", name) or not ref.startswith("refs/heads/")
            or tracking != f"refs/remotes/{name}/{ref[11:]}"):
        return None
    try:
        urls = git("remote", "get-url", "--all", name).splitlines()
        push = git("remote", "get-url", "--all", "--push", name).splitlines()
    except ReviewError:
        return None
    if len(urls) != 1 or urls != push or not urls[0]:
        return None
    url = urls[0].decode()
    if (not re.match(r"^(?:https://|ssh://|file://|(?:[\w.-]+@)?[\w.-]+:[^:])", url)
            and not os.path.isabs(url)):
        return None
    return name, ref, tracking, url


def _stamp(root, name):
    path = Path(name)
    if (path.anchor or path.as_posix() != name or ".." in path.parts
            or any(p.lower() == ".git" for p in path.parts) or "\\" in name):
        _fail("git_paths")
    target = root / path
    if target.parent.resolve() != target.parent:
        return None, False
    try:
        info = target.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None, True
    return (info.st_mode, info.st_size, info.st_ino, info.st_mtime_ns, info.st_ctime_ns), stat.S_ISREG(info.st_mode)


def _snapshot(git):
    # Porcelain v2 includes staged blob ids even for partially staged files.
    raw = git("status", "--porcelain=v2", "--branch", "--ahead-behind", "--no-renames",
              "--ignore-submodules=dirty", "--untracked-files=all", "-z")
    headers, files = {}, []
    blocked = any((git.gitdir / item).exists() for item in _IN_PROGRESS)
    digest = hashlib.sha256(os.fsencode(git.root) + b"\0" + raw)
    for line in raw.decode().split("\0"):
        if not line:
            continue
        if line.startswith("# "):
            key, value = line[2:].split(" ", 1)
            headers[key] = value
            continue
        if len(files) >= 3000:
            _fail("git_large")
        if line.startswith("? "):
            name, xy, sub = line[2:], ".?", False
        elif line.startswith(("1 ", "u ")):
            fields = line.split(" ", 10 if line[0] == "u" else 8)
            name, xy, sub = fields[-1], fields[1], fields[2].startswith("S")
            blocked |= line[0] == "u"
        else:
            _fail("git_error")
        if sub or name.endswith("/"):
            stamp, safe = None, False
        else:
            stamp, safe = _stamp(git.root, name)
        digest.update(repr(stamp).encode())
        files.append({"path": name, "index": xy[0], "worktree": xy[1], "safe": safe})
    head = headers["branch.oid"]
    if head != "(initial)" and not _OID.fullmatch(head):
        _fail("git_error")
    branch = headers["branch.head"]
    upstream = headers.get("branch.upstream", "")
    remote = _remote(git, branch) if upstream and branch != "(detached)" else None
    ahead, behind = headers.get("branch.ab", "+0 -0").split()
    if remote:
        digest.update(repr(remote).encode())
        digest.update(git("for-each-ref", "--format=%(objectname)", remote[2]))
    digest.update(bytes([blocked]))
    return {"branch": branch, "head": "" if head == "(initial)" else head,
            "upstream": upstream, "ahead": int(ahead), "behind": abs(int(behind)),
            "sync": bool(remote), "blocked": blocked, "files": files,
            "binding": digest.hexdigest()}, remote


def _files(git, op, files, paths):
    column = "worktree" if op == "stage" else "index"
    valid = {f["path"] for f in files if f["safe"] and f[column] != "."}
    if (not isinstance(paths, list) or not paths or len(paths) > len(valid)
            or any(not isinstance(p, str) or p not in valid for p in paths)
            or len(set(paths)) != len(paths)):
        _fail("git_paths")
    data = b"".join(p.encode() + b"\0" for p in paths)
    if op == "stage":
        git.check_filters(data)
    # NUL delimiters and --literal-pathspecs protect whitespace, '-' and ':…'.
    git("add" if op == "stage" else "reset", "--pathspec-from-file=-",
        "--pathspec-file-nul", data=data, error="git_paths")


def _sync(git, op, state, remote):
    if not remote or not state["head"] or (op == "pull" and state["files"]):
        _fail("git_action")
    name, ref, tracking, _ = remote
    head = state["head"]
    if op == "push":
        if state["ahead"] <= 0 or state["behind"]:
            _fail("git_action")
        git("push", "--no-force", "--no-follow-tags", "--recurse-submodules=no",
            "--", name, f"{head}:{ref}", network=True, error="git_network")
        return
    # Fetch a single ref, ignoring any extra mappings configured in the repo.
    git("fetch", "--no-tags", "--no-prune", "--no-recurse-submodules",
        "--no-write-fetch-head", "--refmap=", "--", name, f"{ref}:{tracking}",
        network=True, error="git_network")
    after, updated = _snapshot(git)
    if (any(after[k] != state[k] for k in ("branch", "head", "files", "blocked"))
            or remote != updated):
        _fail("git_changed")
    target = git("rev-parse", "--verify", tracking + "^{commit}").decode().strip()
    if not _OID.fullmatch(target):
        _fail("git_error")
    if not after["behind"]:
        return
    git("merge-base", "--is-ancestor", head, target, error="git_ff")
    paths = git("diff-tree", "--no-renames", "--name-only", "-r", "-z", head, target, "--")
    git.check_filters(paths)
    if git.filters:
        git.check_filters(paths, "--source=" + target)
    git("-c", "branch." + state["branch"] + ".mergeOptions=", "merge", "--ff-only",
        "--no-overwrite-ignore", "--no-autostash", "--no-edit", target, error="git_ff")


def _perform(git, data):
    if (not isinstance(data, dict) or data.get("action") not in _ACTIONS
            or data.get("confirmed") is not True):
        _fail("git_action")
    state, remote = _snapshot(git)
    if state["binding"] != data.get("binding"):
        _fail("git_changed")
    if state["blocked"]:
        _fail("git_busy")
    op = data["action"]
    git.check_policy(op)
    if op in ("stage", "unstage"):
        _files(git, op, state["files"], data.get("paths"))
    elif op == "commit":
        message = data.get("message")
        if (not isinstance(message, str) or not message.strip() or len(message) > 4096 or "\0" in message
                or state["branch"] == "(detached)"
                or not any(f["index"] != "." for f in state["files"])):
            _fail("git_action")
        git("commit", "--quiet", "--file=-", "--cleanup=whitespace",
            data=message.strip().encode(), error="git_commit")
    else:
        _sync(git, op, state, remote)
    return _snapshot(git)[0]


def _run(root, action):
    if not _LOCK.acquire(blocking=False):
        _fail("git_busy")
    try:
        return action(_Git(Path(root)))
    except ReviewError:
        raise
    except (OSError, ValueError, RuntimeError, KeyError):
        _fail("git_error")
    finally:
        _LOCK.release()


def status(root: Path) -> dict:
    return _run(root, lambda git: _snapshot(git)[0])


def perform(root: Path, data: dict) -> dict:
    return _run(root, lambda git: _perform(git, data))
