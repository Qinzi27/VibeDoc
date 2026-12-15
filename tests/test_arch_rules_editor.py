"""Drive the rule editor's rendered controls and the real rule storage client."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")

SETUP = r"""
const log = typeof print==="function" ? print : console.log;
function check(value,label){if(!value)throw new Error(label);}
const events=[], writes=[];
const window={dispatchEvent(event){events.push(event);}};
class CustomEvent { constructor(type,{detail}){this.type=type;this.detail=detail;} }
const path="/project", api="/api/workspace/project-map/rules";
const deny=(from,to)=>({kind:"deny",from,to}), allow=(from,to)=>({kind:"allow",from,to});
const record=(rules=[],revision="b")=>({ok:true,workspace_path:path,
  project_id:"a".repeat(64),revision:revision.repeat(64),rules});
const reply=(data,status=200)=>({ok:status===200,status,json:async()=>data});
let respond=body=>reply(record(body.rules,"c"));
async function fetch(url,options){
  check(url===api && options.method==="POST","editing must only write to local rule storage");
  const body=JSON.parse(options.body);
  writes.push(body);
  return respond(body);
}
const main="ui/main.ts", panel="ui/panel.ts", store="db/store.ts", net="api/index.ts", note="docs/intro.md";
const paths=[main,panel,store,net,note];
const links=[[main,net],[main,store],[panel,store],[store,main],[main,note,"doc_ref"],[main,panel]];
const side=(pairs,scope=paths)=>({
  files:scope.map(path=>({path,module_id:path.split("/")[0]})),
  edges:pairs.map(([from,to,kind="import"])=>({from,to,kind}))
});
function model(scope=paths,partial=false){
  const data=side(links.filter(([a,b])=>scope.includes(a)&&scope.includes(b)),scope);
  data.python={truncated:partial};
  const modules=new Map(), files=new Map(), groups=new Map();
  for (const f of data.files) {
    modules.set(f.module_id,{id:f.module_id,label:f.module_id});
    files.set(f.path,{...f,outgoing:new Map()});
  }
  for (const e of data.edges) {
    files.get(e.from).outgoing.set(e.to,e.kind);
    const from=files.get(e.from).module_id, to=files.get(e.to).module_id;
    if(from===to)continue;
    const key=JSON.stringify([from,to]);
    if(!groups.has(key))groups.set(key,{from,to,pairs:[]});
    groups.get(key).pairs.push(e);
  }
  return {data,modules,files,edges:[...groups.values()]};
}
"""

CONTROLS = r"""
const esc=s=>String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
const decode=s=>s.replace(/&quot;/g,'"').replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&amp;/g,"&");
let current=path, updates=0, selected=false;
const view=window.VibeMapRulesView.create(path,{esc,t:(zh,en)=>en,icon:()=>"",modName:m=>m.label,
  valid:()=>current===path,changed:()=>updates++});
function container(){
  return {isConnected:true,html:"",get innerHTML(){return this.html;},
    set innerHTML(value){
      this.html=value;
      this.rows=[...value.matchAll(/<label class="mr-target[^"]*">([\s\S]*?)<\/label>/g)]
        .map(m=>({textContent:decode(m[1].replace(/<[^>]+>/g,""))}));
      this.empty={hidden:true};
    },
    querySelectorAll(q){return q===".mr-target" ? this.rows : [];},
    querySelector(q){
      if(q==="[data-rule-empty]")return this.empty;
      if(q==="[data-rule-json]")return {select(){selected=true;}};
      return null;
    }};
}
let slot=container();
function show(saved=record(),project=model()){
  view.sync(project,saved);
  view.mount(slot);
}
const has=s=>slot.innerHTML.includes(s);
function button(op,id){
  const tag=[...slot.innerHTML.matchAll(/<button\b[^>]*>/g)].map(m=>m[0])
    .find(s=>s.includes('data-rule="'+op+'"') && (id==null || s.includes('data-id="'+esc(id)+'"')));
  check(tag,"missing button "+op);
  return {dataset:{rule:op,id},disabled:/\sdisabled\b/.test(tag),pressed:tag.includes('aria-pressed="true"')};
}
function click(op,id){
  const b=button(op,id);
  check(!b.disabled,"unexpected disabled button "+op);
  return slot.onclick({target:{closest:q=>q==="[data-rule]" ? b : null}});
}
function source(value){
  check(has("data-rule-source") && has('<option value="'+esc(value)+'"'),"missing source");
  slot.onchange({target:{dataset:{ruleSource:""},value}});
}
function target(id){
  const tag=[...slot.innerHTML.matchAll(/<input\b[^>]*>/g)].map(m=>m[0])
    .find(s=>s.includes('data-rule-target="'+esc(id)+'"'));
  check(tag,"missing target "+id);
  return {dataset:{ruleTarget:id},checked:tag.includes(" checked"),disabled:tag.includes(" disabled")};
}
function toggle(id){
  const el=target(id);
  check(!el.disabled,"unexpected disabled target");
  slot.onchange({target:el});
}
function input(field,value){
  check(has("data-rule-"+field),"missing input "+field);
  slot.oninput({target:{dataset:{[field==="json"?"ruleJson":"ruleFilter"]:""},value}});
}
function exported(){
  const m=slot.innerHTML.match(/<textarea\b[^>]*>([\s\S]*?)<\/textarea>/);
  check(m,"missing export");
  return JSON.parse(decode(m[1]));
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ArchitectureRuleEditorTests(unittest.TestCase):
    def run_case(self, code):
        modules = ["map-rules.js", "map-rules-view.js"]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "editor.js"
            script.write_text("\n".join([
                SETUP, *((UI / name).read_text(encoding="utf-8") for name in modules), CONTROLS,
                "(async()=>{", code, 'log("ok");})().catch(e=>log(e+" "+e.stack));',
            ]), encoding="utf-8")
            run = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "ok", run.stdout + run.stderr)

    def test_preview_and_saved_markers_stay_separate_until_acknowledged(self):
        self.run_case(r"""
show();
source("db"); toggle("ui");
check(target("ui").checked && has("1 new") && has('data-file="'+store+'"'),"directional preview");
source("ui"); toggle("db");
check(has("Draft preview") && has("3 new") && !has('data-rule-target="ui"'),"two sources");
check(!view.links.size && view.count===0 && view.violations===0 && writes.length===0,"no live changes");
click("source","db"); click("clear");
check(has("2 new") && !target("ui").checked,"clear this source only");
await click("save");
check(writes.length===1 && writes[0].rules.length===1 && writes[0].rules[0].from==="ui","save draft");
check(view.count===1 && view.violations===2 && view.links.size===1 &&
  view.links.has(JSON.stringify(["ui","db"])) && has('data-rule="locate"'),"one link, two file imports");
check(events.length===1 && events[0].type==="vibedoc:rules-changed" && events[0].detail.workspace===path &&
  updates===1 && button("save").disabled,"notify only acknowledged saves");
click("undo");
check(has("2 resolved") && view.violations===2 && writes.length===1,"restore is a preview");
click("discard");
check(has("Saved project") && button("save").disabled && view.violations===2,"discard restores last save");
""")

    def test_grouped_file_evidence_filters_without_erasing_violations(self):
        self.run_case(r"""
show(record([deny("ui","db"),deny("db","ui")]));
check(has("data-rule-files") && (slot.innerHTML.match(/data-rule="locate"/g)||[]).length===2,
  "two directions, one jump per module pair");
const output={}, hits={}, query=slot.querySelector.bind(slot);
slot.querySelector=k=>k==="[data-rule-results]" ? output : k==="[data-rule-hits]" ? hits : query(k);
const searchFiles=value=>slot.oninput({target:{value,dataset:{ruleFiles:""}}});
searchFiles("PANEL Store");
check(output.innerHTML.includes(panel) && !output.innerHTML.includes(main) && hits.textContent==="1",
  "match both file paths in the same direction");
searchFiles("missing");
check(output.innerHTML.includes("No matching files") && hits.textContent==="0","empty search");
searchFiles("");
check(hits.textContent==="3" && view.violations===3 && !writes.length,"the preview does not change");
""")

    def test_current_imports_exclude_docs_and_internal_links_and_filter_keeps_selection(self):
        self.run_case(r"""
show(); source("ui");
click("baseline");
check(button("allow").pressed && target("api").checked && target("db").checked &&
  !target("docs").checked && has("2 / 128") && has("0 violating imports"),"current static peers only");
input("filter","DB");
check(slot.rows.filter(r=>!r.hidden).length===1 && slot.empty.hidden,"case insensitive destination filter");
input("filter","nowhere");
check(!slot.empty.hidden && target("api").checked,"filter never drops selections");
input("filter",""); toggle("db");
check(has("Outside allow list") && has("2 new"),"allow only api");
click("deny");
check(button("deny").pressed && has("1 new") && has("Denied"),"mode change");
click("undo");
check(button("allow").pressed && has("2 new") && !target("db").checked,"undo one edit");
check(!writes.length && !events.length,"preview only");
""")

    def test_export_import_invalid_data_and_escaped_names(self):
        self.run_case(r"""
show(record([deny("ui","api")]));
toggle("db"); click("exchange"); click("select");
check(selected && exported().length===2 && exported().every(r=>r.kind==="deny"),"export current draft");
for(const raw of ["not-json", "null", JSON.stringify([deny("ui","db"),allow("ui","api")]),
   JSON.stringify([deny("ui","db"),deny("ui","db")]), JSON.stringify([deny("ui","ui")]),
   JSON.stringify(Array.from({length:129},(_,i)=>deny("ui","peer"+i)))]){
  input("json",raw); click("import");
  check(has("data-rule-json") && has("2 / 128") && has("3 violating imports") && !writes.length,
    "reject invalid replacement without changing draft");
}
const strange='mod/</textarea><img src="x">';
input("json",JSON.stringify([allow("ui","api"),deny(strange,"db")])); click("import");
check(!has("data-rule-json") && has("Out of scope") && has("2 new") && has("1 resolved"),"replace preview");
click("exchange");
check(exported()[1].from===strange && !has("<img") && has("&lt;img"),"escape and retain exact JSON");
click("exchange"); click("undo");
check(has("3 violating imports") && !has("Out of scope") && !writes.length,"undo entire replacement");
""")

    def test_removed_imported_source_cannot_remain_selected_internally(self):
        self.run_case(r"""
show(record([deny("ui","api")]));
for(const op of ["discard","uncheck"]){
  click("exchange");
  input("json",JSON.stringify([deny("unknown","db")]));
  click("import");
  check(has('value="unknown" selected') && target("db").checked,"out-of-scope source selected");
  if(op==="discard")click("discard");
  else toggle("db");
  check(has('value="ui" selected') && !has('data-rule-target="ui"'),"reset missing source "+op);
  toggle("db"); click("exchange");
  const rows=exported();
  check(rows.some(r=>r.to==="db") && rows.every(r=>r.from==="ui"),"edit uses visible source "+op);
  click("exchange"); click("discard");
}
check(!writes.length,"draft only");
""")

    def test_scope_refresh_retains_draft_and_suppresses_incomplete_baselines(self):
        self.run_case(r"""
const saved=record([deny("ui","db")]);
show(saved);
source("ui"); toggle("api");
show(saved,model([main,net,note]));
check(has("Draft preview") && target("db").checked && has("Out of scope") && has("1 new"),"narrow scope");
show(saved,model(paths,true));
check(view.partial && has("Incomplete scan") && !has('data-rule="baseline"') && !has("1 new") &&
  has('data-file="'+net+'"'),"retain evidence but never derive a baseline from partial data");
show(saved);
check(!view.partial && target("db").checked && target("api").checked && has("3 violating imports") &&
  view.violations===2 && !writes.length,"full scope restores saved and draft independently");
show(null);
check(has("Saving is paused") && button("save").disabled && view.count===undefined &&
  !view.links.size,"keep draft when rule store is unavailable");
click("exchange");
check(exported().length===2,"draft still exportable");
""")

    def test_conflict_refresh_preserves_draft_until_discard_and_explicit_retry(self):
        self.run_case(r"""
show(); source("ui"); toggle("db");
respond=()=>reply({},409);
await click("save");
check(button("save").disabled && target("db").disabled && has("Saving is paused") &&
  !events.length && writes.length===1,"conflict pauses edits with no automatic retries");
click("exchange");
const backup=exported();
check(backup.length===1 && backup[0].to==="db","conflicting draft recoverable");
const fresh=record([deny("db","ui")],"d");
show(fresh);
check(button("save").disabled && target("db").checked && view.violations===1,"do not silently rebase");
click("discard"); show(fresh);
click("exchange"); input("json",JSON.stringify(backup)); click("import");
check(writes.length===1,"replacement still unsaved");
respond=body=>reply(record(body.rules,"e"));
await click("save");
check(writes.length===2 && writes[1].revision===fresh.revision && events.length===1 &&
  view.violations===2,"manual retry uses refreshed revision");
""")

    def test_failed_save_and_detached_view_cannot_publish_an_unacknowledged_draft(self):
        self.run_case(r"""
show(); source("ui"); toggle("db");
respond=()=>reply({},500);
await click("save");
check(has("Save failed") && target("db").checked && !button("save").disabled &&
  view.count===0 && !events.length,"failed save keeps draft");
respond=()=>reply(record([],"c"));
await click("save");
check(has("Save failed") && view.count===0 && !events.length,"mismatched acknowledgement");
current="/other";
await click("save");
check(writes.length===2 && !events.length,"inactive workspace");
current=path;
let finish;
respond=body=>new Promise(resolve=>{finish=()=>resolve(reply(record(body.rules,"d")));});
const pending=click("save");
check(button("save").disabled && target("db").disabled && view.count===0,"waiting for acknowledgement");
const previous=slot;
slot=container(); view.mount(slot);
previous.onchange({target:{dataset:{ruleTarget:"api"}}});
finish(); await pending;
check(!target("api").checked && view.count===1 && writes.length===3 && events.length===1,"remount during save");
""")

    def test_link_focus_and_older_refresh_do_not_overwrite_a_successful_save(self):
        self.run_case(r"""
show();
view.choose("db","ui"); view.mount(slot);
check(has('value="db" selected') && has("mr-pick") && !target("ui").checked &&
  !writes.length && button("save").disabled,"following a link must never create a rule");
toggle("ui"); await click("save");
view.sync(model(),undefined); view.mount(slot);
check(target("ui").checked && view.violations===1 && has("Saved project"),"ignore pre-save fetch");
const detached=slot;
slot=container(); view.mount(slot);
detached.onchange({target:{dataset:{ruleTarget:"api"}}});
view.mount(slot);
check(button("save").disabled && !target("api").checked,"old event listeners are inert");
""")

    def test_git_uses_saved_rules_and_links_only_files_with_a_diff(self):
        self.run_case(r"""
const report={files:[{path:main},{path:panel}],architecture:{status:"ok",
  before:side([[main,net],[panel,net]]),after:side([[main,store],[panel,net]])}};
show(record([deny("ui","api"),deny("ui","db")]));
source("ui"); click("clear");
const result=view.compare(report);
check(result.includes("1 new · 1 resolved · 1 existing") && result.includes("mr-compare") &&
  result.includes('data-archfile="'+main+'"') && result.includes('data-archfile="'+panel+'"') &&
  !result.includes('data-archfile="'+store+'"') && !result.includes('data-rule="locate"'),"saved rule evidence");
report.architecture.status="incomplete";
check(view.compare(report).includes("comparison paused") && !writes.length,"incomplete git comparison");
""")
