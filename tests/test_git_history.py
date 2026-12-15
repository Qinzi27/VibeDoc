"""History and commit-pair access using isolated local Git repositories."""

import os
import shutil
import unittest
from datetime import datetime
from unittest.mock import patch

from core import git_snapshot
from tests import test_git_snapshot as snapshots


@unittest.skipUnless(shutil.which("git"), "Git not installed")
class GitHistoryTests(unittest.TestCase):
    def setUp(self):
        repo = snapshots.GitSnapshotTests()
        self.addCleanup(repo.doCleanups)
        repo.setUp()
        self.root, self.git, self.write = repo.root, repo.git, repo.write

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "--allow-empty-message", "-qm", subject)
        return self.git("rev-parse", "HEAD").decode().strip()

    def test_history_order_paging_and_metadata_from_scoped_folder(self):
        self.write("my src/main.py", b"value = 1")
        first = self.commit("初始版本\n\nprivate body")
        self.write("outside.py", b"invisible in a subfolder")
        second = self.commit("other folder")
        third = self.commit("")
        last = self.commit("x" * 400)
        scope = self.root / "my src"
        page = git_snapshot.history(scope, limit=2)
        self.assertEqual(page["head"], last)
        self.assertTrue(page["more"])
        self.assertEqual([c["id"] for c in page["commits"]], [last, third])
        self.assertEqual([c["subject"] for c in page["commits"]], ["x" * 240, ""])
        page = git_snapshot.history(scope, offset=2, limit=2)
        self.assertEqual([c["id"] for c in page["commits"]], [second, first])
        self.assertFalse(page["more"])
        self.assertEqual(page["commits"][1]["subject"], "初始版本")
        for c in page["commits"]:
            self.assertEqual(set(c), {"id", "subject", "date"})
            self.assertIsNotNone(datetime.fromisoformat(c["date"]).tzinfo)
        self.assertEqual(git_snapshot.history(scope, offset=10000)["commits"], [])

    def test_pair_ignores_current_staging_and_preserves_every_file(self):
        self.write("src/x.py", b"v = 1\r\n")
        self.write("old.py", b"gone")
        self.write(".gitignore", b"ignored.py\n")
        first = self.commit("before")
        self.write("src/x.py", b"v = 2\n")
        (self.root / "old.py").unlink()
        self.write("new.md", b"created")
        second = self.commit("after")
        self.write("src/x.py", b"later")
        self.commit("current")
        self.write("ignored.py", b"unrelated")
        self.write("new.md", b"staged")
        self.git("add", "new.md")
        self.write("new.md", b"unsaved to git")
        (self.root / "src/x.py").unlink()
        self.write("draft.py", b"draft")

        def saved():
            return {p: (p.stat().st_mtime_ns, p.read_bytes())
                    for p in self.root.rglob("*") if p.is_file()}

        baseline = saved()
        with patch.object(git_snapshot, "_read_source", side_effect=AssertionError("disk read")), \
                patch.object(git_snapshot, "_stamp", side_effect=AssertionError("disk stat")), \
                patch.dict(os.environ, {"GIT_DIR": str(self.root / "unrelated")}):
            self.assertEqual(git_snapshot.history(self.root)["status"], "ok")
            pair = git_snapshot.capture_commits(self.root, first, second)
            reverse = git_snapshot.capture_commits(self.root, second, first)
        self.assertEqual(saved(), baseline)
        self.assertEqual(pair["status"], "ok")
        self.assertEqual((pair["base"], pair["head"]), (first, second))
        self.assertEqual(pair["before"], {"old.py": b"gone", "src/x.py": b"v = 1\r\n"})
        self.assertEqual(pair["after"], {"new.md": b"created", "src/x.py": b"v = 2\n"})
        self.assertEqual((reverse["after"], reverse["before"]), (pair["before"], pair["after"]))

    def test_merged_side_branch_is_visible_and_can_be_compared(self):
        self.write("root.py", b"shared")
        base = self.commit("base")
        self.write("main.py", b"main")
        main = self.commit("main")
        topic = self.git("commit-tree", base + "^{tree}", "-p", base, "-m", "topic").decode().strip()
        merge = self.git("commit-tree", "HEAD^{tree}", "-p", main, "-p", topic, "-m", "merge").decode().strip()
        self.git("update-ref", "HEAD", merge, main)
        ids = [c["id"] for c in git_snapshot.history(self.root)["commits"]]
        self.assertEqual((ids[0], ids[-1]), (merge, base))
        self.assertCountEqual(ids[1:-1], [main, topic])
        pair = git_snapshot.capture_commits(self.root, main, topic)
        self.assertEqual(pair["before"], {"root.py": b"shared", "main.py": b"main"})
        self.assertEqual(pair["after"], {"root.py": b"shared"})

    def test_only_exact_reachable_commit_ids(self):
        self.write("x.py", b"data")
        base = self.commit("base")
        head = self.commit("head")
        self.git("tag", "-a", "annotated", base, "-m", "tag")
        orphan = self.git("commit-tree", "HEAD^{tree}", "-m", "orphan").decode().strip()
        self.git("branch", "different", orphan)
        self.assertEqual([c["id"] for c in git_snapshot.history(self.root)["commits"]], [head, base])
        for bad in [None, 1, [], "HEAD", "HEAD~1", "--all", "../.git", base[:7], base + "\n",
                    "é" * 40, "a" * 64, "0" * 40, "F" * 40, head, orphan,
                    *(self.git("rev-parse", ref).decode().strip()
                      for ref in ("annotated", "HEAD^{tree}", "HEAD:x.py"))]:
            with self.subTest(revision=bad):
                self.assertEqual(git_snapshot.capture_commits(self.root, bad, head),
                                 {"status": "invalid_revision"})

    def test_scope_does_not_import_unrelated_files(self):
        for name in ("README.md", "app.py", "examples/shop/x.py", "core/foo.py", "examples/.private.py",
                     "examples/node_modules/module.js", "build/tmp.app/wrong.js", "icons.png"):
            self.write(name, b"text")
        old = self.commit("old")
        self.write("examples/shop/y.py", b"new")
        self.write("more/z.txt", b"added")
        new = self.commit("new")
        scoped = git_snapshot.capture_commits(self.root, old, new, examples_only=True)
        self.assertEqual(set(scoped["before"]), {"README.md", "examples/shop/x.py"})
        self.assertEqual(set(scoped["after"]), {"README.md", "examples/shop/x.py", "examples/shop/y.py"})
        sub = git_snapshot.capture_commits(self.root / "more", old, new)
        self.assertEqual(sub["before"], {})
        self.assertEqual(sub["after"], {"z.txt": b"added"})

    def test_paired_skips_and_limits(self):
        self.write("x.py", b"\0")
        self.write("y.md", b"text")
        self.write("z.js", b"ok")
        self.write("large.txt", b"123456789")
        old = self.commit("old")
        self.write("x.py", b"text")
        self.write("y.md", b"\xff")
        self.write("large.txt", b"small")
        new = self.commit("new")
        with patch.object(git_snapshot, "_MAX_FILE", 6):
            pair = git_snapshot.capture_commits(self.root, old, new)
        self.assertEqual(pair["skipped"], 3)
        self.assertTrue(pair["skipped_python"])
        self.assertEqual(pair["before"], {"z.js": b"ok"})
        self.assertEqual(pair["after"], pair["before"])
        for key in ("_MAX_FILES", "_MAX_TOTAL", "_MAX_ENTRIES", "_MAX_SECONDS"):
            with self.subTest(key=key), patch.object(git_snapshot, key, 0):
                self.assertEqual(git_snapshot.capture_commits(self.root, old, new), {"status": "incomplete"})

    def test_bad_pagination_and_unavailable_repo(self):
        for field, value in (("offset", -1), ("offset", 10001), ("offset", "1"),
                             ("limit", True), ("limit", 0), ("limit", 31)):
            self.assertEqual(git_snapshot.history(self.root, **{field: value}), {"status": "invalid_page"})
        for read, args in ((git_snapshot.history, ()), (git_snapshot.capture_commits, ("1" * 40, "2" * 40))):
            self.assertEqual(read(self.root, *args), {"status": "no_head"})
            self.assertEqual(read(self.root.parent, *args), {"status": "not_repo"})
            with patch("core.git_snapshot.shutil.which", return_value=None):
                self.assertEqual(read(self.root, *args), {"status": "no_git"})

    def test_head_changes_reject_racing_snapshot(self):
        first = self.commit("first")
        next_id = self.commit("second")
        records = git_snapshot._records

        def changed(raw):
            self.commit("raced")
            return records(raw)

        with patch.object(git_snapshot, "_records", side_effect=changed):
            self.assertEqual(git_snapshot.history(self.root), {"status": "stale"})
            self.assertEqual(git_snapshot.capture_commits(self.root, first, next_id), {"status": "stale"})
