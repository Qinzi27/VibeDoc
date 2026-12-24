/* Navigation coordinates are one-based. Scan the whole Markdown source because
   the Python parser may split one code fence into several @AI and text blocks. */
window.VibeContentIndex = (function () {
  const MAX_ITEMS = 5000, MAX_LINES = 100000, MAX_TITLE = 180;
  const markers = new WeakMap();

  function build(path, rawText, parsed = {}) {
    const markdown = /\.(md|markdown|mdx|mdc)$/i.test(path);
    const plain = /\.txt$/i.test(path);
    const items = [], rows = [], headings = [];
    let lineCount = 0, truncated = false;
    const breaks = /\r\n?|\n/g;
    for (let start = 0; start < rawText.length; start = breaks.lastIndex) {
      const next = breaks.exec(rawText);
      if ((markdown || plain) && lineCount < MAX_LINES) {
        rows.push({ start, text: rawText.slice(start, next ? next.index : rawText.length) });
      }
      lineCount++;
      if (!next) break;
    }

    function add(type, title, line, endLine, segId, level, extra) {
      if (items.length === MAX_ITEMS) {
        truncated = true;
        return null;
      }
      const parent = headings[headings.length - 1];
      const label = String(title || "").trim();
      const item = {
        type, title: label.length > MAX_TITLE ? label.slice(0, MAX_TITLE - 1) + "…" : label,
        line, endLine, segId: segId || "", level: level || (parent ? parent.level + 1 : 1), ...extra,
      };
      items.push(item);
      return item;
    }

    if (!markdown && !plain) {
      for (const node of parsed?.flowchart?.nodes || []) {
        const ai = node.node_type === "ai_block";
        if (!add(ai ? "ai" : "symbol", node.title, node.start_line, node.end_line, node.seg_id,
                 node.level, ai ? { tag: node.tag } : {})) break;
      }
      return { items, lineCount, truncated };
    }

    let from = 0;
    if (markdown && rows[0]?.text.trim() === "---") {
      const end = rows.findIndex((row, i) => i > 0 && /^(---|\.\.\.)$/.test(row.text.trim()));
      if (end > 0) from = end + 1;
    }
    const segments = parsed?.segments || [];
    let cursor = 0, fence = null, inComment = false;
    for (let i = from; i < rows.length && !truncated; i++) {
      const line = i + 1;
      while (cursor < segments.length && segments[cursor].end_line < line) cursor++;
      const seg = segments[cursor]?.start_line <= line ? segments[cursor] : null;
      const id = seg?.id;
      const ai = seg?.kind === "ai_block";
      if (ai && seg.start_line === line) {
        add("ai", seg.signature || seg.purpose_comment || seg.tag, line, seg.end_line, id, 0, { tag: seg.tag });
      }

      const source = rows[i].text;
      const trimmed = source.trim();
      if (fence) {
        if (trimmed.startsWith(fence.mark) && /^(`+|~+)$/.test(trimmed)) {
          fence.item.endLine = line;
          fence = null;
        }
        continue;
      }
      if (ai) continue; // Do not offer task edits in governed blocks.
      const opener = !inComment && /^(`{3,}|~{3,})(.*)$/.exec(trimmed);
      if (opener) {
        const item = add("code", opener[2].trim() || "text", line, lineCount, id);
        if (item) fence = { mark: opener[1], item };
        continue;
      }

      // Headings and task markers must begin outside an HTML comment. Ignore
      // comment delimiters quoted in inline code such as `<!-- @AI:LOCK -->`.
      const hidden = inComment || trimmed.startsWith("<!--");
      let visible = trimmed;
      if (inComment || trimmed.includes("<!--")) {
        const tokens = /`[^`]*`|<!--|-->/g;
        let token;
        while ((token = tokens.exec(trimmed))) {
          if (token[0] === "<!--" && !inComment) {
            visible = visible.slice(0, token.index).trimEnd();
            inComment = true;
          } else if (token[0] === "-->") inComment = false;
        }
      }
      if (hidden || !visible) continue;

      const hashes = /^(#{1,6})\s+(.+)$/.exec(visible);
      const html = markdown && /^<h([1-6])\b[^>]*>(.*?)<\/h\1>/i.exec(visible);
      let title = "", level = 1;
      if (hashes) {
        title = hashes[2].replace(/\s#+$/, "");
        level = hashes[1].length;
      } else if (html) {
        title = html[2].replace(/<[^<>]*>/g, "");
        level = Number(html[1]);
      } else if (plain && /^[=-]{4,}$/.test(visible)) {
        let j = i + 1, first = "";
        while (j < rows.length && !/^[=-]{4,}$/.test(rows[j].text.trim())) {
          if (!first) first = rows[j].text.trim();
          j++;
        }
        if (first && j < rows.length) {
          title = first;
          i = j;
        }
      }
      if (title) {
        while (headings.length && headings[headings.length - 1].level >= level) {
          headings.pop().endLine = line - 1;
        }
        const item = add("heading", title, line, lineCount, id, level);
        if (item) headings.push(item);
        continue;
      }
      if (!markdown) continue;

      const task = /^(\s*(?:[-*+]|\d{1,9}[.)])\s+\[)([ xX])\]\s+(\S.*)$/.exec(source);
      if (task) {
        const done = task[2] !== " ";
        const item = add("task", task[3], line, line, id, 0, { done });
        if (item) markers.set(item, { rawText, at: rows[i].start + task[1].length, line, done, title: item.title });
      } else if (visible.startsWith("|") && visible.endsWith("|") &&
                 /^\|(?:\s*:?-+:?\s*\|)+$/.test(rows[i + 1]?.text.trim() || "")) {
        const cells = visible.slice(1, -1).slice(0, MAX_TITLE + 1).match(/(?:\\\||[^|])+/g) || [];
        const header = cells.map(s => s.trim().replace(/\\\|/g, "|")).filter(Boolean).join(" · ");
        i++;
        while (i + 1 < rows.length && /^\|.*\|$/.test(rows[i + 1].text.trim())) i++;
        add("table", header || "▦", line, i + 1, id);
      }
    }
    return { items, lineCount, truncated: truncated || rows.length < lineCount };
  }

  // Only an item from this exact snapshot can change the original marker.
  // Keep both the source and offset out of UI data and serialized results.
  function toggleTask(rawText, item, baseText = "") {
    const mark = markers.get(item);
    if (!mark || mark.rawText !== rawText || item.type !== "task" || item.line !== mark.line ||
        item.title !== mark.title || item.done !== mark.done) return null;
    const checked = baseText[mark.at] === "X" ? "X" : "x";
    return rawText.slice(0, mark.at) + (mark.done ? " " : checked) + rawText.slice(mark.at + 1);
  }

  return { build, toggleTask };
})();
