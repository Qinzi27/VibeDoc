/* Compare one stored proposal with its saved baseline. Unsent editor text,
   checked subsets, Git HEAD and approval decisions never enter this comparison. */
window.VibeReviewArchitecture = (function () {
  const source = /\.(?:py|[cm]?[jt]s|[jt]sx)$/i;
  const limitOK = n => Number.isInteger(n) && n>=2 && n<=10;

  // A group may already have a smaller cycle. Show the return path for an
  // actual new edge rather than an arbitrary pre-existing loop in that group.
  function closedPath(alert,trend,owners) {
    const pair = alert.pairs[0];
    if (!pair) return [];
    const id = p=>alert.kind==="cycles" ? p : owners.get(p)?.module_id;
    const from = id(pair.from), to = id(pair.to);
    const group = trend[alert.kind][alert.index].after.find(g=>g.members===alert.members);
    if (!group) return [];
    const graph = new Map(group.members.map(k=>[k,[]]));
    for (const link of group.links) graph.get(link.from).push(link.to);
    const queue = [to], parent = new Map([[to,null]]);
    for (let i=0; i<queue.length; i++) {
      const node = queue[i];
      if (node===from) {
        const route = [];
        for (let k=from; k!=null; k=parent.get(k)) route.push(k);
        return [from,...route.reverse()];
      }
      for (const next of graph.get(node) || []) {
        if (parent.has(next)) continue;
        parent.set(next,node);
        queue.push(next);
      }
    }
    return [];
  }

  function create({t,esc,icon,workspace,remote,options,jump}) {
    let active, timer;
    const text = x=>`<bdi dir="ltr">${esc(x)}</bdi>`;
    const title = ()=>t("应用前架构预检","Pre-apply architecture check");
    const live = item=>item===active && item.slot.isConnected && item.path===workspace() &&
      (item.example || item.remote===remote());

    const ready = item=>item.status==="ok" || item.status==="rules-unavailable";
    const warns = item=>item.analysis.alerts.length || item.check?.added.length;

    // A rule-store outage does not invalidate the graph itself. Keep its
    // evidence accessible, without presenting a complete or clean check.
    function checkRules(report,rules) {
      if (!rules) return null;
      try {
        const diff = window.VibeMapRules.compare(report,rules);
        return diff.partial ? null : {...diff,rules};
      } catch (_) { return null; }
    }

    function results(item) {
      const {report,analysis,trend,threshold,expanded,check} = item;
      const alerts = analysis.alerts;
      const added = trend.imports.filter(p=>p.delta==="added");
      const removed = trend.imports.filter(p=>p.delta==="removed");
      const count = alerts.length;
      const scope = item.example ? t("只读示例","Read-only example") : t(`已保存 → 提案 r${item.revision}`,`Saved → Proposal r${item.revision}`);
      const labels = [], history = [];
      if (count) labels.push(t(`${count} 项预警`,count===1?"1 alert":`${count} alerts`));
      if (!check) labels.push(t("规则检查不可用","Rule check unavailable"));
      else {
        const n = check.added.length;
        if (n) labels.push(t(`新增违规 ${n}`,n===1?"1 new violation":`${n} new violations`));
        if (!labels.length) labels.push(t("未触发新增预警","No new alerts"));
        if (check.removed.length) history.push(t("已解除","Resolved")+" "+check.removed.length);
        if (check.unchanged.length) history.push(t("原有违规","Existing violations")+" "+check.unchanged.length);
      }
      const summary = `<div class="pa-summary">
        <strong>${icon(warns(item)?"shield-alert":check?"shield-check":"info",15)}${title()}</strong>
        <span>${scope}</span><b>${labels.join(" · ")}</b>
        ${history.length?`<span>${history.join(" · ")}</span>`:""}
        <span>${t("静态导入","Static imports")} <code>+${added.length} / −${removed.length}</code></span>
        <button type="button" class="rev-btn rev-btn-xs" data-preflight="toggle" aria-expanded="${expanded}">
          ${expanded?t("收起","Collapse"):t("查看详情","Details")}${icon(expanded?"chevron-up":"chevron-down",12)}</button>
        ${refreshButton(item)}</div>`;
      if (!expanded) return summary;

      const owners = new Map(report.architecture.after.files.map(f=>[f.path,f]));
      const modules = new Map([...owners.values()].map(f=>[f.module_id,f.module_label || f.module_id]));
      const name = id => id==="__root__" ? t("根目录","Root") : modules.get(id) || id;
      const limits = Array.from({length:9},(_,i)=>i+2).map(n=>
        `<option value="${n}" ${threshold===n?"selected":""}>≥ ${n}</option>`).join("");
      const arrow = '<i aria-hidden="true">→</i>';
      function finding(alert) {
        const hub = alert.kind==="coupling", files = alert.kind==="cycles";
        const what = hub ? t("高耦合模块","High coupling") : files ? t("文件循环","File cycle") : t("模块互依","Module cycle");
        const unit = hub ? t("相邻模块","Neighbors") : files ? t("循环内文件","Files in cycle") : t("互依模块","Modules in cycle");
        const reason = hub ? (alert.reason==="new"?t("达到阈值","Threshold reached"):t("耦合增加","More neighbors"))
          : {new:t("新增","New"),expanded:t("扩大","Expanded"),merged:t("合并","Merged")}[alert.reason];
        const path = hub ? [] : closedPath(alert,trend,owners);
        const ids = path.length ? path : alert.members;
        const route = ids.map(id=>text(files?id:name(id))).join(path.length ? arrow : " · ");
        const involved = hub ? alert.modules.slice(1) : alert.modules;
        const caption = hub ? t("新增相邻模块","New neighbors") : t("涉及模块","Affected modules");
        const detail = hub || files || !path.length || path.length-1<involved.length
          ? `<small>${caption} · ${involved.map(id=>text(name(id))).join(" · ")}</small>` : "";
        return `<div class="pa-finding"><div><b>${what}</b> · ${reason}
          <small>${unit} <code>${alert.before} → ${alert.after}</code></small></div>
          <div class="pa-route">${route}</div>${detail}</div>`;
      }
      const lines = {};
      for (const side of ["before","after"]) {
        lines[side] = new Map(report.architecture[side].edges
          .filter(e=>e.kind==="import" && e.from===report.target_path).map(e=>[e.to,e.line]));
      }
      const moduleId = id=>text(id==="__root__" ? name(id) : id);
      function policyList() {
        if (!check) return `<div class="pa-note">${t("未核对模块规则，请重新预检。","Module rules were not checked. Run preflight again.")}</div>`;
        if (!check.rules.length) return "";
        const groups = new Map();
        for (const {from,to,kind} of check.rules) {
          if (!groups.has(from)) groups.set(from,{kind,targets:[]});
          groups.get(from).targets.push(to);
        }
        const lines = [...groups].map(([id,{kind,targets}])=>
          `<div class="pa-rule">${moduleId(id)}
            ${kind==="deny"?t("禁止导入","must not import"):t("仅允许导入","may only import")}
            ${targets.map(moduleId).join(" · ")}</div>`).join("");
        return item.example
          ? `<div class="pa-policies">${t("示例规则","Sample rule")} · ${lines}</div>`
          : `<details class="pa-policies"><summary>${t("项目规则","Project rules")} · ${check.rules.length}</summary>${lines}</details>`;
      }
      function ruleNote(v,add) {
        const status = add?t("新增违规","New violation"):t("已解除","Resolved");
        const reason = v.kind==="deny"?t("禁止导入","Forbidden import"):t("超出允许范围","Outside allowlist");
        return `<small class="pa-rule ${add?"pa-new":"pa-resolved"}">${status} · ${reason}
          ${moduleId(v.source)} ${arrow} ${moduleId(v.target)}</small>`;
      }
      const key = p=>JSON.stringify([p.from,p.to]);
      const flagged = new Map([...(check?.added || []),...(check?.removed || [])].map(v=>[key(v),v]));
      const pair = (p,violation)=>{
        const add = p.delta==="added", side = add?"after":"before";
        const line = p.from===report.target_path && lines[side].get(p.to);
        const label = add?t("候选稿","Candidate"):t("原稿","Baseline");
        const button = Number.isSafeInteger(line) && line>0
          ? `<button type="button" data-preflight="jump" data-side="${side}" data-line="${line}"
            class="rev-btn rev-btn-xs">${label} L${line}${icon("chevron-right",12)}</button>` : "";
        return `<div class="pa-edge"><b>${add?t("新增","Added"):t("移除","Removed")}</b>
          <div class="pa-route">${text(p.from)}${arrow}${text(p.to)}${violation?ruleNote(violation,add):""}</div>${button}</div>`;
      };
      // Attach each warning to the import's existing jump rather than
      // rendering the same file pair twice in separate result lists.
      const marked = [], ordinary = [];
      for (const p of [...added,...removed]) {
        const v = flagged.size ? flagged.get(key(p)) : null;
        (v ? marked : ordinary).push(pair(p,v));
      }
      const existing = check?.unchanged.length
        ? `<details class="pa-policies"><summary>${t("原有违规，提案未改变","Existing violations unchanged by this proposal")} · ${check.unchanged.length}</summary>
          ${check.unchanged.map(v=>`<div class="pa-route">${text(v.from)}${arrow}${text(v.to)}</div>`).join("")}</details>` : "";
      const caption = item.example ? t("仅模拟导入变化，不会创建提案或写入文件。","Simulated changes only. No proposal or file is written.")
        : t("仅分析此修订的静态导入，不含未提交的编辑。预检不改变审批结果。",
            "Static imports in this revision only. Unsent edits are excluded. Approval is unaffected.");
      return summary+`<div class="pa-options"><span>${caption}</span>
        <label>${t("高耦合阈值","Coupling threshold")} <select data-preflight-limit="">${limits}</select></label></div>
        <div class="pa-body">
          ${count ? `<div class="pa-findings">${alerts.map(finding).join("")}</div>` : ""}
          ${policyList()}
          ${added.length || removed.length ? `<div class="pa-edges">${marked.join("")}${ordinary.join("")}</div>`
            : `<div class="pa-note">${t("项目内可解析的静态导入没有变化。","No change in resolved project imports.")}</div>`}
          ${existing}
        </div>`;
    }

    function refreshButton(item) {
      if (item.example) return "";
      const label = t("重新预检","Run preflight again");
      return `<button type="button" class="rev-btn rev-btn-xs" data-preflight="refresh" aria-label="${label}" title="${label}">${icon("refresh-cw",13)}</button>`;
    }

    function paint(item) {
      if (!live(item)) return;
      const {slot,status} = item;
      const messages = {
        loading:t("正在对比已保存文件与候选稿…","Comparing saved files with the candidate…"),
        remote:t("仅支持本地项目。","Available for local projects only."),
        stale:t("提案或磁盘文件已变化，请刷新审查并核对基线。","Proposal or files changed. Refresh Review and check the baseline."),
        incomplete:t("扫描不完整，请检查项目范围或文件大小。","Incomplete scan. Check the project scope and file sizes."),
        partial:t("部分导入无法解析，已暂停预检。","Incomplete import data. Preflight paused."),
        unsupported:t("此文件类型暂无导入分析。","Import analysis is unavailable for this file type."),
        error:t("暂时无法预检，请重试。","Preflight unavailable. Try again.")
      };
      const tone = !ready(item) ? "" : warns(item) ? "pa-warn" : item.check ? "pa-clear" : "";
      const inner = ready(item) ? results(item) : `<div class="pa-summary">
        <strong>${icon("info",15)}${title()}</strong><span>${messages[status] || messages.error}</span>
        ${["error","incomplete","partial"].includes(status) ? refreshButton(item) : ""}</div>`;
      slot.hidden = false;
      slot.innerHTML = `<section class="pa-check ${tone}" data-state="${status}">${inner}</section>`;
    }

    function analyze(item) {
      const trend = window.VibeMapHealthTrend.compare(item.report,item.threshold);
      if (trend.partial) return "partial";
      item.trend = trend;
      item.analysis = window.VibeMapRegressions.analyze(item.report,item.threshold,trend);
      item.expanded ??= !!warns(item);
      return item.check ? "ok" : "rules-unavailable";
    }

    async function read(item) {
      const {scope,threshold} = await options();
      if (!live(item)) return;
      item.threshold ??= limitOK(threshold) ? threshold : 4;
      const url = "/api/review/architecture?id="+encodeURIComponent(item.pid)+"&binding="+
        encodeURIComponent(item.binding)+"&scope="+(scope==="repo"?"repo":"workspace");
      const response = await fetch(url,{cache:"no-store"});
      if (!live(item)) return;
      const report = await response.json();
      if (!live(item)) return;
      if (!response.ok || !report.ok) return [404,409].includes(response.status)?"stale":"error";
      if (report.architecture?.status==="remote") return "remote";
      if (report.workspace_path!==item.path || report.proposal_id!==item.pid || report.binding_digest!==item.binding ||
          report.revision!==item.revision || report.target_path!==item.target) return "stale";
      const status = report.architecture?.status;
      if (status!=="ok") return ["stale","partial","unsupported","incomplete"].includes(status) ? status : "error";
      for (const side of ["before","after"]) {
        const files = report.architecture[side]?.files;
        if (!Array.isArray(files) || !files.some(f=>f.path===item.target)) return "incomplete";
      }
      let record;
      try { record = await window.VibeMapRules.load(item.path); }
      catch (_) { /* Keep the import and cycle evidence for this revision. */ }
      if (!live(item)) return;
      item.report = report;
      item.check = checkRules(report,record?.workspace_path===item.path ? record.rules : null);
      return analyze(item);
    }

    function bind(item) {
      const {slot} = item;
      slot.onclick = event=>{
        const btn = event.target.closest("[data-preflight]");
        if (!btn || !live(item)) return;
        const {preflight,side,line} = btn.dataset;
        if (preflight==="refresh") return refresh();
        if (!ready(item)) return;
        if (preflight==="jump") return jump(side,+line,btn);
        if (preflight==="toggle") {
          item.expanded = !item.expanded;
          item.manual = true;
          paint(item);
          slot.querySelector('[data-preflight="toggle"]')?.focus({preventScroll:true});
        }
      };
      slot.onchange = event=>{
        const n = +event.target.value;
        if (!live(item) || !ready(item) || event.target.dataset.preflightLimit==null || !limitOK(n)) return;
        item.threshold = n;
        item.status = analyze(item);
        paint(item);
        slot.querySelector("[data-preflight-limit]")?.focus({preventScroll:true});
      };
    }

    async function run(item) {
      try { item.status = await read(item); }
      catch (_) { item.status = "error"; }
      paint(item);
    }
    function refresh(delay=0) {
      if (!active || active.example || active.remote || active.conflict || !live(active)) return;
      if (timer) clearTimeout(timer);
      const {slot,path,pid,binding,revision,target,threshold,manual} = active;
      // A refreshed check can introduce a new violation. Auto-open its evidence
      // unless the reviewer explicitly chose to show or hide details.
      const expanded = manual ? active.expanded : undefined;
      const item = active = {slot,path,pid,binding,revision,target,threshold,manual,expanded,
        remote:false,conflict:false,status:"loading"};
      bind(item);
      paint(item);
      if (delay) timer = setTimeout(()=>run(item),delay);
      else return run(item);
    }
    function clear() {
      if (timer) clearTimeout(timer);
      if (active) {
        const {slot} = active;
        slot.onclick = slot.onchange = null;
        slot.hidden = true;
        slot.innerHTML = "";
        active = null;
      }
    }
    function mount(slot,detail) {
      const p = detail?.proposal, rev = detail?.revision;
      if (!slot || !p || !rev?.binding_digest || !source.test(p.target_path) ||
          ["rejected","applied"].includes(p.status)) return clear();
      const path = workspace(), conflict = detail.gate?.baseline_status!=="MATCH";
      const key = {path,pid:p.proposal_id,binding:rev.binding_digest,revision:rev.revision,target:p.target_path,
        remote:remote(),conflict};
      if (active && Object.keys(key).every(k=>active[k]===key[k])) {
        active.slot = slot;
        bind(active);
        paint(active);
        return;
      }
      clear();
      const item = active = {...key,slot,status:key.remote?"remote":conflict?"stale":"loading"};
      bind(item);
      paint(item);
      if (item.status==="loading") return run(item);
    }
    function example(slot,report) {
      clear();
      const item = active = {slot,example:true,report,path:workspace(),threshold:4,expanded:true};
      item.check = checkRules(report,[{kind:"deny",from:"billing",to:"checkout"}]);
      item.status = analyze(item);
      bind(item);
      paint(item);
    }

    function changed(event) {
      if (!event.detail?.workspace || event.detail.workspace===active?.path) refresh(350);
    }
    for (const event of ["focus","vibedoc:document-saved","vibedoc:disk-changed","vibedoc:rules-changed"]) {
      window.addEventListener(event,changed);
    }
    return {mount,clear,example};
  }
  return {create};
})();
