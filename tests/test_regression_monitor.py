"""Exercise the workspace regression strip without rebuilding Review or Lab."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const log = typeof print === "function" ? print : console.log;
function check(ok,why){ if (!ok) throw new Error(why); }
const calls=[], jumps=[], events={}, timers=new Set();
const setTimeout=fn=>{ timers.add(fn); return fn; }, clearTimeout=fn=>timers.delete(fn);
async function flush(){ for (const fn of [...timers]) { timers.delete(fn); await fn(); } }
const CustomEvent=class {constructor(type,{detail}={}){Object.assign(this,{type,detail});}};
const window={
  addEventListener(type,fn){events[type]=fn;},
  dispatchEvent(event){return events[event.type]?.(event);},
  VibeMapRegressions:{analyze:(r,n)=>({partial:r.architecture.status!=="ok",alerts:[r.binding+n]})},
  VibeMapRegressionView:{summary:(a,_,n,ctx)=>"summary:"+a.alerts[0]+"/"+ctx}
};
const fire=(type,detail)=>window.dispatchEvent(new CustomEvent(type,{detail}));
function slot(){
  return {hidden:true,querySelector(selector){return {addEventListener:(_,fn)=>this.click=fn};}};
}
const review=slot(), lab=slot(), document={
  getElementById:id=>({"review-regressions":review,"lab-regressions":lab}[id]),
  querySelector:()=>null
};
let path="/one", remote="", key="workspace", english=true, limit=4;
const report=(extra={})=>({ok:true,status:"ok",files:[],workspace_path:path,
  binding:"one",architecture:{status:"ok"},...extra});
const reply=data=>({ok:true,json:async()=>data});
let respond=()=>reply(report());
async function fetch(url,options) {calls.push({url,options});return respond(url);}
"""

INIT = """
const monitor=window.VibeRegressionMonitor.create({t:(zh,en)=>english?en:zh,esc:String,icon:()=>"",
  pathNow:()=>path,sessionNow:()=>remote,scope:async()=>key,threshold:()=>limit,open:d=>jumps.push(d)});
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class RegressionMonitorTests(unittest.TestCase):
    def run_case(self, case, watcher=False):
        lab = ""
        if watcher:
            lab = (UI / "lab.js").read_text(encoding="utf-8").replace(
                "  return {\n    init,", "  return { state, pollWatchStatus, rememberAppliedDocument, "
                "undoLastMerge, watchRestoreLocks, watchRevertToStep, init,"
            )
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "monitor.js"
            script.write_text("\n".join([
                SETUP, (UI / "map-regression-monitor.js").read_text(encoding="utf-8"), lab, INIT,
                "(async()=>{", case, 'log("ok");})().catch(e=>log(e+" "+e.stack));'
            ]), encoding="utf-8")
            run = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_activation_language_debounce_and_bound_jump(self):
        self.run_case(r"""
await monitor.activate("review");
check(!review.hidden && lab.hidden && review.innerHTML.includes("one4/HEAD"),"visible in review");
check(calls[0].url==="/api/workspace/project-map/git?scope=workspace&architecture=1","scope");
english=false;
fire("vibedoc:lang-changed");
check(review.innerHTML.includes("已保存工作区") && calls.length===1,"translate without scanning");
const old=review.click;
fire("vibedoc:document-saved");
fire("vibedoc:review-applied");
fire("focus");
old();
check(!jumps.length && timers.size===1 && review.innerHTML.includes("aria-busy"),"invalidated during debounce");
await flush();
check(calls.length===2 && !review.hidden,"single read");
key="repo";limit=6;
await monitor.activate("lab");
check(review.hidden && !lab.hidden && lab.innerHTML.includes("含应用源码"),"lab scope");
lab.click();
check(jumps.length===1 && jumps[0].binding==="one" && jumps[0].path===path &&
  jumps[0].scope==="repo" && jumps[0].threshold===6,"bound jump");
check(calls[2].url.endsWith("scope=repo&architecture=1") &&
  calls.every(c=>!c.options.method && !c.options.body && c.options.cache==="no-store"),"read only");
fire("vibedoc:disk-changed",{workspace:"/other"});
check(!timers.size,"ignore another project's watcher");
fire("focus");
await monitor.activate("raw");
fire("vibedoc:document-saved");
check(!timers.size && lab.hidden && calls.length===3,"no work outside Lab and Review");
""")

    def test_late_reports_and_project_switch(self):
        self.run_case(r"""
let finish;
respond=()=>new Promise(resolve=>finish=resolve);
const pending=monitor.activate("review");
await Promise.resolve();
const first=report();
path="/two";
respond=()=>reply(report({binding:"two"}));
await fire("vibedoc:workspace-changed");
finish(reply(first));
await pending;
check(review.innerHTML.includes("two4"),"previous project ignored");
respond=()=>new Promise(resolve=>finish=resolve);
const stale=monitor.refresh();
await Promise.resolve();
fire("vibedoc:disk-changed",{workspace:path});
finish(reply(report()));
await stale;
check(!review.innerHTML.includes("summary:"),"discard result on disk changes before timer runs");
remote="active";
await fire("vibedoc:workspace-changed");
await flush();
check(calls.length===3 && review.hidden,"SSH bypass");
""")

    def test_incomplete_and_inapplicable_snapshots(self):
        self.run_case(r"""
for(const fields of [{workspace_path:"/old"},{history:{}},{binding:""},{files:null},
                    {status:"incomplete"},{architecture:{status:"partial"}}]){
  respond=()=>reply(report(fields));
  await monitor.activate("lab");
  check(!lab.hidden && !lab.innerHTML.includes("summary:") && lab.innerHTML.includes("Retry"),"no false clear");
}
respond=()=>reply(report());
await lab.click();
check(lab.innerHTML.includes("summary:"),"retry");
for(const status of ["not_repo","no_head","remote","no_git"]){
  respond=()=>reply({ok:true,status});
  await monitor.refresh();
  check(lab.hidden,"not applicable");
}
respond=()=>{throw new Error("offline");};
await monitor.refresh();
check(lab.innerHTML.includes("Retry"),"retry on error");
""")

    def test_watch_signals_file_hashes_and_writes(self):
        self.run_case(r"""
const host={currentFile:"editor.py",workspaceProfile:{path},currentBaseDigest:"saved"};
window.VibeDocHost={getState:()=>host,reloadCurrentDocument:async()=>{}};
const api=window.VibeCollabLab, file=(path,current_hash)=>({path,current_hash});
const watch={active:true,workspace:path,ok:true,session_id:"same",total_steps:80,changed_files_count:2,
  changed_files:[file("a.py","a"),file("b.py","b")]};
api.state.watchPollingTimer=1;
api.state.watch=watch;
await monitor.activate("review");
let next={...watch,changed_files:[...watch.changed_files].reverse()};
respond=url=>reply(url.includes("/watch/status")?next:{ok:true,watch:next});
await api.pollWatchStatus(true);
check(!timers.size,"feed reordering");
next={...watch,changed_files:[file("a.py","new"),file("b.py","b")]};
await api.pollWatchStatus(true);
check(timers.size===1,"capped history with new file contents");
timers.clear();
await api.pollWatchStatus(true);
check(!timers.size,"no rescan on unchanged poll");
api.rememberAppliedDocument(host,{base_digest:"saved"});
check(timers.size===1,"merge");
timers.clear();
await api.undoLastMerge();
check(timers.size===1,"undo");
timers.clear();
await api.watchRestoreLocks("a.py","saved");
check(timers.size===1,"restore");
timers.clear();
await api.watchRevertToStep("a.py",0,"saved");
check(timers.size===1,"revert");
""", watcher=True)
