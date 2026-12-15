"""Run the production module and file-pair comparison in JavaScriptCore or Node."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "map-architecture.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
function check(ok,why){if(!ok)throw new Error(why);}
const file=(path,id=path.split("/")[0],functions=1)=>
  ({path,module_id:id,module_label:id.split("/").pop(),functions});
const link=(from,to,kind="import")=>({from,to,kind});
const side=(files,edges=[])=>({files,edges});
function index(before,after,files=[],status="ok"){
  const report={files,architecture:{status,before,after}};
  const saved=JSON.stringify(report);
  const result=window.VibeMapArchitecture.index(report);
  check(JSON.stringify(report)===saved,"input mutated");
  return result;
}
const a="app/main.py", b="lib/before.py", c="lib/current.py", d="lib/shared.py";
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapArchitectureTests(unittest.TestCase):
    def run_case(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "architecture.js"
            script.write_text("\n".join([
                "const window={};", SCRIPT.read_text(encoding="utf-8"), SETUP, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_equal_counts_different_pairs_and_stable_order(self):
        self.run_case(r"""
const files=[a,b,c,d,"aaa/untouched.py"].map(p=>file(p));
const left=[link(a,d),link(d,a),link(a,b),link(b,c)];
const right=[link(a,d),link(d,a),link(a,c),link(b,c)];
const edits=[{path:a,status:"modified"}];
const result=index(side(files,left),side(files,right),edits);
const {nodes,edges,byId}=result, [changed,stable]=edges;
check(!result.partial && edges.length===2 && changed.from==="app" && changed.to==="lib","directed module pairs");
check(changed.delta==="modified" && changed.beforeCount===2 && changed.afterCount===2 &&
  changed.count===3 && changed.pairs.length===3,"same count masks replacement");
check(changed.pairs.map(p=>p.delta).join()==="removed,added,unchanged","changed pairs first");
check(stable.from==="lib" && stable.to==="app" && stable.delta==="unchanged","reverse edge independent");
check(nodes.map(n=>n.id).join()==="app,lib,aaa" && byId.get("app")===nodes[0],"changed nodes first");
check(nodes[0].changes[0].delta==="modified" && nodes[0].changes[0].path===a,"textual edit");
check(nodes[1].delta==="modified" && !nodes[1].changes.length,"incident change without file edit");
const reverse=index(side([...files].reverse(),[...left].reverse()),side(files,[...right].reverse()),edits);
check(JSON.stringify(reverse)===JSON.stringify(result),"stable ordering");
""")

    def test_pair_changes_kind_without_changing_paths(self):
        self.run_case(r"""
const files=[file(a),file(b)];
const old=side(files,[link(a,b,"path_ref"),link(a,b),link(a,b,"doc_ref")]);
const next=side(files,[link(a,b,"doc_ref")]);
const [edge]=index(old,next).edges;
check(edge.count===1 && edge.delta==="modified" && edge.kind==="ref","one directed pair with new edge kind");
const [pair]=edge.pairs;
check(pair.beforeKind==="import" && pair.afterKind==="doc_ref" && pair.kind==="doc_ref" &&
  pair.delta==="modified","old and new relation types");
check(index(next,old).edges[0].kind==="import","current import wins");
""")

    def test_membership_change_without_source_edit(self):
        self.run_case(r"""
const skill="lib/special", x=skill+"/same.py", marker=skill+"/SKILL.md";
const old=side([file(x),file(b)],[link(b,x)]);
const next=side([file(x,skill),file(b),file(marker,skill,0)],[link(b,x)]);
const {byId,edges}=index(old,next,[{path:marker,status:"added"}]);
const lib=byId.get("lib"), user=byId.get(skill);
check(lib.delta==="modified" && lib.beforeCount===2 && lib.afterCount===1 &&
  lib.changes[0].delta==="removed" && lib.changes[0].path===x,"old owner");
check(user.delta==="added" && user.label==="special" && user.functions===1 && user.files===2 &&
  user.changes.every(f=>f.delta==="added") && user.changes.length===2,"new owner");
check(edges.length===1 && edges[0].delta==="added" && edges[0].from==="lib" &&
  edges[0].to===skill && edges[0].beforeCount===0,"internal reference now crosses modules");
""")

    def test_deleted_graph_and_partial_scans(self):
        self.run_case(r"""
const old=side([file(a),file(b,"lib",5)],[link(a,b)]);
const gone=index(old,side([]),[a,b].map(path=>({path,status:"removed"})));
check(gone.nodes.every(n=>n.delta==="removed" && n.beforeCount===1 && n.afterCount===0) &&
  gone.byId.get("lib").functions===5 && gone.byId.get("lib").files===1,"preserve deleted nodes");
check(gone.edges[0].delta==="removed" && gone.edges[0].kind==="import" &&
  gone.edges[0].pairs[0].delta==="removed","deleted edge evidence");
const partial=index(old,side(old.files),[{path:b,status:"modified"}],"partial");
check(partial.partial && !partial.edges.length && partial.byId.get("app").delta==="unchanged" &&
  partial.byId.get("lib").delta==="modified","no false removal on partial graph");
const broken=index(old,side(old.files,[link(a,"unknown.py")]));
check(broken.partial && !broken.edges.length,"dangling endpoint cannot imply a removal");
const skipped=index(old,null,[],"incomplete");
check(skipped.partial && !skipped.nodes.length && !skipped.edges.length,"missing inventory");
const clean=index(old,old);
check(clean.nodes.every(n=>n.delta==="unchanged") && clean.edges[0].delta==="unchanged","unchanged comparison");
""")
