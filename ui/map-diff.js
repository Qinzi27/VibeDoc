/* Read-only comparison of a proposal's baseline and candidate. No source is executed. */
window.VibeMapDiff = (function () {
  const esc = value => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const icon = name => window.VibeIcons?.svg(name, {size:14}) || "";
  const limit = 120;

  function render({proposal, result, en = false, example = false}) {
    const t = (zh, english) => en ? english : zh;
    const title = t("架构对比", "Architecture diff");
    const head = `<header class="mdiff-head">
      <div class="mdiff-title">${icon("git-compare")}<strong>${title}</strong>
        <span class="pm-badge">${example ? t("内置只读示例","Read-only example")
          : t("候选预览", "Candidate preview")+" · r"+esc(proposal.current_revision)}</span>
      </div>
      <div class="mdiff-actions">
        ${example ? "" : `<button class="pm-btn" type="button" data-proposal="${esc(proposal.proposal_id)}">
          ${icon("file-code")}${t("审查源码", "Review source")}</button>`}
        <button class="pm-btn" type="button" data-action="close-diff">${t("关闭", "Close")}</button>
      </div>
      <div class="mdiff-file">${example ? t("让订单摘要复用账单总额计算","Reuse invoice totals in order summaries")
        : proposal.title ? `<bdi>${esc(proposal.title)}</bdi>` : ""}
        <bdi dir="ltr">${esc(proposal.target_path)}</bdi></div>
    </header>`;

    function message() {
      if (!result) return t("正在比较基线与候选代码…", "Comparing baseline and candidate…");
      if (result.status === "stale") return t("文件或提案已更新。请刷新项目架构，核对基线后重试。",
        "The file or proposal has changed. Refresh the map and check the baseline.");
      if (result.status === "unsupported") return t("请确认目标是当前索引中的 Python 文件，且函数定义可唯一识别。",
        "Check that the target is an indexed Python file with unambiguous definitions.");
      if (result.status === "invalid") return t("无法解析基线或候选代码，请在源码审查中检查语法。",
        "Could not parse the baseline or candidate. Review the source for syntax errors.");
      if (result.truncated || result.status === "incomplete") return t(
        "项目索引不完整，无法可靠比较。请检查扫描范围和解析提示。", "The index is incomplete. Check the scan scope and parsing warnings.");
      if (!result.ok) return t("无法读取架构变化，请刷新后重试。", "Could not load the comparison. Refresh the map and try again.");
      return t("未检测到函数、工作区导入或直接调用的变化。仍可审查源码差异。",
        "No changes detected in functions, workspace imports or direct calls. The source may still differ.");
    }

    function list(rows, draw) {
      // Bound the DOM independently on each side so additions never hide removals.
      const more = rows.length > limit ? `<div class="mdiff-note">${t(
        `仅显示前 ${limit} 项，共 ${rows.length} 项。`, `Showing the first ${limit} of ${rows.length}.`)}</div>` : "";
      return `<div class="mdiff-list"${rows.length > 4 ? ' tabindex="0"' : ""}>
        ${rows.slice(0,limit).map(draw).join("")}${more}</div>`;
    }

    function definitions(rows) {
      const line = n => Number.isSafeInteger(n) && n > 0 ? "L"+n : "—";
      return `<div class="mdiff-fn mdiff-labels"><span>${t("定义", "Definition")}</span>
          <span>${t("基线", "Baseline")}</span><span>${t("候选", "Candidate")}</span></div>` +
        list(rows, f => {
          const [kind, label] = f.status === "added" ? ["add",t("+ 新增","+ Added")]
            : f.status === "removed" ? ["del",t("− 移除","− Removed")] : ["edit",t("修改","Modified")];
          return `<div class="mdiff-fn"><span><span class="mdiff-tag mdiff-${kind}">${label}</span>
            <bdi>${esc(f.name)}</bdi></span><span>${line(f.before_line)}</span><span>${line(f.after_line)}</span></div>`;
        });
    }

    function links(rows, calls) {
      const endpoint = (path, name) => `<span>${calls ? `<bdi>${esc(name)}</bdi>` : ""}
        <bdi dir="ltr">${esc(path)}</bdi></span>`;
      const pair = edge => `<div class="mdiff-pair">${endpoint(edge.source,edge.caller)}
        <span class="mdiff-arrow">→</span>${endpoint(edge.target,edge.callee)}</div>`;
      function side(added) {
        const items = rows.filter(r => r.status === (added ? "added" : "removed"));
        const label = added ? t("+ 仅候选", "+ Candidate only") : t("− 仅基线", "− Baseline only");
        return `<div><div class="mdiff-side mdiff-${added ? "add" : "del"}">${label} · ${items.length}</div>
          ${items.length ? list(items,pair) : `<div class="mdiff-note">${t("无", "None")}</div>`}</div>`;
      }
      return `<div class="mdiff-sides">${side(false)}${side(true)}</div>`;
    }

    function group(label, rows, draw) {
      const heading = `${label} <span>${rows.length}</span>`;
      return rows.length ? `<details open><summary>${heading}</summary>${draw(rows)}</details>`
        : `<div class="mdiff-zero">${heading}</div>`;
    }

    const ready = result?.ok && !result.truncated && ["ok","empty"].includes(result.status);
    const changes = ready && result.status === "ok" && (result.functions.length || result.imports.length || result.calls.length);
    const body = changes ? [
      group(t("函数变更", "Function changes"),result.functions,definitions),
      group(t("工作区导入变更", "Workspace import changes"),result.imports,rows => links(rows,false)),
      group(t("直接调用变更", "Direct call changes"),result.calls,rows => links(rows,true))
    ].join("") : `<p class="mdiff-note${result && !ready ? " mdiff-warn" : ""}" role="status">${message()}</p>`;
    const note = ready ? `<footer class="mdiff-note">${icon("info")}<span>${t(
      `已静态分析 ${esc(result.scanned)} 个 Python 文件。仅展示可解析的变化，动态调用可能缺失。未写入文件。`,
      `Scanned ${esc(result.scanned)} Python file${result.scanned === 1 ? "" : "s"}. Only resolved changes are shown. Dynamic calls may be missing. No files were written.`)}</span></footer>` : "";
    return `<section class="pm-panel mdiff" aria-label="${title}" aria-busy="${!result}">${head}${body}${note}</section>`;
  }
  return {render};
})();
