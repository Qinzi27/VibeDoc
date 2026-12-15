"""Check the project map's read-only, bounded Python static index."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import project_map


class ProjectMapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "workspace"
        self.root.mkdir()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def graph(self, *paths):
        result = project_map.build_project_map(self.root, list(paths))
        self.assertTrue(result["ok"])
        self.assertEqual(json.loads(json.dumps(result)), result)
        names = {f["path"]: {fn["name"] for fn in f["functions"]} for f in result["files"]}
        self.assertEqual(result["scanned"], len(names))
        for dep in result["imports"]:
            self.assertIn(dep["source"], names)
            self.assertIn(dep["target"], names)
        for call in result["calls"]:
            self.assertIn(call["caller"], names[call["source"]])
            self.assertIn(call["callee"], names[call["target"]])
        return result

    @staticmethod
    def calls(result):
        return {(c["source"], c["caller"], c["target"], c["callee"]) for c in result["calls"]}

    @staticmethod
    def imports(result):
        return {(c["source"], c["target"]) for c in result["imports"]}

    def test_local_calls_are_scoped_ordered_and_deduplicated(self):
        src = self.write("main.py", b"\xef\xbb\xbfclass Cart:\r\n"
                         b"    def total(self): return self.tax() + self.tax()\r\n"
                         b"    def tax(self): return rate()\r\n"
                         b"def rate(): return 3\r\n"
                         b"def callback(rate): return rate()\r\n"
                         b"async def launch(): return Cart.total()\r\n")
        result = self.graph("main.py", "README.md", "main.py")
        self.assertFalse(result["truncated"])
        self.assertEqual(result["files"], [{
            "path": "main.py", "digest": hashlib.sha256(src.read_bytes()).hexdigest(),
            "functions": [{"name": "Cart.total", "line": 2}, {"name": "Cart.tax", "line": 3},
                          {"name": "rate", "line": 4}, {"name": "callback", "line": 5},
                          {"name": "launch", "line": 6}],
        }])
        self.assertEqual(result["imports"], [])
        self.assertEqual(len(result["calls"]), 3)
        self.assertEqual(self.calls(result), {
            ("main.py", "Cart.total", "main.py", "Cart.tax"),
            ("main.py", "Cart.tax", "main.py", "rate"),
            ("main.py", "launch", "main.py", "Cart.total"),
        })

    def test_imports_relative_aliases_src_layout_and_nested_local_imports(self):
        self.write("src/shop/__init__.py", "")
        self.write("src/shop/rates.py", "def fee(): return 2\nclass Price:\n @staticmethod\n def vat(): return 1")
        self.write("src/shop/empty.py", "")
        self.write("src/shop/cart.py", """from . import rates as prices
from .rates import Price as P
from . import empty
def total(): return prices.fee() + P.vat()
def local():
    from .rates import fee as f
    return f()
def unrelated(): return f()
""")
        self.write("entry.py", """import shop.cart as cart
import shop.rates
def main(): return cart.total() + shop.rates.fee()
""")
        self.write("src/shop/ui/view.py", "from ..cart import total\ndef show(): return total()")
        paths = ("entry.py", "src/shop/ui/view.py", "src/shop/cart.py",
                 "src/shop/__init__.py", "src/shop/rates.py", "src/shop/empty.py")
        result = self.graph(*paths)
        self.assertEqual(result, self.graph(*paths))
        self.assertFalse(result["truncated"])
        self.assertEqual(self.imports(result), {
            ("entry.py", "src/shop/cart.py"), ("entry.py", "src/shop/rates.py"),
            ("src/shop/ui/view.py", "src/shop/cart.py"),
            ("src/shop/cart.py", "src/shop/empty.py"), ("src/shop/cart.py", "src/shop/rates.py"),
        })
        self.assertEqual(self.calls(result), {
            ("entry.py", "main", "src/shop/cart.py", "total"),
            ("entry.py", "main", "src/shop/rates.py", "fee"),
            ("src/shop/cart.py", "total", "src/shop/rates.py", "Price.vat"),
            ("src/shop/cart.py", "total", "src/shop/rates.py", "fee"),
            ("src/shop/cart.py", "local", "src/shop/rates.py", "fee"),
            ("src/shop/ui/view.py", "show", "src/shop/cart.py", "total"),
        })

    def test_unambiguous_imports_are_kept_even_without_calls(self):
        self.write("main.py", """import os, unused as x
from helper import inc
def shadowed(inc): return inc()
def rebound():
    inc = other
    return inc()
def dynamic(obj): return obj.inc()
""")
        self.write("unused.py", "")
        self.write("helper.py", "def inc(): return 1")
        self.write("src/helper.py", "def inc(): return 2")
        self.write("wild.py", "from helper import *\ndef unknown(): return inc()")
        files = ("main.py", "unused.py", "helper.py", "wild.py")
        result = self.graph(*files)
        self.assertEqual(result["calls"], [])
        self.assertEqual(self.imports(result), {("main.py", "unused.py"), ("main.py", "helper.py"),
                                                ("wild.py", "helper.py")})
        with patch.object(project_map, "_MAX_FILES", len(files)):
            prefix = self.graph(*files, "src/helper.py")
        self.assertTrue(prefix["truncated"])
        self.assertEqual(self.imports(prefix), {("main.py", "unused.py")})

    def test_reexport_or_submodule_is_not_guessed(self):
        self.write("pkg/__init__.py", "from other import worker")
        self.write("pkg/worker.py", "def run(): return 1")
        self.write("main.py", "from pkg import worker\ndef local(): return worker.run()")
        result = self.graph("pkg/__init__.py", "pkg/worker.py", "main.py")
        self.assertEqual(self.imports(result), {("main.py", "pkg/__init__.py")})
        self.assertEqual(result["calls"], [])

    def test_unsafe_or_invalid_files_leave_no_dangling_links(self):
        marker = self.root / "executed"
        self.write("entry.py", f"open({str(marker)!r}, 'w')\nimport invalid\ndef run(): return invalid.target()")
        self.write("invalid.py", "def broken(")
        self.write("binary.py", b"\xff\xfe")
        self.write("vendor/omitted.py", "def ignored(): pass")
        outside = self.write("../outside.py", "def leaked(): pass")
        result = self.graph("entry.py", "invalid.py", "binary.py", "vendor/omitted.py",
                            "../outside.py", outside.as_posix(), "missing.py")
        self.assertTrue(result["truncated"])
        self.assertFalse(marker.exists())
        self.assertEqual([f["path"] for f in result["files"]], ["entry.py"])
        self.assertFalse(result["imports"] or result["calls"])
        self.assertNotIn("open(", json.dumps(result))

    def test_links_including_intermediate_directories_are_skipped(self):
        outside = self.write("../external/file.py", "def leaked(): pass")
        inside = self.write("safe.py", "def safe(): pass")
        try:
            (self.root / "linked").symlink_to(outside.parent, target_is_directory=True)
            (self.root / "link.py").symlink_to(outside)
            (self.root / "internal.py").symlink_to(inside)
        except OSError:
            self.skipTest("Symlinks not available")
        result = self.graph("safe.py", "linked/file.py", "link.py", "internal.py")
        self.assertTrue(result["truncated"])
        self.assertEqual([f["path"] for f in result["files"]], ["safe.py"])

    def test_bounds_keep_sufficiently_small_files_and_no_missing_targets(self):
        src = "from b import f\ndef run(): return f()\n"
        self.write("a.py", src)
        self.write("b.py", "def f(): pass")
        for key, value in (("_MAX_FILES", 1), ("_MAX_BYTES", len(src)), ("_MAX_SECONDS", 0),
                           ("_MAX_FUNCTIONS", 1), ("_MAX_ENTRIES", 1), ("_MAX_SOURCE_CHARS", 14)):
            with self.subTest(key=key), patch.object(project_map, key, value):
                result = self.graph("a.py", "b.py")
                self.assertTrue(result["truncated"])
                self.assertLessEqual(result["scanned"], 1)
                self.assertFalse(result["imports"] or result["calls"])
        with patch.object(project_map, "_MAX_EDGES", 1):
            result = self.graph("a.py", "b.py")
            self.assertTrue(result["truncated"])
            self.assertEqual(len(result["imports"]) + len(result["calls"]), 1)


if __name__ == "__main__":
    unittest.main()
