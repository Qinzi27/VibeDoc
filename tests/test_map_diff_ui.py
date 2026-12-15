"""Check the read-only project proposal panel in JavaScriptCore or Node."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "map-diff.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapDiffPanelTests(unittest.TestCase):
    def render(self, *results, en=False):
        proposal = {"proposal_id": 'p"><script>', "current_revision": 3,
                    "title": "Update <img> & rules", "target_path": "shop/total.py"}
        cases = [{"proposal": proposal, "result": result, "en": en} for result in results]
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "panel.js"
            file.write_text("const window = {};\n" + SCRIPT.read_text(encoding="utf-8")
                            + "\nconst cases = " + json.dumps(cases) + ";\n"
                            "(typeof print === 'function' ? print : console.log)("
                            "JSON.stringify(cases.map(window.VibeMapDiff.render)));", encoding="utf-8")
            run = subprocess.run([ENGINE, str(file)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            return json.loads(run.stdout)

    def test_baseline_candidate_lines_call_direction_and_escaping(self):
        result = {
            "ok": True, "status": "ok", "scanned": 12,
            "functions": [{"name": "total", "status": "modified", "before_line": 8, "after_line": 11},
                          {"name": "fees", "status": "added", "before_line": None, "after_line": 5},
                          {"name": "tax", "status": "removed", "before_line": 3, "after_line": None}],
            "imports": [{"source": "shop/total.py", "target": "discount/<img>.py", "status": "added"}],
            "calls": [{"source": "shop/total.py", "caller": "total", "target": path, "callee": "rate", "status": status}
                      for path, status in (("new/rates.py", "added"), ("old/rates.py", "removed"))],
        }
        html, = self.render(result)
        self.assertIn("候选预览 · r3", html)
        self.assertIn('data-proposal="p&quot;&gt;&lt;script&gt;"', html)
        self.assertIn('data-action="close-diff"', html)
        self.assertEqual(html.count("<button"), 2)
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img>", html)
        self.assertIn("discount/&lt;img&gt;.py", html)
        self.assertIn("L8</span><span>L11", html)
        self.assertIn("—</span><span>L5", html)
        self.assertIn("L3</span><span>—", html)
        calls = html.split("直接调用变更")[1]
        baseline, candidate = calls.split("+ 仅候选")
        for side, path in ((baseline, "old/rates.py"), (candidate, "new/rates.py")):
            self.assertLess(side.index("shop/total.py"), side.index("→"))
            self.assertLess(side.index("→"), side.index("rate"))
            self.assertIn(path, side)
        self.assertIn("未写入文件", html)

    def test_pending_empty_and_unavailable_cannot_show_partial_results(self):
        states = ["stale", "invalid", "incomplete", "unsupported", "error"]
        failed = [dict(ok=False, status=s, functions=[{"name": "unsafe"}]) for s in states]
        waiting, empty, *errors = self.render(
            None, dict(ok=True, status="empty", scanned=1), *failed,
            dict(ok=True, status="ok", truncated=True, functions=[{"name": "unsafe"}]), en=True)
        self.assertIn('aria-busy="true"', waiting)
        self.assertIn("No changes detected", empty)
        self.assertIn("Scanned 1 Python file.", empty)
        self.assertIn("check the baseline", errors[0])
        self.assertIn("incomplete", errors[-1])
        for error in errors:
            self.assertNotIn("unsafe", error)
            self.assertNotIn("No changes detected", error)
            self.assertIn("Review source", error)

    def test_large_graph_limits_each_direction_independently(self):
        edges = [{"source": f"pkg/{i}.py", "target": "shop/total.py", "status": "removed"} for i in range(400)]
        edges.append({"source": "new/import.py", "target": "shop/total.py", "status": "added"})
        html, = self.render(dict(ok=True, status="ok", functions=[], calls=[], imports=edges, scanned=402), en=True)
        self.assertIn("Baseline only · 400", html)
        self.assertIn("Showing the first 120 of 400", html)
        self.assertNotIn("pkg/399.py", html)
        self.assertIn("new/import.py", html)


if __name__ == "__main__":
    unittest.main()
