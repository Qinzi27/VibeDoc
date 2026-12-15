"""Static architecture preflight against one candidate without a Git checkout."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import project_map, review_architecture


class ReviewArchitectureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.files = []

    def write(self, path, data=b""):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        self.files.append(path)
        return file

    def preview(self, path, candidate, base=None, digest=None):
        raw = (self.root / path).read_bytes()
        return review_architecture.preview(
            self.root, self.files, path,
            raw.decode("utf-8-sig") if base is None else base, candidate,
            base_digest=hashlib.sha256(raw).hexdigest() if digest is None else digest,
        )

    def test_one_saved_snapshot_with_python_cycle_and_source_line(self):
        target = "app/view.py"
        self.write(target, b"import lib.utils\n")
        self.write("lib/utils.py")
        self.write("api/client.py", b"from app import view\n")
        self.write("docs/readme.md", b"[view](../app/view.py)\n")
        old = {p: (self.root / p).read_bytes() for p in self.files}
        marker = self.root / "executed"
        candidate = (f"open({str(marker)!r}, 'w')\n# private marker\n"
                     "if True:\n    from api import client\nimport api.client\n")
        with patch.object(project_map, "_read_source", wraps=project_map._read_source) as read, \
                patch.object(review_architecture, "_imports", wraps=review_architecture._imports) as parse:
            result = self.preview(target, candidate)
        self.assertCountEqual([c.args[1].as_posix() for c in read.call_args_list],
                              [target, target, "lib/utils.py", "api/client.py"])
        self.assertEqual(parse.call_count, 4)
        self.assertEqual(result["status"], "ok")
        stable = {"from": "api/client.py", "to": target, "kind": "import"}
        self.assertEqual(result["before"]["edges"], [
            stable, {"from": target, "to": "lib/utils.py", "kind": "import", "line": 1}])
        self.assertEqual(result["after"]["edges"], [
            stable, {"from": target, "to": "api/client.py", "kind": "import", "line": 4}])
        self.assertNotIn("private marker", json.dumps(result))
        self.assertFalse(marker.exists())
        self.assertEqual(old, {p: (self.root / p).read_bytes() for p in self.files})

    def test_js_relative_imports_json_endpoint_skill_boundary_and_multiline_locations(self):
        self.write("src/app/main.tsx", b"require.resolve('./config.json')\r\n")
        self.write("src/feature/SKILL.md")
        self.write("src/feature/api.mts", b"import '../app/main';\n")
        self.write("src/app/config.json", b"\xff")
        self.write("src/app/ambiguous.js")
        self.write("src/app/ambiguous.ts")
        source = ("/* import '../feature/api';\r\n */\r\n"
                  "import {\r\n  things\r\n} from '../feature/api';\r\n"
                  "require('../feature/api');\nimport('./config.json');\nimport './ambiguous';\n")
        result = self.preview("src/app/main.tsx", source)
        self.assertEqual(result["status"], "ok")
        ids = {f["path"]: f["module_id"] for f in result["after"]["files"]}
        self.assertEqual(ids["src/feature/api.mts"], "src/feature")
        self.assertEqual(ids["src/app/main.tsx"], "src")
        self.assertEqual(result["before"]["edges"][0], {
            "from": "src/app/main.tsx", "to": "src/app/config.json", "kind": "import", "line": 1})
        self.assertEqual(result["after"]["edges"], [
            {"from": "src/app/main.tsx", "to": "src/feature/api.mts", "kind": "import", "line": 5},
            {"from": "src/feature/api.mts", "to": "src/app/main.tsx", "kind": "import"}])

    def test_package_initializer_reresolves_untouched_peer(self):
        target = "pkg/__init__.py"
        self.write(target)
        self.write("pkg/child.py")
        self.write("main.py", b"from pkg import child\n")
        result = self.preview(target, "child = 1\n")
        self.assertEqual(result["before"]["edges"][0]["to"], "pkg/child.py")
        self.assertEqual(result["after"]["edges"][0]["to"], target)
        self.assertNotIn("line", result["after"]["edges"][0])

    def test_binding_protects_bom_and_newlines(self):
        target = "pkg/main.py"
        raw = b"\xef\xbb\xbf# bom\r\nimport other\r"
        self.write(target, raw)
        self.write("other.py")
        base = "# bom\nimport other\n"
        report = self.preview(target, "", base)
        self.assertEqual(report["before"]["edges"][0]["line"], 2)
        self.assertEqual(report["after"]["edges"], [])
        self.assertEqual(self.preview(target, "", base, hashlib.sha256(base.encode()).hexdigest()),
                         {"status": "stale"})
        self.assertEqual(self.preview(target, "", "different"), {"status": "stale"})

    def test_concurrent_target_or_peer_edit_discards_both_sides(self):
        files = [self.write("app.py"), self.write("lib.py")]
        original = review_architecture._compare
        for f in files:
            def race(*args, **kwargs):
                result = original(*args, **kwargs)
                f.write_bytes(b"# edit while scanning\n")
                return result

            with self.subTest(path=f), patch.object(review_architecture, "_compare", side_effect=race):
                self.assertEqual(self.preview("app.py", "import lib"), {"status": "stale"})

    def test_budget_exhaustion_or_invalid_source_has_no_edges(self):
        self.write("main.py")
        self.write("lib.py")
        self.assertEqual(self.preview("main.py", "def invalid("), {"status": "partial"})
        for name, value in (("_MAX_ENTRIES", 1), ("_MAX_FILES", 1), ("_MAX_BYTES", 2),
                            ("_MAX_SOURCE_CHARS", 8), ("_MAX_EDGES", 0), ("_MAX_SECONDS", 0)):
            with self.subTest(name=name), patch.object(project_map, name, value):
                self.assertEqual(self.preview("main.py", "import lib"), {"status": "incomplete"})
        self.write("incomplete.py", b"def unfinished(")
        self.assertEqual(self.preview("main.py", "import lib"), {"status": "partial"})

    def test_inventory_rejects_unsupported_outside_hidden_and_linked_paths(self):
        self.write("readme.md")
        self.assertEqual(self.preview("readme.md", ""), {"status": "unsupported"})
        for path in ("missing.py", "vendor/lib.py", "../bad.py", "/bad.py", "dir/./lib.py", r"dir\lib.py"):
            with self.subTest(path=path):
                report = review_architecture.preview(self.root, [path], path, "", "", base_digest="")
                self.assertEqual(report, {"status": "incomplete"})
        file = self.write("lib.py")
        try:
            (self.root / "redirect.py").symlink_to(file)
        except OSError:
            self.skipTest("requires symlinks")
        self.files.append("redirect.py")
        self.assertEqual(self.preview("lib.py", ""), {"status": "incomplete"})

    def test_in_memory_fixture_reads_nothing_and_never_mutates_sources(self):
        data = {"src/a.py": b"import db.b", "db/b.py": b""}
        original = dict(data)
        with patch.object(project_map, "_read_source", side_effect=AssertionError("unexpected read")):
            report = review_architecture._compare(data, "db/b.py", b"import src.a")
        self.assertEqual(len(report["before"]["edges"]), 1)
        self.assertEqual(len(report["after"]["edges"]), 2)
        self.assertEqual(data, original)


if __name__ == "__main__":
    unittest.main()
