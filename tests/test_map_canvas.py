"""Exercise canvas controls against geometry and routes from the actual renderer."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


UI = Path(__file__).resolve().parents[1] / "ui"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


HARNESS = r"""
const window = {};
function check(ok, why) { if (!ok) throw new Error(why); }
function near(a,b) { return Math.abs(a-b) < .001; }
function element() {
  const classes = new Set();
  return {
    children:{}, style:{}, dataset:{}, events:{}, clientWidth:800,
    querySelector(sel){ return this.children[sel] || null; },
    querySelectorAll(sel){ return this.children[sel] || []; },
    getAttribute(k){return this[k];}, setAttribute(k,v){this[k]=v;},
    insertBefore(el){this.children["."+el.className] = el;},
    prepend(el){this.slot = el;}, append(el){this.plot=el;},
    classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),
      toggle(c,on){if(on)classes.add(c);else classes.delete(c);}},
    closest(sel){return sel === this.selector ? this : null;},
    addEventListener(k,fn){this.events[k]=fn;},
    setPointerCapture(id){this.captured = id;},
    fire(type,target,opts={}){
      const e={type,target, pointerId:2, button:0, clientX:0, clientY:0, detail:1,
        preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;}, ...opts};
      this.events[type](e);
      return e;
    }
  };
}
const document = {createElement(){
  const el=element();
  Object.defineProperty(el,"innerHTML",{set(s){
    this.markup=s;
    this.children.output=element();
    this.children[".mc-tools"]=element();
    for(const [,id] of s.matchAll(/data-canvas="(\w+)"/g)){
      const button = this.children['[data-canvas="'+id+'"]']=element();
      button.selector="[data-canvas]";
      button.dataset.canvas=id;
    }
  }});
  return el;
}};
function scene(key, en=false, slot=true, options={}, width=800) {
  const host=element(), graph=element(), plot=element(), svg=element();
  const html=window.VibeModuleGraph.render(options.spec || {width,interactive:slot,
    nodes:[{id:"a",label:"A"},{id:"b",label:"B"}],
    edges:[{from:"a",to:"b",kind:"import",count:1}]});
  host.children[".mg-graph"]=graph; graph.children[".mg-plot"]=plot;
  if(html.includes("mg-route-slot")) graph.children[".mg-route-slot"]=element();
  plot.children[".mg-links"]=svg;
  const nodes=plot.children[".mg-node"]=Array.from(html.matchAll(/data-module="(\w+)"[^>]*style="([^"]+)"/g), m=>{
    const el=element(); el.dataset.module=m[1]; el.selector=".mg-node";
    for(const p of m[2].split(";")){const [k,v]=p.split(":"); el.style[k]=v;}
    return el;
  });
  const height=Number(html.match(/viewBox="0 0 \d+ (\d+)"/)[1]);
  svg.viewBox={baseVal:{width,height}};
  const groups=svg.children[".mg-edge"]=Array.from(html.matchAll(
    /data-from="(\w+)" data-to="(\w+)"[^]*?<path d="([^"]+)"[^]*?transform="([^"]+)"/g), edge=>{
      const group=element();
      group.dataset={from:edge[1],to:edge[2]};
      group.selector=".mg-edge";
      const [line,tip]=group.children.path=[element(),element()];
      line.d=edge[3];tip.transform=edge[4];
      const mark=html.slice(edge.index).split("</g>")[0].match(/class="mg-delta-mark" transform="([^"]+)"/);
      if(mark) {
        group.children[".mg-delta-mark"]=element();
        group.children[".mg-delta-mark"].transform=mark[1];
      }
      line.closest=tip.closest=sel=>group.closest(sel);
      group.focus=()=>{view.focused=group;view.fire("focusin",group);};
      return group;
    });
  const group=groups[0], [line,tip]=group.children.path;
  const api=window.VibeMapCanvas.bind(host,{key,en,...options});
  const bar=graph.querySelector(".mc-toolbar"), view=graph.querySelector(".mc-viewport");
  check(view.plot===plot && !!bar.slot===slot,"preserve plot and trace button");
  view.getBoundingClientRect=()=>({left:5,top:10,width:800,height});
  window.VibeMapCanvas.bind(host,{key,en,...options});
  check(view===graph.querySelector(".mc-viewport"),"bind should be idempotent");
  function press(op){
    const b=bar.querySelector('[data-canvas="'+op+'"]');
    if(!b.disabled) bar.querySelector(".mc-tools").fire("click",b);
  }
  return {nodes,plot,graph,bar,view,group,groups,api,press,line,tip,pct:bar.querySelector("output")};
}
"""


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class MapCanvasTests(unittest.TestCase):
    def run_case(self, code):
        scripts = [(UI / name).read_text(encoding="utf-8") for name in ("module-graph.js", "map-canvas.js")]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "canvas.js"
            script.write_text("\n".join([HARNESS, *scripts, code]), encoding="utf-8")
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_controls_pan_wheel_gestures_and_session_scope(self):
        self.run_case(r"""
window.VibeMapCanvas.bind(null);
const {graph,view,bar,plot,press,pct}=scene("one");
check(bar.markup.includes("复位") && pct.textContent==="100%","Chinese toolbar");
check(!view.fire("wheel",plot,{deltaY:3}).prevented,"ordinary page scrolling");
check(view.fire("wheel",plot,{metaKey:true,deltaY:-15,clientX:5,clientY:10}).prevented,"modified wheel");
check(plot.style.transform.includes("translate(0%,0%)") && pct.textContent==="105%","zoom anchor");
view.fire("gesturestart",plot);
view.fire("gesturechange",plot,{scale:2});
check(pct.textContent==="209%","relative pinch");
for(let i=0;i<18;i++) press("in");
check(pct.textContent==="300%","cap");
for(let i=0;i<18;i++) press("out");
check(pct.textContent==="50%","floor");
press("reset"); press("in");
check(pct.textContent==="125%","controls");
view.fire("pointerdown",plot);
view.fire("pointermove",plot,{clientX:100});
view.fire("pointerup",plot);
check(plot.style.transform.includes("translate(0%,-12.5%)"),"pan");
const rerender=scene("one",true,false);
check(rerender.bar.markup.includes("Reset") && rerender.plot.style.transform===plot.style.transform,"restore");
check(scene("other").pct.textContent==="100%","no state leakage");
view.fire("dblclick",plot);
check(plot.style.transform==="translate(0%,0%) scale(1)","blank double-click reset");
graph.fire("keydown",plot,{key:"+"});
check(pct.textContent==="125%","keyboard");
graph.fire("keydown",plot,{key:"0"});
check(pct.textContent==="100%","keyboard reset");
""")

    def test_comparison_badges_follow_drag_and_temporary_reset(self):
        self.run_case(r"""
const spec={width:800,comparison:true,interactive:true,
  nodes:[{id:"a",label:"A"},{id:"b",label:"B"}],
  edges:[{from:"a",to:"b",kind:"import",delta:"added",beforeCount:0,afterCount:1}]};
const {view,nodes:[a],bar,group,line,press}=scene("comparison",true,false,{spec});
const mark=group.querySelector(".mg-delta-mark"), origin=mark.transform, route=line.d;
check(bar.markup.includes("Reset this view only") && !bar.markup.includes("clear saved"),"no layout write");
check(origin.startsWith("translate("),"visible mark");
view.fire("pointerdown",a);
view.fire("pointermove",a,{clientX:20});
check(mark.transform==="scale(0)" && line.d!==route,"no stale badge during drag");
view.fire("pointerup",a);
check(mark.transform!==origin && mark.transform.startsWith("translate("),"follow adjusted edge");
const refreshed=scene("comparison",true,false,{spec});
check(refreshed.group.querySelector(".mg-delta-mark").transform===mark.transform,"rebind");
press("reset");
check(mark.transform===origin && line.d===route,"reset restores wire and badge");
const saved=scene("persist",true,true,{onSave(){}});
check(saved.bar.markup.includes("clear saved layout"),"keep saved reset disclosure");
""")

    def test_dense_comparison_labels_avoid_obstacles_and_short_runs(self):
        self.run_case(r"""
const tags=window.VibeModuleGraph.badgeTransforms(
  [{x:40,y:40,w:16,h:16}],
  [[[10,40],[76,40]],[[59,10],[59,69]],[[16,75],[27,75]],[[10,55],[28,55]]],
  90,90,[true,true,true,true]);
const first=tags[0].match(/^translate\(([^,]+),40\)$/);
check(first && Number(first[1])<=25,"avoid both card and crossing");
check(tags[1].startsWith("translate("),"route label still available");
check(tags.slice(2).every(t=>t==="scale(0)"),"protect arrowheads in narrow gaps");
""")

    def test_direction_toolbar_accessibility_keyboard_and_escaped_module_names(self):
        self.run_case(r"""
const opts={linkFilter:"in",moduleLabel:'rates"<img>&',onSave:()=>{throw new Error("unexpected layout write")}};
const {bar,graph,plot}=scene("links",true,true,opts);
const controls=bar.markup.match(/<button\b[^>]*data-link-filter="\w+"[^>]*>/g);
const selected=controls.filter(b=>b.includes('aria-pressed="true"'));
const keys=controls.map(b=>b.match(/data-link-filter="(\w+)"/)[1]);
check(keys.join(",")==="all,direct,in,out","expose each filter in keyboard order");
check(selected.length===1 && selected[0].includes('data-link-filter="in"'),"announce active direction");
check(bar.markup.includes("Incoming") && bar.markup.includes("rates&quot;&lt;img&gt;&amp;") &&
  !bar.markup.includes("<img>"),"English controls and escaped module name");
const clicks=[], original=plot.style.transform;
const buttons=bar.children["[data-link-filter]"]=keys.map(linkFilter=>({
  dataset:{linkFilter},click:()=>clicks.push(linkFilter)
}));
check(graph.fire("keydown",buttons[0],{key:"ArrowLeft"}).prevented,"consume navigation keys");
graph.fire("keydown",buttons[3],{key:"ArrowRight"});
graph.fire("keydown",buttons[2],{key:"ArrowRight"});
check(clicks.join(",")==="out,all,out" && plot.style.transform===original,"wrap focus without panning");
const zh=scene("links",false,true,{...opts,linkFilter:"out"}).bar;
check(zh.markup.includes("从它出发") && zh.markup.includes("指向它"),"Chinese directions");
const trace=scene("links",false,true,{...opts,linkFilter:null}).bar;
check(!trace.markup.includes("data-link-filter"),"omit controls while tracing");
""")

    def test_zoom_aware_drag_reconnects_live_and_swallows_only_drag_click(self):
        self.run_case(r"""
const {view,nodes:[a,b],tip,line,press}=scene("one");
const x=el=>parseFloat(el.style.left)*8;
const old=x(a), oldD=line.d, oldTip=tip.transform;
press("in");
view.fire("pointerdown",a);
check(a.captured===2,"node capture");
view.fire("pointermove",a,{clientX:25});
check(near(x(a),old+20) && line.d!==oldD && !line.d.includes("NaN"),"live movement at 125%");
view.fire("pointerup",a);
check(view.fire("click",a).stopped,"no accidental navigation");
const fresh=scene("one");
check(near(x(fresh.nodes[0]),x(a)) && fresh.line.d===line.d,"move survives render");
view.fire("pointerdown",a);
view.fire("pointermove",a,{clientX:1});
view.fire("pointerup",a);
check(!view.fire("click",a).stopped,"ordinary click");
view.fire("pointerdown",b);
view.fire("pointermove",b,{clientY:10});
check(tip.transform!==oldTip,"arrow follows target");
view.fire("pointercancel",b);
check(tip.transform===oldTip && !view.fire("click",b,{detail:0}).stopped,"cancel rolls back, keyboard click allowed");
press("reset");
check(near(x(a),old) && line.d===oldD && tip.transform===oldTip,"restore original route");
""")

    def test_link_taps_and_pans_have_independent_effects(self):
        self.run_case(r"""
const writes=[], opened=[];
const {view,group,line,tip,plot}=scene("edge-pan",false,true,{
  onEdge:(from,to)=>opened.push(from+"->"+to),onSave:s=>writes.push(s)});
const original=plot.style.transform;
view.fire("pointerdown",line);
check(group.captured===2,"pointer capture stays on wire");
view.fire("pointermove",line,{clientX:1});
view.fire("pointerup",group);
check(view.fire("click",group).stopped && opened.join()==="a->b","activate wire on tap");
view.fire("dblclick",line);
check(!writes.length && plot.style.transform===original,"wire double click cannot clear layout");
view.fire("pointerdown",tip);
view.fire("pointermove",tip,{clientX:40});
view.fire("pointerup",group);
check(view.fire("click",tip).stopped && opened.length===1,"pan cannot open link");
check(writes.length===1 && near(writes[0].x,.05) && !writes[0].nodes.length,"only the pan is saved");
const panned=plot.style.transform;
view.fire("pointerdown",line);
view.fire("pointermove",line,{clientX:22});
view.fire("pointercancel",group);
check(plot.style.transform===panned && !writes[1],"cancelled wire drag rolls back");
view.fire("click",line,{detail:0});
check(opened.length===2,"assistive click remains available after cancel");
""")

    def test_wire_focus_and_selection_preserve_cards_and_layout(self):
        self.run_case(r"""
const opened=[];
const spec={width:800,interactive:true,nodes:["a","b","c"].map(id=>({id,label:id})),
  edges:[{from:"a",to:"b",kind:"import",count:1},{from:"b",to:"a",kind:"ref",count:1}]};
const {graph,view,groups,nodes,plot,api}=scene("wire-selection",false,true,{spec,
  onEdge:(from,to)=>opened.push(from+"->"+to),onSave:()=>{throw new Error("unexpected save");}});
const snapshot=()=>JSON.stringify([nodes.map(n=>n.style),plot.style,groups.map(g=>g.children.path[0].d)]);
const before=snapshot(), [reverse,forward]=groups;
const selected=g=>g.classList.contains("mg-selected") && g["aria-pressed"]==="true";
check(api.selectEdge("a","b") && selected(forward) && !selected(reverse),"pin one exact direction");
for(const n of nodes) check(n.classList.contains("mg-endpoint")===(n.dataset.module!=="c"),"endpoints");
check(!opened.length && forward.tabindex==="0" && reverse.tabindex==="-1","pin silently");
check(graph.fire("keydown",forward,{key:"ArrowRight"}).prevented,"consume roving key");
check(view.focused===reverse && reverse.tabindex==="0" && forward.tabindex==="-1","one tab stop");
check(selected(forward),"keyboard focus preview does not change selection");
graph.fire("keydown",reverse,{key:"Enter"});
graph.fire("keydown",reverse,{key:"Enter",repeat:true});
graph.fire("keydown",reverse,{key:"ArrowUp"});
graph.fire("keydown",view.focused,{key:" "});
check(opened.join()==="b->a,a->b","activate once in either direction");
check(!api.selectEdge("a","c") && !groups.some(selected),"hidden or missing link clears selection");
check(api.selectEdge("b","a") && selected(reverse),"reverse selection");
api.selectEdge();
check(!nodes.some(n=>n.classList.contains("mg-endpoint")) && !groups.some(selected),"cleared");
check(snapshot()===before,"no movement or rerouting");
""")

    def test_dragging_a_third_card_reroutes_the_whole_canvas_once_per_frame(self):
        self.run_case(r"""
const frames = new Map(), writes = [];
window.requestAnimationFrame = f => {frames.set(42,f); return 42;};
window.cancelAnimationFrame = key => frames.delete(key);
const spec={width:800,interactive:true,nodes:["a","b","c","d","e"].map(id=>({id,label:id})),
  edges:[{from:"a",to:"b",kind:"import",count:1}]};
const layout={x:0,y:0,zoom:1,nodes:[
  {id:"a",x:.18,y:.25},{id:"b",x:.82,y:.25},{id:"c",x:.5,y:.75},
  {id:"d",x:.18,y:.75},{id:"e",x:.82,y:.75}]};
const {view,nodes,group,line:wire}=scene("m",false,true,{spec,layout,onSave:s=>writes.push(s)});
const card=id=>nodes.find(n=>n.dataset.module===id);
const blocker=card("c"), a=card("a");
a.fire("pointerenter",a);
check(group.classList.contains("mg-inspect"),"inspect incident link without selection");
a.fire("pointerleave",a);
check(!group.classList.contains("mg-inspect") && !writes.length,"inspect does not edit layout");
// Move the lower middle card into the gap on the top row.
const initial=wire.d, dy=parseFloat(a.style.top)-parseFloat(blocker.style.top);
view.fire("pointerdown",blocker);
view.fire("pointermove",blocker,{clientY:dy/2});
const pending=frames.get(42);
view.fire("pointermove",blocker,{clientY:dy});
check(pending && frames.get(42)===pending && wire.d===initial,"coalesce pointer events");
frames.clear();pending();
check(wire.d!==initial && !writes.length,"unconnected obstacle gets a live detour");
view.fire("pointermove",blocker,{clientY:dy+1});
view.fire("pointercancel",blocker);
check(!frames.size && wire.d===initial && !writes.length,"cancel removes pending render");
view.fire("pointerdown",blocker);
view.fire("pointermove",blocker,{clientY:dy});
view.fire("pointerup",blocker);
check(!frames.size && writes.length===1 && wire.d!==initial,"commit before scheduled frame");
const restored=scene("restored",false,true,{spec,layout:writes[0]});
check(restored.line.d===wire.d,"saved detour is reproducible");
""")

    def test_collisions_exchange_slots_and_keyboard_nudge(self):
        self.run_case(r"""
const {graph,view,nodes:[a,b],tip}=scene("one");
const x=el=>parseFloat(el.style.left)*8;
const l=x(a), r=x(b);
view.fire("pointerdown",a);
view.fire("pointermove",a,{clientX:r-l});
view.fire("pointerup",a);
check(near(x(a),r) && near(x(b),l) && tip.transform.includes("rotate(180)"),"swap cards and arrow");
graph.fire("keydown",a,{key:"ArrowRight",shiftKey:true});
check(near(x(a),r+10),"keyboard nudge");
const saved=scene("one");
check(near(x(saved.nodes[0]),r+10) && near(x(saved.nodes[1]),l),"swap persisted");
""")

    def test_persist_only_committed_actions_restore_by_id_and_reset(self):
        self.run_case(r"""
const writes=[], opts={layout:null,onSave:(state,continuous)=>writes.push({state,continuous})};
const {graph,view,nodes:[a,b],plot,press,line}=scene("one",false,true,opts);
const x=el=>parseFloat(el.style.left)*8;
const original=x(a), dest=x(b);
view.fire("pointerdown",a);
view.fire("pointermove",a,{clientX:dest-original});
check(writes.length===0,"never save an intermediate drag");
view.fire("pointercancel",a);
check(writes.length===0 && near(x(a),original),"cancelled drag");
view.fire("pointerdown",a);
view.fire("pointermove",a,{clientX:dest-original});
view.fire("pointerup",a);
check(writes.length===1 && writes[0].state.nodes.length===2,"save both swap endpoints on release");
press("in");
view.fire("pointerdown",plot);
view.fire("pointermove",plot,{clientX:40,clientY:15});
view.fire("pointerup",plot);
const snapshot=JSON.parse(JSON.stringify(writes[2].state));
check(writes.length===3 && snapshot.zoom===1.25 && near(snapshot.x,-.075),"zoom and pan");
const restored=scene("new",false,true,{...opts,layout:snapshot});
check(writes.length===3 && restored.plot.style.transform===plot.style.transform,"restore without autosaving");
check(near(x(restored.nodes[0]),dest) && near(x(restored.nodes[1]),original) && restored.line.d===line.d,"restore positions and SVG");
restored.press("reset");
check(writes[3].state===null && near(x(restored.nodes[0]),original),"permanent reset");
graph.fire("keydown",a,{key:"ArrowRight",shiftKey:true});
check(writes[4].state.nodes.length===2 && !writes[4].continuous,"keyboard move saved");
view.fire("wheel",plot,{ctrlKey:true,deltaY:30});
check(writes[5].continuous,"coalesce wheel changes");
""")

    def test_auto_arrangement_resolves_conflicts_without_rewriting_saved_positions(self):
        self.run_case(r"""
const layout={zoom:1,x:0,y:0,nodes:[{id:"gone",x:.3,y:.4},{id:"a",x:.685,y:.5}]};
const opts={layout,onSave:()=>{throw new Error("unrequested save")}};
const left=n=>parseFloat(n.style.left);
const {nodes:[a,b]}=scene("s",false,true,opts);
check(left(a)>left(b) && left(a)-left(b)>=30.5,"restore saved card first, displace automatic card");
const {nodes:[c,d]}=scene("s",false,true,opts,240);
check(Math.abs(parseFloat(c.style.top)-parseFloat(d.style.top))>=66,"use free slot when narrowing to one column");
check(near(left(scene("s",false,true,opts).nodes[0]),left(a)),"return to original saved slot");
""")
