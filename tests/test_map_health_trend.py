"""Exercise the production health analyzer on both sides of a Git comparison."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const {compare,measure}=window.VibeMapHealthTrend;
function check(ok,why){if(!ok) throw new Error(why);}
const a="app/a.py", b="app/b.py", c="lib/c.py", d="lib/d.py", e="cli/e.py", f="tests/f.py";
const file=(path,module_id=path.split("/")[0])=>({path,module_id});
const side=(paths,edges=[])=>({files:paths.map(p=>file(p)),
  edges:edges.map(([from,to,kind="import"])=>({from,to,kind}))});
const report=(before,after)=>({status:"ok",architecture:{status:"ok",before,after}});
function diff(before,after,n){
  const input=report(before,after), original=JSON.stringify(input);
  const result=compare(input,n);
  check(!result.partial && original===JSON.stringify(input),"valid immutable report");
  return result;
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapHealthTrendTests(unittest.TestCase):
    def run_case(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "trend.js"
            script.write_text("\n".join([
                "const window={};", (UI / "map-health.js").read_text(encoding="utf-8"),
                (UI / "map-health-trend.js").read_text(encoding="utf-8"), SETUP, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_file_cycles_survive_module_aggregation_and_import_churn_is_visible(self):
        self.run_case(r"""
const before=side([a,b,c,d],[[a,b],[b,a,"doc_ref"],[c,d],[d,c],[a,a]]);
const after=side([a,b,c,d],[[a,b],[b,a],[b,a],[b,a,"path_ref"],[c,d],[d,c,"script_ref"]]);
const result=diff(before,after);
check(result.before.cycles===1 && result.after.cycles===1 && !result.moduleCycles.length,
  "internal cycles remain separate even when totals match");
check(result.cycles.map(r=>r.delta).join()==="added,removed","unrelated groups are new and resolved");
check(result.cycles[0].after[0].hops[1].to===a && result.cycles[1].before[0].path.join()===[c,d,c].join(),
  "both sides have evidence");
check(result.imports.map(p=>p.delta).join()==="added,removed,unchanged,unchanged" &&
  result.before.imports===3 && result.after.imports===3,"unique directed imports, changes first");
const reverse=diff(after,before);
check(reverse.cycles.map(r=>r.delta).join()==="removed,added" && reverse.imports[0].delta==="removed",
  "swap endpoints");
const flipped=s=>({files:[...s.files].reverse(),edges:[...s.edges].reverse()});
check(JSON.stringify(result)===JSON.stringify(diff(flipped(before),flipped(after))),"input order");
""")

    def test_expansion_merge_split_and_many_to_many_overlap(self):
        self.run_case(r"""
const base=side([a,b],[[a,b],[b,a]]);
const expanded=side([a,b,c],[[a,b],[b,a],[b,c],[c,b]]);
check(diff(base,expanded).cycles[0].delta==="modified","same example with larger membership");
const left=side([a,b,c,d],[[a,b],[b,a],[c,d],[d,c]]);
const merged=side([a,b,c,d],[[a,b],[b,a],[c,d],[d,c],[b,c],[d,a]]);
const m=diff(left,merged), s=diff(merged,left);
check(m.cycles.length===1 && m.cycles[0].delta==="modified" &&
  m.before.cycles===2 && m.after.cycles===1,"merge is one finding with true counts");
check(s.cycles.length===1 && s.cycles[0].delta==="modified" &&
  JSON.stringify(s.cycles[0].after)===JSON.stringify(m.cycles[0].before),"reverse split");
const redistributed=side([a,b,c,d],[[a,c],[c,a],[b,d],[d,b]]);
const r=diff(left,redistributed);
check(r.cycles.length===1 && r.cycles[0].delta==="modified" &&
  r.cycles[0].before.length===2 && r.cycles[0].after.length===2,"transitive overlap");
""")

    def test_edges_outside_the_sample_and_changed_module_evidence(self):
        self.run_case(r"""
const paths=[a,b,c,d];
const edges=[[a,b],[b,a],[b,c],[c,d],[d,a]];
const first=side(paths,[...edges,[a,c]]);
const second=side(paths,[...edges,[a,d]]);
const r=diff(first,second);
const group=r.cycles[0];
check(group.delta==="modified" && group.before[0].path.join()===group.after[0].path.join(),
  "a stable example does not imply a stable cycle");
const mods=r.moduleCycles[0];
check(mods.delta==="modified" && mods.before[0].links[0].pairs.length===2 &&
  mods.before[0].links[0].pairs[0].to===c && mods.after[0].links[0].pairs[0].to===d,
  "same module direction, different evidence");
const unchanged=diff(first,side(paths,[...first.edges.map(p=>[p.from,p.to]),[d,b,"doc_ref"]]));
check(unchanged.cycles[0].delta==="unchanged" && unchanged.moduleCycles[0].delta==="unchanged",
  "non-import edits leave cycles intact");
""")

    def test_module_reassignment_and_single_side_measurements(self):
        self.run_case(r"""
const source=side([a,b,c,d,e],[[a,b],[b,a],[e,a],[a,c]]);
const next=side([a,b,c,d,e],[[a,b],[b,a],[e,a],[a,c]]);
next.files[1]=file(b,"sub");
const r=diff(source,next,3), m=measure(next);
check(r.cycles[0].delta==="unchanged" && r.moduleCycles[0].delta==="added" &&
  r.moduleCycles[0].after[0].hops[1].from===b && r.imports.every(p=>p.delta==="unchanged"),
  "use each snapshot's module boundaries");
check(m.cycles===1 && m.moduleCycles===1 && m.imports===4 && m.degrees.join()==="3,1,1,1" &&
  m.degrees.filter(n=>n>=r.threshold).length===r.after.coupling,"series shares the same metrics");
const empty=measure(side([]));
check(empty.imports===0 && empty.cycles===0 && !empty.degrees.length,"valid empty scope");
""")

    def test_threshold_changes_and_rewiring_keep_both_degrees(self):
        self.run_case(r"""
const low=side([a,b,c,e],[[a,c],[b,c],[c,a],[e,a]]);
const high=side([a,b,c,e,f],[[a,c],[c,a],[e,a],[f,b]]);
const altered=side([a,b,c,e,f],[[a,c],[c,a],[a,e],[f,b]]);
const cross=diff(low,high,3), [row]=cross.coupling;
check(cross.before.coupling===0 && cross.after.coupling===1 && row.delta==="added" &&
  row.id==="app" && row.before.degree===2 && row.after.degree===3,"deduplicate neighbors in both directions");
check(diff(high,low,3).coupling[0].delta==="removed" && !diff(low,high).coupling.length,"threshold");
check(diff(high,altered,3).coupling[0].delta==="modified","same count, different direction");
check(diff(high,high,3).coupling[0].delta==="unchanged","persistent");
check(diff(high,side([]),3).coupling[0].after===null,"missing module differs from isolated");
""")

    def test_partial_or_malformed_graph_never_indicates_resolution(self):
        self.run_case(r"""
const good=side([a,b],[[a,b],[b,a]]);
for (const bad of [null,{},side([a,a]),side([a],[[a,b]]),side([a,b],[[a,b,""]]),
    {...good,truncated:true},{...good,edges:[null]},{files:[{path:a}],edges:[]}]){
  check(measure(bad)===null,"invalid series point");
  check(compare(report(good,bad)).partial && compare(report(bad,good)).partial,"no false health changes");
}
const r=report(good,side([]));
for (const bad of [{...r,status:"stale"},{...r,skipped:1},{...r,impact_status:"partial"},
    {architecture:{...r.architecture,status:"partial"}},{architecture:{status:"incomplete"}}]){
  const result=compare(bad);
  check(result.partial && !result.before && !result.cycles,"do not expose incomplete metrics");
}
""")
