"""Exercise the browser index with real VibeDoc parser snapshots."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.parser import parse_document

ROOT = Path(__file__).resolve().parents[1]
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ContentIndexTests(unittest.TestCase):
    def run_case(self, name, text, case):
        snapshot = parse_document(text, name)
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "index.js"
            script.write_text("\n".join([
                "const window={};", (ROOT / "ui/content-index.js").read_text(encoding="utf-8"),
                "const [name,source,parsed]=" + json.dumps([name, text, snapshot]) + ";",
                """
                function check(ok, why){ if (!ok) throw new Error(why); }
                const {build,toggleTask}=window.VibeContentIndex;
                const original=JSON.stringify(parsed);
                const {items,lineCount,truncated}=build(name,source,parsed);
                check(!truncated && lineCount===parsed.total_lines, "source coordinates");
                check(original===JSON.stringify(parsed), "do not mutate the editor snapshot");
                for (const item of items) {
                  const seg=parsed.segments.find(s=>s.id===item.segId);
                  check(seg && seg.start_line<=item.line && seg.end_line>=item.line, "segment "+item.line);
                  check(item.line<=item.endLine && item.endLine<=lineCount, "range "+item.line);
                }
                """, case,
            ]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_headings_tasks_and_tables_follow_source_order(self):
        self.run_case("report.MDX", """---
title: Ignore
# metadata
- [ ] fake
...
# 摘要
## 重名 ##
- [X] 第一项
  * [ ] 第二项
## 重名
| 项目 | 数量 |
| :--- | ---: |
| A | 12 |
| B | -9 |
###### Detail
<h4 align="center"><b>Read</b> me</h4>
# 结论
""", """
const ranges=items.map(n=>[n.type,n.line,n.endLine,n.level].join("/"));
check(ranges.join()==="heading/6/16/1,heading/7/9/2,task/8/8/3,task/9/9/3,heading/10/16/2,table/11/14/3,heading/15/15/6,heading/16/16/4,heading/17/17/1",ranges);
check(items[1].title===items[4].title && items[1].title==="重名","duplicate titles");
check(items[2].done && !items[3].done && items[3].title==="第二项","task state");
check(items[5].title==="项目 · 数量" && items[7].title==="Read me","labels");
""")

    def test_table_titles_handle_blank_cells_and_pipes(self):
        self.run_case("report.md", "| | A\\|B | Amount |\n| --- | --- | --- |\n| z | 1 | 5 |", """
check(items.length===1 && items[0].title==="A|B · Amount","table label");
""")

    def test_fences_cross_ai_segments_and_hide_markdown_syntax(self):
        self.run_case("notes.md", """# Start
```python
# @AI:LOCK
def ignore():
    pass
# @AI:END
# false heading
- [ ] example
```
~~~~shell
~~~
# false heading
| fake |
| --- |
~~~~
````
```
- [x] example
````
## Real
```js
- [ ] unfinished
""", """
const spans=items.map(i=>i.type+" "+i.line+"-"+i.endLine);
check(spans.join()==="heading 1-22,code 2-9,ai 3-6,code 10-15,code 16-19,heading 20-22,code 21-22",spans);
check(items[2].tag==="LOCK" && items[2].title==="def ignore():","fenced AI metadata");
check(items[3].title==="shell" && items[4].title==="text","language labels");
""")

    def test_outline_and_rendered_tasks_after_fenced_ai_blocks(self):
        for marker in ("~~~~", "````"):
            with self.subTest(marker=marker):
                text = "\n".join(["# Real", marker + "md", marker[:3], "## Literal",
                                  "# @AI:LOCK", "value", "# @AI:END", "- [ ] sample", marker,
                                  "## After", "- [ ] check"])
                doc = parse_document(text, "report.md")
                self.assertEqual([n["start_line"] for n in doc["flowchart"]["nodes"]], [1, 5, 10])
                self.assertEqual(doc["segments"][-1]["fence_marker"], marker)
                renderer = (ROOT / "ui/renderers.js").read_text(encoding="utf-8")
                self.run_case("report.md", text, renderer + r"""
const html=parsed.segments.map(s=>window.VibeRendererRegistry.renderSegment(s,name)).join("");
check(items.map(i=>i.line).join()==="1,2,5,10,11","lines");
check(html.includes('data-content-line="11" class="md-task-li') && !html.includes('data-content-line="8" class="md-task-li'),"visible tasks");
""")

    def test_comments_and_governed_tasks_are_excluded(self):
        self.run_case("tasks.mdc", """<!--
- [ ] hidden
# ignored
-->
# Visible <!-- explanation -->
Check `<!--` syntax.
- [ ] visible
<!-- @AI:LOCK -->
- [ ] governed
<!-- @AI:END -->
- [x] visible again
Notes <!--
- [x] hidden
-->
""", """
const visible=items.map(i=>i.type+" "+i.line);
check(visible.join()==="heading 5,task 7,ai 8,task 11",visible);
check(items[0].title==="Visible" && items[2].tag==="LOCK","metadata");
check(toggleTask(source,items[2])===null,"governed item");
""")

    def test_task_edits_preserve_whitespace_mixed_endings_and_duplicate_labels(self):
        self.run_case("tasks.md", "\ufeff# 📝\r\n- [ ] Same  \r\n\t* [ ] Same  \r1. [X] Last\n", r"""
const [head,first,second,last]=items;
check(toggleTask(source,second)===source.replace("* [ ]","* [x]"),"one exact marker");
const unchecked=toggleTask(source,last);
check(unchecked===source.replace("1. [X]","1. [ ]"),"numbered item");
check(toggleTask(unchecked,build(name,unchecked,parsed).items[3],source)===source,"restore uppercase");
check(toggleTask(source,head)===null && toggleTask(source,null)===null,"not a task");
check(toggleTask(source,{...first})===null,"detached copy");
check(toggleTask(source+"!",second)===null && toggleTask(source.replace("📝","📌"),second)===null,"stale snapshot");
const draft=toggleTask(source,first);
check(toggleTask(draft,second)===null,"rebuild after toggle");
check(toggleTask(draft,build(name,draft,parsed).items[1])===source,"round trip");
first.line++;
check(toggleTask(source,first)===null,"mutated target");
""")

    def test_txt_banner_and_code_outline(self):
        self.run_case("notes.txt", "=====\nTitle\nAuthor\n=====\n\n## Second\nMore\n", """
check(items.length===2 && items[0].title==="Title" && items[1].level===2,"text banner");
""")
        self.run_case("module.py", """import sys

# @AI:EDIT
def checkout():
    return 3
# @AI:END

def total():
    return checkout()
""", """
check(items.map(i=>i.type).join()==="symbol,ai,symbol",JSON.stringify(items));
check(items[1].tag==="EDIT" && items[2].title.includes("total"),"node labels");
""")

    def test_index_bounds_and_partial_documents(self):
        self.run_case("empty.md", "", r"""
check(items.length===0 && lineCount===0,"empty");
const many=build("x.md","- [ ] Task\n".repeat(6000));
check(many.truncated && many.items.length===5000 && many.lineCount===6000,"item limit");
const tree=build("x.md","# Title\n## Section\n".repeat(3000));
check(tree.truncated && tree.items.length===5000 && tree.items.every(Boolean),"heading limit");
const long=build("x.md","\n".repeat(100000)+"# beyond");
check(long.truncated && !long.items.length && long.lineCount===100001,"scan limit");
const one=build("x.md","# "+"a".repeat(10000));
check(one.items[0].title.length===180 && !one.items[0].segId,"title and fallback");
check(build("x.csv","id,value\n1,2\n").items.length===0,"no fake CSV headings");
""")
