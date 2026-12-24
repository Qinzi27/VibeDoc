"""Exercise Git's explicit preview/confirm transition without issuing Git commands."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "git-operations.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

HARNESS = r"""
const log = typeof print === "function" ? print : console.log;
const window = {};
const check = (test, reason) => { if (!test) throw Error(reason); };
let controls, area, box, preview, picks = {}, requests = [], changed = [];
const find = sel => controls[sel.split('"')[1]];
const host = {
  isConnected:true, querySelector:() => box,
  set innerHTML(value) {
    if (box) box.isConnected = false;
    this.html = value;
    controls = {};
    area = {value:""};
    const buttons = html => {
      for (const m of html.matchAll(/data-go="(\w+)"([^>]*)>/g)) {
        controls[m[1]] = {disabled:m[2].includes("disabled"),focus(){}};
      }
    };
    buttons(value);
    preview = {set innerHTML(html){ this.html = html; buttons(html); }};
    box = {
      isConnected:true,
      querySelector(sel) {
        return sel === "textarea" ? area : sel === ".vgo-feedback" ? preview : find(sel);
      },
      querySelectorAll(sel) {
        if (sel.endsWith(":checked")) {
          return value.includes(sel.split("]")[0].slice(1)) ? picks[sel.split('"')[1]] || [] : [];
        }
        return Object.values(controls);
      }
    };
  }
};
const file = {path:'<x>.md', index:"M", worktree:"M", safe:true};
const state = {head:"abcd", branch:"main", upstream:"origin/main", ahead:1, behind:0, sync:true,
  files:[file], blocked:false, binding:"r1"};
let next = {...state, files:[], binding:"r2"};
const ctx = {
  t:(_,en) => en, esc:v=>String(v).replaceAll("<","&lt;"), icon:()=>"", signal:{aborted:false},
  get:async path=>{check(path==="/status","read local status"); return state;},
  post:async (path,payload)=>{requests.push({path,payload}); return next;},
  onChanged:id=>changed.push(id)
};
"""

TEST = r"""
await window.VDGitOperations.mount(host,ctx);
check(!host.html.includes("<x>") && host.html.includes("&lt;x>"), "escape filenames");
check(controls.stage.disabled && controls.pull.disabled && controls.commit.disabled, "defaults");
picks.stage = [{value:"0"}]; box.onchange();
controls.stage.onclick();
check(requests.length === 0 && preview.html.includes("&lt;x>"), "preview only");
controls.cancel.onclick();
check(!requests.length && !controls.stage.disabled, "cancel");
controls.stage.onclick();
const submit = controls.confirm.onclick;
await Promise.all([submit(),submit()]);
check(requests.length === 1 && requests[0].path === "/action", "submit once");
const p = requests[0].payload;
check(p.confirmed && p.binding === "r1" && p.paths.length === 1 && p.paths[0] === file.path, "snapshot and paths");
check(changed.join(",") === "stage" && !controls.pull.disabled, "fresh state");
window.VibeDocHost = {hasUnsavedDraft:()=>true};
controls.pull.onclick();
await controls.confirm.onclick();
check(requests.length === 1 && host.html.includes("draft"), "pull guard");
controls.push.onclick();
ctx.signal.aborted = true;
await controls.confirm.onclick();
check(requests.length === 1, "unmounted");
ctx.signal.aborted = false;
await window.VDGitOperations.mount(host,ctx);
area.value = "  <script>  "; area.oninput();
controls.commit.onclick();
check(preview.html.includes("&lt;script>") && !preview.html.includes("<script>"), "commit preview");
await controls.confirm.onclick();
check(requests[1].payload.message === "<script>" && !requests[1].payload.paths, "only staged content");
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class GitOperationsUiTests(unittest.TestCase):
    def test_confirmation_drafts_escaping_and_abort(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "operations.js"
            path.write_text("\n".join([
                HARNESS, SCRIPT.read_text(encoding="utf-8"), "(async()=>{", TEST,
                'log("ok");})().catch(e=>log(String(e)+" "+e.stack));',
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(path)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
            self.assertEqual(result.stdout.strip(), "ok")
