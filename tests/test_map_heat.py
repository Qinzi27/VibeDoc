"""Project Git heatmap aggregation against production JavaScriptCore code."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "map-heat.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const ids=["lib","shop","web","docs"];
const model={modules:new Map(ids.map(id=>[id,{id}])),files:new Map()};
const lib="lib/price.py", other="lib/other.py", order="shop/order.py", app="web/app.py";
for(const path of [lib,other,order,app])model.files.set(path,{module_id:path.split("/")[0]});
function check(ok,why){if(!ok)throw new Error(why);}
function edge(source,caller="total",status="unchanged"){
  return {source,caller,status,target:lib,callee:"price"};
}
function file(path,props={}){
  return {path,status:"modified",protected:[],at_risk:[],analysis:null,...props};
}
function index(files,extra={}){
  const report={status:"ok",impact_status:"ok",files,...extra};
  const inputs=[report,[...model.files],[...model.modules]];
  const before=JSON.stringify(inputs);
  const heat=window.VibeMapHeat.index(report,model);
  check(before===JSON.stringify(inputs),"input mutation");
  return heat;
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapHeatTests(unittest.TestCase):
    def run_case(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "heat.js"
            script.write_text("\n".join([
                "const window={};", SCRIPT.read_text(encoding="utf-8"), SETUP, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_real_paths_and_distinct_caller_files(self):
        self.run_case(r"""
const analysis={status:"ok",callers:[edge(order),edge(order,"second"),edge(other,"fee","added"),edge(lib)],
  indirect:[{...edge(app,"receipt","added"),via_path:order,via:"total"}]};
const heat=index([file(lib,{analysis}),file(other,{analysis:{status:"ok",callers:[edge(order)]}})]);
const l=heat.byModule.get("lib"), s=heat.byModule.get("shop"), w=heat.byModule.get("web");
check(l.changed===2 && l.affected===1 && l.callers[0].path===other,"exclude self but count same module");
check(s.affected===1 && s.callers.length===2 && s.callers[1].target===other,"one example per file pair");
check(w.affected===1 && w.callers[0].depth===2 && w.callers[0].via==="total" && w.callers[0].via_path===order,"two hops");
check(heat.links.size===2 && heat.links.has('["web","shop"]') && heat.links.has('["shop","lib"]'),"actual hops only");
check(heat.affected===3 && !heat.risk && !heat.truncated && !heat.byModule.get("docs").changed,"project totals");
""")

    def test_prefer_risk_then_direct_call_and_preserve_other_links(self):
        self.run_case(r"""
const analysis={status:"ok",callers:[edge(order,"removed","removed"),edge(other),edge(app)],
  indirect:[{...edge(app,"show"),via_path:other,via:"total"},{...edge(other,"test"),via_path:app,via:"run"}]};
const heat=index([file(lib,{analysis,protected:["LOCK","CONSTRAINT"],at_risk:[edge(other,"risk")]})]);
const l=heat.byModule.get("lib"), w=heat.byModule.get("web");
check(heat.risk===1 && l.risk===1 && l.callers.length===1 && l.callers[0].risk &&
  l.callers[0].caller==="risk" && l.callers[0].depth===1,"one risk file and prioritized example");
check(w.callers.length===1 && w.callers[0].depth===1 && !w.callers[0].risk,"prefer direct");
check(!heat.byModule.get("shop").affected && heat.links.size===2 &&
  heat.links.has('["lib","web"]') && heat.links.has('["web","lib"]'),"no removed links");
""")

    def test_deletions_unmapped_targets_and_removed_calls(self):
        self.run_case(r"""
const old=file("lib/old.py",{status:"removed",module_id:"lib",protected:["CONSTRAINT"]});
const absent=file("obsolete/old.py",{status:"removed",module_id:"obsolete",at_risk:[edge(order)],
  analysis:{status:"ok",callers:[edge(app,"deleted","removed")],
    indirect:[{...edge(other,"old","removed"),via_path:order,via:"total"}]}});
const heat=index([old,absent]);
check(heat.unmapped.length===1 && heat.unmapped[0]===absent && !heat.byModule.has("obsolete"),"no phantom module");
check(heat.byModule.get("lib").files[0]===old && heat.risk===2,"surviving module + total risks");
check(heat.byModule.get("shop").callers[0].target===absent.path && heat.affected===1 &&
  !heat.links.size && !heat.truncated,"stale caller but no removed link");
const missing=index([file("lib/new.py",{module_id:"lib"})]);
check(missing.unmapped.length===1 && missing.truncated && !missing.byModule.get("lib").changed,"missing live file");
""")

    def test_partial_and_limited_inputs(self):
        self.run_case(r"""
const row=file(lib,{analysis:{status:"ok",callers:[edge(order)]},at_risk:[edge(app)]});
for(const impact_status of ["partial","incomplete"]){
  const heat=index([row,file(other,{protected:["LOCK"]})],{impact_status});
  check(heat.truncated && !heat.links.size && !heat.affected && heat.risk===1 &&
    heat.byModule.get("lib").changed===2,"partial index suppresses inferred calls");
}
for(const patch of [{limited:true},{at_risk_truncated:true},{analysis:{status:"ok",indirect_truncated:true}},
  {analysis:{status:"invalid",callers:[edge(app)]}}]){
  check(index([file(lib,patch)]).truncated,"incomplete file");
}
check(index([row],{skipped:1}).truncated && !index([]).truncated,"skipped vs clean");
""")
