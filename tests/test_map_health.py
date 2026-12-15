"""Run the production health analysis and Git heat index in JavaScriptCore or Node."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
function check(condition,why){if (!condition) throw new Error(why);}
function modelFor(edges,extra=[]){
  const modules = new Map(), files = new Map();
  for (const path of [...extra,...edges.flatMap(([a,b])=>[a,b])]) {
    const id = path.split("/")[0];
    modules.set(id,{id});
    files.set(path,{module_id:id,outgoing:new Map()});
  }
  for (const [from,to,kind="import"] of edges) files.get(from).outgoing.set(to,kind);
  return {modules,files};
}
const edit=(path,props={})=>({path,status:"modified",protected:[],...props});
function heatFor(model,files,impact_status="ok"){
  const report={files,impact_status};
  return {status:"ok",report,...window.VibeMapHeat.index(report,model)};
}
const analyze=window.VibeMapHealth.analyze;
const a="core/a.py", b="core/b.py", c="core/c.py", d="lib/d.py", e="cli/e.py";
const serialize=data=>JSON.stringify(data,(k,v)=>v instanceof Map || v instanceof Set ? [...v] : v);
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapHealthTests(unittest.TestCase):
    def run_case(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "health.js"
            script.write_text("\n".join([
                "const window={};", (UI / "map-heat.js").read_text(encoding="utf-8"),
                (UI / "map-health.js").read_text(encoding="utf-8"), SETUP, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_overlapping_cycles_same_module_and_unrelated_links(self):
        self.run_case(r"""
const edges=[[a,b],[a,c],[c,b],[b,a],[c,d],[d,e],[e,d],[d,d],
  [d,b,"path_ref"],[e,b,"script_ref"],[e,a,"doc_ref"],[d,a,"call"]];
const model=modelFor(edges);
model.files.get(a).outgoing.set("missing.py","import");
const report=analyze(model,null);
const [first,second]=report.cycles;
check(report.imports===7 && report.cycles.length===2,"only resolved imports across distinct files");
check(first.members.join()===[a,b,c].join() && first.path.join()===[a,b,a].join(),"one witness per SCC");
check(second.members.join()===[e,d].join() && second.path.join()===[e,d,e].join(),"cross-module cycle");
check(report.moduleCycles.length===1 && report.moduleCycles[0].members.join()==="cli,lib","no self loops");
check(serialize(report)===serialize(analyze(modelFor(edges.reverse()))),"stable under permutations");
check(!analyze(modelFor([])).degrees.length,"empty workspace");
""")

    def test_module_interdependence_is_not_a_file_cycle(self):
        self.run_case(r"""
const other="lib/other.py", x="core/x.py", external="core/external.py";
const edges=[[a,d],[x,d],[other,b],[external,e],[c,b]];
const model=modelFor(edges), edits=[external,e,c,b,a,d,x,other].map(p=>edit(p));
const result=analyze(model,heatFor(model,edits));
check(!result.cycles.length && result.moduleCycles.length===1,"aggregation cannot create file cycles");
const cycle=result.moduleCycles[0];
check(cycle.path.join()==="core,lib,core" && cycle.hops.length===2,"closed module walk");
check(cycle.hops[0].from===a && cycle.hops[0].to===d &&
  cycle.hops[1].from===other && cycle.hops[1].to===b,"stable concrete imports on each hop");
check(result.review.map(r=>r.file.path).join()===[a,b,x,d,other].join() &&
  result.review.every(r=>r.reasons.join()==="moduleCycle"),"only edges internal to module SCC");
const reversed=modelFor(edges.reverse());
check(serialize(result)===serialize(analyze(reversed,heatFor(reversed,edits.reverse()))),"stable evidence and hints");
""")

    def test_direction_counts_and_tunable_distinct_neighbor_threshold(self):
        self.run_case(r"""
const docs="core/README.md", extra="core/extra.py", z="isolated/note.md";
const model=modelFor([[a,d],[b,d],[d,b],[a,e],["tests/load.py",c],["web/main.js",a],
  [a,b],[docs,z,"doc_ref"],[extra,c]], [z]);
const heat=heatFor(model,[edit(a),edit(b),edit(c),edit(d),edit(extra),edit(docs)]);
const before=serialize([model,heat]), result=analyze(model,heat);
check(serialize([model,heat])===before,"must not change graph or Git inputs");
const [hub]=result.coupling;
check(result.threshold===4 && result.coupling.length===1 && hub.id==="core" && hub.degree===4,"distinct peers");
check(hub.outgoing.join()==="cli,lib" && hub.incoming.join()==="lib,tests,web","split directions");
check(result.degrees.length===6 && result.degrees[5].degree===0 && result.degrees[5].id==="isolated","all modules");
const reasons=Object.fromEntries(result.review.map(r=>[r.file.path,r.reasons.join()]));
check(reasons[a]==="moduleCycle,coupling" && reasons[b]==="cycle,coupling" && reasons[d]==="cycle" &&
  reasons[c]==="coupling" && !reasons[docs] && !reasons[extra],"only edited endpoints, file cycle preferred");
const raised=analyze(model,heat,5);
check(raised.threshold===5 && !raised.coupling.length && !raised.review.some(r=>r.reasons.includes("coupling")),
  "threshold applies to review and module list together");
check(analyze(modelFor([[a,d],[e,a]]),null,2).coupling[0].id==="core","small project");
""")

    def test_git_evidence_survives_deletions_and_partial_analysis(self):
        self.run_case(r"""
const model=modelFor([[a,b],[b,c],[c,a]]);
const old=edit("gone/old.py",{status:"removed",at_risk:[{source:a,target:"gone/old.py"}]});
const edits=[edit(c,{format_only:true}),edit(b),edit(a,{protected:["EDIT","LOCK","CONSTRAINT"]}),old];
const heat=heatFor(model,edits);
const {review}=analyze(model,heat);
check(review.length===3 && review[0].file===old && review[0].reasons.join()==="removed","old caller first");
check(review[1].file.path===a && review[1].reasons.join()==="LOCK,CONSTRAINT,cycle" &&
  review[2].file.path===b,"retain explicit protections and omit format-only edits");
const partial=analyze(model,heatFor(model,edits,"partial"));
check(partial.review.length===2 && partial.review[0].file.path===a,"no stale inferred risks");
for (const status of ["remote","stale","not_repo","error"]) {
  const result=analyze(model,{...heat,status});
  check(!result.review.length && result.cycles.length===1,"structural results without Git");
}
""")

    def test_long_import_chain_uses_no_recursive_traversal(self):
        self.run_case(r"""
const paths=Array.from({length:12000},(_,i)=>"lib/"+String(i).padStart(5,"0")+".js");
const model=modelFor(paths.slice(1).map((p,i)=>[paths[i],p]));
check(!analyze(model).cycles.length,"chain");
model.files.get(paths[paths.length-1]).outgoing.set(paths[0],"import");
const group=analyze(model).cycles[0];
check(group.path.length===paths.length+1 && group.path[paths.length]===paths[0],"long closed path");
""")
