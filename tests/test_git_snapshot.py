"""Local Git snapshot tests. All repositories and writes are temporary."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import git_snapshot, project


@unittest.skipUnless(shutil.which("git"), "Git not installed")
class GitSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, HOME=tmp.name)
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "core.autocrlf=false", *args], cwd=self.root, env=self.env)

    def write(self, name, raw=b""):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        return target

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "snapshot")

    def capture(self, folder="", examples_only=False):
        base = self.root / folder
        files = project.scan_workspace_files(base, self.root, max_depth=12,
                                             map_stats={}, include_app=not examples_only)
        return git_snapshot.capture(base, files, examples_only=examples_only)

    def test_missing_git_repo_and_head(self):
        self.assertEqual(self.capture(), {"status": "no_head"})
        self.assertEqual(git_snapshot.capture(self.root.parent, []), {"status": "not_repo"})
        with patch("core.git_snapshot.shutil.which", return_value=None):
            self.assertEqual(self.capture(), {"status": "no_git"})

    def test_head_to_disk_ignores_staging_boundaries_preserves_bytes_and_index(self):
        name = "- 折扣.py" if os.name == "nt" else "- 折扣\t\n.py"
        original = b"\xef\xbb\xbfdef cost(): return 1\r\n"
        self.write(name, original)
        self.write("gone.py", b"old")
        self.write("same.md", b"same")
        self.write(".gitignore", b"ignored.py\n")
        self.commit()
        self.write(name, b"staged")
        self.write("same.md", b"staged")
        self.write("new.txt")
        (self.root / "gone.py").unlink()
        self.git("add", "-A")
        self.write(name, b"saved\n")
        self.write("same.md", b"same")
        self.write("ignored.py", b"private")
        self.write("other.py", b"untracked")
        index = self.root / ".git" / "index"
        saved = (index.stat().st_mtime_ns, index.read_bytes())
        with patch.dict(os.environ, {"GIT_DIR": str(self.root / "elsewhere")}):
            snap = self.capture()
        self.assertEqual(snap["status"], "ok")
        self.assertEqual(snap["head"], self.git("rev-parse", "HEAD").decode().strip())
        self.assertEqual(snap["before"], {name: original, "gone.py": b"old", "same.md": b"same"})
        self.assertEqual(snap["after"], {name: b"saved\n", "new.txt": b"", "same.md": b"same",
                                         "other.py": b"untracked"})
        self.assertEqual((index.stat().st_mtime_ns, index.read_bytes()), saved)

    def test_scoped_deletions_and_subdirectory_paths(self):
        names = ["README.md", "app.py", "examples/nested/a.py", "examples/gone.py", "core/a.py",
                 ".hidden.py", "examples/.hidden/data.txt", "examples/x.app/a.py", "vendor/a.py",
                 "dist/a.py", "examples/node_modules/a.js", "examples/data.bin"]
        for name in names:
            self.write(name, b"text")
        self.commit()
        (self.root / "examples/gone.py").unlink()
        self.write("examples/sample.py")
        sample = self.capture(examples_only=True)
        self.assertEqual(set(sample["before"]), {"README.md", "examples/nested/a.py", "examples/gone.py"})
        self.assertEqual(set(sample["after"]), {"README.md", "examples/nested/a.py", "examples/sample.py"})
        sub = self.capture("examples")
        self.assertEqual(set(sub["before"]), {"gone.py", "nested/a.py"})
        self.assertEqual(set(sub["after"]), {"sample.py", "nested/a.py"})
        self.assertEqual(set(self.capture()["before"]), set(names[:5]))

    def test_raw_plumbing_does_not_use_configured_drivers(self):
        self.write("a.py", b"before")
        self.commit()
        self.write(".gitattributes", b"*.py filter=x diff=x\n")
        self.write("a.py", b"after")
        self.git("config", "filter.x.clean", "echo filter > ran.txt")
        self.git("config", "diff.x.textconv", "echo diff > ran.txt")
        self.git("config", "core.fsmonitor", "echo monitor > ran.txt")
        snap = self.capture()
        self.assertEqual(snap["after"], {"a.py": b"after"})
        self.assertFalse((self.root / "ran.txt").exists())

    def test_unreadable_and_oversized_files_are_skipped_in_pairs(self):
        self.write("a.py", b"ok")
        self.write("b.md", b"\0")
        self.write("c.txt", b"abc")
        self.write("d.py", b"")
        self.commit()
        self.write("a.py", b"new content")
        self.write("b.md", b"now text")
        self.write("c.txt", b"\xff")
        with patch.object(git_snapshot, "_MAX_FILE", 10):
            snap = self.capture()
        self.assertEqual(snap["skipped"], 3)
        self.assertTrue(snap["skipped_python"])
        self.assertEqual(snap["before"], {"d.py": b""})
        self.assertEqual(snap["after"], {"d.py": b""})

    def test_symlink_and_sparse_checkout_do_not_imply_deletion(self):
        target = self.write("test.py", b"test")
        sparse = self.write("gone.py", b"test")
        self.commit()
        self.git("update-index", "--skip-worktree", "gone.py")
        sparse.unlink()
        target.unlink()
        other = self.root.parent / "outside.py"
        other.write_bytes(b"private")
        try:
            target.symlink_to(other)
        except OSError:
            self.skipTest("No symlink privileges")
        snap = self.capture()
        self.assertEqual(snap["skipped"], 2)
        self.assertTrue(snap["skipped_python"])
        self.assertEqual(snap["before"], {})
        self.assertEqual(snap["after"], {})

    def test_changed_during_scan_does_not_return_mixed_snapshots(self):
        self.write("x.py", b"old")
        self.commit()
        read = git_snapshot._read_source

        def edit(*args):
            data = read(*args)
            self.write("x.py", b"saved")
            return data

        with patch.object(git_snapshot, "_read_source", side_effect=edit):
            self.assertEqual(self.capture(), {"status": "stale"})
        with patch.object(git_snapshot, "_read_source", side_effect=lambda *a: (self.commit(), read(*a))[1]):
            self.assertEqual(self.capture(), {"status": "stale"})

    def test_limits_reject_partial_results(self):
        self.write("big.js", b"x" * 300000)
        self.commit()
        self.assertEqual(len(self.capture()["before"]["big.js"]), 300000)
        for key in ("_MAX_TOTAL", "_MAX_ENTRIES", "_MAX_SECONDS", "_MAX_FILES"):
            with self.subTest(key=key), patch.object(git_snapshot, key, 0):
                self.assertEqual(self.capture(), {"status": "incomplete"})
