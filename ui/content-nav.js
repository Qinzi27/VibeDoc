/* Navigation works on the editor's snapshot. All writes stay with the editor. */
window.VibeContentNav = (function () {
  const txt = (zh, en) => window.VibeI18n?.getLang() === "en" ? en : zh;
  const esc = s => window.VibeRendererRegistry.escapeHtml(String(s));
  const icon = (name, size = 13) => window.VibeIcons?.svg(name, {size}) || "";
  const names = {
    heading: ["章节", "Headings", "list-tree"], symbol: ["符号", "Symbols", "braces"],
    task: ["任务", "Tasks", "check-circle"], code: ["代码块", "Code", "code"],
    table: ["表格", "Tables", "database"], ai: ["AI 区块", "AI blocks", "tag"]
  };
  const name = type => txt(...names[type]);
  const label = item => item.type === "ai" ? `@AI:${item.tag}  ${item.title}` : item.title;
  const range = item => `L${item.line}` + (item.endLine > item.line ? `–${item.endLine}` : "");

  // Consecutive, non-overlapping intervals. Group dense files into at most 24 targets.
  function ribbon(items, lineCount) {
    const stops = items.filter(item => item.type === "heading");
    if (!stops.length) stops.push(...items.filter(i => i.type === "symbol" || i.type === "ai"));
    if (stops.length < 2) return "";
    const step = Math.ceil(stops.length / 24), bands = [];
    for (let i = 0; i < stops.length; i += step) {
      const first = stops[i], endLine = (stops[i + step]?.line || lineCount + 1) - 1;
      const extra = Math.min(stops.length - i, step) - 1;
      const title = label(first) + (extra ? " +" + extra : "");
      const tip = esc(`${range({line: first.line, endLine})} · ${title}`);
      const size = Math.max(1, endLine - first.line + 1);
      bands.push(`<button type="button" class="cn-band" data-cn-go="${first.line}" title="${tip}" aria-label="${tip}"
        style="flex-grow:${size}"><span>${esc(title)}</span></button>`);
    }
    return `<div class="cn-ribbon" role="group" aria-label="${txt("各段行数分布", "Source lines by section")}">${bands.join("")}</div>`;
  }

  function taskControl(item) {
    const action = item.done ? txt("标记为未完成", "Mark open") : txt("标记为完成", "Mark done");
    const tip = esc(`${action} · ${item.title}`);
    return `<button type="button" data-cn-task="${item.line}" role="checkbox" aria-checked="${item.done}" title="${tip}" aria-label="${tip}" class="md-checkbox${item.done ? " checked" : ""}">${item.done ? icon("check", 12) : ""}</button>`;
  }

  function create(canvas, outline, onTask, onJump) {
    const pane = document.getElementById("content-nav");
    const badge = document.getElementById("sidebar-outline-count");
    const strip = document.createElement("nav");
    strip.className = "cn-strip";
    let path = null, workspace = null, items = [], byLine = new Map(), counts = {};
    let query = "", filter = "all", selected = 0, limit = 120;
    let traditional = false, busy = false, manual = false;
    const folded = new Set();

    function countsView(index, staged) {
      const groups = Object.keys(names).filter(k => counts[k]);
      const summaries = groups.map(type => {
        const n = counts[type];
        const total = type === "task" ? `${counts.done}/${n}` : n;
        const progress = type === "task"
          ? `<progress value="${counts.done}" max="${n}" aria-label="${txt("已完成任务", "Completed tasks")}"></progress>` : "";
        return `<button type="button" data-cn-open="${type}">${icon(names[type][2])}${name(type)} <b>${total}</b>${progress}</button>`;
      }).join("");
      strip.setAttribute("aria-label", txt("内容导航", "Content navigator"));
      strip.innerHTML = `<div class="cn-summary">
        <button type="button" class="cn-open" data-cn-open="all">${icon("compass", 15)}${txt("内容导航", "Contents")}</button>
        ${summaries}
        ${staged ? `<span class="cn-draft">${txt("任务更改待保存", "Unsaved tasks")}</span>` : ""}
        ${index.truncated ? `<span class="cn-draft">${txt("仅部分索引", "Partial index")}</span>` : ""}
      </div>${index.truncated ? "" : ribbon(items, index.lineCount)}`;
      if (strip.parentNode !== canvas) canvas.prepend(strip);
    }

    function renderPane(truncated) {
      const categories = Object.keys(names).filter(type => counts[type]).map(type =>
        `<option value="${type}">${name(type)} (${counts[type]})</option>`).join("");
      const tasks = counts.task ? `<option value="todo">${txt("未完成", "Open")} (${counts.task - counts.done})</option>
        <option value="done">${txt("已完成", "Done")} (${counts.done})</option>` : "";
      const hint = txt("标题或 L 行号", "Title or L number");
      pane.innerHTML = `<div class="cn-switch">
          <button type="button" data-cn-mode="index">${icon("list-tree")}${txt("内容", "Contents")}</button>
          <button type="button" data-cn-mode="flow">${icon("flowchart")}${txt("流程节点", "Flow nodes")}</button>
        </div>
        <div class="cn-tools">
          <label>${icon("search")}<input type="search" placeholder="${hint}" aria-label="${hint}" autocomplete="off" spellcheck="false"></label>
          <select aria-label="${txt("筛选类型", "Filter by type")}"><option value="all">${txt("全部", "All")}</option>${categories}${tasks}</select>
        </div>
        <div class="cn-info" role="status"></div>
        ${truncated ? `<div class="cn-note">${txt("达到索引上限，结果不完整", "Index limit reached. Partial results.")}</div>` : ""}
        <div class="cn-list"></div>`;
      pane.querySelector("input").value = query;
      pane.querySelector("select").value = filter;
      switchView();
      renderList();
    }

    function switchView() {
      pane.classList.toggle("cn-flow", traditional);
      outline.hidden = !traditional;
      const count = traditional ? counts.flow : items.length;
      if (badge) badge.textContent = count ? String(count) : "";
      pane.querySelectorAll("[data-cn-mode]").forEach(el =>
        el.setAttribute("aria-pressed", String((el.dataset.cnMode === "flow") === traditional)));
    }

    function renderList() {
      const list = pane.querySelector(".cn-list");
      if (!list) return;
      const term = query.trim().toLowerCase();
      const line = /^l\d+$/.test(term) ? Number(term.slice(1)) : 0;
      const tree = !term && filter === "all";
      let skip = 0, hits = 0;
      const rows = [];
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (tree && item.line <= skip) continue;
        const {type, level, done} = item;
        if (filter === "todo" || filter === "done") {
          if (type !== "task" || done !== (filter === "done")) continue;
        } else if (filter !== "all" && type !== filter) continue;
        if (term && !(line ? item.line === line : label(item).toLowerCase().includes(term))) continue;
        const fold = tree && type === "heading" && items[i+1]?.line <= item.endLine;
        const collapsed = fold && folded.has(item.line);
        if (collapsed) skip = item.endLine;
        if (++hits > limit) continue;
        const glyph = type === "heading" ? "H" + level : icon(names[type][2]);
        const toggle = fold
          ? `<button type="button" data-cn-fold="${item.line}" aria-expanded="${!collapsed}" aria-label="${txt("折叠或展开", "Toggle section")} ${esc(item.title)}">${icon(collapsed ? "chevron-right" : "chevron-down")}</button>`
          : `<span class="cn-glyph">${glyph}</span>`;
        const title = esc(label(item));
        const marker = type === "task" ? taskControl(item) : toggle;
        const jump = txt("查看源码", "Go to source");
        rows.push(`<div class="cn-row cn-${type}${done ? " cn-done" : ""}" style="padding-left:${tree ? Math.max(0, Math.min(5, level - 1)) * 9 : 0}px">
          ${marker}
          <button type="button" data-cn-go="${item.line}" title="${title} · ${range(item)}" aria-current="${item.line === selected}">${title}</button>
          <button type="button" data-cn-source="${item.line}" aria-label="${jump} L${item.line}" title="${jump} · ${range(item)}">L${item.line}</button>
        </div>`);
      }
      if (hits > limit) rows.push(`<button class="cn-more" type="button" data-cn-more>${txt("显示更多", "Show more")} (+${Math.min(120, hits - limit)})</button>`);
      if (!hits) rows.push(`<button class="cn-more" type="button" data-cn-open="all">${txt("没有匹配项，清除筛选", "No matches. Clear filters")}</button>`);
      list.innerHTML = rows.join("");
      pane.querySelector(".cn-info").textContent = txt(`${hits} 项 · 点行号查看源码`, `${hits} items · Line numbers open source`);
      syncDisabled();
    }

    function syncDisabled() {
      for (const root of [pane, canvas]) {
        root.querySelectorAll("[data-cn-task], [data-cn-source]").forEach(btn => { btn.disabled = manual || busy; });
        root.querySelectorAll("[data-cn-go]").forEach(btn => { btn.disabled = manual; });
      }
      const info = pane.querySelector(".cn-info");
      if (info && manual) info.textContent = txt("请先保存源码草稿", "Save your source draft first");
    }

    function setBusy(nextBusy, nextManual) {
      if (busy === nextBusy && manual === nextManual) return;
      const unlock = manual && !nextManual;
      busy = nextBusy;
      manual = nextManual;
      if (unlock) renderList();
      else syncDisabled();
    }

    function clear() {
      path = null;
      items = [];
      byLine.clear();
      strip.remove();
      pane.replaceChildren();
      pane.hidden = true;
      outline.hidden = false;
      if (badge) badge.textContent = "";
    }

    function update(file, raw, parsed, staged, scope) {
      const index = window.VibeContentIndex.build(file, raw, parsed);
      const same = path === file && workspace === scope;
      const scroll = same ? pane.querySelector(".cn-list")?.scrollTop || 0 : 0;
      if (!same) {
        path = file;
        workspace = scope;
        folded.clear();
        query = "";
        filter = "all";
        selected = 0;
        limit = 120;
      }
      items = index.items;
      byLine = new Map(items.map(i => [i.line, i]));
      counts = {flow: parsed.flowchart?.nodes?.length || 0, done: 0};
      for (const item of items) {
        counts[item.type] = (counts[item.type] || 0) + 1;
        if (item.type === "task" && item.done) counts.done++;
      }
      if (!items.length && !index.truncated) {
        clear();
        if (badge && counts.flow) badge.textContent = String(counts.flow);
        return;
      }
      if (!counts[filter === "todo" || filter === "done" ? "task" : filter]) filter = "all";
      countsView(index, staged);
      canvas.querySelectorAll(".md-task-li[data-content-line]").forEach(row => {
        const item = byLine.get(Number(row.dataset.contentLine));
        if (item?.type !== "task") return;
        row.classList.toggle("md-task-done", item.done);
        const box = row.querySelector(".md-checkbox");
        if (box && box.getAttribute("aria-checked") !== String(item.done)) box.outerHTML = taskControl(item);
      });
      pane.hidden = false;
      renderPane(index.truncated);
      pane.querySelector(".cn-list").scrollTop = scroll;
    }

    function open(type = "all") {
      window.VibeLayout?.setLeftView("outline");
      if (pane.hidden) return;
      traditional = false;
      filter = type;
      query = "";
      folded.clear();
      limit = 120;
      switchView();
      pane.querySelector("select").value = filter;
      const input = pane.querySelector("input");
      input.value = "";
      renderList();
      pane.querySelector(".cn-list").scrollTop = 0;
      input.focus();
    }

    function handleClick(event) {
      const button = event.target.closest("button");
      if (!button || button.disabled) return;
      const data = button.dataset;
      if (data.cnOpen) return open(data.cnOpen);
      if (data.cnMode) {
        traditional = data.cnMode === "flow";
        switchView();
        return;
      }
      if (data.cnMore !== undefined) {
        limit += 120;
        renderList();
        return;
      }
      const line = Number(data.cnGo || data.cnSource || data.cnTask || data.cnFold);
      const item = byLine.get(line);
      if (!item) return;
      if (data.cnTask) {
        const root = pane.contains(button) ? pane : canvas;
        onTask(item);
        const next = root.querySelector(`[data-cn-task="${line}"]`) || root.querySelector("select");
        next?.focus({preventScroll:true});
      } else if (data.cnFold) {
        if (folded.has(line)) folded.delete(line);
        else folded.add(line);
        renderList();
        pane.querySelector(`[data-cn-fold="${line}"]`)?.focus({preventScroll:true});
      } else {
        selected = line;
        pane.querySelectorAll("[data-cn-go]").forEach(btn => btn.setAttribute("aria-current", String(Number(btn.dataset.cnGo) === line)));
        onJump(item, Boolean(data.cnSource));
      }
    }

    canvas.addEventListener("click", handleClick);
    pane.addEventListener("click", handleClick);
    pane.addEventListener("input", event => {
      if (event.target.type !== "search") return;
      query = event.target.value;
      limit = 120;
      renderList();
      pane.querySelector(".cn-list").scrollTop = 0;
    });
    pane.addEventListener("change", event => {
      if (event.target.tagName !== "SELECT") return;
      filter = event.target.value;
      limit = 120;
      renderList();
      pane.querySelector(".cn-list").scrollTop = 0;
    });
    pane.addEventListener("keydown", event => {
      if (event.key === "Enter" && event.target.type === "search" && !event.isComposing) {
        event.preventDefault();
        pane.querySelector("[data-cn-go]")?.click();
      }
    });
    return { update, open, clear, setBusy };
  }
  return { create };
})();
