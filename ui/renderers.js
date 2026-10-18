/**
 * VibeDoc 可插拔渲染器注册中心 (Pluggable Format & @AI:* Block Renderer API)
 *
 * 开放扩展接口：
 * 1. VibeRendererRegistry.registerFormat(['.txt', '.log'], fn) — 注册或覆盖特定文件格式的文本段落渲染器
 * 2. VibeRendererRegistry.registerTagCard('LOCK', fn)          — 注册或覆盖特定 @AI:* 标签的方块卡片渲染器
 */

window.VibeRendererRegistry = (function () {
  const formatRenderers = new Map();
  const tagCardRenderers = new Map();

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatInlineMarkdown(line) {
    let s = escapeHtml(line);
    // 1. 先提取 Markdown 链接 [text](url) 为占位令牌，避免内部 URL 或反引号被二次替换
    const linkTokens = [];
    s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, rawLabel, rawUrl) => {
      const cleanLabel = rawLabel.replace(/^`(.+)`$/, '<code class="inline-code">$1</code>');
      const isExt = /^(https?:\/\/|mailto:)/i.test(rawUrl.trim());
      const badge = isExt ? " ↗" : "";
      const cls = isExt ? "md-link md-link-ext" : "md-link md-link-int";
      const idx = linkTokens.length;
      linkTokens.push(
        `<a class="${cls}" href="${rawUrl}" data-vibe-href="${rawUrl}" title="${rawUrl}">${cleanLabel}${badge}</a>`
      );
      return `@@VIBE_LINK_${idx}@@`;
    });

    // 2. 行内代码 `code`（若内容是项目内文件相对路径如 `references/xxx.md` 或 `scripts/xxx.py` 则附加可点击标记）
    s = s.replace(/`([^`]+)`/g, (_, codeText) => {
      const trimmedCode = codeText.trim();
      if (
        /^(?:\.{0,2}\/)?[a-zA-Z0-9_.\-\/\u4e00-\u9fa5]+\.(?:md|markdown|mdx|mdc|txt|py|js|mjs|cjs|ts|json|yaml|yml|toml|sh|bash|zsh|html|css)(?:#L?\d+(?:-L?\d+)?)?$/i.test(
          trimmedCode
        )
      ) {
        return `<code class="inline-code md-file-ref" data-vibe-href="${trimmedCode}" title="点击跳转打开: ${trimmedCode}">📄 ${codeText}</code>`;
      }
      return `<code class="inline-code">${codeText}</code>`;
    });

    // 3. 裸 URL 自动转可点击链接 (http:// 或 https://)
    s = s.replace(/(^|[\s(：:])((?:https?:\/\/)[^\s<)"'`]+)/g, (_, prefix, url) => {
      return `${prefix}<a class="md-link md-link-ext" href="${url}" data-vibe-href="${url}" title="${url}">${url} ↗</a>`;
    });

    // 4. 高亮标记 ==highlight==
    s = s.replace(/==(.+?)==/g, '<mark class="md-mark">$1</mark>');
    // 5. 删除线 ~~strike~~
    s = s.replace(/~~(.+?)~~/g, '<del class="md-del">$1</del>');
    // 6. 粗体 **bold**（兼容内部包含 @AI:* 星号）
    s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    // 7. 斜体 *italic*（避免误伤行内乘号或单独星号）
    s = s.replace(/(^|[\s(])\*([^*\s][^*]*?)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");

    // 8. 还原 Markdown 链接令牌
    s = s.replace(/@@VIBE_LINK_(\d+)@@/g, (_, idx) => linkTokens[Number(idx)] || "");
    return s;
  }

  // 注册文件格式渲染器 (.txt, .md, .py, .js 以及未来扩展 .json, .csv, .html, .tex 等)
  function registerFormat(extensions, renderFn) {
    const extList = Array.isArray(extensions) ? extensions : [extensions];
    extList.forEach((ext) => {
      const normalized = ext.startsWith(".") ? ext.toLowerCase() : `.${ext.toLowerCase()}`;
      formatRenderers.set(normalized, renderFn);
    });
  }

  // 注册 @AI:* 标签方块渲染器 (LOCK, EDIT, SKIP, CONSTRAINT, CONTEXT 或自定义标签)
  function registerTagCard(tagName, renderFn) {
    tagCardRenderers.set(String(tagName).toUpperCase(), renderFn);
  }

  // ---------------------------------------------------------------------------
  // 代码与目录树语法高亮辅助函数 (服务于 Markdown 代码块、.py 与 .js 渲染器)
  // ---------------------------------------------------------------------------
  function highlightPythonCode(code) {
    return code
      .split("\n")
      .map((line) => {
        const trimmed = line.trim();
        if (trimmed.startsWith("#")) {
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (trimmed.startsWith("@")) {
          return `<span class="py-decorator">${escapeHtml(line)}</span>`;
        }
        let s = escapeHtml(line);
        s = s.replace(/(\s+#.*)$/, '<span class="py-comment">$1</span>');
        s = s.replace(
          /\b(def|class|return|import|from|as|async|await|if|elif|else|for|in|while|try|except|raise|with|pass|None|True|False|yield)\b/g,
          '<span class="py-kw">$1</span>'
        );
        return s;
      })
      .join("\n");
  }

  function highlightJsCode(code) {
    return code
      .split("\n")
      .map((line) => {
        const trimmed = line.trim();
        if (trimmed.startsWith("//") || trimmed.startsWith("/*") || trimmed.startsWith("*") || trimmed.startsWith("*/")) {
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        let s = escapeHtml(line);
        // 高亮行尾 // 注释（避开 http:// 或 https://）
        s = s.replace(/(\s+\/\/.*)$/, '<span class="py-comment">$1</span>');
        // 高亮 JS/ESM 核心关键字
        s = s.replace(
          /\b(import|export|default|from|as|function|async|await|const|let|var|return|class|extends|new|if|else|for|of|in|while|switch|case|break|continue|try|catch|finally|throw|typeof|instanceof|true|false|null|undefined|this|Promise)\b/g,
          '<span class="js-kw">$1</span>'
        );
        return s;
      })
      .join("\n");
  }

  function highlightShellOrTree(code, lang) {
    const isTree = lang === "tree" || /[├└│]──/.test(code);
    return code
      .split("\n")
      .map((line) => {
        if (isTree) {
          let s = escapeHtml(line);
          // 高亮右侧 # 注释说明
          s = s.replace(/(\s+#\s+.*)$/, '<span class="py-comment">$1</span>');
          // 高亮目录名 xxx/
          s = s.replace(/([a-zA-Z0-9_.-]+\/)/g, '<span class="md-tree-dir">$1</span>');
          // 弱化树形连接线
          s = s.replace(/([├└│─]+)/g, '<span class="md-tree-branch">$1</span>');
          return s;
        }
        const trimmed = line.trim();
        if (trimmed.startsWith("#")) {
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        let s = escapeHtml(line);
        s = s.replace(/^(\s*(?:python3|node|npm|npx|git|curl|open|clang)\b)/, '<span class="py-kw">$1</span>');
        return s;
      })
      .join("\n");
  }

  function renderFencedCodeBlock(lang, rawCode) {
    const normLang = String(lang || "text").toLowerCase();
    let highlighted = "";
    if (normLang === "python" || normLang === "py") {
      highlighted = highlightPythonCode(rawCode);
    } else if (["javascript", "js", "ts", "typescript", "json", "mjs"].includes(normLang)) {
      highlighted = highlightJsCode(rawCode);
    } else if (["bash", "sh", "zsh", "shell", "text", "tree"].includes(normLang)) {
      highlighted = highlightShellOrTree(rawCode, normLang);
    } else {
      highlighted = escapeHtml(rawCode);
    }
    return `<pre class="md-code-block"><div class="md-code-lang">${escapeHtml(normLang)}</div><code>${highlighted}</code></pre>`;
  }

  // ---------------------------------------------------------------------------
  // 内置第一阶段核心渲染器 1: .txt 纯文本结构化无损渲染（支持 ==== 抬头横幅卡片与章节标题）
  // ---------------------------------------------------------------------------
  registerFormat([".txt"], function renderTxtSegment(rawText, seg) {
    const lines = rawText.split("\n");
    const htmlParts = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // 1. 识别成对的 ==== 或 ---- 抬头横幅块 (Banner Header Block)
      if (/^[=]{4,}$/.test(trimmed) || /^[-]{4,}$/.test(trimmed)) {
        let j = i + 1;
        const bannerLines = [];
        while (j < lines.length && !(/^[=]{4,}$/.test(lines[j].trim()) || /^[-]{4,}$/.test(lines[j].trim()))) {
          if (lines[j].trim()) bannerLines.push(lines[j].trim());
          j++;
        }
        if (j < lines.length && bannerLines.length > 0) {
          const mainTitle = escapeHtml(bannerLines[0]);
          const metaHtml = bannerLines
            .slice(1)
            .map((bLine) => {
              const kv = bLine.match(/^([^:：]{1,24})\s*[:：]\s*(.+)$/);
              if (kv) {
                return `<div class="txt-banner-meta"><span class="txt-meta-key">${escapeHtml(kv[1].trim())}</span><span class="txt-meta-val">${formatInlineMarkdown(kv[2].trim())}</span></div>`;
              }
              return `<div class="txt-banner-sub">${formatInlineMarkdown(bLine)}</div>`;
            })
            .join("");

          htmlParts.push(`
            <div class="txt-banner-card py-interactive-block" data-seg-id="${seg.id}" title="L${seg.start_line + i}-L${seg.start_line + j}">
              <div class="txt-banner-top">
                <span class="ai-badge ai-badge-context">📄 HEADER</span>
                <span class="txt-banner-title">${mainTitle}</span>
                <span class="ai-line-tag">L${seg.start_line + i}-${seg.start_line + j}</span>
              </div>
              ${metaHtml}
            </div>
          `);
          i = j + 1;
          continue;
        }

        // 单独的分隔线
        htmlParts.push('<hr class="txt-divider" />');
        i++;
        continue;
      }

      if (!trimmed) {
        i++;
        continue;
      }

      // 2. 支持 TXT 中的 # 章节标题或 [章节] 标记
      const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (hMatch) {
        const level = hMatch[1].length;
        htmlParts.push(`<h${level} class="md-heading md-h${level}">${formatInlineMarkdown(hMatch[2])}</h${level}>`);
        i++;
        continue;
      }

      // 普通 TXT 文本行保留原始换行与空格层次
      htmlParts.push(`<div class="txt-line">${formatInlineMarkdown(line)}</div>`);
      i++;
    }

    if (htmlParts.length === 0) return "";
    return `<div class="segment-txt" data-seg-id="${seg.id}" title="L${seg.start_line}-${seg.end_line}">${htmlParts.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段核心渲染器 2: .md / .markdown / .mdx / .mdc 多类型 Markdown 增强渲染器
  // 支持：YAML Frontmatter 属性卡、GitHub 语义提示框 ([!NOTE]/[!TIP]/[!IMPORTANT]/[!WARNING]/[!CAUTION])、
  //       任务清单 (- [x] / - [ ])、嵌套列表、对齐表格、目录树美化与语法高亮代码块
  // ---------------------------------------------------------------------------
  const ALERT_META = {
    NOTE: { icon: "ℹ️", label: "NOTE", cls: "md-alert-note" },
    TIP: { icon: "💡", label: "TIP", cls: "md-alert-tip" },
    IMPORTANT: { icon: "💠", label: "IMPORTANT", cls: "md-alert-important" },
    WARNING: { icon: "⚠️", label: "WARNING", cls: "md-alert-warning" },
    CAUTION: { icon: "🚨", label: "CAUTION", cls: "md-alert-caution" },
  };

  registerFormat([".md", ".markdown", ".mdx", ".mdc"], function renderMarkdownSegment(rawText, seg) {
    const lines = rawText.split("\n");
    const out = [];
    let i = 0;
    let inCode = Boolean(seg && seg.in_code_fence);
    let codeLang = (seg && seg.code_lang) || "text";
    let codeBuf = [];

    // 1. 识别文档顶部的 YAML Frontmatter (--- ... ---，特别针对 SKILL.md 的 name + 多行 description 优化)
    if (!inCode && seg && seg.start_line === 1 && lines.length > 2 && lines[0].trim() === "---") {
      let fmEnd = 1;
      const fmLines = [];
      while (fmEnd < lines.length && lines[fmEnd].trim() !== "---" && lines[fmEnd].trim() !== "...") {
        if (lines[fmEnd].trim()) fmLines.push(lines[fmEnd]);
        fmEnd++;
      }
      if (fmEnd < lines.length && fmLines.length > 0) {
        let fmTitle = "";
        let fmName = "";
        let fmDescParts = [];
        let activeKey = "";
        const fmProps = [];

        fmLines.forEach((rawFl) => {
          const kv = rawFl.match(/^([a-zA-Z0-9_-]+)\s*:\s*(.*)$/);
          if (kv) {
            activeKey = kv[1].trim();
            const kLow = activeKey.toLowerCase();
            const v = kv[2].trim().replace(/^["']|["']$/g, "");
            if (kLow === "title") {
              fmTitle = v;
            } else if (kLow === "name") {
              fmName = v;
            } else if (kLow === "description") {
              if (v && !["|", ">", "|-", ">-"].includes(v)) fmDescParts.push(v);
            } else if (v) {
              fmProps.push({ k: activeKey, v });
            }
          } else if (activeKey.toLowerCase() === "description" && /^\s+/.test(rawFl)) {
            fmDescParts.push(rawFl.trim());
          }
        });

        const fmDesc = fmDescParts.join(" ");
        const isSkillFm = Boolean(fmName);
        const badgeHtml = isSkillFm
          ? '<span class="ai-badge ai-badge-edit">🧩 SKILL</span>'
          : '<span class="ai-badge ai-badge-context">🗂️ META</span>';
        const displayHeader = fmTitle || fmName || "Document Frontmatter";

        const propPills = fmProps
          .map((p) => {
            if (p.v.startsWith("[") && p.v.endsWith("]")) {
              const tags = p.v
                .slice(1, -1)
                .split(",")
                .map((x) => `<code class="py-imp-sym">${escapeHtml(x.trim().replace(/^["']|["']$/g, ""))}</code>`)
                .join(" ");
              return `<span class="py-import-pill"><span class="py-imp-mod">${escapeHtml(p.k)}</span><span class="py-imp-arrow">:</span>${tags}</span>`;
            }
            return `<span class="py-import-pill"><span class="py-imp-mod">${escapeHtml(p.k)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(p.v)}</code></span>`;
          })
          .join("");

        out.push(`
          <div class="md-frontmatter-card py-interactive-block" data-seg-id="${seg.id}" title="YAML Frontmatter (L1-L${fmEnd + 1})">
            <div class="py-header-top">
              ${badgeHtml}
              <span class="py-header-doc">${escapeHtml(displayHeader)}</span>
              ${fmName && fmTitle ? `<span class="py-encoding-pill">${escapeHtml(fmName)}</span>` : ""}
              <span class="ai-line-tag">L1-${fmEnd + 1}</span>
            </div>
            ${fmDesc ? `<div class="md-fm-desc">${formatInlineMarkdown(fmDesc)}</div>` : ""}
            ${propPills ? `<div class="py-imports-row"><div class="py-imports-list">${propPills}</div></div>` : ""}
          </div>
        `);
        i = fmEnd + 1;
      }
    }

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // 代码围栏 ```
      if (trimmed.startsWith("```")) {
        const hasLaterFence = lines.slice(i + 1).some((l) => l.trim().startsWith("```"));
        if (!inCode) {
          if (trimmed === "```" && !hasLaterFence) {
            i++;
            continue;
          }
          inCode = true;
          codeLang = trimmed.slice(3).trim() || "text";
          codeBuf = [];
        } else {
          inCode = false;
          if (codeBuf.join("\n").trim()) {
            out.push(renderFencedCodeBlock(codeLang, codeBuf.join("\n")));
          }
        }
        i++;
        continue;
      }

      if (inCode) {
        codeBuf.push(line);
        i++;
        continue;
      }

      if (!trimmed) {
        i++;
        continue;
      }

      // 水平分割线 (--- / *** / ___ / ====)
      if (/^(?:[-]{3,}|[*]{3,}|[_]{3,}|[=]{3,})$/.test(trimmed)) {
        out.push('<div class="md-divider-wrap"><hr class="md-divider" /></div>');
        i++;
        continue;
      }

      // 标题 # ~ ######
      const hMatch = line.match(/^(#{1,6})\s+(.*)$/);
      if (hMatch) {
        const level = hMatch[1].length;
        out.push(`<h${level} class="md-heading md-h${level}">${formatInlineMarkdown(hMatch[2])}</h${level}>`);
        i++;
        continue;
      }

      // Markdown 表格 | a | b |（支持列对齐 :--- / :---: / ---:）
      if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
        const tableRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
          tableRows.push(lines[i].trim());
          i++;
        }
        if (tableRows.length >= 1) {
          const aligns = [];
          if (tableRows.length >= 2 && /^\|[\s:|-]+\|$/.test(tableRows[1])) {
            tableRows[1]
              .slice(1, -1)
              .split("|")
              .forEach((col) => {
                const c = col.trim();
                if (c.startsWith(":") && c.endsWith(":")) aligns.push("center");
                else if (c.endsWith(":")) aligns.push("right");
                else aligns.push("left");
              });
          }
          let tableHtml = '<div class="md-table-wrap"><table class="md-table">';
          tableRows.forEach((r, idx) => {
            if (/^\|[\s:|-]+\|$/.test(r)) return;
            const cells = r
              .slice(1, -1)
              .split("|")
              .map((c) => c.trim());
            const cellTag = idx === 0 ? "th" : "td";
            tableHtml += `<tr>${cells
              .map((c, cIdx) => {
                const align = aligns[cIdx] ? ` style="text-align:${aligns[cIdx]};"` : "";
                return `<${cellTag}${align}>${formatInlineMarkdown(c)}</${cellTag}>`;
              })
              .join("")}</tr>`;
          });
          tableHtml += "</table></div>";
          out.push(tableHtml);
        }
        continue;
      }

      // 有序列表项 (1. / 2. / 3.) — 保留真实序号，兼容中间穿插代码块
      const olMatch = line.match(/^(\s*)(\d+\.)\s+(.*)$/);
      if (olMatch) {
        const indentPx = Math.min(48, Math.floor(olMatch[1].length / 2) * 14);
        out.push(
          `<div class="md-ol-item" style="margin-left:${indentPx}px;"><span class="md-ol-num">${escapeHtml(olMatch[2])}</span><span class="md-ol-body">${formatInlineMarkdown(olMatch[3])}</span></div>`
        );
        i++;
        continue;
      }

      // 任务清单 (- [x] / - [ ]) 与无序列表项 (- / * / +)
      if (/^\s*[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          const curLine = lines[i];
          const indentSpaces = (curLine.match(/^(\s*)/) || ["", ""])[1].length;
          const indentPx = Math.min(48, Math.floor(indentSpaces / 2) * 16);
          const itemText = curLine.replace(/^\s*[-*+]\s+/, "");
          const taskMatch = itemText.match(/^\[([ xX])\]\s+(.*)$/);
          if (taskMatch) {
            const checked = taskMatch[1].toLowerCase() === "x";
            items.push(
              `<li class="md-task-li ${checked ? "md-task-done" : ""}" style="margin-left:${indentPx}px;"><span class="md-checkbox ${checked ? "checked" : ""}">${checked ? "✓" : ""}</span><span class="md-task-text">${formatInlineMarkdown(taskMatch[2])}</span></li>`
            );
          } else {
            items.push(`<li style="margin-left:${indentPx}px;">${formatInlineMarkdown(itemText)}</li>`);
          }
          i++;
        }
        const hasTasks = items.some((it) => it.includes("md-task-li"));
        out.push(`<ul class="md-list ${hasTasks ? "md-task-list" : ""}">${items.join("")}</ul>`);
        continue;
      }

      // 多行引用块 > 与 GitHub 风格语义提示卡片 (> [!NOTE] / [!TIP] / [!IMPORTANT] / [!WARNING] / [!CAUTION])
      if (trimmed.startsWith(">")) {
        const qLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i++;
        }
        const alertMatch = (qLines[0] || "").match(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i);
        if (alertMatch) {
          const aType = alertMatch[1].toUpperCase();
          const aMeta = ALERT_META[aType] || ALERT_META.NOTE;
          const customTitle = alertMatch[2].trim() || aMeta.label;
          const bodyHtml = qLines
            .slice(1)
            .filter((l) => l.trim())
            .map((l) => `<div class="md-alert-line">${formatInlineMarkdown(l)}</div>`)
            .join("");
          out.push(`
            <div class="md-alert ${aMeta.cls}">
              <div class="md-alert-title"><span>${aMeta.icon}</span><span>${formatInlineMarkdown(customTitle)}</span></div>
              ${bodyHtml}
            </div>
          `);
        } else {
          const quoteBody = qLines
            .map((l) => (l.trim() ? `<div>${formatInlineMarkdown(l)}</div>` : '<div style="height:4px;"></div>'))
            .join("");
          out.push(`<blockquote class="md-quote">${quoteBody}</blockquote>`);
        }
        continue;
      }

      // 普通段落
      out.push(`<p class="md-para">${formatInlineMarkdown(line)}</p>`);
      i++;
    }

    if (inCode && codeBuf.join("\n").trim()) {
      out.push(renderFencedCodeBlock(codeLang, codeBuf.join("\n")));
    }

    if (out.length === 0) return "";
    return `<div class="segment-md" data-seg-id="${seg.id}">${out.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段扩展语言 1: Python (.py) 专属结构化渲染器
  // 自动识别模块 Docstring、Import 依赖组与 Python 语法高亮，无空白冗余框
  // ---------------------------------------------------------------------------
  registerFormat([".py"], function renderPythonSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const lines = rawText.split("\n");
    while (lines.length && !lines[0].trim()) lines.shift();
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    if (!lines.length) return "";

    let i = 0;
    let encodingMeta = "";
    let moduleDocLines = [];
    let importItems = [];
    const blocksHtml = [];

    // 1. 识别文件顶部的 Shebang 或 coding 声明 (如 # -*- coding: utf-8 -*-)
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) {
        i++;
        continue;
      }
      if (t.startsWith("#!") || /coding[:=]\s*([-\w.]+)/i.test(t)) {
        const m = t.match(/coding[:=]\s*([-\w.]+)/i);
        encodingMeta = m ? m[1].toUpperCase() : "PYTHON";
        i++;
      } else {
        break;
      }
    }

    // 2. 识别模块级顶部 Docstring ("""...""" 或 '''...''')
    while (i < lines.length && !lines[i].trim()) i++;
    if (i < lines.length && (lines[i].trim().startsWith('"""') || lines[i].trim().startsWith("'''"))) {
      const delim = lines[i].trim().slice(0, 3);
      const firstLineRest = lines[i].trim().slice(3);
      if (firstLineRest.endsWith(delim) && firstLineRest.length >= 3) {
        moduleDocLines.push(firstLineRest.slice(0, -3).trim());
        i++;
      } else {
        if (firstLineRest.trim()) moduleDocLines.push(firstLineRest.trim());
        i++;
        while (i < lines.length) {
          const cur = lines[i];
          if (cur.includes(delim)) {
            const before = cur.split(delim)[0].trim();
            if (before) moduleDocLines.push(before);
            i++;
            break;
          } else {
            if (cur.trim()) moduleDocLines.push(cur.trim());
            i++;
          }
        }
      }
    }

    // 3. 识别顶部连续的 import / from ... import 头文件依赖声明
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) {
        i++;
        continue;
      }
      if (/^(import\s+|from\s+[a-zA-Z0-9_.]+\s+import\s+)/.test(t)) {
        const fromMatch = t.match(/^from\s+([a-zA-Z0-9_.]+)\s+import\s+(.+)$/);
        if (fromMatch) {
          importItems.push({ mod: fromMatch[1], targets: fromMatch[2].trim(), raw: t });
        } else {
          const impMatch = t.match(/^import\s+(.+)$/);
          importItems.push({ mod: impMatch ? impMatch[1].trim() : t, targets: "", raw: t });
        }
        i++;
      } else {
        break;
      }
    }

    // 渲染优雅的 Python 头文件卡片（合并模块说明 + 编码 + 依赖胶囊栏）
    if (encodingMeta || moduleDocLines.length > 0 || importItems.length > 0) {
      const i18n = window.VibeI18n;
      const defaultHeader = i18n ? i18n.t("py_header_default") : "Python 模块头文件";
      const importsLabel = i18n ? i18n.t("py_imports") : "依赖导入";
      const docTitle = moduleDocLines.length > 0 ? escapeHtml(moduleDocLines.join(" · ")) : defaultHeader;
      const importPills = importItems
        .map((item) => {
          if (item.targets) {
            return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><span class="py-imp-mod">${escapeHtml(item.mod)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(item.targets)}</code></span>`;
          }
          return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><code class="py-imp-sym">${escapeHtml(item.mod)}</code></span>`;
        })
        .join("");

      blocksHtml.push(`
        <div class="py-header-card py-interactive-block" data-seg-id="${seg.id}" title="Python Header (L${seg.start_line}-${seg.end_line})">
          <div class="py-header-top">
            <span class="ai-badge ai-badge-py">🐍 HEADER</span>
            <span class="py-header-doc">${docTitle}</span>
            ${encodingMeta ? `<span class="py-encoding-pill">${escapeHtml(encodingMeta)}</span>` : ""}
            <span class="ai-line-tag">L${seg.start_line}</span>
          </div>
          ${
            importItems.length > 0
              ? `<div class="py-imports-row">
                  <span class="py-imports-label">${importsLabel}</span>
                  <div class="py-imports-list">${importPills}</div>
                </div>`
              : ""
          }
        </div>
      `);
    }

    // 4. 渲染剩余的未标注 Python 代码段（若全段均为头文件则不再渲染多余代码框）
    const restLines = lines.slice(i);
    while (restLines.length && !restLines[0].trim()) restLines.shift();
    while (restLines.length && !restLines[restLines.length - 1].trim()) restLines.pop();

    if (restLines.length > 0) {
      blocksHtml.push(
        `<pre class="md-code-block py-code-segment py-interactive-block" data-seg-id="${seg.id}" title="L${seg.start_line}-${seg.end_line}"><code>${highlightPythonCode(restLines.join("\n"))}</code></pre>`
      );
    }

    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段扩展语言 2: JavaScript / ES Module (.js / .mjs / .cjs) 专属结构化渲染器
  // 自动提取顶部 JSDoc 模块说明、ESM import / CommonJS require 依赖胶囊栏与 JS 语法高亮
  // ---------------------------------------------------------------------------
  registerFormat([".js", ".mjs", ".cjs"], function renderJavaScriptSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const lines = rawText.split("\n");
    while (lines.length && !lines[0].trim()) lines.shift();
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    if (!lines.length) return "";

    let i = 0;
    let moduleMode = "";
    let moduleDocLines = [];
    let importItems = [];
    const blocksHtml = [];

    // 1. 识别顶部 #!/usr/bin/env node 或 'use strict'
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) {
        i++;
        continue;
      }
      if (t.startsWith("#!")) {
        moduleMode = "NODE";
        i++;
      } else if (/^['"]use strict['"];?$/.test(t)) {
        moduleMode = "STRICT";
        i++;
      } else {
        break;
      }
    }

    // 2. 识别顶部模块级 JSDoc 注释 (/** ... */ 或 /* ... */)
    while (i < lines.length && !lines[i].trim()) i++;
    if (i < lines.length && lines[i].trim().startsWith("/*")) {
      while (i < lines.length) {
        const cur = lines[i].trim();
        const cleaned = cur
          .replace(/^\/\*+\s*/, "")
          .replace(/\s*\*+\/$/, "")
          .replace(/^\*\s?/, "")
          .trim();
        if (cleaned && !cleaned.startsWith("@module")) {
          moduleDocLines.push(cleaned);
        } else if (cleaned.startsWith("@module")) {
          moduleMode = cleaned.replace(/^@module\s+/, "").trim() || "ESM";
        }
        const hitEnd = cur.includes("*/");
        i++;
        if (hitEnd) break;
      }
    }

    // 3. 识别顶部连续的 ESM import ... from '...' 或 CommonJS require('...')
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) {
        i++;
        continue;
      }
      const esmFrom = t.match(/^import\s+(.+?)\s+from\s+['"]([^'"]+)['"];?$/);
      const esmSide = t.match(/^import\s+['"]([^'"]+)['"];?$/);
      const cjsReq = t.match(/^(?:const|let|var)\s+(.+?)\s*=\s*require\(\s*['"]([^'"]+)['"]\s*\);?$/);
      if (esmFrom) {
        if (!moduleMode) moduleMode = "ES MODULE";
        const targets = esmFrom[1].replace(/^\{|\}$/g, "").trim();
        importItems.push({ mod: esmFrom[2], targets, raw: t });
        i++;
      } else if (esmSide) {
        if (!moduleMode) moduleMode = "ES MODULE";
        importItems.push({ mod: esmSide[1], targets: "", raw: t });
        i++;
      } else if (cjsReq) {
        if (!moduleMode) moduleMode = "COMMONJS";
        const targets = cjsReq[1].replace(/^\{|\}$/g, "").trim();
        importItems.push({ mod: cjsReq[2], targets, raw: t });
        i++;
      } else {
        break;
      }
    }

    // 渲染优雅的 JavaScript 模块头文件卡片
    if (moduleMode || moduleDocLines.length > 0 || importItems.length > 0) {
      const i18n = window.VibeI18n;
      const importsLabel = i18n ? i18n.t("py_imports") : "依赖导入";
      const docTitle =
        moduleDocLines.length > 0 ? escapeHtml(moduleDocLines.join(" · ")) : "JavaScript Module Header";
      const importPills = importItems
        .map((item) => {
          if (item.targets) {
            return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><span class="py-imp-mod">${escapeHtml(item.mod)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(item.targets)}</code></span>`;
          }
          return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><code class="py-imp-sym">${escapeHtml(item.mod)}</code></span>`;
        })
        .join("");

      blocksHtml.push(`
        <div class="py-header-card js-header-card py-interactive-block" data-seg-id="${seg.id}" title="JS Header (L${seg.start_line}-${seg.end_line})">
          <div class="py-header-top">
            <span class="ai-badge ai-badge-js">⚡ HEADER</span>
            <span class="py-header-doc">${docTitle}</span>
            ${moduleMode ? `<span class="py-encoding-pill">${escapeHtml(moduleMode)}</span>` : ""}
            <span class="ai-line-tag">L${seg.start_line}</span>
          </div>
          ${
            importItems.length > 0
              ? `<div class="py-imports-row">
                  <span class="py-imports-label">${importsLabel}</span>
                  <div class="py-imports-list">${importPills}</div>
                </div>`
              : ""
          }
        </div>
      `);
    }

    const restLines = lines.slice(i);
    while (restLines.length && !restLines[0].trim()) restLines.shift();
    while (restLines.length && !restLines[restLines.length - 1].trim()) restLines.pop();

    if (restLines.length > 0) {
      blocksHtml.push(
        `<pre class="md-code-block py-code-segment py-interactive-block" data-seg-id="${seg.id}" title="L${seg.start_line}-${seg.end_line}"><code>${highlightJsCode(restLines.join("\n"))}</code></pre>`
      );
    }

    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
  });

  // 扩展语言 3: JSON 配置文件 (.json) — 自动提取顶层字段摘要胶囊与键值高亮
  registerFormat([".json"], function renderJsonSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    let topKeysHtml = "";
    try {
      const parsed = JSON.parse(rawText);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        const keys = Object.keys(parsed);
        const pills = keys
          .slice(0, 12)
          .map((k) => {
            const val = parsed[k];
            const vType = Array.isArray(val)
              ? `Array(${val.length})`
              : typeof val === "object" && val !== null
              ? "Object"
              : String(val).slice(0, 28);
            return `<span class="py-import-pill"><span class="py-imp-mod">${escapeHtml(k)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(vType)}</code></span>`;
          })
          .join("");
        topKeysHtml = `
          <div class="py-header-card py-interactive-block" data-seg-id="${seg.id}">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-context">📋 JSON</span>
              <span class="py-header-doc">${escapeHtml(parsed.name || parsed.title || parsed.description || "JSON Configuration")}</span>
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
            </div>
            ${pills ? `<div class="py-imports-row"><div class="py-imports-list">${pills}</div></div>` : ""}
          </div>
        `;
      }
    } catch (_e) {
      // 非完整 JSON 片段则仅渲染高亮代码
    }
    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${topKeysHtml}<pre class="md-code-block py-interactive-block" data-seg-id="${seg.id}"><code>${highlightJsCode(rawText.trim())}</code></pre></div>`;
  });

  // 扩展语言 4: Shell 脚本与 YAML/TOML 配置 (.sh, .bash, .zsh, .yaml, .yml, .toml, .ts)
  registerFormat([".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml"], function renderShellOrConfigSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    return `<pre class="md-code-block py-interactive-block" data-seg-id="${seg.id}"><code>${highlightShellOrTree(rawText.trim(), "sh")}</code></pre>`;
  });

  registerFormat([".ts", ".csv", ".tex", ".html"], function renderCodeFallback(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    return `<pre class="md-code-block py-interactive-block" data-seg-id="${seg.id}"><code>${highlightJsCode(rawText.trim())}</code></pre>`;
  });

  // ---------------------------------------------------------------------------
  // 内置 @AI:* 语义方块卡片渲染器 (极简紧凑胶囊标记，点击方块触发窗口化详情与修改)
  // ---------------------------------------------------------------------------
  const TAG_ICONS = {
    LOCK: "🔒",
    EDIT: "✏️",
    SKIP: "⏭️",
    CONSTRAINT: "🛡️",
    CONTEXT: "📘",
    PY: "🐍",
    JS: "⚡",
  };

  function getCommentPrefixForFile(filename, seg) {
    const fn = String(filename || "").toLowerCase();
    const lang = String((seg && seg.code_lang) || "").toLowerCase();
    if (fn.endsWith(".js") || fn.endsWith(".mjs") || fn.endsWith(".cjs") || fn.endsWith(".ts") || ["js", "javascript", "ts", "typescript"].includes(lang)) {
      return "//";
    }
    return "#";
  }

  // 1. @AI:LOCK 专属渲染器：微型 LOCK 标记 + 函数名 + 作用注释（紧凑两行结构）
  registerTagCard("LOCK", function renderLockCard(seg, filename) {
    const i18n = window.VibeI18n;
    const sig = escapeHtml(seg.signature || "(LOCK)");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const hiddenCount = seg.hidden_line_count || 0;
    const isMd = /\.(md|markdown|mdx|mdc)$/i.test(filename || "") && !seg.in_code_fence;
    const foldedText = i18n ? i18n.t("folded_lines", { n: hiddenCount }) : `已折叠 ${hiddenCount} 行`;
    const cPrefix = getCommentPrefixForFile(filename, seg);

    return `
      <div class="ai-card ai-card-lock ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:LOCK · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-lock">${TAG_ICONS.LOCK} LOCK</span>
          <code class="ai-signature-code">${sig}</code>
          ${hiddenCount > 0 ? `<span class="ai-fold-pill">${foldedText}</span>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line">${cPrefix} ${purpose}</div>` : ""}
      </div>
    `;
  });

  // 2. @AI:EDIT 专属渲染器：微型 EDIT 标记 + 焦点代码
  registerTagCard("EDIT", function renderEditCard(seg, filename) {
    const sig = escapeHtml(seg.signature || "");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const body = escapeHtml(seg.hidden_body || "");
    const isMd = /\.(md|markdown|mdx|mdc)$/i.test(filename || "") && !seg.in_code_fence;
    const cPrefix = getCommentPrefixForFile(filename, seg);

    return `
      <div class="ai-card ai-card-edit ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:EDIT · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-edit">${TAG_ICONS.EDIT} EDIT</span>
          ${sig ? `<code class="ai-signature-code">${sig}</code>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line">${cPrefix} ${purpose}</div>` : ""}
        ${body ? `<pre class="ai-expanded-code"><code>${body}</code></pre>` : ""}
      </div>
    `;
  });

  // 3. @AI:SKIP 专属渲染器：微型 SKIP 标记 + 单行弱化备注
  registerTagCard("SKIP", function renderSkipCard(seg, filename) {
    const summary = escapeHtml(seg.signature || seg.purpose_comment || "(SKIP)");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-skip ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:SKIP · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-skip">${TAG_ICONS.SKIP} SKIP</span>
          <span class="ai-skip-preview">${summary}</span>
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
      </div>
    `;
  });

  // 4. @AI:CONSTRAINT 与 @AI:CONTEXT：在 .md 中采用无边框极简行内微标，在 .txt 中保持紧凑规则条
  function renderRuleOrContextCard(seg, filename) {
    const tag = seg.tag || "CONTEXT";
    const lower = tag.toLowerCase();
    const icon = TAG_ICONS[tag] || "🏷️";
    const sig = escapeHtml(seg.signature || "");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-${lower} ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:${tag} · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-${lower}">${icon} ${tag}</span>
          <span class="ai-rule-text">${sig}${purpose ? ` <span class="ai-purpose-inline">· ${purpose}</span>` : ""}</span>
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
      </div>
    `;
  }

  registerTagCard("CONSTRAINT", renderRuleOrContextCard);
  registerTagCard("CONTEXT", renderRuleOrContextCard);

  // ---------------------------------------------------------------------------
  // 内置可插拔“流程图目录”渲染器 (Flowchart Directory Renderer)
  // 第三方可通过 VibeRendererRegistry.registerFlowchart(fn) 替换目录流程图样式
  // ---------------------------------------------------------------------------
  let flowchartRenderer = function defaultFlowchartRenderer(flowchart, mode = "canvas") {
    const i18n = window.VibeI18n;
    if (!flowchart || !Array.isArray(flowchart.nodes) || flowchart.nodes.length === 0) {
      return `<div class="flow-empty">${i18n ? i18n.t("flow_empty") : "当前文档暂无结构节点"}</div>`;
    }

    const callEdgesByFrom = {};
    (flowchart.edges || []).forEach((e) => {
      if (e.kind === "call") {
        if (!callEdgesByFrom[e.from]) callEdgesByFrom[e.from] = [];
        callEdgesByFrom[e.from].push(e);
      }
    });

    const secBadgeText = i18n ? i18n.t("section_badge") : "章节";

    const nodeHtmlList = flowchart.nodes.map((node, idx) => {
      const isHeading = node.node_type === "heading";
      const tag = (node.tag || "SECTION").toUpperCase();
      const lowerTag = tag.toLowerCase();
      const icon = isHeading ? "📑" : TAG_ICONS[tag] || "🏷️";
      const calls = callEdgesByFrom[node.id] || [];
      const callBadges = calls
        .map((c) => `<span class="flow-call-badge" data-ref-path="${escapeHtml(c.to || c.label || "")}" title="Click to open or inspect dependency">🔗 ${escapeHtml(c.label)}</span>`)
        .join("");

      const connector =
        idx < flowchart.nodes.length - 1
          ? `<div class="flow-connector"><span class="flow-arrow">&darr;</span></div>`
          : "";

      return `
        <div class="flow-step-wrap">
          <div class="flow-node flow-node-${lowerTag}" data-seg-id="${node.seg_id}" data-node-type="${node.node_type}" title="L${node.start_line}">
            <div class="flow-node-top">
              <span class="flow-node-badge ai-badge-${lowerTag}">${icon} ${isHeading ? secBadgeText : tag}</span>
              <span class="flow-node-line">L${node.start_line}</span>
            </div>
            <div class="flow-node-title">${escapeHtml(node.title)}</div>
            ${node.subtitle ? `<div class="flow-node-sub">${escapeHtml(node.subtitle)}</div>` : ""}
            ${callBadges ? `<div class="flow-node-calls">${callBadges}</div>` : ""}
          </div>
          ${connector}
        </div>
      `;
    });

    return `<div class="flowchart-pipeline flowchart-${mode}">${nodeHtmlList.join("")}</div>`;
  };

  function registerFlowchart(renderFn) {
    if (typeof renderFn === "function") {
      flowchartRenderer = renderFn;
    }
  }

  function renderFlowchart(flowchartData, mode = "canvas") {
    return flowchartRenderer(flowchartData, mode);
  }

  // 统一调度入口：根据段落类型与文件后缀渲染 HTML
  function renderSegment(seg, filename) {
    if (seg.kind === "ai_block") {
      const tag = (seg.tag || "CONTEXT").toUpperCase();
      const cardFn = tagCardRenderers.get(tag) || renderRuleOrContextCard;
      return cardFn(seg, filename);
    }
    const extMatch = String(filename || ".txt").match(/(\.[^.]+)$/);
    const ext = extMatch ? extMatch[1].toLowerCase() : ".txt";
    const fmtFn = formatRenderers.get(ext) || formatRenderers.get(".txt");
    return fmtFn(seg.raw_text, seg);
  }

  return {
    registerFormat,
    registerTagCard,
    registerFlowchart,
    renderSegment,
    renderFlowchart,
    escapeHtml,
  };
})();
