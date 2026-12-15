/* Show import evidence for each finding. Navigation stays in the project map. */
window.VibeMapHealthView = (function () {
  function create(model, heat, {t,esc,icon,modName}, previous) {
    const report = heat?.status === "ok" ? heat.report : null;
    const analyze = limit => window.VibeMapHealth.analyze(model,heat,limit);
    let result = analyze(previous?.threshold);
    const keys = ["cycles","moduleCycles","coupling","review"];
    let tab = previous?.tab || keys.find(k=>result[k].length) || "coupling";
    const selected = new Map();
    const rows = () => tab === "coupling" ? result.degrees : result[tab];
    const preferences = () => ({tab,threshold:result.threshold});
    const attr = value => esc(value).replace(/\r/g,"&#13;");
    const name = id => modName(model.modules.get(id));
    // Prefer directory boundaries to splitting the file extension in a narrow pane.
    const code = text => `<bdi dir="ltr">${esc(text).replaceAll("/","/<wbr>")}</bdi>`;
    const mod = id => `<button type="button" class="pm-chip" data-healthmodule="${attr(id)}"
      title="${t("在模块图中查看","View in module map")} · ${attr(id)}">${code(name(id))}${icon("chevron-right",12)}</button>`;
    const file = path => `<button type="button" class="pm-end" data-healthfile="${attr(path)}"
      title="${t("查看文件依赖","Inspect file dependencies")} · ${attr(path)}">${code(path)}</button>`;
    const note = text => `<p class="ph-note">${text}</p>`;
    const label = key => ({
      cycles:t("文件循环","File cycles"),moduleCycles:t("模块互依","Module cycles"),
      coupling:t("高耦合模块","High coupling"),review:t("优先复核","Review first")
    })[key];
    const reason = key => ({
      removed:t("移除定义后仍有调用","Caller of a removed definition"),
      LOCK:t("LOCK 保护区改动","LOCK edit"), CONSTRAINT:t("CONSTRAINT 约束改动","CONSTRAINT edit"),
      cycle:t("参与文件循环","In a file cycle"),moduleCycle:t("参与模块互依","In a module cycle"),
      coupling:t("高耦合模块的跨模块导入","Cross-module link in a highly coupled module")
    })[key];
    const fileStatus = key => ({
      modified:t("修改","Edited"),added:t("新增","Added"),removed:t("删除","Deleted")
    })[key];

    function select(key,value) {
      const n = Number(value);
      if (key === "tab" && keys.includes(value)) tab = value;
      else if (key === "row" && Number.isInteger(n) && rows()[n]) selected.set(tab,n);
      else if (key === "threshold" && Number.isInteger(n) && n >= 2 && n <= 10) {
        result = analyze(n);
        selected.delete("review");
      } else return false;
      return true;
    }

    function tabs() {
      const glyphs = ["rotate-ccw","git-branch","layers","shield-alert"];
      return `<div class="ph-tabs" role="group" aria-label="${t("架构健康","Architecture health")}">
        ${keys.map((k,i)=>{
          const n = k === "review" && !report ? "—" : result[k].length;
          const unit = k === "review" ? t("个文件",n===1?"file":"files") :
            k === "coupling" ? t("个模块",n===1?"module":"modules") : t("组",n===1?"group":"groups");
          return `<button type="button" data-healthtab="${k}" aria-pressed="${tab===k}">
            <span>${icon(glyphs[i],15)}${label(k)}</span><strong>${n}</strong>
            <small>${n==="—" ? t("不可用","Unavailable") : unit}</small></button>`;
        }).join("")}</div>`;
    }

    function gitMessage() {
      return ({
        not_repo:t("当前文件夹不在 Git 仓库内。","This folder is outside a Git repository."),
        no_head:t("请在首次提交后查看改动。","An initial commit is required to compare edits."),
        remote:t("改动复核仅支持本机 Git 仓库。","Change review requires a local Git repository."),
        no_git:t("未找到本机 Git。","Local Git is unavailable."),
        stale:t("工作区或文件已变化，请刷新。","The working tree changed. Refresh to try again."),
        incomplete:t("改动扫描达到上限，请打开较小的子目录。","Scan limit reached. Open a smaller subfolder.")
      })[heat?.status] || t("未能读取 Git 改动，请刷新。","Could not read Git changes. Try refreshing.");
    }

    function explanation() {
      if (tab === "cycles") return t("按相互可达的文件分组。每组展示一条闭合导入路径，可能包含局部或条件导入。",
        "Mutually reachable files form one group. Each example shows a closed path, including possible local or conditional imports.");
      if (tab === "moduleCycles") return t("按模块汇总文件导入。不同文件可以分别承担两个方向的导入，因此模块互依不一定形成文件循环。",
        "Module links group file imports. Different files may supply each direction, so a module cycle can exist without a file cycle.");
      if (tab === "coupling") return t("按直接关联的外部模块数排序。导入和被导入合并计数，双向只算一次。高耦合是复核线索。",
        "Ranked by distinct neighbors across incoming and outgoing imports. A two-way link counts once. High coupling is a review signal.");
      if (!report) return gitMessage();
      return t("对照 HEAD 与已保存文件。优先显示移除定义后仍有调用、保护区改动，以及参与循环或高耦合关联的改动文件。",
        "HEAD vs. saved files. Prioritizes remaining callers, protected edits and changed files involved in cycles or high coupling.");
    }

    function indexRow(row,i,active) {
      let title, detail, count, bar = "";
      if (tab === "coupling") {
        const {id,degree,incoming,outgoing} = row;
        title = name(id);
        detail = t(`被导入 ${incoming.length} · 导入 ${outgoing.length}`,`Imported by ${incoming.length} · Imports ${outgoing.length}`);
        count = t(`${degree} 个关联模块`,degree===1 ? "1 neighbor" : `${degree} neighbors`);
        const width = 100 * degree / Math.max(1,result.degrees[0].degree);
        bar = `<span class="ph-bar" aria-hidden="true"><i style="width:${width}%" class="${degree>=result.threshold ? "ph-high" : ""}"></i></span>`;
      } else if (tab === "review") {
        title = row.file.path;
        detail = row.reasons.map(reason).join(" · ");
        count = fileStatus(row.file.status);
      } else {
        const a = row.members;
        title = (tab === "cycles" ? a.slice(0,2) : a.slice(0,2).map(name)).join(" · ") + (a.length>2 ? " …" : "");
        detail = tab === "cycles" ? t(`${a.length} 个文件`,`${a.length} files`) : t(`${a.length} 个模块`,`${a.length} modules`);
      }
      return `<button type="button" class="pm-row" data-finding="${i}" aria-current="${active}" title="${attr(title)}">
        <span class="pm-copy">${code(title)}<small>${esc(detail)}</small>${bar}</span>
        ${count == null ? icon("chevron-right",14) : `<span class="pm-count">${count}</span>`}</button>`;
    }

    function filePair(from,to) {
      return `<div class="pm-pair">${file(from)}<span>${t("导入","imports")}${icon("arrow-right",12)}</span>${file(to)}</div>`;
    }

    function cycleDetail(row) {
      const modules = tab==="moduleCycles";
      const path = row.path;
      const hops = modules ? row.hops : path.slice(1).map((to,i)=>({from:path[i],to}));
      const route = modules ? path.map(id=>code(name(id))) : path.map(p=>code(p));
      const shown = new Set(path), all = row.members.filter(id=>!shown.has(id));
      return `<div class="ph-route" dir="ltr">${route.join('<span aria-hidden="true">→</span>')}</div>
        ${hops.map(({from,to},i)=>`<div class="ph-hop">
          <div class="ph-caption"><span>${i+1}</span>
          ${modules ? mod(path[i])+" → "+mod(path[i+1]) : t("文件导入","File import")}</div>
          ${filePair(from,to)}</div>`).join("")}
        ${all.length ? `<div class="ph-other">${note(t("同组其他成员","Other group members"))}${all.map(modules ? mod : file).join("")}</div>` : ""}
        ${note(modules ? t("核对每一步的两个文件，确认依赖方向是否符合模块职责。","Check whether each import matches the modules’ responsibilities.")
          : t("先检查导入是否在加载时执行，再判断是否需要提取共享定义。","Check which imports run at load time before extracting shared definitions."))}`;
    }

    function degreeDetail(row) {
      const {id,incoming,outgoing,degree} = row;
      const high = degree >= result.threshold;
      const section = (title,ids) => `<div class="ph-block"><h4>${title} · ${ids.length}</h4>
        ${ids.map(mod).join("") || "—"}</div>`;
      const examples = model.edges.filter(e=>e.from===id || e.to===id)
        .map(e=>e.pairs.find(p=>p.kind==="import")).filter(Boolean);
      return `<div class="ph-caption">${mod(id)}${t(`关联 ${degree} 个模块`,degree===1 ? "1 neighbor" : `${degree} neighbors`)}
          <strong>${high ? label("coupling") : t("低于阈值","Below threshold")}</strong></div>
        ${section(t("被这些模块导入","Imported by"),incoming)}
        ${section(t("导入这些模块","Imports"),outgoing)}
        ${examples.length ? `<h4 class="ph-caption">${t("文件示例 · 每个方向一条","File examples · one per direction")}</h4>
          ${examples.map(p=>filePair(p.from,p.to)).join("")}` : ""}`;
    }

    function reviewLinks(node,reasons) {
      if (!node) return "";
      const members = (groups,id) => new Set(groups.find(c=>c.members.includes(id))?.members);
      const fileGroup = reasons.includes("cycle") && members(result.cycles,node.path);
      const moduleGroup = reasons.includes("moduleCycle") && members(result.moduleCycles,node.module_id);
      const coupled = reasons.includes("coupling");
      const links = [];
      function add(edges,incoming) {
        for (const [peer,kind] of edges) {
          if (kind !== "import") continue;
          const other = model.files.get(peer).module_id;
          const cross = node.module_id !== other;
          const inFileCycle = fileGroup && fileGroup.has(peer);
          const inModuleCycle = moduleGroup && moduleGroup.has(other);
          if (inFileCycle || (cross && (coupled || inModuleCycle))) {
            links.push(incoming ? filePair(peer,node.path) : filePair(node.path,peer));
          }
        }
      }
      add(node.outgoing,false);
      add(node.incoming,true);
      return links.length ? `<h4 class="ph-caption">${t("与复核原因相关的导入","Imports behind this finding")} · ${links.length}</h4>
        ${links.join("")}` : "";
    }

    function reviewDetail({file:f,reasons}) {
      const path = f.path, node = model.files.get(path);
      const callers = reasons.includes("removed") ? f.at_risk || [] : [];
      const affected = callers.map(c=>`<div class="ph-caller">${model.files.has(c.source) ? file(c.source) : code(c.source)}
        ${code(c.caller)} → ${code(c.callee)}</div>`).join("");
      return `<div class="ph-caption">${code(path)}${node ? mod(node.module_id) : ""}</div>
        <div class="ph-block">${reasons.map(r=>`<p>${icon("alert-circle",13)}${reason(r)}</p>`).join("")}
          <button type="button" class="pm-btn pm-primary" data-healthdiff="${attr(path)}">
          ${icon("git-compare")}${t("查看 Git 改动","View Git diff")}</button>
          ${node ? file(path) : ""}</div>
        ${callers.length ? `<h4 class="ph-caption">${t("仍在调用的文件","Remaining callers")}</h4>${affected}` : ""}
        ${reviewLinks(node,reasons)}`;
    }

    function render() {
      const list = rows(), current = selected.get(tab) || 0;
      const threshold = `<label>${t("高耦合阈值","Coupling threshold")}
        <select data-threshold="" aria-label="${t("高耦合阈值","Coupling threshold")}">
          ${Array.from({length:9},(_,i)=>i+2).map(n=>`<option value="${n}" ${n===result.threshold?"selected":""}>≥ ${n}</option>`).join("")}
        </select></label>`;
      const heading = tab === "coupling" ? t("全部模块 · 关联数","All modules · neighbors") : label(tab);
      const detail = tab === "coupling" ? t("导入方向","Import directions") : tab==="review"
        ? t("复核依据","Review evidence") : t("闭合路径示例","Example closed path");
      const empty = tab === "review" ? !report ? t("其余三项仍可查看。","The other three checks remain available.") :
        t("已分析的改动中未发现符合条件的文件。","No matching changes among analyzed files.")
        : tab === "coupling" ? t("当前范围没有可分析的模块。","No modules in this scope.")
        : t("当前已识别的导入关系中未发现这类循环。","No such cycles in the imports identified here.");
      const evidence = tab === "coupling" ? degreeDetail : tab === "review" ? reviewDetail : cycleDetail;
      return `${tabs()}
        <div class="ph-meta">
          <span>${icon("activity")}${t(`${result.imports} 条静态文件导入`,result.imports===1 ? "1 static file import" : `${result.imports} static file imports`)}</span>
          <span>${report ? `HEAD ${code(report.head.slice(0,8))} · ${t(`${report.files.length} 个改动文件`,report.files.length===1 ? "1 changed file" : `${report.files.length} changed files`)}`
            : t("Git 改动不可用","Git changes unavailable")}</span>
          ${threshold}
        </div>
        ${report && heat.truncated ? `<div class="pm-notice" role="status">${t("部分改动或调用关系无法确认，复核清单可能不完整。","Some changes or calls could not be verified. The review list may be incomplete.")}</div>` : ""}
        <p class="ph-guide" role="status">${explanation()}</p>
        ${list.length ? `<div class="pm-columns ph-columns">
          <section class="pm-panel ph-index"><h3>${heading} <span>${list.length}</span></h3><div class="pm-list">
            ${list.map((r,i)=>indexRow(r,i,i===current)).join("")}</div></section>
          <section class="pm-panel ph-detail"><h3>${detail}</h3><div class="pm-list">${evidence(list[current])}</div></section>
        </div>` : `<p class="pm-panel pm-empty">${empty}</p>`}`;
    }
    return {render,report,select,preferences};
  }
  return {create};
})();
