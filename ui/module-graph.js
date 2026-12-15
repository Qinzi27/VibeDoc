/* Pure module overview. A node is a module, a directed edge a file dependency
   or reference. Selection and navigation belong to the project map. */
window.VibeModuleGraph = (function () {
  const MAX_NODES = 12, MAX_EDGES = 18;
  const esc = text => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const icon = (name, size) => window.VibeIcons?.svg(name, {size}) || "";
  const count = n => Number.isSafeInteger(n) && n > 0 ? n : 0;

  // Find a directed shortest path before reducing the map to its visible region.
  // Keep the actual edges so references retain their distinct styling and label.
  function findPath(edges, from, to, refs = false) {
    if (!from || !to || from === to) return [];
    const adjacency = new Map();
    for (const edge of edges) {
      if (!refs && edge.kind !== "import") continue;
      if (!adjacency.has(edge.from)) adjacency.set(edge.from, []);
      adjacency.get(edge.from).push(edge);
    }
    const queue = [from], seen = new Map([[from, null]]);
    for (let i = 0; i < queue.length; i++) {
      for (const edge of adjacency.get(queue[i]) || []) {
        if (seen.has(edge.to)) continue;
        seen.set(edge.to, edge);
        if (edge.to === to) {
          const path = [];
          for (let step = edge; step; step = seen.get(step.from)) path.push(step);
          return path.reverse();
        }
        queue.push(edge.to);
      }
    }
    return [];
  }

  // Never discard the selection in a large workspace. Prefer its immediate
  // neighbors, then modules with proposals or many connections.
  function region(nodes, edges, selected, pinned, highlighted, comparison) {
    const weight = new Map(nodes.map(n => [n.id, 0]));
    const direct = new Set();
    const changed = item => Number(comparison && ["added","removed","modified"].includes(item.delta));
    const near = e => e.from === selected || e.to === selected;
    const links = edges.filter(e => e.from !== e.to && weight.has(e.from) && weight.has(e.to));
    for (const e of links) {
      for (const id of [e.from, e.to]) {
        weight.set(id, weight.get(id) + 1);
        if (near(e)) direct.add(id);
      }
    }
    const visible = nodes.slice().sort((a, b) =>
      (nodes.length > MAX_NODES && (Number(pinned.has(b.id)) - Number(pinned.has(a.id))
        || Number(b.id === selected) - Number(a.id === selected)
        || changed(b) - changed(a)
        || Number(direct.has(b.id)) - Number(direct.has(a.id))))
      || Number(!!b.proposals) - Number(!!a.proposals)
      || weight.get(b.id) - weight.get(a.id)
    ).slice(0, MAX_NODES);
    const ids = new Set(visible.map(n => n.id));
    const inside = links.filter(e => ids.has(e.from) && ids.has(e.to));
    const shown = inside.sort((a, b) => Number(highlighted.has(b)) - Number(highlighted.has(a))
      || changed(b) - changed(a)
      || Number(near(b)) - Number(near(a))
      || Number(b.kind === "import") - Number(a.kind === "import")
      || count(b.count) - count(a.count)).slice(0, MAX_EDGES);
    return {visible, shown, inside, links};
  }

  // Minimize long or backwards links on a fixed grid. This stays bounded even
  // for huge dependency sets and keeps small maps stable as selection changes.
  function arrange(nodes, links, cols) {
    const positions = new Map(nodes.map((n, i) => [n.id, i]));
    function cost() {
      let sum = 0;
      for (const e of links) {
        const a = positions.get(e.from), b = positions.get(e.to);
        const x = b % cols - a % cols, y = Math.floor(b / cols) - Math.floor(a / cols);
        sum += 4 * Math.abs(x) + 5 * Math.abs(y) + (x < 0 || (!x && y < 0) ? 3 : 0)
          + (Math.abs(x) > 1 || Math.abs(y) > 1 ? 4 : 0);
      }
      return sum;
    }
    let best = cost();
    for (let pass = 0; pass < 3 && best; pass++) {
      const old = best;
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i].id, b = nodes[j].id;
          const u = positions.get(a), v = positions.get(b);
          positions.set(a, v).set(b, u);
          const next = cost();
          if (next < best) best = next;
          else positions.set(a, u).set(b, v);
        }
      }
      if (old === best) break;
    }
    return nodes.sort((a, b) => positions.get(a.id) - positions.get(b.id));
  }

  function grid(n, width) {
    const cols = Math.min(n, width < 286 ? 1 : width < 548 || n === 4 ? 2 : width < 810 || n <= 6 ? 3 : 4);
    const rows = Math.ceil(n / cols);
    const gap = width < 548 ? 26 : width < 760 ? 36 : 52;
    const w = Math.min(244, Math.floor((width - (cols === 1 && n > 1 ? 60 : 32) - gap * (cols - 1)) / cols));
    const h = rows > 3 ? 52 : rows === 3 ? 58 : 66;
    const dy = rows > 3 ? 24 : rows === 3 ? 40 : 42;
    const mx = Math.floor((width - cols * w - (cols - 1) * gap) / 2);
    const my = rows > 3 ? 16 : 23;
    const height = 2 * my + rows * h + (rows - 1) * dy;
    const point = i => ({x: mx + (i % cols) * (w + gap), y: my + Math.floor(i / cols) * (h + dy)});
    return {cols, w, h, height, point, gap, dy};
  }

  const bend = 26, atTip = 1400, shared = 12000;

  // Measure completed paths independently of routing order. Treat an
  // obscured arrow or a shared segment as worse than a simple crossing.
  function conflictCost(a,b) {
    let score = 0;
    for (let j=1; j<a.length; j++) {
      const p = a[j-1], q = a[j], x = +(p[0] === q[0]), y = 1-x;
      const lo = Math.min(p[x],q[x]), hi = Math.max(p[x],q[x]);
      for (let k=1; k<b.length; k++) {
        const r = b[k-1], s = b[k];
        if (r[y] === s[y]) {
          if (r[y] === p[y] && Math.min(hi,Math.max(r[x],s[x])) > Math.max(lo,Math.min(r[x],s[x]))) return shared;
        } else if (r[x] >= lo && r[x] <= hi && p[y] >= Math.min(r[y],s[y]) && p[y] <= Math.max(r[y],s[y])) {
          const tip = j === a.length-1 && Math.abs(r[x]-q[x]) < 10 ||
                      k === b.length-1 && Math.abs(p[y]-s[y]) < 10;
          score += tip ? atTip : 840;
        }
      }
    }
    return score;
  }

  function pathCost(path) {
    let score = (path.length-2)*bend;
    for (let k=1; k<path.length; k++) {
      score += Math.abs(path[k][0]-path[k-1][0]) + Math.abs(path[k][1]-path[k-1][1]);
    }
    return score;
  }

  function conflicts(paths) {
    const pairs = [];
    for (let i=0; i<paths.length; i++) for (let j=0; j<i; j++) {
      const score = conflictCost(paths[i],paths[j]);
      if (score) pairs.push({i,j,score});
    }
    return pairs;
  }

  // A small rectilinear visibility grid. Only card ports and the open lanes
  // between rows/columns matter, so cost is independent of the zoom level.
  function routes(cards, edges, width, height, live = false) {
    if (!edges.length) return [];
    const round = v => Math.round(v * 100) / 100;
    const axes = [new Set(), new Set()];
    const boxes = cards.map(c => {
      // Merge sub-pixel lanes after a drag. Only the obstacle bounds are
      // rounded; the DOM and saved coordinates keep their exact positions.
      const w = round(c.w / 2), h = round(c.h / 2);
      const x = Math.round(c.x-w)+w, y = Math.round(c.y-h)+h;
      return {id:c.id, x,y,w,h, l:x-w, r:x+w, t:y-h, b:y+h, badge:!!c.proposals};
    });
    // Costs use the same units as path length. Prefer a detour over a
    // crossing, and a crossing over an obscured arrowhead or shared lane.
    const crossing = 485;
    const ports = new Map();
    for (const b of boxes) {
      const ends = [];
      // Spread connections across all four sides. Keep the two ends of
      // reciprocal links independent, even on a busy hub.
      for (const dir of [-1,1]) for (const vertical of [false,true]) {
        const edge = vertical ? b.y + dir*b.h : b.x + dir*b.w;
        const limit = vertical ? height : width;
        const span = vertical ? b.w : b.h;
        const slots = vertical ? 3 : 2;
        for (let k=-slots; k<=slots; k++) {
          const cross = round((vertical ? b.x : b.y) + k*(span-(vertical ? 13 : 10))/slots);
          if (vertical && dir < 0 && b.badge && cross > b.r-54) continue;
          // A dropped card may leave only a few pixels to its neighbor.
          // Shorten the last leg to their midline instead of entering it.
          let room = Infinity;
          for (const other of boxes) {
            if (other === b) continue;
            if (vertical ? cross < other.l-3 || cross > other.r+3
              : cross < other.t-3 || cross > other.b+3) continue;
            const near = vertical ? (dir < 0 ? other.b : other.t) : (dir < 0 ? other.r : other.l);
            if ((near-edge)*dir >= 0) room = Math.min(room,(near-edge)*dir);
          }
          const reach = Math.min(11, room < 21 ? room/2 : (room-6)/2);
          const exit = round(edge + dir*reach);
          if (exit < 3 || exit > limit-3) continue;
          const px = vertical ? cross : exit, py = vertical ? exit : cross;
          axes[0].add(px);
          axes[1].add(py);
          const end = round(edge + dir*Math.min(2,reach/3));
          ends.push({px,py, axis:+vertical, dir, penalty:Math.abs(k)*6,
            point:vertical ? [cross,end] : [end,cross]});
        }
      }
      ports.set(b.id, ends);
    }

    // Keep an outer lane, plus midlines even where manually placed cards
    // leave less room than the standard 11px port clearance.
    for (const [axis,limit] of [width,height].entries()) {
      axes[axis].add(3);
      axes[axis].add(limit-3);
    }
    // Only narrow gaps need a middle lane. Distant pairs would create a
    // large number of redundant intersections on freely placed layouts.
    for (const a of boxes) for (const b of boxes) {
      if (a === b) continue;
      if (a.r < b.l && b.l-a.r <= 70 && a.t < b.b && b.t < a.b) axes[0].add(round((a.r+b.l)/2));
      if (a.b < b.t && b.t-a.b <= 60 && a.l < b.r && b.l < a.r) axes[1].add(round((a.b+b.t)/2));
    }
    // Supplement the 11px ports with parallel lanes on both axes. In a
    // single column, links spanning many rows must all use the side margins.
    const lanes = width < 286 ? [3,7,15,19,23] : [5,17,23];
    for (const b of boxes) {
      if (b.t-5 >= 3) axes[1].add(round(b.t-5));
      if (b.b+5 <= height-3) axes[1].add(round(b.b+5));
      for (const d of lanes) {
        if (b.l-d >= 3) axes[0].add(round(b.l-d));
        if (b.r+d <= width-3) axes[0].add(round(b.r+d));
      }
    }
    const [xs,ys] = axes.map(set => [...set].sort((a,b)=>a-b));
    const nx = xs.length, size = nx*ys.length;
    const points = [], blocked = new Uint8Array(size), cost = new Float64Array(2*size);
    for (const y of ys) for (const x of xs) {
      const i = points.length;
      points.push([x,y]);
      for (const b of boxes) {
        const top = b.badge && x > b.r-55 && x < b.r ? b.t-8 : b.t;
        if (x > b.l-3 && x < b.r+3 && y > top-3 && y < b.b+3) {
          blocked[i] = 1;
          break;
        }
      }
    }
    for (const [id,ends] of ports) {
      for (const p of ends) p.i = xs.indexOf(p.px) + nx*ys.indexOf(p.py);
      ports.set(id, ends.filter(p => !blocked[p.i]));
    }

    // Mark whole segments, including their corners. Another line may cross
    // at a cost, but sharing a lane or an arrow port is much more expensive.
    function occupy(path, sign) {
      for (let j=1; j<path.length; j++) {
        const a = path[j-1], b = path[j], axis = +(a[0] === b[0]);
        const along = axis ? ys : xs, across = axis ? xs : ys;
        const lo = Math.min(a[axis],b[axis]), hi = Math.max(a[axis],b[axis]);
        for (let k=0; k<across.length; k++) {
          const gap = Math.abs(across[k]-a[1-axis]);
          if (gap >= 4) continue;
          for (let m=0; m<along.length && along[m]<=hi; m++) {
            if (along[m] < lo) continue;
            const v = 2 * (axis ? k + m*nx : m + k*nx);
            cost[v+axis] += sign * (gap === 0 ? shared : gap < 2.5 ? 90 : 10);
            if (!gap) {
              const arrow = j === path.length-1 && Math.abs(along[m]-b[axis]) <= 10;
              cost[v+1-axis] += sign * (arrow ? atTip : crossing);
            }
          }
        }
      }
    }

    // The short stub between a port and the grid is also part of the route.
    // Do not choose a port that would put a tip underneath a passing wire.
    function portCost(p) {
      const lane = p.axis ? ys : xs;
      const start = p.axis ? Math.floor(p.i/nx) : p.i%nx;
      const stride = p.axis ? nx : 1;
      for (let k=start-p.dir; (lane[k]-p.point[p.axis])*p.dir>0; k-=p.dir) {
        if (cost[2*(p.i+(k-start)*stride)+p.axis] >= crossing) return atTip;
      }
      return p.penalty;
    }

    // A* with two states per intersection (entry along x or y).
    // The direction matters: a short route with many bends is hard to follow.
    const done = new Uint8Array(2*size);
    const dist = new Float64Array(2*size), prev = new Int32Array(2*size);
    // Edge lengths and open directions are shared across all route searches.
    const step = new Float64Array(4*size);
    for (let i=0; i<size; i++) {
      if (blocked[i]) continue;
      if (i%nx && !blocked[i-1]) step[4*i] = step[4*(i-1)+1] = points[i][0]-points[i-1][0];
      if (i>=nx && !blocked[i-nx]) step[4*i+2] = step[4*(i-nx)+3] = points[i][1]-points[i-nx][1];
    }
    const heap = [], ranks = [];
    const goalAt = new Uint8Array(size);
    function search(from,to) {
      const starts = ports.get(from), ends = ports.get(to);
      let heapSize = 0;
      goalAt.fill(0);
      ends.forEach((p,k)=>{ goalAt[p.i] = k+1; });
      // Lower bound on the remaining distance to any target port.
      const target = byId.get(to);
      const offsetX = target.w + 11, offsetY = target.h + 11;
      dist.fill(Infinity);
      done.fill(0);
      function push(v, d, parent) {
        if (d >= dist[v]) return;
        dist[v] = d;
        prev[v] = parent;
        const point = points[v>>1];
        const score = d + Math.max(0,Math.abs(point[0]-target.x)-offsetX)
          + Math.max(0,Math.abs(point[1]-target.y)-offsetY);
        let i = heapSize++;
        while (i && ranks[(i-1)>>1] > score) {
          const p = (i-1)>>1;
          heap[i] = heap[p];
          ranks[i] = ranks[p];
          i = p;
        }
        heap[i] = v;
        ranks[i] = score;
      }
      function pop() {
        const first = heap[0];
        const last = heap[--heapSize], score = ranks[heapSize];
        let i = 0;
        while (2*i+1 < heapSize) {
          let child = 2*i+1;
          if (child+1 < heapSize && ranks[child+1] < ranks[child]) child++;
          if (ranks[child] >= score) break;
          heap[i] = heap[child];
          ranks[i] = ranks[child];
          i = child;
        }
        heap[i] = last;
        ranks[i] = score;
        return first;
      }
      starts.forEach((p,k) => {
        const v = 2*p.i+p.axis;
        push(v,portCost(p)+cost[v],-k-1);
      });
      let best = Infinity, finish, end;
      while (heapSize && ranks[0] < best) {
        const v = pop(), d = dist[v];
        if (done[v]) continue;
        done[v] = 1;
        const i = v>>1, axis = v&1;
        const goal = goalAt[i] && ends[goalAt[i]-1];
        if (goal && (axis !== goal.axis || prev[v] < 0 ||
            (points[prev[v]>>1][axis]-points[i][axis])*goal.dir > 0)) {
          const value = d + portCost(goal) + (axis === goal.axis ? 0 : bend+cost[v^1]);
          if (value < best) { best = value; finish = v; end = goal; }
        }
        const turn = bend + cost[v^1];
        const h = d + (axis ? turn : 0), vert = d + (axis ? 0 : turn);
        const dir = prev[v] < 0 ? starts[-prev[v]-1].dir : 0;
        const k = i*4, j = i*2;
        if (step[k] && (axis || dir !== 1)) push(j-2,h+step[k]+cost[j-2],v);
        if (step[k+1] && (axis || dir !== -1)) push(j+2,h+step[k+1]+cost[j+2],v);
        if (step[k+2] && (!axis || dir !== 1)) push(j+1-2*nx,vert+step[k+2]+cost[j+1-2*nx],v);
        if (step[k+3] && (!axis || dir !== -1)) push(j+1+2*nx,vert+step[k+3]+cost[j+1+2*nx],v);
      }
      if (!end) return null;
      const path = [end.point];
      function add(p) {
        const b = path[path.length-1], a = path[path.length-2];
        if (a && (p[0] === b[0] && b[0] === a[0] || p[1] === b[1] && b[1] === a[1])) path.pop();
        path.push(p);
      }
      let v = finish;
      while (v >= 0) { add(points[v>>1]); v = prev[v]; }
      add(starts[-v-1].point);
      return path.reverse();
    }

    const byId = new Map(boxes.map(b=>[b.id,b]));
    const jobs = edges.map((e,i) => {
      const a = byId.get(e.from), b = byId.get(e.to);
      const priority = e.active ? 2 : e.kind === "import" ? 1 : 0;
      const length = e.traced ? 0 : Math.abs(a.x-b.x)+Math.abs(a.y-b.y);
      return {a,b,i,priority,length};
    }).sort((a,b)=>a.length-b.length || b.priority-a.priority);
    const paths = [];
    // Reserve the traced path and short links, then let early decisions adapt
    // to all other links. Never move a card to make room for a wire.
    for (let pass=0; pass<(live || edges.length<2 ? 1 : 2); pass++) {
      for (const {a,b,i} of jobs) {
        if (paths[i]) occupy(paths[i],-1);
        const path = search(a.id,b.id);
        // An in-progress drag can momentarily cover every exit of a card.
        paths[i] = path || [[a.x,a.y],[b.x,a.y],[b.x,b.y]];
        occupy(paths[i],1);
      }
    }
    if (live || paths.length < 2) return paths;

    // A wire can block a later one even after individual rerouting. Free
    // both, try reserving each first and keep only a cheaper combined plan.
    // Bound this extra work by grid size, outside pointer-move frames.
    function pairCost(a,b,i,j) {
      let score = pathCost(a) + pathCost(b) + conflictCost(a,b);
      for (let k=0; k<paths.length; k++) {
        if (k !== i && k !== j) score += conflictCost(a,paths[k]) + conflictCost(b,paths[k]);
      }
      return score;
    }
    function routeAt(i) {
      return search(edges[i].from,edges[i].to) || paths[i];
    }
    const limit = Math.max(1,Math.min(5,Math.floor(8500/size)));
    const pairs = conflicts(paths).sort((a,b)=>b.score-a.score);
    for (const {i,j} of pairs.slice(0,limit)) {
      if (!conflictCost(paths[i],paths[j])) continue;
      let best = pairCost(paths[i],paths[j],i,j);
      occupy(paths[i],-1);
      occupy(paths[j],-1);
      for (const [x,y] of [[i,j],[j,i]]) {
        const a = routeAt(x);
        occupy(a,1);
        const b = routeAt(y);
        occupy(a,-1);
        const score = pairCost(a,b,x,y);
        if (score < best) {
          paths[x] = a;
          paths[y] = b;
          best = score;
        }
      }
      occupy(paths[i],1);
      occupy(paths[j],1);
    }
    return paths;
  }

  function drawing(points) {
    const tip = points[points.length - 1];
    const prev = points[points.length - 2];
    const angle = Math.atan2(tip[1] - prev[1], tip[0] - prev[0]) * 180 / Math.PI;
    const length = (a,b) => Math.abs(a[0]-b[0]) + Math.abs(a[1]-b[1]);
    const scale = Math.min(1,length(tip,prev)/7);
    let d = `M${points[0]}`;
    for (let i = 1; i < points.length - 1; i++) {
      const p = points[i];
      const next = length(p,points[i+1]);
      const radius = Math.min(6,length(p,points[i-1])/2,next/2,i===points.length-2 ? next-6*scale : 6);
      const towards = q => p.map((v,j) => v + Math.sign(q[j]-v)*radius);
      d += ` L${towards(points[i - 1])} Q${p} ${towards(points[i + 1])}`;
    }
    return {d:`${d} L${tip}`, transform:`translate(${tip}) rotate(${angle})${scale < 1 ? ` scale(${scale})` : ""}`};
  }

  // Label only clear runs of a wire. Leave room for corner radii, arrowheads,
  // cards and other links, including when a user has moved the endpoints.
  function badgeTransforms(cards, paths, width, height, marked) {
    const segments = paths.flatMap((path,i) => path.slice(1).map(([x,y],j) => {
      const [sx,sy] = path[j], length = Math.abs(x-sx) + Math.abs(y-sy);
      return {i,x,y,sx,sy,length, start:j ? 11 : 7, end:j===path.length-2 ? 13 : 11};
    }));
    const placed = [], transforms = paths.map(() => "scale(0)");
    function blocked(x,y,current) {
      return x < 7 || y < 7 || x > width-7 || y > height-7 ||
        cards.some(c => Math.abs(x-c.x)<c.w/2+7 && Math.abs(y-c.y)<c.h/2+7) ||
        placed.some(p => Math.hypot(x-p.x,y-p.y)<15) ||
        segments.some(s => s !== current &&
          x >= Math.min(s.sx,s.x)-8 && x <= Math.max(s.sx,s.x)+8 &&
          y >= Math.min(s.sy,s.y)-8 && y <= Math.max(s.sy,s.y)+8);
    }
    // The last wire in the SVG has the highest priority.
    for (let i=paths.length-1; i>=0; i--) {
      if (!marked[i]) continue;
      const runs = segments.filter(s => s.i === i && s.length >= s.start+s.end).sort((a,b) => b.length-a.length);
      search: for (const s of runs) {
        for (const fraction of [.5,.25,.75,0,1]) {
          const distance = s.start + fraction*(s.length-s.start-s.end);
          const x = s.sx + Math.sign(s.x-s.sx)*distance, y = s.sy + Math.sign(s.y-s.sy)*distance;
          if (blocked(x,y,s)) continue;
          placed.push({x,y});
          transforms[i] = `translate(${x},${y})`;
          break search;
        }
      }
    }
    return transforms;
  }

  function change(item,en) {
    const range = `${count(item.beforeCount)} → ${count(item.afterCount)}`;
    switch (item.delta) {
      case "added": return {range, sign:"+", label:en ? "Added" : "新增", classes:" mg-delta mg-added"};
      case "removed": return {range, sign:"−", label:en ? "Removed" : "移除", classes:" mg-delta mg-removed"};
      case "modified": return {range, sign:"Δ", label:en ? "Changed" : "变化", classes:" mg-delta mg-modified"};
      default: return {range, label:en ? "Unchanged" : "未变", classes:""};
    }
  }

  function cardChange(node,width,en) {
    const {range,sign,label,classes} = change(node,en);
    const files = en ? "Files" : "文件";
    const status = width < (en ? 150 : 125) ? sign : `${sign} ${label}`;
    const unit = width >= (en ? 190 : 165) ? files+" " : "";
    return {classes, description:`${label} · ${files} ${range}`,
      counts:sign ? `<span class="mg-delta-state">${status}</span>${unit}${range}`
        : `${label} · ${files} ${count(node.afterCount)}`};
  }

  // Heat is presentation only. Neither card order nor routing depends on it.
  function cardHeat(row, width, en) {
    const changed = count(row?.changed), affected = count(row?.affected), risk = count(row?.risk);
    if (!changed && !affected && !risk) return null;
    const tone = changed >= 5 ? "warm-3" : changed >= 2 ? "warm-2" : changed ? "warm-1" : "caller";
    const details = [
      changed && (en ? `${changed} changed file${changed === 1 ? "" : "s"}` : `${changed} 个文件有改动`),
      affected && (en ? `${affected} potentially affected caller file${affected === 1 ? "" : "s"}` : `${affected} 个调用方文件可能受影响`),
      risk && (en ? `${risk} file${risk === 1 ? "" : "s"} to check` : `${risk} 个文件需核对`),
    ];
    const short = changed && affected && width < (en ? 165 : 147);
    const counts = [
      changed && (short ? `Δ ${changed}` : en ? `${changed} changed` : `改动 ${changed}`),
      affected && (short ? `↗ ${affected}` : en ? `${affected} caller${affected === 1 ? "" : "s"}` : `调用方 ${affected}`),
    ];
    return {
      classes: ` mg-heat mg-${tone}`,
      description: details.filter(Boolean).join(" · "),
      counts: counts.filter(Boolean).join(" · "),
      badge: risk ? `<span class="mg-risk">! ${risk}</span>` : "",
    };
  }

  function render({nodes = [], edges = [], selected, en = false, width, trace, interactive = false,
                   linkFilter = "all", heat, ruleLinks, comparison = false, focusEdge, partial:incomplete = false, changesOnly = false}) {
    const t = (zh, english) => en ? english : zh;
    if (!nodes.length) return "";
    if (comparison) {
      trace = heat = null;
      nodes = nodes.map(n => n.proposals ? {...n,proposals:0} : n);
    }
    width = Math.max(180, Math.floor(Number.isFinite(width) && width > 0 ? width : 800));
    const path = trace?.path || [];
    const highlighted = new Set(path);
    const order = new Map();
    path.forEach((e, i) => { order.set(e.from, i + 1); order.set(e.to, i + 2); });
    const pinned = new Set(trace ? [trace.from, trace.to] : []);
    const focus = !trace && focusEdge && edges.find(e => e.from === focusEdge.from && e.to === focusEdge.to);
    if (focus) {
      pinned.add(focus.from);
      pinned.add(focus.to);
      highlighted.add(focus);
    }
    if (order.size) {
      // A long path is navigable in windows centered on the selected step.
      const start = Math.min(Math.max(0, order.size - MAX_NODES),
        Math.max(0, (order.get(selected) || 1) - 1 - Math.floor(MAX_NODES / 2)));
      pinned.clear();
      for (const id of Array.from(order.keys()).slice(start, start + MAX_NODES)) pinned.add(id);
    }
    const {visible, shown:overview, inside, links:all} = region(nodes, edges, selected, pinned, highlighted, comparison);
    const g = grid(visible.length, width);
    const active = e => trace?.to ? highlighted.has(e) : e.from === selected || e.to === selected;
    const decorate = list => list.slice().reverse().map(e=>({...e, active:active(e), traced:!comparison && e!==focus && highlighted.has(e)}));
    const allLinks = decorate(overview);
    const cropped = nodes.length > MAX_NODES;

    function plan(seed) {
      const ordered = arrange(seed, cropped ? overview : inside, g.cols);
      const byId = new Map(ordered.map((n,i)=>[n.id, {...n,...g.point(i)}]));
      const cards = Array.from(byId.values(), n => ({
        id:n.id, x:n.x+g.w/2, y:n.y+g.h/2, w:g.w, h:g.h, proposals:n.proposals,
      }));
      const paths = routes(cards,allLinks,width,g.height);
      const penalty = conflicts(paths).reduce((sum,p)=>sum+p.score,0);
      return {ordered,byId,cards,paths,penalty, cost:paths.reduce((sum,p)=>sum+pathCost(p),2*penalty)};
    }

    // A cropped map changes its neighborhood with the selection. Compare
    // actual wire geometry from a few deterministic starts. On smaller maps
    // retain a single order regardless of selection.
    let best = plan(visible.slice());
    if (cropped && allLinks.length > 1) {
      const staggered = visible.filter((_,i)=>i%2).concat(visible.filter((_,i)=>!(i%2)));
      const other = plan(staggered);
      if (other.cost < best.cost) best = other;
      if (best.penalty) {
        const shifted = plan(visible.slice(g.cols).concat(visible.slice(0,g.cols)));
        if (shifted.cost < best.cost) best = shifted;
      }
    }
    const {ordered,byId,cards} = best;
    // Keep card slots stable. Filter before capping the edge list, so a
    // busy module's outgoing links cannot crowd its incoming links out.
    const filtered = !trace && ["direct","in","out"].includes(linkFilter);
    const matches = e => e === focus || (linkFilter !== "in" && e.from === selected) ||
      (linkFilter !== "out" && e.to === selected);
    const shown = filtered ? inside.filter(matches).slice(0,MAX_EDGES) : overview;
    const total = filtered ? all.filter(matches).length : all.length;
    const links = filtered ? decorate(shown) : allLinks;
    const paths = filtered ? routes(cards,links,width,g.height) : best.paths;
    const changes = comparison ? links.map(e => change(e,en)) : [];
    const marks = comparison && badgeTransforms(cards,paths,width,g.height,changes.map(c=>!!c.sign));
    const wireLabel = t("点击连线查看文件", "Click a link to see files");
    const wireGroup = interactive && links.length
      ? `role="group" aria-label="${t("模块连线，方向键切换，回车查看文件", "Module links. Use arrows to navigate and Enter to inspect files.")}"`
      : 'aria-hidden="true"';
    const flagged = e=>!comparison && e.kind==="import" && ruleLinks?.has(JSON.stringify([e.from,e.to]));
    const svg = links.map((e,i) => {
      const a = byId.get(e.from), b = byId.get(e.to);
      const {d,transform} = drawing(paths[i]);
      // A solid link can include documentation references alongside imports.
      const total = e.pairs?.length || count(e.count);
      const imports = e.pairs?.length ? e.pairs.reduce((n,p)=>n+Number(p.kind === "import"),0)
        : e.kind === "import" ? total : 0;
      const impact = e.kind === "import" && heat?.links?.has(JSON.stringify([e.from,e.to]));
      const delta = changes[i];
      const details = delta ? [delta.label, t("文件关系","File links")+" "+delta.range,
        e.kind === "import" ? t("导入","Import") : t("引用","Reference")] : [
        imports && `${t("导入","Imports")} × ${imports}`,
        total > imports && `${t("引用","References")} × ${total-imports}`,
        impact && t("可能受影响的调用路径","Potentially affected call path"),
        flagged(e) && t("违反依赖规则","Violates import rules"),
      ].filter(Boolean);
      const label = [`${esc(a.label || e.from)} → ${esc(b.label || e.to)}`, ...details].join(" · ");
      // The highest-priority link is drawn last. Enter this group there
      // and let the arrow keys visit the rest without adding 18 Tab stops.
      const control = interactive
        ? ` role="button" tabindex="${i === links.length-1 ? 0 : -1}" aria-pressed="false" aria-label="${label}"` : "";
      // Arrow silhouettes stay distinct even when a narrow gap cannot fit
      // the sign: filled for additions, hollow for removals, barred for edits.
      const arrow = delta?.sign && e.delta === "modified" ? "M0 0L-4 -4V4Z M-5 -3H-7V3H-5Z"
        : delta?.sign && e.delta === "added" ? "M0 0L-7 -4V4Z" : "M0 0L-6 -3.5V3.5Z";
      const badge = delta?.sign ? `<g class="mg-delta-mark" transform="${marks[i]}" aria-hidden="true">
        <circle r="5.8"/><text text-anchor="middle" dy=".35em">${delta.sign}</text></g>` : "";
      return `<g class="mg-edge${e.kind === "import" ? "" : " mg-ref"}${e.active ? " mg-active" : ""}${e.traced ? " mg-traced" : ""}${impact ? " mg-impact" : ""}${flagged(e) ? " mg-violation" : ""}${delta?.classes || ""}"
        data-from="${esc(e.from)}" data-to="${esc(e.to)}"${control}>
        <title>${label}</title>
        ${interactive ? `<use href="#mg-line-${i}" class="mg-hit" aria-hidden="true"/>` : ""}
        <use href="#mg-line-${i}" class="mg-underlay"/>
        <path d="${d}" id="mg-line-${i}" fill="none" stroke="currentColor"/>
        <path d="${arrow}" fill="currentColor" transform="${transform}"/>${badge}</g>`;
    }).join("");
    const pct = x => (100 * x / width).toFixed(4) + "%";
    const buttons = Array.from(byId.values(), n => {
      const chosen = n.id === selected;
      const links = shown.filter(e => e.from === n.id || e.to === n.id);
      const neighbor = !chosen && links.some(active);
      const files = count(n.files), functions = count(n.functions), proposals = count(n.proposals);
      const stats = t(`${files} 文件 · ${functions} 函数`,
        `${files} file${files === 1 ? "" : "s"} · ${functions} function${functions === 1 ? "" : "s"}`);
      const label = esc(n.label || n.id);
      const compact = g.w < (en ? 176 : 154) || stats.length > 22;
      const matters = proposals ? t(`${proposals} 个提案`, `${proposals} proposal${proposals === 1 ? "" : "s"}`) : "";
      const metric = comparison ? cardChange(n,g.w,en) : cardHeat(heat?.byModule?.get(n.id), g.w, en);
      const description = [label, !comparison && stats, metric?.description, matters, ...links.map(e =>
        e.from === n.id ? t("指向 ", "To ") + esc(byId.get(e.to).label)
          : t("来自 ", "From ") + esc(byId.get(e.from).label))].filter(Boolean).join(" · ");
      const step = order.get(n.id);
      const endpoint = trace && !step && (n.id === trace.from || n.id === trace.to);
      const counts = compact ? `${icon("file-text", 12)}${files} ${icon("braces", 12)}${functions}` : stats;
      return `<button type="button" data-module="${esc(n.id)}" class="mg-node${neighbor ? " mg-neighbor" : ""}${step || endpoint ? " mg-on-path" : ""}${metric?.classes || ""}"
          aria-pressed="${chosen}" title="${description}" aria-label="${description}"
          style="left:${pct(n.x)};top:${n.y}px;width:${pct(g.w)};height:${g.h}px">
        <span class="mg-name">${step ? `<span class="mg-step">${step}</span>` : icon(n.id === "__root__" ? "folder-open" : "package", 15)}<bdi>${label}</bdi>${metric?.badge || ""}</span>
        <span class="mg-counts">${metric?.counts || counts}</span>
        ${proposals ? `<span class="mg-proposals">${icon("git-compare", 11)}${proposals}</span>` : ""}
      </button>`;
    }).join("");
    const key = (type, label) => `<span><i class="${type}" aria-hidden="true"></i>${label}</span>`;
    const summary = [
      shown.some(e => e.kind === "import") ? key("mg-import", t("导入", "Import")) : "",
      shown.some(flagged) ? key("mg-rule",t("违反依赖规则","Rule violation")) : "",
      shown.some(e => e.kind !== "import") ? key("mg-ref", t("路径或文档引用", "Path or document reference")) : "",
      !all.length && !(comparison && incomplete) ?
        `<span>${comparison && changesOnly ? t("跨模块依赖未变","No cross-module link changes")
          : t("未识别到跨模块关系", "No cross-module links detected")}</span>` : "",
      ordered.some(n => n.proposals) ? `<span>${icon("git-compare", 13)}${t("提案", "Proposals")}</span>` : "",
      interactive && links.length ? `<span class="mg-wire-hint">${wireLabel}</span>` : "",
    ].join("");
    const partial = (!filtered && visible.length < nodes.length) || shown.length < total;
    let status = partial
      ? t(`显示 ${visible.length} / ${nodes.length} 个模块 · ${shown.length} / ${total} 条关系`,
          `Showing ${visible.length} / ${nodes.length} modules · ${shown.length} / ${total} links`)
      : t("点击模块查看文件", "Select a module to inspect files");
    if (filtered) {
      status = total ? t(`显示 ${shown.length} / ${total} 条匹配关系`, `Showing ${shown.length} / ${total} matching links`)
        : t("所选模块没有符合条件的连线", "No matching links for this module");
      if (partial && interactive) status += t(" · 展开下方文件关系查看全部", " · Expand file links below for all matches");
    }
    const tools = interactive && nodes.length > 1 && !comparison ?
      `<button type="button" data-action="trace" class="pm-btn mg-route-slot" aria-pressed="${!!trace}">
        ${icon("git-branch",14)}${t("追踪依赖", "Trace path")}</button>` : "";
    return `<div class="mg-graph" role="group" aria-label="${t("模块关系图", "Module graph")}">
      ${tools}
      <div class="mg-plot" style="height:${g.height}px">
        <svg class="mg-links${path.length ? " mg-tracing" : ""}" ${wireGroup} viewBox="0 0 ${width} ${g.height}" preserveAspectRatio="none">${svg}</svg>
        ${buttons}
      </div>
      <div class="mg-key">${summary}<span class="mg-notice${partial ? " mg-partial" : ""}" role="status">${status}</span></div>
    </div>`;
  }
  return {render, findPath, routes, drawing, badgeTransforms};
})();
