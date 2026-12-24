"""Exercise the branch and blame read paths against disposable repositories."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from core import git_history_view as view
from core.review_service import ReviewError
from tests import test_git_snapshot as snapshots


@unittest.skipUnless(shutil.which("git"), "Git not installed")
class HistoryViewTests(unittest.TestCase):
    def setUp(self):
        repo = snapshots.GitSnapshotTests()
        self.addCleanup(repo.doCleanups)
        repo.setUp()
        self.root, self.git, self.write = repo.root, repo.git, repo.write

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-qm", subject)
        return self.git("rev-parse", "HEAD").decode().strip()

    def check_error(self, code, fn, query):
        with self.assertRaises(ReviewError) as caught:
            fn(self.root, query)
        self.assertEqual(caught.exception.code, code)

    def test_graph_distinguishes_unmerged_branches_and_merge_parents(self):
        self.write("file.md", b"base")
        base = self.commit("first")
        self.write("file.md", b"current")
        main = self.commit("second")
        topic = self.git("commit-tree", base + "^{tree}", "-p", base, "-m", "topic").decode().strip()
        merge = self.git("commit-tree", main + "^{tree}", "-p", main, "-p", topic,
                         "-m", "two parents").decode().strip()
        self.git("update-ref", "HEAD", merge, main)
        unmerged = self.git("commit-tree", main + "^{tree}", "-p", topic,
                            "-m", "other").decode().strip()
        self.git("update-ref", "refs/heads/other", unmerged)
        self.git("update-ref", "refs/remotes/origin/extra", topic)
        data = view.graph(self.root, {})
        rows = {c["id"]: c for c in data["commits"]}
        self.assertEqual(rows[merge]["parents"], [main, topic])
        self.assertTrue(rows[topic]["comparable"])
        self.assertFalse(rows[unmerged]["comparable"])
        self.assertEqual([b["id"] for b in data["branches"] if b["current"]], [merge])
        self.assertIn("refs/remotes/origin/extra", [b["ref"] for b in data["branches"]])
        one = view.graph(self.root, {"branch": "HEAD", "limit": "1"})
        self.assertTrue(one["more"])
        self.assertEqual(one["commits"], [rows[merge]])
        other = view.graph(self.root, {"branch": "refs/heads/other"})
        self.assertEqual([c["id"] for c in other["commits"]], [unmerged, topic, base])
        self.assertFalse(other["more"])
        self.check_error("stale", view.graph, {"head": main})
        self.check_error("invalid_branch", view.graph, {"branch": "--all"})
        self.check_error("invalid_page", view.graph, {"limit": "-1"})

    def test_blame_reads_committed_text_in_subfolder_without_workspace_or_index_edits(self):
        self.write("outside.md", b"other")
        name = "- 猫 [2].py"
        path = "sub/" + name
        self.write(path, b"hello\r\nworld\n")
        a = self.commit("first\n\nprivate note")
        self.write(path, b"hello\r\nchanged\n")
        b = self.commit("new")
        self.write(path, b"staged")
        self.git("add", "--", path)
        self.write(path, b"saved")
        status = self.git("status", "--porcelain")
        folder = self.root / "sub"
        self.assertEqual(view.blame(folder, {})["files"], [name])
        with patch.dict(os.environ, {"GIT_DIR": str(self.root / "fake")}):
            data = view.blame(folder, {"path": name, "head": b})
        self.assertFalse(data["matches_saved"])
        self.assertIsNone(data["saved_digest"])
        self.assertEqual([r["text"] for r in data["lines"]], ["hello", "changed"])
        self.assertEqual([r["id"] for r in data["lines"]], [a, b])
        self.assertEqual([r["number"] for r in data["lines"]], [1, 2])
        self.assertNotIn("test@example.invalid", json.dumps(data))
        self.assertNotIn("private note", json.dumps(data))
        self.assertEqual(status, self.git("status", "--porcelain"))
        self.assertEqual((self.root / path).read_bytes(), b"saved")
        self.check_error("stale", view.blame, {"head": a, "path": path})

    def test_blame_empty_multibyte_and_paging(self):
        self.write("empty.md")
        self.write("file.txt", ("a\u2028b\n\n" + "猫" * 1100 + "\nlast").encode())
        self.commit("base")
        self.assertEqual(view.blame(self.root, {"path": "empty.md"})["lines"], [])
        with patch.object(view, "_PAGE", 2):
            first = view.blame(self.root, {"path": "file.txt"})
            second = view.blame(self.root, {"path": "file.txt", "start": "3"})
        self.assertTrue(first["matches_saved"])
        self.assertEqual(first["saved_digest"], hashlib.sha256((self.root / "file.txt").read_bytes()).hexdigest())
        self.assertEqual(first["total"], 4)
        self.assertEqual([r["text"] for r in first["lines"]], ["a\u2028b", ""])
        self.assertTrue(second["lines"][0]["truncated"])
        self.assertEqual(second["lines"][1]["text"], "last")
        self.check_error("invalid_page", view.blame, {"path": "file.txt", "start": "5"})

    def test_blame_rejects_pathspecs_links_binary_and_hidden(self):
        self.write("safe.py", b"safe")
        self.write("binary.py", b"oops\0here")
        self.write(".secrets.py", b"hidden")
        self.write("node_modules/private.js", b"hidden")
        if os.name != "nt":
            (self.root / "link.py").symlink_to("safe.py")
        self.commit("inputs")
        self.assertEqual(view.blame(self.root, {})["files"], ["binary.py", "safe.py"])
        for name in ("../safe.py", "link.py", ".secrets.py", "node_modules/private.js",
                     "*.py", ":/safe.py", ".git/config", "safe.py\0", "--help", None):
            with self.subTest(name=name):
                self.check_error("unknown_file", view.blame, {"path": name})
        self.check_error("binary_file", view.blame, {"path": "binary.py"})

    def test_http_workspace_guard_and_head_pin(self):
        from tests import test_git_changes_api

        project = test_git_changes_api.GitChangesApiTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        head = project.baseline()
        route = "/api/workspace/git/"
        params = urlencode({"workspace": str(project.ws)})
        graph = project.get(route + "graph?" + params)
        self.assertEqual(graph["commits"][0]["id"], head)
        path = test_git_changes_api.PRICE
        request = route + "blame?" + params + "&path=" + path
        self.assertEqual(project.get(request + "&head=" + head)["lines"][0]["id"], head)
        self.assertEqual(project.get(request + "&head=old", status=409)["error_code"], "stale")
        self.assertEqual(project.get(request + "&path=other", status=400)["error_code"], "invalid_params")
        self.assertEqual(project.get(route + "graph?workspace=/other", status=409)["error_code"],
                         "workspace_changed")
        with patch.object(project.app, "REMOTE_AGENT_MODE", True):
            self.assertEqual(project.get(request, status=403)["error_code"], "git_local_only")

    def test_no_git_and_empty_head(self):
        self.check_error("no_head", view.graph, {})
        with patch("core.git_snapshot.shutil.which", return_value=None):
            self.check_error("no_git", view.blame, {})


JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")
SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "git-history-view.js"


@unittest.skipUnless(ENGINE, "Node or JavaScriptCore required")
class HistoryScriptTests(unittest.TestCase):
    def test_lanes_selection_and_line_actions(self):
        harness = r"""
const window = {};
function check(test, message) { if (!test) throw Error(message); }
const parts = {}, panel = {
  querySelector(k) {
    if (!parts[k]) parts[k] = {querySelectorAll() { return []; }};
    return parts[k];
  },
  addEventListener(k, f) { this[k] = f; }
};
const host = {querySelector() { return panel; }};
const commit = (id, parents) => ({id, parents, author:"<me>", date:"2026-12-01T00:00:00",
                                   subject:"<script>", comparable:true});
const commits = [commit("merge",["a","b"]),commit("a",["base"]),commit("b",["base"]),commit("base",[])];
const calls = [], path = "猫 &.md";
const ctx = {mode:"graph",file:path,t:(a,b)=>b,esc:s=>s.replace(/</g,"&lt;"),signal:{aborted:false},
  get:async url => {
    calls.push(url);
    if(url.startsWith("/graph?")) return {head:"merge",branches:[],commits};
    if(url==="/blame") return {head:"merge",files:[path]};
    return {head:"merge",path,commits,start:1,total:2,page_size:150,matches_saved:true,saved_digest:"digest",
      lines:[{number:1,id:"a",text:"<i>"},{number:2,id:"merge",text:"hello"}]};
  },
  openFile:(path,n,digest)=>calls.push(path+n+digest),compare:(a,b,head)=>calls.push(a+".."+b+"@"+head)};
const click=(dataset)=>panel.click({target:{closest:()=>({dataset})}});
"""
        case = r"""
(async()=>{
  const {mount,layout}=window.VDGitHistory;
  const {rows}=layout(commits);
  check(rows[0].edges.length===2 && rows[2].at===1 && rows[2].edges.some(e=>e.fork && e.to===0),
        "merge, concurrent lanes and convergence");
  await mount(host,ctx);
  const body=parts[".vgh-body"], info=parts[".vgh-info"];
  check(body.innerHTML.includes("<svg") && !body.innerHTML.includes("<script>"),"graph and escaping");
  click({vgh:"parent-1"});
  check(calls.pop()==="b..merge@merge","second parent");
  commits[1].comparable=false;
  click({vghRow:"1"});
  check(!info.innerHTML.includes("parent-"),"unmerged branch has no compare button");
  await mount(host,{...ctx,mode:"blame"});
  check(calls.pop().includes("path="+encodeURIComponent(path)) && body.innerHTML.includes("&lt;i>"),"safe blame file");
  click({vghRow:"1"});click({vgh:"open"});
  check(calls.pop()===path+2+"digest","selected line");
  ctx.signal.aborted=true;
  click({vgh:"open"});
  check(calls.pop()==="/blame","stale view does not open files");
  (typeof print === "function" ? print : console.log)("passed");
})().catch(err=>(typeof print === "function" ? print : console.log)(String(err)));
"""
        with tempfile.TemporaryDirectory() as folder:
            js = Path(folder) / "history.js"
            source = SCRIPT.read_text(encoding="utf-8").replace("return {mount};", "return {mount,layout};")
            js.write_text(harness + source + case, encoding="utf-8")
            self.assertEqual(subprocess.check_output([ENGINE, str(js)], text=True).strip(), "passed")
