/* Compare complete Git snapshots. A changed trend row alone is not a regression. */
window.VibeMapRegressions = (function () {
  const key = (from,to) => JSON.stringify([from,to]);

  // One trend row may include a split and a merge. Compare each resulting
  // component to its largest predecessor, so a reshuffle cannot inflate risk.
  function cycleAlerts(alerts,kind,rows,owners,added,oldDirections) {
    const files = kind === "cycles";
    rows.forEach((row,index)=>{
      if (row.delta==="unchanged" || !row.after.length) return;
      const previous = new Map();
      for (const group of row.before) for (const id of group.members) previous.set(id,group);
      for (const {members,links} of row.after) {
        const parents = new Set();
        let before = 0;
        for (const id of members) {
          const parent = previous.get(id);
          if (!parent) continue;
          parents.add(parent);
          before = Math.max(before,parent.members.length);
        }
        const after = members.length;
        if (after<=before) continue;
        const reason = !parents.size ? "new" : parents.size>1 ? "merged" : "expanded";
        const modules = files ? [...new Set(members.map(id=>owners.get(id)))].sort() : members;
        const pairs = [];
        for (const link of links) {
          // Rewiring inside an old cycle did not connect the new members.
          const source = previous.get(link.from);
          if (source && source===previous.get(link.to)) continue;
          if (!files && oldDirections.has(key(link.from,link.to))) continue;
          for (const {from,to} of link.pairs || [link]) {
            if (added.has(key(from,to))) pairs.push({from,to});
          }
        }
        alerts.push({kind,index,reason,members,modules,pairs,before,after});
      }
    });
  }

  function couplingAlerts(alerts,rows,threshold,owners,added) {
    const gained = new Map();
    rows.forEach(({id,before:left,after:right},index)=>{
      const before = left?.degree ?? 0, after = right?.degree ?? 0;
      if (after<threshold || after<=before) return;
      const reason = before<threshold ? "new" : "increased";
      const old = new Set(left ? [...left.incoming,...left.outgoing] : []);
      const peers = new Set([...right.incoming,...right.outgoing].filter(peer=>!old.has(peer)));
      const pairs = [];
      gained.set(id,{peers,pairs});
      alerts.push({kind:"coupling",index,reason,members:[id],modules:[id,...[...peers].sort()],pairs,before,after});
    });
    // Both endpoints can be hubs. Attribute only imports to new neighbors,
    // regardless of direction, in a single pass over the added file edges.
    for (const {from,to} of added.values()) {
      const a = owners.get(from), b = owners.get(to);
      const source = gained.get(a), target = gained.get(b);
      if (source?.peers.has(b)) source.pairs.push({from,to});
      if (target?.peers.has(a)) target.pairs.push({from,to});
    }
  }

  function analyze(report,threshold=4,trend=null) {
    // The trend view can supply its own comparison for this same report.
    if (!trend || (!trend.partial && trend.threshold!==threshold)) {
      trend = window.VibeMapHealthTrend.compare(report,threshold);
    }
    const alerts = [];
    if (trend.partial) return {partial:true,alerts};
    const owners = side => new Map(report.architecture[side].files.map(f=>[f.path,f.module_id]));
    const left = owners("before"), right = owners("after");
    const added = new Map(), oldDirections = new Set();
    for (const pair of trend.imports) {
      const {from,to} = pair;
      if (pair.delta==="added") added.set(key(from,to),pair);
      else oldDirections.add(key(left.get(from),left.get(to)));
    }
    cycleAlerts(alerts,"cycles",trend.cycles,right,added,oldDirections);
    cycleAlerts(alerts,"moduleCycles",trend.moduleCycles,right,added,oldDirections);
    couplingAlerts(alerts,trend.coupling,threshold,right,added);
    return {partial:false,alerts};
  }
  return {analyze};
})();
