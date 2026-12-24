"""Exercise production table rendering, CSV parsing, and the local read-only views."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class TableExplorerTests(unittest.TestCase):
    def run_case(self, case):
        sources = ['const window = {VibeI18n:{getLang:()=>"en"}};']
        for name in ("renderers.js", "table-explorer.js"):
            sources.append((ROOT / "ui" / name).read_text(encoding="utf-8"))
        sources.append(r"""
const {parseCsv, analyze, matching, scale, mount} = window.VibeTableExplorer;
const check = (ok, reason) => { if (!ok) throw new Error(reason); };
const equal = (a,b) => check(JSON.stringify(a)===JSON.stringify(b),JSON.stringify([a,b]));
""")
        sources.append(case)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "table.js")
            path.write_text("\n".join(sources), encoding="utf-8")
            result = subprocess.run([ENGINE, str(path)], capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_csv_quoted_multiline_blank_and_ragged_records(self):
        self.run_case(r"""
equal(parseCsv('\ufeffname,value,notes\r\n"A,1",0,"a ""quote""\r\nnext"\r\n\r\nB,-2,\n""\n'),
  [["name","value","notes"],["A,1","0",'a "quote"\r\nnext'],["B","-2",""],[""]]);
equal(parseCsv('key\r1,\r  2  ,,,x'),[["key"],["1",""],["  2  ","","","x"]]);
equal(analyze(parseCsv("key\n1,2")).names,["key","Column 2"]);
for (const raw of ['a,b\n"abc,1', '"a"x,2', ','.repeat(512), 'a\n'.repeat(100002)]) {
  let blocked = false;
  try { parseCsv(raw); } catch (e) { blocked = e instanceof SyntaxError || e instanceof RangeError; }
  check(blocked, "Malformed and oversized CSV must not produce a misleading view");
}
""")

    def test_tsv_discovery_and_quoted_tabs(self):
        from core.project import scan_workspace_files
        from core.parser import parse_document
        text = 'Name\tΔ\tNotes\n"A,1"\t-2\t"with\ttab"\nB\t1\t\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "figures.TSV")
            path.write_text(text, encoding="utf-8")
            self.assertIn(path.name, scan_workspace_files(Path(tmp), ROOT))
            parsed = parse_document(text, path.name)
            self.assertEqual(parsed["language"]["tag"], "TSV")
            self.run_case("const seg=" + json.dumps(parsed["segments"][0]) + ";" + r"""
const markup=window.VibeRendererRegistry.renderSegment(seg,"figures.TSV");
check(markup.includes('data-format="tsv"'),"format reaches mount");
equal(parseCsv(seg.raw_text,"\t"),[["Name","Δ","Notes"],["A,1","-2","with\ttab"],["B","1",""]]);
""")

    def test_sort_filter_and_chart_use_same_rows_and_signed_domain(self):
        self.run_case(r"""
const source = [["Name","Value"],["α3","-2"],["α1","1e1"],["α2","0"],["B","10"],
                ["C",""],["D","NA"],["E","0xff"],["F","1e999"],["G"]];
const saved = JSON.stringify(source), model = analyze(source);
equal(model.metrics,[1]);
equal(model.label,0);
equal(matching(model," Α ",1,true),[1,2,0]);
equal(matching(model,"",1,false).slice(0,4),[0,2,1,3]);
equal(matching(model,"",1,true).slice(0,4),[1,3,2,0]);
equal(matching(model,"α",0,false),[1,2,0]);
equal(matching(model,"α",-1,false),[0,1,2]);
const axis = scale(model.rows,matching(model,"",-1,false),1);
equal(axis.missing,5);
check(Math.abs(axis.zero - 100/6)<1e-9 && axis.percent(-2) === -axis.zero, "zero axis");
check(Math.abs(axis.zero + axis.percent(10)-100)<1e-9, "positive extent");
const large = scale([["-1e308"],["1e308"]],[0,1],0);
equal([large.zero,large.percent(1e308)],[50,50]);
const flat = scale([["0"],[""]],[0,1],0);
equal([flat.zero,flat.percent(0),flat.missing],[0,0,1]);
equal(JSON.stringify(source), saved);
""")

    def test_packaged_csv_includes_last_record_and_selects_cell_id(self):
        raw = (ROOT / "examples/review_showcase/pbmc3k/qc_metrics.csv").read_text(encoding="utf-8")
        self.run_case("const model = analyze(parseCsv(" + json.dumps(raw) + "));" + r"""
equal(model.rows.length,2700);
equal(model.metrics,[3,4]);
equal(model.label,2);
equal(matching(model,model.rows[2699][2],-1,false),[2699]);
const sorted = matching(model,"",3,true);
check(sorted.length===2700 && sorted.every((i,p)=> !p || +model.rows[i][3]<=+model.rows[sorted[p-1]][3]), "sort all pages");
""")

    def test_markdown_origin_links_alignment_and_literal_pipes(self):
        self.run_case(r"""
const seg = {kind:"text", start_line:5, end_line:9, id:"seg_1",
  raw_text:"intro\n|name|value|\n|:---|---:|\n|[go](guide.md)\\|ok|**12**|\n|-|-|"};
const rendered = window.VibeRendererRegistry.renderSegment(seg, "guide.md");
check(rendered.includes('data-content-line="6"') && rendered.includes("<thead>"),"line and header");
check(rendered.includes('data-vibe-href="guide.md"') && rendered.includes('</a>|ok'),"live link and pipe");
check(rendered.includes('text-align:right;"><strong>12</strong>') && rendered.match(/<tr>/g).length===3, "alignment and data dashes");
seg.raw_text = 'a,b\n<img src=x onerror="alert(1)">,1';
const fallback = window.VibeRendererRegistry.renderSegment(seg,"table.csv");
check(fallback.includes("&lt;img") && !fallback.includes("<img"),"escaped CSV fallback");
""")

    def test_csv_controls_and_markdown_restore_the_original_nodes(self):
        self.run_case(r"""
// A small DOM with movable table rows and select defaults, no browser dependency.
class Element {
  constructor(tag){
    this.tag=tag; this.children=[]; this.events={}; this.style={setProperty(k,v){this[k]=v;}};
    this.className=""; this.value=""; this.tBodies=[];
    this.classList={add:c=>this.className=c, remove:()=>this.className=""};
  }
  append(...items) {
    for (const item of items) {
      if (item.parent) item.parent.children=item.parent.children.filter(el=>el!==item);
      if (this.tag==="select" && !this.children.length) this.value=item.value;
      this.children.push(item); item.parent=this;
    }
  }
  prepend(item){ this.append(item); this.children.unshift(this.children.pop()); }
  replaceChildren(...items){ this.children=[]; this.append(...items); }
  create(tag){ const item=new Element(tag); this.append(item); return item; }
  createTHead(){ return this.tHead=this.create("thead"); }
  createTBody(){ return this.tBodies[0]=this.create("tbody"); }
  insertRow(){ return this.create("tr"); }
  insertCell(){ return this.create("td"); }
  get rows(){return this.tag==="table" ? this.children.flatMap(el=>el.rows) : this.children;}
  get cells(){return this.children;}
  getBoundingClientRect(){return {top:1};}
  setAttribute(k,v){this[k]=v;}
  removeAttribute(k){delete this[k];}
  addEventListener(k,f){this.events[k]=f;}
  fire(k="click"){this.events[k]();}
  focus(){this.focused=true;}
  querySelector(name) {
    for (const el of this.children) {
      if (el.tag===name || "."+el.className===name || el.textContent===name) return el;
      const sub=el.querySelector(name); if (sub) return sub;
    }
  }
}
const document={createElement: tag=>new Element(tag)};
const csv=new Element("div"), md=new Element("div");
csv.dataset={segId:"c"};
const table=md.create("table");
table.className="md-table";
table.createTHead().insertRow().insertCell().textContent="Price";
const body=table.createTBody(), a=body.insertRow(), b=body.insertRow();
a.insertCell().textContent="7";
b.insertCell().textContent="-3";
mount({querySelectorAll:s=>s===".csv-table-card"?[csv]:[md]},[{id:"c",
  raw_text:"key,value\n"+Array.from({length:24},(_,i)=>"name"+i+","+i).join("\n")}]);
const find = name=>csv.querySelector(name);
equal(find("tbody").rows.length,20);
find("Next").fire();
equal(find("tbody").rows.length,4);
find(".vte-search").value="name23";
find(".vte-search").fire("input");
equal(find("tbody").rows.length,1);
find("Bar chart").fire();
equal(find(".vte-label").textContent,"name23");
find(".vte-bar").fire();
check(find(".vte-picked").focused,"bar points to filtered row");
find("Reset").fire();
equal(find("tbody").rows.length,20);
md.querySelector("Explore table").fire();
const sort=md.querySelector("select");
sort.value="0"; sort.fire("change");
check(body.rows[0]===b,"sort original nodes");
md.querySelector("Bar chart").fire();
equal(md.querySelector(".vte-bars").style["--vte-zero"],"30%");
md.querySelector(".vte-bar").fire();
check(b.focused,"show source row");
md.querySelector("Original table").fire();
check(body.rows[0]===a && body.rows[1]===b && !b.className,"restore original nodes and order");
""")
