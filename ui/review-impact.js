/* Local snapshot graph with optional, read-only workspace call sites. */
window.VibeReviewImpact = (function () {
  const escape = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const change = {
    added: ["新增", "Added"], modified: ["修改", "Modified"], removed: ["删除", "Removed"],
  };
  const calls = {
    added: ["新增调用", "Added call"], removed: ["移除调用", "Removed call"],
    unchanged: ["原有调用", "Retained call"],
  };

  function graph(impact, selected, en, external = []) {
    const t = (zh, english) => en ? english : zh;
    const nodes = new Map(impact.nodes.map((n) => [n.id, n]));
    const focus = impact.nodes[selected];
    const incoming = [], outgoing = [];
    let recursive = null;
    for (const edge of impact.edges || []) {
      if (!has(calls, edge.status) || !nodes.has(edge.source) || !nodes.has(edge.target)) continue;
      if (edge.source === focus.id && edge.target === focus.id) recursive = edge;
      else if (edge.target === focus.id) incoming.push(edge);
      else if (edge.source === focus.id) outgoing.push(edge);
    }

    external.forEach((edge, index) => {
      if (!has(calls, edge.status)) return;
      if (edge.direction === "incoming" && edge.target === focus.id) incoming.push({ ...edge, index });
      if (edge.direction === "outgoing" && edge.source === focus.id) outgoing.push({ ...edge, index });
    });

    function lineLink(node, side, content, relation = "") {
      const line = node[side + "_line"];
      if (!Number.isSafeInteger(line) || line < 1) return "";
      const label = side === "before" ? t("原稿", "Before") : t("候选", "After");
      const title = escape(relation + t(`查看 ${node.id} · ${label}第 ${line} 行`, `View ${node.id} · ${label} line ${line}`));
      return `<button type="button" class="ri-link" data-side="${side}" data-line="${line}"
        title="${title}" aria-label="${title}">${content || `${label} L${line}`}</button>`;
    }

    function peer(edge, isCaller) {
      const id = isCaller ? edge.source : edge.target;
      const side = edge.status === "removed" ? "before" : "after";
      const name = `<bdi class="ri-name">${escape(id)}</bdi>`;
      const text = t(...calls[edge.status]);
      let button;
      if (edge.index != null) {
        const file = escape(edge.path.split("/").pop());
        const title = escape(`${id} · ${edge.path} · L${edge.line} · ${text}`);
        button = `<button type="button" class="ri-link ri-file" data-external="${edge.index}"
          aria-expanded="false" title="${title}" aria-label="${title}">
          ${name}<span class="ri-file-path" dir="ltr">${file} · L${escape(edge.line)}</span>
          <span class="ri-caption">${t("跨文件", "Cross-file")} · ${text}</span></button>`;
      } else {
        const node = nodes.get(id);
        const caption = `<span class="ri-caption">${text} · L${escape(node[side + "_line"])}</span>`;
        button = lineLink(node, side, name + caption, text + " · ");
      }
      const arrow = `<span aria-hidden="true" class="ri-arrow"></span>`;
      const anchor = `<bdi aria-hidden="true" class="ri-anchor">${escape(focus.id)}</bdi>`;
      return `<div class="ri-peer ri-${edge.status}">
        ${isCaller ? "" : anchor + arrow}
        ${button}
        ${isCaller ? arrow + anchor : ""}
      </div>`;
    }

    function group(items, isCaller) {
      const heading = isCaller ? t("调用它的函数", "Called by") : t("它调用的函数", "Calls");
      // Surface changed calls before retained ones in dense lists.
      items.sort((a, b) => Number(a.status === "unchanged") - Number(b.status === "unchanged"));
      return `<div class="ri-group">
        <div class="ri-heading">${heading} · ${items.length}</div>
        <div class="ri-peers">
          ${items.length ? items.map((edge) => peer(edge, isCaller)).join("") :
            `<span class="rev-muted">${impact.truncated ? t("无可展示的调用", "No calls shown") : t("未识别到直接调用", "No direct calls detected")}</span>`}
        </div>
      </div>`;
    }

    // A path is tied to one snapshot. Never join a removed call to an added call.
    const paths = (impact.indirect || []).filter(path => path.target === focus.id &&
      nodes.has(path.via) && has(calls, path.status));
    function pathRow(path) {
      const side = path.status === "removed" ? "before" : "after";
      const source = { ...path, id: path.source };
      const arrow = '<span aria-hidden="true">→</span>';
      const label = path.status === "removed" ? t("原稿", "Before")
        : path.status === "added" ? t("候选新增", "New in candidate") : t("两稿均有", "Both versions");
      const step = node => lineLink(node, side, `<bdi class="ri-name">${escape(node.id)}</bdi>`);
      return `<div class="ri-path ri-${path.status}">
        <span class="ri-caption">${label}</span>${step(source)}${arrow}${step(nodes.get(path.via))}${arrow}${step(focus)}
      </div>`;
    }
    const indirect = paths.length ? `<details class="ri-paths" ${paths.length <= 2 ? "open" : ""}>
      <summary>${t("间接调用", "Indirect calls")} · ${t(`${paths.length} 条路径`, `${paths.length} path${paths.length === 1 ? "" : "s"}`)}</summary>
      <div class="ri-path-list">${paths.map(pathRow).join("")}</div>
    </details>` : "";
    const retained = incoming.filter(e => e.index != null || nodes.get(e.source)?.status === "unchanged");
    const warning = focus.status === "removed" && retained.length
      ? `<div class="ri-warning">${t("函数定义已删除，以下调用方的代码未随之修改，请检查是否需要同步调整。", "Definition removed. Check these unchanged callers for stale references.")} ${retained.slice(0, 3).map(e => escape(e.source)).join(", ")}${retained.length > 3 ? "…" : ""}</div>`
      : "";
    return `
      ${warning}
      <div class="ri-graph">
        ${group(incoming, true)}
        <div class="ri-group">
          <div class="ri-heading">${t("所选函数", "Selected function")}</div>
          <div class="ri-focus">
            <span class="ri-status">${t(...change[focus.status])}</span>
            ${lineLink(focus, focus.after_line ? "after" : "before", `<bdi class="ri-name">${escape(focus.id)}</bdi>`)}
            <div class="ri-lines">${lineLink(focus, "before")}${lineLink(focus, "after")}</div>
            ${recursive ? `<span class="ri-${recursive.status} ri-recursive">↻ ${t("递归", "Recursion")} · ${t(...calls[recursive.status])}</span>` : ""}
          </div>
        </div>
        ${group(outgoing, false)}
      </div>
      ${indirect}`;
  }

  function workspaceControls(detail, current, t) {
    const id = detail?.proposal?.proposal_id;
    const binding = detail?.revision?.binding_digest;
    if (!id || !binding) return "";
    return `<div class="ri-workspace" data-proposal="${escape(id)}" data-binding="${escape(binding)}" data-function="${escape(current)}">
      <div class="ri-workspace-bar">
        <button class="rev-btn rev-btn-xs" type="button" data-scan>
          ${window.VibeIcons?.svg("search", {size: 13}) || ""}<span data-scan-label>${t("分析跨文件调用", "Find cross-file calls")}</span>
        </button>
        <span class="rev-muted" role="status">${t("按需读取项目中的 Python 文件", "Scan workspace Python files on demand")}</span>
      </div>
      <div class="ri-source" hidden>
        <div class="ri-source-bar">
          <code dir="ltr"></code>
          <button type="button" class="rev-btn rev-btn-xs" data-close>${t("收起预览", "Close preview")}</button>
        </div>
        <pre tabindex="0" aria-live="polite"></pre>
      </div>
    </div>`;
  }

  function bindWorkspace(panel, en, repaint) {
    const t = (zh, english) => en ? english : zh;
    const scan = panel.querySelector("[data-scan]");
    const status = panel.querySelector('[role="status"]');
    const source = panel.querySelector(".ri-source");
    const code = source.querySelector("pre");
    const { proposal, binding } = panel.dataset;
    let focus = panel.dataset.function, report, active, request = 0;

    function close(restore = false) {
      ++request;
      source.hidden = true;
      code.textContent = "";
      if (active) {
        active.setAttribute("aria-expanded", "false");
        if (restore) active.focus();
        active = null;
      }
    }
    source.querySelector("[data-close]").onclick = () => close(true);

    async function preview(button) {
      if (active === button) return close(true);
      close();
      const edge = report?.edges[Number(button.dataset.external)];
      if (!edge) return;
      active = button;
      button.setAttribute("aria-expanded", "true");
      const ticket = request;
      const previousFocus = document.activeElement;
      source.querySelector("code").textContent = `${edge.path} · L${edge.line}`;
      code.textContent = t("读取中…", "Loading…");
      source.hidden = false;
      try {
        const response = await fetch(`/api/document?path=${encodeURIComponent(edge.path)}`);
        if (!response.ok) throw new Error();
        const doc = await response.json();
        if (ticket !== request) return;
        if (!edge.digest || doc.base_digest !== edge.digest || doc.path !== edge.path) {
          code.textContent = t("文件已变化，请重新扫描后查看。", "File changed. Scan again to view it.");
        } else {
          const lines = doc.raw_text.replace(/\r\n?/g, "\n").split("\n");
          const start = Math.max(0, edge.line - 3);
          const end = Math.min(lines.length, edge.line + 9);
          const html = [];
          for (let k = start; k < end; k++) {
            const text = lines[k];
            html.push(`<span class="${k + 1 === edge.line ? "ri-current-line" : ""}"><i>${k + 1}</i>${escape(text.slice(0, 600))}${text.length > 600 ? "…" : ""}</span>`);
          }
          code.innerHTML = html.join("");
        }
      } catch (_) {
        if (ticket !== request) return;
        code.textContent = t("无法读取文件，请重新扫描。", "File unavailable. Scan again.");
      }
      if (ticket === request && document.activeElement === previousFocus) {
        if (previousFocus === button) code.focus({preventScroll:true});
        source.scrollIntoView({block:"nearest"});
      }
    }

    function redraw(name) {
      close();
      focus = name;
      repaint(report?.edges || []);
      if (!report) return;
      const count = report.edges.filter(edge =>
        (edge.direction === "incoming" ? edge.target : edge.source) === focus).length;
      const n = report.scanned;
      status.textContent = t(`已扫描 ${n} 个文件 · 当前函数 ${count} 条跨文件关联`,
                             `${n} files scanned · ${count} cross-file links for this function`)
        + (report.truncated ? t(" · 结果不完整", " · Partial scan") : "");
    }
    scan.onclick = async () => {
      if (scan.disabled) return;
      scan.disabled = true;
      status.textContent = t("正在分析项目中的显式导入…", "Checking explicit imports…");
      report = null;
      redraw(focus);
      try {
        const res = await fetch(`/api/review/impact?id=${encodeURIComponent(proposal)}&binding=${encodeURIComponent(binding)}`);
        const data = await res.json();
        if (res.status === 409 || res.status === 404) {
          status.textContent = t("提案已变化，请刷新审查页。", "Proposal changed. Refresh Review.");
          return;
        }
        if (!res.ok || !data.ok || data.proposal_id !== proposal || data.binding_digest !== binding ||
            data.status === "unavailable" || !Array.isArray(data.edges)) throw new Error();
        report = data;
        redraw(focus);
        scan.querySelector("[data-scan-label]").textContent = t("重新扫描", "Scan again");
      } catch (_) {
        status.textContent = t("无法完成跨文件分析，请重试。", "Could not analyze the workspace. Try again.");
      } finally {
        scan.disabled = false;
      }
    };
    return {redraw, preview, close};
  }

  function render(impact, en, detail) {
    if (!impact) return "";
    const t = (zh, english) => en ? english : zh;
    const title = t("函数影响范围", "Function impact");
    const nodes = impact.nodes || [];
    const changed = nodes.filter((node) => has(change, node.status));
    const partial = impact.truncated
      ? `<span class="ri-partial">${t("仅展示部分结果", "Partial results")}</span>` : "";
    if (impact.status !== "ok" || !changed.length) {
      const message = impact.status === "invalid"
        ? t("无法解析原稿或候选稿，请检查 Python 语法。", "Check Python syntax in both versions.")
        : impact.status === "too_large"
          ? t("文件超出静态分析上限。", "File exceeds the static analysis limit.")
          : t("未识别到函数结构或逻辑变化。", "No function-level changes detected.");
      return `<div class="rev-muted ri-note"><strong>${title}</strong> · ${message} ${partial}</div>`;
    }
    const options = nodes.map((node, index) => has(change, node.status)
      ? `<option value="${index}">${escape(node.id)} · ${t(...change[node.status])}</option>` : "").join("");
    const select = changed.length > 1
      ? `<label class="ri-pick">${t("变更函数", "Changed functions")} · ${changed.length}
          <select class="rev-select">${options}</select></label>` : "";
    // Keep the selector self-contained across proposal switches without retaining old revisions.
    const model = `data-graph="${escape(JSON.stringify(impact))}"`;
    return `
      <section class="rev-card rev-impact" aria-label="${title}" data-en="${en ? 1 : 0}" ${model}>
        <div class="rev-card-head">
          <div class="rev-card-title">${window.VibeIcons?.svg("git-branch", { size: 14 }) || ""}${title} ${partial}</div>
          ${select}
        </div>
        <div class="ri-diagram" aria-live="polite">${graph(impact, nodes.indexOf(changed[0]), en)}</div>
        <div class="ri-problem" role="status"></div>
        <div class="rev-muted ri-note">${t("点击函数定位定义，跨文件节点可预览源码。", "Select a function to jump to its definition or preview another file.")}</div>
        ${workspaceControls(detail, changed[0].id, t)}
      </section>`;
  }

  function bind(root, onLine) {
    const card = root.querySelector(".rev-impact");
    if (!card) return;
    const select = card.querySelector("select");
    const en = card.dataset.en === "1";
    const model = JSON.parse(card.dataset.graph);
    const diagram = card.querySelector(".ri-diagram");
    const problem = card.querySelector(".ri-problem");
    const panel = card.querySelector(".ri-workspace");
    let selected = model.nodes.findIndex(node => has(change, node.status));
    const repaint = edges => { diagram.innerHTML = graph(model, selected, en, edges); };
    const workspace = panel && bindWorkspace(panel, en, repaint);
    if (select) {
      select.onchange = () => {
        problem.textContent = "";
        selected = Number(select.value);
        if (workspace) workspace.redraw(model.nodes[selected].id);
        else repaint([]);
      };
    }
    diagram.onclick = (event) => {
      const button = event.target.closest("button[data-line],button[data-external]");
      if (!button) return;
      problem.textContent = "";
      if (button.dataset.external != null) return workspace?.preview(button);
      workspace?.close();
      const shown = onLine(button.dataset.side, Number(button.dataset.line), button);
      problem.textContent = shown === false
        ? (card.dataset.en === "1" ? "This line is unavailable in the comparison." : "当前对照视图未提供该行。")
        : "";
    };
  }

  return { render, bind };
})();
