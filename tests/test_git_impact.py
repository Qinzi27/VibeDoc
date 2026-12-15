"""Exercise Python semantic changes between two in-memory Git inventories."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import git_impact, project_map


class GitImpactTests(unittest.TestCase):
    def test_new_and_removed_modules_and_unchanged_caller(self):
        shared = {"ui.py": b"from shop.cart import total\ndef render(): return total() + total()\n"}
        old = {**shared, "shop/cart.py": b"from .legacy import fee\ndef total(): return fee()\n",
               "shop/legacy.py": b"def fee(): return 1\n"}
        new = {**shared, "shop/cart.py": b"from .rates import tax\n\ndef total(): return tax()\n",
               "shop/rates.py": b"def tax(): return 2\n"}
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            result = git_impact.analyze(old, new)
        self.assertEqual(parse.call_count, 6)
        self.assertEqual(result, json.loads(json.dumps(result)))
        self.assertEqual(result["status"], "ok")
        files = result["files"]
        self.assertEqual(set(files), {"shop/cart.py", "shop/legacy.py", "shop/rates.py"})
        cart = files["shop/cart.py"]
        self.assertEqual(cart["functions"], [
            {"name": "total", "status": "modified", "before_line": 2, "after_line": 3}])
        self.assertEqual(cart["callers"], [
            {"source": "ui.py", "caller": "render", "target": "shop/cart.py",
             "callee": "total", "status": "unchanged"}])
        self.assertEqual(len(cart["imports"]), 2)
        self.assertEqual(len(cart["calls"]), 2)
        for path, name, status, before, after in (
                ("shop/legacy.py", "fee", "removed", 1, None),
                ("shop/rates.py", "tax", "added", None, 1)):
            self.assertEqual(files[path]["functions"], [
                {"name": name, "status": status, "before_line": before, "after_line": after}])
            edge = {"source": "shop/cart.py", "target": path, "status": status}
            self.assertIn(edge, cart["imports"])
            call = dict(edge, caller="total", callee=name)
            self.assertIn(call, cart["calls"])
            self.assertEqual(files[path]["callers"], [call])
            self.assertEqual(files[path]["indirect"], [
                {"source": "ui.py", "caller": "render", "via_path": "shop/cart.py",
                 "via": "total", "target": path, "callee": name, "status": status}])

    def test_unchanged_intermediate_tracks_both_versions_of_its_callers(self):
        old = {
            "lib.py": b"def fee(): return 1\n",
            "cart.py": b"from lib import fee\ndef total(): return fee()\n",
            "ui.py": b"from cart import total\ndef render(): return total() + total()\ndef old(): return total()",
        }
        new = {**old, "lib.py": b"def fee(): return 2\n", "ui.py": old["ui.py"].replace(b"old", b"new")}
        result = git_impact.analyze(old, new)
        self.assertNotIn("cart.py", result["files"])
        row = result["files"]["lib.py"]
        self.assertFalse(row["indirect_truncated"])
        self.assertCountEqual(row["indirect"], [
            {"source": "ui.py", "caller": name, "via_path": "cart.py",
             "via": "total", "target": "lib.py", "callee": "fee", "status": status}
            for name, status in (("old", "removed"), ("new", "added"), ("render", "unchanged"))])
        self.assertEqual(result, git_impact.analyze(dict(reversed(old.items())), dict(reversed(new.items()))))

    def test_hops_from_different_snapshots_cannot_form_a_path(self):
        a = {"lib.py": b"def fee(): return 1\n", "cart.py": b"def total(): return 0\n",
             "ui.py": b"from cart import total\ndef show(): return total()\n"}
        b = {"lib.py": b"def fee(): return 2\n",
             "cart.py": b"from lib import fee\ndef total(): return fee()\n",
             "ui.py": b"def show(): return 0\n"}
        for old, new in ((a, b), (b, a)):
            result = git_impact.analyze(old, new)
            self.assertEqual(result["status"], "ok")
            row = result["files"]["lib.py"]
            self.assertEqual(len(row["callers"]), 1)
            self.assertEqual(row["indirect"], [])

    def test_distinct_nodes_use_path_and_name_and_exclude_cycles(self):
        old = {"lib.py": b"def a(): return b() + a() + 1\ndef b(): return a() + b()\n",
               "ui.py": b"from lib import b\ndef a(): return b()\n"}
        new = {**old, "lib.py": old["lib.py"].replace(b" + 1", b" + 2")}
        row = git_impact.analyze(old, new)["files"]["lib.py"]
        self.assertEqual(row["indirect"], [
            {"source": "ui.py", "caller": "a", "via_path": "lib.py", "via": "b",
             "target": "lib.py", "callee": "a", "status": "unchanged"}])

    def test_capped_results_prioritize_cross_file_paths_and_preserve_status(self):
        old = {
            "lib.py": b"def a(): return 1\ndef b(): return a()\ndef c(): return b()\n",
            "cart.py": b"from lib import a\ndef total(): return a()\n",
            "ui.py": b"from cart import total\ndef show(): return total()\n",
        }
        new = {**old, "lib.py": old["lib.py"].replace(b"return 1", b"return 2")}
        for limit in ("_MAX_INDIRECT_PER_FILE", "_MAX_INDIRECT_TOTAL"):
            with self.subTest(limit=limit), patch.object(git_impact, limit, 1):
                row = git_impact.analyze(old, new)["files"]["lib.py"]
                self.assertTrue(row["indirect_truncated"])
                self.assertEqual(row["indirect"], [
                    {"source": "ui.py", "caller": "show", "via_path": "cart.py", "via": "total",
                     "target": "lib.py", "callee": "a", "status": "unchanged"}])
                self.assertEqual(len(row["callers"]), 2)
            with patch.object(git_impact, limit, 2):
                row = git_impact.analyze(old, new)["files"]["lib.py"]
                self.assertFalse(row["indirect_truncated"])
                self.assertEqual(len(row["indirect"]), 2)

    def test_partial_snapshot_suppresses_both_hops(self):
        old = {"calc.py": b"def a(): return 1\ndef b(): return a()\ndef c(): return b()\n"}
        new = {"calc.py": old["calc.py"].replace(b"return 1", b"return 2")}
        row = git_impact.analyze(old, new, partial=True)["files"]["calc.py"]
        self.assertEqual(len(row["functions"]), 1)
        self.assertFalse(row["indirect"] or row["callers"] or row["indirect_truncated"])

    def test_aliases_methods_local_calls_and_unchanged_callees(self):
        caller = b"from lib import Tax as T\ndef run(): return T.rate() + T.label()\n"
        base = b"class Tax:\n    def rate(): return 1\n    def label(): return 'label'\n"
        result = git_impact.analyze(
            {"lib.py": base, "app.py": caller},
            {"lib.py": base.replace(b"return 1", b"return price()") + b"def price(): return 2\n",
             "app.py": caller + b"# same calls\n"})
        self.assertEqual(result["status"], "ok")
        app, lib = result["files"]["app.py"], result["files"]["lib.py"]
        self.assertFalse(app["functions"] or app["calls"] or app["imports"] or app["callers"])
        self.assertEqual([(e["source"], e["caller"], e["callee"], e["status"]) for e in lib["callers"]],
                         [("app.py", "run", "Tax.rate", "unchanged"), ("lib.py", "Tax.rate", "price", "added")])
        self.assertEqual(lib["calls"], [lib["callers"][1]])

    def test_non_python_text_and_moved_lines_do_not_create_function_edits(self):
        before = {"README.md": b"text", "app.py": b"async def run(): return 2\n"}
        after = {"tool.js": b"function foo() {}", "app.py": b"\xef\xbb\xbf# text\r\nasync def run(): return   2\r\n"}
        self.assertEqual(git_impact.analyze(before, after), {
            "status": "ok", "files": {"app.py": {
                "status": "ok", "functions": [], "imports": [], "calls": [], "callers": [],
                "indirect": [], "indirect_truncated": False}}})
        self.assertEqual(git_impact.analyze(before, before), {"status": "ok", "files": {}})

    def test_new_module_ambiguity_is_not_a_removed_call(self):
        before = {"rate.py": b"def fee(): return 1\n",
                  "app.py": b"from rate import fee\ndef total(): return fee()\n"}
        after = {**before, "src/rate.py": b"def fee(): return 2\n", "app.py": before["app.py"] + b"\n"}
        result = git_impact.analyze(before, after)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["files"]["src/rate.py"]["functions"][0]["status"], "added")
        self.assertFalse(result["files"]["app.py"]["calls"] or result["files"]["app.py"]["imports"])

    def test_unrelated_wildcards_and_external_calls_do_not_hide_known_callers(self):
        before = {"lib.py": b"def fee(): return 1\n",
                  "wild.py": b"from ext import *\n",
                  "app.py": b"import lib\ndef run(): return unknown(lib.fee())\n"}
        result = git_impact.analyze(before, {**before, "lib.py": b"def fee(): return 2\n"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["files"]["lib.py"]["callers"], [{
            "source": "app.py", "caller": "run", "target": "lib.py", "callee": "fee", "status": "unchanged"}])

    def test_ambiguous_and_invalid_modules_cannot_generate_false_deletions(self):
        before = {"shared.py": b"def old(): return 1\n",
                  "app.py": b"from shared import old\ndef run(): return old()\n"}
        for raw, status in ((b"def old(", "invalid"), (b"\xff", "invalid"),
                            (b"def old(): return 1\ndef old(): return 2", "unsupported"),
                            (b"from pkg import *", "unsupported")):
            with self.subTest(raw=raw):
                after = {"shared.py": raw, "app.py": before["app.py"].replace(b"old()", b"old()+1")}
                result = git_impact.analyze(before, after)
                self.assertEqual(result["status"], "partial")
                failed, valid = result["files"]["shared.py"], result["files"]["app.py"]
                self.assertEqual(failed["status"], status)
                self.assertFalse(failed["functions"] or failed["callers"])
                self.assertEqual(valid["status"], "ok")
                self.assertEqual(valid["functions"][0]["name"], "run")
                self.assertFalse(valid["calls"] or valid["imports"])

    def test_incomplete_snapshots_retain_only_proven_local_edits(self):
        old = {"app.py": b"from lib import fee\ndef run(): return fee()\n",
               "lib.py": b"def fee(): return 2\n"}
        new = {**old, "app.py": b"def run(): return 0\n"}
        partial = git_impact.analyze(old, new, partial=True)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["files"]["app.py"]["functions"][0]["status"], "modified")
        self.assertFalse(partial["files"]["app.py"]["calls"] or partial["files"]["app.py"]["imports"])
        for attr, limit in (("_MAX_FILES", 1), ("_MAX_BYTES", 30), ("_MAX_SOURCE_CHARS", 20),
                            ("_MAX_SECONDS", 0), ("_MAX_FUNCTIONS", 0), ("_MAX_EDGES", 0),
                            ("_MAX_ENTRIES", 1)):
            with self.subTest(attr=attr), patch.object(project_map, attr, limit):
                result = git_impact.analyze(old, new)
                self.assertEqual(result["status"], "incomplete")
                for row in result["files"].values():
                    self.assertFalse(row["calls"] or row["callers"] or row["imports"])
                    self.assertTrue(all(f["status"] == "modified" for f in row["functions"]))

    def test_removal_risks_exclude_deleted_and_byte_changed_callers(self):
        peer = b"from lib import fee\ndef total(): return fee()\n"
        old = {"lib.py": b"def fee(): return 1\n", "gone.py": peer, "same.py": peer,
               "changed.py": peer, "format.py": peer}
        new = {"same.py": peer, "changed.py": peer + b"# Edited\n", "format.py": peer.replace(b"\n", b"\r\n")}
        impact = git_impact.analyze(old, new)
        self.assertEqual(len(impact["files"]["lib.py"]["callers"]), 4)
        self.assertEqual(git_impact.removal_risks(impact, "lib.py"), {
            "at_risk": [{"source": "same.py", "caller": "total", "target": "lib.py", "callee": "fee"}],
            "at_risk_truncated": False,
        })
        partial = git_impact.analyze(old, new, partial=True)
        self.assertFalse(git_impact.removal_risks(partial, "lib.py")["at_risk"])

    def test_removal_risk_limit_applies_per_changed_file_after_excluding_edited_peers(self):
        caller = b"from tax import tax\nfrom fee import fee\ndef run(): return tax() + fee()\n"
        peers = {"one.py": caller, "two.py": caller}
        old = {**peers, "edited.py": caller, "tax.py": b"def tax(): pass", "fee.py": b"def fee(): pass"}
        impact = git_impact.analyze(old, peers)
        for limit in (1, 2):
            with patch.object(git_impact, "_MAX_AT_RISK", limit):
                for path in ("tax.py", "fee.py"):
                    result = git_impact.removal_risks(impact, path)
                    self.assertEqual(result["at_risk_truncated"], limit == 1)
                    self.assertEqual([r["source"] for r in result["at_risk"]], list(peers)[:limit])

    def test_does_not_run_or_return_source(self):
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / "executed"
            code = f"open({str(marker)!r}, 'w')\ndef new(): return 'private marker'\n".encode()
            result = git_impact.analyze({}, {"unsafe.py": code})
            self.assertFalse(marker.exists())
            self.assertNotIn("private marker", json.dumps(result))
            self.assertEqual(result["files"]["unsafe.py"]["functions"][0]["status"], "added")


class GitPreviewTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            "lib.py": b"def fee(): return 2\ndef total(): return fee()\ndef kept(): return 3\n",
            "cart.py": b"from lib import fee as tax, total\ndef buy(): return tax() + tax() + total()\n",
            "ui.py": b"from cart import buy\ndef submit(): return buy()\n",
        }
        self.candidate = "def total(): return 99\ndef kept(): return 3\n"

    def test_preview_checks_only_removed_definitions_called_by_other_files(self):
        original = self.saved.copy()
        result = git_impact.preview(self.saved, "lib.py", self.candidate)
        self.assertEqual(self.saved, original)
        self.assertEqual(result["status"], "ok")
        row = result["analysis"]
        self.assertEqual([(fn["name"], fn["status"]) for fn in row["functions"]],
                         [("fee", "removed"), ("total", "modified")])
        self.assertIn({"source": "ui.py", "caller": "submit", "via_path": "cart.py", "via": "buy",
                       "target": "lib.py", "callee": "fee", "status": "removed"}, row["indirect"])
        self.assertEqual(result["at_risk"], [
            {"source": "cart.py", "caller": "buy", "target": "lib.py", "callee": "fee"}])
        self.assertFalse(result["at_risk_truncated"])
        self.assertNotIn("return 99", json.dumps(result))

    def test_moved_or_edited_definition_does_not_warn(self):
        result = git_impact.preview(self.saved, "lib.py", self.candidate + "def fee(): return 12\n")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(any(e["status"] == "unchanged" for e in result["analysis"]["callers"]))
        self.assertFalse(result["at_risk"])

    def test_partial_unparseable_and_ambiguous_inputs_cannot_report_lost_callers(self):
        for case in (
            git_impact.preview(self.saved, "lib.py", self.candidate, partial=True),
            git_impact.preview(self.saved, "lib.py", "def broken("),
            git_impact.preview(self.saved, "lib.py", "from thirdparty import *"),
            git_impact.preview({**self.saved, "other.py": b"def broken("}, "lib.py", self.candidate),
        ):
            self.assertEqual(case["status"], "partial")
            self.assertFalse(case["at_risk"] or case["at_risk_truncated"] or case["analysis"]["callers"])
        ambiguous = {**self.saved, "src/lib.py": self.saved["lib.py"]}
        self.assertFalse(git_impact.preview(ambiguous, "lib.py", self.candidate)["at_risk"])

    def test_incomplete_index_cannot_report_lost_callers(self):
        for limit in ("_MAX_ENTRIES", "_MAX_FILES", "_MAX_SECONDS", "_MAX_BYTES", "_MAX_EDGES"):
            with self.subTest(limit=limit), patch.object(project_map, limit, 0):
                result = git_impact.preview(self.saved, "lib.py", self.candidate)
                self.assertEqual(result["status"], "incomplete")
                self.assertFalse(result["at_risk"] or result["at_risk_truncated"])

    def test_warnings_truncate_without_hiding_analysis(self):
        for n in (120, 121):
            self.saved["cart.py"] = ("from lib import fee\n" + "".join(
                f"def buy{i:03}(): return fee()\n" for i in range(n))).encode()
            result = git_impact.preview(self.saved, "lib.py", self.candidate)
            self.assertEqual(len(result["at_risk"]), 120)
            self.assertEqual(result["at_risk"][-1]["caller"], "buy119")
            self.assertEqual(result["at_risk_truncated"], n > 120)
            self.assertEqual(len(result["analysis"]["callers"]), n + 1)  # Includes a local caller.

    def test_preview_keeps_initializer_bom_and_reuses_peer_bytes(self):
        saved = {"pkg/__init__.py": b"\xef\xbb\xbfdef fee(): return 1\r\n",
                 "cart.py": b"import pkg\ndef buy(): return pkg.fee()\n"}
        with patch.object(git_impact, "analyze", wraps=git_impact.analyze) as analyze:
            result = git_impact.preview(saved, "pkg/__init__.py", "")
        before, proposed = analyze.call_args.args
        self.assertEqual(proposed["pkg/__init__.py"], b"\xef\xbb\xbf")
        self.assertIs(before["cart.py"], proposed["cart.py"])
        self.assertEqual(result["at_risk"][0]["caller"], "buy")

    def test_non_python_missing_and_identical_targets(self):
        self.assertIsNone(git_impact.preview(self.saved, "data.csv", "a,b"))
        self.assertEqual(git_impact.preview(self.saved, "missing.py", "")["status"], "incomplete")
        same = git_impact.preview(self.saved, "lib.py", self.saved["lib.py"].decode())
        self.assertEqual(same, {"status": "ok", "analysis": None, "at_risk": [], "at_risk_truncated": False})
