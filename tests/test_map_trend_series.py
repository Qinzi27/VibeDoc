"""Run the optional history sampler against production static health analysis."""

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
const check = (ok,why)=>{if(!ok) throw new Error(why);};
const path = "/project";
const commits = Array.from({length:40},(_,i)=>({
  id:(i+1).toString(16).padStart(40,"0"),date:"2026-12-15",subject:"Commit "+i
}));
const ids = commits.map(c=>c.id);
function side(id) {
  const i = ids.indexOf(id), n = i%5;
  const files = Array.from({length:n+1},(_,i)=>({
    path:"m"+i+"/file.py",module_id:"m"+i,module_label:"m"+i,functions:0
  }));
  const link = (a,b)=>({from:files[a].path,to:files[b].path,kind:"import"});
  const edges = files.slice(1).map((_,i)=>link(0,i+1));
  if(n && i%2) edges.push(link(1,0));
  return {files,edges};
}
const pair = (a,b)=>({status:"ok",ok:true,workspace_path:path,head:b,binding:"f".repeat(64),files:[],
  history:{before:a,after:b},architecture:{status:"ok",before:side(a),after:side(b)}});
const requests = [];
let reply = pair, current = true;
async function read(url) {
  const match = url.match(/^\/api\/workspace\/project-map\/git\?scope=(repo|workspace)&architecture=1&before=([a-f0-9]{40})&after=([a-f0-9]{40})$/);
  check(match,"invalid URL");
  const [,scope,a,b] = match;
  requests.push([scope,ids.indexOf(a),ids.indexOf(b)]);
  return reply(a,b);
}
const create = (a,b,extra={})=>window.VibeTrendSeries.create({
  commits,report:pair(ids[a],ids[b]),scope:"repo",read,valid:()=>current,...extra
});
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapTrendSeriesTests(unittest.TestCase):
    def run_case(self, script):
        js = ["const window={};"]
        js.extend((UI / name).read_text(encoding="utf-8") for name in (
            "map-health.js", "map-health-trend.js", "map-trend-series.js"))
        js.extend((SETUP, "(async()=>{", script,
                   'log("ok");})().catch(e=>log(String(e)+" "+e.stack));'))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "series.js"
            path.write_text("\n".join(js), encoding="utf-8")
            result = subprocess.run([ENGINE, str(path)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), "ok", result.stdout + result.stderr)

    def test_opt_in_pairing_and_local_threshold_changes(self):
        self.run_case(r"""
const report = pair(ids[6],ids[0]), saved = JSON.stringify(report);
const s = create(6,0,{report,scope:"workspace"});
check(s.total===7 && !s.loaded && !s.loading && !requests.length,"opt-in only");
check(s.points().map(p=>p.counts?.imports).join()==="1,,,,,,0","endpoints only");
const first=s.load(), second=s.load();
check(first===second && s.loading && requests.length===1,"coalesce and serialize");
check(await first && !s.loading && s.loaded,"completed");
check(JSON.stringify(requests)===JSON.stringify([["workspace",5,4],["workspace",3,2],["workspace",1,0]]),"odd tail");
check(s.points().map(p=>p.counts.imports).join()==="1,0,4,4,2,2,0","measured imports");
check(s.points().map(p=>p.counts.cycles).join()==="0,0,0,1,0,1,0","file cycles");
check(s.points().map(p=>p.counts.moduleCycles).join()==="0,0,0,1,0,1,0","module cycles");
check(s.points().map(p=>p.counts.coupling).join()==="0,0,1,0,0,0,0","default threshold");
check(s.points(2).map(p=>p.counts.coupling).join()==="0,0,1,1,1,0,0","local threshold");
check(await s.load() && requests.length===3 && JSON.stringify(report)===saved,"no reload or mutation");
""")

    def test_bounded_sample_retains_positions_and_reverses(self):
        self.run_case(r"""
const forward=create(34,1), back=create(1,34);
check(await forward.load() && requests.length===4,"four reads maximum");
const points=forward.points();
check(forward.total===34 && points.length===10 && points.every(p=>p.counts),"bounded");
check(points.map(p=>p.index).join()==="0,4,7,11,15,18,22,26,29,33","nearest actual revisions");
check(points.every(p=>p.position===p.index/33 && p.subject===commits[34-p.index].subject),"original spacing");
check(await back.load() && requests.length===8,"reverse reads");
check(back.points().every((p,i)=>p.id===points[9-i].id && p.counts.imports===points[9-i].counts.imports),"reverse");
const adjacent=create(4,3);
check(adjacent.loaded && await adjacent.load() && requests.length===8,"reuse adjacent endpoints");
""")

    def test_failed_pairs_are_gaps_and_can_be_retried_without_overwriting_endpoints(self):
        self.run_case(r"""
const s=create(0,8);
reply=(a,b)=>{
  if (a===ids[1]) throw new Error("unavailable");
  const result=pair(a,b);
  if (a===ids[5]) result.architecture.status="partial";
  if (b===ids[8]) result.architecture.after=side(ids[0]);
  return result;
};
check(await s.load() && s.loaded && requests.length===4,"continue after failed pair");
check(s.points().map(p=>p.counts?.imports).join()==="0,,,4,4,,,3,3","explicit gaps and pinned B");
reply=pair;
check(await s.load() && s.points().every(p=>p.counts) && requests.length===6,"only missing pairs retried");
""")

    def test_stale_scope_or_revision_and_invalid_responses_cannot_supply_data(self):
        self.run_case(r"""
for (const patch of [
  {workspace_path:"/other"},{status:"stale"},{ok:false},{binding:""},{head:ids[1]},
  {history:{before:ids[2],after:ids[1]}},{skipped:1},{architecture:{status:"partial"}}
]) {
  const s=create(0,3);
  reply=(a,b)=>({...pair(a,b),...patch});
  check(await s.load() && s.points().slice(1,-1).every(p=>p.counts===null),"reject "+JSON.stringify(patch));
}
check(!create(1,1) && !create(0,3,{scope:"remote"}) &&
  !create(0,3,{commits:commits.slice(1)}) && !create(0,3,{report:{...pair(ids[0],ids[3]),history:null}}),"invalid ranges");
const s=create(0,9), before=requests.length;
reply=(a,b)=>{ if(a===ids[3]) current=false; return pair(a,b); };
check(!await s.load() && !s.loading && !s.loaded && requests.length===before+2,"stop after cancellation");
check(s.points().filter(p=>p.counts).length===2,"discard in-flight results");
check(!await s.load() && requests.length===before+2,"no read after cancellation");
""")
