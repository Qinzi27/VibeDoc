/* Read-only content views derived from the exact pair of Git snapshots.
   No editor state or second fetch, including for historical comparisons. */
window.VibeGitContentDiff = (function () {
  "use strict";
  const MAX_TABLES = 16, PAGE = 12;
  const supports = path => /\.(md|markdown|mdx|mdc|csv|tsv)$/i.test(path);

  // Compare the order of common items only. Inserting a section or a row
  // before existing ones must not report a move for every following item.
  function pair(a, b, key) {
    const left = new Map(a.map((v, i) => [key(v, i), v]));
    const right = new Map(b.map((v, i) => [key(v, i), v]));
    const common = [...left.keys()].filter(k => right.has(k));
    let index = 0;
    const result = [];
    for (const [k, after] of right) {
      const before = left.get(k);
      result.push({before, after, moved: !!before && common[index++] !== k});
    }
    for (const [k, before] of left) if (!right.has(k)) result.push({before});
    return result;
  }

  function pipeRow(raw) {
    const row = [];
    let field = "";
    const line = raw.trim();
    for (let i = 1; i < line.length; i++) {
      if (line[i] === "|") {
        row.push(field.trim());
        if (row.length > 512) throw new RangeError();
        field = "";
      } else if (line[i] === "\\" && line[i+1] === "|") field += line[++i];
      else field += line[i];
    }
    return row;
  }

  function documentParts(path, text, edits, ids) {
    const {items, truncated} = window.VibeContentIndex.build(path, text);
    if (truncated) throw new RangeError();
    const lines = text.split(/\r\n?|\n/);
    if (lines[lines.length-1] === "") lines.pop();
    const sections = [], headings = [], counts = new Map();
    let section = {key:0, line:1, title:"", tables:[]};
    function finish(end) {
      if (end < section.line) return;
      // Each section owns its direct text only. Nested headings start a new
      // section, so a changed paragraph is counted once.
      section.text = lines.slice(section.line - 1, end).join("\n");
      section.paragraphs = [];
      let block = [];
      for (let line = section.line; line <= end + 1; line++) {
        const raw = lines[line - 1];
        if (line <= end && raw.trim()) {
          if (edits.has(line)) block.push({line, raw});
        } else if (block.length) {
          section.paragraphs.push({line:block[0].line, text:block.map(r => r.raw).join("\n")});
          block = [];
        }
      }
      sections.push(section);
    }
    for (const item of items) {
      if (item.type === "heading") {
        finish(item.line - 1);
        while (headings.length && headings[headings.length-1].level >= item.level) headings.pop();
        const name = JSON.stringify([headings.at(-1)?.key, item.level, item.title]);
        const ordinal = (counts.get(name) || 0) + 1;
        counts.set(name, ordinal);
        const id = name + ordinal;
        if (!ids.has(id)) ids.set(id, ids.size + 1);
        const title = item.title + (ordinal > 1 ? " · " + ordinal : "");
        headings.push({key:ids.get(id), title, level:item.level});
        section = {key:ids.get(id), line:item.line, title:headings.map(h => h.title).join(" › "), tables:[]};
      } else if (item.type === "table") {
        section.tables.push({line:item.line, raw:lines.slice(item.line - 1, item.endLine).join("\n")});
      }
    }
    finish(lines.length);
    return sections;
  }

  function sheet(table, delimiter) {
    if (!table) return {header:[], rows:[]};
    const lines = [];
    let data;
    if (delimiter) data = window.VibeTableExplorer.parseCsv(table.raw, delimiter, lines);
    else {
      data = table.raw.split("\n").filter((_,i) => i !== 1).map((row, i) => {
        lines.push(table.line + i + (i ? 1 : 0));
        return pipeRow(row);
      });
    }
    const [header = [], ...body] = data;
    // Reject ragged records instead of silently dropping unlabelled cells.
    if (body.some(row => row.length !== header.length)) throw new SyntaxError();
    if (header.length > 128 || data.length * header.length > 180000) throw new RangeError();
    return {header, line:lines[0], rows:body.map((cells, i) => ({cells, line:lines[i+1]}))};
  }

  const unique = values => values.every(v => v.trim()) && new Set(values).size === values.length;
  function tableModel(left, right) {
    const named = unique(left.header) && unique(right.header);
    const columns = s => s.header.map((name,i) => ({name, i}));
    const cols = pair(columns(left), columns(right), (col,i) => named ? col.name : i);
    const keys = [];
    const eligible = (sheet, col) => col && unique(sheet.rows.map(row => row.cells[col.i]));
    if (left.rows.length && right.rows.length) cols.forEach((c,i) => {
      if (eligible(left, c.before) && eligible(right, c.after)) keys.push(i);
    });
    function changes(id) {
      const key = keys.includes(id) ? cols[id] : null;
      const rows = key ? pair(
        left.rows.map(row => ({...row, key:row.cells[key.before.i]})),
        right.rows.map(row => ({...row, key:row.cells[key.after.i]})), row => row.key)
        : pair(left.rows, right.rows, (_,i) => i);
      const counts = {added:0, removed:0, modified:0, cells:0, moved:0};
      const shown = [];
      for (const row of rows) {
        const {before, after, moved} = row;
        if (!before) row.status = "added";
        else if (!after) row.status = "removed";
        else {
          if (moved) counts.moved++;
          const n = cols.reduce((sum,c) => sum + Number(before.cells[c.before?.i] !== after.cells[c.after?.i]), 0);
          counts.cells += n;
          if (n) row.status = "modified";
          else if (!moved) continue;
        }
        if (row.status) counts[row.status]++;
        shown.push(row);
      }
      return {shown, counts};
    }
    return {left, right, named, cols, keys, changes};
  }

  function analyze(path, detail) {
    const {base_text:a, candidate_text:b} = detail;
    // ReviewCompare uses Python splitlines coordinates. Do not expose incorrect
    // links for input containing other Unicode line boundaries.
    const invalid = s => typeof s !== "string" || s.length > 2000000 || /[\v\f\x1c-\x1e\x85\u2028\u2029]/.test(s);
    if (invalid(a) || invalid(b)) throw new RangeError();
    const sections = [], tables = [];
    let skipped = 0;
    if (/\.(csv|tsv)$/i.test(path)) {
      const sep = /\.csv$/i.test(path) ? "," : "\t";
      tables.push({title:sep === "," ? "CSV" : "TSV", model:tableModel(sheet({raw:a},sep), sheet({raw:b},sep))});
    } else {
      const ids = new Map(), old = new Set(), fresh = new Set();
      for (const e of detail.revision?.diff_payload?.diff_lines || []) {
        if (e.type === "del") old.add(e.orig_line);
        if (e.type === "add") fresh.add(e.cand_line);
      }
      const left = documentParts(path,a,old,ids), right = documentParts(path,b,fresh,ids);
      for (const {before,after,moved} of pair(left,right,s => s.key)) {
        const title = (after || before).title;
        const status = !before ? "added" : !after ? "removed" : before.text !== after.text ? "modified" : "";
        if (!status && !moved) continue;
        sections.push({title, before, after, status, moved});
        const x = before?.tables || [], y = after?.tables || [];
        for (let i = 0; i < Math.max(x.length,y.length); i++) {
          if (x[i]?.raw === y[i]?.raw) continue;
          if (tables.length >= MAX_TABLES) { skipped++; continue; }
          try {
            tables.push({title, index:i+1, model:tableModel(sheet(x[i]),sheet(y[i]))});
          } catch (_) { skipped++; }
        }
      }
    }
    return {sections, tables, skipped};
  }

  function create(path, detail, {esc, tag, t, labels, preview}) {
    if (!supports(path)) return null;
    const note = s => '<p class="mdiff-note mdiff-warn">' + s + '</p>';
    let data;
    try { data = analyze(path,detail); }
    catch (err) {
      return {html:note(err instanceof SyntaxError
        ? t("表格引号或列数不一致，请查看逐行对照。","Inconsistent quotes or row widths. See the line comparison.")
        : t("此文件超出内容对比范围，请查看逐行对照。","Outside the content preview limits. See the line comparison."))};
    }
    const {sections, tables, skipped} = data;
    const boundary = (s,n) => /[\uDC00-\uDFFF]/.test(s[n] || "") ? n-1 : n;
    const text = (s, n=160) => esc(s.length > n ? s.slice(0,boundary(s,n))+"…" : s);
    const jump = (side,line) => {
      if (!line) return "";
      const title = labels[side==="before" ? 0 : 1];
      return `<button type="button" data-git-side="${side}" data-line="${line}" data-content-jump="1" ${preview?"data-preview-line":""}
        aria-label="${esc(title)} L${line}">L${line}</button>`;
    };
    const mark = r => (r.status ? tag(r.status) : "") +
      (r.moved ? `<span class="mdiff-tag mdiff-same">${t("移位","Moved")}</span>` : "");
    const untitled = t("正文","Body");
    const pages = (page,total) => total <= PAGE ? "" : `<div class="gcd-pages">
      <button type="button" data-gcd-step="-1" ${page ? "" : "disabled"}>${t("上一页","Previous")}</button>
      <span aria-live="polite">${page+1} / ${Math.ceil(total/PAGE)}</span>
      <button type="button" data-gcd-step="1" ${(page+1)*PAGE >= total ? "disabled" : ""}>${t("下一页","Next")}</button></div>`;
    const parts = [];
    function part(title, controls, content) {
      const i = parts.length;
      parts.push(content);
      return `<details open class="gcd" data-gcd="${i}"><summary>${title}</summary>${controls}
        <div class="gcd-page">${content(0)}</div></details>`;
    }
    function paragraphs(section, side, offset=0) {
      if (!section) return "<div></div>";
      const {line,paragraphs:p} = section;
      return `<div>${offset ? "" : jump(side,line)}
        ${p.slice(offset,offset+3).map(row => `<p>${row.line === line ? "" : jump(side,row.line)}<bdi>${text(row.text,220)}</bdi></p>`).join("")}</div>`;
    }
    const blockCount = s => Math.max(s.before?.paragraphs.length || 0, s.after?.paragraphs.length || 0);
    const blocks = (s, offset) => `<div class="gcd-split">${paragraphs(s.before,"before",offset)}${paragraphs(s.after,"after",offset)}</div>`;
    let html = "";
    if (sections.length) html += part(t("章节与段落","Sections & paragraphs")+" · "+sections.length,
      `<div class="gcd-split gcd-head"><span>${esc(labels[0])}</span><span>${esc(labels[1])}</span></div>`, page =>
      `<div class="gcd-scroll" tabindex="0">${sections.slice(page*PAGE,(page+1)*PAGE).map((s,i) =>
        `<div class="gcd-title">${mark(s)}<bdi>${esc(s.title || untitled)}</bdi></div>
          ${blocks(s,0)}${blockCount(s)>3 ? `<button type="button" data-gcd-more="${page*PAGE+i}" data-offset="3">${t("查看更多段落","Show more paragraphs")}</button>` : ""}`).join("")}</div>`+
        pages(page,sections.length));
    for (const {title, index, model} of tables) {
      const {left, right, cols, named, keys} = model;
      const name = c => text(c.name || "#"+(c.i+1),64);
      // Default to the first column only when unambiguous on both sides.
      // A user can explicitly choose another unique key or match by position.
      const selected = keys.find(i => cols[i].before.i===0) ?? -1;
      const label = t("行匹配","Match rows");
      const options = [-1,...keys].map(i =>
        `<option value="${i}" ${i===selected?"selected":""}>${i===-1 ? t("按行序","By position")
          : "#"+(cols[i].after.i+1)+" · "+name(cols[i].after)}</option>`).join("");
      const controls = `<div class="gcd-tools"><label>${label} <select ${keys.length?"":"disabled"}>${options}</select></label>
        <span>${esc(labels[0])} ${jump("before",left.line)} → ${esc(labels[1])} ${jump("after",right.line)}</span></div>`+
        (named?"":note(t("表头为空或重名，按列序匹配。","Blank or duplicate headers. Comparing columns by position.")));
      function difference(a,b) {
        if (a === b) return a === undefined ? "—" : a === "" ? '""' : text(a);
        // Keep a late edit visible even when two long values share a prefix.
        let common = 0;
        if (a && b) while (common < a.length && a[common] === b[common]) common++;
        const start = boundary(a || "", Math.max(0, common - 45));
        const excerpt = v => v == null ? "—" : v === "" ? '""' : (start ? "…" : "") + text(v.slice(start));
        return `<del>${excerpt(a)}</del><ins>${excerpt(b)}</ins>`;
      }
      const header = cols.map(c => `<th scope="col">${c.moved ? "↔ " : ""}${difference(c.before?.name,c.after?.name)}</th>`).join("");
      let id = selected, result = model.changes(id);
      const render = (page, key=id) => {
        if (id !== key) { id=key; result=model.changes(key); }
        const {shown, counts:n} = result;
        const stats = t(`新增 ${n.added} 行 · 删除 ${n.removed} 行 · 修改 ${n.modified} 行 / ${n.cells} 个单元格 · 移位 ${n.moved} 行`,
          `Rows  +${n.added}  −${n.removed}  ·  ${n.modified} edited / ${n.cells} changed ${n.cells===1?"cell":"cells"}  ·  ${n.moved} moved`);
        const rows = shown.slice(page*PAGE,(page+1)*PAGE).map(row => {
          const {before,after} = row;
          return `<tr><th scope="row">${mark(row)}<div>${jump("before",before?.line)} → ${jump("after",after?.line)}</div></th>
            ${cols.map(c => {
              const a = before?.cells[c.before?.i], b = after?.cells[c.after?.i];
              return `<td>${difference(a,b)}</td>`;
            }).join("")}</tr>`;
        }).join("");
        return `<div class="gcd-stats" role="status">${stats}</div><div class="gcd-scroll" tabindex="0">
          <table><thead><tr><th scope="col">${t("原文行号","Source lines")}</th>${header}</tr></thead>
          <tbody>${rows}</tbody></table></div>`+pages(page,shown.length);
      };
      html += part(t("表格对比","Table diff")+" · "+esc(title || untitled)+(index ? " #"+index : ""), controls, render);
    }
    if (skipped) html += note(t(`另有 ${skipped} 个表格超出范围或列数不一致，请查看逐行对照。`,
      `${skipped} additional tables exceed limits or have uneven widths. See the line comparison.`));
    const bind = root => {
      if (!parts.length) return;
      root.querySelectorAll("[data-gcd]").forEach(part => {
        let page = 0;
        const draw = parts[Number(part.dataset.gcd)], slot = part.querySelector(".gcd-page");
        part.querySelector("select")?.addEventListener("change", e => {
          page = 0;
          slot.innerHTML = draw(page,Number(e.target.value));
        });
        part.addEventListener("click", e => {
          const more = e.target.closest("button[data-gcd-more]");
          if (more) {
            const s = sections[Number(more.dataset.gcdMore)], offset = Number(more.dataset.offset);
            more.insertAdjacentHTML("beforebegin",blocks(s,offset));
            const first = more.previousElementSibling.querySelector("button");
            if (offset + 3 >= blockCount(s)) more.remove();
            else more.dataset.offset = String(offset+3);
            first?.focus();
            return;
          }
          const btn = e.target.closest("button[data-gcd-step]");
          if (!btn || btn.disabled) return;
          page += Number(btn.dataset.gcdStep);
          slot.innerHTML = draw(page);
          const next = slot.querySelector(`button[data-gcd-step="${btn.dataset.gcdStep}"]:enabled`);
          (next || slot.querySelector(".gcd-scroll")).focus({preventScroll:true});
        });
      });
    };
    return {html,bind};
  }

  return {supports, analyze, create};
})();
