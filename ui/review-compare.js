/* Read-only snapshots from a review proposal or the local Git comparison. */
window.VibeReviewCompare = (function () {
  const MAX_LINES = 50000, MAX_CHARS = 2000000, PAGE = 64, LINE_PREVIEW = 800;
  const panels = new WeakMap();
  let pending = null, serial = 0;

  const escape = text => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const icon = (name, fallback) => window.VibeIcons?.svg(name, { size: 14 }) || fallback;

  function snapshot(text) {
    if (typeof text !== "string" || text.length > MAX_CHARS) return null;
    // Match Python splitlines(), including empty lines and no phantom line at EOF.
    const lines = text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/, MAX_LINES + 2);
    const terminated = lines[lines.length - 1] === "";
    if (terminated) lines.pop();
    if (lines.length > MAX_LINES) return null;
    return { lines, terminated, edits: new Uint8Array(lines.length + 1) };
  }

  function compare(detail, t, git, preview, commits) {
    const before = snapshot(detail.base_text), after = snapshot(detail.candidate_text);
    if (!before || !after) return null;
    // Use the service's alignment, not a second diff algorithm. Two adjacent
    // runs of deletions and insertions share rows until one side runs out.
    const diff = detail.revision?.diff_payload?.diff_lines || [];
    if (!Array.isArray(diff) || diff.length > MAX_LINES * 4) return null;
    for (const line of diff) {
      const added = line.type === "add";
      if (!added && line.type !== "del") continue;
      const marks = (added ? after : before).edits;
      const n = added ? line.cand_line : line.orig_line;
      if (!Number.isInteger(n) || n < 1 || n >= marks.length) return null;
      marks[n] = line.in_lock ? 2 : 1;
    }
    const rows = [], changes = [], context = [];
    let a = 1, b = 1, removed = 0, added = 0, lastChange = -10;
    while (a <= before.lines.length || b <= after.lines.length) {
      const del = before.edits[a], add = after.edits[b];
      const matched = !del && !add;
      if (matched && before.lines[a - 1] !== after.lines[b - 1]) return null;
      const left = matched || del ? a++ : 0;
      const right = matched || add ? b++ : 0;
      const noLF = !before.terminated && left === before.lines.length;
      const noRF = !after.terminated && right === after.lines.length;
      const changed = !matched || noLF !== noRF;
      const index = rows.length;
      if (changed) {
        if (lastChange !== index - 1) changes.push(index);
        if (left) removed++;
        if (right) added++;
        // Include three context rows on either side, coalescing nearby ranges.
        const start = Math.max(index - 3, (context[context.length - 1] ?? -1) + 1);
        for (let i = start; i < index; i++) context.push(i);
        lastChange = index;
      }
      if (index - lastChange <= 3) context.push(index);
      rows.push({ left, right, changed, locked: del === 2 || add === 2, noLF, noRF });
    }
    return { before, after, rows, changes, context, t, git, preview, commits, removed, added, all: !changes.length,
      target: changes[0] ?? 0, side: "", serial: ++serial };
  }

  // Keep highlights and preview edges outside surrogate pairs.
  function boundary(str, i) {
    return /[\uDC00-\uDFFF]/.test(str[i] || "") ? i - 1 : i;
  }

  function highlight(left, right) {
    if (left == null || right == null || left === right) return [0, 0];
    let start = 0, end = 0;
    const min = Math.min(left.length, right.length);
    while (start < min && left[start] === right[start]) start++;
    while (end < min - start && left[left.length - end - 1] === right[right.length - end - 1]) end++;
    if (end && /[\uDC00-\uDFFF]/.test(left[left.length - end])) end--;
    return [boundary(left, start), end];
  }

  function renderRow(s, index) {
    const row = s.rows[index];
    const left = s.before.lines[row.left - 1], right = s.after.lines[row.right - 1];
    const [start, end] = highlight(left, right);
    function cell(side, number, text, noNewline) {
      if (!number) return '<div class="rv-pair-empty" aria-hidden="true"></div>';
      const edit = row.changed ? (side === "before" ? "del" : "add") : "";
      const active = index === s.target && (!s.side ? edit : s.side === side);
      const first = boundary(text, Math.min(Math.max(0, start - 60), Math.max(0, text.length - LINE_PREVIEW)));
      const last = boundary(text, Math.min(first + LINE_PREVIEW, text.length));
      const mid = Math.min(start, last), tail = Math.min(text.length - end, last);
      const code = left !== right && left != null && right != null && tail > mid
        ? escape(text.slice(first, mid)) + "<mark>" + escape(text.slice(mid, tail)) + "</mark>" + escape(text.slice(tail, last))
        : escape(text.slice(first, last));
      const eof = noNewline && edit ? `<small>${s.t("末尾无换行", "No final newline")}</small>` : "";
      const lock = edit && row.locked ? '<small class="rv-pair-lock">LOCK</small>' : "";
      return `<div class="rv-pair-cell ${edit} ${active ? "is-target" : ""}" data-${side}="${number}">
        <span class="rv-pair-num">${number}</span><span class="rv-pair-sign">${edit === "del" ? "−" : edit ? "+" : ""}</span>
        <div class="rv-pair-code">${first ? "…" : ""}${code}${last < text.length ? "…" : ""}${lock}${eof}</div>
      </div>`;
    }
    return `<div class="rv-pair-row">${cell("before", row.left, left, row.noLF)}${cell("after", row.right, right, row.noRF)}</div>`;
  }

  function contents(s) {
    const { t, git, rows, changes, target, all, context } = s;
    const count = all ? rows.length : context.length;
    const offset = all ? target : context.indexOf(target);
    const first = Math.floor(offset / PAGE) * PAGE, last = Math.min(first + PAGE, count);
    const index = pos => all ? pos : context[pos];
    const button = (action, label, html, disabled = false) =>
      `<button type="button" class="rev-btn rev-btn-xs" data-pair-action="${action}"
        title="${label}" aria-label="${label}" ${disabled ? "disabled" : ""}>${html}</button>`;
    const blocks = [], prev = changes.some(i => i < target), next = changes.some(i => i > target);
    function gap(n) {
      if (n > 0) blocks.push(`<div class="rv-pair-gap">${t(`已折叠 ${n} 行未改动内容`, `${n} unchanged line${n === 1 ? "" : "s"} hidden`)}</div>`);
    }
    let clipped = false;
    for (let pos = first; pos < last; pos++) {
      const i = index(pos), row = rows[i];
      gap(i - (pos ? index(pos - 1) : -1) - 1);
      clipped ||= s.before.lines[row.left - 1]?.length > LINE_PREVIEW || s.after.lines[row.right - 1]?.length > LINE_PREVIEW;
      blocks.push(renderRow(s, i));
    }
    if (!all && last === count) gap(rows.length - index(last - 1) - 1);
    const selected = changes.indexOf(target);
    const status = selected >= 0 ? t(`第 ${selected + 1} / ${changes.length} 处`, `Change ${selected + 1} of ${changes.length}`)
      : changes.length ? t(`共 ${changes.length} 处`, `${changes.length} changes`) : t("内容相同", "Identical text");
    const toggle = all ? t("仅看改动", "Changes only") : t("显示全文", "Full text");
    const [leftTitle, rightTitle] = s.preview
      ? [t("当前工作区 · 已保存", "Saved working tree"), t("待审查结果", "Proposed result")]
      : git && s.commits ? s.commits.map(id => t("提交", "Commit") + " · " + escape(id))
      : git ? [t("最近提交 · HEAD", "Last commit · HEAD"), t("工作区 · 已保存", "Working tree · Saved")]
      : [t("原始基线", "Before · Baseline"), t("提案候选稿", "After · Candidate")];
    const goBack = s.origin?.dataset?.preflight==="jump" ? t("返回架构预检","Back to preflight")
      : s.origin?.dataset?.contentJump ? t("返回内容对比", "Back to content")
      : git ? t("返回函数列表", "Back to functions") : t("返回调用图", "Back to graph");
    const lineNote = git ? t("超长行只显示部分内容。", "Long lines are shortened here.")
      : t("超长行只显示部分内容，完整文本见统一差异。", "Long lines are shortened here. See the unified diff for full text.");
    return `
      <div class="rev-card-head">
        <div class="rev-card-title">${icon("columns", "")}${t("修改前后对照", "Side-by-side comparison")}</div>
        <div class="rv-pair-actions">
          ${s.origin ? button("graph", goBack, icon("arrow-up", "↑") + goBack) : ""}
          ${changes.length && context.length !== rows.length ? button("toggle", toggle, toggle) : ""}
          <span class="rev-muted" role="status">${status}</span>
          ${changes.length ? button("prev", t("上一处改动", "Previous change"), icon("chevron-up", "↑"), !prev)
            + button("next", t("下一处改动", "Next change"), icon("chevron-down", "↓"), !next) : ""}
        </div>
      </div>
      <div class="rv-pair-frame">
        <div class="rv-pair-row rv-pair-labels">
          <div>${leftTitle}<b>−${s.removed}</b></div>
          <div>${rightTitle}<b>+${s.added}</b></div>
        </div>
        <div class="rv-pair-scroll" tabindex="0" role="region" aria-label="${t("逐行对照", "Compared lines")}">${blocks.join("")}</div>
      </div>
      ${clipped ? `<div class="rev-muted rv-pair-note">${lineNote}</div>` : ""}
      ${count > PAGE ? `<div class="rv-pair-pages">
        ${button("back", t("上一页", "Previous page"), icon("chevron-left", "←"), !first)}
        <span class="rev-muted">${first / PAGE + 1} / ${Math.ceil(count / PAGE)}</span>
        ${button("more", t("下一页", "Next page"), icon("chevron-right", "→"), last === count)}
      </div>` : ""}`;
  }

  function render(detail, english, options = {}) {
    const t = (zh, en) => english ? en : zh;
    const preview = options.preview === true;
    const git = preview || options.git === true;
    pending = compare(detail, t, git, preview, options.commits);
    if (!pending) return `<div class="rev-card rev-muted">${git
      ? t("无法在此视图中对齐这两份文件。", "The files cannot be aligned in this view.")
      : t("无法安全对齐这份快照，请查看统一差异。", "The snapshots cannot be aligned in this view. Open the unified diff.")}</div>`;
    return `<section class="rev-card rv-pair" data-pair-id="${pending.serial}">${contents(pending)}</section>`;
  }

  function update(panel, s, action) {
    panel.innerHTML = contents(s);
    const control = action && panel.querySelector(`[data-pair-action="${action}"]:not(:disabled)`);
    (control || panel.querySelector(".rv-pair-scroll")).focus({ preventScroll: true });
    panel.querySelector(".is-target")?.scrollIntoView({ block: action ? "nearest" : "center", inline: "nearest" });
  }

  function bind(root) {
    const panel = root.querySelector("[data-pair-id]");
    if (!panel || !pending || panel.dataset.pairId !== String(pending.serial)) return;
    const s = pending;
    pending = null;
    panels.set(panel, s);
    panel.addEventListener("click", event => {
      const btn = event.target.closest("[data-pair-action]");
      if (!btn || btn.disabled) return;
      const action = btn.dataset.pairAction;
      if (action === "graph") {
        const target = s.origin?.isConnected && s.origin.getClientRects().length
          ? s.origin : root.querySelector(s.origin?.dataset?.preflight==="jump" ? '[data-preflight="toggle"]'
            : s.origin?.dataset?.contentJump ? ".gcd summary"
            : s.git ? ".pm-git-functions summary" : ".ri-focus .ri-link");
        target?.focus({ preventScroll: true });
        target?.scrollIntoView({ block: "center", inline: "nearest" });
        return;
      } else if (action === "toggle") {
        s.all = !s.all;
        if (!s.all && !s.context.includes(s.target)) {
          s.target = s.changes.find(i => i >= s.target) ?? s.changes[s.changes.length - 1];
        }
      } else if (action === "prev" || action === "next") {
        s.target = action === "prev" ? s.changes.filter(i => i < s.target).pop() : s.changes.find(i => i > s.target);
      } else {
        const current = s.all ? s.target : s.context.indexOf(s.target);
        const page = Math.floor(current / PAGE) + (action === "more" ? 1 : -1);
        s.target = s.all ? page * PAGE : s.context[page * PAGE];
      }
      s.side = "";
      update(panel, s, action);
    });
  }

  function focusLine(root, side, line, origin) {
    const panel = root.querySelector("[data-pair-id]");
    const s = panels.get(panel);
    if (!s || !["before", "after"].includes(side) || !Number.isInteger(line) || line < 1) return false;
    const index = s.rows.findIndex(r => (side === "before" ? r.left : r.right) === line);
    if (index < 0) return false;
    if (!s.context.includes(index)) s.all = true;
    s.target = index;
    s.side = side;
    s.origin = origin;
    update(panel, s);
    return true;
  }

  return { render, bind, focusLine };
})();
