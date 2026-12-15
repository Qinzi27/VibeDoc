"""Compare module boundaries and references from captured Git bytes only."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from core import git_changes, git_snapshot, project_map, workspace_collab


class GitArchitectureTests(unittest.TestCase):
    def architecture(self, before, after, *, local=(), skipped=0):
        inventory = list(after) + list(local)
        capture = {"status": "ok", "before": before, "after": after,
                   "head": "f" * 40, "skipped": skipped}
        with patch.object(git_snapshot, "capture", return_value=capture) as read, \
                patch("builtins.open", side_effect=AssertionError("unexpected disk read")):
            report = git_changes.changes(Path("/captured"), inventory, architecture=True)
        read.assert_called_once()
        self.assertNotIn("private marker", json.dumps(report))
        return report["architecture"]

    def test_independent_skill_markers_and_shared_ignored_marker(self):
        shared = {"src/cart/order.py": b"def order(): pass\n",
                  "src/bills/price.py": b"def price(): pass\n",
                  "src/other/local.py": b"def run(): pass\n"}
        before = {**shared, "src/cart/SKILL.md": b"private marker"}
        after = {**shared, "src/bills/SKILL.md": b"private marker"}
        arch = self.architecture(before, after, local=["src/other/SKILL.md"])
        self.assertEqual(arch["status"], "ok")
        for side, source, ids in (("before", before, ["src/cart", "src", "src/other"]),
                                  ("after", after, ["src", "src/bills", "src/other"])):
            metadata = {f["path"]: f for f in arch[side]["files"]}
            self.assertEqual(set(metadata), set(source))
            self.assertEqual([metadata[p]["module_id"] for p in shared], ids)
            self.assertEqual([metadata[p]["functions"] for p in shared], [1, 1, 1])

    def test_resolves_each_side_once_with_import_precedence(self):
        reader = b"from lib import price\n# lib/price.py\ndef total(): return price.cost()\n"
        shared = {"app/cart.py": reader, "lib/__init__.py": b""}
        target = "lib/price.py"
        old = {**shared, target: b"def cost(): return 'private marker'\n"}
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            arch = self.architecture(old, shared)
        self.assertEqual(parse.call_count, 5)
        self.assertEqual(arch["status"], "ok")
        self.assertEqual(arch["before"]["edges"], [{"from": "app/cart.py", "to": target, "kind": "import"}])
        self.assertEqual(arch["after"]["edges"], [{"from": "app/cart.py", "to": "lib/__init__.py",
                                                  "kind": "import"}])
        self.assertEqual([f["functions"] for f in arch["before"]["files"]], [1, 0, 1])

    def test_non_python_changes_keep_existing_imports_and_update_references(self):
        shared = {"lib/main.py": b"def main(): pass\n", "run.py": b"import lib.main\n",
                  "web/app.ts": b"import x from '../lib/value'\n",
                  "scripts/run.sh": b"python lib/main.py\n", "docs/app.md": b"[run](../run.py)\n"}
        after = {**shared, "lib/value.ts": b"export default 1\n", "docs/app.md": b"See `web/app.ts`\n"}
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            arch = self.architecture(shared, after)
        self.assertEqual(parse.call_count, 2)
        self.assertEqual(arch["status"], "ok")
        edges = [{"from": "scripts/run.sh", "to": "lib/main.py", "kind": "script_ref"},
                 {"from": "run.py", "to": "lib/main.py", "kind": "import"}]
        self.assertCountEqual(arch["before"]["edges"], edges + [
            {"from": "docs/app.md", "to": "run.py", "kind": "doc_ref"}])
        self.assertCountEqual(arch["after"]["edges"], edges + [
            {"from": "web/app.ts", "to": "lib/value.ts", "kind": "import"},
            {"from": "docs/app.md", "to": "web/app.ts", "kind": "path_ref"}])
        self.assertEqual(arch, self.architecture(dict(reversed(shared.items())), dict(reversed(after.items()))))

    def test_clean_workspace_and_complete_deletion(self):
        src = {"a.py": b"import b\n", "b.py": b"def fee(): pass\n"}
        clean = self.architecture(src, src)
        self.assertEqual(clean["before"], clean["after"])
        self.assertEqual(len(clean["before"]["edges"]), 1)
        self.assertEqual(self.architecture(src, {})["after"], {"files": [], "edges": []})
        self.assertEqual(self.architecture({}, src)["before"], {"files": [], "edges": []})

    def test_incomplete_inventories_never_report_module_deletions(self):
        arch = self.architecture({"a.py": b""}, {}, skipped=1)
        self.assertEqual(arch, {"status": "incomplete"})

    def test_incomplete_links_drop_both_edge_sets_only(self):
        before = {"lib.py": b"def a(): pass\n", "api.py": b"import lib\n"}
        after = {**before, "guide.md": b"[entry](api.py)\n"}
        for module, attr, value in ((workspace_collab, "_MAX_MAP_REFERENCES", 0),
                                    (workspace_collab, "_MAX_INDEX_FILE_BYTES", 15),
                                    (workspace_collab, "_MAX_REFERENCE_SECONDS", 0),
                                    (project_map, "_MAX_FILES", 1)):
            with self.subTest(limit=attr), patch.object(module, attr, value):
                arch = self.architecture(before, after)
                self.assertEqual(arch["status"], "partial")
                for side, source in (("before", before), ("after", after)):
                    self.assertEqual(arch[side]["edges"], [])
                    self.assertEqual({f["path"] for f in arch[side]["files"]}, set(source))
        invalid = {**after, "api.py": b"def invalid(\n"}
        arch = self.architecture(before, invalid)
        self.assertEqual(arch["status"], "partial")
        self.assertEqual(arch["before"]["edges"], [])
        self.assertEqual(arch["after"]["edges"], [])
