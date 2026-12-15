/* Static import regressions for the same two trees as the comparison and its Git detail. */
window.VibeMapRegressionView = (function () {
  function kindLabel(kind,t) {
    return {
      cycles:t("文件循环","File cycles"), moduleCycles:t("模块互依","Module cycles"),
      coupling:t("高耦合","High coupling")
    }[kind];
  }

  // Review and Lab show a workspace summary, never a claim about a proposal's author.
  function summary({partial,alerts,violations=0,rulesUnavailable=false},{t,esc,icon},threshold,context="",expanded=false) {
    if (partial) return `<div class="reg-bar" role="status">${icon("info")}
      ${t("导入关系不完整，已暂停架构回归检查。","Incomplete import data. Regression checks paused.")}</div>`;
    const total = alerts.length;
    const count = kind => alerts.filter(a=>a.kind===kind).length;
    const details = ["cycles","moduleCycles","coupling"].filter(count)
      .map(k=>kindLabel(k,t)+" "+count(k)).join(" · ");
    const n = new Set(alerts.flatMap(a=>a.modules)).size;
    const headings = total ? [t(`架构回归预警 · ${total}`,`Regression alerts · ${total}`)] : [];
    if (rulesUnavailable) headings.push(t("规则检查不可用","Rule check unavailable"));
    else if (violations) headings.push(t(`新增违规 ${violations}`,violations===1?"1 new violation":`${violations} new violations`));
    const heading = headings.join(" · ") || (context ? t("未发现架构回归","No regressions detected")
      : t("未发现循环或耦合回归","No regressions detected in cycles or coupling"));
    const label = expanded ? t("收起预警","Close alerts") : total ? t("查看预警","View alerts")
      : violations ? t("查看违规","View violations") : rulesUnavailable ? t("查看对比","View comparison") : t("查看回归规则","View rules");
    const warn = total || violations;
    return `<div class="reg-bar${warn?" reg-warn":""}">
      <strong>${icon(warn?"shield-alert":rulesUnavailable?"info":"shield-check",16)}${heading}</strong>
      ${total ? `<span>${details} · ${t(`涉及 ${n} 个模块`,n===1?"1 module involved":`${n} modules involved`)}</span>` : ""}
      <small>${context ? esc(context)+" · " : ""}${t("耦合阈值","Coupling threshold")} ≥ ${threshold}</small>
      <button type="button" data-action="regressions" ${context ? "" : `aria-expanded="${expanded}"`}>
        ${label}${icon(expanded?"chevron-up":context?"chevron-right":"chevron-down",13)}</button>
    </div>`;
  }

  function create(report,ui,prefs,file) {
    const {t,esc,icon,modName} = ui;
    let result, analysis, selected = 0, expanded = false;
    const names = new Map();
    for (const f of report.architecture.after.files) {
      names.set(f.module_id,modName({id:f.module_id,label:f.module_label || f.module_id}));
    }
    const name = id => names.get(id) || id;
    const text = value => `<bdi dir="ltr">${esc(value)}</bdi>`;
    // Share one comparison with Health trends, including threshold changes.
    function compare() {
      const threshold = prefs.threshold ?? 4;
      if (!result || (!result.partial && result.threshold!==threshold)) {
        result = window.VibeMapHealthTrend.compare(report,threshold);
        analysis = window.VibeMapRegressions.analyze(report,threshold,result);
        selected = 0;
      }
      return result;
    }
    function reason(a) {
      if (a.kind==="coupling") return a.reason==="new" ? t("达到阈值","Threshold reached") : t("耦合增加","More neighbors");
      return {new:t("新增","New"),expanded:t("扩大","Expanded"),merged:t("合并","Merged")}[a.reason];
    }
    function subject(a) {
      const members = a.kind==="cycles" ? a.members : a.members.map(name);
      return members.slice(0,2).map(text).join(" · ") + (members.length>2 ? " …" : "");
    }
    function item(a,i) {
      return `<button type="button" class="pm-row reg-row" data-regression="${i}" aria-current="${i===selected}">
        <span>${kindLabel(a.kind,t)} · ${reason(a)}</span><code>${a.before} → ${a.after}</code>
        <span>${subject(a)}</span></button>`;
    }
    function detail(a) {
      const hub = a.kind==="coupling", files = a.kind==="cycles";
      const unit = hub ? t("相邻模块数","Neighbors") : files ? t("循环内文件数","Files in cycle") : t("互依模块数","Modules in cycle");
      const imports = a.pairs.map(p=>`<div class="ht-pair">${file(p.from)}<span>→</span>${file(p.to)}</div>`).join("");
      const info = hub ? t("检查是否需要直接依赖新增的相邻模块。双向导入只计一个邻居。",
        "Check whether each new direct dependency is needed. A two-way link counts as one neighbor.")
        : files ? t("检查新增导入是否形成回路。可在健康趋势中沿闭合路径查看。","Check the new imports against the closed path in Health trends.")
        : t("模块间存在回路，可能由不同文件连接。请检查新增的跨模块导入。","Different files may form the module cycle. Check the new cross-module imports.");
      return `<section class="pm-panel ma-detail">
        <h3 tabindex="-1"><b>${kindLabel(a.kind,t)} · ${reason(a)}${hub ? " · "+text(name(a.members[0])) : ""}</b>
          <small>${unit} <code>${a.before} → ${a.after}</code></small></h3>
        <div class="pm-list">
          <div class="ma-sub">${hub ? t("新增相邻模块","New neighbors") : t("涉及模块","Affected modules")}</div>
          <div class="reg-modules">${a.modules.slice(hub?1:0).map(id=>text(name(id))).join(" · ")}</div>
          <div class="ma-sub">${t("相关新增导入","Relevant new imports")} · ${a.pairs.length}</div>
          ${imports || `<p class="ma-note">${t("模块归属发生变化，没有对应的新文件导入。","Module boundaries changed without new file imports.")}</p>`}
          <p class="ma-note">${info}</p>
          <button type="button" class="pm-btn" data-action="regression-trend">${icon("activity")}${t("在健康趋势中查看","Inspect in Health trends")}</button>
        </div></section>`;
    }
    function bar() {
      compare();
      return summary(analysis,ui,result.threshold,"",expanded);
    }
    function render(range) {
      const banner = bar();
      const list = analysis.alerts;
      const rules = t("仅比较两端的静态导入。循环新增或扩大、相邻模块数首次达到阈值或在阈值以上继续增加时提醒。循环合并时与原来最大的组比较。",
        "Checks for new or larger cycles and coupling that reaches or grows above the threshold. Merges use the largest prior group. Static imports at the two endpoints only.");
      return `<div class="ma-summary ht-summary"><strong>${icon("git-compare")} ${range}</strong>
        ${window.VibeMapHealthTrendView.thresholdControl(t,result.threshold)}</div>
        ${banner}<p class="reg-rules">${rules}</p>
        ${list.length ? `<div class="pm-columns ma-columns ht-columns reg-columns">
          <section class="pm-panel ma-index"><h3>${t("待检查","To check")} <span>${list.length}</span>
            <small>${t("变化前 → 后","Before → After")}</small></h3>
            <div class="pm-list">${list.map(item).join("")}</div></section>
          ${detail(list[selected])}</div>` : ""}`;
    }
    return {bar,render,compare,
      get expanded(){return expanded;},
      get current(){return analysis?.alerts[selected];},
      toggle(){if (!compare().partial) expanded = !expanded;},
      select(i){if (Number.isInteger(i) && analysis.alerts[i]) selected = i;}
    };
  }
  return {create,summary};
})();
