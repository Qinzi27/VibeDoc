/* The project map reads disk snapshots. No draft, proposal or file is modified here. */
window.VibeProjectMap = (function () {
  const esc = value => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const icon = (name, size = 14) => window.VibeIcons?.svg(name, {size}) || "";
  const english = () => window.VibeI18n?.getLang() === "en";
  const t = (zh, en) => english() ? en : zh;
  const host = () => window.VibeDocHost;
  const pathNow = () => host().getState().workspaceProfile?.path;
  const sessionNow = () => window.VibeRemoteSSH?.getSession?.()?.session_id || "";
  const fnKey = (path, name) => path + "#" + name;
  const basename = path => path.split("/").pop();
  const modName = m => m.id === "__root__" ? t("根目录", "Root") : m.label;
  const byName = (a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
  const kindLabel = kind => ({
    import: t("导入", "Import"), path_ref: t("路径", "Path"), script_ref: t("脚本引用", "Script reference"),
    doc_ref: t("文档链接", "Doc link"), call: t("调用", "Call"),
  })[kind] || t("引用", "Reference");
  const blank = message => `<p class="pm-empty">${message}</p>`;

  function indexProject(data, proposals) {
    const modules = new Map(), files = new Map(), functions = new Map(), groups = new Map();
    const node = (id, name) => ({id, name, incoming:new Map(), outgoing:new Map()});
    for (const f of data.files) {
      const file = {...f, ...node(f.path, basename(f.path)), fns:[], proposals:[]};
      files.set(file.id, file);
      if (!modules.has(f.module_id)) {
        modules.set(f.module_id, {id:f.module_id, label:f.module_label, members:[], functions:0, proposals:0});
      }
      modules.get(f.module_id).members.push(file);
    }
    for (const entry of data.python.files) {
      const file = files.get(entry.path);
      if (!file) continue;
      file.digest = entry.digest;
      for (const def of entry.functions) {
        const fn = {...node(fnKey(entry.path, def.name), def.name), line:def.line, path:entry.path};
        functions.set(fn.id, fn);
        file.fns.push(fn);
      }
      modules.get(file.module_id).functions += file.fns.length;
    }
    function connect(a, b, kind) {
      if (!a || !b) return;
      if (a.outgoing.get(b.id) === "import") return;
      a.outgoing.set(b.id, kind);
      b.incoming.set(a.id, kind);
    }
    for (const e of data.edges) connect(files.get(e.from), files.get(e.to), e.kind);
    for (const e of data.python.imports) connect(files.get(e.source), files.get(e.target), "import");
    for (const e of data.python.calls) {
      connect(functions.get(fnKey(e.source, e.caller)), functions.get(fnKey(e.target, e.callee)), "call");
    }
    for (const file of files.values()) {
      for (const [id, kind] of file.outgoing) {
        const from = file.module_id, to = files.get(id).module_id;
        if (from === to) continue;
        const key = JSON.stringify([from, to]);
        if (!groups.has(key)) groups.set(key, {from, to, count:0, kind:"ref", pairs:[]});
        const edge = groups.get(key);
        edge.count++;
        edge.pairs.push({from:file.path,to:id,kind});
        if (kind === "import") edge.kind = "import";
      }
    }
    const open = (proposals || []).filter(p => !["applied","rejected"].includes(p.status));
    for (const p of open) {
      const file = files.get(p.target_path);
      if (!file) continue;
      file.proposals.push(p);
      modules.get(file.module_id).proposals++;
    }
    for (const m of modules.values()) {
      m.members.sort((a,b) => b.proposals.length - a.proposals.length || b.fns.length - a.fns.length ||
        b.incoming.size - a.incoming.size || byName(a,b));
    }
    const nodes = [...modules.values()].map(m => ({
      id:m.id, label:m.label, files:m.members.length, functions:m.functions, proposals:m.proposals,
    }));
    return {modules, files, functions, nodes, edges:[...groups.values()], open, data, reviewAvailable:!!proposals};
  }

  // Only import/call edges propagate impact. A Markdown link is not a runtime dependency.
  function upstream(index, focus) {
    const seen = new Set([focus.id]), levels = [];
    let frontier = [focus];
    for (let depth=0; depth<2; depth++) {
      const next = [];
      for (const item of frontier) {
        for (const [id, kind] of item.incoming) {
          if (seen.has(id) || (kind !== "import" && kind !== "call")) continue;
          seen.add(id);
          next.push(index.get(id));
        }
      }
      levels.push(next);
      frontier = next;
    }
    return levels;
  }

  let root, active = false, generation = 0, model, repo = false, pendingFile, width = 0;
  let level = "module", moduleId, fileId, fnId, notice = "", loading = false;
  let trace = null, comparison = null;
  let layouts = null, restoreLayout = false;
  let canvasKey, linkFilter = "all";
  // An inspected link is local to the current snapshot. It never replaces
  // the selected module, the active trace, or the saved layout.
  let canvas, inspected = null, backEdge = null;
  let gitView = {};
  let architecture = null, archReturn = null, timeline = null;
  let trend = null, trendMode = false, trendPrefs = {};
  let alertTarget = null, diskTimer;
  let health = null, healthReturn = null;
  let rules = null, ruleEpoch = 0;
  function ruleCount() {
    if (rules?.pending) return t("草稿","Draft");
    return rules?.count==null ? "–" : rules.violations ? t(`违规 ${rules.violations}`,rules.violations===1?"1 violation":`${rules.violations} violations`) : rules.count;
  }
  function updateRuleCount() {
    const count = root.querySelector('[data-level="rules"] span');
    if (count) count.textContent = ruleCount();
  }
  function syncRules(path,record,epoch) {
    if (!rules || rules.path!==path) {
      const view = window.VibeMapRulesView.create(path,{
        t,esc,icon,modName,edited:updateRuleCount,
        valid:()=>active && rules===view && path===pathNow() && !sessionNow(),
        changed() {
          ++ruleEpoch;
          if (loading) return;
          if (level!=="rules") { render(); return; }
          updateRuleCount();
        }
      });
      rules = view;
    }
    rules.sync(model,epoch===ruleEpoch ? record : undefined);
  }
  let heatEnabled = false, heat = null, heatMode = "module", heatReturn = null;
  const activeHeat = () => heatEnabled && heat?.status === "ok" ? heat : null;
  const visibleFilter = () => trace ? "all" : linkFilter;
  const scopeKey = () => repo ? "repo" : "workspace";
  const current = () => model.files.get(fileId);
  const currentFn = () => model.functions.get(fnId);

  function chooseFile(file, fn) {
    fileId = file.id;
    moduleId = file.module_id;
    const weight = f => f.incoming.size * 2 + f.outgoing.size;
    fnId = fn?.id || file.fns.reduce((best, f) => !best || weight(f) > weight(best) ? f : best, null)?.id;
  }

  function chooseDefault() {
    const last = model.files.get(pendingFile || fileId);
    const initial = model.files.get(host().getState().currentFile);
    const proposed = model.open.map(p => model.files.get(p.target_path)).find(Boolean);
    // Expose a useful graph on first open, even when the current document is a README.
    const score = file => file.incoming.size * 2 + file.outgoing.size + (file.fns.length ? 3 : 0);
    const featured = [...model.files.values()].sort((a,b) => score(b) - score(a))[0];
    const select = last || proposed || (!repo && initial?.fns.length ? initial : null) || featured;
    if (select) chooseFile(select, last?.fns.find(fn => fn.id === fnId));
    if (pendingFile) level = "file";
    pendingFile = null;
    if (level === "function" && !currentFn()) level = "file";
    if (level === "changes" && !model.reviewAvailable) level = "module";
  }

  async function read(url) {
    const response = await fetch(url, {cache:"no-store"});
    if (!response.ok) throw new Error("unavailable");
    const data = await response.json();
    if (!data.ok) throw new Error("unavailable");
    return data;
  }

  async function refresh(target = null, pair = null) {
    if (!active) return;
    if (diskTimer) clearTimeout(diskTimer);
    const keepAlerts = target || (level === "architecture" && !timeline && architecture?.regressions?.expanded);
    const resume = pair || (timeline && model?.data.workspace_path === pathNow() && !sessionNow()
      ? timeline.selected() : null);
    if (resume) level = "architecture";
    timeline = null;
    const priorHealth = level === "health" ? health?.preferences() : null;
    trend = null;
    health = healthReturn = null;
    canvas = inspected = backEdge = null;
    heat = heatReturn = null;
    architecture = archReturn = null;
    comparison = null;
    const ticket = ++generation, path = pathNow(), remote = sessionNow();
    const valid = () => ticket === generation && active && path === pathNow() && remote === sessionNow();
    loading = true;
    notice = "";
    root.setAttribute("aria-busy", "true");
    const comparing = level === "architecture" && !resume;
    const needImpact = heatEnabled || level === "health";
    const wait = resume ? t("正在刷新提交记录…","Refreshing commits…") : (needImpact || comparing) && !remote ? t("正在比对 HEAD 与已保存文件…","Comparing HEAD with saved files…")
      : t("正在读取项目结构…","Reading project structure…");
    root.innerHTML = `<div class="pm-wait" role="status">${icon("scan",22)}${wait}</div>`;
    try {
      if (window.VibeMapLayout && (!layouts || layouts.path !== path || layouts.remoteSession !== remote)) {
        const next = await window.VibeMapLayout.open(path,remote,() => {
          if (next === layouts && active) showLayoutStatus();
        });
        if (!valid()) return;
        layouts = next;
        repo = layouts.scope === "repo";
        restoreLayout = true;
      }
      const scope = scopeKey();
      const canCheck = !remote && window.VibeMapRules && window.VibeMapRulesView;
      const epoch = ruleEpoch;
      const [data, review, report, record] = await Promise.all([
        read("/api/workspace/project-map" + (repo ? "?scope=repo" : "")),
        read("/api/review/proposals").catch(() => null),
        !needImpact && !comparing ? null : remote ? {status:"remote"} :
          read("/api/workspace/project-map/git?scope=" + scope + (comparing ? "&architecture=1" : ""))
            .catch(() => ({status:"error"})),
        canCheck ? window.VibeMapRules.load(path).catch(()=>null) : null,
      ]);
      if (!valid()) return;
      if (data.workspace_path !== path) throw new Error("workspace switched");
      if (!data.can_include_app) repo = false;
      const key = JSON.stringify([path,repo,remote]);
      if (key !== canvasKey) {
        linkFilter = "all";
        gitView = {};
        heatMode = "module";
      }
      canvasKey = key;
      model = indexProject(data, review?.proposals);
      if (canCheck) syncRules(path,record,epoch);
      else {
        rules = null;
        if (level==="rules") level = "module";
      }
      chooseDefault();
      if (report) {
        // Git can omit ignored files, but every changed path must agree with
        // the current project and scan scope. Deleted paths only exist in HEAD.
        const stale = report.status === "ok" && (report.history || report.workspace_path !== path || scope !== scopeKey() ||
          !report.binding || !Array.isArray(report.files) ||
          report.files.some(f=>model.files.has(f.path) !== (f.status !== "removed")));
        const status = stale ? "stale" : report.status;
        if (comparing) {
          architecture = architectureFor(stale ? {status} : report);
          if (keepAlerts && architecture?.regressions) {
            if (target && (target.scope !== scope || target.binding !== report.binding ||
                           (target.ruleRevision && target.ruleRevision !== record?.revision))) {
              notice = t("范围、文件或规则已改变，预警已按最新快照重算。","Scope, files or rules changed. Alerts use the latest snapshot.");
            }
            if (!target?.rulesOnly) architecture.regressions.toggle();
          }
        }
        if (needImpact) {
          heat = {status};
          if (status === "ok") {
            try {
              heat = {status:"ok", report, ...window.VibeMapHeat.index(report, model)};
              if (!model.files.size) heatMode = "all";
            } catch (_) { heat = {status:"error"}; }
          }
        }
      }
      if (level === "health") {
        try {
          health = window.VibeMapHealthView.create(model, heat, {t,esc,icon,modName}, priorHealth);
        } catch (error) { console.warn("Architecture health unavailable",error); }
      }
      if (restoreLayout && level === "module") restoreContext();
      restoreLayout = false;
      if (trace) {
        if (model.modules.has(trace.from) && (!trace.to || model.modules.has(trace.to))) updateTrace();
        else trace = null;
      }
      if (resume && level === "architecture") return openTimeline(resume);
      render();
    } catch (_) {
      if (!valid()) return;
      model = null;
      root.innerHTML = `<div class="pm-wait" role="alert">${t("无法读取当前项目。","Unable to read this project.")}
        <button class="pm-btn" data-action="refresh">${t("重试","Retry")}</button></div>`;
    } finally {
      if (ticket === generation) {
        loading = false;
        root.setAttribute("aria-busy", "false");
      }
    }
  }

  function badge(file) {
    return file.proposals.length ? `<span class="pm-badge">${t("提案","Review")} ${file.proposals.length}</span>` : "";
  }

  function row(action, id, name, detail, glyph, extra = "", selected = false) {
    return `<button type="button" data-${action}="${esc(id)}" class="pm-row" ${selected ? 'aria-current="true"' : ""}
        title="${esc(name)} · ${esc(detail)}">
      ${icon(glyph,15)}<span class="pm-copy"><bdi>${esc(name)}</bdi><small dir="auto">${esc(detail)}</small></span>
      ${extra}${icon("chevron-right",12)}</button>`;
  }
  function fileRow(file, selected = false) {
    const tag = file.fns.length ? `<span class="pm-count">ƒ ${file.fns.length}</span>` : "";
    return row("file",file.path,file.name,file.path,"file-code",badge(file) + tag,selected);
  }
  function functionRow(fn, full = false) {
    const file = model.files.get(fn.path);
    return row("function",fn.id,fn.name,`${full ? fn.path : file.name} · L${fn.line}`,"braces","",level==="function" && fn.id===fnId);
  }
  function moduleRow(m) {
    const n = m.members.length;
    const group = activeHeat()?.byModule.get(m.id);
    const detail = [t(`${n} 个文件 · ${m.functions} 个函数`,`${n} files · ${m.functions} functions`)];
    if (group?.changed) detail.push(t(`改动 ${group.changed}`,`${group.changed} changed`));
    if (group?.affected) detail.push(t(`调用方 ${group.affected}`,`${group.affected} callers`));
    if (group?.risk) detail.push(t(`需核对 ${group.risk}`,`${group.risk} to check`));
    return row("module",m.id,modName(m),detail.join(" · "),
      "package",m.proposals ? `<span class="pm-badge">${m.proposals}</span>` : "",m.id===moduleId);
  }
  function proposalRow(p) {
    const attention = p.queue?.bucket === "attention" || p.policy_outcome === "BLOCKED";
    const status = p.can_apply ? t("可应用","Ready") : attention ? t("需处理","Attention") : t("待审查","For review");
    const source = p.source_label?.[english() ? "en" : "zh"] || p.source_kind || "";
    const label = p.title || basename(p.target_path);
    const review = row("proposal",p.proposal_id,label,`${source} · r${p.current_revision} · ${p.target_path}`,
      "git-compare",`<span class="pm-badge">${status}</span>`);
    if (p.content_kind !== "python_source" || !p.binding_digest) return review;
    return `<div class="pm-change-row">${review}
      <button type="button" class="pm-btn" data-diff="${esc(p.proposal_id)}"
        aria-label="${t("架构对比","Compare structure")} · ${esc(label)}" aria-pressed="${comparison?.proposal === p}">
        ${icon("git-branch")}${t("架构对比","Compare structure")}</button></div>`;
  }
  function panel(title, html, count) {
    return `<section class="pm-panel"><h3>${esc(title)} ${count != null ? `<span>${count}</span>` : ""}</h3><div class="pm-list">${html}</div></section>`;
  }

  function moduleDiagram() {
    if (level === "architecture") return architecture?.diagram?.(root.clientWidth || 780) || "";
    const nodes = model.nodes.map(n => n.id === "__root__" ? {...n,label:modName(n)} : n);
    return window.VibeModuleGraph.render({nodes,edges:model.edges,selected:moduleId,en:english(),
      width:root.clientWidth || 780,trace,interactive:true,linkFilter:visibleFilter(),heat:activeHeat(),
      ruleLinks:rules?.links,focusEdge:inspected?.pinned && inspected.edge});
  }

  function bindCanvas() {
    const overview = root.querySelector(".pm-overview");
    if (!overview) return;
    if (level === "architecture") {
      // Use a temporary viewport. Historical modules must never reach the
      // live layout store, even when a deleted module was the last one.
      const view = architecture;
      const control = window.VibeMapCanvas?.bind(overview,{
        en:english(), key:JSON.stringify([canvasKey,"compare",view.report.binding]),
        onEdge(from,to) {
          if (!control || control !== canvas || view !== architecture || !active ||
              loading || level !== "architecture" || !overview.isConnected) return;
          selectArchitecture("link",view.link(from,to),true);
        },
      });
      canvas = control;
      if (view.edge) control?.selectEdge(view.edge.from,view.edge.to);
      return;
    }
    const store = layouts, key = scopeKey();
    const control = window.VibeMapCanvas?.bind(overview,{
      en:english(),key:canvasKey,
      linkFilter:trace || !model.edges.length ? null : linkFilter,
      moduleLabel:modName(model.modules.get(moduleId)),
      layout:store?.get(key),
      onEdge(from,to) {
        if (!control || control !== canvas || !active || loading || level !== "module" || !overview.isConnected) return;
        const edge = model.edges.find(e=>e.from === from && e.to === to);
        if (!edge) return;
        if (inspected?.edge === edge) return closeEdge();
        inspected = {edge, query:"", scroll:0};
        showEdge(true);
      },
      onSave:store ? (state,continuous) => {
        if (store !== layouts || !active || key !== scopeKey() || !overview.isConnected) return;
        if (state) {
          if (!model.data.truncated) state.nodes = state.nodes.filter(n => model.modules.has(n.id));
          state.selected = moduleId;
          if (trace) state.trace = {from:trace.from,to:trace.to,refs:trace.refs};
        }
        store.save(key,state,continuous);
      } : undefined,
    });
    canvas = control;
    if (inspected) showEdge(false);
    showLayoutStatus();
  }

  function restoreContext() {
    const saved = layouts?.get(scopeKey());
    if (!saved) return;
    const chosen = model.modules.get(saved.selected);
    if (chosen) chooseFile(chosen.members[0]);
    const route = saved.trace;
    if (route && model.modules.has(route.from) && (!route.to || model.modules.has(route.to))) {
      trace = {...route};
      updateTrace();
    } else trace = null;
  }

  function showLayoutStatus() {
    const slot = root.querySelector(".mc-layout");
    if (!layouts || !slot) return;
    const key = scopeKey(), status = layouts.status(key);
    const label = {
      auto:t("布局自动保存","Autosave on"), saving:t("正在保存布局…","Saving layout…"),
      restored:t("已恢复布局","Layout restored"), saved:t("布局已保存","Layout saved"),
      reset:t("已复位","Layout reset"), failed:t("布局未保存","Layout not saved"),
      offline:t("布局仅本次有效","Session only"),
    }[status];
    const failed = status === "failed" || status === "offline";
    const action = failed ? "retry-layout" : layouts.canUndo(key) ? "undo-layout" : "";
    const actionLabel = failed ? t("重试","Retry") : t("撤销复位","Undo reset");
    slot.dataset.state = status;
    slot.title = t("模块位置、缩放和平移保存在本机，按项目和显示范围分别记忆。","Positions, zoom and pan are stored on this device for each project and scope.");
    slot.innerHTML = `<span>${label}</span>${action ? `<button type="button" data-action="${action}">${actionLabel}</button>` : ""}`;
  }

  function updateTrace() {
    trace.path = window.VibeModuleGraph.findPath(model.edges,trace.from,trace.to,trace.refs);
  }

  function traceControls() {
    if (!trace) return "";
    const {from,to,refs,path} = trace;
    const name = id => esc(modName(model.modules.get(id)));
    const modules = [...model.modules.values()].sort((a,b) => modName(a).localeCompare(modName(b)));
    const selector = (key,label) => `<label>${label}<select data-route="${key}" aria-label="${label}">
      ${key === "to" ? `<option value="">${t("选择模块","Choose module")}</option>` : ""}
      ${modules.map(m => `<option value="${esc(m.id)}" ${m.id === trace[key] ? "selected" : ""}
         ${key === "to" && m.id === from ? "disabled" : ""}>${name(m.id)}</option>`).join("")}
      </select></label>`;
    const swap = t("对调方向","Reverse direction");
    const stop = t("退出追踪","Exit trace");
    let message = t("点图中的模块选择终点，也可以从列表里选择。","Pick a destination on the graph or from the list.");
    let steps = "";
    if (path.length) {
      const ids = [from,...path.map(e => e.to)];
      const count = path.length;
      const nonCode = path.some(e => e.kind !== "import");
      message = nonCode ? t("含非代码引用","Includes references") : t("导入路径","Import path");
      message += t(` · ${count} 步`,` · ${count} step${count>1 ? "s" : ""}`);
      steps = ids.map((id,i) => `${i ? icon("arrow-right",12) : ""}
        <button type="button" data-step="${esc(id)}" class="pm-chip" aria-current="${id === moduleId}">
        ${i+1} · ${name(id)}</button>`).join("");
    } else if (to) {
      message = window.VibeModuleGraph.findPath(model.edges,to,from,refs).length
        ? t("只找到反向路径。可对调起点和终点。","Only a reverse path was found. Try swapping endpoints.")
        : !refs && window.VibeModuleGraph.findPath(model.edges,from,to,true).length
          ? t("未找到导入路径。勾选「含其他引用」可查看关联。","No import path. Include other references to see a connection.")
          : t("当前索引中未找到这两个模块间的有向路径。","No directed path found in this index.");
    }
    return `<section class="pm-trace">
      <div class="pm-route-form">
        ${selector("from",t("起点","From"))}
        <button class="pm-btn" type="button" data-action="swap" title="${swap}" aria-label="${swap}" ${to ? "" : "disabled"}>⇄</button>
        ${selector("to",t("终点","To"))}
        <label><input type="checkbox" data-route="refs" ${refs ? "checked" : ""}>${t("含其他引用","Include references")}</label>
        <button type="button" class="pm-btn" data-action="trace" aria-label="${stop}" title="${stop}">${icon("x") || "×"}</button>
      </div>
      <div class="pm-route-line" role="status"><span>${message}</span>${steps}</div>
    </section>`;
  }

  function traceLinks() {
    if (!trace?.path.length) return "";
    return `<details class="pm-links">
      <summary>${t("路径上的文件","Files along the path")} <span>${trace.path.length} ${t("步","steps")}</span></summary>
      <div class="pm-list">${trace.path.map((edge,i) => `<h4>${i+1} · ${esc(modName(model.modules.get(edge.from)))} → ${esc(modName(model.modules.get(edge.to)))}</h4>
        ${edge.pairs.filter(pair=>trace.refs || pair.kind==="import").map(pair => linkRow(pair.from,pair.to,pair.kind)).join("")}`).join("")}</div>
    </details>`;
  }

  function linkRow(from,to,kind) {
    const endpoint = id => `<button class="pm-end" type="button" data-file="${esc(id)}" title="${esc(id)}"><bdi dir="ltr">${esc(id)}</bdi></button>`;
    return `<div class="pm-pair">${endpoint(from)}<span>${kindLabel(kind)} ${icon("arrow-right",13)}</span>${endpoint(to)}</div>`;
  }

  function edgeRows() {
    const {edge,query,importsOnly} = inspected;
    const pairs = importsOnly ? edge.pairs.filter(p=>p.kind==="import") : edge.pairs;
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = terms.length ? pairs.filter(pair => {
      const paths = (pair.from+" "+pair.to).toLowerCase();
      return terms.every(term=>paths.includes(term));
    }) : pairs;
    const n = matches.length;
    const count = importsOnly ? t(`导入 ${n} · 全部关系 ${edge.count}`,`Imports ${n} · All links ${edge.count}`)
      : terms.length ? t(`${n} / ${edge.count} 条文件关系`, `${n} / ${edge.count} file links`)
      : t(`${n} 条文件关系`, `${n} file link${n===1 ? "" : "s"}`);
    const rows = matches.map(p=>linkRow(p.from,p.to,p.kind)).join("") ||
      blank(t("没有匹配的文件路径", "No matching file paths"));
    return {count,rows};
  }

  function closeEdge(restoreFocus = true) {
    const wire = restoreFocus && root.querySelector('.mg-edge[aria-pressed="true"]');
    inspected = null;
    canvas?.selectEdge();
    const slot = root.querySelector(".pm-edge-panel");
    if (slot) {
      slot.hidden = true;
      slot.innerHTML = "";
    }
    if (wire) wire.focus({preventScroll:true});
  }

  // Keep the existing SVG and viewport alive while inspecting a wire.
  function showEdge(reveal) {
    const slot = root.querySelector(".pm-edge-panel");
    const {edge,query,scroll,importsOnly} = inspected;
    if (!slot || !canvas?.selectEdge(edge.from,edge.to)) return closeEdge(false);
    const name = id => `<bdi>${esc(modName(model.modules.get(id)))}</bdi>`;
    const {count,rows} = edgeRows();
    const close = t("关闭连线详情","Close link details");
    const hint = t("筛选文件路径","Filter file paths");
    slot.innerHTML = `<div class="pm-edge-bar">
      <h3 id="pm-edge-title" tabindex="-1">${icon("link",15)}${name(edge.from)} → ${name(edge.to)}</h3>
      <span class="pm-edge-count" role="status">${count}</span>
      ${edge.kind==="import" && edge.pairs.some(p=>p.kind!=="import") ? `<button type="button" class="pm-btn" data-action="imports-only"
        aria-pressed="${!!importsOnly}">${t("仅看导入","Imports only")}</button>` : ""}
      ${rules && edge.kind==="import" ? `<button type="button" data-action="edge-rule" class="pm-btn">
        ${icon("shield",13)}${inspected.pinned ? t("返回依赖规则","Back to rules") :
          rules.links.has(JSON.stringify([edge.from,edge.to])) ? t("查看规则","Inspect rule") : t("设置依赖规则","Set import rule")}</button>` : ""}
      ${edge.count>1 ? `<label class="pm-edge-search">${icon("search",13)}
        <input type="search" value="${esc(query)}" autocomplete="off" aria-label="${hint}" placeholder="${hint}"></label>` : ""}
      <button type="button" data-action="close-edge" class="pm-btn" aria-label="${close}" title="${close} (Esc)">${icon("x",15) || "×"}</button>
      </div><div class="pm-list pm-edge-items">${rows}</div>`;
    slot.hidden = false;
    const list = slot.querySelector?.(".pm-edge-items");
    if (list) list.scrollTop = scroll;
    if (reveal) {
      slot.querySelector?.("h3")?.focus({preventScroll:true});
      slot.scrollIntoView?.({block:"nearest"});
    }
  }

  function filterEdge(value) {
    if (!inspected) return;
    inspected.query = value;
    inspected.scroll = 0;
    const slot = root.querySelector(".pm-edge-panel");
    const {count,rows} = edgeRows();
    const list = slot.querySelector(".pm-edge-items");
    list.innerHTML = rows;
    list.scrollTop = 0;
    slot.querySelector(".pm-edge-count").textContent = count;
  }

  function moduleLinks(m) {
    const filter = visibleFilter();
    const links = [];
    for (const member of m.members) {
      for (const [id,kind] of member.incoming) {
        if (filter !== "out" && model.files.get(id).module_id !== m.id) links.push([id, member.id, kind]);
      }
      for (const [id,kind] of member.outgoing) {
        if (filter !== "in" && model.files.get(id).module_id !== m.id) links.push([member.id, id, kind]);
      }
    }
    if (!links.length) return "";
    links.sort((a,b) => Number(b[2]==="import") - Number(a[2]==="import"));
    const title = filter === "in" ? t("指向此模块的文件关系","Incoming file links")
      : filter === "out" ? t("从此模块发出的文件关系","Outgoing file links")
      : t("跨模块关系","Cross-module links");
    return `<details class="pm-links">
      <summary>${esc(modName(m))} · ${title} <span>${links.length}</span></summary>
      <div class="pm-list">${links.map(link => linkRow(...link)).join("")}
      </div>
    </details>`;
  }

  function heatView() {
    if (!heatEnabled || !heat) return {legend:"", panel:""};
    const selected = model.modules.get(moduleId);
    // A running dev shell can briefly have an older copy of the optional renderer.
    // Leave the map usable, without unexplained colors or stale drill-downs.
    try {
      if (window.VibeMapHeat?.view) {
        return window.VibeMapHeat.view(heat,selected && modName(selected),moduleId,heatMode,{t,esc,icon});
      }
    } catch (error) {
      console.warn("Heatmap unavailable",error);
    }
    heat = {status:"unavailable"};
    return {legend:blank(t("变更热力图未加载，请重新加载工作区。","Heatmap unavailable. Reload the workspace.")),panel:""};
  }

  function overview() {
    const m = model.modules.get(moduleId);
    const {legend, panel:heatPanel} = heatView();
    if (!m) return legend + heatPanel + blank(t("项目里没有可识别的文件。","No supported files in this project."));
    const entries = [...model.modules.values()].sort((a,b) => b.proposals-a.proposals || b.members.length-a.members.length);
    const warning = rules?.violations ? `<button type="button" class="pm-btn mr-warning mr-open" data-level="rules">
        ${icon("shield-alert",15)}${t(`已识别 ${rules.violations} 条违规导入 · 查看依赖规则`,rules.violations===1?"1 violating import · Review rules":`${rules.violations} violating imports · Review rules`)}
        ${icon("chevron-right",12)}</button>` : "";
    return `${traceControls()}${legend}${warning}<div class="pm-overview">${moduleDiagram()}</div>
      <section class="pm-edge-panel" aria-labelledby="pm-edge-title" hidden></section>
      ${heatPanel}${traceLinks()}${moduleLinks(m)}
      <div class="pm-columns">
        ${panel(t("全部模块","All modules"),entries.map(moduleRow).join(""),entries.length)}
        ${panel(modName(m),m.members.map(f => fileRow(f)).join(""),m.members.length)}
      </div>`;
  }

  function sourceAction(label) {
    return `<button class="pm-btn pm-primary" type="button" data-action="source">${icon("source")}${label}</button>`;
  }

  function relations(focus, index, isFn) {
    function branch(incoming) {
      const edges = [...(incoming ? focus.incoming : focus.outgoing)];
      const heading = isFn
        ? incoming ? t("调用它的函数","Called by") : t("它调用的函数","Calls")
        : incoming ? t("引用此文件","Referenced by") : t("此文件引用","References");
      const items = edges.map(([id,kind]) => {
        const peer = index.get(id);
        const detail = isFn ? `${basename(peer.path)} · L${peer.line}` : `${kindLabel(kind)} · ${peer.path.split("/").slice(0,-1).join("/") || t("根目录","Root")}`;
        return `<button class="pm-neighbor" type="button" data-${isFn ? "function" : "file"}="${esc(id)}" title="${esc(peer.path)} · ${esc(peer.name)}">
          <bdi>${esc(peer.name)}</bdi><small>${esc(detail)}</small></button>`;
      }).join("");
      return `<div class="pm-branch"><h4>${heading} · ${edges.length}</h4><div class="pm-branch-list">
        ${items || blank(t("未识别到关联","None detected"))}</div></div>`;
    }
    const file = current();
    const arrow = show => `<div class="pm-arrow">${show ? icon("arrow-right",18) : ""}</div>`;
    return `<section class="pm-relations">
        ${branch(true)}${arrow(focus.incoming.size)}
        <div class="pm-center">
          <span>${isFn ? "Python · L"+focus.line : esc(file.language)+" · "+t(`${file.lines} 行`,`${file.lines} lines`)}</span>
          <bdi>${esc(focus.name)}</bdi>
          <small>${esc(isFn ? file.name : modName(model.modules.get(moduleId)))}</small>
          ${sourceAction(isFn ? t("定位定义","Go to definition") : t("打开源码","Open source"))}
        </div>
        ${arrow(focus.outgoing.size)}${branch(false)}
      </section>`;
  }

  function impact(focus, index, isFn) {
    const [direct, indirect] = upstream(index, focus);
    const rows = (items, label) => items.length ? `<div class="pm-impact-group">
      <div>${label} · ${items.length}</div>
      ${items.map(n => `<button type="button" class="pm-chip" data-${isFn ? "function" : "file"}="${esc(n.id)}"
        title="${esc(n.path)}">${esc(n.name)}</button>`).join("")}</div>` : "";
    const msg = isFn ? t("按调用关系向上追踪两层。","Up to two caller levels.") :
      t("只追踪导入此文件的代码，文档链接和路径引用不计入。","Imports only. Documentation and path links are excluded.");
    return panel(t("可能受影响","Potential impact"),
      `<p class="pm-meta">${msg}</p>` + (rows(direct,t("直接","Direct")) + rows(indirect,t("间接","Indirect"))
        || blank(t("当前索引未发现上游代码","No upstream code detected in this index"))),direct.length+indirect.length);
  }

  function detail() {
    const isFn = level === "function", file = current();
    const focus = isFn ? currentFn() : file;
    const index = isFn ? model.functions : model.files;
    const m = model.modules.get(moduleId);
    const crumb = `<nav class="pm-crumbs">
      ${backEdge ? `<button type="button" data-action="back-edge">← ${t("返回连线","Back to link")}</button>` : ""}
      <button type="button" data-module="${esc(m.id)}">${icon("package")}${esc(modName(m))}</button>
      ${icon("chevron-right",12)}<button type="button" data-file="${esc(file.id)}">${esc(file.name)}</button>
      ${isFn ? icon("chevron-right",12)+`<bdi>${esc(focus.name)}</bdi>` : ""}
      </nav>`;
    const functions = file.fns.map(fn => functionRow(fn)).join("") || blank(
      /\.py$/i.test(file.path) ? t("未识别到可定位的函数","No indexed definitions") :
      t("函数调用视图目前支持 Python。","Call graphs currently support Python."));
    const reviews = file.proposals.length ? panel(t("此文件的提案","Proposals for this file"), file.proposals.map(proposalRow).join(""), file.proposals.length) : "";
    return crumb + relations(focus,index,isFn) + `<div class="pm-columns">
      ${panel(t("文件内函数","Functions in file"),functions,file.fns.length)}
      ${impact(focus,index,isFn)}</div>` + reviews +
      panel(modName(m),m.members.map(f => fileRow(f,f === file)).join(""),m.members.length);
  }

  function changes() {
    if (!model.open.length) {
      return `<section class="pm-panel pm-no-changes">
        ${icon("git-compare",22)}
        <strong>${t("暂无待审查的提案","No open proposals")}</strong>
        <p>${t("在「变更审查」中新建 Python 提案，就能在这里对比函数、导入和直接调用。","Create a Python proposal in Change Review to compare functions, imports and direct calls here.")}</p>
        <div class="pm-route-form">
          <button class="pm-btn" type="button" data-action="example">${icon("git-branch")}${t("查看架构对比示例","Preview example diff")}</button>
          <button class="pm-btn" type="button" data-action="review">${t("打开变更审查","Open Change Review")}${icon("arrow-right",13)}</button>
        </div>
      </section>`;
    }
    const affected = new Set(), touched = new Set();
    for (const p of model.open) {
      const file = model.files.get(p.target_path);
      if (!file) continue;
      touched.add(file);
      for (const layer of upstream(model.files,file)) for (const f of layer) affected.add(f);
    }
    for (const f of touched) affected.delete(f);
    const targets = [...touched].map(f => fileRow(f)).join("");
    const candidates = [...affected].map(f => fileRow(f)).join("");
    return `<div class="pm-explain">${icon("info")}<span>${t(
      "列出最近 80 份提案中尚未结束的改动。点提案审查源码，点「架构对比」预览 Python 结构变化。",
      "Open proposals among the latest 80. Review the source or compare Python structure before applying a proposal.")}</span></div>
      ${panel(t("未结束的提案","Open proposals"),model.open.map(proposalRow).join(""),model.open.length)}
      <div class="pm-columns">
        ${panel(t("提案涉及的文件","Proposal targets"),targets || blank(t("目标不在索引内","Targets outside this index")),touched.size)}
        ${panel(t("可能受影响的文件","Potentially affected files"),candidates || blank(t("未发现其他导入方","No other importers detected")),affected.size)}
      </div>`;
  }

  async function compareProposal(id, example = false) {
    const p = example ? {} : model.open.find(item => item.proposal_id === id);
    if (!example && (!p?.binding_digest || p.content_kind !== "python_source")) return;
    const ticket = generation, path = model.data.workspace_path;
    const request = {proposal:p, result:null, example};
    comparison = request;
    render();
    const stage = root.closest(".main-stage");
    if (stage) stage.scrollTop = 0;
    const url = example ? "/api/workspace/project-map/example" : "/api/workspace/project-map/diff?id=" + encodeURIComponent(id)
      + "&binding=" + encodeURIComponent(p.binding_digest) + (repo ? "&scope=repo" : "");
    try {
      const response = await fetch(url,{cache:"no-store"});
      if (!example && (response.status === 409 || response.status === 404)) request.result = {status:"stale"};
      else if (response.status === 422) request.result = {status:"unsupported"};
      else {
        if (!response.ok) throw new Error("comparison unavailable");
        const data = await response.json();
        if (!data.ok || !data.diff) throw new Error("invalid comparison");
        if (example && data.example === true) {
          p.target_path = data.target_path;
          request.result = data.diff;
        } else if (example || data.proposal_id !== id || data.workspace_path !== path ||
            data.binding_digest !== p.binding_digest || data.target_path !== p.target_path) {
          request.result = {status:"stale"};
        } else request.result = data.diff;
      }
    } catch (_) { request.result = {status:"error"}; }
    if (!active || ticket !== generation || comparison !== request || path !== pathNow()) return;
    // Update only this panel so a search or an editor focus change is not lost.
    const panel = root.querySelector(".pm-diff-slot");
    if (panel) panel.innerHTML = window.VibeMapDiff.render({...request,en:english()});
    else render();
  }

  function controls() {
    const labels = [
      ["module", t("模块","Modules"), model.modules.size],
      ["file", t("文件","Files"),model.files.size],
      ["function", t("Python 函数","Python functions"),model.functions.size],
      ["changes", t("提案","Proposals"),model.open.length],
    ];
    const tabs = labels.map(([name,label,n]) => `<button type="button" aria-pressed="${level===name}" data-level="${name}" ${n || name==="module" || (name==="changes" && model.reviewAvailable) ? "" : "disabled"}>
      ${label} <span>${name==="changes" && !model.reviewAvailable ? "–" : n}</span></button>`).join("") +
      `<button type="button" aria-pressed="${level==="git"}" data-level="git">${t("Git 改动","Git diff")}</button>
      <button type="button" aria-pressed="${level==="architecture"}" data-level="architecture">${t("架构对比","Compare architecture")}</button>
      <button type="button" aria-pressed="${level==="health"}" data-level="health">${t("架构健康","Health")}</button>
      ${rules ? `<button type="button" aria-pressed="${level==="rules"}" data-level="rules">
        ${t("依赖规则","Rules")} <span>${ruleCount()}</span></button>` : ""}`;
    const canShow = model.data.can_include_app;
    const scope = canShow ? `<button type="button" class="pm-btn" data-action="scope" aria-pressed="${repo}">
      ${icon("code")}${t("含应用源码","Include app source")}</button>` : "";
    const trendToggle = (level === "architecture" && architecture?.report) || (level === "health" && health?.report)
      ? `<button type="button" class="pm-btn" data-action="health-trend" aria-pressed="${trendMode && level==="architecture"}"
          title="${t("对比两端的循环、耦合和导入","Compare cycles, coupling and imports")}">
          ${icon("activity")}${trendMode && level==="architecture" ? t("返回架构图","Back to graph") : t("健康趋势","Health trends")}</button>` : "";
    const overlay = healthReturn ? `<button type="button" class="pm-btn" data-action="back-health">
        ← ${t("返回架构健康","Back to health")}</button>`
      : level === "module" ? `<button class="pm-btn" type="button" data-action="heat" aria-pressed="${heatEnabled}"
        title="${t("比较最近提交与已保存的文件","Compare HEAD with saved files")}">${icon("activity")}${t("变更热力图","Change heatmap")}</button>`
      : level === "architecture" && !sessionNow() ? `<button class="pm-btn" type="button" data-action="timeline"
        aria-pressed="${!!timeline}" title="${t("在工作区对比和两次 Git 提交之间切换","Switch between saved files and two Git commits")}">
        ${icon("clock")}${timeline ? t("返回工作区对比","Back to working tree") : t("演化时间轴","Timeline")}</button>`
      : level === "git" && archReturn ? `<button class="pm-btn" type="button" data-action="back-architecture">
        ← ${architecture?.regressions?.expanded ? t("返回回归预警","Back to alerts") : trendMode ? t("返回健康趋势","Back to health trends") : timeline ? t("返回时间轴","Back to timeline") : t("返回架构对比","Back to comparison")}</button>`
      : level === "git" && heatReturn ? `<button class="pm-btn" type="button" data-action="back-heat">
        ${icon("arrow-left")}${t("返回热力图","Back to heatmap")}</button>` : "";
    const placeholder = t("搜索模块、文件、Python 函数","Find module, file or Python function");
    return `<header class="pm-head">
      <h2>${icon("git-branch",18)}${t("项目架构","Project Map")}</h2>
      <span class="pm-scope" title="${esc(model.data.workspace_path)}">${esc(host().getState().workspaceProfile?.name)}</span>
      ${sessionNow() ? "" : `<button class="pm-btn" type="button" data-action="git-tools" aria-haspopup="dialog">
        ${icon("git-branch")}${t("Git 工具","Git tools")}</button>`}
      ${scope}${trendToggle}${overlay}
      <button class="pm-btn" type="button" data-action="refresh">${icon("refresh-cw")}${t("刷新","Refresh")}</button>
      </header>
      <div class="pm-controls">
        <div class="pm-switch">${tabs}</div>
        ${["git","architecture","health","rules"].includes(level) ? "" : `<label class="pm-search">${icon("search")}<input type="search" placeholder="${placeholder}" aria-label="${placeholder}" autocomplete="off" /></label>`}
      </div>`;
  }

  function search(value) {
    const query = value.toLowerCase().trim();
    const results = root.querySelector(".pm-results");
    root.querySelector(".pm-body").hidden = !!query;
    results.hidden = !query;
    if (!query) { results.innerHTML = ""; return; }
    const segments = query.split(/\s+/);
    const find = (items, key, name) => {
      const matches = [...items].filter(item => {
        const text = key(item).toLowerCase();
        return segments.every(part => text.includes(part));
      });
      matches.sort((a,b) => Number(!name(a).toLowerCase().startsWith(query))-Number(!name(b).toLowerCase().startsWith(query)));
      return matches;
    };
    const groups = [
      [t("函数","Functions"),find(model.functions.values(),f=>f.id,f=>f.name),f=>functionRow(f,true)],
      [t("文件","Files"),find(model.files.values(),f=>f.path,f=>f.name),f=>fileRow(f)],
      [t("模块","Modules"),find(model.modules.values(),m=>m.id+" "+modName(m),modName),moduleRow],
    ];
    results.innerHTML = groups.filter(([,items])=>items.length).map(([title,items,renderer]) =>
      panel(title,items.slice(0,60).map(renderer).join("") + (items.length>60 ?
        blank(t("仅列前 60 项，请缩小搜索范围。","First 60 matches. Refine your search.")) : ""),items.length)).join("")
        || blank(t("没有匹配项，试试文件名或函数名。","No matches. Try a file or function name."));
  }

  function render() {
    const data = model.data, warnings = [];
    const comparing = level === "architecture";
    if (!comparing && (data.truncated || data.python.truncated)) warnings.push(t(
      "部分文件未能解析或已达到扫描上限，关系可能不完整。",
      "Some files could not be analyzed or scan limits were reached. Results are partial."));
    if (!comparing && !model.reviewAvailable) warnings.push(t("提案列表读取失败。","Review queue unavailable."));
    if (!timeline && host().hasUnsavedDraft?.()) warnings.push(t("图中不含尚未保存的草稿。","Unsaved drafts are excluded."));
    if (notice) warnings.push(notice);
    const body = level==="git" ? '<div class="pm-git"></div>'
      : comparing ? renderArchitecture()
      : level==="rules" ? '<div class="mr-workbench"></div>'
      : level==="health" ? health?.render() || blank(t("架构健康未加载，请重新加载工作区。","Reload the workspace to load architecture health."))
      : level==="module" ? overview()
      : !model.files.size ? blank(t("项目里没有可识别的文件。","No supported files in this project."))
      : level==="changes" ? changes() : detail();
    const preview = comparison ? `<div class="pm-diff-slot" aria-live="polite">${window.VibeMapDiff.render({...comparison,en:english()})}</div>` : "";
    root.innerHTML = controls() + `<div class="pm-notice" role="status">${warnings.map(esc).join(" ")}</div>
      <div class="pm-results" hidden></div>
      <div class="pm-body">${preview}${body}</div>
      <div class="pm-foot">${icon("info",12)}${timeline ? t(
        "仅比较选定提交中的文件。时间轴按 Git 拓扑顺序排列，相邻提交可能来自不同分支。",
        "Committed files only. The timeline follows Git topology. Neighbors can come from different branches.") : comparing ? t(
        "仅比较当前范围内 Git 可见的已保存文件。模块内文件或关联依赖发生变化时，模块会标为「变化」。",
        "Only saved files visible to Git in this scope are compared. A module changes when its files or links change.") : t(
        `磁盘快照 · 已分析 ${data.python.scanned} 个 Python 文件。动态调用和未能确认的依赖可能不在图中。`,
        `On disk · ${data.python.scanned} Python files analyzed. Dynamic and ambiguous calls may be missing.`)}</div>`;
    if (level === "rules") {
      rules?.mount(root.querySelector(".mr-workbench"));
    } else if (level === "git") {
      const ticket = generation, path = data.workspace_path, remote = sessionNow();
      const slot = root.querySelector(".pm-git");
      const unavailable = () => {
        if (slot.isConnected) slot.innerHTML = blank(t("Git 视图加载失败，请重新加载工作区。","Git view unavailable. Reload the workspace."));
      };
      if (!window.VibeMapGit) return unavailable();
      window.VibeMapGit.mount(slot, {
        path, repo, en:english(), state:gitView, currentFile:host().getState().currentFile,
        snapshot:archReturn ? architecture?.report : healthReturn ? health.report : activeHeat()?.report,
        valid:() => active && ticket === generation && level === "git" && path === pathNow() && remote === sessionNow(),
      }).catch(unavailable);
    } else {
      bindCanvas();
      if (comparing) timeline?.restore(root);
    }
  }

  function architectureFor(report) {
    try {
      return window.VibeArchitectureView.create(report,
        {t,esc,icon,kindLabel,modName,preferred:moduleId,english,trendPrefs});
    } catch (error) {
      console.warn("Architecture comparison unavailable",error);
      return null;
    }
  }

  function openTimeline(previous) {
    if (sessionNow() || !window.VibeMapTimeline) {
      notice = t("时间轴未加载，请重新加载本机工作区。","Reload the local workspace to load the timeline.");
      render();
      return;
    }
    const path = model.data.workspace_path, scope = scopeKey(), ticket = generation;
    const valid = () => active && ticket === generation && timeline === view && level === "architecture" &&
      path === pathNow() && scopeKey() === scope && !sessionNow();
    const view = window.VibeMapTimeline.create({path,scope,read,valid,t,esc,icon,
      paint(report) {
        if (!valid()) return;
        // Historical paths may have disappeared or moved in the live tree.
        // Their only source of membership is the bound pair of commits.
        if (report !== undefined) {
          trend = null;
          architecture = report ? architectureFor(report) : null;
        }
        canvas = null;
        render();
      },
    });
    timeline = view;
    return view.load(previous);
  }

  function currentTrend() {
    if (trend) return trend;
    const {report} = architecture, scope = scopeKey(), ticket = generation;
    // Extra points are optional. They must never change the selected comparison.
    const valid = () => active && generation === ticket && architecture?.report === report &&
      pathNow() === report.workspace_path && scopeKey() === scope && !sessionNow();
    const series = timeline && window.VibeTrendSeries?.create({
      report,commits:timeline.selected().commits,scope,read,valid
    });
    trend = window.VibeMapHealthTrendView.create(report,{t,esc,icon,modName},trendPrefs,series,architecture.regressions?.compare);
    return trend;
  }

  function renderArchitecture() {
    try {
      const picker = timeline?.render() || "";
      if (trendMode && architecture?.report) currentTrend();
      if (architecture) return picker + (rules?.compare(architecture.report) || "") +
        architecture.render(root.clientWidth || 780,trendMode && trend);
      if (timeline?.waiting) return picker;
    } catch (error) { console.warn("Architecture comparison unavailable",error); }
    return blank(t("架构对比未加载，请重新加载工作区。","Comparison unavailable. Reload the workspace."));
  }

  function updateTrend(key,value) {
    if (!trend?.select(key,value)) return;
    const scroll = root.querySelector(".ma-index .pm-list")?.scrollTop || 0;
    render();
    const list = root.querySelector(".ma-index .pm-list");
    if (list && key === "row") list.scrollTop = scroll;
    const target = key === "tab" ? '[data-trendtab][aria-pressed="true"]' :
      key === "threshold" ? "[data-trendthreshold]" : key === "filter" ? '[data-trendfilter][aria-pressed="true"]' :
      '[data-trendrow][aria-current="true"]';
    root.querySelector(target)?.focus({preventScroll:true});
    if (key === "row" && root.clientWidth <= 810) root.querySelector(".ma-detail")?.scrollIntoView({block:"nearest"});
  }

  async function loadTrendSeries() {
    const view = trend;
    if (!view?.series || view.series.loading) return;
    const paint = () => {
      if (level !== "architecture" || !trendMode || view !== trend || !active) return;
      const chart = root.querySelector(".ht-series");
      if (chart) chart.innerHTML = view.chart();
    };
    const pending = view.series.load();
    paint();
    try { await pending; } finally { paint(); }
  }

  function selectArchitecture(key,value,reveal = false) {
    const stage = root.closest(".main-stage"), top = stage?.scrollTop || 0;
    const scroll = root.querySelector(".ma-index .pm-list")?.scrollTop || 0;
    architecture.select(key,value);
    render();
    const list = root.querySelector(".ma-index .pm-list");
    if (list && key !== "tab" && key !== "only") list.scrollTop = scroll;
    if (stage) stage.scrollTop = top;
    const target = reveal ? ".ma-detail h3" : key === "only" ? '[data-action="only-changes"]'
      : key === "tab" ? '.ma-tabs [aria-pressed="true"]' : '.ma-index [aria-current="true"]';
    const focus = root.querySelector(target);
    focus?.focus({preventScroll:true});
    if (reveal) focus?.scrollIntoView?.({block:"nearest"});
  }

  function selectHealth(key,value) {
    const list = ".ph-index .pm-list";
    const offset = root.querySelector(list)?.scrollTop || 0;
    if (!health.select(key,value)) return;
    render();
    const next = root.querySelector(list);
    if (next && key === "row") next.scrollTop = offset;
    const target = key === "tab" ? '.ph-tabs [aria-pressed="true"]' :
      key === "threshold" ? "[data-threshold]" : '.ph-index [aria-current="true"]';
    root.querySelector(target)?.focus({preventScroll:true});
    if (key === "row" && root.clientWidth <= 710) {
      root.querySelector(".ph-detail")?.scrollIntoView({block:"nearest"});
    }
  }

  function openHealthDetail(d) {
    const stage = root.closest(".main-stage");
    const key = d.healthfile ? "healthfile" : d.healthmodule ? "healthmodule" : "healthdiff";
    const value = d[key];
    if (d.healthdiff) {
      if (!health.report?.files.some(f=>f.path === value)) return;
      gitView = {path:value, query:"", filter:"all"};
      level = "git";
    } else {
      const file = d.healthfile ? model.files.get(value) : model.modules.get(value)?.members[0];
      if (!file) return;
      chooseFile(file);
      heatMode = "module";
      level = d.healthfile ? "file" : "module";
    }
    const scrolls = [".ph-index .pm-list",".ph-detail .pm-list"].map(q=>[q,root.querySelector(q)?.scrollTop || 0]);
    healthReturn = {key,value,scrolls,top:stage?.scrollTop || 0};
    canvas = trace = inspected = null;
    render();
    if (stage) stage.scrollTop = 0;
    root.querySelector('[data-action="back-health"]')?.focus({preventScroll:true});
  }

  function goTo(key, value, fromLink = false) {
    notice = "";
    comparison = null;
    heatReturn = null;
    health = healthReturn = null;
    trend = null;
    trendMode = false;
    timeline = architecture = archReturn = null;
    const stage = root.closest(".main-stage");
    if (fromLink && inspected) {
      inspected.scroll = root.querySelector(".pm-edge-panel")?.querySelector?.(".pm-edge-items")?.scrollTop || 0;
      backEdge = {inspected,fileId,fnId,trace,top:stage?.scrollTop || 0};
    }
    if (key === "module") {
      const m = model.modules.get(value);
      if (!m) return;
      if (trace && level === "module") {
        trace.to = value === trace.from ? "" : value;
        updateTrace();
      }
      chooseFile(m.members[0]);
      heatMode = "module";
      level = "module";
    } else if (key === "file") {
      if (!model.files.has(value)) return;
      chooseFile(model.files.get(value));
      level = "file";
    } else if (key === "function") {
      const fn = model.functions.get(value);
      if (!fn) return;
      chooseFile(model.files.get(fn.path),fn);
      level = "function";
    } else if (key === "level") {
      if (value === "function" && !currentFn()) {
        const sibling = model.modules.get(moduleId)?.members.find(f => f.fns.length);
        const file = sibling || [...model.files.values()].find(f => f.fns.length);
        if (!file) return;
        chooseFile(file);
      }
      level = value;
    }
    if (level !== "module") trace = null;
    if (level !== "file" && level !== "function") backEdge = null;
    inspected = null;
    const saved = key === "module" && root.querySelector(".pm-overview") ? root.querySelector(".pm-columns .pm-list")?.scrollTop : 0;
    render();
    if (stage) stage.scrollTop = 0;
    if (saved) root.querySelector(".pm-columns .pm-list").scrollTop = saved;
    root.querySelector('.pm-switch [aria-pressed="true"]')?.focus({preventScroll:true});
  }

  async function clicked(event) {
    const btn = event.target.closest("button");
    if (!btn || btn.disabled) return;
    const d = btn.dataset;
    if (d.action === "git-tools") return window.VibeGitWorkbench.open();
    if (d.action === "refresh") return refresh();
    if (!model || loading) return;
    if (d.action==="imports-only" && inspected) {
      inspected.importsOnly = !inspected.importsOnly;
      inspected.scroll = 0;
      showEdge(false);
      root.querySelector('[data-action="imports-only"]')?.focus({preventScroll:true});
      return;
    }
    if (rules && d.action==="edge-rule" && inspected) {
      if (!inspected.pinned) rules.choose(inspected.edge.from,inspected.edge.to);
      return goTo("level","rules");
    }
    if (level==="rules" && rules && d.rule==="locate") {
      const edge = model.edges.find(e=>JSON.stringify([e.from,e.to])===d.id);
      if (!edge) return;
      chooseFile(model.modules.get(edge.from).members[0]);
      trace = null;
      inspected = {edge,query:"",scroll:0,pinned:true,importsOnly:edge.pairs.some(p=>p.kind!=="import")};
      level = "module";
      render();
      if (inspected) showEdge(true);
      return;
    }
    if (d.action === "health-trend" && level === "health" && health?.report) {
      trendPrefs.threshold = health.preferences().threshold;
      level = "architecture";
      trendMode = true;
      return refresh();
    }
    const alerts = level === "architecture" && architecture?.regressions;
    if (alerts && d.action === "regressions") {
      alerts.toggle();
      canvas = null;
      render();
      root.querySelector('[data-action="regressions"]')?.focus({preventScroll:true});
      return;
    }
    if (alerts?.expanded && d.regression != null) {
      const top = root.querySelector(".ma-index .pm-list")?.scrollTop || 0;
      alerts.select(+d.regression);
      render();
      const list = root.querySelector(".ma-index .pm-list");
      if (list) list.scrollTop = top;
      root.querySelector('[data-regression][aria-current="true"]')?.focus({preventScroll:true});
      if (root.clientWidth <= 810) root.querySelector(".ma-detail")?.scrollIntoView({block:"nearest"});
      return;
    }
    if (alerts?.expanded && alerts.current && d.action === "regression-trend") {
      const {kind,index} = alerts.current;
      alerts.toggle();
      trendMode = true;
      currentTrend().select("tab",kind);
      updateTrend("row",index);
      root.querySelector('[data-trendrow][aria-current="true"]')?.scrollIntoView({block:"nearest"});
      return;
    }
    if (d.action === "health-trend" && level === "architecture" && architecture?.report) {
      if (alerts?.expanded) alerts.toggle();
      trendMode = !trendMode;
      canvas = null;
      render();
      root.querySelector('[data-action="health-trend"]')?.focus({preventScroll:true});
      return;
    }
    if (level === "architecture" && trendMode && trend) {
      if (d.trendtab) return updateTrend("tab",d.trendtab);
      if (d.trendrow != null) return updateTrend("row",d.trendrow);
      if (d.trendfilter) return updateTrend("filter",d.trendfilter);
      if (d.action === "load-trend") return loadTrendSeries();
    }
    if (level === "architecture" && d.action === "timeline") {
      if (!timeline) return openTimeline();
      timeline = null;
      return refresh();
    }
    if (timeline && level === "architecture") {
      if (d.commit) return timeline.jump(d.commit);
      if (d.action === "older") return timeline.step(1);
      if (d.action === "newer") return timeline.step(-1);
      if (d.action === "more-history") return timeline.loadMore();
      if (d.action === "swap-revisions") return timeline.swap();
    }
    if (d.action === "back-architecture" && archReturn) {
      const prev = archReturn;
      archReturn = null;
      level = "architecture";
      render();
      const stage = root.closest(".main-stage"), list = root.querySelector(".ma-index .pm-list");
      const detail = root.querySelector(".ma-detail .pm-list");
      if (stage) stage.scrollTop = prev.top;
      if (list) list.scrollTop = prev.list;
      if (detail) detail.scrollTop = prev.detail;
      root.querySelector(".ma-detail h3")?.focus({preventScroll:true});
      return;
    }
    if (d.level === "architecture" || d.level === "health") {
      if (level === d.level) return;
      level = d.level;
      trendMode = false;
      timeline = trace = null;
      const stage = root.closest(".main-stage");
      if (stage) stage.scrollTop = 0;
      await refresh();
      if (level === d.level) root.querySelector('.pm-switch [aria-pressed="true"]')?.focus({preventScroll:true});
      return;
    }
    if (d.action === "back-health" && healthReturn) {
      const prev = healthReturn;
      healthReturn = null;
      canvas = trace = inspected = null;
      level = "health";
      render();
      const stage = root.closest(".main-stage");
      if (stage) stage.scrollTop = prev.top;
      for (const [key,offset] of prev.scrolls) {
        const list = root.querySelector(key);
        if (list) list.scrollTop = offset;
      }
      const focus = [...root.querySelectorAll(".ph-detail button")].find(b=>b.dataset[prev.key] === prev.value);
      focus?.focus({preventScroll:true});
      return;
    }
    if (level === "health" && health) {
      if (d.healthtab || d.finding != null) return selectHealth(d.healthtab ? "tab" : "row",d.healthtab || d.finding);
      if (d.healthfile || d.healthmodule || d.healthdiff) return openHealthDetail(d);
    }
    if (level === "architecture" && architecture?.select) {
      if (d.action === "only-changes") return selectArchitecture("only");
      if (d.archtab) return selectArchitecture("tab",d.archtab);
      if (d.archlink != null) return selectArchitecture("link",d.archlink);
      if (d.archnode != null) return selectArchitecture("module",d.archnode);
      if (d.module != null) return selectArchitecture("module",d.module,true);
      if (d.archfile != null && architecture.hasFile(d.archfile)) {
        const stage = root.closest(".main-stage");
        archReturn = {top:stage?.scrollTop || 0, list:root.querySelector(".ma-index .pm-list")?.scrollTop || 0,
          detail:root.querySelector(".ma-detail .pm-list")?.scrollTop || 0};
        gitView = {path:d.archfile,query:"",filter:"all"};
        level = "git";
        canvas = null;
        render();
        if (stage) stage.scrollTop = 0;
        root.querySelector('[data-action="back-architecture"]')?.focus({preventScroll:true});
        return;
      }
    }
    if (d.action === "heat" && level === "module") {
      heatEnabled = !heatEnabled;
      heatMode = "module";
      if (heatEnabled) await refresh();
      else { heat = null; render(); }
      root.querySelector('[data-action="heat"]')?.focus({preventScroll:true});
      return;
    }
    if (d.heat && activeHeat() && level === "module") {
      heatMode = d.heat;
      const panel = root.querySelector(".mh-panel");
      const next = heatView();
      if (panel && next.panel) panel.outerHTML = next.panel;
      else render();
      root.querySelector('.mh-panel [aria-pressed="true"]')?.focus({preventScroll:true});
      return;
    }
    if (d.hotfile && level === "module" && activeHeat()?.report.files.some(f => f.path === d.hotfile)) {
      const stage = root.closest(".main-stage");
      heatReturn = {trace, inspected, top:stage?.scrollTop || 0, scroll:root.querySelector(".mh-list")?.scrollTop || 0};
      gitView = {path:d.hotfile, query:"", filter:"all"};
      level = "git";
      canvas = trace = inspected = null;
      render();
      if (stage) stage.scrollTop = 0;
      root.querySelector('[data-action="back-heat"]')?.focus({preventScroll:true});
      return;
    }
    if (d.action === "back-heat" && heatReturn) {
      const prev = heatReturn;
      heatReturn = null;
      trace = prev.trace;
      inspected = prev.inspected;
      level = "module";
      render();
      const stage = root.closest(".main-stage"), list = root.querySelector(".mh-list");
      if (stage) stage.scrollTop = prev.top;
      if (list) list.scrollTop = prev.scroll;
      root.querySelector('.mh-panel [aria-pressed="true"]')?.focus({preventScroll:true});
      return;
    }
    if (d.action === "close-edge") return closeEdge();
    if (d.action === "back-edge" && backEdge) {
      const prev = backEdge;
      backEdge = null;
      level = "module";
      notice = "";
      chooseFile(model.files.get(prev.fileId),model.functions.get(prev.fnId));
      inspected = prev.inspected;
      trace = prev.trace;
      render();
      const stage = root.closest(".main-stage");
      if (stage) stage.scrollTop = prev.top;
      root.querySelector(".pm-edge-panel h3")?.focus({preventScroll:true});
      return;
    }
    if (d.action === "scope") {
      repo = !repo;
      layouts?.select(scopeKey());
      restoreLayout = true;
      trace = null;
      if (!["git","architecture","health","rules"].includes(level)) level = "module";
      fileId = fnId = null;
      return refresh();
    }
    if (d.action === "undo-layout" && layouts?.canUndo(scopeKey())) {
      layouts.undo(scopeKey());
      restoreContext();
      render();
      return;
    }
    if (d.action === "retry-layout" && layouts) {
      const store = layouts, ticket = generation;
      const ok = await store.retry(scopeKey());
      if (!ok || store !== layouts || ticket !== generation || !active) return;
      restoreLayout = true;
      repo = store.scope === "repo";
      return refresh();
    }
    if (d.action === "review") {
      document.querySelector('.mode-tab[data-mode="review"]')?.click();
      return;
    }
    if (d.action === "example") return compareProposal(null,true);
    if (d.action === "close-diff") {
      comparison = null;
      render();
      return;
    }
    if (d.diff != null) return compareProposal(d.diff);
    if (d.linkFilter != null) {
      if (trace || level !== "module" || !["all","direct","in","out"].includes(d.linkFilter)) return;
      if (linkFilter !== d.linkFilter) {
        const open = root.querySelector(".pm-links")?.open;
        linkFilter = d.linkFilter;
        render();
        const details = root.querySelector(".pm-links");
        if (open && details) details.open = true;
      }
      root.querySelector(`[data-link-filter="${linkFilter}"]`)?.focus({preventScroll:true});
      return;
    }
    if (d.action === "trace") {
      inspected = null;
      trace = trace ? null : {from:moduleId,to:"",refs:false,path:[]};
      render();
      root.querySelector(trace ? '[data-route="to"]' : ".mg-route-slot")?.focus({preventScroll:true});
      return;
    }
    if (d.action === "swap" && trace?.to) {
      inspected = null;
      [trace.from,trace.to] = [trace.to,trace.from];
      chooseFile(model.modules.get(trace.to).members[0]);
      updateTrace();
      render();
      root.querySelector('[data-action="swap"]')?.focus({preventScroll:true});
      return;
    }
    if (d.step != null && trace && model.modules.has(d.step)) {
      inspected = null;
      chooseFile(model.modules.get(d.step).members[0]);
      render();
      root.querySelector('.pm-route-line [aria-current="true"]')?.focus({preventScroll:true});
      return;
    }
    if (d.proposal != null) {
      const p = model.open.find(item => item.proposal_id === d.proposal);
      if (p?.binding_digest) await window.VibeReview.openProposal(p.proposal_id,p.target_path,p.binding_digest);
      else if (p) await window.VibeReview.openProposal(p.proposal_id,p.target_path);
      return;
    }
    if (d.action === "source") {
      const ticket = generation, file = current(), selected = fnId, mode = level;
      const valid = () => active && ticket === generation && mode === level && fileId === file.path && selected === fnId;
      const status = await host().openMapSource(file.path, level === "function" ? currentFn().line : null,
        file.digest, model.data.workspace_path, valid);
      if (status !== "ok" && valid()) {
        notice = status === "draft" ? t("请先保存或处理编辑器中的草稿。","Save or resolve your editor draft first.")
          : t("未跳转。文件可能已变化，请刷新项目架构后重试。","Could not navigate. Refresh the map to check for file changes.");
        render();
      }
      return;
    }
    for (const key of ["module","file","function","level"]) {
      if (d[key] == null) continue;
      const graphButton = btn.closest(".pm-overview");
      goTo(key,d[key],key === "file" && !!btn.closest(".pm-edge-panel"));
      if (graphButton) {
        const match = [...root.querySelectorAll(".pm-overview [data-module]")].find(el => el.dataset.module === d.module);
        match?.focus({preventScroll:true});
      }
      return;
    }
  }

  function showGit(pair = null) {
    if (sessionNow()) return;
    const running = active;
    timeline = trace = pendingFile = alertTarget = null;
    trendMode = heatEnabled = false;
    level = pair ? "architecture" : "git";
    gitView = {};
    if (!running) {
      activationPair = pair;
      document.querySelector('.mode-tab[data-mode="project"]')?.click();
      activationPair = null;
      return;
    }
    if (!active) return;
    const stage = root.closest(".main-stage");
    if (stage) stage.scrollTop = 0;
    return refresh(null, pair);
  }

  function focusFile(path) {
    if (loading || !model) pendingFile = path;
    else if (model.files.has(path)) goTo("file",path);
    else {
      notice = t("该文件未列入当前索引，请刷新或检查扫描范围。","This file is outside the current index. Refresh or check the scan scope.");
      render();
    }
  }
  async function comparisonOptions() {
    const threshold = trendPrefs.threshold ?? 4;
    if (layouts?.path === pathNow() && !layouts.remoteSession) return {scope:scopeKey(),threshold};
    const saved = await window.VibeMapLayout.open(pathNow(),"",()=>{});
    return {scope:saved.scope,threshold};
  }

  // A monitor jump always re-reads Git. Never reuse mutable Review or Lab state
  // for the map, or change the user's saved layout to match an older result.
  function initAlerts() {
    if (!window.VibeRegressionMonitor) return;
    const monitor = window.VibeRegressionMonitor.create({
      t,esc,icon,pathNow,sessionNow,
      threshold:()=>trendPrefs.threshold ?? 4,
      scope:async()=>(await comparisonOptions()).scope,
      open(target) {
        if (active || target.path !== pathNow() || sessionNow()) return;
        alertTarget = target;
        try { document.querySelector('.mode-tab[data-mode="project"]')?.click(); }
        finally { alertTarget = null; }
      },
    });
    window.addEventListener("vibedoc:mode-changed",e=>monitor.activate(e.detail.mode));
    window.addEventListener("vibedoc:review-refresh",monitor.refresh);
    window.addEventListener("vibedoc:disk-changed",e=>{
      const observesImports = ()=>level==="architecture" || level==="rules" || (level==="module" && rules?.count);
      if (!active || !observesImports() || timeline || sessionNow() || e.detail?.workspace !== pathNow()) return;
      clearTimeout(diskTimer);
      const ticket = generation;
      diskTimer = setTimeout(()=>{
        if (active && observesImports() && !timeline && ticket===generation && !sessionNow()) refresh();
      },350);
    });
  }

  function init() {
    root = document.getElementById("view-project");
    if (!root) return;
    initAlerts();
    root.addEventListener("click",clicked);
    root.addEventListener("scroll",e => {
      if (timeline && e.target.matches?.(".mt-rail")) timeline.remember(e.target.scrollLeft);
    },true);
    root.addEventListener("change",e => {
      if (level === "architecture" && architecture?.report && e.target.dataset?.trendthreshold != null) {
        currentTrend();
        return updateTrend("threshold",e.target.value);
      }
      if (level === "health" && health && e.target.dataset?.threshold != null) return selectHealth("threshold",e.target.value);
      const side = e.target.dataset?.revision;
      if (side && timeline && level === "architecture") return timeline.pick(side,e.target.value);
      const key = e.target.dataset?.route;
      if (!trace || !["from","to","refs"].includes(key)) return;
      inspected = null;
      if (key === "refs") trace.refs = e.target.checked;
      else {
        trace[key] = e.target.value;
        if (trace.from === trace.to) trace.to = "";
        chooseFile(model.modules.get(trace[key] || trace.from).members[0]);
      }
      updateTrace();
      render();
      root.querySelector(`[data-route="${key}"]`)?.focus({preventScroll:true});
    });
    root.addEventListener("input",e => {
      if (level === "architecture" && e.target.matches(".ma-search input")) {
        const result = architecture.filter(e.target.value);
        const list = root.querySelector(".ma-index .pm-list");
        list.innerHTML = result.html;
        list.scrollTop = 0;
        root.querySelector(".ma-tabs small").textContent = result.count;
      } else if (e.target.matches(".pm-search input")) search(e.target.value);
      else if (e.target.matches(".pm-edge-search input")) filterEdge(e.target.value);
    });
    root.addEventListener("keydown",e => {
      if (level === "architecture" && e.target.matches(".ma-search input")) {
        if (e.key === "Enter" && !e.isComposing) {
          e.preventDefault();
          root.querySelector(".ma-index .pm-list button")?.click();
        }
        return;
      }
      if (inspected && e.key === "Escape" && !e.isComposing && !e.target.matches(".pm-search input,select")) {
        e.preventDefault();
        if (e.target.matches(".pm-edge-search input") && e.target.value) {
          e.target.value = "";
          filterEdge("");
        } else closeEdge();
        return;
      }
      if (level === "module" && trace && e.key === "Escape" && !e.isComposing && !e.target.matches("input,select")) {
        trace = null;
        render();
        root.querySelector(".mg-route-slot")?.focus({preventScroll:true});
        return;
      }
      if (!e.target.matches(".pm-search input") || e.isComposing) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.target.value = "";
        search("");
      } else if (e.key === "Enter") {
        e.preventDefault();
        root.querySelector(".pm-results button")?.click();
      }
    });
    window.addEventListener("vibedoc:workspace-changed",() => {
      ++generation;
      layouts?.flush();
      layouts = null;
      if (rules?.path!==pathNow() || sessionNow()) rules = null;
      canvasKey = null;
      gitView = {};
      heatEnabled = false;
      heat = heatReturn = null;
      health = healthReturn = null;
      trend = null;
      trendMode = false;
      trendPrefs = {};
      timeline = architecture = archReturn = null;
      canvas = inspected = backEdge = null;
      restoreLayout = false;
      level = "module";
      trace = comparison = null;
      model = moduleId = fileId = fnId = pendingFile = null;
      repo = loading = false;
      if (active) refresh();
    });
    window.addEventListener("vibedoc:document-saved",() => { if (active) refresh(); });
    window.addEventListener("pagehide",() => layouts?.flush());
    window.addEventListener("vibedoc:lang-changed",() => { if (active && model && !loading) render(); });
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => {
        if (root.clientWidth === width || !root.clientWidth) return;
        width = root.clientWidth;
        const diagram = root.querySelector(".pm-overview");
        if (active && diagram && model && !loading) {
          diagram.innerHTML = moduleDiagram();
          bindCanvas();
        }
      }).observe(root);
    }
  }
  let activationPair;
  function onActivate() {
    if (active) return;
    active = true;
    if (alertTarget) {
      pendingFile = trace = null;
      level = "architecture";
      trendMode = false;
      trendPrefs.threshold = alertTarget.threshold;
    }
    const stage = root.closest(".main-stage");
    if (stage) stage.scrollTop = 0;
    return refresh(alertTarget, activationPair);
  }
  function onDeactivate() {
    if (!active) return;
    layouts?.flush();
    active = loading = false;
    if (timeline && archReturn) level = "architecture";
    if (trendMode && archReturn) level = "architecture";
    trend = null;
    if (healthReturn) level = "health";
    health = healthReturn = null;
    timeline = null;
    canvas = inspected = backEdge = null;
    heat = heatReturn = null;
    architecture = archReturn = null;
    comparison = null;
    pendingFile = null;
    ++generation;
  }
  return {init,onActivate,onDeactivate,focusFile,comparisonOptions,showGit,refresh};
})();
