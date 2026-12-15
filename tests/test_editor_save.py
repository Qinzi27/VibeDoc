"""Run the actual editor, menu and Lab handlers against a small in-memory DOM."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")

DOM = r"""
const log = typeof print === "function" ? print : console.log;
const elements = new Map(), requests = [];
function el(id) {
  if (!elements.has(id)) {
    const events = {}, classes = new Set();
    elements.set(id, {
      value:"", style:{}, dataset:{}, scrollHeight:100,
      classList:{add:k=>classes.add(k),remove:k=>classes.delete(k),contains:k=>classes.has(k),
                 toggle:(k,on)=>on?classes.add(k):classes.delete(k)},
      addEventListener(k,f){ (events[k] ||= []).push(f); },
      fire(k,event={}){ for(const f of events[k] || []) f({target:this,preventDefault(){},...event}); },
      click(){ if(!this.disabled) this.fire("click"); },
      input(text){ this.value=text; this.fire("input"); },
      focus(){}, scrollIntoView(){}, setAttribute(){}, getAttribute(){return null;},
      querySelectorAll(){return [];}, querySelector:el, closest:el,
    });
  }
  return elements.get(id);
}
const window=el("window"), document=el("document"), navigator={platform:"MacIntel"};
document.getElementById=id=>["file-list","lab-stage-root","flowchart-stage-container"].includes(id)?null:el(id);
document.body=el("body");
const localStorage={getItem(){return null;},setItem(){}};
const CustomEvent=class {}, requestAnimationFrame=()=>{};
Object.assign(window, {
  setTimeout(){}, clearTimeout(){}, dispatchEvent(){}, confirm:()=>false, innerHeight:800,
  VibeRendererRegistry:{escapeHtml:String,renderSegment:()=>"",renderFlowchart:()=>""},
  VibeI18n:{t:key=>key,getLang:()=>"en"}
});
const reply = (data,status=200)=>({ok:status===200,status,json:async()=>data});
const snapshot = (value,version)=>({
  ok:true, raw_text:value+"\r\n", base_digest:version,
  parsed:{segments:[{id:"one",start_line:1,end_line:1,kind:"text",raw_text:value}]}
});
let disk=snapshot("a","v1");
async function fetch(path,options) {
  if(path.startsWith("/api/document?")) return reply(disk);
  if(path==="/api/workspace/graph") return reply({});
  const change=JSON.parse(options.body);
  if(path==="/api/lab/review") return reply({ok:true,passed:true,verdict:"PASS",diff_stats:{has_changes:true,added:1,removed:1},violations:[]});
  requests.push({path,...change});
  if (change.expected_base_digest!==disk.base_digest) return reply({error:"document_conflict"},409);
  disk=snapshot((change.new_raw_text??change.content).trimEnd(),"v"+(requests.length+1));
  return reply(disk);
}
async function drain(){ for(let i=0;i<30;i++) await Promise.resolve(); }
function check(ok,why) { if (!ok) throw new Error(why); }
"""

SCENARIO = r"""
(async function() {
  const host=window.VibeDocHost, save=el("btn-save-current"), status=el("status-save-text");
  const shortcut=mod=>window.fire("keydown",{key:"s",[mod]:true});
  await host.openFile("demo.py");
  check(!host.hasUnsavedDraft() && save.disabled && el("raw-textarea").value==="a\n","clean CRLF");
  host.openBlockEditorById("one","inline");
  await drain();
  el(".inline-editor-textarea").input("b");
  check(!save.disabled && status.textContent==="status_unsaved","inline input");
  shortcut("ctrlKey");
  shortcut("metaKey");
  check(save.disabled && status.textContent==="inline_saving","pending save");
  await drain();
  check(requests.length===1 && disk.raw_text==="b\r\n" && host.getState().currentBaseDigest==="v2","save once");
  check(!host.hasUnsavedDraft() && status.textContent==="status_saved","clean after block");
  const raw=el("raw-textarea");
  raw.input("c\n");
  save.click();
  window.VibeMenuBar.execAction("file:save");
  await drain();
  check(requests.length===2 && requests[1].expected_content==="b\n" && disk.base_digest==="v3","block then raw");
  host.openBlockEditorById("one","modal");
  await drain();
  el("modal-raw-editor").input("d");
  check(status.textContent==="status_unsaved" && !el("topbar-dirty-dot").classList.contains("hidden"),"modal dirty");
  window.VibeMenuBar.execAction("file:save");
  await drain();
  check(requests.length===3 && disk.raw_text==="d\r\n" && save.disabled,"modal save");
  const lab=window.VibeCollabLab;
  disk=snapshot("e","lab");
  lab.rememberAppliedDocument(host.getState(),disk);
  check(host.getState().currentBaseDigest==="lab" && !host.hasUnsavedDraft(),"Lab refresh");
  disk=snapshot("external","changed");
  await lab.undoLastMerge();
  check(requests[3].expected_base_digest==="lab" && disk.base_digest==="changed","refuse stale undo");
  raw.input("draft");
  shortcut("metaKey");
  await drain();
  check(raw.value==="draft" && host.hasUnsavedDraft() && status.textContent==="status_conflict","keep draft");
  await host.openFile("other.py");
  check(host.getState().currentFile==="demo.py" && raw.value==="draft","cancel navigation");
  log("ok");
})().catch(e=>log(String(e)+" "+e.stack));
"""


class EditorSaveTests(unittest.TestCase):
    def test_save_commands_draft_and_snapshot_consistency(self):
        self.run_ui(SCENARIO)

    def test_review_is_bound_to_the_reviewed_file_version_and_candidate(self):
        self.run_ui(r"""
(async function() {
  const host = window.VibeDocHost, lab = window.VibeCollabLab;
  await host.openFile("demo.py");
  lab.state.candidateText = "proposed";
  for(const change of ["candidate", "file", "version"]) {
    await lab.runReview(false);
    check(lab.matchesReview(lab.state.review.inputSnapshot), "fresh review");
    if(change==="candidate") lab.state.candidateText = "different";
    if(change==="file") await host.openFile("elsewhere.py");
    if(change==="version") {
      disk = snapshot("external","v2");
      await host.reloadCurrentDocument();
    }
    await lab.applyApprovedProposal();
    check(!lab.state.review && !requests.length, "blocked stale "+change);
  }
  log("ok");
})().catch(e=>log(String(e)+" "+e.stack));
""")

    def run_ui(self, scenario):
        runtime = str(JSC) if JSC.is_file() else shutil.which("node")
        if not runtime:
            self.skipTest("Requires JavaScriptCore or Node")
        self.assertIn('id="btn-save-current"', (UI / "index.html").read_text(encoding="utf-8"))
        menu = (UI / "settings-menu.js").read_text(encoding="utf-8")
        lab = (UI / "lab.js").read_text(encoding="utf-8").replace(
            "  return {\n    init,", "  return { rememberAppliedDocument, undoLastMerge, state, runReview, applyApprovedProposal, matchesReview, init,"
        )
        # Skip the project picker and open a fixture via the public document API.
        editor = (UI / "main.js").read_text(encoding="utf-8").split("  // 启动初始化")[0]
        editor += '  workspaceProfile = {path:"test"};\n})();'
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "editor-test.js"
            script.write_text("\n".join([DOM, menu, lab, editor, scenario]), encoding="utf-8")
            result = subprocess.run([runtime, str(script)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), "ok", result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
