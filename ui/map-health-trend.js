/* Compare the complete file-level import graphs of two Git snapshots. */
window.VibeMapHealthTrend = (function () {
  const order = (a,b) => a < b ? -1 : a > b ? 1 : 0;
  const byPair = (a,b) => order(a.from,b.from) || order(a.to,b.to);
  const changedFirst = (a,b) => Number(a.delta==="unchanged") - Number(b.delta==="unchanged");
  const key = pair => JSON.stringify([pair.from,pair.to]);
  const delta = (a,b,changed) => !a ? "added" : !b ? "removed" : changed ? "modified" : "unchanged";
  const valid = value => typeof value === "string" && value.length > 0;

  // The module diagram has already collapsed internal dependencies. Rebuild
  // the live analyzer's input from each side's own paths and module boundaries.
  function snapshot(side,threshold) {
    if (!Array.isArray(side?.files) || !Array.isArray(side.edges) || side.truncated || side.skipped) return null;
    const files = new Map(), modules = new Map();
    for (const f of side.files) {
      if (!valid(f?.path) || !valid(f.module_id) || files.has(f.path)) return null;
      modules.set(f.module_id,{id:f.module_id});
      files.set(f.path,{module_id:f.module_id,outgoing:new Map()});
    }
    for (const e of side.edges) {
      if (!valid(e?.kind) || !files.has(e.from) || !files.has(e.to)) return null;
      if (e.kind === "import" && e.from !== e.to) files.get(e.from).outgoing.set(e.to,"import");
    }
    const health = window.VibeMapHealth.analyze({files,modules},null,threshold);
    return {files,health};
  }

  // Callers collecting a history series must check the containing report's
  // completeness before passing a single side. Retain no graph in the series.
  function measure(side) {
    const data = snapshot(side);
    if (!data) return null;
    const h = data.health;
    return {cycles:h.cycles.length,moduleCycles:h.moduleCycles.length,imports:h.imports,
      degrees:h.degrees.map(m=>m.degree)};
  }

  function owners(groups) {
    const index = new Map();
    for (const group of groups) for (const id of group.members) index.set(id,group);
    return index;
  }

  function evidence({files,health}) {
    const {cycles,moduleCycles,degrees,coupling} = health;
    const fileGroups = owners(cycles), moduleGroups = owners(moduleCycles);
    for (const g of cycles) g.hops = g.path.slice(1).map((to,i)=>({from:g.path[i],to}));
    for (const g of [...cycles,...moduleCycles]) g.links = [];

    // Keep every internal link, including those outside the example path.
    // For module cycles also retain all concrete imports supporting each hop.
    const imports = [], links = new Map();
    for (const [from,file] of files) {
      for (const to of file.outgoing.keys()) imports.push({from,to});
    }
    for (const pair of imports.sort(byPair)) {
      const g = fileGroups.get(pair.from);
      if (g && g === fileGroups.get(pair.to)) g.links.push(pair);
      const from = files.get(pair.from).module_id, to = files.get(pair.to).module_id;
      const m = moduleGroups.get(from);
      if (!m || from===to || m !== moduleGroups.get(to)) continue;
      const id = key({from,to});
      if (!links.has(id)) {
        const edge = {from,to,pairs:[]};
        m.links.push(edge);
        links.set(id,edge);
      }
      links.get(id).pairs.push(pair);
    }
    for (const g of moduleCycles) g.links.sort(byPair);
    const counts = {cycles:cycles.length,moduleCycles:moduleCycles.length,coupling:coupling.length,imports:imports.length};
    return {counts,fileGroups,moduleGroups,degrees:new Map(degrees.map(m=>[m.id,m])),
      imports:new Map(imports.map(e=>[key(e),e]))};
  }

  // A member belongs to at most one SCC on each side. Traverse the bipartite
  // overlap graph through that index so merges and splits each form one row.
  function compareGroups(left,right) {
    const sides = [left,right], seen = new Set(), rows = [];
    const byFirst = (a,b) => order(a.members[0],b.members[0]);
    for (const [side,index] of sides.entries()) {
      for (const start of index.values()) {
        if (seen.has(start)) continue;
        const pending = [[side,start]], groups = [[],[]];
        seen.add(start);
        while (pending.length) {
          const [i,group] = pending.pop();
          groups[i].push(group);
          for (const id of group.members) {
            const other = sides[1-i].get(id);
            if (!other || seen.has(other)) continue;
            seen.add(other);
            pending.push([1-i,other]);
          }
        }
        const [before,after] = groups.map(list=>list.sort(byFirst));
        // Each member has an internal outgoing edge, so canonical links also
        // capture membership changes even if the shortest example is identical.
        const changed = before.length !== 1 || after.length !== 1 ||
          JSON.stringify(before[0].links) !== JSON.stringify(after[0].links);
        rows.push({before,after,delta:delta(before.length,after.length,changed)});
      }
    }
    const first = row => {
      const a = row.before[0], b = row.after[0];
      if (!a || !b) return a || b;
      return byFirst(a,b)<0 ? a : b;
    };
    return rows.sort((a,b)=>changedFirst(a,b) || byFirst(first(a),first(b)));
  }

  function compareDegrees(left,right,threshold) {
    const rows = [];
    for (const id of new Set([...left.keys(),...right.keys()])) {
      const before = left.get(id) || null, after = right.get(id) || null;
      const a = before?.degree >= threshold, b = after?.degree >= threshold;
      if (!a && !b) continue;
      // Direction and neighbor identity can change at constant degree.
      rows.push({id,before,after,delta:delta(a,b,JSON.stringify(before)!==JSON.stringify(after))});
    }
    return rows.sort((a,b)=>changedFirst(a,b) || order(a.id,b.id));
  }

  function compareImports(left,right) {
    const rows = [];
    for (const id of new Set([...left.keys(),...right.keys()])) {
      const a = left.get(id), b = right.get(id);
      rows.push({...(a || b),delta:delta(a,b,false)});
    }
    return rows.sort((a,b)=>changedFirst(a,b) || byPair(a,b));
  }

  function compare(report,threshold=4) {
    const arch = report?.architecture;
    if (arch?.status !== "ok" || report.ok===false || report.skipped || report.truncated ||
        (report.status && report.status !== "ok") || (report.impact_status && report.impact_status !== "ok")) {
      return {partial:true};
    }
    const a = snapshot(arch.before,threshold), b = snapshot(arch.after,threshold);
    if (!a || !b) return {partial:true};
    const left = evidence(a), right = evidence(b);
    return {partial:false,threshold,before:left.counts,after:right.counts,
      cycles:compareGroups(left.fileGroups,right.fileGroups),
      moduleCycles:compareGroups(left.moduleGroups,right.moduleGroups),
      coupling:compareDegrees(left.degrees,right.degrees,threshold),
      imports:compareImports(left.imports,right.imports)};
  }
  return {compare,measure};
})();
