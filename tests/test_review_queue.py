"""Check the queue with real proposal payloads and the three production UI modules."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from core.review_service import ReviewService

ROOT = Path(__file__).resolve().parents[1]
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")


class ReviewQueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = ReviewService(self.root, data_dir=self.root / "data")
        self.source = (ROOT / "examples/review_showcase/billing_service.py").read_text(encoding="utf-8")

    def create(self, name, protected=False):
        (self.root / name).write_text(self.source, encoding="utf-8")
        candidate = self.source.replace("return False", "return True") if protected else self.source.replace("0.15", "0.18")
        return self.service.create_proposal(target_path=name, title="QC <test> " + name,
                                            candidate_text=candidate, run_checks_now=True)

    def test_blocked_requested_rejected_and_external_change(self):
        self.create("protected.py", protected=True)
        detail = self.create("pending.py")
        pid = detail["proposal"]["proposal_id"]
        self.service.record_decision(pid, decision="changes_requested", reason="Revise amount")
        rows = {p["target_path"]: p["queue"] for p in self.service.list_proposals()}
        self.assertEqual(rows["protected.py"]["bucket"], "attention")
        self.assertGreaterEqual(rows["protected.py"]["blocking_count"], 1)
        self.assertEqual(rows["pending.py"]["bucket"], "attention")
        self.assertEqual(rows["pending.py"]["reason"]["code"], "changes_requested")
        self.service.record_decision(pid, decision="rejected")
        (self.root / "protected.py").write_bytes(b"# changed")
        rows = {p["target_path"]: p["queue"] for p in self.service.list_proposals()}
        self.assertEqual(rows["protected.py"]["reason"]["code"], "baseline_conflict")
        self.assertEqual(rows["pending.py"]["bucket"], "closed")

    def run_ui(self, harness):
        runtime = str(JSC) if JSC.is_file() else shutil.which("node")
        if not runtime:
            self.skipTest("Requires JavaScriptCore or Node")
        script = self.root / "queue.js"
        modules = "\n".join((ROOT / "ui" / (name + ".js")).read_text(encoding="utf-8")
                            for name in ("review-impact", "review-compare", "review"))
        script.write_text(harness.replace("// Load review UI", modules), encoding="utf-8")
        run = subprocess.run([runtime, str(script)], capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_queue_search_select_and_stale_response(self):
        a = self.create("main.py")
        b = self.create("blocked.py", protected=True)
        payload = dict(a=a, b=b, proposals=self.service.list_proposals())
        harness = """
const window={VibeI18n:{getLang:()=>"en"},addEventListener(){}};
const elements = {};
function fake(name) {
  return elements[name] ||= {value:"", addEventListener(type, fn){this[type]=fn},setAttribute(){}};
}
const root = {
  querySelector(key){return ["#rq-list","#rq-search","#rev-back-queue","#btn-rev-quick-approve"].includes(key) ? fake(key) : null;},
  querySelectorAll(key){return key==="[data-queue-filter]" ? [fake("attention")] : [];}
};
fake("attention").dataset={queueFilter:"attention"};
const document={getElementById:()=>root};
let slow, submitted, lang="en";
const reply = (data) => ({ok:true,json:async()=>data});
function fetch(url,options) {
  if(url==="/api/review/proposals/decision") {
    submitted=JSON.parse(options.body);
    return Promise.resolve(reply({proposal:payload.a}));
  }
  if(url==="/api/review/proposals") return Promise.resolve(reply(payload));
  if(url.endsWith(payload.b.proposal.proposal_id)) return new Promise(res=>slow=res);
  if(url.endsWith(payload.a.proposal.proposal_id)) return Promise.resolve(reply(payload.a));
  return Promise.resolve(reply({}));
}
function check(condition,msg){ if(!condition) throw new Error(msg); }
async function drain(){for(let n=0;n<32;n++) await Promise.resolve();}
const payload=""" + json.dumps(payload) + """;
// Load review UI
const log = typeof print === "function" ? print : console.log;
(async function(){
  const api=window.VibeReview, list=fake("#rq-list"), search=fake("#rq-search");
  api.init();
  await api.refreshAll();
  check(root.innerHTML.includes("QC &lt;test&gt;") && !root.innerHTML.includes("QC <test>"),"escape");
  check(root.innerHTML.indexOf("blocked.py")<root.innerHTML.indexOf("main.py"),"priority");
  search.value="MAIN";search.input();
  check(list.innerHTML.includes("main.py") && !list.innerHTML.includes("blocked.py"),"search");
  fake("attention").click();
  check(list.innerHTML.includes("No matching proposals"),"combined filter");
  search.value="";search.input();
  check(list.innerHTML.includes("blocked.py") && !list.innerHTML.includes("main.py"),"blocked only");
  const click = detail => list.click({target:{closest:key=>key==="[data-queue-id]" ?
    {dataset:{queueId:detail.proposal.proposal_id}}:null}});
  click(payload.b);
  click(payload.a);
  await drain();
  slow(reply(payload.b));
  await drain();
  check(root.innerHTML.includes("invoice_total") && root.innerHTML.includes("rv-pair-row"),"graph and comparison");
  check(root.innerHTML.includes("receipt_line") && root.innerHTML.includes("Indirect calls · 1 path"),"receipt path");
  check(!root.innerHTML.includes("cannot be aligned"),"alignment");
  fake("#btn-rev-quick-approve").click();
  await drain();
  check(submitted.proposal_id===payload.a.proposal.proposal_id &&
    submitted.expected_binding_digest===payload.a.revision.binding_digest,"approve visible revision");
  fake("#rev-back-queue").click();
  await drain();
  check(root.innerHTML.includes("Review queue") && !root.innerHTML.includes("rv-pair-row"),"back");
  log("ok");
})().catch(e=>log(e+" "+e.stack));
"""
        self.run_ui(harness)

    def test_project_map_jump_validates_selection_and_preserves_drafts(self):
        a = self.create("main.py")
        b = self.create("blocked.py", protected=True)
        payload = dict(a=a, b=b, proposals=self.service.list_proposals())
        self.run_ui("""
const {a,b,proposals}=""" + json.dumps(payload) + """;
const events={}, projectTab={}, requests=[];
let active=projectTab, allowed=false, delay=false, resolveDetail, wrong=false, prompts=0, focus=0;
const window={
  VibeI18n:{getLang:()=>"en"},
  addEventListener(name,fn){events[name]=fn;},
  VibeDialog:{confirm(){prompts++; return Promise.resolve(allowed);}}
};
const edit={addEventListener(name,fn){this[name]=fn;}};
const root={
  querySelector(key){
    if(key==="#rev-detail-title") return {focus(){focus++;}};
    if(key==="#rev-revise-textarea") return edit;
    return null;
  },querySelectorAll(){return [];}
};
const tab={click(){active=tab; window.VibeReview.onActivate();}};
const document={
  getElementById:()=>root,
  querySelector:key=>key==='.mode-tab[data-mode="review"]'?tab:active
};
const reply=data=>({ok:true,json:async()=>data});
async function fetch(url,options){
  requests.push([url,options?.method]);
  if(url==="/api/review/proposals") return reply({proposals});
  if(url.endsWith(a.proposal.proposal_id)){
    if(delay) await new Promise(resolve=>resolveDetail=resolve);
    return reply(wrong?b:a);
  }
  if(url.endsWith(b.proposal.proposal_id)) return reply(b);
  return reply({});
}
// Load review UI
const log=typeof print==="function" ? print : console.log;
function check(ok,reason){if(!ok) throw new Error(reason);}
async function drain(){for(let i=0;i<24;i++) await Promise.resolve();}
(async()=>{
  const api=window.VibeReview;
  api.init();
  const jump=(detail,binding)=>api.openProposal(detail.proposal.proposal_id,detail.proposal.target_path,binding);
  const leave=()=>{active=projectTab;api.onDeactivate();};
  check(await jump(b),"open blocked proposal");
  check(active===tab && focus===1 && root.innerHTML.includes('data-jump-file="blocked.py"') &&
    root.innerHTML.includes('aria-labelledby="rev-tab-changes"'),"explicit Changes view");
  check(requests.filter(([u])=>u==="/api/review/proposals").length===1,"single refresh");
  edit.value="unsubmitted revision";edit.input();leave();
  const before=requests.length;
  const digest=a.revision.binding_digest;
  check(!await jump(a,digest) && active===projectTab && requests.length===before && prompts===1,"draft cancellation");
  allowed=true;
  check(await jump(a,digest) && prompts===2,"preserved draft needs permission again");
  const detailCount=()=>requests.filter(([url])=>url.endsWith(a.proposal.proposal_id)).length;
  const fetched=detailCount();
  check(!await jump(a,"older-binding") && detailCount()===fetched,"stale list stopped before requesting detail");
  check(root.innerHTML.includes("Proposal changed") && !root.innerHTML.includes("rev-detail-title"),"stale list notice");
  a.revision.binding_digest="newer-binding";
  check(!await jump(a,digest) && detailCount()===fetched+1,"detail changed after listing");
  check(root.innerHTML.includes("Proposal changed") && !root.innerHTML.includes("rev-detail-title"),"stale detail notice");
  check(await jump(a),"legacy path-only navigation");
  a.revision.binding_digest=digest;
  check(!await api.openProposal(a.proposal.proposal_id,b.proposal.target_path),"reject wrong path");
  check(root.innerHTML.includes("Refresh the project map") && !root.innerHTML.includes("rev-detail-title"),"safe fallback");
  wrong=true;
  check(!await jump(a) && !root.innerHTML.includes("rev-detail-title"),"wrong detail ID");
  wrong=false;delay=true;
  const first=jump(a);
  await drain();
  check(await jump(b),"second jump");
  resolveDetail();
  check(!await first && root.innerHTML.includes('data-jump-file="blocked.py"'),"stale jump ignored");
  const switching=jump(a);
  await drain();
  leave();
  events["vibedoc:workspace-changed"]({detail:{workspace:{path:"/new-project"}}});
  resolveDetail();
  check(!await switching && active===projectTab && !root.innerHTML.includes("rev-detail-title"),"workspace changed");
  check(requests.every(([,method])=>!method||method==="GET"),"read-only navigation");
  log("ok");
})().catch(e=>log(e+" "+e.stack));
""")
