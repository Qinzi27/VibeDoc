/* View-only controls for the module graph. Keep geometry in its SVG viewBox;
   persist normalized coordinates, never DOM nodes, across graph renders. */
window.VibeMapCanvas = (function () {
  const states = new Map();
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
  const MIN = .5, MAX = 3;

  function stateFor(key, layout) {
    // The project map supplies its current snapshot, including null after a reset.
    if (layout !== undefined) {
      const state = {zoom:layout?.zoom ?? 1, x:layout?.x ?? 0, y:layout?.y ?? 0, moves:new Map()};
      for (const {id,x,y} of layout?.nodes || []) state.moves.set(id,{x,y});
      return state;
    }
    const state = states.get(key) || {zoom:1, x:0, y:0, moves:new Map()};
    states.delete(key);
    states.set(key, state);
    if (states.size > 4) states.delete(states.keys().next().value);
    return state;
  }

  function bind(host, {key, en = false, layout, onSave, linkFilter, moduleLabel, onEdge} = {}) {
    const graph = host?.querySelector(".mg-graph");
    const plot = graph?.querySelector(".mg-plot");
    const svg = plot?.querySelector(".mg-links");
    if (!svg || graph.querySelector(".mc-viewport")) return;
    const {width:W, height:H} = svg.viewBox.baseVal;
    if (!W || !H) return;
    const state = stateFor(key,layout);
    function save(continuous = false) {
      if (!onSave) return;
      const {zoom,x,y,moves} = state;
      onSave({zoom,x,y,nodes:Array.from(moves,([id,pt])=>({id,...pt})).slice(-256)},continuous);
    }
    const t = (zh, english) => en ? english : zh;
    const icon = name => window.VibeIcons?.svg(name, {size:14}) || "";
    const bar = document.createElement("div");
    const view = document.createElement("div");
    const hint = t("拖动模块或空白处 · ⌘ / Ctrl + 滚轮缩放", "Drag nodes or pan · ⌘ / Ctrl + wheel to zoom");
    const button = (op,label,content) =>
      `<button type="button" data-canvas="${op}" title="${label}" aria-label="${label}">${content}</button>`;
    function filterControls() {
      if (!linkFilter) return "";
      const name = String(moduleLabel ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;")
        .replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
      const segment = (key,label,help) => `<button type="button" data-link-filter="${key}"
        aria-pressed="${key === linkFilter}" title="${help}" aria-label="${label} · ${help}">${label}</button>`;
      return `<div class="mc-link-filter" role="group" aria-label="${t("筛选连线","Filter links")} · ${name}">
        ${segment("all",t("全部连线","All links"),t("显示图中所有连线","Show all links on the graph"))}
        ${segment("direct",t("仅相关","Related"),t(`只看与 ${name} 直接相连的模块关系`,`Show links to and from ${name}`))}
        ${segment("in",t("指向它","Incoming"),t(`只看指向 ${name} 的连线`,`Show links pointing to ${name}`))}
        ${segment("out",t("从它出发","Outgoing"),t(`只看从 ${name} 发出的连线`,`Show links from ${name}`))}
      </div>`;
    }
    bar.className = "mc-toolbar";
    bar.innerHTML = `${filterControls()}<span class="mc-hint">${hint}</span>
      ${onSave ? `<span class="mc-layout" role="status" aria-live="polite"></span>` : ""}
      <div class="mc-tools" role="group" aria-label="${t("画布控制","Canvas controls")}">
        ${button("out",t("缩小","Zoom out"),icon("minus") || "−")}
        <output aria-label="${t("缩放比例","Zoom")}"></output>
        ${button("in",t("放大","Zoom in"),icon("plus") || "+")}
        ${button("reset",onSave ? t("复位并清除此范围的已保存布局","Reset and clear saved layout for this scope") :
          t("仅复位当前视图","Reset this view only"),icon("rotate-ccw")+t("复位","Reset"))}
      </div>`;
    const slot = graph.querySelector(".mg-route-slot");
    if (slot) bar.prepend(slot);
    view.className = "mc-viewport";
    view.setAttribute("aria-label", hint);
    view.setAttribute("role", "group");
    graph.insertBefore(bar, plot);
    graph.insertBefore(view, plot);
    view.append(plot);

    const nodes = new Map();
    for (const el of plot.querySelectorAll(".mg-node")) {
      const w = parseFloat(el.style.width)*W/100, h = parseFloat(el.style.height);
      const x0 = parseFloat(el.style.left)*W/100+w/2, y0 = parseFloat(el.style.top)+h/2;
      const id = el.dataset.module;
      nodes.set(id, {el,id,w,h,x0,y0,x:x0,y:y0, proposals:!!el.querySelector(".mg-proposals")});
    }
    const edges = [];
    for (const group of svg.querySelectorAll(".mg-edge")) {
      const a = nodes.get(group.dataset.from), b = nodes.get(group.dataset.to);
      const [line,tip] = group.querySelectorAll("path");
      const mark = group.querySelector(".mg-delta-mark");
      if (a && b && line && tip) edges.push({
        from:a.id, to:b.id, group, line, tip,
        mark, originalMark:mark?.getAttribute("transform"),
        active:group.classList.contains("mg-active"), traced:group.classList.contains("mg-traced"),
        kind:group.classList.contains("mg-ref") ? "ref" : "import",
        original:line.getAttribute("d"), arrow:tip.getAttribute("transform"),
      });
    }

    const cards = [...nodes.values()];
    // Moving even an isolated card can block a completely unrelated edge.
    // Recompute once per frame, with a final pass on drop, cancel or restore.
    let frame;
    function redraw(live = false) {
      if (frame != null) window.cancelAnimationFrame(frame);
      frame = null;
      const router = window.VibeModuleGraph;
      const changed = cards.some(n => n.x !== n.x0 || n.y !== n.y0);
      const paths = changed && router.routes(cards,edges,W,H,live);
      const marks = paths && !live && edges.some(e=>e.mark) &&
        router.badgeTransforms(cards,paths,W,H,edges.map(e=>!!e.mark));
      edges.forEach((e,i) => {
        const {d,transform} = paths ? router.drawing(paths[i]) : {d:e.original,transform:e.arrow};
        if (d !== e.line.getAttribute("d")) e.line.setAttribute("d",d);
        if (transform !== e.tip.getAttribute("transform")) e.tip.setAttribute("transform",transform);
        if (e.mark) e.mark.setAttribute("transform",live ? "scale(0)" : marks ? marks[i] : e.originalMark);
      });
    }
    function scheduleRedraw() {
      if (!window.requestAnimationFrame) return redraw(true);
      if (frame == null) frame = window.requestAnimationFrame(() => {
        frame = null;
        redraw(true);
      });
    }

    const overlap = (n,x,y) => cards.some(other => other !== n &&
      Math.abs(other.x-x) < n.w+6 && Math.abs(other.y-y) < n.h+10);
    function place(n,x,y) {
      n.x = clamp(x, n.w/2+5, W-n.w/2-5);
      n.y = clamp(y, n.h/2+9, H-n.h/2-5);
      n.el.style.left = (n.x - n.w/2) * 100 / W + "%";
      n.el.style.top = n.y - n.h/2 + "px";
    }

    // Pin centers to the canvas, not offsets from the current automatic ordering.
    // A different selection or a narrower window may move the default slots.
    const moved = Array.from(state.moves.keys()).reverse().map(id=>nodes.get(id)).filter(Boolean);
    for (const n of moved) {
      const pt = state.moves.get(n.id);
      place(n,pt.x*W,pt.y*H);
    }
    if (moved.length && cards.some(n => overlap(n,n.x,n.y))) {
      const priority = [...moved,...cards.filter(n=>!state.moves.has(n.id))];
      // Keep exact positions where possible, then fall back to the nearest free
      // grid slots. Resizing alone never overwrites the saved positions.
      const desired = priority.map(n=>({n,x:n.x,y:n.y}));
      for (const snap of [false,true]) {
        const used = [];
        for (const {n,x,y} of desired) {
          const free = (cx,cy) => used.every(other =>
            Math.abs(other.x-cx) >= n.w+6 || Math.abs(other.y-cy) >= n.h+10);
          if (!snap && free(x,y)) place(n,x,y);
          else {
            const distance = c=>Math.hypot(c.x0-x,c.y0-y);
            const slot = cards.filter(c=>free(c.x0,c.y0)).sort((a,b)=>distance(a)-distance(b))[0];
            if (!slot) break;
            place(n,slot.x0,slot.y0);
          }
          used.push(n);
        }
        if (used.length === cards.length) break;
      }
    }

    if (moved.length) redraw();

    function remember(n) {
      state.moves.delete(n.id);
      state.moves.set(n.id,{x:n.x/W,y:n.y/H});
    }
    function drop(n,left,top) {
      // Dropping onto a card exchanges slots. Otherwise find the nearest gap
      // among the other cards' padded boundaries; only do this on release.
      const target = cards.find(other => other !== n &&
        Math.abs(other.x-n.x) < n.w/2 && Math.abs(other.y-n.y) < n.h/2);
      if (target) {
        place(n,target.x,target.y);
        place(target,left,top);
        remember(target);
      } else if (overlap(n,n.x,n.y)) {
        const xs = [n.x], ys = [n.y];
        for (const other of cards) if (other !== n) {
          xs.push(other.x-n.w-7,other.x+n.w+7);
          ys.push(other.y-n.h-11,other.y+n.h+11);
        }
        let best = Math.hypot(left-n.x,top-n.y);
        for (const x of xs) for (const y of ys) {
          if (x < n.w/2+5 || x > W-n.w/2-5 || y < n.h/2+9 || y > H-n.h/2-5) continue;
          const distance = Math.hypot(x-n.x,y-n.y);
          if (distance < best && !overlap(n,x,y)) {
            left = x;
            top = y;
            best = distance;
          }
        }
        place(n,left,top);
      }
      remember(n);
    }

    const output = bar.querySelector("output");
    const plus = bar.querySelector('[data-canvas="in"]');
    const minus = bar.querySelector('[data-canvas="out"]');
    function paint() {
      const z = state.zoom;
      state.x = clamp(state.x, .15-z, .85);
      state.y = clamp(state.y, .15-z, .85);
      plot.style.transform = `translate(${state.x*100}%,${state.y*100}%) scale(${z})`;
      view.style.backgroundPosition = `${state.x*view.clientWidth}px ${state.y*H}px`;
      view.style.backgroundSize = `${14*z}px ${14*z}px`;
      const pct = Math.round(z*100) + "%";
      if (output.textContent !== pct) output.textContent = pct;
      plus.disabled = z >= MAX;
      minus.disabled = z <= MIN;
    }
    function zoom(z, x = .5, y = .5, continuous = false) {
      z = clamp(z, MIN, MAX);
      if (z === state.zoom) return;
      state.x = x - (x-state.x)*z/state.zoom;
      state.y = y - (y-state.y)*z/state.zoom;
      state.zoom = z;
      paint();
      save(continuous);
    }
    function reset() {
      state.moves.clear();
      state.x = state.y = 0;
      state.zoom = 1;
      for (const n of nodes.values()) place(n,n.x0,n.y0);
      redraw();
      paint();
      onSave?.(null);
    }
    function command(op) {
      if (op === "reset") reset();
      else zoom(state.zoom+(op === "in" ? .25 : -.25));
    }
    bar.querySelector(".mc-tools").addEventListener("click", e => {
      const op = e.target.closest("[data-canvas]")?.dataset.canvas;
      if (op) command(op);
    });
    let drag = null, suppressClick = false;
    const nodeOf = e => nodes.get(e.target.closest(".mg-node")?.dataset.module);
    const edgeOf = e => {
      const group = e.target.closest(".mg-edge");
      return group && edges.find(edge => edge.group === group);
    };
    view.addEventListener("dblclick", e => {
      if (!nodeOf(e) && !edgeOf(e)) reset();
    });

    // The inspector owns the selection. Updating it never changes routes,
    // the selected module or the layout snapshot.
    function tabStop(edge) {
      for (const e of edges) e.group.setAttribute("tabindex",e === edge ? "0" : "-1");
    }
    function selectEdge(from,to) {
      const selected = edges.find(e => e.from === from && e.to === to);
      svg.classList.toggle("mg-selecting",!!selected);
      for (const e of edges) {
        e.group.setAttribute("aria-pressed",String(e === selected));
        e.group.classList.toggle("mg-selected",e === selected);
      }
      for (const n of cards) {
        n.el.classList.toggle("mg-endpoint",!!selected && (n.id === from || n.id === to));
      }
      if (selected) tabStop(selected);
      return !!selected;
    }

    // Inspect neighbors without changing the selection or a pinned trace.
    if (!svg.classList.contains("mg-tracing")) {
      function inspect(id) {
        for (const e of edges) {
          const hit = id != null && (e.from === id || e.to === id);
          e.group.classList.toggle("mg-inspect",hit);
          e.group.classList.toggle("mg-dim",id != null && !hit);
        }
      }
      for (const n of cards) {
        n.el.addEventListener("pointerenter", e => {
          if (!drag && e.pointerType !== "touch") inspect(n.id);
        });
        n.el.addEventListener("pointerleave", () => inspect(null));
        n.el.addEventListener("focus", () => {
          if (n.el.matches(":focus-visible")) inspect(n.id);
        });
        n.el.addEventListener("blur", () => inspect(null));
      }
    }

    view.addEventListener("pointerdown", e => {
      if (e.button !== 0 || drag || e.isPrimary === false) return;
      const n = nodeOf(e);
      suppressClick = false;
      drag = {n, id:e.pointerId, x:e.clientX, y:e.clientY, left:n ? n.x : state.x, top:n ? n.y : state.y,
        width:view.clientWidth || W, moved:false};
      // Keep taps on the intended button or wire, while allowing a pan
      // to start from a wire exactly as it does on the background.
      (n?.el || edgeOf(e)?.group || view).setPointerCapture(e.pointerId);
    });
    view.addEventListener("pointermove", e => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX-drag.x, dy = e.clientY-drag.y;
      if (!drag.moved && Math.hypot(dx,dy) < 4) return;
      const n = drag.n;
      if (!drag.moved) {
        drag.moved = true;
        view.classList.add("mc-drag");
        n?.el.classList.add("mc-moving");
      }
      if (n) {
        place(n,drag.left+dx*W/drag.width/state.zoom,drag.top+dy/state.zoom);
        scheduleRedraw();
      } else {
        state.x = drag.left+dx/drag.width;
        state.y = drag.top+dy/H;
        paint();
      }
    });

    function finish(e) {
      if (!drag || drag.id !== e.pointerId) return;
      const {n,left,top,moved} = drag;
      drag = null;
      if (!moved) return;
      suppressClick = true;
      view.classList.remove("mc-drag");
      if (n) {
        n.el.classList.remove("mc-moving");
        if (e.type !== "pointerup") place(n,left,top);
        else drop(n,left,top);
        redraw();
      } else if (e.type !== "pointerup") {
        state.x = left;
        state.y = top;
        paint();
      }
      if (e.type === "pointerup") save();
    }
    for (const event of ["pointerup","pointercancel","lostpointercapture"]) view.addEventListener(event,finish);
    view.addEventListener("click", e => {
      const suppress = suppressClick && e.detail !== 0;
      const edge = edgeOf(e);
      if (!suppress && (!edge || !onEdge)) return;
      if (suppress) suppressClick = false;
      e.preventDefault();
      e.stopPropagation();
      if (!suppress) onEdge(edge.from,edge.to);
    }, true);

    function zoomAt(e,z) {
      e.preventDefault();
      if (drag || !Number.isFinite(z)) return;
      const r = view.getBoundingClientRect();
      if (!r.width || !r.height || !Number.isFinite(e.clientX) || !Number.isFinite(e.clientY)) zoom(z,.5,.5,true);
      else zoom(z,(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height,true);
    }
    view.addEventListener("wheel", e => {
      if (!e.ctrlKey && !e.metaKey) return;
      const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? H : 1;
      zoomAt(e,state.zoom * Math.exp(-clamp(e.deltaY*unit,-100,100)*.003));
    }, {passive:false});
    let gestureZoom;
    view.addEventListener("gesturestart", e => { e.preventDefault(); gestureZoom = state.zoom; }, {passive:false});
    view.addEventListener("gesturechange", e => zoomAt(e,gestureZoom*e.scale), {passive:false});
    graph.addEventListener("keydown", e => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || drag) return;
      // Arrow keys on a filter should never pan or persist the viewport.
      if (e.target.dataset.linkFilter) {
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          e.preventDefault();
          const buttons = [...bar.querySelectorAll("[data-link-filter]")];
          const next = buttons.indexOf(e.target) + (e.key === "ArrowLeft" ? -1 : 1);
          buttons[(next + buttons.length) % buttons.length]?.click();
        }
        return;
      }
      const edge = edgeOf(e);
      if (edge && onEdge) {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          if (!e.repeat) onEdge(edge.from,edge.to);
        } else if (/^Arrow(Up|Down|Left|Right)$/.test(e.key)) {
          e.preventDefault();
          const step = e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1;
          const next = (edges.indexOf(edge) + step + edges.length) % edges.length;
          edges[next].group.focus({preventScroll:true});
        }
        return;
      }
      const op = e.key === "+" || e.key === "=" ? "in" : e.key === "-" ? "out" : e.key === "0" ? "reset" : "";
      if (op) {
        e.preventDefault();
        command(op);
      } else if (/^Arrow(Up|Down|Left|Right)$/.test(e.key)) {
        e.preventDefault();
        const dx = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
        const dy = e.key === "ArrowUp" ? -1 : e.key === "ArrowDown" ? 1 : 0;
        const n = nodeOf(e);
        if (e.shiftKey && n) {
          const {x,y} = n;
          place(n,x+dx*10,y+dy*10);
          drop(n,x,y);
          redraw();
        } else {
          state.x += dx*36/W;
          state.y += dy*36/H;
          paint();
        }
        save(e.repeat === true);
      }
    });
    // Keep keyboard focus visible when tabbing into a zoomed plot.
    view.addEventListener("focusin", e => {
      const edge = edgeOf(e);
      if (edge) tabStop(edge);
      const n = nodeOf(e);
      if (!n || drag) return;
      const x = state.x + state.zoom*n.x/W, y = state.y + state.zoom*n.y/H;
      if (x < 0 || x > 1 || y < 0 || y > 1) {
        state.x += .5-x;
        state.y += .5-y;
        paint();
      }
    });
    paint();
    return {selectEdge};
  }
  return {bind};
})();
