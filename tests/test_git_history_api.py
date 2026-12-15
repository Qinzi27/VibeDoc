"""Read-only commit history and bound architecture comparisons via HTTP."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from tests import test_git_changes_api as git_api


HISTORY = git_api.ROUTE + "/history"
CLIENT = "shop/checkout.py"
OLD = "legacy/price.py"
NEW = "billing/price.py"
LEFT = "from legacy.price import price\ndef checkout(): return price()\n"
RIGHT = LEFT.replace("legacy", "billing")


@unittest.skipUnless(git_api.GIT, "Requires local Git")
class GitHistoryApiTests(unittest.TestCase):
    def setUp(self):
        project = git_api.GitChangesApiTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        self.app, self.ws, self.get = project.app, project.ws, project.get
        self.git, self.write = project.git, project.write

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-qm", subject, "-m", "Private commit body")
        return self.git("rev-parse", "HEAD")

    def checkpoints(self):
        self.git("init", "-q")
        self.write(CLIENT, LEFT)
        self.write(OLD, "def price(): return 'before marker'\n")
        self.write("examples/sample.md", "Earlier example\n")
        before = self.commit("Initial pricing")
        self.write(CLIENT, RIGHT)
        (self.ws / OLD).unlink()
        self.write(NEW, "def price(): return 'after marker'\n")
        self.write("examples/sample.md", "Later example\n")
        after = self.commit("迁移价格模块")
        return before, after

    @staticmethod
    def query(before, after, *, scope="workspace", **detail):
        fields = dict(scope=scope, before=before, after=after)
        fields.update(detail or {"architecture": 1})
        return git_api.ROUTE + "?" + urlencode(fields)

    def test_commit_list_contains_summary_metadata_and_paginates(self):
        before, after = self.checkpoints()
        first = self.get(HISTORY + "?offset=0")
        self.assertEqual(first["workspace_path"], str(self.ws))
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["head"], after)
        self.assertFalse(first["more"])
        self.assertEqual([(row["id"], row["subject"]) for row in first["commits"]],
                         [(after, "迁移价格模块"), (before, "Initial pricing")])
        for row in first["commits"]:
            self.assertRegex(row["date"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(self.get(HISTORY + "?offset=1")["commits"], first["commits"][1:])
        for hidden in ("Private commit body", "marker", "test@example.invalid", CLIENT):
            self.assertNotIn(hidden, json.dumps(first))

    def test_non_head_range_ignores_staged_and_untracked_changes_and_never_writes(self):
        before, after = self.checkpoints()
        (self.ws / NEW).unlink()
        self.write(CLIENT, "def checkout(): return 'current marker'\n")
        self.commit("Remove billing")
        self.write(CLIENT, "def unfinished(:\n")
        self.git("add", CLIENT)
        (self.ws / CLIENT).unlink()
        self.write("extra/live.py", "def live(): return 'live marker'\n")
        # A live map would be truncated. Neither historical snapshot uses it.
        self.write("deep/" * 13 + "outside.py", "def f(): pass\n")

        def contents():
            return {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}

        initial = contents()
        report = self.get(self.query(before, after))
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["head"], after)
        self.assertEqual(report["history"], {"before": before, "after": after})
        self.assertNotIn("marker", json.dumps(report))
        self.assertEqual({f["path"]: f["status"] for f in report["files"]},
                         {OLD: "removed", NEW: "added", CLIENT: "modified", "examples/sample.md": "modified"})
        graph = report["architecture"]
        self.assertEqual(graph["status"], "ok")
        for side, path, module in (("before", OLD, "legacy"), ("after", NEW, "billing")):
            files = {f["path"]: f["module_id"] for f in graph[side]["files"]}
            self.assertEqual(files, {CLIENT: "shop", path: module, "examples/sample.md": "examples"})
            self.assertEqual(graph[side]["edges"], [{"from": CLIENT, "to": path, "kind": "import"}])

        for path, old, new in ((CLIENT, LEFT, RIGHT), (OLD, "def price(): return 'before marker'\n", ""),
                               (NEW, "", "def price(): return 'after marker'\n")):
            row = self.get(self.query(before, after, path=path, binding=report["binding"]))
            self.assertEqual(row["history"], report["history"])
            self.assertEqual(row["binding"], report["binding"])
            self.assertEqual(row["path"], path)
            self.assertNotIn("architecture", row)
            detail = row["detail"]
            self.assertEqual((detail["base_text"], detail["candidate_text"]), (old, new))
            self.assertFalse(detail.get("groups"))
        self.assertEqual(initial, contents())  # Includes the Git index and refs.
        self.assertEqual(self.get(git_api.overview.PROPOSALS)["proposals"], [])

    def test_binding_identifies_ordered_commit_ids_even_for_identical_trees(self):
        self.git("init", "-q")
        self.write(CLIENT, LEFT)
        a = self.commit("First")
        b = self.commit("Same tree as first")
        self.write(CLIENT, RIGHT)
        c = self.commit("Third")
        d = self.commit("Same tree as third")
        pairs = [(a, c), (b, c), (a, d), (c, a), (c, d)]
        bindings = [self.get(self.query(*pair))["binding"] for pair in pairs]
        # c..d and HEAD..saved have the same head and identical file bytes.
        live = self.get(git_api.ROUTE)["binding"]
        self.assertEqual(len(set(bindings + [live])), len(pairs) + 1)
        self.write(CLIENT, LEFT)
        wrong = [self.query(*pair, path=CLIENT, binding=bindings[0]) for pair in pairs[1:]]
        wrong.append(git_api.GitChangesApiTests.detail(bindings[0], CLIENT))
        wrong.append(self.query(a, c, path=CLIENT, binding=self.get(git_api.ROUTE)["binding"]))
        for url in wrong:
            stale = self.get(url)
            self.assertEqual(stale["status"], "stale")
            self.assertNotIn("detail", stale)

    def test_historical_demo_filter_applies_to_both_sides(self):
        before, after = self.checkpoints()
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            demo = self.get(self.query(before, after))
            repo = self.get(self.query(before, after, scope="repo"))
            self.assertNotEqual(demo["binding"], repo["binding"])
            for side in ("before", "after"):
                self.assertEqual([f["path"] for f in demo["architecture"][side]["files"]], ["examples/sample.md"])
                self.assertIn(CLIENT, {f["path"] for f in repo["architecture"][side]["files"]})
            self.assertEqual(self.get(self.query(before, after, path=CLIENT, binding=repo["binding"]))["status"],
                             "stale")

    def test_malformed_parameters_do_not_fall_back_to_the_live_workspace(self):
        before, after = self.checkpoints()
        for query in ("before=" + before, "after=" + after, "before=&after=" + after,
                      "before=HEAD&after=" + after, "before=" + before + "&after=" + before,
                      f"before={before}&after={after}&after={before}"):
            with self.subTest(query=query):
                result = self.get(git_api.ROUTE + "?architecture=1&" + query)
                self.assertEqual(result["status"], "invalid_revision")
                self.assertNotIn("architecture", result)
                self.assertNotIn("files", result)
        for offset in ("", "-1", "nan", "10001", "0&offset=1"):
            with self.subTest(offset=offset):
                page = self.get(HISTORY + "?offset=" + offset)
                self.assertEqual(page["status"], "invalid_page")
                self.assertNotIn("commits", page)

    def test_missing_repo_unborn_head_and_remote_mode(self):
        comparison = self.query("a" * 40, "b" * 40)
        for route in (HISTORY, comparison):
            self.assertEqual(self.get(route)["status"], "not_repo")
        self.git("init", "-q")
        self.assertEqual(self.get(HISTORY)["status"], "no_head")
        with patch.object(self.app, "REMOTE_AGENT_MODE", True), patch("core.git_snapshot._command") as run:
            for route in (HISTORY, comparison):
                self.assertEqual(self.get(route)["status"], "remote")
            run.assert_not_called()

    def test_ssh_connection_does_not_proxy_or_read_local_history(self):
        remote = self.app.REMOTE_SSH_MANAGER
        with patch.object(remote, "is_connected", return_value=True), \
                patch.object(remote, "proxy_http") as proxy, patch("core.git_snapshot._command") as run:
            for route in (HISTORY, self.query("a" * 40, "b" * 40), git_api.ROUTE):
                result = self.get(route)
                self.assertEqual(result["status"], "remote")
                self.assertFalse(result["workspace_path"])
            proxy.assert_not_called()
            run.assert_not_called()
