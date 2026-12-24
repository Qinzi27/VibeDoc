"""Check semantic Git views against real line coordinates and the Git panel."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.git_changes import _compare
from tests.test_map_git_ui import ENGINE, HARNESS, SCRIPT

UI = SCRIPT.parent
SOURCES = ("content-index.js", "table-explorer.js", "git-content-diff.js", "map-git.js")


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class GitContentTests(unittest.TestCase):
    def view(self, name, before, after, case):
        detail = _compare(name, before, after, detail=True)
        source = [
            HARNESS, *((UI / item).read_text(encoding="utf-8") for item in SOURCES),
            "(async()=>{",
            "const [file,pair]=" + json.dumps([name, detail]) + ";",
            """
const api = window.VibeGitContentDiff;
const equal = (a,b) => check(JSON.stringify(a)===JSON.stringify(b), JSON.stringify([a,b]));
const model = () => api.analyze(file,pair);
const render = (preview=false) => api.create(file,pair,{
  t: (a,b)=>b, labels: ["abc", "def"], preview, tag:v=>v,
  esc:v=>v.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
});
""", case, 'log("ok");})().catch(e=>log(String(e)+" "+e.stack));',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "content-git.js"
            script.write_text("\n".join(source), encoding="utf-8")
            proc = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout.strip(), "ok", proc.stdout + proc.stderr)

    def test_heading_paths_duplicates_moves_and_paragraph_coordinates(self):
        before = """# One
## Methods
old

another
## Methods
same
# Two
## Methods
unaffected
"""
        after = before.replace("old", "new").replace("another", "changed").replace("# Two", "# Added\n# Two")
        self.view("notes.MDX", before, after, """
const {sections}=model();
equal(sections.map(s=>[s.title,s.status,s.moved]),[
  ["One › Methods","modified",false], ["Added","added",false]]);
equal(sections[0].after.paragraphs,[{line:3,text:"new"},{line:5,text:"changed"}]);
const html=render().html;
check(html.includes('data-git-side="after" data-line="5"') && html.includes("changed"),html);
""")
        self.view("order.md", "# One\n# Two\n", "# Two\n# One\n", """
equal(model().sections.map(s=>[s.title,s.moved]),[["Two",true],["One",true]]);
""")

    def test_incremental_paragraph_reveal_keeps_exact_line_targets(self):
        self.view("text.md", "# Intro\n", "# Intro\nA\n\nB\n\nC\n\nD\n\n<script>\n", """
const view=render();
check(view.html.includes('data-gcd-more="0"') && !view.html.includes("&lt;script&gt;"),"first paragraphs");
const part={dataset:{gcd:"0"},querySelector:()=>null,addEventListener(n,fn){this[n]=fn;}};
view.bind({querySelectorAll:()=>[part]});
const btn={dataset:{gcdMore:"0",offset:"3"},previousElementSibling:{querySelector:()=>null},
  insertAdjacentHTML(_,html){this.html=html;},remove(){this.removed=true;}};
part.click({target:{closest:()=>btn}});
check(btn.removed && btn.html.includes('data-line="10"') && btn.html.includes("&lt;script&gt;") &&
  !btn.html.includes("<script>"),btn.html);
""")

    def test_csv_multiline_records_keyed_comparison_and_embedded_html(self):
        before = '\ufeffid,note,value\r\nA,"a,b\r\ncontinued",0\r\n\r\nB,"a""b",12\r\nC,none,3\r\n'
        after = 'id,value,note\nB,15,"a""b"\nA,0,"a,b\r\ncontinued"\nD,0,<script>\n'
        self.view("metrics.csv", before, after, """
const m = model().tables[0].model;
equal(m.left.rows.map(r=>r.line),[2,5,6]);
equal(m.right.rows.map(r=>r.line),[2,3,5]);
const {shown,counts}=m.changes(0);
equal(counts,{added:1,removed:1,modified:1,cells:1,moved:2});
equal(shown.map(r=>r.status||"move"),["modified","move","added","removed"]);
const html=render().html;
check(!html.includes("<script>") && html.includes("&lt;script&gt;") &&
  html.includes('<del>12</del><ins>15</ins>') && html.includes('data-line="5"'),html);
""")

    def test_duplicate_and_blank_keys_use_position_alternative_key_is_selectable(self):
        self.view("file.tsv", "group\tid\tlabel\nx\ta\t1\nx\tb\t2\n",
                  "group\tid\tlabel\nx\tb\t3\nx\ta\t1\n", """
const modelTable = model().tables[0].model;
check(!modelTable.keys.includes(0) && modelTable.keys.includes(1),"eligible row keys");
equal(modelTable.changes(-1).counts.cells,4);
equal(modelTable.changes(1).counts.cells,1);
const view=render(), select={addEventListener(name,fn){ this[name]=fn; }},slot={};
check(view.html.includes('value="-1" selected'), "default to position");
const part={dataset:{gcd:"0"},querySelector:q=>q==="select"?select:slot,addEventListener(){}};
view.bind({querySelectorAll:()=>[part]});
select.change({target:{value:"1"}});
check(slot.innerHTML.includes("1 changed cell") && slot.innerHTML.includes("2 moved"),slot.innerHTML);
""")
        self.view("empty.csv","key,value\n,1\n","key,value\nA,1\n",
                  "check(!model().tables[0].model.keys.includes(0),'missing keys');")

    def test_markdown_escaped_pipes_in_tables_ignores_fences(self):
        before = """# Main
~~~md
# Fake
| Z |
|---|
| 5 |
~~~
| Key | Amount |
| --- | --- |
| A\\|B | 2 |
"""
        self.view("report.markdown", before, before.replace("5", "9").replace("2", "3"), """
const {sections,tables} = model();
equal(sections.map(s=>s.title),["Main"]);
equal(tables.length,1);
const table=tables[0].model;
equal(table.left.rows[0].cells,["A|B","2"]);
equal(table.left.rows[0].line,10);
equal(table.changes(0).counts.cells,1);
const html=render(true).html;
check(html.includes("data-preview-line") && html.includes("<del>2</del><ins>3</ins>"), html);
""")

    def test_header_and_row_additions_removals_and_long_prefix(self):
        prefix = "a" * 500
        self.view("records.csv",f"id,b,old\nx,{prefix}1,y\nz,2,v\n",f"id,b,new\nx,{prefix}2,n\nq,6,x\n", """
const html=render().html;
check(html.includes("1</del><ins>…") && html.includes("<del>old</del>") && html.includes("<ins>new</ins>"),html);
equal(model().tables[0].model.changes(0).counts,{added:1,removed:1,modified:1,cells:3,moved:0});
""")
        self.view("new.csv","","id,k\nA,1\nB,2\n", """
check(render().html.includes("+2"),"new file");
equal(model().tables[0].model.changes(-1).counts.added,2);
""")
        self.view("old.md","# Removed\n\nHello!","", """
const {sections}=model();
equal(sections[0].status,"removed");
check(render().html.includes("Hello!"),"retains old excerpt");
""")

    def test_malformed_ragged_and_oversized_tables_keep_line_comparison(self):
        for value in ['a,b\n"open,1', 'a,b\n1,2,3\n', 'x,' * 128 + 'y\n', 'a,b\n1,2\u2028z']:
            with self.subTest(value=value[:10]):
                self.view("bad.csv", "a,b\n", value, """
const html=render().html;
check(html.includes("line comparison") && !html.includes("<table>"),html);
""")

    def test_git_tab_filter_uses_bound_snapshots_and_read_only_history(self):
        self.view("notes.md","# Note\nprevious\n","# Note\ncurrent\n", """
const history={before:"a".repeat(40),after:"b".repeat(40)};
report.files.push({path:file,added:1,removed:1,status:"modified",protected:[]});
const snapshot={...report,workspace_path:workspace,head:history.after,history};
state.path=file;
pane.querySelectorAll=()=>[];
read=path=>response({...detail(path),history,detail:pair});
await mount(snapshot);
await click({gitFilter:"content"});
check(list.innerHTML.includes(file) && !list.innerHTML.includes(notes),list.innerHTML);
const html=pane.innerHTML;
check(html.includes("Sections &amp; paragraphs") || html.includes("Sections & paragraphs"),html);
check(html.includes("aaaaaaaa") && html.includes("bbbbbbbb") && !html.includes("HEAD"),html);
check(!html.includes("data-keep") && !html.includes("data-preview"),"read only");
await click({gitSide:"after",line:"2",contentJump:"1"});
equal(jumps,[["after",2]]);
check(requests.length===1 && requests[0][0].includes("before="+history.before+"&after="+history.after),"bound read");
""")

    def test_page_navigation(self):
        self.view("large.csv", "", "id,x\n" + "".join(f"A{i},{i}\n" for i in range(15)), """
const view=render(),slot={querySelector:()=>({focus(){}})};
const part={dataset:{gcd:"0"},querySelector:q=>q==="select"?null:slot,addEventListener(n,fn){this[n]=fn;}};
view.bind({querySelectorAll:()=>[part]});
check(view.html.includes("1 / 2") && !view.html.includes("A14"),"first page");
part.click({target:{closest:q=>q.includes("step")?{dataset:{gcdStep:"1"}}:null}});
check(slot.innerHTML.includes("2 / 2") && slot.innerHTML.includes("A14"),"second page");
""")
