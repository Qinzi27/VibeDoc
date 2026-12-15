"""Read-only Git comparisons through the Project Map HTTP handler."""

import json
import os
import shutil
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from tests import test_project_overview as overview


GIT = shutil.which("git")
ROUTE = overview.MAP + "/git"
ARCHITECTURE = ROUTE + "?scope=workspace&architecture=1"
PRICE = "shop/price.py"
BASE = "# @AI:LOCK price\ndef price(): return 'head marker'\n# @AI:END\n"


@unittest.skipUnless(GIT, "Git is required for local snapshot comparisons")
class GitChangesApiTests(unittest.TestCase):
    def setUp(self):
        # Reuse the map's isolated workspace and in-memory HTTP transport.
        self.project = overview.ProjectOverviewTests()
        self.addCleanup(self.project.doCleanups)
        self.project.setUp()
        self.ws = self.project.ws
        self.get = self.project.get
        self.write = self.project.write
        self.app = self.project.app

    def git(self, *args):
        # Ignore any inherited working tree, staging area or local signing defaults.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(
            [GIT, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", *args],
            cwd=self.ws, env=env, timeout=10,
        ).decode().strip()

    def baseline(self):
        self.git("init", "-q")
        self.write(".gitignore", "ignored.py\n")
        self.write(PRICE, BASE)
        self.write("shop/order.py", "from .price import price\ndef total(): return price()\n")
        self.write("old.py", "def legacy(): return 'deleted marker'\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Baseline")
        return self.git("rev-parse", "HEAD")

    @staticmethod
    def detail(binding, path=PRICE):
        return ROUTE + "?" + urlencode({"binding": binding, "path": path})

    def test_head_to_saved_files_even_if_staged_with_no_proposals_or_writes(self):
        head = self.baseline()
        self.write(PRICE, BASE.replace("head marker", "staged marker"))
        self.git("add", PRICE)
        saved = BASE.replace("head marker", "saved marker")
        self.write(PRICE, saved)
        new = "新增 + &.py"
        self.write(new, "def new(): return 'new marker'\n")
        self.write("ignored.py", "def ignored(): return 0\n")
        (self.ws / "old.py").unlink()

        def contents():
            return {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}

        before = contents()
        result = self.get(ROUTE)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["head"], head)
        self.assertEqual(result["workspace_path"], str(self.ws))
        self.assertNotIn("marker", json.dumps(result))
        files = {f["path"]: f for f in result["files"]}
        self.assertEqual({p: f["status"] for p, f in files.items()},
                         {PRICE: "modified", new: "added", "old.py": "removed"})
        self.assertIn("LOCK", files[PRICE]["protected"])
        changed, = files[PRICE]["analysis"]["functions"]
        self.assertEqual((changed["name"], changed["status"]), ("price", "modified"))
        caller, = files[PRICE]["analysis"]["callers"]
        self.assertEqual((caller["source"], caller["caller"], caller["callee"]),
                         ("shop/order.py", "total", "price"))

        for path, old_text, new_text in (
            (PRICE, BASE, saved), (new, "", "def new(): return 'new marker'\n"),
            ("old.py", "def legacy(): return 'deleted marker'\n", ""),
        ):
            row = self.get(self.detail(result["binding"], path))
            self.assertEqual(row["status"], "ok")
            self.assertEqual((row["path"], row["binding"]), (path, result["binding"]))
            detail = row["detail"]
            self.assertEqual((detail["base_text"], detail["candidate_text"]), (old_text, new_text))
            if path == PRICE:
                lines = detail["revision"]["diff_payload"]["diff_lines"]
                self.assertTrue(any(line["in_lock"] for line in lines if line["type"] == "del"))
        self.assertEqual(before, contents())  # Includes the index and Git metadata.
        self.assertEqual(self.get(overview.PROPOSALS)["proposals"], [])

    def test_architecture_is_an_opt_in_read_only_pair_of_git_snapshots(self):
        self.git("init", "-q")
        retired, added = "legacy/rules.py", "discounts/current.py"
        self.write(".gitignore", "ignored.py\n")
        self.write(retired, "def fee(): return 'deleted marker'\n")
        self.write(PRICE, "from legacy.rules import fee\n" + BASE)
        self.write("shop/order.py", "from .price import price\ndef total(): return price()\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Old dependencies")
        (self.ws / retired).unlink()
        self.write(added, "def fee(): return 'added marker'\n")
        self.write("ignored.py", "import legacy.rules\n")
        self.write(PRICE, "from discounts.current import fee\n" + BASE.replace("head marker", "saved marker"))

        before = {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}
        plain = self.get(ROUTE)
        self.assertNotIn("architecture", plain)
        result = self.get(ARCHITECTURE)
        self.assertNotIn("marker", json.dumps(result))
        graph = result.pop("architecture")
        self.assertEqual(result, plain)  # Same HEAD, binding, impacts and file rows.
        self.assertEqual(graph["status"], "ok")
        for side, target, module in (("before", retired, "legacy"), ("after", added, "discounts")):
            files = {f["path"]: f for f in graph[side]["files"]}
            self.assertEqual(set(files), {PRICE, "shop/order.py", target})
            self.assertEqual(files[PRICE]["module_id"], "shop")
            self.assertEqual(files[target]["module_id"], module)
            self.assertEqual(files[target]["module_label"], module)
            self.assertEqual(files[target]["functions"], 1)
            self.assertIn({"from": PRICE, "to": target, "kind": "import"}, graph[side]["edges"])
        self.assertEqual({f["path"]: f["status"] for f in result["files"]},
                         {retired: "removed", added: "added", PRICE: "modified"})

        # Opening a deleted file from the graph must still require its bound detail.
        detail = self.get(self.detail(result["binding"], retired) + "&architecture=1")
        self.assertNotIn("architecture", detail)
        self.assertIn("deleted marker", detail["detail"]["base_text"])
        self.assertEqual(detail["detail"]["candidate_text"], "")
        self.assertEqual(before, {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()})

    def test_architecture_respects_demo_scope_on_both_sides(self):
        self.git("init", "-q")
        self.write(PRICE, BASE)
        self.git("add", ".")
        self.git("commit", "-qm", "Application source only")
        self.write("examples/hello.py", "def greet(): pass\n")
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            demo = self.get(ARCHITECTURE)
            repo = self.get(ROUTE + "?scope=repo&architecture=1")
        self.assertNotEqual(demo["binding"], repo["binding"])
        self.assertEqual(demo["architecture"]["before"]["files"], [])
        self.assertEqual([f["path"] for f in demo["architecture"]["after"]["files"]], ["examples/hello.py"])
        for side in ("before", "after"):
            self.assertIn(PRICE, {f["path"] for f in repo["architecture"][side]["files"]})

    def test_heatmap_uses_live_project_modules_for_existing_and_removed_paths(self):
        self.baseline()
        self.write("skills/shop/legacy.py", "def retired(): return 1\n")
        self.write("skills/retired/SKILL.md", "# Retired\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Old skill boundaries")
        (self.ws / "skills/shop/legacy.py").unlink()
        (self.ws / "skills/retired/SKILL.md").unlink()
        (self.ws / "old.py").unlink()
        self.write("examples/cart/info.md", "Example\n")
        self.write("skills/shop/current.py", "def current(): return 1\n")
        self.write("skills/retired/info.md", "Moved out of a skill\n")
        # Git ignores the marker, but Project Map still groups files by it.
        self.write(".gitignore", "skills/shop/SKILL.md\n")
        self.write("skills/shop/SKILL.md", "# Shop\n")
        report = self.get(ROUTE)
        modules = {f["path"]: f["module_id"] for f in report["files"]}
        self.assertEqual(modules, {
            "old.py": "__root__", "examples/cart/info.md": "examples/cart",
            "skills/shop/current.py": "skills/shop", "skills/shop/legacy.py": "skills/shop",
            "skills/retired/SKILL.md": "skills", "skills/retired/info.md": "skills",
        })
        for f in self.get(overview.MAP)["files"]:
            if f["path"] in modules:
                self.assertEqual(modules[f["path"]], f["module_id"])
        for f in report["files"]:
            self.assertEqual(f["at_risk"], [])
            self.assertFalse(f["at_risk_truncated"])

    def test_heatmap_flags_only_unchanged_peers_of_removed_definitions(self):
        self.baseline()
        self.write(PRICE, "def new_price(): return 'saved marker'\n")
        report = self.get(ROUTE)
        row, = report["files"]
        self.assertEqual(row["module_id"], "shop")
        self.assertEqual(row["at_risk"], [
            {"source": "shop/order.py", "caller": "total", "target": PRICE, "callee": "price"}])
        self.assertFalse(row["at_risk_truncated"])
        self.assertNotIn("marker", json.dumps(report))
        (self.ws / PRICE).unlink()
        removed, = self.get(ROUTE)["files"]
        self.assertEqual(removed["at_risk"], row["at_risk"])
        self.write("unreadable.py", "def broken(\n")
        partial = self.get(ROUTE)
        self.assertEqual(partial["impact_status"], "partial")
        self.assertTrue(all(not f["at_risk"] for f in partial["files"]))

    def test_details_require_a_matching_change_and_snapshot(self):
        self.baseline()
        saved = BASE.replace("head marker", "saved marker")
        self.write(PRICE, saved)
        binding = self.get(ROUTE)["binding"]
        for query in ({"binding": binding}, {"path": PRICE},
                      {"binding": binding, "path": ""}, {"binding": "", "path": PRICE}):
            self.get(ROUTE + "?" + urlencode(query), status=400)

        def stale(url):
            row = self.get(url)
            self.assertEqual(row["status"], "stale")
            self.assertNotIn("detail", row)
            self.assertNotIn("marker", json.dumps(row))

        stale(self.detail("mismatched"))
        for path in ("shop/order.py", "../outside.py", ".git/config", str(self.ws / PRICE)):
            stale(self.detail(binding, path))
        route = self.detail(binding)
        # Even identical clones must not share the same review snapshot.
        clone = shutil.copytree(self.ws, self.ws.parent / "clone")
        with patch.dict(self.app.WORKSPACE_STATE, dir=clone):
            stale(route)
        # A new caller changes the impact list even if price.py is unchanged.
        self.write("shop/entry.py", "from .price import price\ndef render(): return price()\n")
        stale(route)
        (self.ws / "shop/entry.py").unlink()
        self.write(PRICE, saved + "# later\n")
        stale(route)
        self.write(PRICE, saved)
        self.git("commit", "--allow-empty", "-qm", "Same tree, new HEAD")
        stale(route)

    def test_distinguishes_missing_repository_and_empty_results(self):
        self.assertEqual(self.get(ROUTE)["status"], "not_repo")
        self.git("init", "-q")
        self.assertEqual(self.get(ROUTE)["status"], "no_head")
        self.git("commit", "--allow-empty", "-qm", "Empty tree")
        clean = self.get(ROUTE)
        self.assertEqual(clean["status"], "ok")
        self.assertEqual(clean["files"], [])

    def test_remote_and_missing_git_skip_local_comparison(self):
        with patch.object(self.app, "REMOTE_AGENT_MODE", True), \
                patch("core.git_snapshot.capture") as read:
            self.assertEqual(self.get(ROUTE)["status"], "remote")
            self.assertEqual(self.get(ARCHITECTURE)["status"], "remote")
            read.assert_not_called()
        with patch("core.git_snapshot.shutil.which", return_value=None):
            self.assertEqual(self.get(ROUTE)["status"], "no_git")

    def test_format_and_protected_region_boundaries(self):
        self.baseline()
        (self.ws / PRICE).write_bytes(BASE.replace("\n", "\r\n").encode("utf-8-sig"))
        formatted, = self.get(ROUTE)["files"]
        self.assertTrue(formatted["format_only"])
        self.assertEqual(formatted["analysis"]["functions"], [])
        self.assertEqual(formatted["protected"], [])
        for text, tags in (("# New header\n" + BASE, []), (BASE + "# Outside\n", []),
                           (BASE.replace("def price", "# Inside\ndef price"), ["LOCK"])):
            self.write(PRICE, text)
            report = self.get(ROUTE)
            row, = report["files"]
            self.assertEqual(row["protected"], tags)
            group, = self.get(self.detail(report["binding"]))["detail"]["groups"]
            self.assertEqual(group["protected"], tags)

    def test_end_of_file_only_edits_count_as_a_changed_line(self):
        self.baseline()
        self.write(PRICE, BASE.rstrip("\n"))
        row, = self.get(ROUTE)["files"]
        self.assertEqual((row["added"], row["removed"]), (1, 1))
        self.assertEqual(row["analysis"]["functions"], [])
        self.assertEqual(row["protected"], ["LOCK"])

    def test_demo_scope_does_not_report_hidden_files_as_deletions(self):
        self.baseline()
        self.write(PRICE, BASE.replace("head marker", "saved marker"))
        self.write("examples/hello.py", "def greet(): pass\n")
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            demo = self.get(ROUTE)
            self.assertEqual([f["path"] for f in demo["files"]], ["examples/hello.py"])
            repo = self.get(ROUTE + "?scope=repo")
            self.assertCountEqual([f["path"] for f in repo["files"]], [PRICE, "examples/hello.py"])
            self.assertEqual(self.get(self.detail(repo["binding"]))["status"], "stale")
        self.write("deep/" * 13 + "outside.py", "def unreachable(): pass\n")
        self.assertEqual(self.get(ROUTE)["status"], "incomplete")
