"""Proposal preflight with real trend and regression analysis, run in JavaScriptCore or Node."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.review_architecture import example
from core.review_service import ReviewService

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const log = typeof print === "function" ? print : console.log;
function check(ok,why){ if(!ok) throw new Error(why); }
const calls=[], jumps=[], events={}, timers=new Set();
const setTimeout=fn=>{ timers.add(fn); return fn; }, clearTimeout=fn=>timers.delete(fn);
const window={addEventListener(name,fn){events[name]=fn;}};
const slot={isConnected:true,innerHTML:"",hidden:true,querySelector(){return null;}};
const path="app/main.py", peer='lib/m"<img>&.py', previous="old/old.py", extra="cli/run.py";
const files=[path,peer,previous,extra].map(path=>({path,module_id:path.split("/")[0]}));
const edge=(from,to,line)=>({from,to,kind:"import",line});
const arch=(before,after)=>({status:"ok",before:{files,edges:before},after:{files,edges:after}});
const cycle=arch([edge(peer,path),edge(path,previous,2)],[edge(peer,path),edge(path,peer,4)]);
const quiet=arch([edge(peer,path)],[edge(peer,path)]);
const detail=(revision=1)=>({
  proposal:{proposal_id:"one",target_path:path,status:"pending",content_kind:"python_source"},
  revision:{revision,binding_digest:String(revision).repeat(64)},gate:{baseline_status:"MATCH"}
});
const report=(architecture,revision=1)=>({ok:true,workspace_path:"/project",proposal_id:"one",
  target_path:path,binding_digest:detail(revision).revision.binding_digest,revision,architecture});
const reply=(payload,status=200)=>({ok:status===200,status,json:async()=>payload});
let respond=()=>reply(report(cycle)), workspace="/project", remote=false, scope="workspace", threshold=4;
const ruleReads=[];
const record=(rules=[],path=workspace)=>({ok:true,workspace_path:path,project_id:"a".repeat(64),revision:"b".repeat(64),rules});
let respondRules=()=>reply(record());
async function fetch(url,options={}) {
  check((options.method || "GET")==="GET" && !options.body,"read only");
  if (url==="/api/workspace/project-map/rules") {
    ruleReads.push(url);
    return respondRules();
  }
  calls.push(url);
  return respond();
}
async function drain(){for(let n=0;n<16;n++) await Promise.resolve();}
"""

START = r"""
const controller=window.VibeReviewArchitecture.create({
  t:(zh,en)=>en,esc:s=>String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;")
    .replace(/>/g,"&gt;").replace(/"/g,"&quot;"),
  icon:()=>"",workspace:()=>workspace,remote:()=>remote,options:async()=>({scope,threshold}),
  jump(side,line){jumps.push([side,line]);return true;}
});
const mount=d=>controller.mount(slot,d);
const state=name=>slot.innerHTML.includes('data-state="'+name+'"');
const has=name=>slot.innerHTML.includes("pa-"+name);
// Drive the same delegated controls as the desktop view, using rendered attributes only.
function click(action,side) {
  const buttons=[...slot.innerHTML.matchAll(/<button\b[^>]*>/g)].map(([tag])=>
    Object.fromEntries([...tag.matchAll(/data-([a-z]+)="([^"]+)"/g)].map(([,k,v])=>[k,v])));
  const dataset=buttons.find(d=>d.preflight===action && (!side || d.side===side));
  check(dataset,"missing button "+action+" "+side);
  return slot.onclick({target:{closest:q=>q==="[data-preflight]" ? {dataset} : null}});
}
function changeLimit(value){
  check(slot.innerHTML.includes("data-preflight-limit"),"render the threshold selector");
  return slot.onchange({target:{dataset:{preflightLimit:""},value:String(value)}});
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ReviewArchitectureUiTests(unittest.TestCase):
    def run_case(self, case):
        modules = ["map-health.js", "map-health-trend.js", "map-regressions.js", "map-rules.js", "review-architecture.js"]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "preflight.js"
            script.write_text("\n".join([
                SETUP, *((UI / name).read_text(encoding="utf-8") for name in modules), START,
                "(async()=>{", case, 'log("ok");})().catch(e=>log(e+" "+e.stack));',
            ]), encoding="utf-8")
            run = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_bound_read_only_preview_escapes_paths_and_jumps_to_each_side(self):
        self.run_case(r"""
scope="repo";
const d=detail(), original=JSON.stringify(d);
await mount(d);
check(calls.length===1 && calls[0]==="/api/review/architecture?id=one&binding="+d.revision.binding_digest+
  "&scope=repo","request only the bound revision in the selected scope");
check(state("ok") && has("warn") && !has("clear") && !slot.hidden,"candidate introduces a cycle");
check(!slot.innerHTML.includes("<img") && slot.innerHTML.includes("&lt;img"),"safe rendering");
await click("jump","after");
await click("jump","before");
check(JSON.stringify(jumps)==='[["after",4],["before",2]]',"only jump to target-origin lines");
check(JSON.stringify(d)===original && calls.length===1,"no change to review or network write");
""")

    def test_threshold_changes_use_the_same_pair(self):
        self.run_case(r"""
const old=[edge(path,peer,2),edge(path,previous,3)];
respond=()=>reply(report(arch(old,[...old,edge(path,extra,5)])));
await mount(detail());
check(state("ok") && has("clear"),"three neighbors below default limit");
await click("toggle");
await changeLimit(3);
check(has("warn") && !has("clear") && slot.innerHTML.includes(extra),"new neighbor at threshold");
await click("jump","after");
check(JSON.stringify(jumps)==='[["after",5]]',"link to newly introduced dependency");
await changeLimit(4);
check(has("clear") && !has("warn") && calls.length===1,"threshold changes are local");
""")

    def test_generic_source_cycle_from_real_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main, other = "app/main.ts", "lib/store.js"
            for path, code in ((main, "export const n=1;\n"), (other, "import '../app/main.ts';\n")):
                (root / path).parent.mkdir()
                (root / path).write_text(code, encoding="utf-8")
            service = ReviewService(root, data_dir=root / "data")
            detail = service.create_proposal(target_path=main, candidate_text="export const n=1;\nimport '../lib/store.js';\n")
            report = service.get_review_architecture(
                detail["proposal"]["proposal_id"], detail["revision"]["binding_digest"], [main, other], truncated=False)
            self.run_case("const fixture=" + json.dumps([detail, report]) + r""";
workspace=fixture[1].workspace_path;
respond=()=>reply(fixture[1]);
await mount(fixture[0]);
check(has("warn") && slot.innerHTML.includes("store.js"),"show JS/TS cycle for a generic source proposal");
await click("jump","after");
check(JSON.stringify(jumps)==='[["after",2]]',"line from the candidate snapshot");
""")

    def test_expanded_cycle_shows_the_new_edge_not_the_old_loop(self):
        self.run_case(r"""
const old=[edge(path,peer,4),edge(peer,path),edge(extra,path)];
respond=()=>reply(report(arch(old,[...old,edge(path,extra,5)])));
await mount(detail());
const route=slot.innerHTML.match(/class="pa-route">([\s\S]*?)<\/div>/);
check(route && route[1].replace(/<[^>]*>/g,"")===[path,extra,path].join("→"),
  "explain the new return path when a shorter old loop existed");
""")

    def test_save_debounce_and_remount_reuse_fresh_snapshot(self):
        self.run_case(r"""
const d=detail();
await mount(d);
check(state("ok") && has("warn"),"initial alert");
events["vibedoc:disk-changed"]({detail:{workspace:"/other"}});
check(timers.size===0 && has("warn"),"unrelated workspace");
events["vibedoc:document-saved"]({});
events["focus"]({});
check(timers.size===1 && state("loading") && !has("warn"),"invalidate while waiting for a single refresh");
respond=()=>reply(report(quiet));
for(const fn of timers){timers.delete(fn);await fn();}
const next={...slot,innerHTML:"",hidden:true};
slot.isConnected=false;
await controller.mount(next,d);
check(!next.hidden && next.innerHTML.includes("pa-clear") && calls.length===2,
  "a tab redraw must keep the refreshed result without another scan");
""")

    def test_incomplete_or_mismatched_reports_never_claim_success(self):
        self.run_case(r"""
const base=report(quiet);
for(const bad of [
  {proposal_id:"other"}, {binding_digest:"prior"}, {target_path:"app/other.py"},
  {workspace_path:"/elsewhere"}, {revision:2}, {architecture:{status:"stale"}},
  {architecture:{status:"partial"}}, {architecture:{status:"incomplete"}},
  {architecture:arch([],[edge(path,"missing.py",1)])}
]){
  controller.clear();
  respond=()=>reply({...base,...bad});
  await mount(detail());
  check(!state("ok") && !has("clear") && !has("warn"),"invalid response: "+JSON.stringify(bad));
}
controller.clear();
respond=()=>reply({ok:false,error_code:"closed_proposal"},409);
await mount(detail());
check(!has("clear") && !state("ok"),"proposal closed during scan");
""")

    def test_no_request_for_unavailable_or_closed_proposals(self):
        self.run_case(r"""
const d=detail();
await mount({...d,gate:{baseline_status:"CONFLICT"}});
check(!has("clear") && !has("warn"),"do not compare a conflicted baseline");
for(const status of ["applied","rejected"]) await mount({...d,proposal:{...d.proposal,status}});
await mount({...d,proposal:{...d.proposal,target_path:"policy.json",content_kind:"json_config"}});
remote=true;
await mount(d);
check(!ruleReads.length && !calls.length && !has("clear") && !has("warn"),"closed, unsupported and remote proposals bypass preflight");
""")

    def test_retry_after_failure_and_workspace_change_during_scan(self):
        self.run_case(r"""
respond=()=>{throw new Error("unavailable");};
await mount(detail());
check(state("error") && !has("clear"),"network failure is not a clean preview");
respond=()=>reply(report(cycle));
await click("refresh");
await drain();
check(calls.length===2 && has("warn") && state("ok"),"manual retry for the same revision");
let finish;
respond=()=>new Promise(resolve=>finish=resolve);
const pending=mount(detail(2));
await drain();
workspace="/another";
finish(reply(report(cycle,2)));
await pending;
check(!state("ok") && !has("warn") && !has("clear"),"workspace changed during scan");
""")

    def test_new_revision_and_clear_invalidate_inflight_results(self):
        self.run_case(r"""
let finish;
respond=()=>new Promise(resolve=>finish=resolve);
const first=mount(detail());
await drain();
respond=()=>reply(report(quiet,2));
await mount(detail(2));
const latest=slot.innerHTML;
check(calls.length===2 && !slot.hidden && has("clear"),"new revision shown");
finish(reply(report(cycle)));
await first;
check(slot.innerHTML===latest,"old response cannot replace new revision");
respond=()=>new Promise(resolve=>finish=resolve);
const pending=mount(detail(3));
await drain();
controller.clear();
const cleared=slot.innerHTML;
finish(reply(report(cycle,3)));
await pending;
check(slot.innerHTML===cleared,"late response after leaving review");
""")

    def test_changed_rules_explain_imports_once_with_saved_and_candidate_links(self):
        self.run_case(r"""
respondRules=()=>reply(record([
  {kind:"deny",from:"app",to:"lib"},
  {kind:"deny",from:"app",to:"old"},
  {kind:"deny",from:"lib",to:"app"}
]));
await mount(detail());
const html=slot.innerHTML;
check(has("warn") && state("ok") && html.includes("2 alerts") && html.includes("1 new violation"),
      "cycle and policy are distinct findings");
check(html.includes("Resolved 1") && html.includes("Existing violations 1"),"old violations are separate");
check(html.includes("Forbidden import") && html.includes("must not import"),"explain the policy");
check((html.match(/data-preflight="jump"/g)||[]).length===2,"one link per changed pair");
check(!html.includes("<img") && html.includes("&lt;img"),"all findings escape file names");
await click("jump","after");
await click("jump","before");
check(JSON.stringify(jumps)==='[["after",4],["before",2]]',"both violation links use the correct side");
await changeLimit(2);
check(ruleReads.length===1 && calls.length===1 && slot.innerHTML.includes("1 new violation"),
  "threshold choice does not reload or replace policies");
""")

    def test_allowlist_alert_without_cycle_then_refresh_after_rule_edit(self):
        self.run_case(r"""
const rules=[{kind:"allow",from:"app",to:"old"},{kind:"allow",from:"app",to:'<img>'}];
respondRules=()=>reply(record(rules));
respond=()=>reply(report(arch([],[edge(path,previous,2),edge(path,extra,5)])));
await mount(detail());
const html=slot.innerHTML;
check(has("warn") && html.includes("1 new violation") && !html.includes("No new alerts"),
  "the allowlist applies even with no regression");
check(html.includes("Outside allowlist") && html.includes("may only import") &&
      html.includes("&lt;img&gt;") && !html.includes("<img>"),"escape list entries too");
await click("jump","after");
check(jumps[0][1]===5,"the forbidden import comes first");
events["vibedoc:rules-changed"]({detail:{workspace:"/other"}});
check(!timers.size && has("warn"),"ignore another project's rules");
respondRules=()=>reply(record([...rules,{kind:"allow",from:"app",to:"cli"}]));
events["vibedoc:rules-changed"]({detail:{workspace}});
check(timers.size===1 && state("loading"),"invalidate the saved rule view immediately");
for(const fn of timers){timers.delete(fn);await fn();}
check(ruleReads.length===2 && has("clear") && !has("warn"),"load new allowlist including cli");
respondRules=()=>reply(record(rules));
await click("refresh");
check(has("warn") && slot.innerHTML.includes("Outside allowlist"),"open new warning evidence on refresh");
await click("toggle");
await click("refresh");
check(has("warn") && !slot.innerHTML.includes("Outside allowlist"),"retain explicit collapse on refresh");
""")

    def test_existing_and_resolved_rules_are_not_new_warnings(self):
        self.run_case(r"""
respondRules=()=>reply(record([{kind:"allow",from:"app",to:"cli"}]));
respond=()=>reply(report(arch([edge(path,peer,1),edge(path,previous,2)],[edge(path,peer,1)])));
await mount(detail());
check(has("clear") && !has("warn") && slot.innerHTML.includes("Resolved 1") &&
  slot.innerHTML.includes("Existing violations 1"),"a fix cannot raise a new warning");
await click("toggle");
check(!has("new") && has("resolved"),"show old and removed violations distinctly");
await click("jump","before");
check(jumps[0][1]===2,"show the removed forbidden import");
""")

    def test_rule_failure_does_not_erase_evidence_or_imply_a_clean_check(self):
        self.run_case(r"""
respond=()=>reply(report(quiet));
for (const response of [reply({},500),reply(record([],"/other")),reply(record([{kind:"invalid"}]))]) {
  controller.clear();
  respondRules=()=>response;
  await mount(detail());
  check(state("rules-unavailable") && !has("clear") && !slot.innerHTML.includes("No new alerts"),
    "unavailable policies must never read as a complete check");
}
controller.clear();
respond=()=>reply(report(cycle));
await mount(detail());
check(has("warn") && state("rules-unavailable") && slot.innerHTML.includes("2 alerts"),
  "a rule-store outage cannot hide existing graph evidence");
await click("jump","after");
respondRules=()=>reply(record());
await click("refresh");
await drain();
check(has("warn") && state("ok"),"manual retry uses current project rules");
""")

    def test_late_rule_load_never_overwrites_new_revision_or_another_project(self):
        self.run_case(r"""
let finish;
respond=()=>reply(report(quiet));
respondRules=()=>new Promise(resolve=>finish=resolve);
const first=mount(detail());
await drain();
respond=()=>reply(report(quiet,2));
respondRules=()=>reply(record());
await mount(detail(2));
const latest=slot.innerHTML;
check(has("clear") && latest.includes("r2"),"new revision is visible");
finish(reply(record([{kind:"deny",from:"lib",to:"app"}])));
await first;
check(slot.innerHTML===latest,"old revision must not regain control");
respond=()=>reply(report(quiet,3));
respondRules=()=>new Promise(resolve=>finish=resolve);
const pending=mount(detail(3));
await drain();
workspace="/another";
finish(reply(record()));
await pending;
check(!state("ok") && !has("clear"),"changed project suppresses old policy results");
""")

    def test_read_only_example_has_its_own_rule_and_does_not_fetch_preferences(self):
        self.run_case("const demo="+json.dumps(example())+r""";
controller.example(slot,demo);
const html=slot.innerHTML;
check(state("ok") && html.includes("Sample rule") && html.includes("1 new violation") &&
      html.includes("2 alerts"),"the demo separates the illustrative rule from cycle alerts");
check((html.match(/data-preflight="jump"/g)||[]).length===1,"one import and one line link");
await click("jump","after");
events["vibedoc:rules-changed"]({detail:{workspace}});
check(!calls.length && !ruleReads.length && !timers.size && jumps[0][1]===1,"no project access for demo");
""")
