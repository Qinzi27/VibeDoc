"""Exercise side-by-side review with production diffs, JS rendering and click handlers."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.collab import _build_annotated_diff
from core.content_adapters import extract_json_change_groups

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
RUNTIME = str(JSC) if JSC.is_file() else shutil.which("node")
HARNESS = r"""
const api = window.VibeReviewCompare;
const html = git ? api.render(detail, english, {git: true, commits}) : api.render(detail, english);
const id = /data-pair-id="(\d+)"/.exec(html);
const handle = { focus() {}, scrollIntoView() {} };
const panel = {
  innerHTML: html, dataset: { pairId: id?.[1] },
  addEventListener(name, listener) { this[name] = listener; },
  querySelector() { return handle; }
};
const root = {
  querySelector(selector) {
    if (selector === ".pm-git-functions summary") return {
      focus() {status.push("summary");}, scrollIntoView() {status.push("visible");}
    };
    return id ? panel : null;
  }
};
api.bind(root);
let status = [];
const origin = {
  isConnected:true, getClientRects(){ return [{}]; },
  focus(){status.push("focused");}, scrollIntoView(){status.push("visible");}
};
for (const op of actions) {
  if (Array.isArray(op)) {
    status.push(api.focusLine(root, op[0], op[1], op[2] ? origin : undefined));
  } else if (op === "collapse") {
    origin.getClientRects = () => [];
  } else if (op === "preview") {
    const markup = api.render(detail, english, {preview: true});
    const preview = {innerHTML: markup, dataset: {pairId: /data-pair-id="(\d+)"/.exec(markup)[1]},
      addEventListener: panel.addEventListener, querySelector: panel.querySelector};
    api.bind({querySelector(){return preview;}});
    preview.click({target:{closest(){return {dataset:{pairAction:"next"}};}}});
    status.push(preview.innerHTML);
  } else {
    panel.click({target: {closest() {return {dataset: {pairAction: op}};}}});
  }
}
(typeof print === 'function' ? print : console.log)(JSON.stringify({html: panel.innerHTML, status}));
"""


@unittest.skipUnless(RUNTIME, "Needs JavaScriptCore or Node")
class SideBySideTests(unittest.TestCase):
    def view(self, before, after, actions=(), english=False, payload=None, locks=(), git=False, commits=None):
        if payload is None:
            diff, stats = _build_annotated_diff(before, after, "example.py", list(locks))
            payload = {"diff_lines": diff, "diff_stats": stats}
        detail = {"base_text": before, "candidate_text": after, "revision": {"diff_payload": payload}}
        setup = "const window={}, detail=%s, actions=%s, english=%s, git=%s, commits=%s;" % (
            json.dumps(detail), json.dumps(actions), json.dumps(english), json.dumps(git), json.dumps(commits)
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "compare.js"
            js = (UI / "review-compare.js").read_text(encoding="utf-8")
            path.write_text("\n".join([setup, js, HARNESS]), encoding="utf-8")
            proc = subprocess.run([RUNTIME, str(path)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr[:500] or proc.stdout[:500])
            return json.loads(proc.stdout)

    def test_align_unequal_replacements_and_escape_user_text(self):
        before = "first\nold\nlast\n"
        after = "first\nnew\n<script>alert('x')</script>\nlast\n"
        html = self.view(before, after, locks=[(2, 2)])["html"]
        self.assertIn("原始基线", html)
        self.assertIn("提案候选稿", html)
        self.assertIn("LOCK", html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("rv-pair-empty", html)
        self.assertEqual(re.findall(r'data-(?:before|after)="(\d+)"', html), ["1", "1", "2", "2", "3", "3", "4"])

    def test_insert_delete_and_final_newline(self):
        for a, b, sign in [("", "a\nb\n", "+2"), ("a\nb\n", "", "−2"), ("a\n", "a", "+1")]:
            with self.subTest(sign=sign):
                html = self.view(a, b, english=True)["html"]
                self.assertIn(f"<b>{sign}</b>", html)
                self.assertEqual("No final newline" in html, sign == "+1")
        self.assertIn("Identical text", self.view("x", "x", english=True)["html"])

    def test_json_numeric_highlights_are_bound_to_original_text(self):
        a = '{\n  "threshold": 10,\n  "id": 9007199254740993\n}\n'
        b = a.replace("10,", "12,")
        _, payload = extract_json_change_groups(a, b, "config.json")
        html = self.view(a, b, english=True, payload=payload)["html"]
        self.assertIn("1<mark>0</mark>", html)
        self.assertIn("1<mark>2</mark>", html)
        self.assertEqual(html.count("9007199254740993"), 2)

    def test_navigation_and_focus_hidden_unchanged_lines(self):
        a = "".join(f"line {n}\n" for n in range(1, 122))
        b = a.replace("line 3\n", "new\nextra\n").replace("line 119\n", "changed\n")
        html = self.view(a, b, ["next"], english=True)["html"]
        self.assertIn("Change 2 of 2", html)
        self.assertIn('is-target" data-after="120"', html)
        self.assertNotIn("line 81", html)
        self.assertIn('is-target" data-after="3"', self.view(a, b, ["next", "prev"])["html"])
        result = self.view(a, b, [["after", 82], ["wrong", 2], ["before", 0], ["after", 123]])
        self.assertEqual(result["status"], [True, False, False, False])
        self.assertIn('is-target" data-after="82"', result["html"])
        self.assertIn("line 81", result["html"])
        self.assertIn('data-before="81"', result["html"])

    def test_graph_round_trip_restores_selected_node(self):
        source = "def price(): return 1\n"
        changed = source.replace("1", "2")
        result = self.view(source, changed, [["after", 1, True], "graph"], english=True)
        self.assertEqual(result["status"], [True, "focused", "visible"])
        self.assertIn("Back to graph", result["html"])
        self.assertNotIn("Back to graph", self.view(source, changed, english=True)["html"])

    def test_git_saved_worktree_labels_and_return_from_either_side(self):
        source = "".join(f"line {n}\n" for n in range(1, 82))
        result = self.view(source, "", [["before", 77, True], "graph"], git=True)
        self.assertEqual(result["status"], [True, "focused", "visible"])
        self.assertIn("最近提交 · HEAD", result["html"])
        self.assertIn("工作区 · 已保存", result["html"])
        self.assertIn("返回函数列表", result["html"])
        self.assertNotIn("提案候选稿", result["html"])
        self.assertIn('is-target" data-before="77"', result["html"])
        result = self.view("", "<script>\n", [["after", 1, True], "collapse", "graph"],
                           english=True, git=True)
        self.assertEqual(result["status"], [True, "summary", "visible"])
        self.assertIn("Last commit · HEAD", result["html"])
        self.assertIn("Working tree · Saved", result["html"])
        self.assertIn("Back to functions", result["html"])
        self.assertIn("&lt;script&gt;", result["html"])
        self.assertNotIn("<script>", result["html"])

    def test_commit_labels_survive_highlights_paging_and_return(self):
        for en, prefix in ((True, "Commit"), (False, "提交")):
            with self.subTest(english=en):
                source = "".join(f"row {i} old\n" for i in range(90))
                result = self.view(source, source.replace("old", "new"),
                                   ["more", ["after", 77, True], "graph"], git=True, english=en,
                                   commits=["aaaaaaaa", "bbbbbbbb"])
                html = result["html"]
                self.assertIn(prefix + " · aaaaaaaa<b>−90</b>", html)
                self.assertIn(prefix + " · bbbbbbbb<b>+90</b>", html)
                self.assertIn("<mark>new</mark>", html)
                self.assertIn('is-target" data-after="77"', html)
                self.assertNotIn("HEAD", html)
                self.assertNotIn("工作区", html)
                self.assertNotIn("working tree", html)
                self.assertEqual(result["status"], [True, "focused", "visible"])

    def test_git_warnings_do_not_offer_proposal_navigation(self):
        for result in (self.view("a", "b", payload={}, english=True, git=True),
                       self.view("", "x" * 900, english=True, git=True)):
            self.assertNotIn("unified diff", result["html"])
            self.assertNotIn("Candidate", result["html"])
            self.assertNotIn("Back to functions", result["html"])

    def test_git_selection_preview_and_original_keep_independent_navigation(self):
        for en, left, right in ((False, "当前工作区 · 已保存", "待审查结果"),
                                (True, "Saved working tree", "Proposed result")):
            with self.subTest(english=en):
                result = self.view("one\nsame\nthree\n", "new\nsame\nother\n",
                                   ["preview", ["before", 1]], english=en, git=True)
                preview, jumped = result["status"]
                self.assertTrue(jumped)
                self.assertIn("HEAD", result["html"])
                self.assertIn('is-target" data-before="1"', result["html"])
                self.assertNotIn("HEAD", preview)
                self.assertIn(left + "<b>−2</b>", preview)
                self.assertIn(right + "<b>+2</b>", preview)
                self.assertLess(preview.index(left), preview.index(right))
                self.assertIn('is-target" data-after="3"', preview)

    def test_bounded_pages_long_lines_and_inconsistent_diffs(self):
        a = "a" * 12000 + "x\n"
        b = "a" * 12000 + "y\n"
        html = self.view(a, b, english=True)["html"]
        self.assertLess(len(html), 8000)
        self.assertIn("Long lines", html)
        self.assertIn("<mark>y</mark>", html)
        lines = "".join(f"line {i}\n" for i in range(300))
        second = self.view("", lines, ["more"])["html"]
        self.assertEqual(second.count("data-after="), 64)
        self.assertIn('data-after="65"', second)
        self.assertNotIn('data-after="1"', second)
        for a, b in [("x", "y"), ("", "\n" * 50001)]:
            result = self.view(a, b, [["before", 1]], payload={}, english=True)
            self.assertIn("unified diff", result["html"])
            self.assertEqual(result["status"], [False])


if __name__ == "__main__":
    unittest.main()
