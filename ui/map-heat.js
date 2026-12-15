/* Join a bound Git summary to the live module map, without changing its topology. */
window.VibeMapHeat = (function () {
  function index(report, model) {
    const byModule = new Map(), links = new Set(), unmapped = [], affected = new Set();
    for (const id of model.modules.keys()) {
      byModule.set(id, {changed:0, affected:0, risk:0, files:[], callers:[]});
    }
    const live = path => model.files.get(path)?.module_id;
    const complete = report.impact_status === "ok";
    const flagged = new Set(), removedCalls = new Set();
    let truncated = !complete || !!report.skipped || !!report.truncated;
    function link(from, to) {
      if (from !== to) links.add(JSON.stringify([from,to]));
    }

    for (const file of report.files) {
      const analysis = file.analysis;
      const usable = complete && (!analysis || analysis.status === "ok");
      const warnings = usable ? file.at_risk || [] : [];
      const review = warnings.length > 0 || file.protected?.some(tag => tag === "LOCK" || tag === "CONSTRAINT");
      if (review) flagged.add(file.path);
      if (warnings.length) removedCalls.add(file.path);
      if (!usable || file.limited || file.at_risk_truncated || analysis?.indirect_truncated) truncated = true;
      // A removed file may still belong to a surviving module. Never invent a node.
      const dest = file.status === "removed" ? file.module_id : live(file.path);
      const group = byModule.get(dest);
      if (group) {
        group.files.push(file);
        group.changed++;
        if (review) group.risk++;
      } else {
        unmapped.push(file);
        if (file.status !== "removed") truncated = true;
      }
      if (!usable) continue;

      // Process risks first, then direct and indirect calls. Retain one example
      // per source/target file pair, but highlight every surviving hop.
      const seen = new Set();
      function add(edge, depth, warning) {
        if (!warning && edge.status !== "added" && edge.status !== "unchanged") return;
        const path = edge.source, from = live(path), source = byModule.get(from);
        if (!source) { truncated = true; return; }
        if (!warning) {
          if (!group || file.status === "removed") return;
          if (depth === 2) {
            const via = live(edge.via_path);
            if (!byModule.has(via)) { truncated = true; return; }
            link(from, via);
            link(via, dest);
          } else link(from, dest);
        }
        if (path === file.path || seen.has(path)) return;
        seen.add(path);
        if (!affected.has(path)) {
          affected.add(path);
          source.affected++;
        }
        const example = {path, target:file.path, caller:edge.caller, callee:edge.callee, depth, risk:warning};
        if (depth === 2) Object.assign(example,{via_path:edge.via_path, via:edge.via});
        source.callers.push(example);
      }
      for (const edge of warnings) add(edge,1,true);
      for (const edge of analysis?.callers || []) add(edge,1,false);
      for (const edge of analysis?.indirect || []) add(edge,2,false);
    }
    for (const group of byModule.values()) {
      group.callers.sort((a,b) => Number(b.risk) - Number(a.risk) || a.depth - b.depth);
    }
    return {byModule, links, unmapped, flagged, removedCalls, risk:flagged.size, affected:affected.size, truncated};
  }

  function view(heat, name, moduleId, mode, {t,esc,icon}) {
    if (heat.status !== "ok") {
      const reason = ({
        not_repo:t("在本机 Git 仓库中打开项目即可查看热力图。","Open a local Git repository to see changes."),
        no_head:t("仓库尚无首次提交，无法比较改动。","No initial commit to compare against."),
        no_git:t("未找到本机 Git，安装后请刷新。","Install Git locally and refresh."),
        remote:t("热力图仅支持本机项目。","The heatmap is available for local projects only."),
        incomplete:t("项目超出扫描范围，请打开较小的子目录。","Scan limit reached. Open a smaller subfolder."),
        stale:t("项目或范围已改变，请刷新。","The project or scope changed. Please refresh.")
      })[heat.status] || t("无法读取 Git 改动，请检查仓库权限后刷新。","Unable to read Git changes. Check repository access and refresh.");
      return {legend:`<div class="mh-legend" role="status">${icon("info")}${reason}</div>`,panel:""};
    }

    const {head,files} = heat.report, group = heat.byModule.get(moduleId);
    const baseline = `<span class="mh-base">${icon("git-branch")} HEAD <code title="${esc(head)}">${esc(head.slice(0,8))}</code></span>`;
    const legend = `<div class="mh-legend" role="status">${baseline}
      ${files.length ? `<span>${t("改动文件","Changed files")}
        <i class="mh-one"></i>1 <i class="mh-few"></i>2–4 <i class="mh-many"></i>5+</span>
        <span><i class="mh-blue"></i>${t("可能受影响的调用方","Potential callers affected")}</span>
        <span><b class="mh-alert">!</b>${t("需核对","Check")}</span>
        <small>${t("修改来源未知","Author unknown")}</small>`
        : t("当前范围未发现已保存的改动。","No saved changes found in this scope.")}
      ${heat.truncated ? `<div class="mh-partial">${t("部分文件或关系未能完整分析，仅显示可确认的结果。",
        "Some files or relationships could not be fully analyzed. Results are partial.")}</div>` : ""}
      </div>`;
    if (!files.length) return {legend,panel:""};

    const tab = (key,label,n) => `<button type="button" data-heat="${key}" aria-pressed="${key===mode}">
      <bdi>${esc(label)}</bdi>${n == null ? "" : `<span>${n}</span>`}</button>`;
    const open = t("查看 Git 改动","View Git diff");
    const attr = path => esc(path).replace(/\r/g,"&#13;");
    function fileRow(f) {
      const status = {added:t("新增","Added"),removed:t("删除","Deleted"),modified:t("修改","Edited")}[f.status];
      const flags = [...(f.protected || [])];
      if (heat.removedCalls.has(f.path)) flags.push(t("已移除定义仍有调用","Removed definition still referenced"));
      const totals = f.limited ? t("文件过大","Too large") : f.format_only ? t("仅格式","Format only")
        : `<span class="mh-add">+${esc(f.added)}</span> <span class="mh-del">−${esc(f.removed)}</span>`;
      return `<button type="button" class="pm-row mh-file" data-hotfile="${attr(f.path)}" title="${open} · ${attr(f.path)}">
        <span class="mh-kind">${status}</span><bdi dir="ltr">${esc(f.path)}</bdi>
        ${flags.length ? `<strong class="mh-alert">! ${esc(flags.join(" · "))}</strong>` : ""}
        <span class="mh-stats">${totals}</span>${icon("chevron-right",12)}</button>`;
    }
    function callerRow(r) {
      const chain = [r.caller,r.via,r.callee].filter(Boolean).map(esc).join(" → ");
      const paths = [r.path,r.via_path,r.target].filter(Boolean).map(esc).join(" → ");
      return `<button type="button" class="pm-row mh-caller" data-hotfile="${attr(r.target)}" title="${open} · ${attr(r.target)}">
        <span class="${r.risk ? "mh-alert" : "mh-hop"}">${r.risk ? t("! 核对","! Check") :
          r.depth===1 ? t("直接","Direct") : t("间接","Indirect")}</span>
        <span class="pm-copy"><bdi dir="ltr">${chain}</bdi><small dir="ltr">${paths}</small></span>
        ${icon("chevron-right",12)}</button>`;
    }
    const local = mode === "module";
    const changed = local ? group?.files || [] : mode === "risk" ? files.filter(f=>heat.flagged.has(f.path))
      : mode === "all" ? files : [];
    const callers = local ? group?.callers || [] : mode === "callers" ? [...heat.byModule.values()].flatMap(g=>g.callers) : [];
    const rows = [...changed].sort((a,b) => Number(heat.flagged.has(b.path))-Number(heat.flagged.has(a.path)));
    const hint = mode === "risk" ? t("核对保护区改动，以及其他未改动文件对已移除 Python 定义的调用。",
      "Review protected edits and unchanged files that called a removed Python definition.")
      : mode === "all" && heat.unmapped.length ? t(`包含 ${heat.unmapped.length} 个无法映射到现有模块的文件。`,
          `Includes ${heat.unmapped.length} files outside the current module map.`) : "";
    const empty = local ? t("此模块未发现改动或关联调用，点「全部改动」查看项目。","No matching changes or callers in this module. Select All changes to see the project.")
      : t("当前未发现匹配项。","No matches found.");
    const panel = `<section class="pm-panel mh-panel" aria-label="${t("变更热力图详情","Change heatmap details")}">
      <div class="mh-tabs">
        ${group ? tab("module",name,group.changed) : ""}
        ${tab("all",t("全部改动","All changes"),files.length)}
        ${tab("callers",t("调用方文件","Caller files"),heat.affected)}
        ${tab("risk",t("需核对","Check"),heat.risk)}
      </div>
      ${hint ? `<div class="mh-hint">${hint}</div>` : ""}
      <div class="mh-list pm-list">
        ${rows.map(fileRow).join("")}
        ${callers.length ? `<div class="mh-hint">${t("按文件对列出调用示例，点击查看被调用文件的改动。",
          "One example per file pair. Select a call to see the target file’s changes.")}</div>${callers.map(callerRow).join("")}` : ""}
        ${!rows.length && !callers.length ? `<div class="mh-hint">${empty}</div>` : ""}
      </div></section>`;
    return {legend,panel};
  }
  return {index,view};
})();
