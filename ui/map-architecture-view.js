/* Read-only union of two Git snapshots. Removed nodes never enter the live map. */
window.VibeArchitectureView = (function () {
  function create(report, {t,esc,icon,kindLabel,modName,preferred,english,trendPrefs={}}) {
    const status = report?.status === "ok" ? report.architecture?.status : report?.status;
    if (!["ok","partial"].includes(status) || report?.status !== "ok") {
      return { render() {
        const reason = ({
          no_git:t("没有找到本机 Git，安装后请刷新。","Install Git locally and refresh."),
          not_repo:t("当前文件夹不在 Git 仓库中。请打开本机仓库再对比。","Open a folder in a local Git repository to compare architecture."),
          no_head:t("仓库还没有首次提交，暂时无法比较架构。","An initial commit is required to compare architecture."),
          remote:t("架构对比仅支持本机 Git 仓库。","Architecture comparison requires a local Git repository."),
          incomplete:t("部分文件无法读取或超出扫描范围，无法可靠判断模块增删。请打开较小的子目录。",
            "Some files could not be scanned reliably. Open a smaller subfolder to compare modules."),
          stale:t("项目或范围已改变，请刷新后重新对比。","The project or scope changed. Refresh to compare again.")
        })[status] || t("无法加载架构对比，请刷新或重新加载工作区。","Could not compare architecture. Refresh or reload the workspace.");
        return `<p class="pm-panel pm-empty" role="status">${reason}</p>`;
      }};
    }

    const {nodes,edges,byId,partial} = window.VibeMapArchitecture.index(report);
    const files = new Map(report.files.map(f=>[f.path,f.status]));
    // Search both inventories so a former path can locate a removed module.
    const members = new Map(nodes.map(n=>[n.id,new Set()]));
    for (const side of [report.architecture.before,report.architecture.after]) {
      for (const f of side.files) members.get(f.module_id).add(f.path);
    }
    const changed = row => row.delta !== "unchanged";
    const changes = nodes.filter(changed), links = edges.filter(changed);
    const edgeIndex = new Map(edges.map((edge,i)=>[edge,i]));
    const counts = row => `<span class="ma-count" dir="ltr">${row.beforeCount} → ${row.afterCount}</span>`;
    const attrs = s => esc(s).replace(/\r/g,"&#13;");
    const name = id => `<bdi>${esc(modName(byId.get(id)))}</bdi>`;
    const title = row => row.pairs ? `${name(row.from)} → ${name(row.to)}` : name(row.id);
    const label = state => ({
      added:t("新增","Added"),removed:t("移除","Removed"),modified:t("变化","Changed"),unchanged:t("未变","Unchanged")
    })[state];
    const tag = state => `<span class="ma-tag ma-${state}">${({added:"+",removed:"−",modified:"Δ",unchanged:"="})[state]} ${label(state)}</span>`;
    const incident = (e,id) => e.from===id || e.to===id;
    let only = changes.length > 0, selected = byId.get(preferred), edge = null;
    const queries = {nodes:"",edges:""};
    const shownNodes = () => only ? changes : nodes;
    const shownEdges = () => only ? links : edges;
    if (!selected || (only && !changed(selected))) selected = shownNodes()[0];

    function select(key,value) {
      if (key === "only") {
        only = !only && changes.length > 0;
        if (only && edge && !changed(edge)) edge = null;
        if (only && !changed(selected)) selected = changes[0];
      } else if (key === "module") {
        if (!byId.has(value)) return;
        selected = byId.get(value);
        edge = null;
      } else if (key === "link") {
        if (!edges[value]) return;
        edge = edges[value];
        selected = byId.get(edge.from);
      } else if (key === "tab") {
        if (value === "nodes") edge = null;
        if (value === "edges" && !edge) {
          edge = shownEdges().find(e=>incident(e,selected.id)) || shownEdges()[0];
          if (edge) selected = byId.get(edge.from);
        }
      }
    }

    function diagram(width) {
      const display = shownNodes().map(n=>n.id==="__root__" ? {...n,label:modName(n)} : n);
      return window.VibeModuleGraph.render({nodes:display, edges:shownEdges(), selected:selected?.id, width,
        en:english(), comparison:true, partial, changesOnly:only, interactive:true, focusEdge:edge});
    }

    function file(path) {
      const text = `<bdi dir="ltr">${esc(path)}</bdi>`;
      if (!files.has(path)) return `<span class="ma-path" title="${attrs(path)}">${text}</span>`;
      const help = t("查看 Git 改动","View Git diff") + " · " + attrs(path);
      return `<button type="button" class="ma-path" title="${help}" aria-label="${help}" data-archfile="${attrs(path)}">
        ${text}${icon("chevron-right",12)}</button>`;
    }
    function item(row) {
      const target = row.pairs ? `data-archlink="${edgeIndex.get(row)}"` : `data-archnode="${attrs(row.id)}"`;
      const active = row === (edge || selected);
      return `<button type="button" class="pm-row ma-item" ${target} aria-current="${active}">
        ${tag(row.delta)}<span>${title(row)}</span>${counts(row)}</button>`;
    }
    function matches(row,terms) {
      if (!terms.length) return true;
      const paths = row.pairs ? row.pairs.flatMap(p=>[p.from,p.to]) : [...members.get(row.id)];
      const keys = row.pairs ? [row.from,row.to,modName(byId.get(row.from)),modName(byId.get(row.to))]
        : [row.id,modName(row)];
      const text = [...keys,label(row.delta),...paths].join(" ").toLowerCase();
      return terms.every(term=>text.includes(term));
    }
    function filter(value) {
      queries[edge ? "edges" : "nodes"] = value;
      const terms = value.toLowerCase().trim().split(/\s+/).filter(Boolean);
      const list = edge ? shownEdges() : shownNodes();
      const hits = list.filter(row=>matches(row,terms));
      const count = terms.length ? `${hits.length} / ${list.length}` : edge ? t("文件关系数","File links") : t("文件数","Files");
      const html = hits.map(item).join("") ||
        `<p class="ma-note">${t("当前列表没有匹配项。","No matches in this list.")}</p>`;
      return {count,html};
    }
    function pairRow(p) {
      const kind = p.delta === "modified" ? kindLabel(p.beforeKind) + " → " + kindLabel(p.afterKind) : kindLabel(p.kind);
      return `<div class="ma-pair">${tag(p.delta)}<span class="ma-kind">${kind}</span>
        <div>${file(p.from)}<span aria-hidden="true">→</span>${file(p.to)}</div></div>`;
    }
    function details() {
      const row = edge || selected;
      const unit = edge ? t("文件关系","File links") : t("文件","Files");
      let body;
      if (edge) {
        body = edge.pairs.filter(p=>!only || changed(p)).map(pairRow).join("");
      } else {
        const nearby = shownEdges().filter(e=>incident(e,row.id));
        const rows = row.changes.map(f => {
          const reassigned = files.get(f.path) !== f.delta && f.delta !== "modified";
          const note = reassigned ? (f.delta === "added" ? t("移入","Moved in") : t("移出","Moved out")) : "";
          return `<div class="ma-file">${tag(f.delta)}${file(f.path)}${note ? `<small>${note}</small>` : ""}</div>`;
        }).join("");
        body = rows || `<p class="ma-note">${t("模块内文件未变。","Files in this module are unchanged.")}</p>`;
        if (nearby.length) body += `<div class="ma-sub">${t("关联依赖","Related links")} · ${nearby.length}</div>` + nearby.map(item).join("");
      }
      return `<section class="pm-panel ma-detail">
        <h3 tabindex="-1">${tag(row.delta)}<b>${title(row)}</b><small>${unit} ${counts(row)}</small></h3>
        <div class="pm-list">${body}</div></section>`;
    }

    const regressions = window.VibeMapRegressionView?.create(report,{t,esc,icon,modName},trendPrefs,file);
    function render(width,trend) {
      const query = queries[edge ? "edges" : "nodes"];
      const hint = edge ? t("筛选依赖两端的模块或文件","Filter link endpoints") : t("筛选模块或文件","Filter modules or files");
      const tab = (mode,text,n,on) => `<button type="button" data-archtab="${mode}" aria-pressed="${on}" ${n ? "" : "disabled"}>
        ${text} <span>${n}</span></button>`;
      const summary = partial ? t(`${changes.length} 个模块有文件变化`,`${changes.length} modules with file changes`)
        : !changes.length ? t("未发现模块或依赖变化","No module or dependency changes")
        : t(`${changes.length} 个模块 · ${links.length} 条依赖有变化`,`${changes.length} modules · ${links.length} links changed`);
      const pair = report.history;
      let digits = 8;
      if (pair) while (digits < pair.before.length && pair.before.slice(0,digits) === pair.after.slice(0,digits)) digits++;
      const hash = id=>`<code title="${esc(id)}">${esc(id.slice(0,digits))}</code>`;
      const range = pair ? `A ${hash(pair.before)} → B ${hash(pair.after)}`
        : `HEAD ${hash(report.head)} → ${t("已保存的工作区","Saved files")}`;
      if (regressions?.expanded) return regressions.render(range);
      const banner = regressions?.bar() || "";
      if (trend) return trend.render(range,file,banner);
      const head = `<div class="ma-summary">
        <strong>${icon("git-compare")} ${range}</strong>
        <span role="status">${summary}</span>
        <button class="pm-btn" type="button" data-action="only-changes" aria-pressed="${only}" ${changes.length ? "" : "disabled"}>
          ${icon("filter")}${t("仅看变化","Changes only")}</button>
        </div>${banner}
        <div class="ma-key">${tag("added")}${tag("removed")}${tag("modified")}
          <span>${pair ? t("卡片显示提交中的文件数，连线表示跨模块依赖","Cards count committed files. Links show cross-module dependencies.")
            : t("卡片显示 Git 可见文件数，连线表示跨模块依赖","Cards count Git-visible files. Links show cross-module dependencies.")}</span>
          <small>${t("对比布局仅本次有效","Temporary layout")}</small></div>
        ${partial ? `<div class="pm-notice" role="status">${t("部分关系无法解析，仅比较模块内文件，已隐藏依赖变化。",
          "Some links could not be resolved. Only module files are compared. Dependency changes are hidden.")}</div>` : ""}`;
      if (!nodes.length) return head + `<p class="pm-empty">${t("当前范围没有可比较的文件。","No comparable files in this scope.")}</p>`;
      const result = filter(query);
      return head + `<div class="pm-overview">${diagram(width)}</div>
        <div class="pm-columns ma-columns">
          <section class="pm-panel ma-index">
            <div class="ma-tabs">${tab("nodes",t("模块","Modules"),shownNodes().length,!edge)}
              ${partial ? "" : tab("edges",t("依赖","Links"),shownEdges().length,!!edge)}
              <small role="status">${result.count}</small></div>
            <label class="pm-search ma-search">${icon("search",13)}
              <input type="search" aria-label="${hint}" placeholder="${hint}" autocomplete="off" spellcheck="false" value="${attrs(query)}"></label>
            <div class="pm-list">${result.html}</div>
          </section>${details()}
        </div>`;
    }
    return {render, diagram, select, filter, report, regressions, hasFile:path=>files.has(path), get edge(){return edge;},
      link(from,to) {return edges.findIndex(e=>e.from===from && e.to===to);}};
  }
  return {create};
})();
