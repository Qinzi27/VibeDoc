"""Exercise the shared rules evaluator and project-bound storage client."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from core.review_architecture import example

SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "map-rules.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const log = typeof print==="function" ? print : console.log;
const {validate,inspect,compare,load,save} = window.VibeMapRules;
function check(value,label){if(!value)throw new Error(label);}
function equal(value,expected,label){check(JSON.stringify(value)===JSON.stringify(expected),label);}
const deny=(from,to)=>({kind:"deny",from,to}), allow=(from,to)=>({kind:"allow",from,to});
const a="ui/main.ts", b="lib/api.ts", c="lib/impl.ts", d="core/db.ts", e="ui/view.ts";
const rules=[allow("ui","lib"),deny("lib","core")];
const side=(paths,links=[])=>({
  files:paths.map(path=>({path,module_id:path.split("/")[0]})),
  edges:links.map(([from,to,kind="import"])=>({from,to,kind}))
});
const report=(before,after)=>({ok:true,architecture:{status:"ok",before,after}});
const model=side=>{ const files=new Map(side.files.map(f=>[f.path,{...f,outgoing:new Map()}]));
  for(const edge of side.edges)files.get(edge.from).outgoing.set(edge.to,edge.kind);
  return {files,data:{python:{truncated:false}}};
};
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ArchitectureRuleTests(unittest.TestCase):
    def run_case(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "rules.js"
            script.write_text("\n".join([
                "const window={};", SCRIPT.read_text(encoding="utf-8"), SETUP,
                "(async()=>{", code, 'log("ok");})().catch(e=>log(e+" "+e.stack));',
            ]), encoding="utf-8")
            run = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_rule_shapes_modes_bounds_and_unicode(self):
        self.run_case(r"""
check(validate([]) && validate([...rules,allow("ui","__root__"),deny("lib","ui")]),"per-source mode");
const max=Array.from({length:128},(_,i)=>deny("app",String(i)));
check(validate(max) && !validate([...max,deny("app","more")]),"rule limit");
for(const pair of [null,42,{},new Array(1),[null],[[]],[{...rules[0],extra:1}],
    [{kind:"deny",from:"ui"}],[{...rules[0],kind:"ALL"}],
    [...rules,rules[0]],[...rules,deny("ui","core")],[deny("ui","ui")]]) {
  check(!validate(pair),"malformed rules accepted");
}
for(const id of [null,1,[],{},"", "  ","C:script","/src","./src","src/", "src//x", "src/../lib",
    "ui\\source", "ui\x00","ui\x1f","ui\x7f","ui\x90","a\ud800","𐐷".repeat(513)]){
  check(!validate([deny(id,"y")]) && !validate([allow("y",id)]),"bad module ID");
}
for(const id of ["__proto__","__root__","src/价格 & 计算","a🧩/b","𐐷".repeat(512)]){
  check(validate([deny(id,"y")]),"valid ID rejected");
}
""")

    def test_policy_scope_direction_and_partial_live_evidence(self):
        self.run_case(r"""
const current=model(side([a,b,c,d,e],[[a,b],[b,a],[a,d],[b,d],[d,b],[e,a],[c,d,"doc_ref"],
  [e,d,"script_ref"],[e,b,"path_ref"]]));
const findings=[
  {from:b,to:d,source:"lib",target:"core",kind:"deny"},
  {from:a,to:d,source:"ui",target:"core",kind:"allow"}
];
equal(inspect(current,rules),{partial:false,violations:findings},"only forbidden static imports");
equal(inspect(current,[]),{partial:false,violations:[]},"no rules");
equal(inspect(current,[allow("ui","lib"),allow("ui","core")]).violations,[],"allow entries form a union");
const missing=model(side([a,d],[[a,d]]));
equal(inspect(missing,rules).violations,[findings[1]],"missing allowed module does not disable list");
for (const data of [{truncated:true},{python:{truncated:true}},{skipped:1}]){
  equal(inspect({...current,data},rules),{partial:true,violations:findings},"preserve known violations");
}
current.files.get(d).outgoing.set("gone.ts","import");
equal(inspect(current,rules),{partial:true,violations:findings},"dangling live reference");
check(inspect(current,null).partial && inspect(null,rules).partial,"invalid input");
""")

    def test_import_pairs_and_module_moves_are_compared_separately(self):
        self.run_case(r"""
const before=side([a,b,c,d],[[a,d],[a,d],[b,d],[c,d,"path_ref"],[b,d,"script_ref"]]);
const after=side([d,c,b,a],[[d,b],[a,d,"path_ref"],[c,d],[b,d],[c,d]]);
const input=report(before,after), raw=JSON.stringify(input), result=compare(input,rules);
check(!result.partial && JSON.stringify(input)===raw,"no mutation");
equal(result.added,[{from:c,to:d,source:"lib",target:"core",kind:"deny"}],"added");
equal(result.unchanged,[{from:b,to:d,source:"lib",target:"core",kind:"deny"}],"unchanged");
equal(result.removed,[{from:a,to:d,source:"ui",target:"core",kind:"allow"}],"removed");
const moved=side([d,a],[[a,d]]);
moved.files[0].module_id="core/db";
const split=compare(report(side([a,d],[[a,d]]),moved),rules);
check(!split.partial && !split.unchanged.length && split.added[0].target==="core/db" &&
  split.removed[0].target==="core","changed boundaries with same file pair");
equal(compare(report(side([],[]),moved),rules).added,split.added,"empty baseline");
""")

    def test_ambiguous_comparisons_do_not_infer_success_or_deletions(self):
        self.run_case(r"""
const full=side([a,d],[[a,d]]), r=report(full,full);
const untrusted=[
  null,{}, {...r,skipped:1}, {...r,ok:false}, {...r,status:"stale"}, {...r,impact_status:"partial"},
  {architecture:{...r.architecture,status:"incomplete"}}, {architecture:{...r.architecture,truncated:true}}
];
for(const invalid of [null,{}, {...full,truncated:true}, {...full,skipped:1}, side([a,d,a]),
    side([a],[[a,d]]),side([a,d],[[a,d,null]]),{files:[{path:a}],edges:[]}]){
  untrusted.push(report(full,invalid),report(invalid,full));
}
const unknown={partial:true,added:[],removed:[],unchanged:[]};
for(const test of untrusted)equal(compare(test,rules),unknown,"partial must not imply changes");
equal(compare(r,[...rules,deny("ui","db")]),unknown,"invalid policy");
""")

    def test_real_review_snapshot_finds_only_the_added_reverse_import(self):
        self.run_case("const demo=" + json.dumps(example()) + r""";
const result=compare(demo,[deny("billing","checkout")]);
equal(result,{partial:false,added:[{from:"billing/prices.py",to:"checkout/order.py",
  source:"billing",target:"checkout",kind:"deny"}],removed:[],unchanged:[]},"production example");
""")

    def test_storage_checks_project_revision_and_exact_rule_round_trip(self):
        self.run_case(r"""
const calls=[];
const data={ok:true,workspace_path:"/repo",project_id:"a".repeat(64),revision:"b".repeat(64),rules:[]};
const response=(record,status=200)=>({ok:status===200,status,json:async()=>record});
let answer=()=>response(data);
globalThis.fetch=async (url,opt)=>{calls.push({url,opt});return answer();};
async function failure(action,status){
  try { await action(); } catch(e) {check(e.status===status,"wrong error "+e.status);return;}
  throw new Error("unexpected success");
}
const initial=await load("/repo"), next={...data,revision:"c".repeat(64),rules};
check(calls.length===1 && !calls[0].opt.body && calls[0].opt.cache==="no-store","read only");
answer=()=>response(next);
equal(await save(initial,rules),next,"saved");
check(calls.every(c=>c.url==="/api/workspace/project-map/rules") && calls[1].opt.method==="POST" &&
  calls[1].opt.headers["Content-Type"]==="application/json","route and method");
equal(JSON.parse(calls[1].opt.body),{project_id:data.project_id,revision:data.revision,rules},"write binding");
await failure(()=>save(initial,[deny("a","a")]),400);
await failure(()=>save({...initial,revision:""},rules),400);
check(calls.length===2,"do not transmit invalid data");
await failure(()=>load("/different"),502);
for(const change of [{project_id:"d".repeat(64)},{revision:"bad"},{ok:false},{rules:[]},
   {rules:[rules[0],deny("foo","lib")]},{workspace_path:"/other"}]){
  answer=()=>response({...next,...change});
  await failure(()=>save(initial,rules),502);
}
answer=()=>response({},409);
const before=calls.length;
await failure(()=>save(initial,rules),409);
check(calls.length===before+1,"never retry conflicts over a newer revision");
answer=()=>{throw new Error("offline");};
await failure(()=>load("/repo"),0);
equal(initial,data,"never mutate a persisted record");
""")
