/* Read-only analysis of the same import edges and Git snapshot as the live map. */
window.VibeMapHealth = (function () {
  const compare = (a,b) => a < b ? -1 : a > b ? 1 : 0;

  function connect(graph, from, to, evidence) {
    for (const id of [from,to]) {
      if (!graph.has(id)) graph.set(id, {out:new Map(), incoming:new Set()});
    }
    const links = graph.get(from).out;
    // File pairs arrive in path order. Keep one stable example per module link.
    if (!links.has(to)) links.set(to,evidence);
    graph.get(to).incoming.add(from);
  }

  // A component can contain many overlapping cycles. Show one short closed
  // walk through its first member, without implying the sorted list is a path.
  function example(graph, members) {
    const start = members[0], inside = new Set(members);
    const queue = [start], parent = new Map([[start,null]]);
    for (let i=0; i<queue.length; i++) {
      const id = queue[i];
      for (const next of graph.get(id).out.keys()) {
        if (next === start) {
          const path = [start];
          for (let p=id; p !== null; p=parent.get(p)) path.push(p);
          return path.reverse();
        }
        if (!inside.has(next) || parent.has(next)) continue;
        parent.set(next,id);
        queue.push(next);
      }
    }
  }

  // Iterative Kosaraju keeps long dependency chains off the JS call stack.
  function cyclesIn(graph) {
    const order = [], seen = new Set(), groups = [];
    for (const start of graph.keys()) {
      if (seen.has(start)) continue;
      const stack = [[start,false]];
      while (stack.length) {
        const [id,done] = stack.pop();
        if (done) { order.push(id); continue; }
        if (seen.has(id)) continue;
        seen.add(id);
        stack.push([id,true]);
        for (const next of graph.get(id).out.keys()) {
          if (!seen.has(next)) stack.push([next,false]);
        }
      }
    }
    seen.clear();
    for (const start of order.reverse()) {
      if (seen.has(start)) continue;
      const stack = [start], members = [];
      seen.add(start);
      while (stack.length) {
        const id = stack.pop();
        members.push(id);
        for (const next of graph.get(id).incoming) {
          if (seen.has(next)) continue;
          seen.add(next);
          stack.push(next);
        }
      }
      if (members.length > 1) {
        members.sort();
        groups.push({members,path:example(graph,members)});
      }
    }
    return groups.sort((a,b)=>b.members.length-a.members.length || compare(a.members[0],b.members[0]));
  }

  function reviewFiles(model, heat, cycles, moduleCycles, coupling, files) {
    if (heat?.status !== "ok") return [];
    const cyclic = new Set(cycles.flatMap(c=>c.members));
    const group = new Map();
    for (const c of moduleCycles) for (const id of c.members) group.set(id,c);
    const coupled = new Set(coupling.map(m=>m.id));
    const review = [];
    for (const file of heat.report.files) {
      const path = file.path, reasons = [];
      // Reuse the heatmap's validity checks on partial call analysis.
      if (heat.flagged.has(path)) {
        if (heat.removedCalls.has(path)) reasons.push("removed");
        for (const tag of ["LOCK","CONSTRAINT"]) {
          if (file.protected?.includes(tag)) reasons.push(tag);
        }
      }
      const node = files.get(path);
      if (node && !file.format_only && file.status !== "removed") {
        const id = model.files.get(path).module_id;
        const peers = [...node.incoming,...node.out.keys()].map(p=>model.files.get(p).module_id).filter(m=>m!==id);
        // A module cycle alone does not imply a circular file import. Limit
        // this weaker hint to files directly involved in a link in that group.
        if (cyclic.has(path)) reasons.push("cycle");
        else if (group.has(id) && peers.some(m=>group.get(m)===group.get(id))) reasons.push("moduleCycle");
        if (peers.length && coupled.has(id)) reasons.push("coupling");
      }
      if (reasons.length) review.push({file,reasons});
    }
    const priority = ["removed","LOCK","CONSTRAINT","cycle","moduleCycle","coupling"];
    return review.sort((a,b)=>priority.indexOf(a.reasons[0])-priority.indexOf(b.reasons[0]) ||
      b.reasons.length-a.reasons.length || compare(a.file.path,b.file.path));
  }

  function analyze(model, heat, threshold = 4) {
    const files = new Map(), modules = new Map();
    let imports = 0;
    // The live module graph has already collapsed same-module links. Start
    // from file adjacency to preserve those imports and exclude doc references.
    for (const from of [...model.files.keys()].sort()) {
      const source = model.files.get(from), targets = [];
      for (const [to,kind] of source.outgoing) {
        if (kind === "import" && from !== to && model.files.has(to)) targets.push(to);
      }
      for (const to of targets.sort()) {
        connect(files,from,to);
        imports++;
        const a = source.module_id, b = model.files.get(to).module_id;
        if (a === b) continue;
        connect(modules,a,b,{from,to});
      }
    }
    const cycles = cyclesIn(files), moduleCycles = cyclesIn(modules);
    for (const group of moduleCycles) {
      group.hops = group.path.slice(1).map((to,i)=>modules.get(group.path[i]).out.get(to));
    }
    const degrees = [...model.modules.keys()].map(id=>{
      const node = modules.get(id);
      const incoming = node ? [...node.incoming].sort() : [];
      const outgoing = node ? [...node.out.keys()].sort() : [];
      return {id,incoming,outgoing,degree:new Set([...incoming,...outgoing]).size};
    }).sort((a,b)=>b.degree-a.degree || compare(a.id,b.id));
    const coupling = degrees.filter(m=>m.degree >= threshold);
    const review = reviewFiles(model,heat,cycles,moduleCycles,coupling,files);
    return {imports,cycles,moduleCycles,degrees,coupling,threshold,review};
  }

  return {analyze};
})();
