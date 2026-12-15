"""Drive the Git tab with synthetic HTTP responses and a small event target."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ui" / "map-git.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

HARNESS = r"""
const log = typeof print === "function" ? print : console.log;
function check(test, message) { if (!test) throw Error(message); }
const workspace="/demo", binding="r1&x", code='src/猫 & "<img>.py', notes="notes.txt";
const report = {status:"ok", binding, head:"0123456789", impact_status:"ok", files:[
  {path:notes, added:0, removed:1, protected:[], status:"removed"},
  {path:code, added:2, removed:1, protected:["LOCK"], status:"modified", analysis:{
    status:"ok", functions:[{name:"to_tal",status:"modified",before_line:3,after_line:6}],
    callers:[{source:"<script>",caller:"submit",callee:"total",target:code,status:"unchanged"}],
    calls:[],imports:[]}}
]};
const state={}, list={querySelectorAll(){return [];},querySelector(){return null;}}, pane={};
const input={value:"",addEventListener(k,f){this[k]=f;}};
const root={isConnected:true,addEventListener(k,f){this[k]=f;},
  querySelector(k){return {".pm-list":list,".pm-git-detail":pane,input}[k];},
  querySelectorAll(){return [];}
};
const jumps=[], requests=[];
const window={VibeReviewCompare:{
  render(detail,en,options){check(en && options.git,"Git labels");return detail.base_text;},
  bind(el){check(el===pane,"bind comparison inside detail");},
  focusLine(el,side,n,btn){check(el===pane && btn.dataset.gitSide===side,"focus origin");jumps.push([side,n]);}
}};
const response=data=>({ok:true,json:async()=>({ok:true,workspace_path:workspace,...data})});
const detail=path=>({status:"ok",binding,path,detail:{base_text:path===code?"OLD_CODE":"OLD_NOTES"}});
let summary=report, read=path=>response(detail(path)), post;
async function fetch(url, opts){
  requests.push([url,opts.method||"GET"]);
  if(opts.method==="POST")return post(url, JSON.parse(opts.body));
  if(!url.includes("&path="))return response(summary);
  return read(decodeURIComponent(url.split("&path=")[1]));
}
const mount=snapshot=>window.VibeMapGit.mount(root,{path:workspace,repo:true,en:true,state,currentFile:notes,valid:()=>true,snapshot});
const setTimeout=fn=>fn(),clearTimeout=()=>{};
async function flush(){for(let i=0;i<12;i++)await Promise.resolve();}
async function click(dataset){root.click({target:{closest(){return {dataset};}}});await flush();}
"""

RESTORE = r"""
const endpoint="/api/workspace/project-map/git/", posts=[], reviews=[];
const snapshot={path:code,binding,preview_digest:"preview-digest"};
const previewData={...snapshot,detail:{base_text:"SAVED",candidate_text:"RESTORED"}};
const created={...snapshot,proposal_id:"proposal-17",revision_binding:"revision-27"};
let draft=false, reply=url=>response(url===endpoint+"preview"?previewData:created);
window.VibeDocHost={hasUnsavedDraft:()=>draft};
window.VibeReview={async openProposal(...args){reviews.push(args);return false;}};
post=(url,body)=>{posts.push({url,body});return reply(url);};
read=path=>{
  const data=detail(path);
  if(path===code)data.detail.groups=[1,2].map(id=>({
    id,protected:id===1?["LOCK"]:[],added:1,removed:1,
    parts:[{added:1,removed:1,after_line:id,before_line:id,excerpt:"<img> & "+id}]
  }));
  return response(data);
};
// Build fresh controls from each render so detached click handlers can be tested.
const button=()=>({focus(){},click(){if(!this.disabled)return this.onclick();}});
let boxes, pick, preview, reset, kept, msg, original, history, slot, submit, back, note;
window.VibeReviewCompare.render=(data,en,opts)=>opts.preview?data.candidate_text:data.base_text;
window.VibeReviewCompare.bind=el=>{
  if(el===pane){
    boxes=[...pane.innerHTML.matchAll(/data-keep="(\d+)"([^>]*)>/g)]
      .map(([,keep,attrs])=>({dataset:{keep},checked:attrs.includes("checked")}));
    preview=button();reset=button();kept={};msg={};original={};history={};
    pick={addEventListener(k,fn){this[k]=fn;},querySelectorAll:()=>boxes,
      querySelector:k=>({"[data-preview]":preview,"[data-reset]":reset,"[data-kept]":kept,'[role="status"]':msg})[k]};
    slot={scrollIntoView(){}};
    pane.querySelector=k=>({".pm-git-selection":pick,".pm-git-original":original,
      ".pm-git-history":history,".pm-git-preview":slot,"[data-back]":slot.innerHTML?back:null})[k];
  }else{
    check(el===slot && slot.innerHTML.includes("data-propose") && slot.innerHTML.includes("data-proposal-note"),
          "proposal button and dedicated status in preview");
    submit=button();back=button();note={};
    slot.querySelector=k=>({"[data-propose]":submit,"[data-back]":back,"[data-proposal-note]":note})[k];
  }
};
function toggle(i){boxes[i].checked=!boxes[i].checked;pick.change();}
state.path=code;
await mount();
"""

DEFINITIONS = r"""
// Read the version and path from rendered controls, including escaped attribute text.
function symbol(html, name) {
  const match=[...html.matchAll(/data-git-name="([^"]+)"\s+data-git-path="([^"]+)" data-git-snapshot="(\w+)"/g)]
    .find(row=>row[1]===name);
  check(match,"missing source link for "+name);
  const gitPath=match[2].replace(/&quot;/g,'"').replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&amp;/g,"&");
  const region={},panel={isConnected:true,querySelector:()=>region,scrollIntoView(){this.scrolled=true;}};
  const btn={dataset:{gitName:name,gitPath,gitSnapshot:match[3]},isConnected:true,
    closest:k=>k==="button"?btn:{querySelector:()=>panel},
    setAttribute(k,v){this[k]=v;},focus(){this.focused=true;}};
  return {btn,region,panel,open:()=>root.click({target:btn})};
}
const definition=(body,extra={})=>response({...body,start_line:13,end_line:68,
  lines:["def run():", "    return '<script>&'"],truncated:true,...extra});
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class GitMapUiTests(unittest.TestCase):
    def run_view(self, case):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "git-view.js"
            script.write_text("\n".join([
                HARNESS, SCRIPT.read_text(encoding="utf-8"), "(async()=>{", case,
                'log("ok");})().catch(e=>log(String(e)+" "+e.stack));',
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
            self.assertEqual(result.stdout.strip(), "ok", result.stdout + result.stderr)

    def test_filter_file_or_function_escape_and_focus_both_sides(self):
        self.run_view(r"""
await mount();
check(pane.innerHTML.includes("OLD_NOTES") && !list.innerHTML.includes("<img>"),"current file");
check(root.innerHTML.includes('data-git-filter="functions"'),"functions button");
await click({gitFilter:"functions"});
check(!list.innerHTML.includes(notes) && pane.innerHTML.includes("OLD_CODE"),"function filter");
check(pane.innerHTML.includes("LOCK") && pane.innerHTML.includes("&lt;script&gt;") &&
      pane.innerHTML.includes("&quot;&lt;img&gt;") && !pane.innerHTML.includes("<img>"),"escaped change and caller");
for(const [,side,n] of pane.innerHTML.matchAll(/data-git-side="(\w+)" data-line="(\d+)"/g)){
  await click({gitSide:side,line:n});
}
check(JSON.stringify(jumps)==='[["before",3],["after",6]]',"line navigation");
check(requests.every(([url,method])=>method==="GET" && url.startsWith("/api/workspace/project-map/git?scope=repo")) &&
      requests[2][0].endsWith("&binding=r1%26x&path="+encodeURIComponent(code)),"bound read-only request");
input.value="missing";input.input();await flush();
check(!pane.innerHTML && list.innerHTML.includes("No matching"),"clear unrelated detail");
input.value="SRC TOTAL";input.input();await flush();
check(state.path===code && pane.innerHTML.includes("OLD_CODE"),"combined path and function search");
input.keydown({key:"Escape",preventDefault(){}});await click({gitFilter:"all"});
check(state.query==="" && list.innerHTML.includes(notes),"reset filters");
await click({gitFilter:"guarded"});
check(!list.innerHTML.includes(notes) && list.innerHTML.includes("LOCK"),"protected only");
""")

    def test_heatmap_summary_is_reused_without_reordering_or_skipping_revalidation(self):
        self.run_view(r"""
const snapshot={...report,workspace_path:workspace,files:Object.freeze([...report.files])};
state.path=code;
await mount(snapshot);
check(requests.length===1 && requests[0][0].endsWith("&binding=r1%26x&path="+encodeURIComponent(code)) &&
  pane.innerHTML.includes("OLD_CODE"),"open exact heatmap file against the same snapshot");
read=path=>response({...detail(path),binding:"changed"});
await mount(snapshot);
check(pane.innerHTML.includes("Refresh") && !pane.innerHTML.includes("OLD_CODE"),"revalidate after a change");
for(const patch of [{workspace_path:"/new"},{binding:""},{binding:undefined},{status:"stale"}]){
  await mount({...snapshot,...patch});
  check(root.innerHTML.includes("Refresh") && !root.innerHTML.includes("01234567"),"reject stale summary");
}
check(requests.length===2,"no requests with an invalid snapshot");
""")

    def test_history_drill_down_binds_both_commits_and_disables_live_actions(self):
        self.run_view(r"""
const history={before:"a".repeat(40),after:"b".repeat(40)};
const snapshot={...report,workspace_path:workspace,head:history.after,history};
snapshot.files.find(f=>f.path===code).at_risk=[
  {source:"<script>.py",caller:"run",target:code,callee:"old_function"}];
state.path=code;
read=path=>response({...detail(path),history,detail:{base_text:"old",candidate_text:"new",groups:[{}]}});
window.VibeReviewCompare.render=(detail,en,options)=>{
  check(en && options.git && !options.preview && options.commits.join(":")==="aaaaaaaa:bbbbbbbb","diff sides");
  return detail.base_text+" → "+detail.candidate_text;
};
await mount(snapshot);
const html=root.innerHTML+pane.innerHTML;
check(requests.length===1 && requests[0][0]==="/api/workspace/project-map/git?scope=repo&before="+
      history.before+"&after="+history.after+"&binding=r1%26x&path="+encodeURIComponent(code),"exact commits");
check(html.includes("Read only") && html.includes("old → new") && html.includes("old_function")
  && html.includes("submit") && html.includes("&lt;script&gt;.py"),"preserve escaped history and risk summary");
for (const token of ["HEAD","Saved","working tree","data-keep","data-git-name","data-preview","data-propose",
                     "restore","<script>"]) check(!html.includes(token),"historical UI must omit "+token);
check(pane.innerHTML.includes("aaaaaaaa L3") && pane.innerHTML.includes("bbbbbbbb L6"),"function row labels");
await click({gitName:"run",gitSnapshot:"saved",gitPath:code});
await click({gitSide:"before",line:"3"});
await click({gitSide:"after",line:"6"});
check(JSON.stringify(jumps)==='[["before",3],["after",6]]',"local side-by-side navigation");
await click({gitFile:"1"});
check(requests.length===2 && requests.every(([url,method])=>method==="GET" &&
  url.includes("&before="+history.before+"&after="+history.after)),"no live source access when selecting files");
""")

    def test_history_drops_unbound_misordered_and_malformed_results(self):
        self.run_view(r"""
const history={before:"a".repeat(64),after:"a".repeat(8)+"b".repeat(56)};
const snapshot={...report,workspace_path:workspace,head:history.after,history};
for(const pair of [{before:"HEAD",after:history.after},{...history,after:"<img>"},
                  {before:history.after,after:history.after},{...history,after:"c".repeat(64)}]){
  await mount({...snapshot,history:pair});
  check(root.innerHTML.includes("unavailable") && !root.innerHTML.includes("<img>"),"reject invalid endpoints");
}
check(!requests.length,"invalid endpoints are never requested");
for (const pair of [undefined,{before:history.after,after:history.before},{...history,before:"c".repeat(64)}]){
  read=path=>response({...detail(path),history:pair});
  await mount(snapshot);
  check(pane.innerHTML.includes("unavailable") && !pane.innerHTML.includes("OLD_NOTES") &&
    !pane.innerHTML.includes("HEAD"),"stale commit pair hidden");
}
read=path=>response({...detail(path),history});
await mount(snapshot);
check(root.innerHTML.includes("aaaaaaaaa") && root.innerHTML.includes("aaaaaaaab") &&
  pane.innerHTML.includes("OLD_NOTES"),"disambiguate equal short hashes");
""")

    def test_removed_definitions_use_head_links_only_for_confirmed_risks(self):
        self.run_view(DEFINITIONS + r"""
const file=report.files.find(f=>f.path===code), peer='shop/<cart>.py';
file.at_risk=[{source:peer,caller:"checkout",target:code,callee:"retired"}];
file.at_risk_truncated=true;
state.path=code;
await mount();
const html=pane.innerHTML;
check(html.includes('class="pm-git-relation pm-git-risk" open') && html.includes("Cross-file calls to check")
  && html.includes("Showing first 1 only") && html.includes("removed since HEAD") && html.includes("unchanged callers")
  && !html.includes("<cart>"),"expanded escaped warning for a removal from HEAD");
let request;
post=(url,body)=>{request={url,body};return definition(body);};
for(const [name,path] of [["checkout",peer],["retired",code]]){
  const item=symbol(html,name);
  await item.open();
  const {url,body}=request;
  check(url.endsWith("/definition") && body.name===name && body.path===path &&
    body.side==="head" && body.binding===binding && item.region.innerHTML,"bound HEAD excerpt");
}
summary={...report,impact_status:"partial"};
await mount();
check(!pane.innerHTML.includes("Cross-file calls to check"),"partial graph");
summary=report;
file.analysis.status="error";
await mount();
check(!pane.innerHTML.includes("Cross-file calls to check"),"unparsed file");
""")

    def test_two_hop_paths_prioritize_cross_file_calls_and_mark_truncation(self):
        self.run_view(r"""
const a=report.files.find(f=>f.path===code).analysis;
state.path=code;
a.indirect=[
  {source:code, caller:"local", via_path:code, via:"subtotal", target:code, callee:"to_tal", status:"removed"},
  {source:code, caller:"render", via_path:'shop/"<img>.py', via:"<b>", target:code, callee:"to_tal", status:"added"}
];
a.indirect_truncated=true;
await mount();
const section=pane.innerHTML.split("Two-hop callers")[1].split("</details>")[0];
check(section.includes("Showing first 2 only") && section.indexOf("render")<section.indexOf("local"),"cross-file priority");
check(section.includes("Added") && section.includes("Removed") && section.includes("shop/&quot;&lt;img&gt;.py")
  && !section.includes("<img>") && !section.includes("<b>"),"escaped intermediate symbol and file");
check(section.indexOf("render")<section.indexOf("&lt;b&gt;") && section.indexOf("&lt;b&gt;")<section.indexOf("to_tal")
  && section.split("→").length===5,"two directed hops for each path");
a.indirect=[];
await mount();
check(pane.innerHTML.includes("Project path limit reached"),"zero returned paths may still be truncated");
a.indirect_truncated=false;
await mount();
check(!pane.innerHTML.includes("Two-hop callers"),"empty complete list hidden");
""")

    def test_late_or_unbound_details_never_replace_current_selection(self):
        self.run_view(r"""
await mount();
let release;
read=path=>path===code ? new Promise(resolve=>release=resolve) : response(detail(path));
const ids=[...list.innerHTML.matchAll(/data-git-file="(\d+)"/g)].map(m=>m[1]);
await click({gitFile:ids[0]});
await click({gitFile:ids[1]});
release(response(detail(code)));await flush();
check(pane.innerHTML.includes("OLD_NOTES") && !pane.innerHTML.includes("OLD_CODE"),"stale response");
for(const patch of [{binding:"other"},{path:notes},{workspace_path:"/new"}]){
  read=path=>response({...detail(path),...patch});
  await click({gitFile:ids[0]});
  check(pane.innerHTML.includes("Refresh") && !pane.innerHTML.includes("OLD_CODE"),"mismatched snapshot");
  await click({gitFile:ids[1]});
}
""")

    def test_clean_tree_unavailable_git_and_partial_analysis(self):
        self.run_view(r"""
for(const [result,msg] of [[{...report,files:[]},"No file changes"],[{status:"no_head"},"initial commit"],
                            [{status:"not_repo"},"Git repository"],[{status:"no_git"},"Local Git"]]){
  summary=result;await mount();
  check(root.innerHTML.includes(msg),"missing state "+msg);
}
check(requests.length===4,"no detail requests");
summary={...report,impact_status:"partial",skipped:1};
await mount();
check(root.innerHTML.includes("Partial Python index") && root.innerHTML.includes("Skipped 1"),"coverage warning");
""")

    def test_restore_requires_preview_and_opens_exact_revision_once_created(self):
        self.run_view(RESTORE + r"""
check(boxes.length===2 && boxes.every(c=>c.checked) && preview.disabled && reset.disabled,"keep all by default");
check(pane.innerHTML.includes("&lt;img&gt; &amp; 2") && !pane.innerHTML.includes("data-propose"),"escaped groups, no proposal");
toggle(1);
check(!posts.length && kept.textContent==="1 / 2","selection only");
const pending=preview.onclick();
await preview.onclick();
await pending;
function checkRequest(index,stage){
  const {url,body}=posts[index];
  check(url===endpoint+stage && body.scope==="repo" && body.path===code && body.binding===binding &&
        JSON.stringify(body.restore)==="[2]","bound selection for "+stage);
  check(Object.keys(body).length===(index?5:4) && body.preview_digest===(index?snapshot.preview_digest:undefined),
        "only proposal sends preview digest, neither sends source");
}
check(posts.length===1 && original.hidden && slot.innerHTML.includes("RESTORED") && !reviews.length,"preview only");
checkRequest(0,"preview");
draft=true;await submit.click();
check(note.textContent.includes("draft") && posts.length===1,"draft blocks proposal");
draft=false;
const creating=submit.onclick();
check([submit,back,reset,...boxes].every(c=>c.disabled),"lock selection during creation");
await submit.onclick();
await creating;
checkRequest(1,"proposal");
const expected=[created.proposal_id,code,created.revision_binding];
check(posts.length===2 && JSON.stringify(reviews)===JSON.stringify([expected]),"one pinned handoff on double click");
await submit.click();
check(posts.length===2 && JSON.stringify(reviews)===JSON.stringify([expected,expected]),"retry review without recreating");
""")

    def test_restore_selection_change_and_navigation_invalidate_preview(self):
        self.run_view(RESTORE + r"""
toggle(1);
let release;
reply=()=>new Promise(resolve=>release=resolve);
const pending=preview.click();
toggle(0);
release(response(previewData));await pending;
check(!slot.innerHTML && !original.hidden && !preview.disabled,"late preview after selection change");
reply=()=>response(previewData);
await preview.click();
check(JSON.stringify(posts[1].body.restore)==="[1,2]" && original.hidden,"preview current selection");
const oldSubmit=submit;
toggle(0);
await oldSubmit.onclick();
check(!slot.innerHTML && !original.hidden && posts.length===2,"old preview cannot propose changed selection");
await preview.click();
await click({gitSide:"before",line:"3"});
check(!slot.innerHTML && !original.hidden && jumps.length===1,"line navigation returns to original comparison");
await click({gitFile:"1"});
check(pane.innerHTML.includes("view only") && !boxes.length,"removed file has no restore controls");
await click({gitFile:"0"});
check(boxes[0].checked && !boxes[1].checked && !slot.innerHTML,"file remembers selection but not preview");
await preview.click();
reset.click();await submit.onclick();
check(boxes.every(c=>c.checked) && preview.disabled && !slot.innerHTML && posts.length===4,"reset invalidates proposal");
""")

    def test_restore_rejects_stale_or_incomplete_responses_and_late_handoff(self):
        self.run_view(RESTORE + r"""
const conflict={ok:false,status:409,json:async()=>({ok:false})};
toggle(1);
for(const result of [conflict,...[{workspace_path:"elsewhere"},{path:notes},{binding:"other"},{preview_digest:""}]
                    .map(patch=>response({...previewData,...patch}))]){
  reply=()=>result;await preview.click();
  check(!slot.innerHTML && !original.hidden && msg.textContent.includes("Refresh"),"unbound preview");
}
reply=()=>response(previewData);await preview.click();
for(const result of [conflict,response({...created,preview_digest:"wrong"}),response({...created,revision_binding:""})]){
  reply=()=>result;await submit.click();
  check(note.textContent.includes("Refresh") && !reviews.length,"never open stale or unpinned proposal");
}
let release;
reply=()=>new Promise(resolve=>release=resolve);
const pending=submit.click();
await click({gitFile:"1"});
release(response(created));await pending;
check(!reviews.length && pane.innerHTML.includes("OLD_NOTES"),"late proposal cannot navigate away from another file");
""")

    def test_restore_impact_uses_selection_and_its_own_line_navigation(self):
        self.run_view(RESTORE + DEFINITIONS + r"""
const peer="ui.py", risk={source:peer,caller:"checkout",target:code,callee:"retired"};
const analysis={status:"ok", functions:[{name:"price",status:"modified",before_line:6,after_line:4}],
  callers:[{...risk,status:"removed"}],calls:[],imports:[],
  indirect:[{source:peer,caller:"render",via_path:code,via:"invoice",target:code,callee:"price",status:"added"}]};
previewData.impact={status:"ok",analysis,at_risk:[risk],at_risk_truncated:true};
toggle(1);
await preview.click();
const html=slot.innerHTML;
check(history.hidden && html.includes("Restore impact") && !html.includes("to_tal"),"hide full Git impact");
check(html.includes("Cross-file calls to check") && html.includes("Showing first 1 only"),"risk and cap");
window.VibeReviewCompare.focusLine=(el,side,n)=>{check(el===slot,"preview panel");jumps.push([side,n]);};
for(const [,gitSide,line] of html.matchAll(/data-git-side="(\w+)" data-line="(\d+)" data-preview-line/g)){
  await click({gitSide,line,previewLine:""});
}
check(JSON.stringify(jumps)==='[["before",6],["after",4]]' && slot.innerHTML===html &&
  !boxes[1].checked && original.hidden && posts.length===1,"navigation keeps selection and preview");
reply=()=>definition(posts.at(-1).body);
for(const [name,file,side] of [["retired",code,"saved"],["checkout",peer,"saved"],["render",peer,"saved"],
                                ["invoice",code,"proposed"],["price",code,"proposed"]]){
  const item=symbol(html,name);
  await item.open();
  const {body,url}=posts.at(-1);
  check(url===endpoint+"definition" && body.name===name && body.path===file && body.side===side,"snapshot "+name);
  check(side==="proposed"?body.preview_digest===snapshot.preview_digest && JSON.stringify(body.restore)==="[2]":
    !("preview_digest" in body || "restore" in body),"only candidate links send restore IDs and digest");
}
reply=()=>definition(posts.at(-1).body,{preview_digest:"changed"});
const mismatch=symbol(html,"price");
await mismatch.open();
check(mismatch.region.textContent.includes("Refresh") && !mismatch.region.innerHTML,"stale proposed excerpt");
back.click();
check(!history.hidden && !slot.innerHTML && mismatch.panel.hidden,"restore full Git view");
reply=()=>response({...previewData,impact:{...previewData.impact,status:"partial"}});
await preview.click();
check(slot.innerHTML.includes("Analysis incomplete") && !slot.innerHTML.includes("Cross-file calls to check"),
      "partial graph must not claim broken callers");
""")

    def test_definition_versions_escaped_excerpt_and_keyboard_close(self):
        self.run_view(DEFINITIONS + r"""
const a=report.files.find(f=>f.path===code).analysis;
a.calls=[{source:code,caller:"old",target:"lib.py",callee:"legacy",status:"removed"}];
state.path=code;await mount();
post=(url,body)=>{
  check(url.endsWith("/definition") && body.scope==="repo" && body.binding===binding,"bound definition");
  check(body.name==="old"?body.path===code && body.side==="head":
        body.name==="submit" && body.path==="<script>" && body.side==="saved","version by relation");
  return definition(body);
};
const old=symbol(pane.innerHTML,"old"), saved=symbol(pane.innerHTML,"submit");
await old.open();
check(old.panel.innerHTML.includes("HEAD") && !old.panel.innerHTML.includes("<img>"),"HEAD escaped path");
check(old.region.innerHTML.includes("&lt;script&gt;&amp;") && !old.region.innerHTML.includes("<script>") &&
  old.region.innerHTML.includes("13") && old.region.innerHTML.includes("14") && old.region.innerHTML.includes("L68"),
  "escaped and numbered truncated excerpt");
await saved.open();
check(old.panel.hidden && old.btn["aria-expanded"]==="false" && saved.btn["aria-expanded"]==="true" &&
  saved.panel.innerHTML.includes("Saved") && !saved.panel.innerHTML.includes("<script>"),"only current excerpt visible");
root.keydown({target:saved.btn,key:"Escape",preventDefault(){},stopPropagation(){}});
check(saved.panel.hidden && saved.btn.focused && !saved.panel.innerHTML,"escape closes and returns focus");
""")

    def test_stale_missing_and_late_definitions_never_show_source(self):
        self.run_view(DEFINITIONS + r"""
state.path=code;await mount();
for(const change of [{workspace_path:"other"},{binding:"other"},{side:"head"},{path:notes},{name:"other"}]){
  post=(url,body)=>definition(body,change);
  const item=symbol(pane.innerHTML,"submit");await item.open();
  check(item.region.textContent.includes("Refresh") && !item.region.innerHTML,"reject mismatched definition");
}
post=()=>({ok:false,status:404,json:async()=>({ok:false})});
const absent=symbol(pane.innerHTML,"submit");await absent.open();
check(absent.region.textContent.includes("definition") && !absent.region.innerHTML && absent.panel.scrolled,
      "missing definition shows an error without substituting another version");
let release;
post=(url,body)=>new Promise(resolve=>release=()=>resolve(definition(body)));
const late=symbol(pane.innerHTML,"submit"), pending=late.open();
await click({gitFile:"1"});
release();await pending;
check(late.panel.hidden && !late.region.innerHTML && !late.panel.scrolled && pane.innerHTML.includes("OLD_NOTES"),
      "late reply dropped after navigation");
""")
