"""Exercise the production project map and SVG module view via their DOM events."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
RUNTIME = str(JSC) if JSC.is_file() else shutil.which("node")

HARNESS = r"""
function check(condition, why) { if (!condition) throw new Error(why); }
const log = typeof print === "function" ? print : console.log;
const events = {}, listeners = {}, requests = [], jumps = [], proposals = [];
const body = {}, results = {}, stage = {scrollTop:0};
const root = {
  clientWidth:850,
  addEventListener(name, listener){listeners[name]=listener;},
  setAttribute(k,v){this[k]=v;},
  closest(key){return key===".main-stage" ? stage : null;},
  set innerHTML(markup){
    this.markup=markup; results.innerHTML=""; results.hidden=true; body.hidden=false;
  },
  get innerHTML(){return this.markup;},
  querySelector(key){
    if(key===".pm-body") return body;
    if(key===".pm-results") return results;
    if(key===".pm-results button") return buttons(results.innerHTML)[0];
    return null;
  },
  querySelectorAll(key){return key.includes("[data-module]") ? buttons(this.markup).filter(b=>b.dataset.module) : [];}
};
const document = {getElementById:key=>key==="view-project" ? root : null};
// Read button IDs from the actual renderer. Dispatch a child click through the
// delegated handler, so a typo in a data attribute cannot produce a false pass.
function buttons(markup) {
  return Array.from(markup.matchAll(/<button\b[^>]*\bdata-(\w+)="([^"]*)"[^>]*>/g), match=>{
    const value=match[2].replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&quot;/g,'"')
      .replace(/&#39;/g,"'").replace(/&amp;/g,"&");
    const btn={dataset:{[match[1]]:value},disabled:/\sdisabled\b/.test(match[0]),
      pressed:match[0].includes('aria-pressed="true"'),
      closest(k){return k===".pm-overview" && match[0].includes("mg-node") ? {} : null;},
      focus(){},click(){return listeners.click({target:{closest:k=>k==="button" ? btn : null}});}};
    return btn;
  });
}
function click(key,value){
  const button=buttons(results.hidden ? root.innerHTML : results.innerHTML).find(b=>b.dataset[key]===value);
  check(button && !button.disabled, "missing control "+key+" "+value);
  return button.click();
}
const input={matches:k=>k===".pm-search input"};
function search(query){input.value=query;listeners.input({target:input});}
function keypress(key){listeners.keydown({key,target:input,preventDefault(){}});}
async function drain(){for(let n=0;n<24;n++) await Promise.resolve();}

const cli="cli/main.py", cart="billing/cart.py", price='rates/p"<img>&.py', base="rates/base.py";
const docs="README.md", workspace="/project";
const files=[cli,cart,price,base,docs].map(path=>({
  path, module_id:path.split("/")[0], module_label:path.split("/")[0],
  lines:40, language:path===docs ? "Markdown" : "Python"
}));
const data={
  ok:true, workspace_path:workspace, can_include_app:true, files,
  edges:[{from:docs,to:price,kind:"doc_ref"}],
  python:{
    scanned:4,
    files:[cli,cart,price,base].map((path,i)=>({
      path,digest:"hash"+i,functions:[{name:["run","total","discount","rate"][i],line:i+7}]
    })),
    imports:[{source:cli,target:cart},{source:cart,target:price},{source:price,target:base}],
    calls:[
      {source:cli,caller:"run",target:cart,callee:"total"},
      {source:cart,caller:"total",target:price,callee:"discount"},
      {source:price,caller:"discount",target:base,callee:"rate"}
    ]
  }
};
const queue=[
  {proposal_id:"pending",target_path:price,title:"Check <script>",queue:{bucket:"attention"}},
  {proposal_id:"ready",target_path:price,can_apply:true},
  {proposal_id:"done",target_path:cart,status:"applied"},
  {proposal_id:"closed",target_path:cli,status:"rejected"}
].map(p=>({current_revision:2,source_label:{en:"Human"},...p}));
let path=workspace, lang="en", currentData=data, draft=false, response="ok", delayed, unavailable=false;
const window={
  addEventListener(name,fn){events[name]=fn;},
  VibeI18n:{getLang:()=>lang},
  VibeDocHost:{
    getState:()=>({workspaceProfile:{path,name:"Project <img>"},currentFile:cli}),
    hasUnsavedDraft:()=>draft,
    openMapSource(...args){jumps.push(args);return response;}
  },
  VibeReview:{openProposal(...args){proposals.push(args);return true;}}
};
const reply=value=>({ok:true,json:async()=>value});
const gitUrl="/api/workspace/project-map/git?scope=";
let gitResponse;
async function fetch(url,opts){
  requests.push(url);
  check(!opts?.method || opts.method==="GET","must be read only");
  if(url==="/api/review/proposals") return unavailable ? {ok:false} : reply({ok:true,proposals:queue});
  check(url.startsWith("/api/workspace/project-map"),"unexpected URL "+url);
  if(url.startsWith(gitUrl)) return gitResponse;
  if(delayed) return delayed;
  return reply(currentData);
}
"""

HEAT_SETUP = r"""
const removed="legacy/deleted.py";
const changed=(path,extra={})=>({path,module_id:path.split("/")[0],status:"modified",added:2,
  removed:1,protected:[],at_risk:[],analysis:null,...extra});
const report={ok:true,workspace_path:workspace,status:"ok",head:"a".repeat(40),binding:"b".repeat(64),
  impact_status:"ok",skipped:0,files:[
    changed(price,{protected:["LOCK"],analysis:{status:"ok",callers:[{...data.python.calls[1],status:"unchanged"}]}}),
    changed(base),changed(removed,{status:"removed",added:0})
  ]};
const hotFiles=()=>buttons(root.innerHTML).map(b=>b.dataset.hotfile).filter(Boolean).sort();
const scans=()=>requests.filter(url=>url.startsWith(gitUrl));
gitResponse=reply(report);
"""

HEALTH_SETUP = HEAT_SETUP + r"""
// cart → price → base → cart spans two modules. The other three importers
// put billing exactly at the threshold of four distinct external neighbors.
const extra=["api/invoice.py","shop/order.py"];
currentData={...data,
  files:[...files,...extra.map(path=>({...files[0],path,module_id:path.split("/")[0],module_label:path.split("/")[0]}))],
  python:{...data.python,scanned:6,
    files:[...data.python.files,...extra.map(path=>({path,digest:"h",functions:[]}))],
    imports:[...data.python.imports,{source:base,target:cart},...extra.map(source=>({source,target:cart}))]
  }};
const activeTab=()=>buttons(root.innerHTML).find(b=>b.pressed && b.dataset.healthtab)?.dataset.healthtab;
const controls=key=>buttons(root.innerHTML).map(b=>b.dataset[key]).filter(Boolean);
const hasBack=()=>controls("action").includes("back-health");
"""

ARCHITECTURE_SETUP = HEAT_SETUP + r"""
const snapshotFile=path=>({path,module_id:path.split("/")[0],module_label:path.split("/")[0],functions:1});
const dependency=(from,to,kind="import")=>({from,to,kind});
const stable=dependency(cli,cart);
const before={files:[cli,cart,price,base,removed].map(snapshotFile),edges:[stable,dependency(cart,removed)]};
const after={files:files.map(f=>snapshotFile(f.path)),edges:[stable,dependency(cart,price),...data.edges]};
report.files.push(changed(cart),changed(docs,{status:"added",removed:0}));
report.architecture={status:"ok",before,after};
const hasNode=id=>root.innerHTML.includes('data-module="'+id+'"');
const hasWire=(from,to)=>root.innerHTML.includes('data-from="'+from+'" data-to="'+to+'"');
const archFiles=()=>buttons(root.innerHTML).map(b=>b.dataset.archfile).filter(Boolean);
"""

TREND_CONTROLS = r"""
const trendTab=()=>buttons(root.innerHTML).find(b=>b.pressed && b.dataset.trendtab)?.dataset.trendtab;
const trendRows=()=>buttons(root.innerHTML).filter(b=>b.dataset.trendrow!=null);
const trendThreshold=value=>listeners.change({target:{dataset:{trendthreshold:""},value}});
"""

TIMELINE_SETUP = ARCHITECTURE_SETUP + r"""
const historyUrl="/api/workspace/project-map/git/history?offset=";
const versions=[..."abcdef"].map((c,i)=>({id:c.repeat(40),date:"2026-09-1"+(9-i)+"T10:00:00+08:00",
  subject:i===1 ? 'fix <svg onload="bad()">&' : "Commit "+c}));
const ids=versions.map(v=>v.id), archived="archive/moved.py";
const page=(start,end)=>reply({ok:true,workspace_path:workspace,status:"ok",head:ids[0],
  commits:versions.slice(start,end),more:end<versions.length});
// The historical target is absent from the live model, and the historical
// deletion still exists on disk. Only the two selected trees are relevant.
const revisionReport=(before,after)=>({...report,head:after,history:{before,after},
  binding:"7".repeat(64),files:[changed(archived,{status:"added"}),changed(price,{status:"removed"})],
  architecture:{status:"ok",before:{files:[cart,price].map(snapshotFile),edges:[dependency(cart,price)]},
    after:{files:[cart,archived].map(snapshotFile),edges:[dependency(cart,archived)]}}});
const ranges=[],offsets=[],writes=[],liveFetch=fetch;
let pageResponse=offset=>page(offset,versions.length);
let rangeResponse=(a,b)=>reply(revisionReport(a,b));
fetch=async(url,opts)=>{
  if(opts?.method && opts.method!=="GET") writes.push(url);
  if(url.startsWith(historyUrl)){
    const offset=Number(url.slice(historyUrl.length));
    offsets.push(offset);
    return pageResponse(offset);
  }
  if(url.startsWith(gitUrl) && url.includes("&before=")){
    ranges.push(url);
    const [,a,b]=url.match(/&before=([a-f0-9]+)&after=([a-f0-9]+)$/);
    return rangeResponse(a,b);
  }
  return liveFetch(url,opts);
};
const range=(i,j,scope="workspace")=>gitUrl+scope+"&architecture=1&before="+ids[i]+"&after="+ids[j];
async function choose(side,index){
  await listeners.change({target:{dataset:{revision:side},value:ids[index]}});
  await drain();
}
await click("level","architecture");
check(!offsets.length && !ranges.length && hasNode("legacy"),"history is opt-in");
"""

TREND_TIMELINE = TIMELINE_SETUP + TREND_CONTROLS + r"""
// Only the newer commit has the cycle. The live tree has neither the archive
// module nor the reverse import. Swapping A and B must reverse the diff too.
const olderSide={files:[cart].map(snapshotFile),edges:[]};
const newerSide={files:[cart,archived].map(snapshotFile),
  edges:[dependency(cart,archived),dependency(archived,cart)]};
rangeResponse=(a,b)=>{
  const reverse=a===ids[0];
  return reply({...revisionReport(a,b),
    files:[changed(cart),changed(archived,{status:reverse?"removed":"added"})],
    architecture:{status:"ok",before:reverse?newerSide:olderSide,after:reverse?olderSide:newerSide}});
};
await click("action","health-trend");
await click("action","timeline");
check(trendTab() && ranges.join()===range(1,0),"timeline keeps the selected trend view");
"""

LAYOUT_SETUP = r"""
let lastBind;
const priorFetch=fetch, priorQuery=root.querySelector.bind(root), changes=[];
root.querySelector=k=>k===".pm-overview" ? {isConnected:true} : priorQuery(k);
window.VibeMapCanvas={bind(el,options){lastBind=options;}};
fetch=async(url,opts)=>{
  if(!url.endsWith("/layout"))return priorFetch(url,opts);
  const layout_id=(path===workspace?"a":"b").repeat(64);
  if(opts.method==="POST"){
    const change=JSON.parse(opts.body);
    check(change.layout_id===layout_id,"match workspace");
    changes.push(change);
    return reply({ok:true,layout_id,scope:change.scope});
  }
  const layout={zoom:1.5,x:0,y:0,nodes:[],trace:{from:"cli",to:"rates",refs:false},selected:"rates"};
  return reply({ok:true,workspace_path:path,remote_session:"",layout_id,
    scope:path===workspace?"repo":"workspace",layouts:path===workspace?{repo:layout}:{}});
};
"""

EDGE_SETUP = LAYOUT_SETUP + r"""
// A full render detaches the old canvas and panel. An edge click should
// only update the current panel, leaving the existing canvas intact.
let diagram, slot, selectedEdge;
const original=Object.getOwnPropertyDescriptor(root,"innerHTML");
Object.defineProperty(root,"innerHTML",{...original,set(markup){
  original.set.call(this,markup);
  if(diagram) diagram.isConnected=false;
  diagram=markup.includes('class="pm-overview"') ? {isConnected:true} : null;
  selectedEdge=null;
  slot=markup.includes("pm-edge-panel") ? {
    hidden:true,innerHTML:"",list:{},count:{},
    querySelector(k){return k===".pm-edge-items" ? this.list : k===".pm-edge-count" ? this.count : null;}
  } : null;
}});
root.querySelector=k=>k===".pm-overview" ? diagram : k===".pm-edge-panel" ? slot : priorQuery(k);
window.VibeMapCanvas.bind=(_,opts)=>{
  lastBind=opts;
  const visible=Array.from(root.innerHTML.matchAll(/data-from="([^"]+)"\s+data-to="([^"]+)"/g));
  return {selectEdge(from,to){
    selectedEdge=visible.some(([,a,b])=>a===from && b===to) ? from+"->"+to : null;
    return !!selectedEdge;
  }};
};
function panelClick(key,value){
  const markup=key==="file" ? slot.list.innerHTML ?? slot.innerHTML : slot.innerHTML;
  const btn=buttons(markup).find(b=>b.dataset[key]===value);
  check(btn && !slot.hidden,"missing panel action "+value);
  btn.closest=k=>k===".pm-edge-panel" ? slot : k==="button" ? btn : null;
  return listeners.click({target:btn});
}
const setFilter=linkFilter=>listeners.click({target:{closest:()=>({dataset:{linkFilter}})}});
const filterPairs=value=>listeners.input({target:{value,matches:k=>k===".pm-edge-search input"}});
"""


RULE_SETUP = "\n".join((UI / name).read_text(encoding="utf-8")
                       for name in ("map-rules.js", "map-rules-view.js")) + r"""
let activeRules = [{kind:"deny",from:"billing",to:"rates"}];
const ruleFetch=fetch, queryBeforeRules=root.querySelector;
const workbench={isConnected:true,querySelector(){return null;},querySelectorAll(){return [];}};
root.querySelector=k=>k===".mr-workbench" ? workbench : queryBeforeRules(k);
fetch=async(url,opts)=>{
  if(!url.endsWith("/rules")) return ruleFetch(url,opts);
  check(!opts.method,"never write while navigating");
  return reply({ok:true,workspace_path:path,project_id:"d".repeat(64),revision:"2".repeat(64),rules:activeRules});
};
"""


@unittest.skipUnless(RUNTIME, "Requires JavaScriptCore or Node")
class ProjectMapUiTests(unittest.TestCase):
    def run_map(self, script, layout_setup=""):
        modules = [(UI / name).read_text(encoding="utf-8")
                   for name in ("module-graph.js", "map-diff.js", "map-heat.js", "map-architecture.js",
                                "map-architecture-view.js", "map-timeline.js", "map-health.js",
                                "map-health-view.js", "map-health-trend.js", "map-trend-series.js",
                                "map-regressions.js", "map-regression-view.js",
                                "map-health-trend-view.js", "project-map.js")]
        if layout_setup:
            modules += [(UI / "map-layout.js").read_text(encoding="utf-8"), layout_setup]
        main = """
(async()=>{
  const api=window.VibeProjectMap;
  api.init();
  check(!requests.length,"do not scan an inactive map");
  await api.onActivate();
  check(root["aria-busy"]==="false" && root.innerHTML.includes("Project Map"),"startup");
""" + script + """
  log("ok");
})().catch(e=>log(String(e)+" "+e.stack));
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "project-map-test.js"
            path.write_text("\n".join([HARNESS, *modules, main]), encoding="utf-8")
            result = subprocess.run([RUNTIME, str(path)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), "ok", result.stdout + result.stderr)

    def test_module_file_search_call_directions_and_definition(self):
        self.run_map(r"""
  check(root.innerHTML.includes("mg-node") && root.innerHTML.includes("mg-links"),"module diagram");
  check(!root.innerHTML.includes("<img>") && root.innerHTML.includes("&lt;img&gt;"),"escaped names");
  await click("module","billing");
  await click("file",cart);
  const fileGraph=root.innerHTML.split('class="pm-relations"')[1].split("</section>")[0];
  check(fileGraph.includes("Referenced by · 1") && fileGraph.indexOf("main.py") < fileGraph.indexOf("cart.py")
    && fileGraph.indexOf("cart.py") < fileGraph.indexOf("&lt;img&gt;"),"file direction");
  await click("level","module");
  search("discount RATES");
  check(body.hidden && !results.hidden && results.innerHTML.includes("discount") &&
    !results.innerHTML.includes("<img>") && results.innerHTML.includes("&quot;&lt;img&gt;&amp;"),"escaped search");
  keypress("Escape");
  check(input.value==="" && results.hidden && !body.hidden,"clear search");
  search("discount");keypress("Enter");await drain();
  const html=root.innerHTML;
  const graph=html.split('class="pm-relations"')[1].split("</section>")[0];
  const labels=Array.from(graph.matchAll(/<bdi>([^<]+)<\/bdi>/g),m=>m[1]);
  check(graph.includes("Called by · 1") && graph.includes("Calls · 1") &&
    labels.join(",")==="total,discount,rate","function direction");
  check(html.includes("Direct · 1") && html.includes("Indirect · 1") &&
    html.includes('data-function="cli/main.py#run"'),"two caller levels");
  await click("action","source");
  const [file,line,digest,project,valid]=jumps[0];
  check(file===price && line===9 && digest==="hash2" && project===workspace && valid(),"definition snapshot");
  await click("level","file");
  check(!valid(),"prior source callback invalidated on level switch");
  check(root.innerHTML.includes("Referenced by · 2") && root.innerHTML.includes("Direct · 1"),"links excluded from impact");
  response="stale";
  await click("action","source");
  check(jumps[1][1]===null && root.innerHTML.includes("Refresh the map"),"changed file warning");
  response="draft";
  await click("action","source");
  check(root.innerHTML.includes("editor draft"),"draft protection");
""")

    def test_open_proposals_target_filter_and_exact_jump(self):
        self.run_map(r"""
  await click("level","changes");
  const html=root.innerHTML;
  check(html.includes("Attention") && html.includes("Ready") && !html.includes("<script>") &&
    html.includes("Check &lt;script&gt;"),"status and title");
  const ids=buttons(html).map(b=>b.dataset.proposal).filter(Boolean);
  check(ids.join(",")==="pending,ready","omit closed proposals");
  const affected=html.split("Potentially affected files")[1].split("</section>")[0];
  check(affected.includes(cart) && affected.includes(cli) && !affected.includes(docs)
    && !affected.includes("base.py"),"importers, excluding prose and downstream");
  await click("proposal","pending");
  check(JSON.stringify(proposals)===JSON.stringify([["pending",price]]),"exact proposal and path");
  unavailable=true;
  await click("action","refresh");
  check(root.innerHTML.includes("Review queue unavailable") && root.innerHTML.includes("mg-node") &&
    buttons(root.innerHTML).some(b=>b.dataset.level==="changes" && b.disabled),"partial service");
""")

    def test_new_workspace_wins_over_slow_refresh(self):
        self.run_map(r"""
  let resolve;
  delayed=new Promise(done=>resolve=done);
  const first=click("action","scope");
  check(requests.includes("/api/workspace/project-map?scope=repo"),"explicit repo scope");
  delayed=null; path="/new";
  currentData={...data,workspace_path:path,can_include_app:false,truncated:true,edges:[],
    files:[{path:"new.md",module_id:"notes",module_label:"notes",language:"Markdown",lines:2}],
    python:{files:[],calls:[],imports:[],scanned:0}};
  events["vibedoc:workspace-changed"]();
  await drain();
  check(root.innerHTML.includes("new.md") && root.innerHTML.includes("Results are partial") &&
    !root.innerHTML.includes('data-action="scope"'),"new workspace and scope reset");
  const current=root.innerHTML;
  resolve(reply(data));
  await first;
  check(root.innerHTML===current && root["aria-busy"]==="false","late response must not replace new data");
  lang="zh";
  events["vibedoc:lang-changed"]();
  check(root.innerHTML.includes("项目架构"),"language switch");
  api.onDeactivate();
  const before=requests.length;
  events["vibedoc:document-saved"]();
  check(requests.length===before,"do not refresh inactive view");
""")

    def test_directed_trace_and_its_file_evidence(self):
        self.run_map(r"""
  await click("module","cli");
  await click("action","trace");
  await click("module","rates");
  check(root.innerHTML.includes("Import path · 2 steps") &&
    (root.innerHTML.match(/mg-traced/g)||[]).length===2,"two highlighted edges");
  const evidence=root.innerHTML.split("Files along the path")[1].split("</details>")[0];
  check(evidence.includes(cart) && evidence.includes(cli) && !evidence.includes(docs),"path evidence");
  await click("step","billing");
  check(root.innerHTML.includes("Import path · 2 steps"),"step selection retains endpoints");
  await click("action","swap");
  check(root.innerHTML.includes("Only a reverse path"),"directed reverse hint");
  listeners.change({target:{dataset:{route:"from"},value:docs}});
  listeners.change({target:{dataset:{route:"to"},value:"rates"}});
  check(root.innerHTML.includes("No import path."),"document links excluded by default");
  listeners.change({target:{dataset:{route:"refs"},checked:true}});
  check(root.innerHTML.includes("Includes references · 1 step") &&
    root.innerHTML.includes("mg-ref mg-active mg-traced"),"document link labeled and visible");
  await click("action","trace");
  check(!root.innerHTML.includes("mg-traced") && !root.innerHTML.includes("pm-route-form"),"exit");
""")

    def test_direction_filters_follow_selection_and_file_evidence_without_saving(self):
        self.run_map(r"""
  const saved=JSON.stringify(lastBind.layout), query=root.querySelector;
  let focused;
  root.querySelector=k=>k.startsWith("[data-link-filter=") ? {focus(){focused=k;}} : query(k);
  const filter=linkFilter=>listeners.click({target:{closest:()=>({dataset:{linkFilter}})}});
  const edges=()=>Array.from(root.innerHTML.matchAll(/data-from="([^"]+)"\s+data-to="([^"]+)"/g),
    m=>m[1]+"->"+m[2]).sort().join(",");
  const pairs=()=>Array.from(root.innerHTML.matchAll(/<div class="pm-pair">([^]*?)<\/div>/g),
    m=>buttons(m[1]).map(b=>b.dataset.file).join("->")).sort().join(",");
  await click("action","trace"); // Exit the restored trace.
  await click("module","billing");
  check(lastBind.linkFilter==="all" && edges().split(",").length===3,"default shows all links");
  await filter("direct");
  check(edges()==="billing->rates,cli->billing","hide unrelated docs link");
  await filter("in");
  check(edges()==="cli->billing" && pairs()===cli+"->"+cart,"incoming links and files agree");
  check(focused==='[data-link-filter="in"]',"return focus to the selected filter after rendering");
  await filter("out");
  check(edges()==="billing->rates" && pairs()===cart+"->"+price,"outgoing links and files agree");
  await click("module","cli");
  check(lastBind.linkFilter==="out" && lastBind.moduleLabel==="cli" && edges()==="cli->billing",
    "filter follows the selected module");
  await click("action","trace");
  await click("module","rates");
  check(lastBind.linkFilter===null && (root.innerHTML.match(/mg-traced/g)||[]).length===2,
    "trace temporarily lifts filter to show the complete path");
  await click("action","trace");
  check(lastBind.linkFilter==="out" && !edges() && !pairs(),"restore filter even when no match");
  await filter("in");
  check(edges()==="README.md->rates,billing->rates" && pairs()===[docs+"->"+price,cart+"->"+price].sort().join(","),
    "include documentation references, exclude same-module imports");
  await filter("all");
  check(lastBind.linkFilter==="all" && edges().split(",").length===3,"show all links again");
  await filter("direct");
  check(!changes.length && JSON.stringify(lastBind.layout)===saved,"filter never alters the saved layout");
  await click("action","scope");
  check(lastBind.linkFilter==="all" && edges().split(",").length===3,"reset on scope switch");
  await filter("direct");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  check(lastBind.linkFilter==="all" && edges().split(",").length===3,"reset on project switch");
""",layout_setup=LAYOUT_SETUP)

    def test_inspect_one_direction_and_escape_file_paths(self):
        self.run_map(r"""
  await click("action","trace");
  const originalCanvas=diagram, reads=requests.length;
  lastBind.onEdge("billing","rates");
  check(diagram===originalCanvas && !slot.hidden && selectedEdge==="billing->rates","inspect in place");
  const html=slot.innerHTML;
  const paths=buttons(html).map(b=>b.dataset.file).filter(Boolean);
  check(paths.length===4 && paths[0]===cart && paths[2]===cart &&
    paths.includes(price) && paths.includes(base),"only the two forward file pairs");
  check(html.includes("Import") && html.includes("Doc link") && !html.includes("<img>") &&
    html.includes("&quot;&lt;img&gt;&amp;"),"mixed references with escaped paths");
  check(html.includes("2 file links") && html.includes("pm-edge-search"),"count and search multiple pairs");
  const shown=()=>buttons(slot.list.innerHTML).filter(b=>b.dataset.file).map(b=>b.dataset.file).join(",");
  filterPairs("CART RATES/BASE");
  check(shown()===cart+","+base && slot.count.textContent.includes("1 / 2"),"search across both endpoints");
  filterPairs("missing");
  check(!shown() && slot.count.textContent.includes("0"),"show empty results");
  filterPairs("BILLING");
  check(shown().split(",").length===4 && results.hidden && !body.hidden,"match source without global search");
  lastBind.onEdge("rates","billing");
  check(buttons(slot.innerHTML).filter(b=>b.dataset.file).map(b=>b.dataset.file).join(",")===price+","+cart,
    "reverse link replaces forward evidence");
  lastBind.onEdge("rates","billing");
  check(slot.hidden && !selectedEdge && requests.length===reads,"toggle without reloading or saving");
""",layout_setup=EDGE_SETUP + r"""
data.edges.push({from:cart,to:base,kind:"doc_ref"},{from:price,to:cart,kind:"path_ref"});
""")

    def test_follow_edge_to_file_and_back_with_original_filter(self):
        self.run_map(r"""
  await click("action","trace");
  await click("module","billing");
  await setFilter("out");
  const before=JSON.stringify(lastBind.layout);
  lastBind.onEdge("billing","rates");
  filterPairs('p"<img>');
  stage.scrollTop=55;
  await panelClick("file",price);
  check(root.innerHTML.includes("pm-relations"),"file detail");
  await click("action","source");
  check(jumps[0][0]===price && jumps[0][2]==="hash2","the clicked endpoint opens its own file");
  await click("action","back-edge");
  check(!slot.hidden && selectedEdge==="billing->rates" && lastBind.moduleLabel==="billing"
    && lastBind.linkFilter==="out","restore edge, module and filter");
  check(stage.scrollTop===55 && slot.innerHTML.includes('value="p&quot;&lt;img&gt;"') &&
    slot.innerHTML.includes("1 / 2 file links"),"restore scroll and escaped search query");
  await panelClick("action","close-edge");
  check(slot.hidden && !selectedEdge,"explicit close");
  check(!changes.length && JSON.stringify(lastBind.layout)===before,"inspection leaves saved layout alone");
""",layout_setup=EDGE_SETUP + r"""
data.edges.push({from:cart,to:base,kind:"doc_ref"});
""")

    def test_edge_escape_filter_and_detached_canvas(self):
        self.run_map(r"""
  lastBind.onEdge("cli","billing");
  check(!slot.hidden && selectedEdge==="cli->billing","select a traced wire");
  const escape=()=>listeners.keydown({key:"Escape",target:{matches:()=>false,closest:()=>null},
    preventDefault(){},stopPropagation(){}});
  escape();
  check(slot.hidden && !selectedEdge && root.innerHTML.includes("mg-traced"),"escape closes edge before trace");
  escape();
  check(!root.innerHTML.includes("mg-traced"),"second escape exits trace");
  await click("module","billing");
  lastBind.onEdge("cli","billing");
  await setFilter("in");
  check(!slot.hidden && selectedEdge==="cli->billing","keep the visible incoming edge");
  await setFilter("out");
  check(slot.hidden && !selectedEdge,"dismiss hidden edge");
  const previous=lastBind;
  previous.onEdge("billing","rates");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  previous.onEdge("cli","billing");
  check(slot.hidden && !selectedEdge && !changes.length,"ignore old graph even with identical file names");
""",layout_setup=EDGE_SETUP)

    def test_path_outside_visible_region_and_cycles(self):
        self.run_map(r"""
  const g=window.VibeModuleGraph;
  const nodes=Array.from({length:40},(_,i)=>({id:"n"+i,label:"n"+i}));
  const edges=nodes.slice(1).map((n,i)=>({from:nodes[i].id,to:n.id,kind:"import"}));
  edges.push({from:"n37",to:"n1",kind:"import"});
  const route=g.findPath(edges,"n0","n39");
  check(route.length===39 && !g.findPath(edges,"n10","n0").length,"cycle termination");
  const late=g.render({nodes,edges,selected:"n39",trace:{from:"n0",to:"n39",path:route}});
  check(late.includes('data-module="n39"') && late.includes('data-module="n28"') &&
    (late.match(/mg-traced/g)||[]).length===11,"last window prioritizes path over unrelated nodes");
  edges.push({from:"n35",to:"n39",kind:"import"});
  const path=g.findPath(edges,"n34","n39");
  check(path.length===2 && path[1].from==="n35","shortest path");
  const small=g.render({nodes,edges,selected:"n39",trace:{from:"n34",to:"n39",path}});
  check(small.includes('data-module="n34"') && small.includes('data-module="n35"') &&
    (small.match(/mg-traced/g)||[]).length===2,"shortest path promoted into view");
""")

    def test_structure_comparison_ignores_stale_replies_and_checks_identity(self):
        self.run_map(r"""
  for(const p of queue) Object.assign(p,{binding_digest:"digest"+p.proposal_id,content_kind:"python_source"});
  await click("level","changes");
  const replyFor=(id,binding="digest"+id)=>reply({ok:true,workspace_path:path,target_path:price,
    proposal_id:id,binding_digest:binding,diff:{ok:true,status:"ok",scanned:3,calls:[],imports:[],
      functions:[{name:"def_"+id,before_line:4,after_line:4,status:"modified"}]}});
  let finish;
  delayed=new Promise(done=>finish=done);
  const first=click("diff","pending");
  check(root.innerHTML.includes("Comparing baseline"),"pending");
  delayed=replyFor("ready");
  await click("diff","ready");
  check(root.innerHTML.includes("def_ready") && requests.at(-1).endsWith("id=ready&binding=digestready"),"matching reply");
  finish(replyFor("pending"));
  await first;
  check(root.innerHTML.includes("def_ready")&&!root.innerHTML.includes("def_pending"),"ignore late response");
  delayed=replyFor("ready","other");
  await click("diff","ready");
  check(root.innerHTML.includes("check the baseline") && !root.innerHTML.includes("def_ready"),"reject wrong binding");
  await click("action","close-diff");
  check(!root.innerHTML.includes("Architecture diff"),"close panel");
  delayed=new Promise(done=>finish=done);
  const loading=click("diff","pending");
  await click("level","module");
  finish(replyFor("pending"));
  await loading;
  check(root.innerHTML.includes("mg-node") && !root.innerHTML.includes("def_pending"),"do not reopen after navigating");
""")

    def test_heatmap_filters_drill_into_the_same_git_snapshot_and_return(self):
        self.run_map(HEAT_SETUP + r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  check(!scans().length && !root.innerHTML.includes("mg-heat"),"heat is opt-in");
  await click("action","heat");
  check(scans().join()===gitUrl+"workspace","one read in the current scope");
  check(["mg-warm-2","mg-caller","mg-impact","mg-risk"].every(s=>root.innerHTML.includes(s)),
    "show changed module, caller, surviving import and risk badge");
  await click("module","rates");
  check(hotFiles().join()===[price,base].sort().join(),"selected module only");
  await click("heat","all");
  check(hotFiles().join()===[price,base,removed].sort().join() && !root.innerHTML.includes('data-module="legacy"'),
    "include deleted paths without inventing a module");
  await click("heat","callers");
  check(hotFiles().join()===price && !root.innerHTML.includes("<img>"),"caller opens the escaped target");
  await click("heat","module");
  check(hotFiles().length===2,"reselect module");
  await click("heat","risk");
  check(hotFiles().join()===price && root.innerHTML.includes("LOCK"),"only the protected file needs review");
  stage.scrollTop=77;
  await click("hotfile",price);
  check(runs.length===1 && runs[0].valid() && runs[0].state.path===price &&
    runs[0].snapshot?.binding===report.binding,"open the exact file against the same snapshot");
  await click("action","back-heat");
  check(!runs[0].valid() && stage.scrollTop===77 && hotFiles().join()===price &&
    root.innerHTML.includes("LOCK"),"restore risk filter and scroll position");
  await click("action","heat");
  check(!root.innerHTML.includes("mg-heat") && !hotFiles().length && scans().length===1,
    "filters, navigation and closing need no additional Git summary");
""")

    def test_heatmap_scope_and_failed_or_mismatched_summary(self):
        self.run_map(HEAT_SETUP + r"""
  await click("action","heat");
  gitResponse=reply({...report,files:[changed(cli)]});
  await click("action","scope");
  check(scans().at(-1)===gitUrl+"repo" && root.innerHTML.includes("mg-warm-1") &&
    !root.innerHTML.includes("mg-risk"),"reload when app sources are included");
  for(const response of [reply({...report,workspace_path:"/elsewhere"}),
                         reply({ok:true,status:"no_git",workspace_path:workspace}),{ok:false}]) {
    gitResponse=response;
    await click("action","refresh");
    check(root.innerHTML.includes("mg-node") && !root.innerHTML.includes("mg-heat") &&
      !hotFiles().length && !root.innerHTML.includes(removed),"keep the map and drop stale heat");
  }
  gitResponse=reply(report);
  await click("action","refresh");
  check(root.innerHTML.includes("mg-risk"),"recover after a failed Git read");
""")

    def test_optional_heatmap_renderer_can_be_out_of_date(self):
        self.run_map(HEAT_SETUP + r"""
  const view=window.VibeMapHeat.view;
  delete window.VibeMapHeat.view;
  await click("action","heat");
  check(root.innerHTML.includes("mg-node") && !root.innerHTML.includes("mg-heat")
    && root.innerHTML.includes("Reload the workspace"),"an older overlay must not break the map");
  await click("module","rates");
  window.VibeMapHeat.view=view;
  await click("action","refresh");
  check(root.innerHTML.includes("mg-risk") && hotFiles().length===2,"restore overlay on refresh");
""")

    def test_heatmap_ignores_files_added_or_removed_between_scans(self):
        self.run_map(HEAT_SETUP + r"""
  gitResponse=reply({...report,files:[changed("later.py",{status:"added"})]});
  await click("action","heat");
  check(root.innerHTML.includes("mg-node") && !hotFiles().length &&
    root.innerHTML.includes("Please refresh"),"addition after map scan");
  gitResponse=reply({...report,files:[changed(price,{status:"removed",protected:["LOCK"]})]});
  await click("action","refresh");
  check(root.innerHTML.includes("mg-node") && !root.innerHTML.includes("mg-risk") &&
    root.innerHTML.includes("Please refresh"),"deletion after map scan");
""")

    def test_heatmap_can_review_the_last_deleted_file_without_a_live_module(self):
        self.run_map(HEAT_SETUP + r"""
  currentData={...data,files:[],edges:[],python:{scanned:0,files:[],imports:[],calls:[]}};
  gitResponse=reply({...report,files:report.files.filter(f=>f.status==="removed")});
  await click("action","heat");
  check(!root.innerHTML.includes("mg-node") && hotFiles().join()===removed,
    "deletion remains accessible after the final module disappears");
""")

    def test_late_heatmap_response_cannot_cross_workspaces(self):
        self.run_map(HEAT_SETUP + r"""
  let finish;
  gitResponse=new Promise(done=>finish=done);
  const loading=click("action","heat");
  await drain();
  check(scans().length===1,"waiting for Git");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  const next=root.innerHTML;
  finish(reply(report));await loading;
  check(scans().length===1 && root.innerHTML===next && next.includes("mg-node") &&
    !next.includes("mg-heat") && !hotFiles().length,"new workspace stays opt-in even with the same paths");
""")

    def test_health_cycle_evidence_and_module_navigation_keep_the_selected_tab(self):
        self.run_map(HEALTH_SETUP + r"""
  check(!scans().length,"health is opt-in");
  await click("level","health");
  check(scans().join()===gitUrl+"workspace","use a single live change summary");
  await click("healthtab","cycles");
  await click("finding","0");
  const evidence=controls("healthfile");
  check([cart,price,base].every(path=>evidence.includes(path)) && !evidence.includes(docs),
    "file cycle shows its import evidence");
  check(!root.innerHTML.includes("<img>") && root.innerHTML.includes("&lt;img&gt;"),"escape evidence paths");
  await click("healthfile",price);
  check(hasBack() && root.innerHTML.includes("pm-relations"),"inspect a cycle file");
  await click("action","back-health");
  check(activeTab()==="cycles" && controls("healthfile").includes(price),"back to file evidence");
  await click("healthtab","moduleCycles");
  check(controls("healthfile").includes(cart) && controls("healthfile").includes(base),
    "real file endpoints explain both directions between modules");
  await click("healthfile",cart);
  await click("action","back-health");
  check(activeTab()==="moduleCycles","retain the module cycle tab");
  await click("healthtab","coupling");
  await click("finding","0");
  await click("healthmodule","billing");
  check(hasBack() && buttons(root.innerHTML).some(b=>b.pressed && b.dataset.module==="billing"),
    "open the actual high-degree module in the live diagram");
  await click("action","back-health");
  check(activeTab()==="coupling" && scans().length===1,"navigation does not rescan Git");
  await click("healthmodule","billing");
  await click("level","file");
  check(!hasBack() && !proposals.length && !jumps.length,"normal navigation clears the return action");
""")

    def test_health_review_only_exposes_import_evidence_for_the_selected_reason(self):
        self.run_map(HEALTH_SETUP + r"""
  // A ↔ B at module level through different files, without a file cycle.
  currentData.python.imports=currentData.python.imports.filter(e=>e.source!==price);
  gitResponse=reply({...report,files:[changed(cart)]});
  await click("level","health");
  await listeners.change({target:{dataset:{threshold:""},value:"5"}});
  await click("healthtab","review");
  const evidence=controls("healthfile");
  check(evidence.includes(price) && evidence.includes(base) && evidence.includes(cart),
    "include both import directions within the module component");
  check(!evidence.includes(cli) && !evidence.includes(extra[0]) && !evidence.includes(extra[1]),
    "do not present unrelated inbound edges as evidence of a cycle");
  check(root.innerHTML.includes("In a module cycle") && !root.innerHTML.includes("In a file cycle"),
    "distinguish aggregation from a file cycle");
  await click("healthfile",base);
  check(hasBack() && root.innerHTML.includes("pm-relations"),"open import evidence");
  await click("action","back-health");
  check(activeTab()==="review" && controls("healthdiff").includes(cart),"back to review evidence");
""")

    def test_health_threshold_recomputes_review_reasons_locally_and_preserves_selection(self):
        self.run_map(HEALTH_SETUP + r"""
  // With the return import removed, the only reason to review cart is its coupling.
  currentData.python.imports=currentData.python.imports.filter(e=>e.source!==base);
  gitResponse=reply({...report,files:[changed(cart),changed(price,{protected:["LOCK"]})]});
  const threshold=value=>listeners.change({target:{dataset:{threshold:""},value}});
  await click("level","health");
  await click("healthtab","review");
  check(controls("finding").length===2,"the threshold of four includes billing and the protected file");
  await click("healthtab","coupling");
  check(root.innerHTML.includes("data-threshold"),"show a coupling threshold control");
  await threshold("5");
  await click("healthtab","review");
  check(controls("finding").length===1 && controls("healthdiff").includes(price),
    "raising the threshold drops only the coupling reason");
  await click("healthtab","coupling");
  await threshold("4");
  await click("healthtab","review");
  await click("finding","1");
  check(controls("healthdiff").includes(cart),"restore the billing finding");
  window.VibeMapGit={mount:async()=>{}};
  stage.scrollTop=63;
  await click("healthdiff",cart);
  await click("action","back-health");
  check(activeTab()==="review" && controls("healthdiff").includes(cart) &&
    stage.scrollTop===63 && scans().length===1,"restore selected finding and scroll without a rescan");
""")

    def test_health_review_after_timeline_opens_a_live_bound_diff(self):
        self.run_map(TIMELINE_SETUP + r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  await click("action","timeline");
  check(hasNode("archive"),"start in a historical comparison");
  await click("level","health");
  check(scans().at(-1)===gitUrl+"workspace" && ranges.length===1,"use the working tree for health");
  await click("healthtab","review");
  check(root.innerHTML.includes("LOCK") && !root.innerHTML.includes(archived) &&
    !root.innerHTML.includes("<img>"),"only live review reasons, with escaped file names");
  const reads=scans().length;
  await click("healthdiff",price);
  const detail=runs[0];
  check(detail.valid() && detail.state.path===price && detail.snapshot?.binding===report.binding &&
    !detail.snapshot.history,"never open a historical diff for a live finding");
  await click("action","back-health");
  check(!detail.valid() && buttons(root.innerHTML).some(b=>b.pressed && b.dataset.healthtab==="review") &&
    scans().length===reads && !writes.length,"restore the review without writes or another read");
""")

    def test_health_rescans_scope_and_keeps_static_evidence_when_git_is_unavailable(self):
        self.run_map(HEALTH_SETUP + r"""
  await click("level","health");
  await click("healthtab","review");
  check(controls("healthdiff").includes(price),"initial protected edit");
  gitResponse=reply({...report,files:[changed(removed,{status:"removed",protected:["CONSTRAINT"]})]});
  await click("action","scope");
  check(scans().at(-1)===gitUrl+"repo" && activeTab(),"scope change keeps health active");
  await click("healthtab","review");
  check(controls("healthdiff").includes(removed) && !controls("healthdiff").includes(price),
    "new scope can review a removed protected file");
  currentData={...currentData,python:{...currentData.python,truncated:true}};
  for(const response of [reply({...report,workspace_path:"/other"}),
                        reply({...report,history:{before:"a".repeat(40),after:"b".repeat(40)}}),
                        reply({ok:true,status:"not_repo",workspace_path:workspace}),{ok:false}]) {
    gitResponse=response;
    await click("action","refresh");
    const review=buttons(root.innerHTML).find(b=>b.dataset.healthtab==="review");
    if(review && !review.disabled) await click("healthtab","review");
    check(!controls("healthdiff").length && !root.innerHTML.includes(removed),"no stale Git evidence");
    await click("healthtab","cycles");
    check(controls("healthfile").includes(cart) && root.innerHTML.includes("Results are partial"),
      "known static evidence remains available with a scan warning");
  }
""")

    def test_health_remote_project_never_uses_local_git_or_a_previous_return_target(self):
        self.run_map(HEALTH_SETUP + r"""
  window.VibeRemoteSSH={getSession:()=>({session_id:"remote"})};
  await click("level","health");
  await click("healthtab","cycles");
  await click("healthfile",price);
  check(hasBack() && !scans().length,"remote import evidence works without local Git");
  path="/other";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  check(!hasBack() && !activeTab() && root.innerHTML.includes("mg-node") && !scans().length,
    "the new project has no route back into old diagnostics");
""")

    def test_architecture_drills_into_a_removed_file_and_restores_the_bound_comparison(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  check(!scans().length && !hasNode("legacy"),"ordinary map starts without Git history");
  await click("level","architecture");
  check(scans().join()===gitUrl+"workspace&architecture=1","only request the extra inventory on demand");
  check(hasNode("legacy") && hasNode(docs) && !hasNode("cli"),"show additions and removals, hide unchanged");
  check(hasWire("billing","legacy") && hasWire("billing","rates") && !hasWire("cli","billing"),
    "only changed relationships are visible initially");
  await click("module","legacy");
  check(archFiles().includes(removed),"open a deleted module even though it has no live files");
  stage.scrollTop=83;
  await click("archfile",removed);
  check(runs.length===1 && runs[0].valid() && runs[0].state.path===removed &&
    runs[0].snapshot?.binding===report.binding,"Git detail is bound to the same snapshot");
  await click("action","back-architecture");
  check(!runs[0].valid() && archFiles().includes(removed) && stage.scrollTop===83,"return to the old module");
  await click("action","only-changes");
  check(hasNode("cli") && hasWire("cli","billing"),"include unchanged context without another read");
  await click("level","module");
  check(!hasNode("legacy") && !hasWire("billing","legacy") && !archFiles().length &&
    hasNode("cli") && scans().length===1,"history does not leak into the live map");
""")

    def test_architecture_link_list_and_canvas_are_isolated_from_saved_layout(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  const live=lastBind, layout=JSON.stringify(live.layout);
  await click("level","architecture");
  check(scans().join()===gitUrl+"repo&architecture=1","comparison follows restored scope");
  check(lastBind!==live && lastBind.key!==live.key && !lastBind.onSave &&
    !root.innerHTML.includes("mg-traced"),"independent comparison canvas without layout writes");
  await click("archtab","edges");
  await click("archlink","0");
  check(selectedEdge===docs+"->rates" && archFiles().includes(price) && !root.innerHTML.includes("<img>"),
    "list focuses the exact link and escapes paths");
  lastBind.onEdge("billing","legacy");
  check(selectedEdge==="billing->legacy" && archFiles().includes(removed) &&
    archFiles().includes(cart),"a removed link still exposes its original endpoints");
  await click("level","module");
  check(!changes.length && lastBind.key===live.key && JSON.stringify(lastBind.layout)===layout,
    "comparison does not overwrite the saved viewport or trace");
""",layout_setup=EDGE_SETUP)

    def test_architecture_partial_inventory_and_failed_refresh_discard_old_links(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  await click("level","architecture");
  check(hasWire("billing","legacy"),"baseline comparison");
  gitResponse=reply({...report,architecture:{...report.architecture,status:"partial"}});
  await click("action","refresh");
  check(hasNode("legacy") && !root.innerHTML.includes('data-from="'),"partial index suppresses all links");
  for(const response of [reply({...report,architecture:{status:"incomplete"}}),
                        reply({...report,workspace_path:"/elsewhere"}),
                        reply({ok:true,status:"not_repo",workspace_path:workspace}),{ok:false}]) {
    gitResponse=response;
    await click("action","refresh");
    check(!hasNode("legacy") && !archFiles().length && !root.innerHTML.includes(removed),
      "discard the previous comparison after a failed read");
  }
  gitResponse=reply(report);
  await click("action","refresh");
  check(hasWire("billing","legacy"),"comparison recovers on refresh");
  gitResponse=reply({...report,files:[],architecture:{status:"ok",before:after,after}});
  await click("action","scope");
  check(scans().at(-1)===gitUrl+"repo&architecture=1" && !hasNode("legacy") && hasNode("cli") &&
    !archFiles().length,"new scope without edits shows unchanged context");
""")

    def test_architecture_still_shows_the_last_deleted_module_when_the_workspace_is_empty(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  currentData={...data,files:[],edges:[],python:{scanned:0,files:[],imports:[],calls:[]}};
  gitResponse=reply({...report,files:[changed(removed,{status:"removed",added:0})],architecture:{
    status:"ok",before:{files:[snapshotFile(removed)],edges:[]},after:{files:[],edges:[]}
  }});
  await click("action","refresh");
  await click("level","architecture");
  check(hasNode("legacy") && archFiles().includes(removed),"removed-only inventory is still navigable");
  await click("level","module");
  check(!hasNode("legacy") && !archFiles().length,"ordinary empty workspace has no ghosts");
""")

    def test_architecture_list_filter_matches_historical_endpoints_without_redrawing_graph(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  const prior=root.querySelector, list={scrollTop:90}, count={};
  root.querySelector=k=>k===".ma-index .pm-list" ? list : k===".ma-tabs small" ? count : prior(k);
  const filter=value=>listeners.input({target:{value,matches:k=>k===".ma-search input" || k===".pm-search input"}});
  await click("level","architecture");
  const markup=root.innerHTML;
  filter("deleted.py");
  check(list.innerHTML.includes('data-archnode="legacy"') && count.textContent.startsWith("1 / ") &&
    root.innerHTML===markup && !body.hidden,"filter only the module list, including old paths");
  await click("archtab","edges");
  filter("carT.Py deleted.py");
  check(list.innerHTML.includes("legacy") && count.textContent.startsWith("1 / "),"search both link endpoints");
  filter("missing");
  check(!list.innerHTML.includes("data-archlink") && count.textContent.startsWith("0 / "),"empty list");
  await click("archtab","nodes");
  check(root.innerHTML.includes('value="deleted.py"') && scans().length===1,"keep per-tab filters locally");
""")

    def test_architecture_visible_changes_with_stable_links_and_clean_workspace(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  const same={files:after.files,edges:[stable]};
  gitResponse=reply({...report,files:[changed(cart)],architecture:{status:"ok",before:same,after:same}});
  await click("level","architecture");
  check(hasNode("billing") && !hasNode("cli") && root.innerHTML.includes("No cross-module link changes"),
    "unchanged links are filtered out, not missing");
  gitResponse=reply({...report,files:[],architecture:{status:"ok",before:same,after:same}});
  await click("action","refresh");
  check(hasWire("cli","billing") && root.innerHTML.includes("No module or dependency changes"),
    "clean project keeps its graph");
""")

    def test_architecture_response_cannot_follow_the_user_into_another_workspace(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  let finish;
  gitResponse=new Promise(done=>finish=done);
  const loading=click("level","architecture");
  await drain();
  check(scans().length===1,"waiting for the architecture snapshot");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  const next=root.innerHTML;
  finish(reply(report));await loading;
  check(scans().length===1 && root.innerHTML===next && hasNode("cli") &&
    !hasNode("legacy") && !archFiles().length,"a delayed response cannot reopen the old comparison");
""")

    def test_import_rules_navigate_between_wire_editor_and_saved_scope(self):
        self.run_map(r"""
  check(root.innerHTML.includes("mg-violation") && root.innerHTML.includes("Violates import rules"),
    "mark the matched direction in the graph and accessible label");
  lastBind.onEdge("billing","rates");
  await panelClick("action","edge-rule");
  check(workbench.innerHTML.includes("1 violating import") && workbench.innerHTML.includes("mr-pick") &&
    workbench.innerHTML.includes("&lt;img&gt;") && !workbench.innerHTML.includes("<img>"),"edge selects its rule");
  workbench.onchange({target:{dataset:{ruleTarget:"rates"}}});
  check(workbench.innerHTML.includes("Draft preview"),"clearing rule updates preview");
  await click("action","scope");
  check(root.innerHTML.includes("mr-workbench") && workbench.innerHTML.includes("Draft preview"),
    "scope switch does not discard the rule draft");
  await click("level","module");
  check(root.innerHTML.includes("mg-violation"),"the draft does not change the saved graph");
  await click("level","rules");
  workbench.onchange({target:{dataset:{ruleTarget:"rates"}}});
  check(workbench.innerHTML.includes('data-rule="locate"'),"file-level evidence");
  await listeners.click({target:{closest:()=>({dataset:{rule:"locate",id:JSON.stringify(["billing","rates"])}})}});
  check(selectedEdge==="billing->rates" && !slot.hidden && slot.innerHTML.includes("Back to rules"),
    "pin the selected wire even after changing level");
  check(slot.innerHTML.includes("Imports 1 · All links 2") && !slot.innerHTML.includes(base),
    "preview jump excludes other references on a mixed wire");
  await panelClick("action","imports-only");
  check(slot.innerHTML.includes(base) && slot.innerHTML.includes("2 file links"),"mixed references remain available");
  await panelClick("action","edge-rule");
  check(root.innerHTML.includes("mr-workbench"),"jump back to the rule editor");
  check(changes.length===1 && !changes[0].layout,"inspection never writes layout coordinates");
""", EDGE_SETUP + RULE_SETUP + r"""
data.edges.push({from:cart,to:base,kind:"doc_ref"});
""")

    def test_project_rules_compare_saved_and_historical_snapshots(self):
        self.run_map(TIMELINE_SETUP + r"""
  check(root.innerHTML.includes("1 new · 0 resolved · 0 existing") && archFiles().includes(cart),
    "live added violation with file evidence");
  await click("action","timeline");
  check(root.innerHTML.includes("0 new · 1 resolved · 0 existing") && archFiles().includes(price),
    "history uses the selected trees");
  rangeResponse=(a,b)=>{
    const reversed=revisionReport(a,b), arch=reversed.architecture;
    [arch.before,arch.after]=[arch.after,arch.before];
    reversed.files=[changed(archived,{status:"removed"}),changed(price,{status:"added"})];
    return reply(reversed);
  };
  await click("action","swap-revisions");
  check(root.innerHTML.includes("1 new · 0 resolved · 0 existing") && !writes.length,
    "swap reverses directional findings without writing");
""", RULE_SETUP)

    def test_regressions_bound_new_file_import_and_return_to_selection(self):
        self.run_map(ARCHITECTURE_SETUP + TREND_CONTROLS + r"""
  before.edges.push(dependency(price,base));
  after.edges.push(dependency(price,base),dependency(base,price));
  const runs=[], slot={isConnected:true}, query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  await click("level","architecture");
  check(root.innerHTML.includes("Regression alerts · 1"),"alert in the default graph");
  const reads=requests.length;
  await click("action","regressions");
  check(root.innerHTML.includes("Files in cycle") && !root.innerHTML.includes("<img>") &&
    archFiles().join() === [base,price].join(), "only the new back edge, escaped");
  stage.scrollTop=71;
  await click("archfile",base);
  check(runs[0].valid() && runs[0].state.path===base && runs[0].snapshot===report &&
    root.innerHTML.includes("Back to alerts"),"bound live report");
  await click("action","back-architecture");
  check(!runs[0].valid() && stage.scrollTop===71 && archFiles().includes(base),"restore alert");
  await click("action","regression-trend");
  check(trendTab()==="cycles" && trendRows().length===1 && requests.length===reads,"bound trend row");
""")

    def test_regression_threshold_and_neighbor_evidence_share_trend_snapshot(self):
        self.run_map(ARCHITECTURE_SETUP + TREND_CONTROLS + r"""
  after.edges.push(dependency(cart,docs));
  await click("level","architecture");
  const reads=requests.length;
  await click("action","regressions");
  check(root.innerHTML.includes("No regressions detected"),"below threshold");
  await trendThreshold("3");
  check(root.innerHTML.includes("Threshold reached") && root.innerHTML.includes("2 → 3") &&
    root.innerHTML.includes("New neighbors") && archFiles().includes(docs),"new coupling evidence");
  await click("action","regression-trend");
  check(trendTab()==="coupling" && trendRows().length===1,"focus the hub");
  await trendThreshold("5");
  check(!trendRows().length && root.innerHTML.includes("No regressions detected") &&
    requests.length===reads,"threshold changes recompute both views locally");
""")

    def test_regression_history_reverse_and_jump_to_selected_metric(self):
        self.run_map(TREND_TIMELINE + r"""
  await click("action","regressions");
  check(root.innerHTML.includes("Regression alerts · 2") && root.innerHTML.includes("2 modules involved"),
    "a single pair can be evidence for two distinct metrics");
  await click("regression","1");
  check(root.innerHTML.includes("Modules in cycle") && archFiles().includes(archived),"historical files only");
  await click("action","regression-trend");
  check(trendTab()==="moduleCycles" && trendRows().length===1,"focused module cycle");
  await click("action","swap-revisions");
  check(root.innerHTML.includes("No regressions detected") && !root.innerHTML.includes("Regression alerts ·") &&
    ranges.length===2 && !writes.length,"resolved cycle is not an alert");
""")

    def test_regressions_never_show_clear_or_stale_details_on_partial_data(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  after.edges.push(dependency(price,base),dependency(base,price));
  await click("level","architecture");
  await click("action","regressions");
  for (const bad of [{skipped:1},{impact_status:"partial"},{architecture:{...report.architecture,status:"partial"}}]) {
    gitResponse=reply({...report,...bad});
    await click("action","refresh");
    check(root.innerHTML.includes("Regression checks paused") && !root.innerHTML.includes("No regressions detected") &&
      !root.innerHTML.includes("data-regression=") && !root.innerHTML.includes("Regression alerts ·"),"no partial interpretation");
  }
""")

    def test_review_opens_fresh_alerts_in_saved_scope_without_changing_layout(self):
        self.run_map(ARCHITECTURE_SETUP + r"""
  api.onDeactivate();
  const original=document.getElementById, slot={hidden:true,querySelector(){
    return {addEventListener:(_,handler)=>this.open=handler};
  }};
  document.getElementById=id=>id==="review-regressions" ? slot : original(id);
  document.querySelector=k=>k==='.mode-tab[data-mode="project"]' ? {click(){
    api.onActivate();
    events["vibedoc:mode-changed"]({detail:{mode:"project"}});
  }} : null;
  after.edges.push(dependency(price,base),dependency(base,price));
  await events["vibedoc:mode-changed"]({detail:{mode:"review"}});
  check(slot.innerHTML.includes("Regression alerts · 1") && slot.innerHTML.includes("including app source") &&
    !slot.hidden && scans()[0]===gitUrl+"repo&architecture=1","review uses current scope");
  gitResponse=reply({...report,binding:"d".repeat(64),architecture:{...report.architecture,after:{...after,edges:[]}}});
  slot.open();
  await drain();
  check(slot.hidden && scans().length===2 && scans()[0]===scans()[1] && !changes.length &&
    root.innerHTML.includes("Alerts use the latest snapshot") && root.innerHTML.includes("No regressions detected") &&
    root.innerHTML.includes("Close alerts") && !archFiles().length,"revalidate before opening evidence");
""", LAYOUT_SETUP + (UI / "map-regression-monitor.js").read_text(encoding="utf-8") + r"""
const clearTimeout=()=>{};
""")

    def test_health_trend_preserves_same_module_cycles_and_restores_the_graph(self):
        self.run_map(ARCHITECTURE_SETUP + TREND_CONTROLS + r"""
  after.edges.push(dependency(price,base),dependency(base,price));
  await click("level","architecture");
  await click("module","legacy");
  check(archFiles().includes(removed),"start from a selected deletion");
  const reads=requests.length;
  await click("action","health-trend");
  await click("trendtab","cycles");
  check(trendTab()==="cycles" && trendRows().length===1,"intra-module cycle survives graph aggregation");
  await click("trendrow","0");
  check(archFiles().includes(price) && archFiles().includes(base) && !root.innerHTML.includes("<img>"),
    "escape both the text and data attributes of changed cycle paths");
  await click("trendtab","moduleCycles");
  check(!trendRows().length,"no module cycle from two files in one module");
  await click("action","health-trend");
  check(!trendTab() && hasWire("billing","legacy") && archFiles().includes(removed) &&
    requests.length===reads,"return to the selected module and comparison without additional reads");
""")

    def test_health_trend_threshold_recomputes_both_sides_locally(self):
        self.run_map(ARCHITECTURE_SETUP + TREND_CONTROLS + r"""
  // billing has three neighbors in HEAD, only two in the saved workspace.
  before.edges.push(dependency(cart,price));
  await click("level","architecture");
  await click("action","health-trend");
  await click("trendtab","coupling");
  const reads=requests.length;
  check(!trendRows().length && root.innerHTML.includes("data-trendthreshold"),"default threshold is four");
  await trendThreshold("3");
  check(trendTab()==="coupling" && trendRows().length===1 && root.innerHTML.includes("billing"),
    "a module above threshold on the earlier side only must still appear");
  await trendThreshold("4");
  check(!trendRows().length && requests.length===reads,"changing the threshold reuses the bound snapshots");
""")

    def test_health_trend_historical_reversal_and_bound_evidence_return(self):
        self.run_map(TREND_TIMELINE + r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  await click("trendtab","moduleCycles");
  await click("trendrow","0");
  check(archFiles().includes(archived) && archFiles().includes(cart) && !archFiles().includes(price),
    "show the actual historical imports without substituting live files");
  await click("action","swap-revisions");
  check(trendTab() && ranges.at(-1)===range(0,1),"reversing endpoints preserves the trend view");
  await click("trendtab","moduleCycles");
  await click("trendrow","0");
  const reads=requests.length;
  stage.scrollTop=73;
  await click("archfile",archived);
  const detail=runs[0];
  check(detail.valid() && detail.state.path===archived && detail.snapshot.binding==="7".repeat(64) &&
    detail.snapshot.history.before===ids[0] && detail.snapshot.history.after===ids[1] &&
    detail.snapshot.files.some(f=>f.path===archived && f.status==="removed"),
    "open the removed endpoint against the exact reversed commit pair");
  await click("action","back-architecture");
  check(!detail.valid() && stage.scrollTop===73 && trendTab()==="moduleCycles" &&
    archFiles().includes(archived) && requests.length===reads && !writes.length,
    "restore the selected trend category and evidence without reads or writes");
""")

    def test_trend_chart_loads_on_demand_handles_gaps_and_keeps_the_pair_bound(self):
        self.run_map(TREND_TIMELINE + r"""
  await choose("before",3);
  await click("trendtab","imports");
  check(ranges.length===2 && ranges.at(-1)===range(3,0),"endpoints only before opt-in");
  const find=root.querySelector.bind(root), chart={innerHTML:""};
  root.querySelector=k=>k===".ht-series" ? chart : find(k);
  const original=rangeResponse;
  rangeResponse=(a,b)=>reply({...revisionReport(a,b),workspace_path:"/wrong"});
  await click("action","load-trend");
  check(ranges.at(-1)===range(2,1) && chart.innerHTML.includes("ht-gap") &&
    chart.innerHTML.includes("load-trend") && !chart.innerHTML.includes("<svg onload"),"show gaps and escape commit labels");
  rangeResponse=original;
  const retry=buttons(chart.innerHTML).find(b=>b.dataset.action==="load-trend");
  await retry.click();
  check(!chart.innerHTML.includes("ht-gap") && !chart.innerHTML.includes("load-trend") &&
    buttons(chart.innerHTML).filter(b=>b.dataset.commit).length===4,"retry the missing pair");
  check(ranges.length===4 && ranges.at(-1)===range(2,1),"retry range");
  await click("trendtab","cycles");
  check(root.innerHTML.includes("ht-plot") && ranges.length===4 && archFiles().includes(archived),
    "chart selection does not overwrite the active report or read more endpoints");
  await click("trendfilter","added");
  await click("trendrow","0");
  check(archFiles().includes(cart),"filtered cycle evidence");
  await buttons(chart.innerHTML).find(b=>b.dataset.commit===ids[1]).click();
  check(ranges.at(-1)===range(2,1) && !root.innerHTML.includes("ht-plot") &&
    trendTab()==="cycles","chart point navigates to an adjacent pair");
""")

    def test_trend_chart_never_replaces_a_newer_timeline_selection(self):
        self.run_map(TREND_TIMELINE + r"""
  await choose("before",4);
  const orig=rangeResponse, chart={innerHTML:""}, find=root.querySelector.bind(root);
  root.querySelector=k=>k===".ht-series" ? chart : find(k);
  let finish;
  rangeResponse=(a,b)=>new Promise(resolve=>finish=()=>resolve(orig(a,b)));
  const old=click("action","load-trend");
  await drain();
  check(ranges.at(-1)===range(3,2),"first batch pending");
  rangeResponse=orig;
  await choose("before",1);
  const content=chart.innerHTML, newer=root.innerHTML;
  finish();
  await old;
  check(root.innerHTML===newer && chart.innerHTML===content && ranges.at(-1)===range(1,0)
    && !root.innerHTML.includes("ht-plot"),"no stale paint or further batches");
""")

    def test_live_health_opens_trends_at_the_same_threshold(self):
        self.run_map(ARCHITECTURE_SETUP + TREND_CONTROLS + r"""
  before.edges.push(dependency(cart,price));
  await click("level","health");
  await listeners.change({target:{dataset:{threshold:""},value:"3"}});
  await click("action","health-trend");
  await click("trendtab","coupling");
  check(trendRows().length===1 && scans().at(-1)===gitUrl+"workspace&architecture=1",
    "bind saved comparison with matching threshold");
  await click("action","health-trend");
  check(!trendTab() && hasNode("legacy"),"normal graph is available");
""")

    def test_health_trend_partial_or_stale_pair_cannot_reuse_previous_evidence(self):
        self.run_map(TREND_TIMELINE + r"""
  await click("trendtab","cycles");
  check(archFiles().includes(archived),"full pair has file evidence");
  rangeResponse=(a,b)=>reply({...revisionReport(a,b),architecture:{
    status:"partial",before:olderSide,after:newerSide}});
  await click("action","older");
  check(!trendRows().length && (!trendTab() || !archFiles().length),
    "incomplete snapshots cannot generate conclusions even when edges are present");
  let finish;
  rangeResponse=(a,b)=>new Promise(resolve=>finish=()=>resolve(reply(revisionReport(a,b))));
  const pending=click("action","newer");
  await drain();
  path="/another";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  const fresh=root.innerHTML;
  finish();await pending;await drain();
  check(root.innerHTML===fresh && hasNode("cli") && !trendTab() && !archFiles().length &&
    !root.innerHTML.includes(ids[0]),"discard pending trends on workspace change");
""")

    def test_graph_parent_can_cross_history_pages_and_never_falls_back(self):
        self.run_map(TIMELINE_SETUP + r"""
  pageResponse=offset=>page(offset,offset+2);
  await api.showGit({fromGraph:true,head:ids[0],before:ids[5],after:ids[2]});
  check(offsets.join()==="0,2,4" && ranges.join()===range(5,2),"resolve exact graph pair across pages");
  await api.showGit({fromGraph:true,head:ids[1],before:ids[1],after:ids[0]});
  check(ranges.length===1 && root.innerHTML.includes("history changed"),"stale graph cannot substitute newest pair");
  let live = null;
  window.VibeMapGit = {mount:async(_,options)=>{live=options;}};
  await api.showGit();
  check(root.innerHTML.includes("pm-git") && live && !live.snapshot && !writes.length,"direct link to live Git diff");
""")

    def test_timeline_range_navigation_uses_full_ids_and_not_live_inventory(self):
        self.run_map(TIMELINE_SETUP + r"""
  await click("action","timeline");
  check(offsets.join()==="0" && ranges.join()===range(1,0),"start with the two newest commits");
  check(hasWire("billing","archive") && hasWire("billing","rates") && !hasNode("legacy"),
    "historical file membership is independent of today's tree");
  check(root.innerHTML.includes("&lt;svg") && !root.innerHTML.includes("<svg onload="),
    "escape Git subject text");
  await click("action","older");
  check(ranges.at(-1)===range(2,1),"older adjacent pair");
  await click("action","newer");
  check(ranges.at(-1)===range(1,0),"newer adjacent pair");
  await click("commit",ids[3]);
  check(ranges.at(-1)===range(4,3),"select a commit on the rail");
  await choose("after",0);
  check(ranges.at(-1)===range(4,0),"compare distant revisions");
  await choose("after",5);
  await choose("before",1);
  check(ranges.at(-1)===range(1,5),"respect the chosen comparison direction");
  await click("action","swap-revisions");
  check(ranges.at(-1)===range(5,1),"reverse the selected pair");
  await click("action","timeline");
  check(hasNode("legacy") && !hasNode("archive") && !root.innerHTML.includes(ids[1]),
    "exit restores the live comparison");
  check(!writes.length && !proposals.length && !jumps.length,"no writes or editor jumps");
""")

    def test_timeline_git_detail_and_return_are_bound_to_the_chosen_pair(self):
        self.run_map(TIMELINE_SETUP + r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git" ? slot : query(k);
  window.VibeMapGit={mount:async(_,options)=>{runs.push(options);}};
  await click("action","timeline");
  check(ranges.join()===range(1,0,"repo"),"use the restored app source scope");
  await choose("before",4);
  await click("module","archive");
  const reads=ranges.length;
  stage.scrollTop=64;
  await click("archfile",archived);
  const selected=runs[0];
  check(selected.valid() && selected.repo && selected.state.path===archived &&
    selected.snapshot.binding==="7".repeat(64) && selected.snapshot.history.before===ids[4] &&
    selected.snapshot.history.after===ids[0],"pass the bound historical report to Git");
  await click("action","back-architecture");
  check(!selected.valid() && stage.scrollTop===64 && archFiles().includes(archived) &&
    ranges.length===reads && offsets.length===1,"restore history without another scan");
  await click("level","module");
  check(!hasNode("archive") && !changes.length && !writes.length,"keep the live layout intact");
""",layout_setup=EDGE_SETUP)

    def test_timeline_loads_earlier_commits_and_rejects_wrong_endpoints(self):
        self.run_map(TIMELINE_SETUP + r"""
  pageResponse=offset=>offset ? page(offset,6) : page(0,4);
  await click("action","timeline");
  await click("action","more-history");
  check(offsets.join()==="0,4" && root.innerHTML.includes(ids[4]) &&
    root.innerHTML.includes(ids[0]),"append the next page without losing the current one");
  rangeResponse=(a,b)=>reply({...revisionReport(a,b),history:{before:ids[0],after:b}});
  await click("commit",ids[4]);
  check(ranges.at(-1)===range(5,4) && !hasNode("archive") && !archFiles().length,
    "never show an older report or mismatched endpoints for the new selection");
""")

    def test_timeline_refresh_and_scope_switch_retain_a_nonadjacent_pair(self):
        self.run_map(TIMELINE_SETUP + r"""
  pageResponse=offset=>offset ? page(offset,6) : page(0,4);
  await click("action","timeline");
  await click("action","more-history");
  await choose("before",5);
  await choose("after",1);
  check(ranges.at(-1)===range(5,1),"non-adjacent pair spans two pages");
  const reads=ranges.length;
  await click("action","refresh");
  check(ranges.length===reads+1 && ranges.at(-1)===range(5,1) && hasNode("archive"),
    "refresh keeps both endpoints while the history head is unchanged");
  await click("action","scope");
  check(ranges.at(-1)===range(5,1,"repo") && scans().length===1 && hasWire("billing","archive"),
    "change only the scan scope, without substituting a live Git comparison");
""")

    def test_timeline_response_cannot_follow_the_user_into_another_workspace(self):
        self.run_map(TIMELINE_SETUP + r"""
  let finish;
  rangeResponse=(a,b)=>new Promise(done=>finish=()=>done(reply(revisionReport(a,b))));
  const loading=click("action","timeline");
  await drain();
  check(ranges.length===1,"waiting for commit pair");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  const next=root.innerHTML;
  finish();await loading;await drain();
  check(root.innerHTML===next && hasNode("cli") && !hasNode("archive") &&
    !root.innerHTML.includes(ids[1]) && offsets.length===1,"late historical comparison discarded");
""")

    def test_timeline_latest_pair_wins_when_requests_finish_out_of_order(self):
        self.run_map(TIMELINE_SETUP + r"""
  await click("action","timeline");
  let finish;
  rangeResponse=(a,b)=>new Promise(done=>finish=()=>done(reply(revisionReport(a,b))));
  const first=click("commit",ids[2]);
  await drain();
  check(ranges.at(-1)===range(3,2),"first comparison started");
  rangeResponse=(a,b)=>reply({...revisionReport(a,b),files:[],
    architecture:{status:"ok",before:after,after}});
  await click("commit",ids[3]);
  const latest=root.innerHTML;
  check(ranges.at(-1)===range(4,3) && hasNode("cli") && !hasNode("archive"),"second pair rendered");
  finish();await first;await drain();
  check(root.innerHTML===latest,"late completion did not replace the displayed pair");
""")

    def test_timeline_does_not_request_a_pair_for_a_single_commit_or_another_project(self):
        self.run_map(TIMELINE_SETUP + r"""
  pageResponse=()=>reply({ok:true,status:"ok",workspace_path:workspace,head:ids[0],
    commits:[versions[0]],more:false});
  await click("action","timeline");await drain();
  check(offsets.length===1 && !ranges.length,"a single commit has no valid pair");
  await click("level","module");
  pageResponse=()=>reply({ok:true,status:"ok",workspace_path:"/elsewhere",head:ids[0],
    commits:versions,more:false});
  await click("level","architecture");
  await click("action","timeline");await drain();
  check(offsets.length===2 && !ranges.length && !root.innerHTML.includes(ids[1]),
    "reject cross-workspace history before requesting any pair");
""")

    def test_git_tab_loads_on_demand_and_releases_the_previous_scope(self):
        self.run_map(r"""
  const runs=[],slot={isConnected:true},query=root.querySelector;
  root.querySelector=k=>k===".pm-git"?slot:query(k);
  window.VibeMapGit={mount:async(el,options)=>{check(el===slot,"Git container");runs.push(options);}};
  check(!runs.length && requests.every(url=>!url.includes("/git")),"no Git work before opening");
  await click("level","git");
  check(runs.length===1 && runs[0].valid() && !runs[0].repo && runs[0].currentFile===cli,"first scope");
  runs[0].state.query="function";
  await click("action","scope");
  check(runs.length===2 && !runs[0].valid() && runs[1].repo && !runs[1].state.query,"isolate scopes");
  await click("level","module");
  check(!runs[1].valid() && root.innerHTML.includes("mg-node"),"back to canvas");
  unavailable=true; currentData={...data,files:[],edges:[],python:{scanned:0,files:[],imports:[],calls:[]}};
  await click("action","refresh");
  await click("level","git");
  check(runs.length===3 && runs[2].valid(),"deleted files remain reviewable without proposals");
  api.onDeactivate();
  check(!runs[2].valid(),"invalidate on exit");
""")

    def test_changes_without_proposals_has_read_only_example(self):
        self.run_map(r"""
  queue.length=0;
  await click("action","refresh");
  await click("level","changes");
  delayed=reply({ok:true,example:true,target_path:"checkout/summary.py",
    diff:{ok:true,status:"empty",functions:[],calls:[],imports:[],scanned:2}});
  await click("action","example");
  check(root.innerHTML.includes("Read-only example") && root.innerHTML.includes("checkout/summary.py") &&
    !root.innerHTML.includes("data-proposal=") && !proposals.length,"standalone demo");
""")

    def test_project_layout_restores_scope_and_context_before_first_render(self):
        self.run_map(r"""
  check(requests.includes("/api/workspace/project-map?scope=repo"),"restore scope before scanning");
  check(root.innerHTML.includes("Import path · 2 steps") && lastBind.layout.zoom===1.5,"restore trace and viewport");
  check(!changes.length,"opening does not write");
  const old=lastBind;
  lastBind.onSave({zoom:2,x:.1,y:0,nodes:[{id:"gone",x:.4,y:.2},{id:"rates",x:.6,y:.5}]});
  await drain();
  check(changes.length===1 && changes[0].scope==="repo" && changes[0].layout.nodes.length===1 &&
    changes[0].layout.selected==="rates" && changes[0].layout.trace.to==="rates","save current context only");
  await click("action","scope");
  await drain();
  check(lastBind.layout===null && changes[1].scope==="workspace" && !("layout" in changes[1]),"separate scope");
  await click("action","scope");await drain();
  check(lastBind.layout.zoom===2 && root.innerHTML.includes("Import path · 2 steps"),"scope switch restores");
  lastBind.onSave(null);await drain();
  check(changes[3].layout===null,"clear only current scope");
  await listeners.click({target:{closest:()=>({dataset:{action:"undo-layout"}})}});
  await drain();
  check(changes[4].layout.zoom===2 && lastBind.layout.zoom===2,"undo reset is persisted");
  path="/next";currentData={...data,workspace_path:path};
  events["vibedoc:workspace-changed"]();await drain();
  check(lastBind.layout===null && !root.innerHTML.includes("Import path · 2 steps"),"no leakage across workspaces");
  old.onSave({zoom:3,x:0,y:0,nodes:[]});
  check(changes.length===5,"old graph cannot save into new project");
""",layout_setup=LAYOUT_SETUP)

    def test_layout_save_order_offline_recovery_and_failed_write(self):
        self.run_map(r"""
  const frames=[],store=await window.VibeMapLayout.open(path,"",()=>frames.push("update"));
  const make=zoom=>({zoom,x:0,y:0,nodes:[]});
  check(store.status("workspace")==="offline","loading error is visible");
  store.save("workspace",make(1.2));
  check(!writes.length,"no write when identity is unknown");
  enabled=true;
  await store.retry("workspace");await drain();
  check(writes.length===1 && store.status("workspace")==="saved","retry after load failure");
  let finish;
  flight=new Promise(done=>finish=done);
  store.save("workspace",make(1.4));
  store.save("workspace",make(1.6));
  store.save("workspace",null);
  check(writes.length===2,"one in-flight write per project");
  flight=null;finish({ok:false});await drain();
  check(writes.length===3 && writes[2].layout===null && store.status("workspace")==="reset","last action wins");
  flight=Promise.resolve({ok:false});
  store.undo("workspace");await drain();
  check(store.status("workspace")==="failed" && store.get("workspace").zoom===1.6,"failure preserves local changes");
  flight=null;await store.retry("workspace");await drain();
  check(store.status("workspace")==="saved" && writes[4].layout.zoom===1.6,"failed POST can be retried");
  store.save("workspace",make(2),true);
  store.save("workspace",make(3),true);
  check(writes.length===5,"gesture writes delayed");
  await store.flush();
  check(writes.length===6 && writes[5].layout.zoom===3,"final gesture value flushed");
""",layout_setup=r"""
const previous=fetch,writes=[];
let enabled=false,flight;
function setTimeout(){return 1;}
function clearTimeout(){}
fetch=async(url,opts)=>{
  if(!url.endsWith("/layout"))return previous(url,opts);
  if(!enabled)return {ok:false};
  const layout_id="a".repeat(64);
  if(opts.method!=="POST")return reply({ok:true,workspace_path:path,remote_session:"",layout_id,scope:"workspace",layouts:{}});
  const job=JSON.parse(opts.body);writes.push(job);
  return flight || reply({ok:true,layout_id,scope:job.scope});
};
""")
