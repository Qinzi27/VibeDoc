"""Exercise regression rules against real health trends in JavaScriptCore or Node."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const {analyze}=window.VibeMapRegressions;
const {compare}=window.VibeMapHealthTrend;
const a="app/a.py", b="app/b.py", c="app/c.py", d="app/d.py", e="app/e.py", f="app/f.py";
const x="lib/x.py", y="lib/y.py", z="cli/z.py", t="tests/t.py", w="web/w.py";
function check(ok,why){if(!ok) throw new Error(why);}
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
function side(edges) {
  const paths=new Set(edges.flatMap(([a,b])=>[a,b]));
  return {files:[...paths].map(path=>({path,module_id:path.split("/")[0]})),
    edges:edges.map(([from,to,kind="import"])=>({from,to,kind}))};
}
const report=(left,right)=>({status:"ok",architecture:{status:"ok",before:side(left),after:side(right)}});
function alerts(left,right,threshold) {
  const input=report(left,right), trend=compare(input,threshold);
  const original=JSON.stringify([input,trend]);
  const result=analyze(input,threshold,trend);
  check(!result.partial && original===JSON.stringify([input,trend]),"valid immutable report");
  check(same(result,analyze(input,threshold)),"precomputed trend agrees");
  return result.alerts;
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapRegressionTests(unittest.TestCase):
    def run_case(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "regressions.js"
            scripts = ["map-health.js", "map-health-trend.js", "map-regressions.js"]
            script.write_text("\n".join([
                "const window={};", *((UI / name).read_text(encoding="utf-8") for name in scripts),
                SETUP, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_equal_counts_can_hide_a_new_cycle_and_evidence_excludes_old_imports(self):
        self.run_case(r"""
const left=[[a,b],[b,a],[c,d],[d,c,"doc_ref"]];
const right=[[c,d],[d,c],[d,c],[a,a],[b,a,"path_ref"]];
const result=alerts(left,right), [hit]=result;
check(result.length===1 && hit.kind==="cycles" && hit.index===1 && hit.reason==="new" &&
  hit.before===0 && hit.after===2,"new group follows resolved group in trend rows");
check(same(hit.members,[c,d]) && same(hit.modules,["app"]) && same(hit.pairs,[{from:d,to:c}]),
  "only the added closing import is actionable");
check(!alerts(right,right).length && !alerts(left,[]).length,"persistent and removed cycles");
check(same(alerts([...left].reverse(),[...right].reverse()),result),"input order independent");
""")

    def test_cycle_growth_and_merges_are_distinct_from_member_churn_and_splits(self):
        self.run_case(r"""
const left=[[a,b],[b,c],[c,a],[c,d]];
const expanded=[...left,[a,c],[d,b]];
const [hit]=alerts(left,expanded);
check(hit.reason==="expanded" && hit.before===3 && hit.after===4 &&
  same(hit.pairs,[{from:d,to:b}]),"exclude rewiring between previously cyclic files");
const two=[...left,[d,e],[e,d]], joined=[...two,[e,b]];
const [merged]=alerts(two,joined);
check(merged.reason==="merged" && merged.before===3 && merged.after===5 &&
  same(merged.pairs,[{from:e,to:b}]),"compare with largest previous group");
check(!alerts(joined,two).length && !alerts(expanded,left).length,"split or shrink");
check(!alerts(left,[[a,b],[b,d],[d,a]]).length,"same size member replacement");
check(!alerts(two,[[b,d],[d,b],[c,e],[e,c]]).length,"smaller groups across former boundaries");
check(!alerts(left,[...left,[a,c]]).length,"extra internal edge");
""")

    def test_only_growing_components_flagged_in_many_to_many_overlap(self):
        self.run_case(r"""
const two=[[a,b],[b,a],[c,d],[d,c]];
const reshuffle=[[a,c],[c,a],[b,d],[d,b]];
check(!alerts(two,reshuffle).length,"equal group sizes after reshuffle");
const result=alerts(two,[...reshuffle,[c,e],[e,a]]);
check(result.length===1 && result[0].reason==="merged" && same(result[0].members,[a,c,e]) &&
  result[0].before===2 && result[0].after===3,"smaller companion group excluded");
""")

    def test_module_cycle_without_file_cycle_and_no_fabricated_evidence(self):
        self.run_case(r"""
const base=[[a,x]], next=[...base,[b,x],[y,a],[x,b,"doc_ref"]];
const result=alerts(base,next), [hit]=result;
check(result.length===1 && hit.kind==="moduleCycles" && hit.reason==="new" &&
  same(hit.modules,["app","lib"]) && same(hit.pairs,[{from:y,to:a}]),
  "exclude new file imports on existing module direction");
const cross=alerts(base,[...base,[x,a]]);
check(cross.length===2 && cross[0].kind==="cycles" && cross[1].kind==="moduleCycles" &&
  same(cross[0].modules,["app","lib"]),"file and module cycles are distinct metrics");
const input=report([[a,b],[b,a]],[[a,b],[b,a]]);
input.architecture.after.files[1].module_id="other";
const reassigned=analyze(input).alerts;
check(reassigned.length===1 && reassigned[0].kind==="moduleCycles" && !reassigned[0].pairs.length,
  "moving a module boundary creates no new file import");
""")

    def test_distinct_neighbor_threshold_and_growth_above_threshold(self):
        self.run_case(r"""
const left=[[a,x],[z,a],[x,a]], right=[...left,[a,y],[t,b],[b,t],[t,b]];
const hits=alerts(left,right,3), hit=hits.find(h=>h.kind==="coupling");
check(hit.reason==="new" && hit.before===2 && hit.after===3 && same(hit.members,["app"]) &&
  same(hit.modules,["app","tests"]) && same(hit.pairs,[{from:b,to:t},{from:t,to:b}]),
  "crossing counts distinct peers and attributes only gained ones");
check(!alerts(left,right).some(h=>h.kind==="coupling"),"default threshold is four");
const high=[...right,[a,w]], [gain]=alerts(right,high,3);
check(gain.reason==="increased" && gain.before===3 && gain.after===4 &&
  same(gain.modules,["app","web"]),"already above threshold");
check(!alerts(high,right,3).length && !alerts(right,left,3).length,"improvements");
check(!alerts([[a,x],[z,a]],[[a,x],[t,a]],2).length,"replace a neighbor");
check(!alerts([[a,x],[z,a]],[[a,x],[a,z]],2).length,"reverse an edge");
const input=report(right,high);
check(!analyze(input,5,compare(input,3)).alerts.length,"stale threshold is recomputed");
""")

    def test_new_hubs_and_shared_evidence(self):
        self.run_case(r"""
const both=alerts([],[[a,x],[z,x],[a,t]],2);
check(both.length===2 && both.every(h=>h.reason==="new" && h.before===0 && h.after===2 &&
  h.pairs.some(p=>p.from===a && p.to===x)),"one import can affect both hubs");
check(same(both[1].modules,["lib","app","cli"]),"hub stays first even when not alphabetical");
""")

    def test_incomplete_or_unavailable_comparison_stays_unknown(self):
        self.run_case(r"""
const input=report([],[[a,b],[b,a]]), graph=input.architecture;
for(const bad of [null,{}, {...input,status:"stale"}, {...input,skipped:1},
  {...input,impact_status:"partial"},{architecture:{...graph,status:"partial"}},
  {architecture:{...graph,after:{...graph.after,truncated:true}}},
  {architecture:{...graph,before:{files:[],edges:graph.after.edges}}}]){
  check(same(analyze(bad),{partial:true,alerts:[]}),"partial must not imply all clear");
}
check(analyze(input,4,{partial:true}).partial,"respect precomputed partial");
check(same(analyze(report([],[])),{partial:false,alerts:[]}),"valid empty scope");
""")
