"""Git control panel tests. All actions use temporary local repositories."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from core.git_operations import perform, status
from core.review_service import ReviewError


@unittest.skipUnless(shutil.which("git"), "Git required")
class GitOperationsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        env = patch.dict(os.environ, {"HOME": tmp.name, "XDG_CONFIG_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.git("init", "-q")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", "-c", "user.name=Tester", "-c", "user.email=test@example.invalid", *args],
            cwd=cwd or self.repo, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            stderr=subprocess.PIPE).decode().strip()

    def do(self, op, snapshot=None, **kwargs):
        binding = (snapshot or status(self.repo))["binding"]
        return perform(self.repo, {"action": op, "confirmed": True, "binding": binding, **kwargs})

    def reject(self, error, op, **kwargs):
        with self.assertRaises(ReviewError) as e:
            self.do(op, **kwargs)
        self.assertEqual(e.exception.code, error)

    def seed(self):
        (self.repo / "one").write_text("1")
        self.git("add", "one")
        self.git("commit", "-qm", "seed")

    def sync(self):
        self.seed()
        bare = self.base / "remote.git"
        self.git("init", "--bare", "-q", str(bare))
        self.git("remote", "add", "origin", str(bare))
        self.git("push", "-qu", "origin", "HEAD:main")
        clone = self.base / "other"
        self.git("clone", "-qb", "main", str(bare), str(clone))
        return clone

    def test_initial_commit_partial_stage_and_unstage(self):
        path = self.repo / "one"
        path.write_text("old")
        initial = self.do("stage", paths=["one"])
        self.assertEqual(initial["head"], "")
        self.assertEqual(initial["files"][0]["index"], "A")
        self.assertEqual(self.do("unstage", paths=["one"])["files"][0]["worktree"], "?")
        self.do("stage", paths=["one"])
        path.write_text("new")
        self.assertEqual(status(self.repo)["files"][0]["worktree"], "M")
        self.do("commit", message="标题\n\n--amend")
        self.assertEqual(self.git("show", "HEAD:one"), "old")
        self.assertEqual(self.git("log", "-1", "--format=%B"), "标题\n\n--amend")
        self.do("stage", paths=["one"])
        self.assertEqual(self.do("unstage", paths=["one"])["files"][0]["worktree"], "M")
        self.assertEqual(path.read_text(), "new")
        path.unlink()
        self.assertEqual(self.do("stage", paths=["one"])["files"][0]["index"], "D")

    def test_literal_paths_out_of_scope_and_confirmations(self):
        names = ["-x", "猫.md"] if os.name == "nt" else ["-x", "猫.md", "*.md", ":/"]
        for name in names:
            if name != ":/":
                (self.repo / name).write_text("new")
        for bad in ("../file", str(self.repo / "-x"), ":(glob)*", ".git/config", "."):
            self.reject("git_paths", "stage", paths=[bad])
        self.reject("git_action", "stage", paths=["-x"], confirmed=False)
        self.reject("git_action", "checkout")
        self.reject("git_action", "commit", message="none")
        selected = ["-x"] if os.name == "nt" else ["-x", "*.md"]
        with patch.dict(os.environ, {"GIT_INDEX_FILE": str(self.base / "misdirect")}):
            result = self.do("stage", paths=selected)
        self.assertFalse((self.base / "misdirect").exists())
        self.assertEqual({f["path"] for f in result["files"] if f["index"] == "A"}, set(selected))
        sub = self.repo / "sub"
        sub.mkdir()
        for root, code in ((self.base, "not_repo"), (sub, "repo_root")):
            with self.assertRaises(ReviewError) as e:
                status(root)
            self.assertEqual(e.exception.code, code)

    def test_stale_content_index_and_conflict(self):
        self.seed()
        path = self.repo / "one"
        path.write_text("v1")
        before = status(self.repo)
        path.write_text("v2")
        self.reject("git_changed", "stage", snapshot=before, paths=["one"])
        before = self.do("stage", paths=["one"])
        path.write_text("v3")
        self.git("add", "one")
        self.reject("git_changed", "commit", snapshot=before, message="race")
        (self.repo / ".git" / "MERGE_HEAD").write_text(before["head"] + "\n")
        self.reject("git_busy", "commit", message="merge")

    @unittest.skipIf(os.name == "nt", "POSIX hooks")
    def test_block_external_filters_hooks_and_signing(self):
        self.seed()
        target = self.repo / "one"
        target.write_text("altered")
        (self.repo / ".gitattributes").write_text("one filter=x\n")
        self.git("config", "filter.x.clean", "echo filter > ran; cat")
        self.git("config", "core.fsmonitor", "echo watch > ran")
        self.reject("git_filter", "stage", paths=["one"])
        self.assertFalse((self.repo / "ran").exists())
        (self.repo / ".gitattributes").unlink()
        self.do("stage", paths=["one"])
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ntouch ran\n")
        hook.chmod(0o755)
        self.reject("git_policy", "commit", message="unsafe")
        self.assertFalse((self.repo / "ran").exists())
        hook.unlink()
        self.git("config", "commit.gpgsign", "true")
        self.reject("git_policy", "commit", message="signed")

    def test_push_upstream_only_pull_fast_forward_then_reject_divergence(self):
        other = self.sync()
        (self.repo / "one").write_text("local")
        self.do("stage", paths=["one"])
        s = self.do("commit", message="local")
        self.assertEqual((s["ahead"], s["upstream"]), (1, "origin/main"))
        self.assertEqual(self.do("push")["ahead"], 0)
        self.git("pull", "-q", "--ff-only", cwd=other)
        (other / "one").write_text("remote")
        self.git("commit", "-qam", "remote", cwd=other)
        self.git("push", "-q", cwd=other)
        (self.repo / "dirty").write_text("dirty")
        self.reject("git_action", "pull")
        (self.repo / "dirty").unlink()
        self.do("pull")
        self.assertEqual((self.repo / "one").read_text(), "remote")
        self.git("commit", "--allow-empty", "-qm", "diverged")
        ours = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "-qm", "other", cwd=other)
        self.git("push", "-q", cwd=other)
        self.reject("git_network", "push")
        self.reject("git_ff", "pull")
        self.assertEqual(self.git("rev-parse", "HEAD"), ours)

    def test_remote_secret_redaction_and_unsafe_helpers(self):
        self.sync()
        self.git("remote", "set-url", "origin", "https://user:secret@example.invalid/private")
        self.assertNotIn("secret", str(status(self.repo)))
        self.git("config", "credential.helper", "!touch ran")
        self.assertFalse(status(self.repo)["sync"])
        self.reject("git_action", "pull")
        self.git("config", "--unset", "credential.helper")
        self.git("remote", "set-url", "origin", "ext::touch ran")
        self.reject("git_action", "pull")
        self.assertFalse((self.repo / "ran").exists())

    def test_pull_never_overwrites_ignored_files(self):
        other = self.sync()
        (self.repo / ".git" / "info" / "exclude").write_text("local.txt\n")
        path = self.repo / "local.txt"
        path.write_text("private")
        (other / "local.txt").write_text("tracked")
        self.git("add", "local.txt", cwd=other)
        self.git("commit", "-qm", "add file", cwd=other)
        self.git("push", "-q", cwd=other)
        self.reject("git_ff", "pull")
        self.assertEqual(path.read_text(), "private")

    def test_ignored_symlinks_detached_and_remote_changes(self):
        self.sync()
        known = status(self.repo)
        self.git("remote", "set-url", "origin", "https://example.invalid/changed")
        self.reject("git_changed", "pull", snapshot=known)
        self.git("checkout", "-q", "--detach")
        (self.repo / ".gitignore").write_text("secret.txt\n")
        (self.repo / "secret.txt").write_text("private")
        self.reject("git_paths", "stage", paths=["secret.txt"])
        if os.name != "nt":
            (self.repo / "link").symlink_to(self.base / "other" / "one")
            self.reject("git_paths", "stage", paths=["link"])
        self.do("stage", paths=[".gitignore"])
        self.reject("git_action", "commit", message="detached")
        self.reject("git_action", "push")
        self.reject("git_action", "pull")
