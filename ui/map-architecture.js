/* Compare two complete file inventories from one bound Git report. */
window.VibeMapArchitecture = (function () {
  const union = (a,b) => new Set([...a.keys(), ...b.keys()]);
  const delta = (before,after,changed) => !before ? "added" : !after ? "removed" : changed ? "modified" : "unchanged";
  const compare = (a,b) => a < b ? -1 : a > b ? 1 : 0;
  const changedFirst = (a,b) => Number(a.delta === "unchanged") - Number(b.delta === "unchanged");
  const linkOrder = (a,b) => changedFirst(a,b) || compare(a.from,b.from) || compare(a.to,b.to);

  function snapshot(side, includeEdges) {
    const owners = new Map(), modules = new Map(), links = new Map();
    for (const f of side.files) {
      const id = f.module_id;
      owners.set(f.path,id);
      if (!modules.has(id)) modules.set(id,{label:f.module_label, paths:new Set(), functions:0});
      const node = modules.get(id);
      node.paths.add(f.path);
      node.functions += f.functions || 0;
    }
    // Use this side's module boundaries. A new SKILL.md can reassign an
    // untouched file and change which links cross a module boundary.
    if (includeEdges) for (const e of side.edges) {
      const from = owners.get(e.from), to = owners.get(e.to);
      if (!from || !to) return {modules, links:null};
      if (from === to) continue;
      const key = JSON.stringify([from,to]), pair = JSON.stringify([e.from,e.to]);
      if (!links.has(key)) links.set(key,{from,to,kind:"ref",pairs:new Map()});
      const link = links.get(key);
      if (e.kind === "import") link.kind = "import";
      if (!link.pairs.has(pair) || e.kind === "import") link.pairs.set(pair,e);
    }
    return {modules,links};
  }

  function compareLink(old, next) {
    const {from,to,kind} = next || old;
    const left = old?.pairs || new Map(), right = next?.pairs || new Map();
    const pairs = [];
    for (const key of union(left,right)) {
      const a = left.get(key), b = right.get(key), file = b || a;
      pairs.push({from:file.from, to:file.to, kind:file.kind, beforeKind:a?.kind, afterKind:b?.kind,
        delta:delta(a,b,a?.kind !== b?.kind)});
    }
    // A replaced pair or an import becoming a document link can leave the
    // two counts identical. Compare real file paths and edge kinds.
    return {from,to,kind, beforeCount:left.size, afterCount:right.size, count:pairs.length,
      delta:delta(old,next,pairs.some(p=>p.delta !== "unchanged")), pairs:pairs.sort(linkOrder)};
  }

  function index(report) {
    const arch = report.architecture;
    if (!arch || !["ok","partial"].includes(arch.status)) {
      return {nodes:[], edges:[], byId:new Map(), partial:true};
    }
    const before = snapshot(arch.before,arch.status === "ok"), after = snapshot(arch.after,arch.status === "ok");
    const partial = arch.status !== "ok" || !before.links || !after.links;
    const incident = new Set(), edges = [];
    if (!partial) for (const key of union(before.links,after.links)) {
      const edge = compareLink(before.links.get(key),after.links.get(key));
      if (edge.delta !== "unchanged") incident.add(edge.from).add(edge.to);
      edges.push(edge);
    }

    const edited = new Set(report.files.map(f=>f.path)), nodes = [];
    for (const id of union(before.modules,after.modules)) {
      const old = before.modules.get(id), next = after.modules.get(id);
      const left = old?.paths || new Set(), right = next?.paths || new Set();
      const changes = [];
      for (const path of union(left,right)) {
        const state = delta(left.has(path),right.has(path),edited.has(path));
        if (state !== "unchanged") changes.push({path,delta:state});
      }
      const current = next || old;
      nodes.push({id, label:current.label, files:current.paths.size, functions:current.functions,
        beforeCount:left.size, afterCount:right.size, delta:delta(old,next,changes.length || incident.has(id)),
        changes:changes.sort((a,b)=>compare(a.path,b.path))});
    }
    nodes.sort((a,b)=>changedFirst(a,b) || compare(a.id,b.id));
    return {nodes, edges:edges.sort(linkOrder), byId:new Map(nodes.map(n=>[n.id,n])), partial};
  }
  return {index};
})();
