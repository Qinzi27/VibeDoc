// Local, read-only table views. Source rows stay in file order, even while sorting.
window.VibeTableExplorer = (function () {
  "use strict";
  const PAGE = 20;
  const t = (zh, en) => window.VibeI18n?.getLang() === "en" ? en : zh;

  function parseCsv(raw, separator = ",", sourceLines = null) {
    // A quoted field may contain line endings, doubled quotes and commas.
    // Bound both parsing and the number of controls created for very wide files.
    const rows = [];
    let row = [], field = "", quoted = false, closed = false, fields = 0;
    let line = 1, rowStart = 1;
    if (raw.length > 8000000) throw new RangeError();
    for (let i = raw.charCodeAt(0) === 0xfeff ? 1 : 0; i <= raw.length; i++) {
      const c = raw[i];
      // A record can span multiple physical lines. Keep optional Git links
      // aligned even when blank lines are skipped or a field contains CRLF.
      if (sourceLines && (c === "\r" || c === "\n" && raw[i-1] !== "\r")) line++;
      if (quoted) {
        if (c === undefined) throw new SyntaxError();
        if (c !== '"') field += c;
        else if (raw[i+1] === '"') { field += '"'; i++; }
        else { quoted = false; closed = true; }
      } else if (c === separator || c === "\n" || c === "\r" || c === undefined) {
        if (field || row.length || closed || c === separator) {
          if (++fields > 500000 || row.length >= 512 || rows.length > 100000) throw new RangeError();
          row.push(field);
          field = "";
          closed = false;
          if (c !== separator) { rows.push(row); sourceLines?.push(rowStart); row = []; }
        }
        if (c === "\r" && raw[i+1] === "\n") i++;
        if (c !== separator) rowStart = line;
      } else if (closed) {
        if (c !== " " && c !== "\t") throw new SyntaxError();
      } else if (c === '"' && !field) quoted = true;
      else field += c;
    }
    return rows;
  }

  function number(raw) {
    const s = (raw || "").trim();
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(s)) return null;
    return Number.isFinite(Number(s)) ? Number(s) : null;
  }

  function analyze([header = [], ...rows]) {
    const numeric = new Set();
    let width = header.length;
    for (const row of rows) {
      width = Math.max(width, row.length);
      row.forEach((v, i) => {
        if (!numeric.has(i) && number(v) !== null) numeric.add(i);
      });
    }
    const names = Array.from({length:width}, (_, i) => header[i]?.trim() || t("列 ", "Column ") + (i+1));
    // Prefer a distinguishing text field over repeated group names for bar labels.
    const sample = rows.slice(0, 100);
    let label = -1, best = 0;
    names.forEach((_, i) => {
      if (numeric.has(i)) return;
      const count = new Set(sample.map(r => r[i]?.trim()).filter(Boolean)).size;
      if (count > best) { best = count; label = i; }
    });
    return {rows, names, metrics: [...numeric].sort((a,b) => a-b), label};
  }

  function matching({rows, metrics}, query, column, descending) {
    const needle = query.trim().toLowerCase();
    const indexes = [];
    rows.forEach((row, i) => {
      if (!needle || row.some(cell => cell.toLowerCase().includes(needle))) indexes.push(i);
    });
    if (column < 0) return indexes;
    const collator = new Intl.Collator(undefined, {numeric:true, sensitivity:"base"});
    const isMetric = metrics.includes(column);
    const keys = rows.map(r => {
      const text = (r[column] || "").trim();
      return {text, n:isMetric ? number(text) : null};
    });
    return indexes.sort((i,j) => {
      const a = keys[i], b = keys[j];
      // Empty or non-numeric values always come after actual measurements.
      if (Boolean(a.text) !== Boolean(b.text)) return a.text ? -1 : 1;
      if ((a.n === null) !== (b.n === null)) return a.n === null ? 1 : -1;
      const order = a.n === null ? collator.compare(a.text, b.text) : a.n - b.n;
      return (descending ? -order : order) || i - j;
    });
  }

  function scale(rows, indexes, column) {
    let lo = 0, hi = 0, missing = 0;
    for (const i of indexes) {
      const value = number(rows[i][column]);
      if (value === null) { missing++; continue; }
      lo = Math.min(lo, value);
      hi = Math.max(hi, value);
    }
    // Normalize first to keep the span finite for very large signed values.
    const extent = Math.max(-lo, hi) || 1;
    const span = hi/extent - lo/extent || 1;
    const zero = -lo / extent / span * 100;
    const percent = value => value / extent / span * 100;
    return {zero, percent, missing};
  }

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  function button(text, action, cls = "") {
    const b = node("button", cls, text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  }

  function explore(host, cells, original, close) {
    const model = analyze(cells);
    const {names, rows, metrics} = model;
    const panel = node("section", "vte");
    // Prevent clicks in a chart or on a form label from opening the source editor.
    panel.addEventListener("click", e => e.stopPropagation());
    const top = node("div", "vte-tools");
    const modes = node("div", "vte-modes");
    const tableMode = button(t("表格", "Table"), () => switchView(false));
    const chartMode = button(t("条形图", "Bar chart"), () => switchView(true));
    modes.append(tableMode, chartMode);
    chartMode.disabled = !metrics.length;
    if (chartMode.disabled) chartMode.title = t("没有可绘制的数值", "No numeric values to plot");
    const summary = node("span", "vte-count", t(rows.length+" 行 · "+names.length+" 列", rows.length+" rows · "+names.length+" columns"));
    const edit = button(t("编辑原文", "Edit source"), () => {
      window.VibeDocHost?.openBlockEditorById(host.closest(".block-segment").dataset.segId);
    });
    top.append(modes, summary, edit);
    if (close) top.append(button(t("返回原表", "Original table"), () => {
      // Move the actual nodes back, preserving inline links and their handlers.
      clearPickedRow();
      for (const tr of original) body.append(tr);
      host.replaceChildren(table);
      close();
    }));

    const filters = node("div", "vte-tools");
    const search = node("input", "vte-search");
    search.type = "search";
    search.placeholder = t("搜索所有行", "Search all rows");
    search.setAttribute("aria-label", search.placeholder);
    search.addEventListener("input", refresh);
    function select(title, options, placeholder) {
      const control = node("select");
      control.setAttribute("aria-label", title);
      control.title = title;
      const add = (i, label) => {
        const opt = node("option", "", label);
        opt.value = String(i);
        control.append(opt);
      };
      if (placeholder) add(-1, placeholder);
      for (const i of options) add(i, names[i]);
      return control;
    }
    const columns = names.map((_,i) => i);
    const sort = select(t("排序列", "Sort column"), columns, t("原始顺序", "Source order"));
    sort.addEventListener("change", () => { descending = false; refresh(); });
    const direction = button("", () => { descending = !descending; refresh(); });
    const reset = button(t("重置", "Reset"), () => {
      sort.value = "-1";
      search.value = "";
      descending = false;
      label.value = String(model.label);
      metric.selectedIndex = 0;
      refresh();
    });
    filters.append(search, sort, direction, reset);

    const settings = node("div", "vte-tools vte-settings");
    const metric = select(t("数值列", "Value column"), metrics);
    const label = select(t("标签列", "Label column"), columns, t("行序号", "Row number"));
    label.value = String(model.label);
    for (const [caption, select] of [[t("标签", "Labels"),label],[t("数值", "Values"),metric]]) {
      const field = node("label", "", caption);
      field.append(select);
      settings.append(field);
      select.addEventListener("change", () => draw());
    }
    const missing = node("span", "vte-count");
    settings.append(missing);

    const scroll = node("div", "vte-scroll");
    const table = original ? host.querySelector("table") : node("table", "md-table");
    if (!original) {
      const tr = table.createTHead().insertRow();
      for (const name of names) tr.append(node("th", "", name));
    }
    const body = table.tBodies[0] || table.createTBody();
    scroll.append(table);
    const bars = node("div", "vte-bars");
    const empty = node("div", "vte-empty", t("没有匹配的行", "No matching rows"));
    const footer = node("div", "vte-tools vte-footer");
    const status = node("span", "vte-count");
    status.setAttribute("role", "status");
    const prev = button(t("上一页", "Previous"), () => go(page-1));
    const next = button(t("下一页", "Next"), () => go(page+1));
    const pageInput = node("input", "vte-page");
    pageInput.type = "number";
    pageInput.min = "1";
    pageInput.setAttribute("aria-label", t("页码", "Page"));
    pageInput.addEventListener("change", () => go(Number(pageInput.value)-1));
    const pages = node("span");
    footer.append(status, prev, pageInput, pages, next);
    panel.append(top, filters, settings, scroll, bars, empty, footer);
    host.replaceChildren(panel);

    let indexes, page = 0, chart = false, descending = false, picked = null;
    function clearPickedRow() {
      if (!picked) return;
      picked.classList.remove("vte-picked");
      picked.removeAttribute("tabindex");
      picked = null;
    }
    function switchView(value) {
      chart = value;
      draw();
    }
    function go(n) {
      page = Math.max(0, Math.min(Math.ceil(indexes.length/PAGE)-1, Math.floor(n)));
      draw();
      if (panel.getBoundingClientRect().top < 0) panel.scrollIntoView({block:"start"});
    }
    function refresh() {
      page = 0;
      direction.disabled = sort.value === "-1";
      direction.textContent = descending ? t("↓ 降序", "↓ Desc") : t("↑ 升序", "↑ Asc");
      indexes = matching(model, search.value, Number(sort.value), descending);
      draw();
    }
    function draw() {
      const total = indexes.length, start = page*PAGE, end = Math.min(start+PAGE,total);
      const count = Math.max(1, Math.ceil(total/PAGE));
      status.textContent = total ? (start+1)+"–"+end+" / "+total : "0 / 0";
      prev.disabled = !page;
      next.disabled = page+1 >= count;
      pageInput.value = String(page+1);
      pageInput.max = String(count);
      pages.textContent = "/ "+count;
      tableMode.setAttribute("aria-pressed", String(!chart));
      chartMode.setAttribute("aria-pressed", String(chart));
      scroll.hidden = chart;
      bars.hidden = !chart || !total;
      settings.hidden = !chart;
      empty.hidden = !!total;
      clearPickedRow();
      scroll.scrollTop = 0;
      bars.replaceChildren();
      body.replaceChildren();
      if (!chart) {
        for (const i of indexes.slice(start,end)) {
          if (original) body.append(original[i]);
          else {
            const tr = body.insertRow();
            for (const col of columns) tr.insertCell().textContent = rows[i][col] ?? "";
          }
        }
        return;
      }
      const col = Number(metric.value);
      const axis = scale(rows, indexes, col);
      missing.textContent = axis.missing ? t(axis.missing+" 行无数值", axis.missing+" without numbers") : "";
      bars.style.setProperty("--vte-zero", axis.zero+"%");
      for (let index = start; index < end; index++) {
        const i = indexes[index];
        const name = rows[i][Number(label.value)] || "#"+(i+1);
        const text = rows[i][col] || "—", value = number(text);
        const bar = button("", () => {
          switchView(false);
          picked = body.rows[index-start];
          picked.classList.add("vte-picked");
          picked.tabIndex = -1;
          picked.focus();
        }, "vte-bar");
        bar.title = name+" · "+names[col]+" "+text+" · "+t("查看此行", "View row");
        const track = node("span", "vte-track");
        if (value !== null) {
          const fill = node("span", value < 0 ? "vte-negative" : "");
          const length = axis.percent(value);
          fill.style.left = (axis.zero+Math.min(length,0))+"%";
          fill.style.width = Math.abs(length)+"%";
          track.append(fill);
        }
        bar.append(node("span", "vte-label", name), track, node("span", "vte-value", text));
        bars.append(bar);
      }
    }
    refresh();
  }

  function mount(root, segments) {
    const csv = root.querySelectorAll(".csv-table-card");
    if (csv.length) {
      const text = new Map(segments.map(s => [s.id, s.raw_text]));
      for (const host of csv) {
        if (host.querySelector(".vte, .vte-error")) continue;
        let cells;
        try {
          cells = parseCsv(text.get(host.dataset.segId) || "", host.dataset.format === "tsv" ? "\t" : ",");
        } catch (e) {
          host.prepend(node("div", "vte-error", e instanceof RangeError
            ? t("表格过大，仅显示文本预览。", "Large table. Showing a text preview.")
            : t("表格引号不完整，仅显示文本预览。", "Invalid quoting. Showing a text preview.")));
          continue;
        }
        if (cells.length) explore(host, cells);
      }
    }
    for (const host of root.querySelectorAll(".segment-md .md-table-wrap")) {
      if (host.querySelector(".vte, .vte-open")) continue;
      const table = host.querySelector(".md-table");
      if (!table?.tBodies[0]?.rows.length || !table.tHead) continue;
      const open = button(t("探索表格", "Explore table"), () => {
        const cells = Array.from(table.rows, tr => Array.from(tr.cells, cell => cell.textContent));
        explore(host, cells, Array.from(table.tBodies[0].rows), () => {
          host.prepend(open);
          open.focus();
        });
        host.querySelector(".vte-search").focus({preventScroll:true});
      }, "vte-open");
      host.prepend(open);
    }
  }

  return {mount, parseCsv, analyze, matching, scale};
})();
