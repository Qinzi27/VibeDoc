"""Exercise the impact panel's markup, selection and jump handlers in JS."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.review_impact import build_review_impact

MODULE = Path(__file__).resolve().parents[1] / "ui" / "review-impact.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")


class ImpactViewTests(unittest.TestCase):
    def check_script(self, script, impact=None):
        runtime = str(JSC) if JSC.is_file() else shutil.which("node")
        if not runtime:
            self.skipTest("Requires JavaScriptCore or Node")
        harness = """
const window = {};
function check(ok, why) { if (!ok) throw new Error(why); }
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "impact-test.js"
            path.write_text(harness + MODULE.read_text(encoding="utf-8")
                            + "\nconst view = window.VibeReviewImpact, impact = " + json.dumps(impact)
                            + ";\n" + script, encoding="utf-8")
            result = subprocess.run([runtime, str(path)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_call_direction_selection_and_snapshot_lines(self):
        base = "def score(): return old()\ndef old(): return 1\ndef main(): return score()\n"
        candidate = "def score(): return fresh()\ndef fresh(): return 2\n\ndef main(): return score()\n"
        impact = build_review_impact(base, candidate)
        self.check_script(r"""
const html = view.render(impact, true);
check(html.includes("Called by · 1") && html.includes("Calls · 2"), "directions");
check(html.includes("Removed call · View old · Before line 2"), "removed edge");
check(html.includes("Added call · View fresh · After line 2"), "new edge");
check(html.includes("Retained call · View main · After line 4"), "existing caller moved");
check(!html.includes("main · Unchanged</option>"), "focus selector must only include changed functions");
const graph = html.match(/data-graph="([^"]+)"/)[1].replace(/&quot;/g, '"');
const select = {}, diagram = {}, problem = {}, jumps = [];
const card = {
  dataset: {graph, en:"1"},
  querySelector(name) { return {"select":select, ".ri-diagram":diagram, ".ri-problem":problem}[name]; }
};
view.bind({querySelector: () => card}, (side, line) => { jumps.push([side, line]); return side === "after"; });
for (const [id, side] of [["old", "before"], ["fresh", "after"]]) {
  select.value = html.match(new RegExp('<option value="([0-9]+)">' + id + ' ·'))[1];
  select.onchange();
  check(diagram.innerHTML.includes("Called by · 1") && diagram.innerHTML.includes("Calls · 0"), id);
  const button = diagram.innerHTML.match(/class="ri-lines"><button[^>]+data-side="(\w+)" data-line="(\d+)"/);
  diagram.onclick({target: {closest() { return {dataset:{side:button[1], line:button[2]}}; }}});
  check(Boolean(problem.textContent) === (side === "before"), "unavailable line feedback");
}
check(JSON.stringify(jumps) === '[["before",2],["after",2]]', "jump to the correct snapshot");
""", impact)

    def test_unavailable_partial_and_recursive_graphs(self):
        self.check_script(r"""
check(view.render(null, true) === "", "unrelated files");
for (const status of ["invalid", "too_large", "empty"]) {
  const html = view.render({status}, false);
  check(html.includes("函数影响范围") && !html.includes("ri-arrow") && !html.includes("button"), status);
}
const name = 'handler"><img src=x>';
const html = view.render({
  status:"ok", truncated:true,
  nodes:[{id:name, after_line:3, before_line:null, status:"added"}],
  edges:[{source:name, target:name, status:"added"}, {source:name,target:"missing",status:"unchanged"}]
}, false);
check(!html.includes("<img") && html.includes("&lt;img"), "escape function names");
check(html.includes("仅展示部分结果") && html.includes("递归 · 新增调用"), "partial graph with recursion");
check(!html.includes("ri-arrow") && !html.includes('data-side="before"'), "no fabricated edge or line");
""")

    def test_two_hop_paths_follow_the_selected_snapshot(self):
        before = "def price(): return 1\ndef bill(): return price()\ndef show(): return bill()\n"
        after = "\n" + before.replace("return 1", "return 2").replace("show", "receipt")
        impact = build_review_impact(before, after)
        self.check_script(r"""
const html = view.render(impact, true);
check(html.includes("Indirect calls · 2 paths"), "both paths");
const rows = html.split('<div class="ri-path ri-').slice(1);
check(rows.length === 2, "expected exactly two paths");
const old = rows.find(row=>row.startsWith("removed"));
const fresh = rows.find(row=>row.startsWith("added"));
check(old.includes("View show · Before line 3") && old.includes("View bill · Before line 2") &&
      old.includes("View price · Before line 1") && !old.includes('data-side="after"'), "old snapshot");
check(fresh.includes("View receipt · After line 4") && fresh.includes("View bill · After line 3") &&
      fresh.includes("View price · After line 2") && !fresh.includes('data-side="before"'), "new snapshot");
""", impact)

    def test_removed_definition_warns_about_unchanged_callers_only(self):
        before = "def old(): return 1\ndef main(): return old()\n"
        self.check_script(r"""
check(view.render(impact, true).includes("Check these unchanged callers for stale references. main"), "warning");
""", build_review_impact(before, "def main(): return old()\n"))
        self.check_script(r"""
check(!view.render(impact, true).includes("ri-warning"), "updated caller should not trigger a warning");
""", build_review_impact(before, "def main(): return 0\n"))

    def test_crossfile_nodes_preview_only_matching_snapshot_and_discard_late_results(self):
        before = "def total(): return 1\ndef tax(): return 0\n"
        impact = build_review_impact(before, before.replace("return 1", "return 2").replace("return 0", "return 1"))
        self.check_script(r"""
const html = view.render(impact, true, {proposal:{proposal_id:"p"},revision:{binding_digest:"b"}});
check(html.includes("Find cross-file calls") && html.includes('data-function="total"'), "entry");
const status={}, label={}, scan={querySelector:key=>key==="[data-scan-label]" ? label : null}, preview={}, path={}, close={}, select={};
const document={activeElement:null};
const source={hidden:true,scrollIntoView(){},querySelector:k=>({pre:preview,code:path,"[data-close]":close}[k])};
const workspace={dataset:{proposal:"p",binding:"b",function:"total"},
  querySelector:k=>({"[data-scan]":scan,'[role="status"]':status,".ri-source":source}[k])};
const diagram={};
const card={dataset:{en:"1",graph:JSON.stringify(impact)},querySelector:k=>(
  {"select":select,".ri-diagram":diagram,".ri-problem":{},".ri-workspace":workspace}[k])};
let version="one", stale=false, delay=false, resolveSlow;
async function fetch(url) {
  if(url==="/api/review/impact?id=p&binding=b") {
    return {ok:!stale,status:stale?409:200,json:async()=>({ok:true,proposal_id:"p",binding_digest:"b",
      scanned:5,truncated:true,status:"ok",edges:[
        {source:"invoice",target:"total",direction:"incoming",status:"unchanged",path:"invoice.py",line:2,digest:"one"},
        {source:"tax",target:"rate",direction:"outgoing",status:"added",path:"a/<x>.py",line:1,digest:"two"}]})};
  }
  if(url==="/api/document?path=a%2F%3Cx%3E.py") {
    return {ok:true,json:async()=>({path:"a/<x>.py",base_digest:"two",raw_text:"def rate(): return 0.5\n"})};
  }
  check(url==="/api/document?path=invoice.py","source path");
  if(delay) await new Promise(resolve=>resolveSlow=resolve);
  return {ok:true,json:async()=>({path:"invoice.py",base_digest:version,raw_text:"# <test>\ndef invoice(): return total()\n"})};
}
view.bind({querySelector:()=>card},()=>true);
function node(i){return {dataset:{external:i},setAttribute(k,v){this[k]=v},focus(){}};}
const invoice=node("0"), rate=node("1");
const click=button=>diagram.onclick({target:{closest(){return button;}}});
(async()=>{
  await scan.onclick();
  check(html.includes('data-scan-label>Find cross-file calls') && label.textContent==="Scan again","rescan label");
  check(status.textContent.includes("Partial") && diagram.innerHTML.includes("invoice.py") &&
    diagram.innerHTML.includes("Called by · 1") && !diagram.innerHTML.includes("a/&lt;x&gt;"),"incoming scan");
  await click(invoice);
  check(!source.hidden && invoice["aria-expanded"]==="true" && preview.innerHTML.includes("ri-current-line") &&
    preview.innerHTML.includes("&lt;test&gt;") && path.textContent==="invoice.py · L2","source");
  close.onclick();
  check(source.hidden && invoice["aria-expanded"]==="false", "close");
  version="two";
  await click(invoice);
  check(preview.textContent.includes("File changed"),"stale preview");
  await click(invoice);
  version="one";
  delay=true;
  const slow=click(invoice);
  select.value="1";
  select.onchange();
  check(source.hidden && diagram.innerHTML.includes("Calls · 1") && diagram.innerHTML.includes("&lt;x&gt;.py")
    && !diagram.innerHTML.includes("invoice.py"),"other function outgoing links");
  await click(rate);
  resolveSlow();
  await slow;
  check(preview.innerHTML.includes("def rate") && !preview.innerHTML.includes("invoice"), "late preview ignored");
  stale=true;
  await scan.onclick();
  check(source.hidden && !diagram.innerHTML.includes("data-external") && status.textContent.includes("Proposal changed"),"stale proposal");
})().catch(e=>{ if(typeof quit === "function") {print(e);quit(1);} else {console.error(e);process.exit(1);} });
""", impact)
