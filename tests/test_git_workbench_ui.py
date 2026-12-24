"""Drive the real Git dialog coordinator without a live repository or desktop secrets."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_git_operations_ui import ENGINE

JS = Path(__file__).resolve().parents[1] / "ui" / "git-workbench.js"
HARNESS = r"""
const log = typeof print==="function" ? print : console.log;
const check=(b,msg)=>{if(!b) throw Error(msg);};
let workspace="/tmp/sample & #2", remote="", draft=false, ctx, reads=0, actions=[], pair;
const events={}, ui={}, buttons={};
const window={
  addEventListener:(name,f)=>events[name]=f,
  VibeRemoteSSH:{getSession:()=>({session_id:remote})},
  VibeDocHost:{getState:()=>({workspaceProfile:{path:workspace,name:"<sample>"}}),hasUnsavedDraft:()=>draft},
  VDGitHistory:{mount:(_,context)=>ctx=context},
  VDGitOperations:{mount:(_,context)=>ctx=context},
  VibeProjectMap:{showGit:p=>pair=p},
  VibeNativeShellBridge:{canConfirmNative:()=>true,confirmedPost:async(route,body)=>{
    actions.push({route,body});return {data:{ok:true,workspace_path:workspace}};
  }}
};
const document={
  getElementById:()=>null, body:{appendChild(){}},
  createElement:()=>({showModal(){this.open=true;},close(){this.open=false;},remove(){},
    querySelector:key=>ui[key]||(ui[key]={focus(){},value:"",querySelector:k=>buttons[k]||(buttons[k]={value:""})}),
    setAttribute(){},removeAttribute(){}})
};
const location={href:"http://localhost/"};
class URL {
  constructor(url) {this.path=url;this.searchParams={set:(k,v)=>{this[k]=v;}};}
}
class AbortController {constructor(){this.signal={aborted:false};} abort(){this.signal.aborted=true;}}
const row={task:"test",task_title:"<script>",title:"Invoice",revision:2,groups:[],
  source:"mcp",disk:"candidate",head:"base",status:"draft",target_path:"a&b.md",proposal_id:"p1",updated_at:1800000000};
async function fetch(url){
  check(url.workspace===workspace,"workspace pinned on local read");
  reads++;
  return {json:async()=>({ok:true,workspace_path:workspace,items:[row],head:"abcd"})};
}
async function mustFail(p,code){
  try {await p;}catch(e){check(e.code===code,"wrong guard "+e.code);return;}
  throw Error("expected "+code);
}
"""
CASE = r"""
(async()=>{
 const tool=window.VibeGitWorkbench;
 await tool.open("ops");
 draft=true;
 await mustFail(ctx.post("/action",{action:"pull"}),"draft");
 draft=false;
 await ctx.post("/action",{action:"stage",paths:["a.md"]});
 check(actions.length===1 && actions[0].route==="/api/workspace/git/action" &&
   actions[0].body.workspace===workspace && !reads,"native confirmation only");
 const old=ctx;
 await tool.open("tasks");
 await mustFail(old.post("/action",{action:"commit"}),"workspace_changed");
 const feed=buttons[".vgw-feed"];
 check(feed.innerHTML.includes("a&amp;b.md") && feed.innerHTML.includes("&lt;script&gt;") &&
  feed.innerHTML.includes("MCP") && !feed.innerHTML.includes("1970"),"safe task rendering and timestamp");
 buttons.select.value="rejected";buttons.select.onchange();
 check(!feed.innerHTML.includes("<article>"),"task filter");
 await tool.open("graph");
 ctx.compare("a","b","h");
 check(pair.fromGraph && pair.head==="h" && pair.before==="a" && pair.after==="b","graph deep link");
 await tool.open("ops");
 workspace="/new";
 await mustFail(ctx.post("/action",{action:"commit"}),"workspace_changed");
 events["vibedoc:workspace-changed"]();
 check(ctx.signal.aborted,"workspace closes dialog");
 remote="ssh";
 await tool.open("ops");
 check(ctx.signal.aborted && actions.length===1 && reads===1,"remote blocked");
 log("ok");
})().catch(e=>log(String(e)+" "+e.stack));
"""


class GitDialogTest(unittest.TestCase):
    @unittest.skipUnless(ENGINE, "JavaScriptCore or Node required")
    def test_dialog_navigation_and_write_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "workbench.js"
            script.write_text(HARNESS + JS.read_text(encoding="utf8") + CASE, encoding="utf8")
            self.assertEqual(subprocess.check_output([ENGINE, str(script)], text=True).strip(), "ok")
