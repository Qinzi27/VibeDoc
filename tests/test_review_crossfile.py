"""Cross-file analysis only uses reviewed snapshots and bounded local source reads."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import review_crossfile as cross
from core.review_impact import build_review_impact


BASE = "def score(): return 1\n"
CANDIDATE = "def score(): return 2\n"


class CrossfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def graph(self, path="rate.py", base=BASE, candidate=CANDIDATE):
        return cross.build_crossfile_impact(self.root, path, base, candidate,
                                            build_review_impact(base, candidate))

    def test_both_directions_comparing_snapshots_with_external_byte_digests(self):
        base = "import fees as f\ndef score(): return f.old() + f.same()\n"
        cand = base.replace("old()", "new()")
        fees = self.write("fees.py", "def old(): pass\ndef new(): pass\ndef same(): pass\n")
        client = self.write("client.py", b"\xef\xbb\xbffrom rate import score as run\r\n\r\n"
                            b"async def invoice(): return run() + run()\r\n")
        self.write("rate.py", "# disk no longer matches the proposal")
        graph = self.graph(base=base, candidate=cand)
        self.assertEqual((graph["status"], graph["scanned"], graph["truncated"]), ("ok", 2, False))
        self.assertEqual(len(graph["edges"]), 4)
        expected = {("score", "old", "removed", 1), ("score", "new", "added", 2),
                    ("score", "same", "unchanged", 3), ("invoice", "score", "unchanged", 3)}
        self.assertEqual({(e["source"], e["target"], e["status"], e["line"]) for e in graph["edges"]}, expected)
        for e in graph["edges"]:
            path = client if e["direction"] == "incoming" else fees
            self.assertEqual(e["path"], path.name)
            self.assertEqual(e["digest"], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_package_imports_and_methods_across_src_layout(self):
        self.write("src/pkg/__init__.py", "")
        self.write("src/pkg/launch.py", "from . import rate as r\ndef run(): return r.score()\n")
        self.write("src/pkg/utils/helpers.py", "from ..rate import score\nclass C:\n def run(self): return score()\n")
        self.write("src/pkg/fees.py", "class Fees:\n @staticmethod\n def compute(): return 1\n")
        self.write("tests/check.py", "import pkg.rate\ndef verify(): return pkg.rate.score()\n")
        cand = "from .fees import Fees as F\ndef score(): return F.compute()\n"
        graph = self.graph(path="src/pkg/rate.py", candidate=cand)
        self.assertEqual({(e["path"], e["source"], e["target"]) for e in graph["edges"]}, {
            ("src/pkg/fees.py", "score", "Fees.compute"),
            ("src/pkg/launch.py", "run", "score"),
            ("tests/check.py", "verify", "score"),
            ("src/pkg/utils/helpers.py", "C.run", "score"),
        })

    def test_local_imports_do_not_leak_across_callers(self):
        self.write("consumer.py", """from rate import score
def local_import():
    import rate as m
    return m.score()
def shadowed():
    from endpoint import score
    return score()
def unrelated(): return m.score()
""")
        links = self.graph()["edges"]
        self.assertEqual([(e["source"], e["target"]) for e in links], [("local_import", "score")])

    def test_added_and_removed_functions_only_show_direct_edges(self):
        self.write("client.py", "from rate import score, rename\ndef run(): return score() + rename()\n")
        self.write("outer.py", "from client import run\ndef main(): return run()\n")
        graph = self.graph(candidate=BASE.replace("score", "rename"))
        self.assertEqual({(e["target"], e["status"]) for e in graph["edges"]},
                         {("score", "removed"), ("rename", "added")})

    def test_shadowed_ambiguous_dynamic_and_wildcard_names_are_omitted(self):
        self.write("shadow.py", """from rate import score
def param(score): return score()
def rebind():
    score = object()
    return score()
def plugin(obj): return obj.score()
def closure(): return lambda: score()
def outer():
    def nested(): return score()
    return nested
""")
        self.write("other.py", "from rate import score\nfrom other import score\ndef run(): return score()\n")
        self.write("wild.py", "from rate import *\ndef run(): return score()\n")
        self.assertEqual(self.graph()["status"], "empty")
        self.write("client.py", "from rate import score\ndef run(): return score()\n")
        self.write("src/rate.py", BASE)
        self.assertEqual(self.graph()["status"], "empty")

    def test_no_execution_no_external_symlinks_and_no_ignored_trees(self):
        text = "from rate import score\ndef run(): return score()\n"
        for folder in ("node_modules", ".cache", ".venv", "build", "dist", "__pycache__"):
            self.write(folder + "/client.py", text)
        sentinel = self.root / "executed"
        self.write("read.py", f"open({str(sentinel)!r}, 'w')\n" + text)
        outside = self.write("../external/client.py", text)
        try:
            (self.root / "linked.py").symlink_to(outside)
            (self.root / "linked").symlink_to(outside.parent, target_is_directory=True)
            (self.root / "internal.py").symlink_to(self.root / "read.py")
        except OSError:
            # Windows hosts may disallow symlinks, but the execution guard still applies.
            pass
        graph = self.graph()
        self.assertEqual([e["path"] for e in graph["edges"]], ["read.py"])
        self.assertFalse(sentinel.exists())
        self.assertEqual(self.graph("../external/client.py")["status"], "unavailable")
        if (self.root / "linked").is_symlink():
            self.assertEqual(self.graph("linked/client.py")["status"], "unavailable")

    def test_limits_malformed_input_and_no_change_skip(self):
        text = "from rate import score\ndef run(): return score()\n"
        self.write("a.py", text)
        self.write("b.py", text)
        for key, maximum in (("_MAX_EDGES", 1), ("_MAX_FILES", 1), ("_MAX_BYTES", len(text))):
            with self.subTest(key=key), patch.object(cross, key, maximum):
                graph = self.graph()
                self.assertTrue(graph["truncated"])
                self.assertEqual(len(graph["edges"]), 1)
        with patch.object(cross, "_MAX_SECONDS", 0):
            self.assertTrue(self.graph()["truncated"])
        with patch.object(cross, "_inventory", side_effect=AssertionError("unexpected scan")):
            self.assertEqual(self.graph(candidate=BASE)["status"], "empty")
            self.assertEqual(self.graph(candidate="def broken(")["status"], "unavailable")
        self.write("broken.py", b"import rate\n\xff")
        self.write("bad.py", "from rate import score\n(")
        graph = self.graph()
        self.assertEqual(len(graph["edges"]), 2)
        self.assertTrue(graph["truncated"])


if __name__ == "__main__":
    unittest.main()
