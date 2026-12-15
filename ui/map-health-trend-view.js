/* Health trends read only the two architecture inventories bound to the Git diff. */
window.VibeMapHealthTrendView = (function () {
  function thresholdControl(t,threshold) {
    const limits = Array.from({length:9},(_,i)=>i+2).map(n=>
      `<option value="${n}" ${n===threshold ? "selected":""}>≥ ${n}</option>`).join("");
    return `<label>${t("高耦合阈值","Coupling threshold")}
      <select data-trendthreshold="" aria-label="${t("高耦合阈值","Coupling threshold")}">${limits}</select></label>`;
  }
  function create(report,{t,esc,icon,modName},prefs,series,compare=()=>window.VibeMapHealthTrend.compare(report,prefs.threshold)) {
    let result = compare();
    const keys = ["cycles","moduleCycles","coupling","imports"];
    const states = ["added","removed","modified","unchanged"];
    const changed = r => r.delta !== "unchanged";
    let tab = prefs.tab || (!result.partial && keys.find(k=>result[k].some(changed))) ||
      (!result.partial && keys.find(k=>result[k].length)) || "imports";
    let filter = "all", selected = 0;
    const sides = ["before","after"];
    const sideName = side => report.history ? (side==="before" ? "A" : "B")
      : side==="before" ? "HEAD" : t("已保存","Saved");
    const owners = sides.map(side=>new Map(report.architecture[side].files.map(f=>[f.path,f.module_id])));
    const labels = new Map();
    for (const side of sides) for (const f of report.architecture[side].files) {
      labels.set(f.module_id,modName({id:f.module_id,label:f.module_label || f.module_id}));
    }
    const name = id => labels.get(id) || id;
    const text = value => `<bdi dir="ltr">${esc(value).replaceAll("/","/<wbr>")}</bdi>`;
    const label = key => ({
      cycles:t("文件循环","File cycles"), moduleCycles:t("模块互依","Module cycles"),
      coupling:t("高耦合模块","High coupling"), imports:t("静态导入","Static imports")
    })[key];
    const stateLabel = key => ({
      all:t("全部","All"),added:t("新增","New"),removed:t("消失","Gone"),
      modified:t("变化","Changed"),unchanged:t("持续","Persistent")
    })[key];
    const tag = delta => `<span class="ma-tag ht-${delta}">${stateLabel(delta)}</span>`;
    const rows = () => filter==="all" ? result[tab] : result[tab].filter(r=>r.delta===filter);
    const amount = (a,b) => `<span class="ht-count" dir="ltr">${a ?? "—"} <i>→</i> ${b ?? "—"}</span>`;
    function select(key,value) {
      if (result.partial) return false;
      if (key==="tab" && keys.includes(value)) {
        prefs.tab = tab = value;
        filter = "all";
      } else if (key==="filter" && (value==="all" || states.includes(value))) {
        filter = value;
      } else if (key==="threshold" && Number.isInteger(+value) && +value>=2 && +value<=10) {
        prefs.threshold = +value;
        result = compare();
        if (tab!=="coupling") return true;
        filter = "all";
      } else if (key==="row" && Number.isInteger(+value) && rows()[+value]) {
        selected = +value;
        return true;
      } else return false;
      selected = 0;
      return true;
    }

    function tabs() {
      return `<div class="ht-tabs" role="group" aria-label="${t("健康指标","Health metrics")}">${keys.map(k=>{
        const a = result.before[k], b = result.after[k];
        const n = result[k].filter(changed).length;
        const detail = n ? t(`${n} 项变化`,n===1?"1 change":`${n} changes`) : t("无变化","Stable");
        return `<button type="button" data-trendtab="${k}" aria-pressed="${tab===k}">
          <span>${label(k)}</span><small>${detail}</small>${amount(a,b)}</button>`;
      }).join("")}</div>`;
    }

    function chart() {
      if (!series || series.total<3 || result.partial) return "";
      const points = series.points(result.threshold), total = series.total, n = points.length;
      const gaps = points.filter(p=>!p.counts).length;
      const sampled = n<total;
      const range = sampled ? t(`区间共 ${total} 次提交，等距抽样 ${n} 次`,`${n} samples across ${total} commits`)
        : t(`区间共 ${n} 次提交`,`${n} commits in range`);
      const button = `<button class="pm-btn" type="button" data-action="load-trend" ${series.loading?"disabled":""}>
        ${icon("activity")}${series.loading ? t("正在读取…","Loading…") : series.loaded ? t("重试缺失点","Retry gaps") : t("查看区间走势","Show commit trend")}</button>`;
      if (!series.loaded) return `<div class="ht-chart-head">${range}${button}</div>`;
      const values = points.map(p=>p.counts?.[tab]).filter(v=>v!=null);
      const low = Math.min(...values), high = Math.max(...values);
      const y = v=>high===low ? 50 : 80 - 60*(v-low)/(high-low);
      let move = true, line = "", markers = "";
      for (const p of points) {
        const v = p.counts?.[tab], x = 100*p.position;
        if (v==null) move=true;
        else {
          line += `${move?"M":"L"}${x*10} ${y(v)} `;
          move=false;
        }
        const value = v ?? "—";
        const tip = `${p.id.slice(0,8)} · ${p.subject || ""} · ${label(tab)} ${value} · ${t("对比相邻提交","Compare adjacent commits")}`;
        markers += `<button class="ht-dot${v==null?" ht-gap":""}" type="button" data-commit="${p.id}" title="${esc(tip)}" aria-label="${esc(tip)}"
          style="left:${x}%;--ht-y:${v==null ? 50 : y(v)}%"><b>${value}</b><code>${p.id.slice(0,7)}</code></button>`;
      }
      return `<div class="ht-chart-head"><strong>${label(tab)}</strong><span>${range}</span>
        ${gaps ? `<span class="pm-notice">${t(`缺失 ${gaps} 个点`,`Missing points: ${gaps}`)}</span>${button}` :
          `<span>${t("点击数据点对比相邻提交","Select a point to compare adjacent commits")}</span>`}</div>
        <div class="ht-plot-scroll"><div class="ht-plot" style="min-width:${(n-1)*77}px">
        <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
          <path d="${line}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
          ${markers}</div></div>`;
    }

    function rowTitle(row) {
      if (tab==="coupling") return name(row.id);
      if (tab==="imports") return row.from+" → "+row.to;
      const members = (row.after[0] || row.before[0]).members, first = members.slice(0,2);
      return (tab==="cycles" ? first : first.map(name)).join(" · ") + (members.length>2 ? " …" : "");
    }
    function item(row,i) {
      const title = rowTitle(row);
      const count = tab==="coupling" ? amount(row.before?.degree,row.after?.degree)
        : tab==="imports" ? "" : amount(row.before.length,row.after.length);
      return `<button type="button" class="pm-row ht-item" data-trendrow="${i}" aria-current="${i===selected}" title="${esc(title)}">
        ${tag(row.delta)}${text(title)}${count}</button>`;
    }
    function detail(row,file) {
      const pair = p => `<div class="ht-pair">${file(p.from)}<span>→</span>${file(p.to)}</div>`;
      const subtitle = s=>`<div class="ma-sub">${s}</div>`;
      const sideTitle = side => row.delta==="unchanged" ? t("两端相同","Same at both ends") : sideName(side);
      if (tab==="imports") {
        const ids = owners.map(m=>[m.get(row.from),m.get(row.to)]);
        const same = ids[0].every((id,i)=>id===ids[1][i]);
        const modules = sides.map((side,i)=>{
          if (row.delta===(i?"removed":"added") || (i===1 && same && row.delta==="unchanged")) return "";
          const caption = same && row.delta==="unchanged" ? sideTitle(side) : sideName(side);
          return subtitle(`${caption} · ${ids[i].map(id=>text(name(id))).join(" → ")}`);
        }).join("");
        return modules + pair(row);
      }
      if (tab==="coupling") {
        return sides.map((side,i)=>{
          const degree = row[side];
          if (i && row.delta==="unchanged") return "";
          if (!degree) return subtitle(sideName(side)+" · "+t("此端没有该模块","Module absent"));
          const neighbors = (title,ids) => `<p class="ht-neighbors"><strong>${title} · ${ids.length}</strong>
            ${ids.map(id=>text(name(id))).join(" · ") || "—"}</p>`;
          const status = degree.degree>=result.threshold ? t("达到阈值","At or above threshold") : t("低于阈值","Below threshold");
          const examples = report.architecture[side].edges.filter(e=>{
            const a = owners[i].get(e.from), b = owners[i].get(e.to);
            return e.kind==="import" && a!==b && (a===row.id || b===row.id);
          });
          return subtitle(`${sideTitle(side)} · ${t("关联模块","Neighbors")} ${degree.degree} · ${status}`)
            + neighbors(t("被导入","Imported by"),degree.incoming) + neighbors(t("导入","Imports"),degree.outgoing)
            + (examples.length ? `<details><summary>${t("文件导入","File imports")} · ${examples.length}</summary>${examples.map(pair).join("")}</details>` : "");
        }).join("");
      }
      const module = tab==="moduleCycles";
      const links = groups => groups.flatMap(g=>g.links.flatMap(e=>e.pairs || [e]));
      const evidence = sides.map(s=>links(row[s]));
      const key = p=>JSON.stringify([p.from,p.to]);
      return sides.map((side,i)=>{
        const groups = row[side];
        if (!groups.length || (i && row.delta==="unchanged")) return "";
        const other = new Set(evidence[1-i].map(key));
        const differences = evidence[i].filter(p=>!other.has(key(p)));
        const examples = groups.map(g=>{
          const path = g.path.map(id=>text(module ? name(id) : id)).join(" → ");
          return `<div class="ht-route">${path}</div>${g.hops.map(pair).join("")}`;
        }).join("");
        return subtitle(`${sideTitle(side)} · ${t("闭合路径示例","Example closed paths")}`) + examples +
          (row.delta==="modified" && differences.length ? subtitle(t("仅在此端参与循环的导入","Imports in a cycle only on this side"))+differences.map(pair).join("") : "");
      }).join("");
    }

    function render(range,file,alerts="") {
      const header = `<strong>${icon("git-compare")} ${range}</strong>`;
      if (result.partial) return `<div class="ma-summary">${header}</div>
        <p class="pm-notice" role="status">${t("两端的导入关系未能完整解析，已暂停健康趋势对比。","Incomplete import data. Health trends are unavailable for this comparison.")}</p>`;
      const list = rows(), current = list[selected];
      const explanation = {
        cycles:t("每组文件互相可达。合并、拆分或组内导入变化都标为「变化」。","Mutually reachable files form a group. Merges, splits and internal link changes count as changes."),
        moduleCycles:t("按模块汇总导入。模块互依可能由不同文件形成，未必存在文件循环。","Imports grouped by module. A module cycle can exist without a file cycle."),
        coupling:t("两端使用相同阈值，双向只算一个相邻模块。「消失」表示不再达到阈值或模块已移除。","Both sides count distinct neighbors. Gone means below threshold or no longer present."),
        imports:t("按文件路径比较静态导入。箭头从导入方指向被导入方，点有改动的路径可查看差异。","Static imports by file path, from importer to imported file. Select a changed path to see the diff.")
      }[tab];
      const filters = ["all",...states].map(k=>{
        const n = k==="all" ? result[tab].length : result[tab].filter(r=>r.delta===k).length;
        if (!n && k!=="all") return "";
        return `<button type="button" data-trendfilter="${k}" aria-pressed="${filter===k}">${stateLabel(k)} <span>${n}</span></button>`;
      }).join("");
      const empty = tab==="coupling" ? t("两端都没有模块达到当前阈值。","No modules meet the threshold on either side.")
        : t("两端都未检测到此类关系。","No relationships of this type at either endpoint.");
      const seriesBox = series && series.total>=3 ? `<section class="pm-panel ht-series" aria-live="polite">${chart()}</section>` : "";
      const listCount = tab==="coupling" ? t("相邻模块数","Neighbors") : tab==="imports" ? "" : t("组数","Groups");
      return `<div class="ma-summary ht-summary">${header}
          ${thresholdControl(t,result.threshold)}</div>
        ${alerts}${tabs()}${seriesBox}
        <div class="ht-filters ma-tabs">${filters}<small role="status">${explanation}</small></div>
        ${current ? `<div class="pm-columns ma-columns ht-columns">
          <section class="pm-panel ma-index"><h3>${label(tab)} <span>${list.length}</span><small>${listCount}</small></h3>
            <div class="pm-list">${list.map(item).join("")}</div></section>
          <section class="pm-panel ma-detail"><h3 tabindex="-1">${tag(current.delta)}
            <b>${tab==="coupling" ? text(name(current.id)) : t("导入依据","Import evidence")}</b></h3>
            <div class="pm-list">${detail(current,file)}</div></section>
        </div>` : `<p class="pm-panel pm-empty" role="status">${empty}</p>`}`;
    }
    return {render,select,chart,series};
  }
  return {create,thresholdControl};
})();
