"""Read-only, paired project graph analysis for Python change proposals."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import project_map


class ProjectMapDiffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "workspace"
        self.root.mkdir()
        self.paths = []

    def write(self, path, text):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.paths.append(path)
        return dest

    def compare(self, old, new, path="shop/cart.py", **kwargs):
        result = project_map.build_project_map_diff(self.root, self.paths, path, old, new, **kwargs)
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(result["truncated"], result["status"] == "incomplete")
        self.assertEqual(result["ok"], result["status"] in ("ok", "empty"))
        if result["status"] != "ok":
            self.assertEqual((result["functions"], result["imports"], result["calls"]), ([], [], []))
        return result

    def test_reuses_one_index_and_resolves_new_and_lost_incoming_calls(self):
        self.write("app.py", """import shop.cart as cart
def render(): return cart.old() + cart.new() + cart.total()
""")
        base = """from .legacy import fee
def old(): return fee()
def total(): return old() + old()
"""
        candidate = """from .rates import fee as rate
def new(): return rate()
def total(): return new()
"""
        self.write("shop/cart.py", base)
        self.write("shop/legacy.py", "def fee(): return 0.1")
        self.write("shop/rates.py", "def fee(): return 0.2")
        self.write("other.py", "import shop.rates as rates\ndef other(): return rates.fee()")
        self.write("notes.md", "shop/cart.py")
        files = {path: (self.root / path).read_bytes() for path in self.paths}
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse, \
             patch.object(project_map, "_read_source", wraps=project_map._read_source) as read:
            result = self.compare(base, candidate)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["scanned"], 5)
        self.assertEqual(parse.call_count, 6)  # four peers + target parsed twice
        for path in ("app.py", "other.py", "shop/legacy.py", "shop/rates.py"):
            self.assertEqual(sum(row.args[1] == Path(path) for row in read.call_args_list), 1)
        self.assertCountEqual(result["functions"], [
            {"name": "old", "status": "removed", "before_line": 2, "after_line": None},
            {"name": "new", "status": "added", "before_line": None, "after_line": 2},
            {"name": "total", "status": "modified", "before_line": 3, "after_line": 3},
        ])
        self.assertCountEqual(result["imports"], [
            {"source": "shop/cart.py", "target": "shop/legacy.py", "status": "removed"},
            {"source": "shop/cart.py", "target": "shop/rates.py", "status": "added"},
        ])
        self.assertCountEqual([
            (c["source"], c["caller"], c["target"], c["callee"], c["status"]) for c in result["calls"]
        ], [
            ("app.py", "render", "shop/cart.py", "old", "removed"),
            ("app.py", "render", "shop/cart.py", "new", "added"),
            ("shop/cart.py", "old", "shop/legacy.py", "fee", "removed"),
            ("shop/cart.py", "new", "shop/rates.py", "fee", "added"),
            ("shop/cart.py", "total", "shop/cart.py", "old", "removed"),
            ("shop/cart.py", "total", "shop/cart.py", "new", "added"),
        ])
        self.assertEqual(files, {p: (self.root / p).read_bytes() for p in self.paths})
        self.assertEqual(self.compare(base, candidate), result)

    def test_only_semantic_changes_no_execution_or_source_disclosure(self):
        marker = self.root / "executed"
        base = "class Cart:\n    async def quote(self): return 'private marker'\n"
        self.write("shop/cart.py", base)
        moved = "# some notes\n\n" + base.replace("return ", "return   ")
        self.assertEqual(self.compare(base, moved)["status"], "empty")
        changed = f"open({str(marker)!r}, 'w')\n" + moved.replace("private marker", "new private marker")
        result = self.compare(base, changed)
        self.assertEqual(result["functions"], [
            {"name": "Cart.quote", "status": "modified", "before_line": 2, "after_line": 5}])
        self.assertFalse(result["calls"] or result["imports"])
        self.assertFalse(marker.exists())
        self.assertNotIn("private marker", json.dumps(result))

    def test_stale_when_original_bytes_or_text_changed_including_during_scan(self):
        base = "def f(): pass\n"
        raw = b"\xef\xbb\xbfdef f(): pass\r\n"
        dest = self.write("shop/cart.py", raw)
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual(self.compare(base, "", base_digest=digest)["status"], "ok")
        self.assertEqual(self.compare("def f(): return 1", "", base_digest=digest)["status"], "stale")
        plain = hashlib.sha256(base.encode()).hexdigest()
        self.assertEqual(self.compare(base, "", base_digest=plain)["status"], "stale")
        analyze = project_map._analyze_module

        def save_during_analysis(*args, **kwargs):
            dest.write_text(base + "# concurrent edit", encoding="utf-8")
            return analyze(*args, **kwargs)

        with patch.object(project_map, "_analyze_module", side_effect=save_during_analysis):
            self.assertEqual(self.compare(base, "")["status"], "stale")

    def test_invalid_ambiguous_or_incomplete_graph_never_implies_deletions(self):
        base = "def f(): return 1"
        self.write("shop/cart.py", base)
        self.assertEqual(self.compare(base, "def f(")["status"], "invalid")
        self.assertEqual(self.compare(base, None)["status"], "invalid")
        self.assertEqual(self.compare(base, base + "\nf = other")["status"], "unsupported")
        self.assertEqual(self.compare(base, base + "\nfrom mod import *")["status"], "unsupported")
        self.write("bad.py", "def broken(: pass")
        self.assertEqual(self.compare(base, "")["status"], "incomplete")

    def test_partial_either_side_is_rejected_under_shared_limits(self):
        base = "def f(): return 1"
        self.write("shop/cart.py", base)
        candidate = base + "\ndef g(): return f()"
        for attr, limit in (("_MAX_FILES", 0), ("_MAX_ENTRIES", 0), ("_MAX_FUNCTIONS", 1),
                            ("_MAX_EDGES", 0), ("_MAX_BYTES", len(base)), ("_MAX_SECONDS", 0),
                            ("_MAX_SOURCE_CHARS", len(base))):
            with self.subTest(limit=attr), patch.object(project_map, attr, limit):
                self.assertEqual(self.compare(base, candidate)["status"], "incomplete")

    def test_only_visible_real_python_files_can_be_compared(self):
        base = "def f(): pass"
        private = self.root.parent / "private.py"
        private.write_text(base, encoding="utf-8")
        self.write("info.json", "{}")
        for name in ("info.json", "../private.py", private.as_posix(), "hidden.py"):
            with self.subTest(path=name):
                self.assertEqual(self.compare(base, "", name)["status"], "unsupported")
        try:
            (self.root / "link.py").symlink_to(private)
        except OSError:
            self.skipTest("No symlink support")
        self.paths.append("link.py")
        self.assertEqual(self.compare(base, "", "link.py")["status"], "incomplete")

    def test_package_initializers_invalidate_cached_import_resolution(self):
        self.write("shop/__init__.py", "")
        self.write("shop/item.py", "def fee(): return 3")
        self.write("client.py", "from shop import item\ndef f(): return item.fee()")
        result = self.compare("", "def item(): return 1", "shop/__init__.py")
        self.assertEqual(result["imports"], [
            {"source": "client.py", "target": "shop/__init__.py", "status": "added"}])
        self.assertFalse(result["calls"])


if __name__ == "__main__":
    unittest.main()
