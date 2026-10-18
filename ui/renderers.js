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
    // 行内代码 `code`
    s = s.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
    // 粗体 **bold**
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    return s;
  }

  // 注册文件格式渲染器 (.txt, .md, 以及未来扩展 .json, .csv, .html, .tex 等)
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
  // 内置第一阶段核心渲染器 1: .txt 纯文本结构化无损渲染
  // ---------------------------------------------------------------------------
  registerFormat([".txt"], function renderTxtSegment(rawText, seg) {
    const lines = rawText.split("\n");
    const htmlParts = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // 识别 TXT 常见的分隔横幅 (如 ==== 或 ----)
      if (/^[=]{4,}$/.test(trimmed) || /^[-]{4,}$/.test(trimmed)) {
        htmlParts.push('<hr class="txt-divider" />');
        i++;
        continue;
      }

      if (!trimmed) {
        i++;
        continue;
      }

      // 普通 TXT 文本行保留原始换行与空格层次
      htmlParts.push(`<div class="txt-line">${formatInlineMarkdown(line)}</div>`);
      i++;
    }

    if (htmlParts.length === 0) return "";
    return `<div class="segment-txt" data-seg-id="${seg.id}" title="行 ${seg.start_line}-${seg.end_line}">${htmlParts.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段核心渲染器 2: .md Markdown 结构化渲染（支持标题、列表、表格、引用、代码块）
  // ---------------------------------------------------------------------------
  registerFormat([".md", ".markdown"], function renderMarkdownSegment(rawText, seg) {
    const lines = rawText.split("\n");
    const out = [];
    let i = 0;
    let inCode = false;
    let codeLang = "";
    let codeBuf = [];

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // 代码围栏 ```
      if (trimmed.startsWith("```")) {
        if (!inCode) {
          inCode = true;
          codeLang = trimmed.slice(3).trim() || "text";
          codeBuf = [];
        } else {
          inCode = false;
          if (codeBuf.join("\n").trim()) {
            out.push(
              `<pre class="md-code-block"><div class="md-code-lang">${escapeHtml(codeLang)}</div><code>${escapeHtml(codeBuf.join("\n"))}</code></pre>`
            );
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

      // 标题 # ~ ######
      const hMatch = line.match(/^(#{1,6})\s+(.*)$/);
      if (hMatch) {
        const level = hMatch[1].length;
        out.push(`<h${level} class="md-heading md-h${level}">${formatInlineMarkdown(hMatch[2])}</h${level}>`);
        i++;
        continue;
      }

      // Markdown 表格 | a | b |
      if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
        const tableRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
          tableRows.push(lines[i].trim());
          i++;
        }
        if (tableRows.length >= 1) {
          let tableHtml = '<div class="md-table-wrap"><table class="md-table">';
          tableRows.forEach((r, idx) => {
            // 跳过 | :--- | :--- | 分隔行
            if (/^\|[\s:|-]+\|$/.test(r)) return;
            const cells = r
              .slice(1, -1)
              .split("|")
              .map((c) => c.trim());
            const cellTag = idx === 0 ? "th" : "td";
            tableHtml += `<tr>${cells.map((c) => `<${cellTag}>${formatInlineMarkdown(c)}</${cellTag}>`).join("")}</tr>`;
          });
          tableHtml += "</table></div>";
          out.push(tableHtml);
        }
        continue;
      }

      // 列表项 (- / * / 1.)
      if (/^(\s*[-*+]|\s*\d+\.)\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^(\s*[-*+]|\s*\d+\.)\s+/.test(lines[i])) {
          const itemText = lines[i].replace(/^(\s*[-*+]|\s*\d+\.)\s+/, "");
          items.push(`<li>${formatInlineMarkdown(itemText)}</li>`);
          i++;
        }
        out.push(`<ul class="md-list">${items.join("")}</ul>`);
        continue;
      }

      // 引用块 >
      if (trimmed.startsWith(">")) {
        const qText = trimmed.replace(/^>\s?/, "");
        out.push(`<blockquote class="md-quote">${formatInlineMarkdown(qText)}</blockquote>`);
        i++;
        continue;
      }

      // 普通段落
      out.push(`<p class="md-para">${formatInlineMarkdown(line)}</p>`);
      i++;
    }

    if (inCode && codeBuf.join("\n").trim()) {
      out.push(`<pre class="md-code-block"><code>${escapeHtml(codeBuf.join("\n"))}</code></pre>`);
    }

    if (out.length === 0) return "";
    return `<div class="segment-md" data-seg-id="${seg.id}">${out.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段扩展语言 1: Python (.py) 专属结构化渲染器
  // 自动识别模块 Docstring、Import 依赖组与 Python 语法高亮，无空白冗余框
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
        // 高亮行尾注释
        s = s.replace(/(\s+#.*)$/, '<span class="py-comment">$1</span>');
        // 高亮核心 Python 关键字
        s = s.replace(
          /\b(def|class|return|import|from|as|async|await|if|elif|else|for|in|while|try|except|raise|with|pass|None|True|False|yield)\b/g,
          '<span class="py-kw">$1</span>'
        );
        return s;
      })
      .join("\n");
  }

  registerFormat([".py"], function renderPythonSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const lines = rawText.split("\n");
    // 剔除首尾纯空行，避免产生多余空白高度
    while (lines.length && !lines[0].trim()) lines.shift();
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    if (!lines.length) return "";

    return `<pre class="md-code-block py-code-segment" data-seg-id="${seg.id}" title="Python L${seg.start_line}-${seg.end_line}"><code>${highlightPythonCode(lines.join("\n"))}</code></pre>`;
  });

  // 预留其他纯文本格式 (.js, .ts, .json, .csv, .tex, .html) 的基础渲染接口，方便后续逐个接入
  registerFormat([".js", ".ts", ".json", ".csv", ".tex", ".html"], function renderCodeFallback(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    return `<pre class="md-code-block" data-seg-id="${seg.id}"><code>${escapeHtml(rawText.trim())}</code></pre>`;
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
  };

  // 1. @AI:LOCK 专属渲染器：微型 LOCK 标记 + 函数名 + 作用注释（紧凑两行结构）
  registerTagCard("LOCK", function renderLockCard(seg, filename) {
    const sig = escapeHtml(seg.signature || "(未命名锁定块)");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const hiddenCount = seg.hidden_line_count || 0;
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-lock ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:LOCK · ${escapeHtml(seg.meaning)} (${escapeHtml(seg.behavior)}) — 点击窗口化查看/修改">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-lock">${TAG_ICONS.LOCK} LOCK</span>
          <code class="ai-signature-code">${sig}</code>
          ${hiddenCount > 0 ? `<span class="ai-fold-pill">已折叠 ${hiddenCount} 行</span>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line"># ${purpose}</div>` : ""}
      </div>
    `;
  });

  // 2. @AI:EDIT 专属渲染器：微型 EDIT 标记 + 焦点代码
  registerTagCard("EDIT", function renderEditCard(seg, filename) {
    const sig = escapeHtml(seg.signature || "");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const body = escapeHtml(seg.hidden_body || "");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-edit ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:EDIT · ${escapeHtml(seg.meaning)} (${escapeHtml(seg.behavior)}) — 点击窗口化编辑">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-edit">${TAG_ICONS.EDIT} EDIT</span>
          ${sig ? `<code class="ai-signature-code">${sig}</code>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line"># ${purpose}</div>` : ""}
        ${body ? `<pre class="ai-expanded-code"><code>${body}</code></pre>` : ""}
      </div>
    `;
  });

  // 3. @AI:SKIP 专属渲染器：微型 SKIP 标记 + 单行弱化备注
  registerTagCard("SKIP", function renderSkipCard(seg, filename) {
    const summary = escapeHtml(seg.signature || seg.purpose_comment || "(无关注释草稿)");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-skip ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:SKIP · 发往 AI 时自动忽略 — 点击编辑备注">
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
      <div class="ai-card ai-card-${lower} ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:${tag} · ${escapeHtml(seg.meaning)} (${escapeHtml(seg.behavior)}) — 点击编辑">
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
    if (!flowchart || !Array.isArray(flowchart.nodes) || flowchart.nodes.length === 0) {
      return `<div class="flow-empty">当前文档暂无结构节点</div>`;
    }

    const callEdgesByFrom = {};
    (flowchart.edges || []).forEach((e) => {
      if (e.kind === "call") {
        if (!callEdgesByFrom[e.from]) callEdgesByFrom[e.from] = [];
        callEdgesByFrom[e.from].push(e);
      }
    });

    const nodeHtmlList = flowchart.nodes.map((node, idx) => {
      const isHeading = node.node_type === "heading";
      const tag = (node.tag || "SECTION").toUpperCase();
      const lowerTag = tag.toLowerCase();
      const icon = isHeading ? "📑" : TAG_ICONS[tag] || "🏷️";
      const calls = callEdgesByFrom[node.id] || [];
      const callBadges = calls
        .map((c) => `<span class="flow-call-badge" title="函数调用依赖">🔗 ${escapeHtml(c.label)}</span>`)
        .join("");

      const connector =
        idx < flowchart.nodes.length - 1
          ? `<div class="flow-connector"><span class="flow-arrow">&darr;</span></div>`
          : "";

      return `
        <div class="flow-step-wrap">
          <div class="flow-node flow-node-${lowerTag}" data-seg-id="${node.seg_id}" data-node-type="${node.node_type}" title="点击定位或窗口化编辑 (L${node.start_line})">
            <div class="flow-node-top">
              <span class="flow-node-badge ai-badge-${lowerTag}">${icon} ${isHeading ? "章节" : tag}</span>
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
