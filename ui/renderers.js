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
  let activeRenderDocPath = "";

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function extractHtmlAttr(attrStr, attrName) {
    if (!attrStr) return "";
    const re = new RegExp(`\\b${attrName}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s"'>]+))`, "i");
    const m = String(attrStr).match(re);
    return m ? (m[1] ?? m[2] ?? m[3] ?? "").trim() : "";
  }

  function resolveAssetUrl(rawSrc) {
    const src = String(rawSrc || "").trim();
    if (!src) return "";
    if (/^(https?:\/\/|data:|blob:|\/api\/asset|\/ui\/)/i.test(src)) {
      return src;
    }
    const cleanRel = src.replace(/^\.\//, "");
    return `/api/asset?path=${encodeURIComponent(cleanRel)}&doc=${encodeURIComponent(activeRenderDocPath || "")}`;
  }

  function renderInlineCodeBadge(rawCodeText) {
    const codeText = escapeHtml(rawCodeText);
    const trimmedCode = String(rawCodeText || "").trim();
    if (
      /^(?:\.{0,2}\/)?[a-zA-Z0-9_.\-\/\u4e00-\u9fa5]+\.(?:md|markdown|mdx|mdc|txt|csv|tsv|py|js|mjs|cjs|ts|mts|cts|tsx|jsx|json|yaml|yml|toml|conf|ini|env|sh|bash|zsh|html|htm|vue|svelte|xml|svg|php|phtml|css|scss|less|go|rs|c|h|cpp|cc|cxx|hpp|hh|hxx|java|cs|swift|kt|kts|r|sql|jl|lua|rb)(?:#L?\d+(?:-L?\d+)?)?$/i.test(
        trimmedCode
      )
    ) {
      return `<code class="inline-code md-file-ref" data-vibe-href="${escapeHtml(trimmedCode)}" title="点击跳转打开: ${escapeHtml(trimmedCode)}">📄 ${codeText}</code>`;
    }
    return `<code class="inline-code">${codeText}</code>`;
  }

  function renderHtmlImgTag(attrStr) {
    const rawSrc = extractHtmlAttr(attrStr, "src");
    if (!rawSrc) return "";
    const resolvedSrc = resolveAssetUrl(rawSrc);
    const alt = extractHtmlAttr(attrStr, "alt");
    const title = extractHtmlAttr(attrStr, "title") || alt;
    const width = extractHtmlAttr(attrStr, "width");
    const height = extractHtmlAttr(attrStr, "height");
    const styleParts = ["max-width:100%", "height:auto"];
    if (width) {
      styleParts.push(`width:${/^\d+$/.test(width) ? width + "px" : width}`);
    }
    if (height && !width) {
      styleParts.push(`max-height:${/^\d+$/.test(height) ? height + "px" : height}`);
    }
    return `<img class="md-inline-img" src="${escapeHtml(resolvedSrc)}" alt="${escapeHtml(alt)}" title="${escapeHtml(title)}" style="${escapeHtml(styleParts.join(";"))}" loading="lazy" />`;
  }

  function formatInlineMarkdown(line) {
    const inlineTokens = [];
    const stash = (html) => {
      const idx = inlineTokens.length;
      inlineTokens.push(html);
      return `@@VIBE_INL_${idx}@@`;
    };

    let s = String(line || "");

    // 0a. 先提取行内代码 `code` 与 HTML <code>...</code>，防止代码内的符号被当成标签或 Markdown
    s = s.replace(/`([^`]+)`/g, (_, codeText) => stash(renderInlineCodeBadge(codeText)));
    s = s.replace(/<code\b[^>]*>([\s\S]*?)<\/code>/gi, (_, codeText) => stash(renderInlineCodeBadge(codeText)));

    // 0b. 提取 HTML <img ...> 标签（支持跨行属性拼接后的 <img src="..." width="100%">）
    s = s.replace(/<img\b([\s\S]*?)\/?>/gi, (full, attrStr) => {
      const imgHtml = renderHtmlImgTag(attrStr);
      return imgHtml ? stash(imgHtml) : full;
    });

    // 0c. 提取 Markdown 图片语法 ![alt](src "title")（必须在 [text](url) 链接之前提取，兼容 [![badge](img)](url)）
    s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, rawAlt, rawTarget) => {
      const targetParts = rawTarget.trim().match(/^(\S+)(?:\s+["']([^"']*)["'])?$/);
      const rawSrc = targetParts ? targetParts[1] : rawTarget.trim();
      const resolvedSrc = resolveAssetUrl(rawSrc);
      const title = (targetParts && targetParts[2]) || rawAlt || rawSrc;
      return stash(
        `<img class="md-inline-img" src="${escapeHtml(resolvedSrc)}" alt="${escapeHtml(rawAlt)}" title="${escapeHtml(title)}" style="max-width:100%;height:auto;" loading="lazy" />`
      );
    });

    // 1a. 提取 HTML <a href="...">...</a> 链接（兼容语言切换栏 <a href="README.md">English</a> 等）
    s = s.replace(/<a\b([^>]*?)>([\s\S]*?)<\/a>/gi, (full, attrStr, innerRaw) => {
      const rawUrl = extractHtmlAttr(attrStr, "href");
      if (!rawUrl) return full;
      const isExt = /^(https?:\/\/|mailto:)/i.test(rawUrl.trim());
      const badge = isExt ? " ↗" : "";
      const cls = isExt ? "md-link md-link-ext" : "md-link md-link-int";
      const innerHtml = formatInlineMarkdown(innerRaw);
      const safeUrl = escapeHtml(rawUrl.trim());
      return stash(`<a class="${cls}" href="${safeUrl}" data-vibe-href="${safeUrl}" title="${safeUrl}">${innerHtml}${badge}</a>`);
    });

    // 1b. 提取 Markdown 链接 [text](url) 为占位令牌
    s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, rawLabel, rawUrl) => {
      const cleanUrl = rawUrl.trim();
      const isExt = /^(https?:\/\/|mailto:)/i.test(cleanUrl);
      const badge = isExt && !rawLabel.includes("@@VIBE_INL_") ? " ↗" : "";
      const cls = isExt ? "md-link md-link-ext" : "md-link md-link-int";
      const safeUrl = escapeHtml(cleanUrl);
      const formattedLabel = formatInlineMarkdown(rawLabel);
      return stash(`<a class="${cls}" href="${safeUrl}" data-vibe-href="${safeUrl}" title="${safeUrl}">${formattedLabel}${badge}</a>`);
    });

    // 1c. 提取安全的行内 HTML 排版标签 (<br>, <b>, <strong>, <i>, <em>, <kbd>, <mark>, <sub>, <sup>, <del>, <u>, <small>)
    s = s.replace(/<br\s*\/?>/gi, () => stash("<br />"));
    s = s.replace(/<hr\s*\/?>/gi, () => stash('<hr class="md-divider" />'));
    s = s.replace(/<(\/?)(b|strong|i|em|u|s|del|ins|mark|kbd|sub|sup|small)\b[^>]*>/gi, (_, slash, tagRaw) => {
      const t = tagRaw.toLowerCase();
      const isClose = slash === "/";
      const tagMap = {
        b: "strong",
        strong: "strong",
        i: "em",
        em: "em",
        u: "u",
        s: "del",
        del: "del",
        ins: "ins",
        mark: "mark",
        kbd: "kbd",
        sub: "sub",
        sup: "sup",
        small: "small",
      };
      const mapped = tagMap[t] || "span";
      if (isClose) return stash(`</${mapped}>`);
      if (mapped === "mark") return stash('<mark class="md-mark">');
      if (mapped === "del") return stash('<del class="md-del">');
      if (mapped === "kbd") return stash('<kbd class="md-kbd">');
      return stash(`<${mapped}>`);
    });

    // 对剩余普通文本执行 HTML 转义
    s = escapeHtml(s);

    // 3. 裸 URL 自动转可点击链接 (http:// 或 https://)
    s = s.replace(/(^|[\s(：:])((?:https?:\/\/)[^\s<)"'`]+)/g, (_, prefix, url) => {
      if (url.includes("@@VIBE_INL_")) return `${prefix}${url}`;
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

    // 8. 还原所有行内 HTML / 链接 / 图片 / 代码占位令牌（多轮展开以支持嵌套如 <a><img></a>）
    for (let pass = 0; pass < 4 && s.includes("@@VIBE_INL_"); pass++) {
      s = s.replace(/@@VIBE_INL_(\d+)@@/g, (_, idx) => inlineTokens[Number(idx)] || "");
    }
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
    return highlightGenericCode(code, {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      kwClass: "js-kw",
      keywords:
        "import|export|default|from|as|require|module|exports|function|async|await|const|let|var|return|class|extends|new|if|else|for|of|in|while|do|switch|case|break|continue|try|catch|finally|throw|typeof|instanceof|void|delete|yield|static|get|set|super|this|true|false|null|undefined",
      types:
        "Promise|Array|Map|Set|Record|Date|RegExp|Error|Object|Number|String|Boolean|Symbol|BigInt|Uint8Array|Buffer|process|__dirname|__filename|globalThis",
    });
  }

  function highlightTsCode(code, isJsx = false) {
    return highlightGenericCode(code, {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      kwClass: "ts-kw",
      decoratorPrefix: "@",
      jsxTags: isJsx,
      keywords:
        "import|export|default|from|as|type|interface|enum|namespace|declare|abstract|implements|readonly|keyof|infer|is|satisfies|override|public|private|protected|function|async|await|const|let|var|return|class|extends|new|if|else|for|of|in|while|do|switch|case|break|continue|try|catch|finally|throw|typeof|instanceof|void|delete|yield|static|get|set|super|this|true|false|null|undefined",
      types:
        "string|number|boolean|unknown|never|any|void|object|symbol|bigint|Promise|Array|Map|Set|Record|Partial|Required|Readonly|Pick|Omit|ReturnType|React|FC|ReactNode|JSX",
    });
  }

  function highlightGenericCode(code, cfg) {
    const {
      commentLine = "//",
      blockStart = "/*",
      blockEnd = "*/",
      kwClass = "code-kw",
      keywords = "",
      types = "",
      decoratorPrefix = "",
      preprocessor = false,
      caseInsensitive = false,
      jsxTags = false,
    } = cfg || {};

    const kwRe = keywords
      ? new RegExp(`\\b(${keywords})\\b`, caseInsensitive ? "gi" : "g")
      : null;
    const typeRe = types
      ? new RegExp(`\\b(${types})\\b`, caseInsensitive ? "gi" : "g")
      : null;

    let inBlock = false;
    return String(code || "")
      .split("\n")
      .map((line) => {
        const trimmed = line.trim();
        if (inBlock) {
          if (blockEnd && line.includes(blockEnd)) {
            const endPos = line.indexOf(blockEnd) + blockEnd.length;
            inBlock = false;
            const cPart = line.slice(0, endPos);
            const rest = line.slice(endPos);
            return `<span class="py-comment">${escapeHtml(cPart)}</span>${rest ? highlightGenericCode(rest, cfg) : ""}`;
          }
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (commentLine && trimmed.startsWith(commentLine)) {
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (blockStart && trimmed.startsWith(blockStart)) {
          if (!blockEnd || !trimmed.includes(blockEnd) || trimmed.indexOf(blockEnd) < blockStart.length) {
            inBlock = true;
          }
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (preprocessor && trimmed.startsWith("#")) {
          return `<span class="py-decorator">${escapeHtml(line)}</span>`;
        }
        if (decoratorPrefix && trimmed.startsWith(decoratorPrefix)) {
          return `<span class="py-decorator">${escapeHtml(line)}</span>`;
        }

        // 逐字符分离注释与字符串，避免注释/字符串内部被错误高亮
        const tokens = [];
        const stash = (html) => {
          const idx = tokens.length;
          tokens.push(html);
          return `\x00CG${idx}\x00`;
        };

        let out = "";
        let i = 0;
        const n = line.length;
        const clLen = commentLine ? commentLine.length : 0;
        const bsLen = blockStart ? blockStart.length : 0;
        const beLen = blockEnd ? blockEnd.length : 0;

        while (i < n) {
          if (blockStart && line.slice(i, i + bsLen) === blockStart) {
            const closeIdx = blockEnd ? line.indexOf(blockEnd, i + bsLen) : -1;
            if (closeIdx !== -1) {
              const segTxt = line.slice(i, closeIdx + beLen);
              out += stash(`<span class="py-comment">${escapeHtml(segTxt)}</span>`);
              i = closeIdx + beLen;
              continue;
            }
            inBlock = true;
            out += stash(`<span class="py-comment">${escapeHtml(line.slice(i))}</span>`);
            break;
          }
          if (commentLine && line.slice(i, i + clLen) === commentLine) {
            // 避免把 http:// 或 https:// 误判为 // 注释
            if (commentLine === "//" && i > 0 && line[i - 1] === ":") {
              out += escapeHtml(line[i]);
              i++;
              continue;
            }
            out += stash(`<span class="py-comment">${escapeHtml(line.slice(i))}</span>`);
            break;
          }
          const ch = line[i];
          if (ch === '"' || ch === "'" || ch === "`") {
            let j = i + 1;
            while (j < n) {
              if (line[j] === "\\" && j + 1 < n) {
                j += 2;
                continue;
              }
              if (line[j] === ch) {
                j++;
                break;
              }
              j++;
            }
            out += stash(`<span class="code-str">${escapeHtml(line.slice(i, j))}</span>`);
            i = j;
            continue;
          }
          out += escapeHtml(ch);
          i++;
        }

        if (jsxTags) {
          out = out.replace(/(&lt;\/?)([A-Z][a-zA-Z0-9_.]*|[a-z][a-z0-9-]*)(?=[\s&gt;\/])/g, (_m, lt, tag) => {
            return `${lt}${stash(`<span class="code-tag">${tag}</span>`)}`;
          });
        }
        if (kwRe) {
          out = out.replace(kwRe, (m) => stash(`<span class="${kwClass}">${m}</span>`));
        }
        if (typeRe) {
          out = out.replace(typeRe, (m) => stash(`<span class="code-type">${m}</span>`));
        }
        out = out.replace(/\b(\d+(?:\.\d+)?)\b/g, (m) => stash(`<span class="code-num">${m}</span>`));
        return out.replace(/\x00CG(\d+)\x00/g, (_m, idx) => tokens[Number(idx)]);
      })
      .join("\n");
  }

  function highlightCssCode(code) {
    let inBlock = false;
    return String(code || "")
      .split("\n")
      .map((line) => {
        const trimmed = line.trim();
        if (inBlock) {
          if (line.includes("*/")) {
            inBlock = false;
          }
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (trimmed.startsWith("/*")) {
          if (!trimmed.includes("*/")) inBlock = true;
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (trimmed.startsWith("//")) {
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        const tokens = [];
        const stash = (html) => {
          const idx = tokens.length;
          tokens.push(html);
          return `\x00CS${idx}\x00`;
        };
        let s = escapeHtml(line);
        s = s.replace(/(\/\*[\s\S]*?\*\/)/g, (m) => stash(`<span class="py-comment">${m}</span>`));
        s = s.replace(/(&quot;[^&]*?&quot;|'[^']*?')/g, (m) => stash(`<span class="code-str">${m}</span>`));
        s = s.replace(/(@[a-zA-Z-]+)/g, (m) => stash(`<span class="css-kw">${m}</span>`));
        s = s.replace(/(--[a-zA-Z0-9_-]+)/g, (m) => stash(`<span class="code-type">${m}</span>`));
        s = s.replace(/^(\s*)([a-zA-Z-]+)(\s*:)/, (_m, sp, prop, col) => `${sp}${stash(`<span class="code-prop">${prop}</span>`)}${col}`);
        s = s.replace(/(#[0-9a-fA-F]{3,8}\b|\b\d+(?:\.\d+)?(?:px|rem|em|vh|vw|%|s|ms|deg|fr)?\b)/g, '<span class="code-num">$1</span>');
        return s.replace(/\x00CS(\d+)\x00/g, (_m, idx) => tokens[Number(idx)]);
      })
      .join("\n");
  }

  function highlightHtmlCode(code) {
    const lines = String(code || "").split("\n");
    let mode = "html"; // "html" | "style" | "script" | "comment"
    return lines
      .map((line) => {
        const low = line.trim().toLowerCase();
        if (mode === "comment") {
          if (low.includes("-->")) mode = "html";
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        if (mode === "style") {
          if (low.includes("</style>")) {
            mode = "html";
            return highlightHtmlLine(line);
          }
          return highlightCssCode(line);
        }
        if (mode === "script") {
          if (low.includes("</script>")) {
            mode = "html";
            return highlightHtmlLine(line);
          }
          return highlightJsCode(line);
        }
        if (low.startsWith("<!--")) {
          if (!low.includes("-->")) mode = "comment";
          return `<span class="py-comment">${escapeHtml(line)}</span>`;
        }
        const rendered = highlightHtmlLine(line);
        if (/^<style\b/.test(low) && !low.includes("</style>")) {
          mode = "style";
        } else if (/^<script\b/.test(low) && !/\bsrc\s*=/.test(low) && !low.includes("</script>")) {
          mode = "script";
        }
        return rendered;
      })
      .join("\n");
  }

  function highlightHtmlLine(line) {
    const tokens = [];
    const stash = (html) => {
      const idx = tokens.length;
      tokens.push(html);
      return `\x00HT${idx}\x00`;
    };
    let s = escapeHtml(line);
    s = s.replace(/(&lt;!--[\s\S]*?--&gt;)/g, (m) => stash(`<span class="py-comment">${m}</span>`));
    s = s.replace(/(&lt;!DOCTYPE[^&]*?&gt;)/gi, (m) => stash(`<span class="py-decorator">${m}</span>`));
    s = s.replace(/(&lt;\/?)([a-zA-Z][a-zA-Z0-9-]*)([\s\S]*?)(\/?&gt;)/g, (_m, open, tag, attrs, close) => {
      const attrHl = attrs.replace(
        /(\s+)([a-zA-Z:@_-]+)(\s*=\s*)(&quot;[^&]*?&quot;|'[^']*?')/g,
        '$1<span class="code-attr">$2</span>$3<span class="code-str">$4</span>'
      );
      return stash(`${open}<span class="code-tag">${tag}</span>${attrHl}${close}`);
    });
    return s.replace(/\x00HT(\d+)\x00/g, (_m, idx) => tokens[Number(idx)]);
  }

  // ---------------------------------------------------------------------------
  // Shell 常见函数 / 内置指令 / 系统命令 / 测试算子 / 特殊变量 悬浮释义词典 (中英双语)
  // ---------------------------------------------------------------------------
  const SHELL_TOKEN_DOCS = {
    // 1. Shell 核心内置指令与控制流
    set: {
      cat_zh: "🛡️ Shell 安全与选项",
      cat_en: "🛡️ Shell Option",
      zh: "设置 Shell 运行模式。常见组合 `set -euo pipefail`：`-e` 遇错立即终止脚本、`-u` 引用未定义变量时报错、`-o pipefail` 管道中任一命令失败即视为整条管道失败。",
      en: "Configure shell execution flags. `set -euo pipefail` exits on error (-e), undefined variables (-u), and pipeline failures (-o pipefail).",
    },
    pipefail: {
      cat_zh: "🛡️ 管道失败检测",
      cat_en: "🛡️ Pipeline Safety",
      zh: "`set -o pipefail`：确保管道 `cmd1 | cmd2` 中任意一环返回非 0 状态码时，整条管道返回失败，防止错误被静默吞没。",
      en: "Ensures a pipeline returns a non-zero status if any command in the pipe fails.",
    },
    "-euo": {
      cat_zh: "🛡️ 严格安全标志",
      cat_en: "🛡️ Strict Mode Flags",
      zh: "组合标志：`-e` (遇错退出) + `-u` (未声明变量报错) + `-o` (配合 pipefail 开启管道错误传递)。",
      en: "Combined strict flags: -e (exit on error), -u (unset var error), -o (option name follows).",
    },
    export: {
      cat_zh: "🐚 内置变量指令",
      cat_en: "🐚 Shell Builtin",
      zh: "将变量导出为全局环境变量，使当前脚本后续启动的所有子进程（如 `python3`、`node`、子脚本）都能读取该变量。",
      en: "Marks variables to be passed to child processes in the environment.",
    },
    local: {
      cat_zh: "🐚 函数作用域",
      cat_en: "🐚 Function Scope",
      zh: "在 Shell 函数内部声明局部变量，仅在该函数体内部生效，防止污染全局环境变量。",
      en: "Declares a variable restricted to the current shell function scope.",
    },
    readonly: {
      cat_zh: "🐚 只读常量声明",
      cat_en: "🐚 Readonly Constant",
      zh: "将变量声明为只读常量，后续任何尝试修改或 unset 该变量的操作都会直接报错。",
      en: "Marks variables as unmodifiable constants.",
    },
    source: {
      cat_zh: "🐚 脚本加载指令",
      cat_en: "🐚 Source Script",
      zh: "在**当前 Shell 进程**上下文中读取并执行目标脚本（不开启子进程），常用于激活虚拟环境 `source venv/bin/activate` 或加载 `.env` 变量函数库。",
      en: "Executes a file within the current shell context, preserving variables and functions.",
    },
    shift: {
      cat_zh: "🐚 参数位移指令",
      cat_en: "🐚 Argument Shift",
      zh: "将位置参数向左移动一位（原 `$2` 变为 `$1`，`$#` 参数总数减 1），常用于 `while` 循环逐个解析命令行参数。",
      en: "Shifts positional parameters to the left ($2 becomes $1, etc.).",
    },
    trap: {
      cat_zh: "🐚 信号与退出钩子",
      cat_en: "🐚 Signal Trap",
      zh: "捕获系统信号或脚本退出事件并触发回调（如 `trap cleanup EXIT INT TERM`），用于脚本中止时自动清理临时目录或停止后台子进程。",
      en: "Registers a handler command to run when the shell receives signals or exits.",
    },
    eval: {
      cat_zh: "🐚 动态求值指令",
      cat_en: "🐚 Dynamic Eval",
      zh: "将参数拼接为字符串后，作为一条新的 Shell 命令进行二次解析并执行。",
      en: "Concatenates arguments into a command string and executes it in the current shell.",
    },
    exec: {
      cat_zh: "🐚 进程替换/流重定向",
      cat_en: "🐚 Process Replace",
      zh: "用新命令直接替换当前 Shell 进程（不再返回原脚本），或用于修改当前脚本的全局标准输入/输出重定向。",
      en: "Replaces the current shell process with the specified command without spawning a subshell.",
    },
    return: {
      cat_zh: "🐚 函数返回",
      cat_en: "🐚 Function Return",
      zh: "结束当前 Shell 函数并返回状态码（`0` 代表成功，`1~255` 代表异常状态）。",
      en: "Exits a shell function with the given return status code (0 = success).",
    },
    exit: {
      cat_zh: "🐚 脚本终止",
      cat_en: "🐚 Exit Script",
      zh: "立即终止当前 Shell 脚本进程并返回退出码（`exit 0` 表示成功完成，`exit 1` 表示执行失败）。",
      en: "Terminates the shell script with the specified exit status code.",
    },
    unset: {
      cat_zh: "🐚 销毁变量/函数",
      cat_en: "🐚 Unset Symbol",
      zh: "从当前 Shell 环境中移除指定的变量或函数定义。",
      en: "Removes variables or functions from the shell environment.",
    },
    read: {
      cat_zh: "🐚 标准输入读取",
      cat_en: "🐚 Read Input",
      zh: "从标准输入或管道读取一行文本并拆分为变量（推荐 `read -r` 禁用反斜杠转义，`-p` 显示提示语）。",
      en: "Reads a line from standard input into variables (`-r` prevents backslash escapes).",
    },
    echo: {
      cat_zh: "💬 标准输出打印",
      cat_en: "💬 Print Output",
      zh: "向终端标准输出打印文本并自动换行（`-n` 不输出末尾换行，`-e` 解析 `\\n`、`\\t` 等转义序列）。",
      en: "Prints text to standard output.",
    },
    printf: {
      cat_zh: "💬 格式化输出",
      cat_en: "💬 Formatted Print",
      zh: "按格式字符串（如 `%s`、`%d`、`\\n`）精确打印输出，跨 macOS / Linux 行为比 `echo` 更稳定。",
      en: "Formats and prints data according to a format string.",
    },
    wait: {
      cat_zh: "🐚 异步同步等待",
      cat_en: "🐚 Wait Subprocesses",
      zh: "阻塞等待后台异步任务（以 `&` 启动的子进程）全部执行完毕，并返回其退出状态码。",
      en: "Waits for background jobs to complete and returns their exit status.",
    },

    // 2. 路径解析与文件系统操作
    cd: {
      cat_zh: "📁 目录切换",
      cat_en: "📁 Change Directory",
      zh: "切换当前工作目录。经典用法：`cd \"$(dirname \"$0\")\"` 将工作目录切换到当前脚本自身所在的文件夹。",
      en: "Changes the current working directory.",
    },
    pwd: {
      cat_zh: "📁 当前路径获取",
      cat_en: "📁 Working Directory",
      zh: "Print Working Directory · 输出当前工作目录的完整绝对路径。",
      en: "Prints the absolute path of the current working directory.",
    },
    dirname: {
      cat_zh: "📁 父目录提取函数",
      cat_en: "📁 Directory Name",
      zh: "剥离路径末尾的文件名，返回其所在的父目录路径（如 `dirname /a/b/run.sh` 返回 `/a/b`）。",
      en: "Strips the last component from a file path, returning the parent directory.",
    },
    basename: {
      cat_zh: "📁 文件名提取函数",
      cat_en: "📁 Base Filename",
      zh: "剥离路径中的所有目录前缀，仅保留纯文件名（还可传第二个参数剥离后缀，如 `basename a.wav .wav` -> `a`）。",
      en: "Strips directory and optional suffix from filenames.",
    },
    realpath: {
      cat_zh: "📁 绝对路径规范化",
      cat_en: "📁 Canonical Path",
      zh: "解析路径中的所有符号链接（软链接）与 `./`、`../` 相对跳转，返回唯一的规范化绝对路径。",
      en: "Resolves all symlinks and relative segments to return the canonical absolute path.",
    },
    mkdir: {
      cat_zh: "📁 创建目录",
      cat_en: "📁 Make Directory",
      zh: "创建文件夹。高频用法 `mkdir -p`：按需递归创建所有不存在的父目录，且目录已存在时不会报错。",
      en: "Creates directories (`mkdir -p` creates parent directories as needed without error).",
    },
    rm: {
      cat_zh: "📁 删除文件/目录",
      cat_en: "📁 Remove Files",
      zh: "删除文件或目录。`-f` 忽略不存在的文件且不提示确认；`-r` / `-rf` 递归删除整个目录树（高危操作需谨慎校验变量非空）。",
      en: "Removes files or directories (`-f` force ignore missing, `-r` recursive).",
    },
    cp: {
      cat_zh: "📁 复制文件/目录",
      cat_en: "📁 Copy Files",
      zh: "复制文件或目录（`-r` / `-R` 递归复制整个目录树，`-f` 强制覆盖目标文件）。",
      en: "Copies files and directories (`-r` copies directories recursively).",
    },
    mv: {
      cat_zh: "📁 移动或重命名",
      cat_en: "📁 Move / Rename",
      zh: "移动文件/目录位置，或在同目录下对文件进行重命名。",
      en: "Moves or renames files and directories.",
    },
    ln: {
      cat_zh: "📁 符号链接创建",
      cat_en: "📁 Link Files",
      zh: "创建文件链接。常用 `ln -sf <源路径> <链接路径>` 创建或更新软链接（符号链接）。",
      en: "Creates file links (`ln -s` creates a symbolic link).",
    },
    chmod: {
      cat_zh: "📁 权限修改",
      cat_en: "📁 Change Mode",
      zh: "修改文件或目录的读写执行权限（如 `chmod +x run.sh` 为脚本添加可执行权限，`chmod 755` 设置标准可执行权限）。",
      en: "Changes file access permissions (`chmod +x` makes a script executable).",
    },
    chown: {
      cat_zh: "📁 归属权修改",
      cat_en: "📁 Change Owner",
      zh: "修改文件或目录的所属用户与用户组（如 `chown -R user:group dir`）。",
      en: "Changes file owner and group.",
    },
    mktemp: {
      cat_zh: "📁 安全临时文件/目录",
      cat_en: "📁 Temp File/Dir",
      zh: "安全创建带随机后缀的临时文件，或用 `mktemp -d` 创建唯一下载/构建临时目录，避免多进程命名冲突。",
      en: "Creates a temporary file or directory (`mktemp -d`) safely.",
    },
    ls: {
      cat_zh: "📁 目录列表",
      cat_en: "📁 List Directory",
      zh: "列出目录中的文件与子目录（`-la` 显示隐藏文件、权限、大小与修改时间）。",
      en: "Lists directory contents.",
    },
    cat: {
      cat_zh: "📄 文件读取与拼接",
      cat_en: "📄 Concatenate / Print",
      zh: "读取并打印文件内容到标准输出，或配合 `cat <<EOF > file` 将多行模板文本写入文件。",
      en: "Reads and outputs file contents or writes heredocs to a file.",
    },

    // 3. 文本搜索、JSON 与流处理
    grep: {
      cat_zh: "🔍 正则文本检索",
      cat_en: "🔍 Pattern Search",
      zh: "按正则表达式搜索匹配文本行。常用参数：`-E` 扩展正则、`-i` 忽略大小写、`-v` 反向排除、`-q` 静默模式（仅通过退出码 `$?` 判断是否匹配）。",
      en: "Searches text for lines matching a regular expression (`-E` extended regex, `-q` quiet).",
    },
    sed: {
      cat_zh: "✂️ 流式文本编辑",
      cat_en: "✂️ Stream Editor",
      zh: "流式非交互文本转换工具。常用于正则替换 `sed 's/旧内容/新内容/g'` 或删除/提取指定行。",
      en: "Stream editor for filtering and transforming text (`s/pattern/replacement/g`).",
    },
    awk: {
      cat_zh: "✂️ 结构化列处理",
      cat_en: "✂️ Column & Text Processor",
      zh: "按列分割与模式扫描处理文本（如 `awk '{print $2}'` 提取每行第 2 列，`awk -F':'` 指定分隔符）。",
      en: "Pattern scanning and column processing language (`awk '{print $1}'`).",
    },
    jq: {
      cat_zh: "📋 JSON 解析提取",
      cat_en: "📋 JSON Processor",
      zh: "命令行 JSON 处理神器。常用 `jq -r '.field'` 提取 JSON 字段并去除外层双引号，或格式化校验 JSON 输出。",
      en: "Command-line JSON parser and transformer (`jq -r '.key'` outputs raw strings).",
    },
    cut: {
      cat_zh: "✂️ 字段切割提取",
      cat_en: "✂️ Cut Fields",
      zh: "按分隔符切割每行文本并提取指定列（如 `cut -d',' -f1` 按逗号分割提取第 1 列）。",
      en: "Removes sections from each line of files (`-d` delimiter, `-f` field).",
    },
    tr: {
      cat_zh: "✂️ 字符转换与删除",
      cat_en: "✂️ Translate Characters",
      zh: "逐字符替换、压缩或删除（如 `tr '[:upper:]' '[:lower:]'` 转小写，`tr -d '\\r'` 清除换行回车符）。",
      en: "Translates, squeezes, or deletes characters from standard input.",
    },
    sort: {
      cat_zh: "✂️ 行排序工具",
      cat_en: "✂️ Sort Lines",
      zh: "对输入文本行排序（`-n` 按数值大小排序，`-r` 倒序，`-u` 排序同时去除重复行）。",
      en: "Sorts lines of text files (`-n` numeric, `-r` reverse, `-u` unique).",
    },
    uniq: {
      cat_zh: "✂️ 相邻去重统计",
      cat_en: "✂️ Unique Lines",
      zh: "过滤或统计相邻的重复行（通常先 `sort` 再管道传给 `uniq -c` 统计各行出现次数）。",
      en: "Reports or filters out repeated adjacent lines.",
    },
    wc: {
      cat_zh: "📊 行数/字数统计",
      cat_en: "📊 Word / Line Count",
      zh: "统计文本行数、词数或字节数。高频用法 `wc -l`：统计管道或文件的总行数。",
      en: "Counts lines (`wc -l`), words (`-w`), and bytes (`-c`).",
    },
    head: {
      cat_zh: "📄 截取前 N 行",
      cat_en: "📄 Output First Lines",
      zh: "输出文件或管道开头的前 N 行内容（如 `head -n 20` 查看前 20 行）。",
      en: "Outputs the first part of files (`head -n N`).",
    },
    tail: {
      cat_zh: "📄 截取末尾 / 追踪日志",
      cat_en: "📄 Output Last Lines",
      zh: "输出末尾 N 行（`tail -n 50`），或使用 `tail -f` 实时监听日志文件的新增输出。",
      en: "Outputs the last part of files (`tail -f` follows live log appends).",
    },
    find: {
      cat_zh: "🔍 目录树递归查找",
      cat_en: "🔍 Find Files",
      zh: "在目录层级中按条件查找文件（如 `find . -maxdepth 2 -name '*.sh' -type f`）。",
      en: "Searches for files in a directory hierarchy by name, type, or mtime.",
    },
    xargs: {
      cat_zh: "🔗 管道参数转换执行",
      cat_en: "🔗 Build & Execute Args",
      zh: "将标准输入中的多行文本转化为后续命令的命令行参数并批量执行（常用 `xargs -I {}` 占位替换）。",
      en: "Builds and executes command lines from standard input.",
    },
    tee: {
      cat_zh: "🔗 双向分流输出",
      cat_en: "🔗 Pipe Tee",
      zh: "从标准输入读取内容，同时在终端屏幕显示并写入到日志文件中（`tee -a` 为追加写入模式）。",
      en: "Reads from stdin and writes to both stdout and files simultaneously.",
    },

    // 4. 进程管理、网络诊断与归档
    lsof: {
      cat_zh: "🛠️ 端口与文件占用诊断",
      cat_en: "🛠️ List Open Files / Ports",
      zh: "List Open Files · 列出系统当前打开的文件句柄与网络端口连接。常见 `lsof -i :8765` 用于检测指定端口是否被进程占用。",
      en: "Lists open files and network sockets (`lsof -i :PORT` checks port usage).",
    },
    pkill: {
      cat_zh: "🛠️ 按名称终止进程",
      cat_en: "🛠️ Kill Process by Name",
      zh: "按进程名或完整命令行（`pkill -f 'app.py'`）匹配并发送信号终止目标进程。",
      en: "Looks up or signals processes based on name or full command line (`-f`).",
    },
    kill: {
      cat_zh: "🛠️ 发送进程信号",
      cat_en: "🛠️ Signal Process",
      zh: "向指定 PID 进程发送信号（默认发送 `TERM` 平滑退出，`kill -9` 发送 `SIGKILL` 强制立即杀死）。",
      en: "Sends a signal to a process by PID (`-9` forces immediate termination).",
    },
    nohup: {
      cat_zh: "🛠️ 后台持久化守护",
      cat_en: "🛠️ No Hangup Daemon",
      zh: "No Hangup · 忽略终端挂断信号（SIGHUP），配合末尾 `&` 让服务在后台持久运行。",
      en: "Runs a command immune to hangups, continuing in background after logout.",
    },
    sleep: {
      cat_zh: "⏱️ 延时等待",
      cat_en: "⏱️ Delay Execution",
      zh: "暂停当前脚本执行指定秒数（支持小数，如 `sleep 0.5` 等待 500 毫秒，常用于等待端口释放或服务就绪）。",
      en: "Suspends execution for a specified number of seconds.",
    },
    date: {
      cat_zh: "⏱️ 日期与时间戳",
      cat_en: "⏱️ Date & Timestamp",
      zh: "获取或格式化系统时间（如 `date +'%Y-%m-%d %H:%M:%S'` 生成日志时间戳，`date +%s` 获取秒级 Unix 时间戳）。",
      en: "Displays or formats the system date and time.",
    },
    curl: {
      cat_zh: "🌐 HTTP 网络请求",
      cat_en: "🌐 Transfer URL",
      zh: "发送 HTTP/HTTPS 请求或下载文件。常用 `-s` (静默)、`-f` (HTTP 错误返回非0)、`-L` (跟随重定向)、`-X POST`、`-H` (请求头)。",
      en: "Transfers data from or to a server using HTTP/HTTPS (`-s` silent, `-L` follow redirects).",
    },
    wget: {
      cat_zh: "🌐 网络文件下载",
      cat_en: "🌐 Network Downloader",
      zh: "命令行非交互式文件下载工具（`-O` 指定保存路径，`-q` 静默下载）。",
      en: "Non-interactive network file downloader.",
    },
    tar: {
      cat_zh: "📦 归档打包与解压",
      cat_en: "📦 Tape Archive",
      zh: "打包或解压归档文件：`tar -czf a.tar.gz dir/` (压缩打包)，`tar -xzf a.tar.gz` (解压)。",
      en: "Creates and extracts archive files (`-czf` compress gzip, `-xzf` extract).",
    },
    zip: {
      cat_zh: "📦 ZIP 压缩",
      cat_en: "📦 Zip Archive",
      zh: "将文件或目录压缩为 `.zip` 包（`zip -r out.zip dir/` 递归打包目录）。",
      en: "Packages and compresses files into a ZIP archive (`-r` recursive).",
    },
    unzip: {
      cat_zh: "📦 ZIP 解压",
      cat_en: "📦 Extract Zip",
      zh: "解压 `.zip` 压缩包（`-d` 指定解压目标目录，`-q` 安静模式）。",
      en: "Extracts files from a ZIP archive (`-d` target directory).",
    },
    open: {
      cat_zh: "🍎 macOS 原生打开",
      cat_en: "🍎 macOS Open",
      zh: "macOS 专属命令：使用系统默认应用程序打开文件、Finder 文件夹或 URL，或通过 `open -a AppName` 启动指定应用。",
      en: "macOS utility that opens files, directories, URLs, or applications.",
    },

    // 5. 开发、AI 与音视频运行时工具
    python3: {
      cat_zh: "🐍 Python 3 运行时",
      cat_en: "🐍 Python 3 Runtime",
      zh: "调用 Python 3 解释器执行 `.py` 脚本。常用 `-m` 运行模块（如 `python3 -m venv`）、`-c` 执行内联代码、`-u` 禁用输出缓冲。",
      en: "Executes Python 3 scripts, modules (`-m`), or inline code (`-c`).",
    },
    python: {
      cat_zh: "🐍 Python 运行时",
      cat_en: "🐍 Python Runtime",
      zh: "调用当前激活环境的 Python 解释器执行脚本。",
      en: "Executes Python scripts in the active environment.",
    },
    pip: {
      cat_zh: "🐍 Python 包管理",
      cat_en: "🐍 Python Package Installer",
      zh: "安装与管理 Python 依赖包（如 `pip install -r requirements.txt`）。",
      en: "Installs and manages Python packages.",
    },
    pip3: {
      cat_zh: "🐍 Python 3 包管理",
      cat_en: "🐍 Python 3 Package Installer",
      zh: "针对 Python 3 环境安装与管理依赖包。",
      en: "Installs Python 3 packages.",
    },
    uv: {
      cat_zh: "⚡ 极速 Python 环境工具",
      cat_en: "⚡ Fast Python Package/Env Manager",
      zh: "基于 Rust 的极速 Python 包与虚拟环境管理器（常见 `uv run`、`uv pip install`、`uv venv`）。",
      en: "Extremely fast Python package and project manager (`uv run`, `uv venv`).",
    },
    pytest: {
      cat_zh: "🧪 Python 测试运行器",
      cat_en: "🧪 Python Test Runner",
      zh: "运行 Python 单元测试与回归测试套件（`-v` 详细输出，`-k` 按名称过滤用例）。",
      en: "Runs Python test suites.",
    },
    ruff: {
      cat_zh: "⚡ Python 代码检查/格式化",
      cat_en: "⚡ Python Linter & Formatter",
      zh: "极速 Python 静态代码规范检查（`ruff check`）与格式化（`ruff format`）工具。",
      en: "Fast Python linter and code formatter.",
    },
    node: {
      cat_zh: "⚡ Node.js 运行时",
      cat_en: "⚡ Node.js Runtime",
      zh: "执行 `.js` / `.mjs` 脚本（`node --check file.js` 可在不运行代码的情况下仅做静态语法校验）。",
      en: "Executes JavaScript/ESM files (`node --check` validates syntax without running).",
    },
    npm: {
      cat_zh: "📦 Node 包与脚本管理",
      cat_en: "📦 Node Package Manager",
      zh: "管理前端/Node 依赖并执行 `package.json` 中的脚本（如 `npm run build`、`npm test`）。",
      en: "Manages Node.js dependencies and runs package scripts.",
    },
    npx: {
      cat_zh: "📦 Node 包直接执行器",
      cat_en: "📦 Execute Node Package",
      zh: "无需全局安装，直接运行本地 `node_modules/.bin` 或远程 npm 包中的命令行工具。",
      en: "Executes binaries from local or remote npm packages.",
    },
    ffmpeg: {
      cat_zh: "🎵 音视频合成与转码引擎",
      cat_en: "🎵 Audio/Video Processor",
      zh: "多媒体处理核心引擎（术力口/音频流水线高频工具）：`-i` 指定输入源、`-y` 覆盖输出、`-ar` 采样率（如 44100）、`-ac` 声道数、`-filter_complex` 混音滤镜。",
      en: "Multimedia framework to decode, encode, transcode, and mix audio/video streams.",
    },
    ffprobe: {
      cat_zh: "🎵 音视频元数据探测",
      cat_en: "🎵 Media Stream Analyzer",
      zh: "分析音频/视频文件的时长、采样率、声道与编码格式信息（常配合 `-of json` 与 `jq` 使用）。",
      en: "Gathers metadata from multimedia streams (duration, sample rate, codecs).",
    },
    git: {
      cat_zh: "🌿 版本控制工具",
      cat_en: "🌿 Git Version Control",
      zh: "执行代码仓库版本管理操作（`git status`、`git diff`、`git rev-parse` 等）。",
      en: "Distributed version control system command.",
    },
    clang: {
      cat_zh: "🔨 C/ObjC 原生编译器",
      cat_en: "🔨 C/ObjC Compiler",
      zh: "LLVM C / Objective-C / C++ 编译器（macOS 上常配合 `-framework Cocoa -framework WebKit` 编译原生应用）。",
      en: "LLVM native compiler for C, C++, and Objective-C.",
    },

    // 6. Shell 特殊内置变量与条件测试算子
    "$?": {
      cat_zh: "🔢 特殊状态变量",
      cat_en: "🔢 Exit Status Variable",
      zh: "保存**上一条命令执行后的退出状态码**：`0` 表示执行成功，非 `0`（如 `1`、`127`）表示发生错误。",
      en: "Holds the exit status code of the most recently executed foreground command (0 = success).",
    },
    "$#": {
      cat_zh: "🔢 参数计数变量",
      cat_en: "🔢 Argument Count",
      zh: "表示传递给当前脚本或 Shell 函数的**命令行参数总个数**（如 `if [ $# -lt 1 ]` 判断是否未传参）。",
      en: "Expands to the number of positional parameters passed to the script or function.",
    },
    "$@": {
      cat_zh: "🔢 全体参数列表",
      cat_en: "🔢 All Positional Args",
      zh: "代表传给脚本或函数的**所有参数**。写作 `\"$@\"` 时会将每个参数作为独立带引号的字符串原样转发（推荐写法）。",
      en: "Expands to all positional parameters as separate words when double-quoted (`\"$@\"`).",
    },
    "$*": {
      cat_zh: "🔢 合并参数列表",
      cat_en: "🔢 Single-String Args",
      zh: "代表所有位置参数，双引号下 `\"$*\"` 会将所有参数按 `IFS` 分隔符合并为单个字符串。",
      en: "Expands to all positional parameters merged as a single word when quoted.",
    },
    "$0": {
      cat_zh: "🔢 脚本自身路径",
      cat_en: "🔢 Script Name / Path",
      zh: "当前正在执行的 Shell 脚本自身的文件路径或命令名（常配合 `dirname \"$0\"` 定位脚本所在目录）。",
      en: "Expands to the name or path of the running shell script itself.",
    },
    "$1": {
      cat_zh: "🔢 第 1 个位置参数",
      cat_en: "🔢 1st Argument",
      zh: "传递给当前脚本或函数的第 1 个命令行参数（同理 `$2`、`$3` 分别代表第 2、第 3 个参数）。",
      en: "The first positional argument passed to the script or function.",
    },
    "$2": {
      cat_zh: "🔢 第 2 个位置参数",
      cat_en: "🔢 2nd Argument",
      zh: "传递给当前脚本或函数的第 2 个命令行参数。",
      en: "The second positional argument passed to the script or function.",
    },
    "$$": {
      cat_zh: "🔢 当前进程 PID",
      cat_en: "🔢 Current Shell PID",
      zh: "当前正在运行的 Shell 进程自身的进程号 (PID)，常用于生成不冲突的临时文件名。",
      en: "Expands to the process ID (PID) of the current shell.",
    },
    "$!": {
      cat_zh: "🔢 后台任务 PID",
      cat_en: "🔢 Last Background PID",
      zh: "最近一个放入后台异步执行（`&`）的子进程的进程号 (PID)，常用于后续 `wait $!` 或 `kill $!`。",
      en: "Expands to the process ID of the most recently started background job (`&`).",
    },
    "2>&1": {
      cat_zh: "🔀 流重定向语法",
      cat_en: "🔀 Stream Redirection",
      zh: "将标准错误输出（`stderr`, 文件描述符 2）重定向并合并到标准输出（`stdout`, 文件描述符 1），便于统一捕获日志或丢弃报错。",
      en: "Redirects standard error (fd 2) to the same destination as standard output (fd 1).",
    },
    "/dev/null": {
      cat_zh: "🕳️ 空设备 (静默丢弃)",
      cat_en: "🕳️ Null Device",
      zh: "类 Unix 系统的“黑洞”空设备文件。重定向到 `>/dev/null 2>&1` 表示静默运行命令，丢弃一切正常与错误输出。",
      en: "System null device that discards all data written to it (`>/dev/null 2>&1` silences output).",
    },
    "-f": {
      cat_zh: "🔍 条件测试 / 参数标志",
      cat_en: "🔍 File Test / Flag",
      zh: "在条件判断 `[[ -f path ]]` 中表示**检测目标路径是否存在且为一个常规文件**；在 `rm -f` / `pkill -f` 中表示强制执行或全命令行匹配。",
      en: "In `[[ -f file ]]`, tests if path exists and is a regular file; in `rm -f`, forces removal.",
    },
    "-d": {
      cat_zh: "🔍 目录存在测试",
      cat_en: "🔍 Directory Test",
      zh: "在条件判断 `[[ -d path ]]` 中表示**检测目标路径是否存在且为一个文件夹（目录）**。",
      en: "In `[[ -d dir ]]`, returns true if the path exists and is a directory.",
    },
    "-e": {
      cat_zh: "🔍 路径存在 / 遇错即停",
      cat_en: "🔍 Path Exists / Exit on Error",
      zh: "在 `[[ -e path ]]` 中检测文件或目录是否存在；在 `set -e` 中表示任何命令返回非 0 状态码时立即终止脚本。",
      en: "In `[[ -e path ]]`, tests if path exists; in `set -e`, exits immediately on command error.",
    },
    "-z": {
      cat_zh: "🔍 空字符串测试",
      cat_en: "🔍 Empty String Test",
      zh: "在条件判断 `[[ -z \"$VAR\" ]]` 中表示**检测字符串长度是否为 0（即变量为空或未设置）**。",
      en: "In `[[ -z \"$VAR\" ]]`, returns true if the string length is zero (empty).",
    },
    "-n": {
      cat_zh: "🔍 非空字符串测试",
      cat_en: "🔍 Non-Empty String Test",
      zh: "在条件判断 `[[ -n \"$VAR\" ]]` 中表示**检测字符串是否非空（长度大于 0）**。",
      en: "In `[[ -n \"$VAR\" ]]`, returns true if the string is non-empty.",
    },
    "-lt": {
      cat_zh: "🔍 整数小于 (<)",
      cat_en: "🔍 Less Than (<)",
      zh: "Less Than · 数值比较算子：判断左侧整数是否**小于**右侧整数（如 `[ $# -lt 1 ]` 判断参数个数小于 1）。",
      en: "Numeric comparison: returns true if left integer is less than right integer.",
    },
    "-gt": {
      cat_zh: "🔍 整数大于 (>)",
      cat_en: "🔍 Greater Than (>)",
      zh: "Greater Than · 数值比较算子：判断左侧整数是否**大于**右侧整数。",
      en: "Numeric comparison: returns true if left integer is greater than right integer.",
    },
    "-eq": {
      cat_zh: "🔍 整数等于 (==)",
      cat_en: "🔍 Equal To (==)",
      zh: "Equal · 数值比较算子：判断两个整数是否相等（如 `[ $? -eq 0 ]` 判断上一条命令是否成功）。",
      en: "Numeric comparison: returns true if two integers are equal.",
    },
    "-ne": {
      cat_zh: "🔍 整数不等于 (!=)",
      cat_en: "🔍 Not Equal (!=)",
      zh: "Not Equal · 数值比较算子：判断两个整数是否不相等。",
      en: "Numeric comparison: returns true if two integers are not equal.",
    },
  };

  // 存储当前打开的 Shell 脚本内部自定义函数的符号表 (funcName -> { line, title, desc })
  const localShellFuncs = new Map();

  function clearLocalShellFuncs() {
    localShellFuncs.clear();
  }

  function registerLocalShellFunc(name, info) {
    if (name) localShellFuncs.set(name, info);
  }

  function getShellTokenDoc(token) {
    if (!token) return null;
    const clean = String(token).trim();
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";

    if (localShellFuncs.has(clean)) {
      const fnInfo = localShellFuncs.get(clean);
      return {
        token: `${clean}()`,
        category: isEn ? `📌 Script Function · L${fnInfo.line}` : `📌 脚本内定义函数 · L${fnInfo.line}`,
        desc: fnInfo.desc || (isEn ? "User-defined shell function in this script." : "当前脚本内定义的自定义 Shell 函数。"),
      };
    }

    // 处理 ${VAR:-default} 或 ${VAR} 形式的变量回退语法解释
    if (/^\$\{[^}]+\}$/.test(clean)) {
      if (clean.includes(":-")) {
        const parts = clean.slice(2, -1).split(":-");
        return {
          token: clean,
          category: isEn ? "🔧 Default Value Expansion" : "🔧 变量默认值展开语法",
          desc: isEn
            ? `Reads variable \`$${parts[0]}\`; if unset or empty, falls back to default value \`${parts.slice(1).join(":-")}\`.`
            : `读取环境变量 \`$${parts[0]}\`；若该变量未定义或为空字符串，则自动使用默认值 \`${parts.slice(1).join(":-")}\`。`,
        };
      }
      if (clean.includes("%") || clean.includes("#")) {
        return {
          token: clean,
          category: isEn ? "🔧 Parameter Substring Strip" : "🔧 变量前后缀剥离语法",
          desc: isEn
            ? "Shell parameter expansion that strips matching prefix (`#`) or suffix (`%`) from the variable value."
            : "Shell 参数展开语法：从变量值中剥离匹配的后缀（`%`）或前缀（`#`），常用于替换文件扩展名。",
        };
      }
    }

    const entry = SHELL_TOKEN_DOCS[clean];
    if (entry) {
      return {
        token: clean,
        category: isEn ? entry.cat_en : entry.cat_zh,
        desc: isEn ? entry.en : entry.zh,
      };
    }
    return null;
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
        // 分离行尾注释（避免字符串内的 # 误判）
        let codePart = line;
        let commentPart = "";
        const commentMatch = line.match(/^([^"']*?|\s*[^#]*?)\s+(#.*)$/);
        if (commentMatch && !commentMatch[1].includes("${#")) {
          codePart = commentMatch[1];
          commentPart = " " + commentMatch[2];
        }

        const tokens = [];
        const stash = (html) => {
          const id = `\x00SH${tokens.length}\x00`;
          tokens.push(html);
          return id;
        };

        let s = escapeHtml(codePart);

        // 0. 特殊重定向与设备 (/dev/null, 2>&1) 支持悬浮释义
        s = s.replace(/(2&gt;&amp;1|\/dev\/null)/g, (m) => {
          const rawTok = m === "2&gt;&amp;1" ? "2>&1" : m;
          return stash(`<span class="sh-flag sh-has-tip" data-sh-token="${rawTok}">${m}</span>`);
        });

        // 1. 识别脚本中引用的项目子脚本路径（支持点击直接跳转！）
        s = s.replace(
          /([a-zA-Z0-9_./-]+\.(?:py|sh|bash|zsh|mjs|js|ts|json|yaml|yml|md))\b/g,
          (m) => {
            const cleanRef = m.replace(/^\$\{[A-Z0-9_]+\}\//, "").replace(/^\$[A-Z0-9_]+\//, "");
            return stash(`<span class="md-file-ref" data-vibe-href="${cleanRef}" title="点击跳转脚本: ${cleanRef}">${m}</span>`);
          }
        );

        // 2. Shell 环境变量与参数替换 ($VAR, ${VAR:-default}, $1, $@, $?)
        s = s.replace(
          /(\$\{[a-zA-Z0-9_:#?+-/=*@!%]+\}|\$[a-zA-Z_][a-zA-Z0-9_]*|\$[0-9@*#?$!_-])/g,
          (m) => {
            const hasDoc = Boolean(getShellTokenDoc(m));
            const tipAttr = hasDoc ? ` sh-has-tip" data-sh-token="${m}` : "";
            return stash(`<span class="sh-var${tipAttr}">${m}</span>`);
          }
        );

        // 3. 命令行 Flags (--flag, -f, -euo)
        s = s.replace(
          /(\s)(--?[a-zA-Z0-9][a-zA-Z0-9_-]*)(?=\s|=|\]|$)/g,
          (_m, sp, flag) => {
            const hasDoc = Boolean(SHELL_TOKEN_DOCS[flag]);
            const tipAttr = hasDoc ? ` sh-has-tip" data-sh-token="${flag}` : "";
            return `${sp}${stash(`<span class="sh-flag${tipAttr}">${flag}</span>`)}`;
          }
        );

        // 4. Shell 控制流关键字与内置指令 (带悬浮释义)
        s = s.replace(
          /\b(if|then|else|elif|fi|for|in|do|done|while|until|case|esac|function|return|exit|local|export|readonly|source|set|unset|shift|trap|eval|exec|wait|pipefail)\b/g,
          (m) => {
            const hasDoc = Boolean(SHELL_TOKEN_DOCS[m]);
            const tipAttr = hasDoc ? ` sh-has-tip" data-sh-token="${m}` : "";
            return stash(`<span class="sh-kw${tipAttr}">${m}</span>`);
          }
        );

        // 5. 常用 CLI 工具与运行时命令高亮 (全部支持悬浮释义)
        s = s.replace(
          /\b(echo|printf|read|cd|pwd|mkdir|rm|cp|mv|ln|ls|cat|grep|sed|awk|find|xargs|sort|uniq|wc|head|tail|cut|tr|chmod|chown|tar|zip|unzip|curl|wget|git|docker|kubectl|npm|npx|pnpm|yarn|node|python|python3|pip|pip3|uv|pytest|ruff|ffmpeg|ffprobe|jq|open|clang|make|brew|nohup|kill|pkill|lsof|sleep|date|basename|dirname|realpath|mktemp|tee)\b/g,
          (m) => {
            const hasDoc = Boolean(SHELL_TOKEN_DOCS[m]);
            const tipAttr = hasDoc ? ` sh-has-tip" data-sh-token="${m}` : "";
            return stash(`<span class="sh-cmd${tipAttr}">${m}</span>`);
          }
        );

        // 6. 脚本内自定义函数的声明与调用高亮 (支持悬浮查看该函数的作用注释)
        s = s.replace(/\b([a-zA-Z_][a-zA-Z0-9_-]*)\b/g, (m) => {
          if (localShellFuncs.has(m)) {
            return stash(`<span class="sh-fn-call sh-has-tip" data-sh-token="${m}">${m}</span>`);
          }
          return m;
        });

        s = s.replace(/\x00SH(\d+)\x00/g, (_m, idx) => tokens[Number(idx)]);

        if (commentPart) {
          s += `<span class="py-comment">${escapeHtml(commentPart)}</span>`;
        }
        return s;
      })
      .join("\n");
  }

  const FENCED_HIGHLIGHTERS = new Map();

  function registerFencedHighlighter(aliases, fn) {
    (Array.isArray(aliases) ? aliases : [aliases]).forEach((a) => {
      FENCED_HIGHLIGHTERS.set(String(a).toLowerCase(), fn);
    });
  }

  registerFencedHighlighter(["python", "py"], highlightPythonCode);
  registerFencedHighlighter(["javascript", "js", "mjs", "cjs", "commonjs", "json"], highlightJsCode);
  registerFencedHighlighter(["jsx"], (c) => highlightTsCode(c, true));
  registerFencedHighlighter(["ts", "typescript", "mts", "cts"], (c) => highlightTsCode(c, false));
  registerFencedHighlighter(["tsx"], (c) => highlightTsCode(c, true));
  registerFencedHighlighter(["html", "htm", "xml"], highlightHtmlCode);
  registerFencedHighlighter(["css", "scss", "less"], highlightCssCode);
  registerFencedHighlighter(["bash", "sh", "zsh", "shell", "text", "tree"], (c, lang) => highlightShellOrTree(c, lang));

  function renderFencedCodeBlock(lang, rawCode, line) {
    const normLang = String(lang || "text").toLowerCase();
    const hlFn = FENCED_HIGHLIGHTERS.get(normLang);
    const highlighted = hlFn ? hlFn(rawCode, normLang) : escapeHtml(rawCode);
    return `<pre class="md-code-block" data-content-line="${line}"><div class="md-code-lang">${escapeHtml(normLang)}</div><code>${highlighted}</code></pre>`;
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
            <div class="txt-banner-card py-interactive-block" data-content-line="${seg.start_line + i}" data-seg-id="${seg.id}" title="L${seg.start_line + i}-L${seg.start_line + j}">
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
        htmlParts.push(`<h${level} data-content-line="${seg.start_line + i}" class="md-heading md-h${level}">${formatInlineMarkdown(hMatch[2])}</h${level}>`);
        i++;
        continue;
      }

      // 普通 TXT 文本行保留原始换行与空格层次
      htmlParts.push(`<div class="txt-line">${formatInlineMarkdown(line)}</div>`);
      i++;
    }

    if (htmlParts.length === 0) return "";
    return `<div class="segment-txt vibe-editable-module py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑此文本模块 (L${seg.start_line}-${seg.end_line})"><span class="module-edit-pill">✏️ 快速编辑 L${seg.start_line}-${seg.end_line}</span>${htmlParts.join("")}</div>`;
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
    let fenceLine = seg.start_line;
    let fenceMark = seg.fence_marker || "```";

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
          <div class="md-frontmatter-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 YAML Frontmatter (L1-L${fmEnd + 1})">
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

      // A shorter or different fence inside a sample is literal source.
      if (inCode) {
        if (trimmed.startsWith(fenceMark) && /^(`+|~+)$/.test(trimmed)) {
          inCode = false;
          if (codeBuf.join("\n").trim()) {
            out.push(renderFencedCodeBlock(codeLang, codeBuf.join("\n"), fenceLine));
          }
        } else {
          codeBuf.push(line);
        }
        i++;
        continue;
      }
      const fence = /^(`{3,}|~{3,})(.*)$/.exec(trimmed);
      if (fence) {
        inCode = true;
        fenceMark = fence[1];
        fenceLine = seg.start_line + i;
        codeLang = fence[2].trim() || "text";
        codeBuf = [];
        i++;
        continue;
      }

      if (!trimmed) {
        i++;
        continue;
      }

      // 水平分割线 (--- / *** / ___ / ==== / <hr>)
      if (/^(?:[-]{3,}|[*]{3,}|[_]{3,}|[=]{3,}|<hr\s*\/?>)$/i.test(trimmed)) {
        out.push('<div class="md-divider-wrap"><hr class="md-divider" /></div>');
        i++;
        continue;
      }

      // 0. HTML 注释 <!-- ... -->（渲染视图隐藏注释标记，源码与编辑器完整保留）
      if (trimmed.startsWith("<!--")) {
        while (i < lines.length && !lines[i].includes("-->")) {
          i++;
        }
        i++;
        continue;
      }

      // 0b. HTML 标题标签 <h1 align="center">...</h1> ~ <h6 ...>...</h6>
      const htmlHeadingStart = trimmed.match(/^<h([1-6])\b([^>]*)>([\s\S]*)$/i);
      if (htmlHeadingStart) {
        const level = Number(htmlHeadingStart[1]);
        const headingLine = seg.start_line + i;
        const attrStr = htmlHeadingStart[2] || "";
        const closeRe = new RegExp(`</h${level}>`, "i");
        const buf = [htmlHeadingStart[3]];
        while (!closeRe.test(buf[buf.length - 1]) && i + 1 < lines.length) {
          i++;
          buf.push(lines[i]);
        }
        const innerRaw = buf.join(" ").replace(closeRe, "").trim();
        const align = extractHtmlAttr(attrStr, "align").toLowerCase();
        const alignStyle = ["center", "right", "left"].includes(align) ? ` style="text-align:${align};"` : "";
        const alignCls = align === "center" ? " md-align-center" : "";
        out.push(`<h${level} data-content-line="${headingLine}" class="md-heading md-h${level}${alignCls}"${alignStyle}>${formatInlineMarkdown(innerRaw)}</h${level}>`);
        i++;
        continue;
      }

      // 0c. HTML 折叠块 <details> ... <summary>...</summary> ... </details>
      if (/^<details\b/i.test(trimmed)) {
        const detLines = [line];
        while (i + 1 < lines.length && !/<\/details>/i.test(detLines[detLines.length - 1])) {
          i++;
          detLines.push(lines[i]);
        }
        const fullDetails = detLines
          .join("\n")
          .replace(/^[\s\S]*?<details\b[^>]*>/i, "")
          .replace(/<\/details>[\s\S]*$/i, "")
          .trim();
        const sumMatch = fullDetails.match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i);
        const summaryTitle = sumMatch ? sumMatch[1].trim() : "Details";
        const bodyRaw = sumMatch ? fullDetails.replace(sumMatch[0], "").trim() : fullDetails;
        const bodyParagraphs = bodyRaw
          .split(/\n{2,}/)
          .filter((p) => p.trim())
          .map((p) => `<div class="md-details-p">${formatInlineMarkdown(p.trim())}</div>`)
          .join("");
        out.push(
          `<details class="md-details"><summary class="md-summary">${formatInlineMarkdown(summaryTitle)}</summary><div class="md-details-body">${bodyParagraphs}</div></details>`
        );
        i++;
        continue;
      }

      // 0d. HTML 段落与对齐容器块 <p align="center">...</p> / <div align="center">...</div> / <center>...</center>
      const htmlBlockStart = trimmed.match(/^<(p|div|center)\b([^>]*)>/i);
      if (htmlBlockStart) {
        const tagName = htmlBlockStart[1].toLowerCase();
        const attrStr = htmlBlockStart[2] || "";
        const openRe = new RegExp(`<${tagName}\\b[^>]*>`, "gi");
        const closeRe = new RegExp(`</${tagName}>`, "gi");
        const blockLines = [];
        let depth = 0;

        while (i < lines.length) {
          const cur = lines[i];
          const opens = (cur.match(openRe) || []).length;
          const closes = (cur.match(closeRe) || []).length;
          depth += opens - closes;
          blockLines.push(cur);
          i++;
          if (depth <= 0) break;
        }

        let innerJoined = blockLines
          .join("\n")
          .trim()
          .replace(new RegExp(`^<${tagName}\\b[^>]*>`, "i"), "")
          .replace(new RegExp(`</${tagName}>\\s*$`, "i"), "")
          .trim();

        const alignAttr = tagName === "center" ? "center" : extractHtmlAttr(attrStr, "align").toLowerCase();
        const alignStyle = ["center", "right", "left"].includes(alignAttr) ? ` style="text-align:${alignAttr};"` : "";
        const alignCls = alignAttr === "center" ? " md-align-center" : "";

        // 处理容器内部可能嵌套的 <h1..h6> 标题标签
        innerJoined = innerJoined.replace(
          /<h([1-6])\b([^>]*)>([\s\S]*?)<\/h\1>/gi,
          (_, hLv, hAttr, hInner) => {
            const hAlign = extractHtmlAttr(hAttr, "align").toLowerCase() || alignAttr;
            const hStyle = ["center", "right", "left"].includes(hAlign) ? ` style="text-align:${hAlign};"` : "";
            return `</p><h${hLv} class="md-heading md-h${hLv}"${hStyle}>${formatInlineMarkdown(hInner.trim())}</h${hLv}><p>`;
          }
        );

        // 清理内部嵌套的 <p ...> 与 </p> 分隔并逐段渲染
        const subParas = innerJoined
          .split(/<\/?p\b[^>]*>/i)
          .map((s) => s.trim())
          .filter(Boolean);

        if (subParas.length === 0 && innerJoined) {
          out.push(`<div class="md-para md-html-block${alignCls}"${alignStyle}>${formatInlineMarkdown(innerJoined)}</div>`);
        } else {
          subParas.forEach((sp) => {
            if (/^<h[1-6]\b/i.test(sp)) {
              out.push(sp);
            } else {
              // 将跨行普通文本合并（保留跨行 <img ...> 属性与显式 <br>）
              const normalizedSp = sp.replace(/\n+/g, " ");
              out.push(`<div class="md-para md-html-block${alignCls}"${alignStyle}>${formatInlineMarkdown(normalizedSp)}</div>`);
            }
          });
        }
        continue;
      }

      // 0e. 独立跨行 <img ...> 标签（未包裹在 <p> 内）
      if (/^<img\b/i.test(trimmed)) {
        const imgLines = [trimmed];
        while (!imgLines[imgLines.length - 1].includes(">") && i + 1 < lines.length) {
          i++;
          imgLines.push(lines[i].trim());
        }
        out.push(`<div class="md-para md-html-block">${formatInlineMarkdown(imgLines.join(" "))}</div>`);
        i++;
        continue;
      }

      // 标题 # ~ ######
      const hMatch = line.match(/^(#{1,6})\s+(.*)$/);
      if (hMatch) {
        const level = hMatch[1].length;
        out.push(`<h${level} data-content-line="${seg.start_line + i}" class="md-heading md-h${level}">${formatInlineMarkdown(hMatch[2])}</h${level}>`);
        i++;
        continue;
      }

      // Markdown 表格 | a | b |（支持列对齐 :--- / :---: / ---:）
      if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
        const tableLine = seg.start_line + i;
        const tableRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
          tableRows.push(lines[i].trim());
          i++;
        }
        if (tableRows.length >= 1) {
          const aligns = [];
          if (tableRows.length >= 2 && /^\|(?:\s*:?-+:?\s*\|)+$/.test(tableRows[1])) {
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
          let tableHtml = `<div class="md-table-wrap" data-content-line="${tableLine}"><table class="md-table"><thead>`;
          tableRows.forEach((r, idx) => {
            if (idx === 1 && aligns.length) return;
            const cells = [""];
            for (let k = 1; k < r.length - 1; k++) {
              if (r[k] === "\\" && r[k + 1] === "|") cells[cells.length - 1] += r[++k];
              else if (r[k] === "|") cells.push("");
              else cells[cells.length - 1] += r[k];
            }
            const cellTag = idx === 0 ? "th" : "td";
            tableHtml += `<tr>${cells
              .map((c, cIdx) => {
                const align = aligns[cIdx] ? ` style="text-align:${aligns[cIdx]};"` : "";
                return `<${cellTag}${align}>${formatInlineMarkdown(c.trim())}</${cellTag}>`;
              })
              .join("")}</tr>`;
            if (idx === 0) tableHtml += "</thead><tbody>";
          });
          tableHtml += "</tbody></table></div>";
          out.push(tableHtml);
        }
        continue;
      }

      // 有序列表项 (1. / 2. / 3.) — 保留真实序号，兼容中间穿插代码块
      const olMatch = line.match(/^(\s*)(\d{1,9}[.)])\s+(.*)$/);
      if (olMatch) {
        const indentPx = Math.min(48, Math.floor(olMatch[1].length / 2) * 14);
        const marker = /^\[([ xX])\]\s+(.+)$/.exec(olMatch[3]);
        const checked = marker && marker[1] !== " ";
        const body = marker
          ? `<span class="md-checkbox${checked ? " checked" : ""}">${checked ? "✓" : ""}</span><span class="md-task-text">${formatInlineMarkdown(marker[2])}</span>`
          : `<span class="md-ol-body">${formatInlineMarkdown(olMatch[3])}</span>`;
        out.push(`<div data-content-line="${seg.start_line + i}" class="md-ol-item${marker ? " md-task-li" : ""}${checked ? " md-task-done" : ""}" style="margin-left:${indentPx}px;"><span class="md-ol-num">${escapeHtml(olMatch[2])}</span>${body}</div>`);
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
              `<li data-content-line="${seg.start_line + i}" class="md-task-li ${checked ? "md-task-done" : ""}" style="margin-left:${indentPx}px;"><span class="md-checkbox ${checked ? "checked" : ""}">${checked ? "✓" : ""}</span><span class="md-task-text">${formatInlineMarkdown(taskMatch[2])}</span></li>`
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
      out.push(renderFencedCodeBlock(codeLang, codeBuf.join("\n"), fenceLine));
    }

    if (out.length === 0) return "";
    if (out.length === 1 && out[0].includes("md-frontmatter-card")) {
      return out[0];
    }
    return `<div class="segment-md vibe-editable-module py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑此章节模块 (L${seg.start_line}-${seg.end_line})"><span class="module-edit-pill">${window.VibeIcons ? window.VibeIcons.svg("edit", { size: 11 }) : ""} L${seg.start_line}-${seg.end_line}</span>${out.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 内置第一阶段扩展语言 1: Python (.py) 专属结构化模块渲染器
  // 自动识别模块 Header + 顶层函数/类/入口独立模块卡片，点击任意模块即可快速编辑
  // ---------------------------------------------------------------------------
  registerFormat([".py"], function renderPythonSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const lines = rawText.split("\n");
    while (lines.length && !lines[0].trim()) lines.shift();
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    if (!lines.length) return "";

    let i = 0;
    const blocksHtml = [];

    if (seg.start_line === 1) {
      let encodingMeta = "";
      const moduleDocLines = [];
      const importItems = [];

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
        } else if (t.startsWith("#")) {
          const clean = t.replace(/^#+\s*/, "").trim();
          if (clean && !clean.startsWith("@AI:")) moduleDocLines.push(clean);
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

      if (encodingMeta || moduleDocLines.length > 0 || importItems.length > 0) {
        const i18n = window.VibeI18n;
        const defaultHeader = i18n ? i18n.t("py_header_default") : "Python 模块头文件";
        const importsLabel = i18n ? i18n.t("py_imports") : "依赖导入";
        const docTitle = moduleDocLines.length > 0 ? escapeHtml(moduleDocLines.slice(0, 2).join(" · ")) : defaultHeader;
        const importPills = importItems
          .map((item) => {
            if (item.targets) {
              return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><span class="py-imp-mod">${escapeHtml(item.mod)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(item.targets)}</code></span>`;
            }
            return `<span class="py-import-pill" title="${escapeHtml(item.raw)}"><code class="py-imp-sym">${escapeHtml(item.mod)}</code></span>`;
          })
          .join("");

        blocksHtml.push(`
          <div class="py-header-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 Python 头文件 (L${seg.start_line}-${seg.end_line})">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-py">${window.VibeIcons ? window.VibeIcons.svg("file-code", { size: 11 }) : ""} HEADER</span>
              <span class="py-header-doc">${docTitle}</span>
              ${encodingMeta ? `<span class="py-encoding-pill">${escapeHtml(encodingMeta)}</span>` : ""}
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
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
    }

    const restLines = lines.slice(i);
    while (restLines.length && !restLines[0].trim()) restLines.shift();
    while (restLines.length && !restLines[restLines.length - 1].trim()) restLines.pop();

    if (restLines.length > 0) {
      const sig = seg.signature || restLines.find((l) => l.trim() && !l.trim().startsWith("#")) || "Python Module";
      const purpose = seg.purpose_comment || "";
      const codeIco = window.VibeIcons ? window.VibeIcons.svg("code", { size: 11 }) : "";
      const playIco = window.VibeIcons ? window.VibeIcons.svg("play", { size: 11 }) : "";
      let badgeHtml = `<span class="sh-stage-badge py-badge-def">${codeIco} MODULE</span>`;
      if (/\bclass\s+[a-zA-Z_]\w*/.test(sig)) {
        badgeHtml = `<span class="sh-stage-badge py-badge-class">${codeIco} CLASS</span>`;
      } else if (/\bdef\s+[a-zA-Z_]\w*/.test(sig)) {
        badgeHtml = `<span class="sh-stage-badge py-badge-def">${codeIco} DEF</span>`;
      } else if (/^if\s+__name__/.test(sig.trim())) {
        badgeHtml = `<span class="sh-stage-badge py-badge-main">${playIco} MAIN</span>`;
      }

      blocksHtml.push(`
        <div class="sh-stage-card py-module-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑此 Python 模块 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header py-module-header">
            ${badgeHtml}
            <code class="sh-func-sig">${escapeHtml(sig)}</code>
            ${purpose && purpose !== sig ? `<span class="sh-stage-title">${escapeHtml(purpose.slice(0, 72))}</span>` : ""}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          <pre class="md-code-block sh-stage-code"><code>${highlightPythonCode(restLines.join("\n"))}</code></pre>
        </div>
      `);
    }

    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
  });

  // ---------------------------------------------------------------------------
  // 多语言元数据中心与通用代码语言渲染工厂 (LANG_META_BY_EXT + registerCodeLanguage)
  // ---------------------------------------------------------------------------
  const LANG_META_BY_EXT = new Map([
    [".txt", { id: "txt", tag: "TXT", icon: "📄", commentLine: "#", commentBlock: null }],
    [".md", { id: "markdown", tag: "MD", icon: "📝", commentLine: "", commentBlock: ["<!--", "-->"] }],
    [".markdown", { id: "markdown", tag: "MD", icon: "📝", commentLine: "", commentBlock: ["<!--", "-->"] }],
    [".mdx", { id: "markdown", tag: "MD", icon: "📝", commentLine: "", commentBlock: ["<!--", "-->"] }],
    [".mdc", { id: "markdown", tag: "MD", icon: "📝", commentLine: "", commentBlock: ["<!--", "-->"] }],
    [".py", { id: "python", tag: "PY", icon: "🐍", commentLine: "#", commentBlock: null, highlight: highlightPythonCode }],
    [".js", { id: "javascript", tag: "JS", icon: "⚡", commentLine: "//", commentBlock: ["/*", "*/"], highlight: highlightJsCode }],
    [".mjs", { id: "javascript", tag: "JS", icon: "⚡", commentLine: "//", commentBlock: ["/*", "*/"], highlight: highlightJsCode }],
    [".cjs", { id: "commonjs", tag: "CJS", icon: "📦", commentLine: "//", commentBlock: ["/*", "*/"], highlight: highlightJsCode }],
    [".jsx", { id: "jsx", tag: "JSX", icon: "⚛️", commentLine: "//", commentBlock: ["/*", "*/"], highlight: (c) => highlightTsCode(c, true) }],
    [".ts", { id: "typescript", tag: "TS", icon: "🔷", commentLine: "//", commentBlock: ["/*", "*/"], highlight: (c) => highlightTsCode(c, false) }],
    [".mts", { id: "typescript", tag: "TS", icon: "🔷", commentLine: "//", commentBlock: ["/*", "*/"], highlight: (c) => highlightTsCode(c, false) }],
    [".cts", { id: "typescript", tag: "TS", icon: "🔷", commentLine: "//", commentBlock: ["/*", "*/"], highlight: (c) => highlightTsCode(c, false) }],
    [".tsx", { id: "tsx", tag: "TSX", icon: "⚛️", commentLine: "//", commentBlock: ["/*", "*/"], highlight: (c) => highlightTsCode(c, true) }],
    [".sh", { id: "shell", tag: "SH", icon: "🐚", commentLine: "#", commentBlock: null, highlight: (c) => highlightShellOrTree(c, "sh") }],
    [".bash", { id: "shell", tag: "SH", icon: "🐚", commentLine: "#", commentBlock: null, highlight: (c) => highlightShellOrTree(c, "sh") }],
    [".zsh", { id: "shell", tag: "SH", icon: "🐚", commentLine: "#", commentBlock: null, highlight: (c) => highlightShellOrTree(c, "sh") }],
    [".html", { id: "html", tag: "HTML", icon: "🌐", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".htm", { id: "html", tag: "HTML", icon: "🌐", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".vue", { id: "vue", tag: "VUE", icon: "💚", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".svelte", { id: "svelte", tag: "SVELTE", icon: "🧡", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".xml", { id: "xml", tag: "XML", icon: "🧩", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".svg", { id: "xml", tag: "XML", icon: "🧩", commentLine: "", commentBlock: ["<!--", "-->"], highlight: highlightHtmlCode }],
    [".css", { id: "css", tag: "CSS", icon: "🎨", commentLine: "", commentBlock: ["/*", "*/"], highlight: highlightCssCode }],
    [".scss", { id: "css", tag: "CSS", icon: "🎨", commentLine: "//", commentBlock: ["/*", "*/"], highlight: highlightCssCode }],
    [".less", { id: "css", tag: "CSS", icon: "🎨", commentLine: "//", commentBlock: ["/*", "*/"], highlight: highlightCssCode }],
    [".json", { id: "json", tag: "JSON", icon: "⚙️", commentLine: "//", commentBlock: null, highlight: highlightJsCode }],
    [".yaml", { id: "yaml", tag: "YAML", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".yml", { id: "yaml", tag: "YAML", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".toml", { id: "toml", tag: "TOML", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".conf", { id: "conf", tag: "CONF", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".ini", { id: "conf", tag: "CONF", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".env", { id: "conf", tag: "CONF", icon: "⚙️", commentLine: "#", commentBlock: null }],
    [".csv", { id: "csv", tag: "CSV", icon: "📊", commentLine: "#", commentBlock: null }],
    [".tsv", { id: "tsv", tag: "TSV", icon: "📊", commentLine: "#", commentBlock: null }],
  ]);

  function getLanguageMeta(filename) {
    const fn = String(filename || "").trim().toLowerCase();
    const dotIdx = fn.lastIndexOf(".");
    if (dotIdx === -1) return null;
    return LANG_META_BY_EXT.get(fn.slice(dotIdx)) || null;
  }

  function wrapAiTagForFile(filename, tag, lines) {
    const meta = getLanguageMeta(filename);
    if (meta && !meta.commentLine && meta.commentBlock) {
      const [open, close] = meta.commentBlock;
      return [`${open} @AI:${tag} ${close}`, ...lines, `${open} @AI:END ${close}`].join("\n");
    }
    const prefix = (meta && meta.commentLine) || "#";
    return [`${prefix} @AI:${tag}`, ...lines].join("\n");
  }

  // ---------------------------------------------------------------------------
  // 内置扩展语言 2: JavaScript / CommonJS (.cjs) / TypeScript / TSX / JSX 家族结构化渲染器
  // 自动提取顶部 JSDoc、单/多行 ESM import 与 CommonJS require 依赖胶囊、导出接口摘要与符号卡片
  // ---------------------------------------------------------------------------
  const NODE_BUILTIN_MODULES = new Set([
    "assert", "async_hooks", "buffer", "child_process", "cluster", "console", "constants",
    "crypto", "dgram", "diagnostics_channel", "dns", "domain", "events", "fs", "fs/promises",
    "http", "http2", "https", "inspector", "module", "net", "os", "path", "path/posix",
    "path/win32", "perf_hooks", "process", "punycode", "querystring", "readline",
    "readline/promises", "repl", "stream", "stream/consumers", "stream/promises",
    "stream/web", "string_decoder", "timers", "timers/promises", "tls", "trace_events",
    "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib",
  ]);

  function isNodeBuiltinModule(modName) {
    const clean = String(modName || "").trim();
    return clean.startsWith("node:") || NODE_BUILTIN_MODULES.has(clean);
  }

  function extractCjsExportSymbols(codeText) {
    const out = [];
    const seen = new Set();
    const pushName = (name) => {
      const cleaned = String(name || "").trim();
      if (cleaned && !seen.has(cleaned) && !["default", "function", "class", "async"].includes(cleaned)) {
        seen.add(cleaned);
        out.push(cleaned);
      }
    };

    const raw = String(codeText || "");
    const propRe = /^\s*(?:module\.)?exports\.([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=/gm;
    let pm;
    while ((pm = propRe.exec(raw)) !== null) pushName(pm[1]);

    const objMatch = raw.match(/^\s*module\.exports\s*=\s*\{/m);
    if (objMatch) {
      const start = objMatch.index + objMatch[0].length;
      const body = raw.slice(start);
      let depth = 1;
      let inStr = null;
      let escaped = false;
      let top = "";
      for (let idx = 0; idx < body.length && depth > 0; idx++) {
        const ch = body[idx];
        const nxt = body[idx + 1] || "";
        if (inStr) {
          if (escaped) escaped = false;
          else if (ch === "\\") escaped = true;
          else if (ch === inStr) inStr = null;
          continue;
        }
        if (ch === "/" && nxt === "/") {
          while (idx < body.length && body[idx] !== "\n") idx++;
          continue;
        }
        if (ch === "/" && nxt === "*") {
          idx += 2;
          while (idx + 1 < body.length && !(body[idx] === "*" && body[idx + 1] === "/")) idx++;
          idx += 1;
          continue;
        }
        if (ch === "'" || ch === '"' || ch === "`") {
          inStr = ch;
          continue;
        }
        if (ch === "{") {
          depth++;
          continue;
        }
        if (ch === "}") {
          depth--;
          if (depth === 0) break;
          continue;
        }
        if (depth === 1) top += ch;
      }
      top.split(",").forEach((entry) => {
        const item = entry.trim();
        if (!item || item.startsWith("...")) return;
        const km = item.match(/^(?:async\s+)?(?:get\s+|set\s+)?['"]?([a-zA-Z_$][a-zA-Z0-9_$]*)['"]?\s*(?::|\(|$)/);
        if (km) pushName(km[1]);
      });
    }

    if (out.length === 0) {
      const single =
        raw.match(/^\s*module\.exports\s*=\s*(?:async\s+)?(?:class|function)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)/m) ||
        raw.match(/^\s*module\.exports\s*=\s*([a-zA-Z_$][a-zA-Z0-9_$]*)\s*;?\s*$/m);
      if (single) pushName(single[1]);
    }
    return out;
  }

  function renderJsTsFamilySegment(rawText, seg, filename) {
    if (!rawText || !rawText.trim()) return "";
    const meta = getLanguageMeta(filename) || { id: "javascript", tag: "JS", icon: "⚡" };
    const isTs = meta.id === "typescript" || meta.id === "tsx";
    const isJsx = meta.id === "tsx" || meta.id === "jsx";
    const isCjs = meta.id === "commonjs" || /\.cjs$/i.test(filename || "");
    const accentKey = isTs ? "ts" : isJsx ? "jsx" : isCjs ? "cjs" : "js";
    const highlightFn = isTs || isJsx ? (c) => highlightTsCode(c, isJsx) : highlightJsCode;

    const lines = rawText.split("\n");
    while (lines.length && !lines[0].trim()) lines.shift();
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    if (!lines.length) return "";

    let i = 0;
    const blocksHtml = [];

    if (seg.start_line === 1) {
      let moduleMode = isTs ? (isJsx ? "TSX" : "TS") : isJsx ? "JSX" : isCjs ? "COMMONJS" : "";
      const extraFlags = [];
      const moduleDocLines = [];
      const importItems = [];

      while (i < lines.length) {
        const t = lines[i].trim();
        if (!t) {
          i++;
          continue;
        }
        if (t.startsWith("#!")) {
          if (isCjs) {
            if (!extraFlags.includes("NODE CLI")) extraFlags.push("NODE CLI");
          } else {
            moduleMode = "NODE";
          }
          i++;
        } else if (/^['"]use (?:strict|client|server)['"];?$/.test(t)) {
          const flag = t.replace(/['";]/g, "").toUpperCase();
          if (isCjs || moduleMode) {
            if (!extraFlags.includes(flag)) extraFlags.push(flag);
          } else {
            moduleMode = flag;
          }
          i++;
        } else if (t.startsWith("/// <reference")) {
          i++;
        } else {
          break;
        }
      }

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
            moduleMode = cleaned.replace(/^@module\s+/, "").trim() || moduleMode || "ESM";
          }
          const hitEnd = cur.includes("*/");
          i++;
          if (hitEnd) break;
        }
      } else if (i < lines.length && lines[i].trim().startsWith("//")) {
        while (i < lines.length && lines[i].trim().startsWith("//")) {
          const cleaned = lines[i].trim().replace(/^\/\/+\s*/, "").trim();
          if (cleaned && !cleaned.startsWith("@AI:")) moduleDocLines.push(cleaned);
          i++;
        }
      }

      // 识别顶部连续单行/多行 import / import type / CommonJS require（含多行解构、链式与副作用调用）
      while (i < lines.length) {
        const t = lines[i].trim();
        if (!t) {
          i++;
          continue;
        }
        if (/^import\b/.test(t)) {
          let stmt = t;
          const startIdx = i;
          while (i + 1 < lines.length && !/\bfrom\s+['"][^'"]+['"]/.test(stmt) && !/^import\s+['"][^'"]+['"]/.test(stmt) && !stmt.endsWith(";")) {
            i++;
            stmt += " " + lines[i].trim();
          }
          const esmFrom = stmt.match(/^import\s+(?:type\s+)?(.+?)\s+from\s+['"]([^'"]+)['"];?$/);
          const esmSide = stmt.match(/^import\s+['"]([^'"]+)['"];?$/);
          if (esmFrom) {
            if (!moduleMode) moduleMode = "ES MODULE";
            const targets = esmFrom[1].replace(/[{}]/g, "").replace(/\s+/g, " ").trim();
            importItems.push({ mod: esmFrom[2], targets, raw: stmt, isCjsReq: false });
            i++;
            continue;
          }
          if (esmSide) {
            if (!moduleMode) moduleMode = "ES MODULE";
            importItems.push({ mod: esmSide[1], targets: "", raw: stmt, isCjsReq: false });
            i++;
            continue;
          }
          i = startIdx;
          break;
        }

        // 1. 单行或多行解构 CommonJS require: const { a, b } = require('mod')[.prop];
        if (/^(?:const|let|var)\s+/.test(t)) {
          let stmt = t;
          const startIdx = i;
          let probe = i;
          if (/^(?:const|let|var)\s*\{/.test(t) && !/require(?:\.resolve)?\s*\(/.test(t)) {
            while (probe + 1 < lines.length && probe - startIdx < 24) {
              probe++;
              stmt += " " + lines[probe].trim();
              if (/\}\s*=\s*require(?:\.resolve)?\s*\(/.test(stmt)) break;
              if (lines[probe].trim().endsWith(";") && !stmt.includes("require")) break;
            }
          }
          const cjsReq = stmt.match(
            /^(?:const|let|var)\s+(.+?)\s*=\s*require(?:\.resolve)?\(\s*['"]([^'"]+)['"]\s*\)(?:\.([a-zA-Z_$][\w.$()'"` ,]*))?;?$/
          );
          if (cjsReq) {
            if (!moduleMode || moduleMode === "USE STRICT") moduleMode = "COMMONJS";
            const lhs = cjsReq[1].replace(/^\{\s*|\s*\}$/g, "").replace(/\s+/g, " ").trim();
            const propSuffix = cjsReq[3] ? `.${cjsReq[3].replace(/\(.*$/, "()")}` : "";
            importItems.push({
              mod: cjsReq[2],
              targets: propSuffix ? `${lhs} (${propSuffix})` : lhs,
              raw: stmt,
              isCjsReq: true,
            });
            i = probe + 1;
            continue;
          }
          i = startIdx;
          break;
        }

        // 2. 副作用 require('./bootstrap.cjs');
        const sideReq = t.match(/^require\(\s*['"]([^'"]+)['"]\s*\);?$/);
        if (sideReq) {
          if (!moduleMode || moduleMode === "USE STRICT") moduleMode = "COMMONJS";
          importItems.push({ mod: sideReq[1], targets: "", raw: t, isCjsReq: true });
          i++;
          continue;
        }
        break;
      }

      if (moduleMode || moduleDocLines.length > 0 || importItems.length > 0) {
        const i18n = window.VibeI18n;
        const isEn = i18n && i18n.getLang() === "en";
        const importsLabel = isCjs || importItems.some((it) => it.isCjsReq)
          ? (isEn ? "Requires" : "Require 依赖")
          : (i18n ? i18n.t("py_imports") : "依赖导入");
        const defaultTitle = isTs
          ? "TypeScript Module Header"
          : isJsx
          ? "React JSX Module Header"
          : isCjs
          ? (isEn ? "CommonJS Module Header" : "CommonJS 模块头")
          : "JavaScript Module Header";
        const docTitle =
          moduleDocLines.length > 0 ? escapeHtml(moduleDocLines.slice(0, 2).join(" · ")) : defaultTitle;

        const importPills = importItems
          .map((item) => {
            const isLocal = /^\.\.?\//.test(item.mod);
            const isBuiltin = !isLocal && isNodeBuiltinModule(item.mod);
            const pillCls = isLocal
              ? "py-import-pill cjs-req-local"
              : isBuiltin
              ? "py-import-pill cjs-req-builtin"
              : "py-import-pill";
            const hrefAttr = isLocal ? ` data-vibe-href="${escapeHtml(item.mod)}"` : "";
            const kindHint = isLocal
              ? (isEn ? "Click to open local module" : "点击打开本地依赖模块")
              : isBuiltin
              ? (isEn ? "Node.js built-in module" : "Node.js 内置模块")
              : item.raw;
            const badgePrefix = isBuiltin ? `<span class="cjs-req-tag">node</span>` : isLocal ? `<span class="cjs-req-tag">local</span>` : "";
            if (item.targets) {
              return `<span class="${pillCls}"${hrefAttr} title="${escapeHtml(kindHint + " — " + item.raw)}">${badgePrefix}<span class="py-imp-mod">${escapeHtml(item.mod)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(item.targets.slice(0, 44))}</code></span>`;
            }
            return `<span class="${pillCls}"${hrefAttr} title="${escapeHtml(kindHint + " — " + item.raw)}">${badgePrefix}<code class="py-imp-sym">${escapeHtml(item.mod)}</code></span>`;
          })
          .join("");

        const modePillsHtml = [
          moduleMode ? `<span class="py-encoding-pill">${escapeHtml(moduleMode)}</span>` : "",
          ...extraFlags.map((fl) => `<span class="py-encoding-pill">${escapeHtml(fl)}</span>`),
        ].join("");

        blocksHtml.push(`
          <div class="py-header-card ${accentKey}-header-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 ${meta.tag} 头文件 (L${seg.start_line}-${seg.end_line})">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-${accentKey}">${window.VibeIcons ? window.VibeIcons.svg("file-code", { size: 11 }) : ""} HEADER</span>
              <span class="py-header-doc">${docTitle}</span>
              ${modePillsHtml}
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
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
    }

    const restLines = lines.slice(i);
    while (restLines.length && !restLines[0].trim()) restLines.shift();
    while (restLines.length && !restLines[restLines.length - 1].trim()) restLines.pop();

    if (restLines.length > 0) {
      const restCode = restLines.join("\n");
      const firstCodeLine =
        restLines.find((l) => l.trim() && !l.trim().startsWith("//") && !l.trim().startsWith("/*") && !l.trim().startsWith("*")) ||
        "";
      const sig = seg.signature || firstCodeLine || `${meta.tag} Module`;
      const purpose = seg.purpose_comment || "";
      const trimSig = sig.trim();
      const trimFirst = firstCodeLine.trim();

      let kindLabel = "MODULE";
      let exportedSymbols = [];
      if (/^if\s*\(\s*require\.main\s*===\s*module\s*\)/.test(trimFirst) || /^CLI Entry\b/.test(trimSig)) {
        kindLabel = "CLI ENTRY";
      } else if (
        /^(?:module\.)?exports\b/.test(trimFirst) ||
        /^module\.exports\b/.test(trimSig) ||
        /^Object\.defineProperty\s*\(\s*(?:module\.)?exports\b/.test(trimFirst)
      ) {
        kindLabel = "EXPORT";
        exportedSymbols = extractCjsExportSymbols(restCode);
      } else if (/\binterface\s+[a-zA-Z_$]\w*/.test(trimSig)) {
        kindLabel = "INTERFACE";
      } else if (/\btype\s+[a-zA-Z_$]\w*/.test(trimSig)) {
        kindLabel = "TYPE";
      } else if (/\benum\s+[a-zA-Z_$]\w*/.test(trimSig)) {
        kindLabel = "ENUM";
      } else if (/\bclass\s+[a-zA-Z_$]\w*/.test(trimSig)) {
        kindLabel = "CLASS";
      } else if (isJsx && /\b(?:function|const)\s+[A-Z][a-zA-Z0-9_]*/.test(trimSig)) {
        kindLabel = "COMPONENT";
      } else if (/\b(?:function|const)\s+use[A-Z][a-zA-Z0-9_]*/.test(trimSig)) {
        kindLabel = "HOOK";
      } else if (/\bfunction\b|=>/.test(trimSig) || /\bfunction\b|=>/.test(trimFirst)) {
        kindLabel = "FUNC";
      } else if (/^export\b/.test(trimSig)) {
        kindLabel = "EXPORT";
      }

      const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
      const exportsBarHtml =
        exportedSymbols.length > 0
          ? `<div class="cjs-exports-row">
              <span class="py-imports-label">${isEn ? "Exports" : "导出接口"}</span>
              <div class="py-imports-list">
                ${exportedSymbols
                  .slice(0, 14)
                  .map((sym) => `<span class="py-import-pill cjs-export-pill"><code class="py-imp-sym">${escapeHtml(sym)}</code></span>`)
                  .join("")}
                ${exportedSymbols.length > 14 ? `<span class="py-encoding-pill">+${exportedSymbols.length - 14}</span>` : ""}
              </div>
            </div>`
          : "";

      blocksHtml.push(`
        <div class="sh-stage-card ${accentKey}-module-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑此 ${meta.tag} 模块 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header ${accentKey}-module-header">
            <span class="sh-stage-badge ${accentKey}-badge-mod">${window.VibeIcons ? window.VibeIcons.svg(kindLabel === "EXPORT" ? "package" : kindLabel === "CLI ENTRY" ? "terminal" : "code", { size: 11 }) : ""} ${kindLabel}</span>
            <code class="sh-func-sig">${escapeHtml(sig)}</code>
            ${purpose && purpose !== sig ? `<span class="sh-stage-title">${escapeHtml(purpose.slice(0, 72))}</span>` : ""}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          ${exportsBarHtml}
          <pre class="md-code-block sh-stage-code"><code>${highlightFn(restCode)}</code></pre>
        </div>
      `);
    }

    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
  }

  registerFormat([".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"], renderJsTsFamilySegment);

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

  // 扩展语言 4: Shell 脚本 (.sh, .bash, .zsh) — 独立分段卡片展示 (Header / 函数卡 / 条件卡 / 循环卡 / 步骤卡)
  registerFormat([".sh", ".bash", ".zsh"], function renderShellSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const lines = rawText.replace(/\r\n/g, "\n").split("\n");
    const blocksHtml = [];
    let i = 0;

    if (seg.start_line === 1) {
      let shebang = "";
      let runtime = "";
      const docLines = [];
      const safetyFlags = [];
      const envVars = [];

      // 1. 提取 Shebang
      if (i < lines.length && lines[i].trim().startsWith("#!")) {
        shebang = lines[i].trim();
        const m = shebang.match(/([a-zA-Z0-9_.-]+)\s*$/);
        runtime = m ? m[1] : "sh";
        i++;
      }

      // 2. 提取顶部描述注释、set 安全模式与顶层环境变量配置
      while (i < lines.length) {
        const t = lines[i].trim();
        if (!t) {
          i++;
          continue;
        }
        if (/^#\s*(?:[-=]{3,}\s*)?(?:\[\d+\/\d+\]|Step\s+\d+|Stage\s+\d+|Phase\s+\d+|阶段\s*\d+|步骤\s*\d+|\d+\.\s+\S+)/i.test(t)) {
          break;
        }
        if (/^#\s*[-=*]{5,}\s*$/.test(t) && i + 1 < lines.length && /^#\s*(?:\[\d+\/\d+\]|Step|Stage|Phase|阶段|步骤)/i.test(lines[i + 1].trim())) {
          break;
        }
        if (t.startsWith("#")) {
          const clean = t.replace(/^#+\s*/, "").trim();
          if (clean && !/^[-=*_~]{3,}$/.test(clean) && !clean.startsWith("@AI:")) {
            docLines.push(clean);
          }
          i++;
          continue;
        }
        const setMatch = t.match(/^set\s+((?:-[a-zA-Z]+\s*|-o\s+[a-zA-Z0-9_-]+\s*)+)$/);
        if (setMatch) {
          safetyFlags.push(`set ${setMatch[1].trim()}`);
          i++;
          continue;
        }
        const envMatch = t.match(/^(?:export\s+|readonly\s+)?([a-zA-Z_][a-zA-Z0-9_]*)=("[^"]*"|'[^']*'|[^\s#]+)(?:\s+#.*)?$/);
        if (envMatch && envVars.length < 12) {
          const key = envMatch[1];
          let val = envMatch[2].replace(/^['"]|['"]$/g, "");
          if (val.length > 34) val = val.slice(0, 31) + "...";
          envVars.push({ key, val, raw: t });
          i++;
          continue;
        }
        break;
      }

      // 扫描当前段引用的子脚本文件
      const invokedScripts = [];
      const scriptRe = /([a-zA-Z0-9_./-]+\.(?:py|sh|bash|zsh|mjs|js|ts|json|yaml|yml))\b/g;
      let sm;
      while ((sm = scriptRe.exec(rawText)) !== null) {
        const cleanPath = sm[1].replace(/^\$\{[A-Z0-9_]+\}\//, "").replace(/^\$[A-Z0-9_]+\//, "");
        if (cleanPath && !invokedScripts.includes(cleanPath) && invokedScripts.length < 8) {
          invokedScripts.push(cleanPath);
        }
      }

      if (shebang || docLines.length > 0 || safetyFlags.length > 0 || envVars.length > 0 || invokedScripts.length > 0) {
        const docTitle = docLines.length > 0 ? escapeHtml(docLines.slice(0, 2).join(" · ")) : "Shell Automation Script";
        const safetyHtml = safetyFlags
          .map((f) => `<span class="sh-safety-pill sh-has-tip" data-sh-token="set">🛡️ ${escapeHtml(f)}</span>`)
          .join("");
        const envPills = envVars
          .map(
            (e) =>
              `<span class="py-import-pill" title="${escapeHtml(e.raw)}"><span class="py-imp-mod">${escapeHtml(e.key)}</span><span class="py-imp-arrow">=</span><code class="py-imp-sym">${escapeHtml(e.val)}</code></span>`
          )
          .join("");
        const scriptPills = invokedScripts
          .map(
            (sc) =>
              `<span class="py-import-pill md-file-ref" data-vibe-href="${escapeHtml(sc)}" title="点击跳转到子脚本: ${escapeHtml(sc)}"><span class="py-imp-mod">🔗</span><code class="py-imp-sym">${escapeHtml(sc)}</code></span>`
          )
          .join("");

        blocksHtml.push(`
          <div class="py-header-card sh-header-card py-interactive-block" data-seg-id="${seg.id}" title="Shell Header (L${seg.start_line}-${seg.end_line})">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-sh">🐚 HEADER</span>
              <span class="py-header-doc">${docTitle}</span>
              ${runtime ? `<span class="py-encoding-pill" title="${escapeHtml(shebang)}">🐚 ${escapeHtml(runtime)}</span>` : ""}
              ${safetyHtml}
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
            </div>
            ${
              docLines.length > 2
                ? `<div class="sh-header-subdoc">${escapeHtml(docLines.slice(2).join(" · "))}</div>`
                : ""
            }
            ${
              envVars.length > 0
                ? `<div class="py-imports-row">
                    <span class="py-imports-label">🔧 环境与变量</span>
                    <div class="py-imports-list">${envPills}</div>
                  </div>`
                : ""
            }
            ${
              invokedScripts.length > 0
                ? `<div class="py-imports-row">
                    <span class="py-imports-label">🚀 关联脚本</span>
                    <div class="py-imports-list">${scriptPills}</div>
                  </div>`
                : ""
            }
          </div>
        `);
      }
    }

    const restLines = lines.slice(i);
    while (restLines.length && !restLines[0].trim()) restLines.shift();
    while (restLines.length && !restLines[restLines.length - 1].trim()) restLines.pop();

    if (restLines.length > 0) {
      // 提取段落顶部的说明注释作为分段卡片抬头，不与下方代码块混在一起
      const leadComments = [];
      let codeStartIdx = 0;
      while (codeStartIdx < restLines.length) {
        const t = restLines[codeStartIdx].trim();
        if (!t) {
          codeStartIdx++;
          continue;
        }
        if (t.startsWith("#")) {
          const clean = t.replace(/^#+\s*[=-]*\s*|\s*[=-]*$/g, "").trim();
          if (clean && !/^[-=*_~]{3,}$/.test(clean)) {
            leadComments.push(clean);
          }
          codeStartIdx++;
        } else {
          break;
        }
      }

      const codeLines = restLines.slice(codeStartIdx);
      const firstCode = (codeLines.find((l) => l.trim() && !l.trim().startsWith("#")) || "").trim();

      // 判断分段类型：函数定义 / 条件分支 / 循环处理 / 多路分支 / 普通步骤
      const fnMatch =
        firstCode.match(/^function\s+([a-zA-Z_][a-zA-Z0-9_-]*)\s*(?:\(\s*\))?\s*\{?/) ||
        firstCode.match(/^([a-zA-Z_][a-zA-Z0-9_-]*)\s*\(\s*\)\s*\{?/);

      let badgeHtml = `<span class="sh-stage-badge">🐚 STEP</span>`;
      let titleHtml = "";
      let subCommentHtml = "";

      if (fnMatch) {
        const fname = fnMatch[1];
        const fnDesc = leadComments.join(" · ") || `定义于 L${seg.start_line}-${seg.end_line} 的 Shell 函数`;
        registerLocalShellFunc(fname, { line: seg.start_line, desc: fnDesc });
        badgeHtml = `<span class="sh-stage-badge sh-badge-func">🧩 FUNC</span>`;
        titleHtml = `<code class="sh-func-sig sh-has-tip" data-sh-token="${escapeHtml(fname)}">${escapeHtml(fname)}()</code>${
          leadComments.length > 0 ? `<span class="sh-stage-title">${escapeHtml(leadComments[0])}</span>` : ""
        }`;
        if (leadComments.length > 1) {
          subCommentHtml = `<div class="sh-stage-subdoc"># ${escapeHtml(leadComments.slice(1).join(" · "))}</div>`;
        }
      } else {
        if (/^if\b/.test(firstCode)) {
          badgeHtml = `<span class="sh-stage-badge sh-badge-branch">🔀 IF 分支</span>`;
        } else if (/^(?:for|while|until)\b/.test(firstCode)) {
          badgeHtml = `<span class="sh-stage-badge sh-badge-loop">🔁 LOOP 循环</span>`;
        } else if (/^case\b/.test(firstCode)) {
          badgeHtml = `<span class="sh-stage-badge sh-badge-branch">🔀 CASE 分支</span>`;
        } else if (leadComments.length > 0) {
          badgeHtml = `<span class="sh-stage-badge">🐚 STAGE</span>`;
        } else {
          badgeHtml = `<span class="sh-stage-badge sh-badge-exec">🚀 EXEC</span>`;
        }

        let autoTitle = "";
        if (leadComments.length > 0) {
          autoTitle = leadComments[0];
          if (leadComments.length > 1) {
            subCommentHtml = `<div class="sh-stage-subdoc"># ${escapeHtml(leadComments.slice(1).join(" · "))}</div>`;
          }
        } else if (/^if\b/.test(firstCode)) {
          autoTitle = firstCode.replace(/;\s*then.*$/, "");
        } else if (/^(?:for|while|until)\b/.test(firstCode)) {
          autoTitle = firstCode.replace(/;\s*do.*$/, "");
        } else {
          const echoM = firstCode.match(/^(?:echo|printf)\s+['"]?([^'"]+)['"]?/);
          autoTitle = echoM ? echoM[1].trim() : firstCode.slice(0, 64);
        }
        titleHtml = `<span class="sh-stage-title">${escapeHtml(autoTitle || "Shell Segment")}</span>`;
      }

      const bodyCode = codeLines.join("\n").trim();
      blocksHtml.push(`
        <div class="sh-stage-card py-interactive-block" data-seg-id="${seg.id}" title="点击查看或编辑此脚本分段 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header">
            ${badgeHtml}
            ${titleHtml}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          ${subCommentHtml}
          ${
            bodyCode
              ? `<pre class="md-code-block sh-stage-code"><code>${highlightShellOrTree(bodyCode, "sh")}</code></pre>`
              : ""
          }
        </div>
      `);
    }

    return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
  });

  // 扩展语言 5: YAML/TOML/Server Conf 配置文件 (.yaml, .yml, .toml, .conf, .ini, .env)
  registerFormat([".yaml", ".yml", ".toml", ".conf", ".ini", ".env"], function renderConfigSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    return `<pre class="md-code-block py-interactive-block" data-seg-id="${seg.id}"><code>${highlightShellOrTree(rawText.trim(), "sh")}</code></pre>`;
  });

  // 扩展语言 6: HTML / Vue / Svelte / XML / SVG 页面 — 文档头 / 嵌入式样式 / 语义区块 / 脚本卡片
  registerFormat([".html", ".htm", ".vue", ".svelte", ".xml", ".svg"], function renderHtmlSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const trimmed = rawText.trim();
    const firstLine = trimmed.split("\n")[0].trim().toLowerCase();
    const title = seg.signature || "HTML Section";
    const subtitle = seg.purpose_comment || `L${seg.start_line}-${seg.end_line}`;

    if (seg.start_line === 1 || /^(?:<!doctype|<html|<head)\b/.test(firstLine)) {
      const assets = [];
      const assetRe = /\b(?:href|src)\s*=\s*["']([^"']+\.(?:css|js|mjs|ts|png|svg|ico|json))["']/gi;
      let m;
      while ((m = assetRe.exec(rawText)) !== null && assets.length < 10) {
        if (!assets.includes(m[1])) assets.push(m[1]);
      }
      const assetPills = assets
        .map((a) => {
          const isRemote = /^https?:\/\//i.test(a);
          const refCls = isRemote ? "" : " md-file-ref";
          const refAttr = isRemote ? "" : ` data-vibe-href="${escapeHtml(a)}"`;
          return `<span class="py-import-pill${refCls}"${refAttr} title="${escapeHtml(a)}"><span class="py-imp-mod">🔗</span><code class="py-imp-sym">${escapeHtml(a)}</code></span>`;
        })
        .join("");

      return `
        <div class="segment-py-wrap" data-seg-id="${seg.id}">
          <div class="py-header-card html-header-card py-interactive-block" data-seg-id="${seg.id}" title="HTML Document Head (L${seg.start_line}-${seg.end_line})">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-html">🌐 HEAD</span>
              <span class="py-header-doc">${escapeHtml(title)}</span>
              <span class="py-encoding-pill">HTML5</span>
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
            </div>
            ${
              assetPills
                ? `<div class="py-imports-row"><span class="py-imports-label">🔗 关联资源</span><div class="py-imports-list">${assetPills}</div></div>`
                : ""
            }
          </div>
          <pre class="md-code-block sh-stage-code py-interactive-block" data-seg-id="${seg.id}"><code>${highlightHtmlCode(trimmed)}</code></pre>
        </div>
      `;
    }

    let badge = "🌐 HTML";
    let cardMod = "html-module-card";
    let headMod = "html-module-header";
    let badgeMod = "html-badge-mod";
    if (/^<style\b/.test(firstLine)) {
      badge = "🎨 STYLE";
      cardMod = "css-module-card";
      headMod = "css-module-header";
      badgeMod = "css-badge-mod";
    } else if (/^<script\b/.test(firstLine) && !/\bsrc\s*=/.test(firstLine)) {
      badge = "⚡ SCRIPT";
      cardMod = "js-module-card";
      headMod = "js-module-header";
      badgeMod = "js-badge-mod";
    }

    return `
      <div class="segment-py-wrap" data-seg-id="${seg.id}">
        <div class="sh-stage-card ${cardMod} py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 HTML 区块 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header ${headMod}">
            <span class="sh-stage-badge ${badgeMod}">${badge}</span>
            <code class="sh-func-sig">${escapeHtml(title)}</code>
            ${subtitle && subtitle !== title ? `<span class="sh-stage-title">${escapeHtml(subtitle.slice(0, 72))}</span>` : ""}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          <pre class="md-code-block sh-stage-code"><code>${highlightHtmlCode(trimmed)}</code></pre>
        </div>
      </div>
    `;
  });

  // 扩展语言 7: CSS / SCSS / Less 样式表 (.css, .scss, .less)
  registerFormat([".css", ".scss", ".less"], function renderCssSegment(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    const trimmed = rawText.trim();
    const title = seg.signature || "CSS Rules";
    const subtitle = seg.purpose_comment || `L${seg.start_line}-${seg.end_line}`;
    const isRoot = /(?:^|\n)\s*:root\b/.test(trimmed);

    if (isRoot) {
      const vars = [];
      const varRe = /(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);/g;
      let vm;
      while ((vm = varRe.exec(trimmed)) !== null && vars.length < 14) {
        vars.push({ name: vm[1], val: vm[2].trim().slice(0, 24) });
      }
      const varPills = vars
        .map(
          (v) =>
            `<span class="py-import-pill"><span class="py-imp-mod">${escapeHtml(v.name)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(v.val)}</code></span>`
        )
        .join("");

      return `
        <div class="segment-py-wrap" data-seg-id="${seg.id}">
          <div class="py-header-card css-header-card py-interactive-block" data-seg-id="${seg.id}" title="CSS Tokens (L${seg.start_line}-${seg.end_line})">
            <div class="py-header-top">
              <span class="ai-badge ai-badge-css">🎨 TOKENS</span>
              <span class="py-header-doc">${escapeHtml(title)}</span>
              <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
            </div>
            ${
              varPills
                ? `<div class="py-imports-row"><span class="py-imports-label">🎨 CSS 变量</span><div class="py-imports-list">${varPills}</div></div>`
                : ""
            }
          </div>
          <pre class="md-code-block sh-stage-code py-interactive-block" data-seg-id="${seg.id}"><code>${highlightCssCode(trimmed)}</code></pre>
        </div>
      `;
    }

    let badge = "🎨 CSS";
    if (/^@media\b/i.test(trimmed)) badge = "📱 MEDIA";
    else if (/^@(?:-webkit-)?keyframes\b/i.test(trimmed)) badge = "🎞️ KEYFRAMES";
    else if (/^@(?:layer|supports|container)\b/i.test(trimmed)) badge = "🧩 AT-RULE";

    return `
      <div class="segment-py-wrap" data-seg-id="${seg.id}">
        <div class="sh-stage-card css-module-card py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 CSS 区块 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header css-module-header">
            <span class="sh-stage-badge css-badge-mod">${badge}</span>
            <code class="sh-func-sig">${escapeHtml(title)}</code>
            ${subtitle && subtitle !== title ? `<span class="sh-stage-title">${escapeHtml(subtitle.slice(0, 72))}</span>` : ""}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          <pre class="md-code-block sh-stage-code"><code>${highlightCssCode(trimmed)}</code></pre>
        </div>
      </div>
    `;
  });

  // ---------------------------------------------------------------------------
  // 通用多语言渲染工厂 (供第二档花括号语言与第三档脚本/数据语言复用)
  // ---------------------------------------------------------------------------
  function registerCodeLanguage(cfg) {
    const {
      id,
      exts,
      tag,
      icon,
      accent = id,
      commentLine = "//",
      commentBlock = ["/*", "*/"],
      fencedAliases = [],
      highlightConfig,
      customHighlight,
      extractImports,
      detectKind,
      headerTitle,
    } = cfg;

    const hlFn = customHighlight || ((code) => highlightGenericCode(code, highlightConfig || { commentLine, blockStart: commentBlock ? commentBlock[0] : null, blockEnd: commentBlock ? commentBlock[1] : null }));

    TAG_ICONS[tag.toUpperCase()] = icon;
    exts.forEach((ext) => {
      LANG_META_BY_EXT.set(ext.toLowerCase(), {
        id,
        tag: tag.toUpperCase(),
        icon,
        commentLine,
        commentBlock,
        highlight: hlFn,
      });
    });
    if (fencedAliases.length > 0) {
      registerFencedHighlighter(fencedAliases, hlFn);
    }

    registerFormat(exts, function renderConfiguredCodeSegment(rawText, seg) {
      if (!rawText || !rawText.trim()) return "";
      const trimmed = rawText.trim();
      const blocksHtml = [];

      if (seg.start_line === 1 && typeof extractImports === "function") {
        const headerInfo = extractImports(trimmed);
        if (headerInfo && (headerInfo.imports.length > 0 || headerInfo.docLines.length > 0 || headerInfo.mode)) {
          const i18n = window.VibeI18n;
          const importsLabel = headerInfo.importsLabel || (i18n ? i18n.t("py_imports") : "依赖导入");
          const docTitle = headerInfo.docLines.length > 0
            ? escapeHtml(headerInfo.docLines.slice(0, 2).join(" · "))
            : escapeHtml(headerTitle || `${tag} Module Header`);
          const pills = headerInfo.imports
            .slice(0, 14)
            .map((item) => {
              if (item.targets) {
                return `<span class="py-import-pill" title="${escapeHtml(item.raw || item.mod)}"><span class="py-imp-mod">${escapeHtml(item.mod)}</span><span class="py-imp-arrow">:</span><code class="py-imp-sym">${escapeHtml(item.targets)}</code></span>`;
              }
              return `<span class="py-import-pill" title="${escapeHtml(item.raw || item.mod)}"><code class="py-imp-sym">${escapeHtml(item.mod)}</code></span>`;
            })
            .join("");

          blocksHtml.push(`
            <div class="py-header-card lang-header-${accent} py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑 ${tag} 头文件 (L${seg.start_line}-${seg.end_line})">
              <div class="py-header-top">
                <span class="ai-badge ai-badge-${accent}">${icon} HEADER</span>
                <span class="py-header-doc">${docTitle}</span>
                ${headerInfo.mode ? `<span class="py-encoding-pill">${escapeHtml(headerInfo.mode)}</span>` : ""}
                <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
              </div>
              ${
                pills
                  ? `<div class="py-imports-row"><span class="py-imports-label">${escapeHtml(importsLabel)}</span><div class="py-imports-list">${pills}</div></div>`
                  : ""
              }
            </div>
          `);
          const rest = headerInfo.restCode ? headerInfo.restCode.trim() : "";
          if (!rest) {
            return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
          }
          blocksHtml.push(
            `<pre class="md-code-block sh-stage-code py-interactive-block" data-seg-id="${seg.id}"><code>${hlFn(rest)}</code></pre>`
          );
          return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
        }
      }

      const sig = seg.signature || trimmed.split("\n")[0].trim().slice(0, 72) || `${tag} Module`;
      const purpose = seg.purpose_comment || "";
      const kindLabel = typeof detectKind === "function" ? detectKind(sig, trimmed) : "MODULE";

      blocksHtml.push(`
        <div class="sh-stage-card lang-card-${accent} py-interactive-block" data-seg-id="${seg.id}" title="点击快速编辑此 ${tag} 模块 (L${seg.start_line}-${seg.end_line})">
          <div class="sh-stage-header lang-head-${accent}">
            <span class="sh-stage-badge lang-badge-${accent}">${icon} ${escapeHtml(kindLabel)}</span>
            <code class="sh-func-sig">${escapeHtml(sig)}</code>
            ${purpose && purpose !== sig ? `<span class="sh-stage-title">${escapeHtml(purpose.slice(0, 72))}</span>` : ""}
            <span class="ai-line-tag" style="margin-left:auto;">L${seg.start_line}-${seg.end_line}</span>
          </div>
          <pre class="md-code-block sh-stage-code"><code>${hlFn(trimmed)}</code></pre>
        </div>
      `);
      return `<div class="segment-py-wrap" data-seg-id="${seg.id}">${blocksHtml.join("")}</div>`;
    });
  }

  registerFormat([".csv", ".tsv"], function renderDelimitedTable(rawText, seg, filename) {
    if (!rawText || !rawText.trim()) return "";
    // The explorer reads the original segment after mounting. Keep a text preview as fallback.
    const preview = escapeHtml(rawText.slice(0, 2400)) + (rawText.length > 2400 ? "…" : "");
    return `<div class="csv-table-card" data-format="${/\.tsv$/i.test(filename) ? "tsv" : "csv"}" data-seg-id="${escapeHtml(seg.id)}"><pre class="md-code-block">${preview}</pre></div>`;
  });

  registerFormat([".tex"], function renderCodeFallback(rawText, seg) {
    if (!rawText || !rawText.trim()) return "";
    return `<pre class="md-code-block py-interactive-block" data-seg-id="${seg.id}"><code>${escapeHtml(rawText.trim())}</code></pre>`;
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
    TS: "🔷",
    TSX: "⚛️",
    JSX: "⚛️",
    SH: "🐚",
    HTML: "🌐",
    CSS: "🎨",
  };

  const TAG_ICON_NAMES = {
    LOCK: "lock",
    EDIT: "edit",
    SKIP: "skip",
    CONSTRAINT: "shield",
    CONTEXT: "book-open",
    PY: "code",
    JS: "code",
    CJS: "package",
    TS: "code",
    TSX: "code",
    JSX: "code",
    SH: "terminal",
    HTML: "globe",
    CSS: "palette",
    SECTION: "layers",
  };

  function renderTagBadgeIcon(tag, size) {
    const key = TAG_ICON_NAMES[String(tag || "").toUpperCase()] || "tag";
    if (window.VibeIcons && typeof window.VibeIcons.svg === "function") {
      return window.VibeIcons.svg(key, { size: size || 11 });
    }
    return "";
  }

  function getCommentPrefixForFile(filename, seg) {
    const meta = getLanguageMeta(filename);
    if (meta) {
      if (meta.commentLine) return meta.commentLine;
      if (meta.commentBlock) return meta.commentBlock[0];
    }
    const lang = String((seg && seg.code_lang) || "").toLowerCase();
    if (["js", "cjs", "commonjs", "javascript", "ts", "typescript", "tsx", "jsx", "go", "rust", "rs", "c", "cpp", "java", "cs", "swift", "kt", "kotlin"].includes(lang)) {
      return "//";
    }
    if (["sql", "lua"].includes(lang)) {
      return "--";
    }
    return "#";
  }

  function registerShellAiFuncIfAny(seg, filename) {
    if (!/\.(sh|bash|zsh)$/i.test(filename || "") || !seg.signature) return;
    const m =
      seg.signature.match(/^function\s+([a-zA-Z_][a-zA-Z0-9_-]*)/) ||
      seg.signature.match(/^([a-zA-Z_][a-zA-Z0-9_-]*)\s*\(\s*\)/);
    if (m) {
      registerLocalShellFunc(m[1], {
        line: seg.start_line,
        desc: seg.purpose_comment || `@AI:${seg.tag} 标记函数 (L${seg.start_line}-${seg.end_line})`,
      });
    }
  }

  // 1. @AI:LOCK 专属渲染器：琥珀色语义标签 + 锁图标 + 函数签名 + 折叠计数 + 作用注释
  registerTagCard("LOCK", function renderLockCard(seg, filename) {
    registerShellAiFuncIfAny(seg, filename);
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
          <span class="ai-badge ai-badge-lock">${renderTagBadgeIcon("LOCK", 11)} LOCK</span>
          <code class="ai-signature-code">${sig}</code>
          ${hiddenCount > 0 ? `<span class="ai-fold-pill">${foldedText}</span>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line">${cPrefix} ${purpose}</div>` : ""}
      </div>
    `;
  });

  // 2. @AI:EDIT 专属渲染器：低饱和绿语义标签 + 编辑图标 + 焦点展开代码
  registerTagCard("EDIT", function renderEditCard(seg, filename) {
    registerShellAiFuncIfAny(seg, filename);
    const sig = escapeHtml(seg.signature || "");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const rawBody = seg.hidden_body || "";
    const meta = getLanguageMeta(filename);
    const fencedHl = seg.code_lang ? FENCED_HIGHLIGHTERS.get(String(seg.code_lang).toLowerCase()) : null;
    const body = rawBody
      ? meta && typeof meta.highlight === "function"
        ? meta.highlight(rawBody)
        : fencedHl
        ? fencedHl(rawBody, String(seg.code_lang || "").toLowerCase())
        : escapeHtml(rawBody)
      : "";
    const isMd = /\.(md|markdown|mdx|mdc)$/i.test(filename || "") && !seg.in_code_fence;
    const cPrefix = getCommentPrefixForFile(filename, seg);

    return `
      <div class="ai-card ai-card-edit ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:EDIT · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-edit">${renderTagBadgeIcon("EDIT", 11)} EDIT</span>
          ${sig ? `<code class="ai-signature-code">${sig}</code>` : ""}
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
        ${purpose ? `<div class="ai-purpose-line">${cPrefix} ${purpose}</div>` : ""}
        ${body ? `<pre class="ai-expanded-code"><code>${body}</code></pre>` : ""}
      </div>
    `;
  });

  // 3. @AI:SKIP 专属渲染器：中性灰语义标签 + 跳过图标 + 单行弱化备注
  registerTagCard("SKIP", function renderSkipCard(seg, filename) {
    const summary = escapeHtml(seg.signature || seg.purpose_comment || "(SKIP)");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-skip ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:SKIP · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-skip">${renderTagBadgeIcon("SKIP", 11)} SKIP</span>
          <span class="ai-skip-preview">${summary}</span>
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
      </div>
    `;
  });

  // 4. @AI:CONSTRAINT（紫+盾牌）与 @AI:CONTEXT（蓝+上下文）
  function renderRuleOrContextCard(seg, filename) {
    const tag = seg.tag || "CONTEXT";
    const lower = tag.toLowerCase();
    const iconHtml = renderTagBadgeIcon(tag, 11);
    const sig = escapeHtml(seg.signature || "");
    const purpose = escapeHtml(seg.purpose_comment || "");
    const isMd = /\.md$/i.test(filename || "") && !seg.in_code_fence;

    return `
      <div class="ai-card ai-card-${lower} ${isMd ? "ai-card-md-subtle" : ""}" data-seg-id="${seg.id}" role="button" tabindex="0" title="@AI:${tag} · L${seg.start_line}-${seg.end_line}">
        <div class="ai-compact-row">
          <span class="ai-badge ai-badge-${lower}">${iconHtml} ${tag}</span>
          <span class="ai-rule-text">${sig}${purpose ? ` <span class="ai-purpose-inline">· ${purpose}</span>` : ""}</span>
          <span class="ai-line-tag">L${seg.start_line}-${seg.end_line}</span>
        </div>
      </div>
    `;
  }

  registerTagCard("CONSTRAINT", renderRuleOrContextCard);
  registerTagCard("CONTEXT", renderRuleOrContextCard);

  // ---------------------------------------------------------------------------
  // 第二档：通用花括号编程语言家族注册 (Go / Rust / C / C++ / Java / C# / Swift / Kotlin)
  // ---------------------------------------------------------------------------
  function extractLeadingComments(lines, linePrefix = "//") {
    const docs = [];
    let i = 0;
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) {
        i++;
        continue;
      }
      if (linePrefix && t.startsWith(linePrefix)) {
        const clean = t.replace(new RegExp(`^${linePrefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}+\\s*`), "").trim();
        if (clean && !clean.startsWith("@AI:")) docs.push(clean);
        i++;
      } else if (t.startsWith("/*")) {
        while (i < lines.length) {
          const cur = lines[i].trim();
          const clean = cur.replace(/^\/\*+\s*/, "").replace(/\s*\*+\/$/, "").replace(/^\*\s?/, "").trim();
          if (clean && !clean.startsWith("@AI:")) docs.push(clean);
          const hitEnd = cur.includes("*/");
          i++;
          if (hitEnd) break;
        }
      } else {
        break;
      }
    }
    return { docs, nextIdx: i };
  }

  registerCodeLanguage({
    id: "go",
    exts: [".go"],
    tag: "GO",
    icon: "🐹",
    accent: "go",
    fencedAliases: ["go", "golang"],
    headerTitle: "Go Package Header",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      keywords:
        "package|import|func|return|type|struct|interface|map|chan|go|defer|select|case|default|switch|if|else|for|range|break|continue|fallthrough|goto|var|const|nil|true|false|iota",
      types:
        "string|int|int8|int16|int32|int64|uint|uint8|uint16|uint32|uint64|uintptr|float32|float64|complex64|complex128|byte|rune|bool|error|any|comparable|context|Context",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      let pkg = "";
      const imports = [];
      let inGroup = false;
      for (const raw of lines) {
        const t = raw.trim();
        const pm = t.match(/^package\s+([a-zA-Z_]\w*)/);
        if (pm) {
          pkg = `package ${pm[1]}`;
          continue;
        }
        if (/^import\s*\(/.test(t)) {
          inGroup = true;
          continue;
        }
        if (inGroup) {
          if (t === ")") {
            inGroup = false;
            continue;
          }
          const im = t.match(/^(?:([a-zA-Z_.]\w*)\s+)?"([^"]+)"/);
          if (im) imports.push({ mod: im[2], targets: im[1] || "", raw: t });
          continue;
        }
        const single = t.match(/^import\s+(?:([a-zA-Z_.]\w*)\s+)?"([^"]+)"/);
        if (single) imports.push({ mod: single[2], targets: single[1] || "", raw: t });
      }
      return pkg || imports.length ? { mode: pkg, docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/^func\s*\([^)]*\)/.test(sig)) return "METHOD";
      if (/^func\b/.test(sig)) return "FUNC";
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\binterface\b/.test(sig)) return "INTERFACE";
      if (/^type\b/.test(sig)) return "TYPE";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "php",
    exts: [".php", ".phtml"],
    tag: "PHP",
    icon: "🐘",
    accent: "php",
    fencedAliases: ["php", "phtml"],
    headerTitle: "PHP Module Header",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      keywords:
        "function|class|interface|trait|enum|namespace|use|extends|implements|public|protected|private|static|final|abstract|readonly|const|var|return|if|elseif|else|switch|case|default|match|for|foreach|as|while|do|break|continue|try|catch|finally|throw|new|echo|print|require|require_once|include|include_once|declare|fn|yield|true|false|null|array|isset|empty",
      types:
        "int|float|string|bool|array|object|callable|iterable|void|mixed|never|self|parent|static|Throwable|Exception|PDO|DateTime|stdClass",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      const imports = [];
      let ns = "";
      for (const raw of lines) {
        const t = raw.trim();
        const nm = t.match(/^namespace\s+([^;]+);?/);
        if (nm) ns = nm[1].trim();
        const um = t.match(/^use\s+([^;]+);?/);
        if (um) imports.push({ mod: um[1].trim().slice(0, 48), targets: "", raw: t });
        const rm = t.match(/^(?:require|include)(?:_once)?\s*\(?\s*['"]([^'"]+)['"]/);
        if (rm) imports.push({ mod: rm[1].trim(), targets: "", raw: t });
      }
      return imports.length || ns ? { mode: ns ? `NS ${ns}` : "PHP", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\binterface\b/.test(sig)) return "INTERFACE";
      if (/\btrait\b/.test(sig)) return "TRAIT";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\bfunction\b/.test(sig)) return "FN";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "rust",
    exts: [".rs"],
    tag: "RS",
    icon: "🦀",
    accent: "rust",
    fencedAliases: ["rust", "rs"],
    headerTitle: "Rust Module Header",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      decoratorPrefix: "#[",
      keywords:
        "fn|let|mut|const|static|struct|enum|trait|impl|type|mod|pub|use|crate|super|self|Self|as|in|where|for|loop|while|if|else|match|return|break|continue|async|await|move|unsafe|extern|ref|dyn|true|false|macro_rules",
      types:
        "i8|i16|i32|i64|i128|isize|u8|u16|u32|u64|u128|usize|f32|f64|bool|char|str|String|Vec|Option|Result|Box|Rc|Arc|HashMap|HashSet|BTreeMap|Pin|Future|Some|None|Ok|Err",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      const imports = [];
      let hasMod = false;
      for (const raw of lines) {
        const t = raw.trim();
        const um = t.match(/^(?:pub(?:\([^)]*\))?\s+)?use\s+([^;]+);?/);
        if (um) imports.push({ mod: um[1].trim().slice(0, 44), targets: "", raw: t });
        const mm = t.match(/^(?:pub(?:\([^)]*\))?\s+)?mod\s+([a-zA-Z_]\w*)\s*;/);
        if (mm) {
          hasMod = true;
          imports.push({ mod: `mod ${mm[1]}`, targets: "", raw: t });
        }
      }
      return imports.length ? { mode: hasMod ? "CRATE" : "RUST", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\btrait\b/.test(sig)) return "TRAIT";
      if (/\bimpl\b/.test(sig)) return "IMPL";
      if (/\bmacro_rules!/.test(sig)) return "MACRO";
      if (/\bfn\b/.test(sig)) return "FN";
      if (/\bmod\b/.test(sig)) return "MOD";
      return "MODULE";
    },
  });

  function extractCIncludes(text, defaultMode) {
    const lines = text.split("\n");
    const { docs } = extractLeadingComments(lines, "//");
    const imports = [];
    let mode = "";
    for (const raw of lines) {
      const t = raw.trim();
      const inc = t.match(/^#\s*include\s+([<"][^>"]+[>"])/);
      if (inc) imports.push({ mod: inc[1], targets: "", raw: t });
      if (/^#\s*pragma\s+once\b/.test(t)) mode = "HEADER";
      const useNs = t.match(/^using\s+namespace\s+([a-zA-Z0-9_:]+)\s*;/);
      if (useNs) imports.push({ mod: "using", targets: useNs[1], raw: t });
    }
    return imports.length || mode ? { mode: mode || defaultMode, docLines: docs, imports, importsLabel: "包含头文件", restCode: "" } : null;
  }

  registerCodeLanguage({
    id: "c",
    exts: [".c", ".h"],
    tag: "C",
    icon: "⚙️",
    accent: "c",
    fencedAliases: ["c", "h"],
    headerTitle: "C Header & Includes",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      preprocessor: true,
      keywords:
        "auto|break|case|const|continue|default|do|else|enum|extern|for|goto|if|inline|register|restrict|return|sizeof|static|struct|switch|typedef|union|volatile|while|NULL|true|false",
      types:
        "void|char|short|int|long|float|double|signed|unsigned|bool|size_t|ssize_t|ptrdiff_t|int8_t|int16_t|int32_t|int64_t|uint8_t|uint16_t|uint32_t|uint64_t|FILE",
    },
    extractImports: (text) => extractCIncludes(text, "C"),
    detectKind(sig) {
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\bunion\b/.test(sig)) return "UNION";
      if (/\(/.test(sig)) return "FUNC";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "cpp",
    exts: [".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"],
    tag: "CPP",
    icon: "⚙️",
    accent: "cpp",
    fencedAliases: ["cpp", "c++", "cxx", "hpp"],
    headerTitle: "C++ Header & Includes",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      preprocessor: true,
      keywords:
        "alignas|alignof|auto|break|case|catch|class|concept|const|consteval|constexpr|constinit|continue|co_await|co_return|co_yield|decltype|default|delete|do|else|enum|explicit|export|extern|final|for|friend|goto|if|inline|mutable|namespace|new|noexcept|nullptr|operator|override|private|protected|public|requires|return|sizeof|static|struct|switch|template|this|throw|try|typedef|typename|union|using|virtual|volatile|while|true|false",
      types:
        "void|bool|char|short|int|long|float|double|size_t|uint8_t|uint32_t|uint64_t|int32_t|int64_t|std|string|string_view|vector|map|unordered_map|set|optional|variant|unique_ptr|shared_ptr|span|pair|tuple",
    },
    extractImports: (text) => extractCIncludes(text, "C++"),
    detectKind(sig) {
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\bnamespace\b/.test(sig)) return "NAMESPACE";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\(/.test(sig)) return "FUNC";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "java",
    exts: [".java"],
    tag: "JAVA",
    icon: "☕",
    accent: "java",
    fencedAliases: ["java"],
    headerTitle: "Java Package & Imports",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      decoratorPrefix: "@",
      keywords:
        "package|import|public|protected|private|class|interface|enum|record|extends|implements|abstract|final|static|synchronized|volatile|transient|native|strictfp|sealed|permits|non-sealed|new|return|if|else|switch|case|default|for|while|do|break|continue|try|catch|finally|throw|throws|instanceof|this|super|var|void|true|false|null",
      types:
        "String|Object|Integer|Long|Double|Float|Boolean|Byte|Short|Character|List|ArrayList|Map|HashMap|Set|Optional|Stream|CompletableFuture|Exception|RuntimeException|int|long|double|float|boolean|byte|short|char",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      let pkg = "";
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const pm = t.match(/^package\s+([^;]+);/);
        if (pm) pkg = pm[1].trim();
        const im = t.match(/^import\s+(?:static\s+)?([^;]+);/);
        if (im) {
          const full = im[1].trim();
          const lastDot = full.lastIndexOf(".");
          imports.push(lastDot > 0 ? { mod: full.slice(0, lastDot), targets: full.slice(lastDot + 1), raw: t } : { mod: full, targets: "", raw: t });
        }
      }
      return pkg || imports.length ? { mode: pkg || "JAVA", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\binterface\b/.test(sig)) return "INTERFACE";
      if (/\brecord\b/.test(sig)) return "RECORD";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\(/.test(sig)) return "METHOD";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "cs",
    exts: [".cs"],
    tag: "CS",
    icon: "🔷",
    accent: "cs",
    fencedAliases: ["cs", "csharp", "c#"],
    headerTitle: "C# Using Directives",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      decoratorPrefix: "[",
      keywords:
        "using|global|namespace|public|private|protected|internal|class|struct|interface|record|enum|delegate|static|abstract|sealed|partial|readonly|ref|out|in|virtual|override|async|await|new|return|if|else|switch|case|default|for|foreach|while|do|break|continue|try|catch|finally|throw|is|as|typeof|nameof|this|base|var|void|true|false|null|get|set|init|where",
      types:
        "string|int|long|double|float|decimal|bool|byte|char|object|dynamic|Task|ValueTask|List|Dictionary|IEnumerable|IReadOnlyList|Action|Func|Span|Guid|DateTime|CancellationToken",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      let ns = "";
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const um = t.match(/^(?:global\s+)?using\s+(?:static\s+)?([^;]+);/);
        if (um) imports.push({ mod: um[1].trim(), targets: "", raw: t });
        const nm = t.match(/^namespace\s+([^;{]+);/);
        if (nm) ns = nm[1].trim();
      }
      return ns || imports.length ? { mode: ns || ".NET", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\bnamespace\b/.test(sig)) return "NAMESPACE";
      if (/\binterface\b/.test(sig)) return "INTERFACE";
      if (/\brecord\b/.test(sig)) return "RECORD";
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\(/.test(sig)) return "METHOD";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "swift",
    exts: [".swift"],
    tag: "SWIFT",
    icon: "🦅",
    accent: "swift",
    fencedAliases: ["swift"],
    headerTitle: "Swift Imports",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      decoratorPrefix: "@",
      keywords:
        "import|public|private|fileprivate|internal|open|final|class|struct|enum|protocol|extension|actor|func|init|deinit|typealias|associatedtype|let|var|static|override|mutating|async|await|throws|rethrows|try|catch|throw|return|if|else|guard|switch|case|default|for|in|while|repeat|break|continue|defer|where|some|any|self|Self|super|nil|true|false",
      types:
        "String|Int|Double|Float|Bool|Array|Dictionary|Set|Optional|Result|Task|Error|Data|URL|Date|UUID|View|State|Binding|ObservableObject|Void|AnyObject",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const im = t.match(/^(?:@_exported\s+)?import\s+([a-zA-Z0-9_.]+)/);
        if (im) imports.push({ mod: im[1], targets: "", raw: t });
      }
      return imports.length ? { mode: "SWIFT", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\bprotocol\b/.test(sig)) return "PROTOCOL";
      if (/\bextension\b/.test(sig)) return "EXTENSION";
      if (/\bactor\b/.test(sig)) return "ACTOR";
      if (/\bstruct\b/.test(sig)) return "STRUCT";
      if (/\benum\b/.test(sig)) return "ENUM";
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\bfunc\b|\binit\b/.test(sig)) return "FUNC";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "kotlin",
    exts: [".kt", ".kts"],
    tag: "KT",
    icon: "🟣",
    accent: "kotlin",
    fencedAliases: ["kt", "kotlin", "kts"],
    headerTitle: "Kotlin Package & Imports",
    highlightConfig: {
      commentLine: "//",
      blockStart: "/*",
      blockEnd: "*/",
      decoratorPrefix: "@",
      keywords:
        "package|import|public|private|protected|internal|open|abstract|sealed|data|enum|annotation|value|class|interface|object|companion|fun|val|var|const|lateinit|by|override|suspend|inline|operator|infix|return|if|else|when|for|in|while|do|break|continue|try|catch|finally|throw|is|as|this|super|true|false|null|typealias",
      types:
        "String|Int|Long|Double|Float|Boolean|Unit|Any|Nothing|List|MutableList|Map|MutableMap|Set|Pair|Triple|Result|Flow|Deferred|CoroutineScope",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "//");
      let pkg = "";
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const pm = t.match(/^package\s+([^\s;]+)/);
        if (pm) pkg = pm[1].trim();
        const im = t.match(/^import\s+([^\s;]+)/);
        if (im) {
          const full = im[1].trim();
          const lastDot = full.lastIndexOf(".");
          imports.push(lastDot > 0 ? { mod: full.slice(0, lastDot), targets: full.slice(lastDot + 1), raw: t } : { mod: full, targets: "", raw: t });
        }
      }
      return pkg || imports.length ? { mode: pkg || "KOTLIN", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/\binterface\b/.test(sig)) return "INTERFACE";
      if (/\bobject\b/.test(sig)) return "OBJECT";
      if (/\bdata\s+class\b/.test(sig)) return "DATA CLASS";
      if (/\benum\s+class\b/.test(sig)) return "ENUM";
      if (/\bclass\b/.test(sig)) return "CLASS";
      if (/\bfun\b/.test(sig)) return "FUN";
      return "MODULE";
    },
  });

  // ---------------------------------------------------------------------------
  // 第三档：数据科学、查询与脚本语言注册 (R / SQL / Julia / Lua / Ruby)
  // ---------------------------------------------------------------------------
  registerCodeLanguage({
    id: "r",
    exts: [".r"],
    tag: "R",
    icon: "📊",
    accent: "r",
    commentLine: "#",
    commentBlock: null,
    fencedAliases: ["r", "rlang"],
    headerTitle: "R Script Header & Packages",
    highlightConfig: {
      commentLine: "#",
      blockStart: null,
      blockEnd: null,
      keywords:
        "if|else|repeat|while|function|for|in|next|break|return|TRUE|FALSE|NULL|Inf|NaN|NA|NA_integer_|NA_real_|NA_complex_|NA_character_|library|require|source|options",
      types:
        "data|frame|tibble|list|vector|matrix|factor|numeric|character|logical|integer|ggplot|dplyr|tidyr|purrr|readr|R6Class|setClass",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "#");
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const lm = t.match(/(?:library|require)\(\s*['"]?([a-zA-Z0-9_.]+)['"]?/);
        if (lm) imports.push({ mod: lm[1], targets: "", raw: t });
        const sm = t.match(/^source\(\s*['"]([^'"]+)['"]/);
        if (sm) imports.push({ mod: "source", targets: sm[1], raw: t });
      }
      return imports.length ? { mode: "R", docLines: docs, imports, importsLabel: "加载包/脚本", restCode: "" } : null;
    },
    detectKind(sig, raw) {
      if (/(?:<-|=)\s*function\s*\(/.test(sig)) return "FUNC";
      if (/R6Class|setClass/.test(sig)) return "CLASS";
      if (/^#\s*.+[-=#]{4,}/.test(raw.split("\n")[0].trim())) return "STAGE";
      return "BLOCK";
    },
  });

  registerCodeLanguage({
    id: "sql",
    exts: [".sql"],
    tag: "SQL",
    icon: "🗄️",
    accent: "sql",
    commentLine: "--",
    commentBlock: ["/*", "*/"],
    fencedAliases: ["sql", "postgres", "postgresql", "mysql", "sqlite"],
    headerTitle: "SQL Script Header",
    highlightConfig: {
      commentLine: "--",
      blockStart: "/*",
      blockEnd: "*/",
      caseInsensitive: true,
      keywords:
        "SELECT|DISTINCT|FROM|WHERE|JOIN|INNER|LEFT|RIGHT|FULL|OUTER|CROSS|ON|USING|GROUP|BY|HAVING|ORDER|ASC|DESC|LIMIT|OFFSET|UNION|ALL|EXCEPT|INTERSECT|WITH|RECURSIVE|AS|INSERT|INTO|VALUES|UPDATE|SET|DELETE|MERGE|CREATE|OR|REPLACE|TEMP|TEMPORARY|MATERIALIZED|TABLE|VIEW|INDEX|FUNCTION|PROCEDURE|TRIGGER|SCHEMA|TYPE|ALTER|DROP|IF|NOT|EXISTS|PRIMARY|KEY|FOREIGN|REFERENCES|UNIQUE|DEFAULT|CHECK|CONSTRAINT|CASE|WHEN|THEN|ELSE|END|AND|OR|IN|IS|NULL|LIKE|ILIKE|BETWEEN|OVER|PARTITION|RETURNS|LANGUAGE|BEGIN|RETURN|DECLARE|PRAGMA|USE",
      types:
        "INT|INTEGER|BIGINT|SMALLINT|SERIAL|BIGSERIAL|NUMERIC|DECIMAL|FLOAT|DOUBLE|REAL|BOOLEAN|BOOL|TEXT|VARCHAR|CHAR|DATE|TIME|TIMESTAMP|TIMESTAMPTZ|JSON|JSONB|UUID|BYTEA|ARRAY",
    },
    detectKind(sig) {
      const up = sig.toUpperCase();
      if (/^CREATE\b.*\bTABLE\b/.test(up)) return "TABLE";
      if (/^CREATE\b.*\bVIEW\b/.test(up)) return "VIEW";
      if (/^CREATE\b.*\b(?:FUNCTION|PROCEDURE)\b/.test(up)) return "FUNC";
      if (/^CREATE\b.*\bINDEX\b/.test(up)) return "INDEX";
      if (/^WITH\b/.test(up)) return "CTE";
      if (/^SELECT\b/.test(up)) return "SELECT";
      if (/^(?:INSERT|UPDATE|DELETE|MERGE)\b/.test(up)) return "DML";
      if (/^(?:ALTER|DROP)\b/.test(up)) return "DDL";
      return "SQL";
    },
  });

  registerCodeLanguage({
    id: "julia",
    exts: [".jl"],
    tag: "JL",
    icon: "🔬",
    accent: "julia",
    commentLine: "#",
    commentBlock: ["#=", "=#"],
    fencedAliases: ["jl", "julia"],
    headerTitle: "Julia Module Header",
    highlightConfig: {
      commentLine: "#",
      blockStart: "#=",
      blockEnd: "=#",
      decoratorPrefix: "@",
      keywords:
        "module|baremodule|using|import|export|include|function|macro|struct|mutable|abstract|primitive|type|begin|let|do|end|if|elseif|else|for|while|in|break|continue|try|catch|finally|return|const|global|local|where|isa|true|false|nothing|missing",
      types:
        "Int|Int64|Int32|UInt64|Float64|Float32|Bool|String|Symbol|Char|Any|Number|Real|AbstractFloat|Array|Vector|Matrix|Dict|Set|Tuple|NamedTuple|DataFrame|Function",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "#");
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const um = t.match(/^(?:using|import)\s+(.+)$/);
        if (um) imports.push({ mod: um[1].trim().slice(0, 42), targets: "", raw: t });
        const im = t.match(/^include\(\s*["']([^"']+)["']\s*\)/);
        if (im) imports.push({ mod: "include", targets: im[1], raw: t });
      }
      return imports.length ? { mode: "JULIA", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/^(?:mutable\s+)?struct\b/.test(sig)) return "STRUCT";
      if (/^abstract\s+type\b/.test(sig)) return "TYPE";
      if (/^macro\b/.test(sig)) return "MACRO";
      if (/^(?:bare)?module\b/.test(sig)) return "MODULE";
      if (/^function\b|\([^)]*\)\s*=/.test(sig)) return "FUNC";
      return "BLOCK";
    },
  });

  registerCodeLanguage({
    id: "lua",
    exts: [".lua"],
    tag: "LUA",
    icon: "🌙",
    accent: "lua",
    commentLine: "--",
    commentBlock: ["--[[", "]]"],
    fencedAliases: ["lua"],
    headerTitle: "Lua Module Header",
    highlightConfig: {
      commentLine: "--",
      blockStart: "--[[",
      blockEnd: "]]",
      keywords:
        "local|function|end|if|then|elseif|else|for|in|while|do|repeat|until|break|return|and|or|not|nil|true|false|goto|require",
      types: "string|table|math|io|os|coroutine|debug|utf8|pairs|ipairs|pcall|xpcall|setmetatable|getmetatable|tonumber|tostring|type|print",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "--");
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const rm = t.match(/^(?:local\s+([a-zA-Z_]\w*)\s*=\s*)?require\s*\(?\s*['"]([^'"]+)['"]\s*\)?/);
        if (rm) imports.push({ mod: rm[2], targets: rm[1] || "", raw: t });
      }
      return imports.length ? { mode: "LUA", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/^local\s+function\b/.test(sig)) return "LOCAL FN";
      if (/\bfunction\b/.test(sig)) return "FUNC";
      return "MODULE";
    },
  });

  registerCodeLanguage({
    id: "ruby",
    exts: [".rb"],
    tag: "RB",
    icon: "💎",
    accent: "ruby",
    commentLine: "#",
    commentBlock: ["=begin", "=end"],
    fencedAliases: ["rb", "ruby"],
    headerTitle: "Ruby Requires & Header",
    highlightConfig: {
      commentLine: "#",
      blockStart: "=begin",
      blockEnd: "=end",
      keywords:
        "module|class|def|end|if|elsif|else|unless|case|when|while|until|for|in|do|begin|rescue|ensure|raise|return|yield|super|self|true|false|nil|and|or|not|require|require_relative|include|extend|prepend|attr_reader|attr_writer|attr_accessor|private|protected|public",
      types: "String|Integer|Float|Array|Hash|Set|Symbol|Struct|OpenStruct|Time|Date|File|Dir|Regexp|Proc|Lambda|StandardError|RuntimeError",
    },
    extractImports(text) {
      const lines = text.split("\n");
      const { docs } = extractLeadingComments(lines, "#");
      const imports = [];
      for (const raw of lines) {
        const t = raw.trim();
        const rm = t.match(/^require(?:_relative)?\s+['"]([^'"]+)['"]/);
        if (rm) imports.push({ mod: rm[1], targets: "", raw: t });
      }
      return imports.length ? { mode: "RUBY", docLines: docs, imports, restCode: "" } : null;
    },
    detectKind(sig) {
      if (/^module\b/.test(sig)) return "MODULE";
      if (/^class\b/.test(sig)) return "CLASS";
      if (/^def\b/.test(sig)) return "DEF";
      return "BLOCK";
    },
  });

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
    const linkIco = window.VibeIcons ? window.VibeIcons.svg("link", { size: 11 }) : "";

    const nodeHtmlList = flowchart.nodes.map((node, idx) => {
      const isHeading = node.node_type === "heading";
      const tag = (node.tag || "SECTION").toUpperCase();
      const lowerTag = tag.toLowerCase();
      const iconHtml = renderTagBadgeIcon(isHeading && !TAG_ICON_NAMES[tag] ? "SECTION" : tag, 11);
      const badgeLabel = isHeading ? (tag === "SH" ? "STAGE" : secBadgeText) : tag;
      const calls = callEdgesByFrom[node.id] || [];
      const callBadges = calls
        .map((c) => `<span class="flow-call-badge" data-ref-path="${escapeHtml(c.to || c.label || "")}" title="Click to open or inspect dependency">${linkIco} ${escapeHtml(c.label)}</span>`)
        .join("");

      const connector =
        idx < flowchart.nodes.length - 1
          ? `<div class="flow-connector" aria-hidden="true"><span class="flow-connector-rail"></span><span class="flow-connector-tip"></span></div>`
          : "";

      return `
        <div class="flow-step-wrap">
          <div class="flow-node flow-node-${lowerTag}" data-node-id="${escapeHtml(node.id)}" data-seg-id="${node.seg_id}" data-node-type="${node.node_type}" tabindex="0" title="L${node.start_line}">
            <div class="flow-node-top">
              <span class="flow-node-badge ai-badge-${lowerTag}">${iconHtml} ${badgeLabel}</span>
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
    activeRenderDocPath = filename || "";
    if (seg.kind === "ai_block") {
      const tag = (seg.tag || "CONTEXT").toUpperCase();
      const cardFn = tagCardRenderers.get(tag) || renderRuleOrContextCard;
      return cardFn(seg, filename);
    }
    const extMatch = String(filename || ".txt").match(/(\.[^.]+)$/);
    const ext = extMatch ? extMatch[1].toLowerCase() : ".txt";
    const fmtFn = formatRenderers.get(ext) || formatRenderers.get(".txt");
    return fmtFn(seg.raw_text, seg, filename);
  }

  return {
    registerFormat,
    registerCodeLanguage,
    registerTagCard,
    registerFlowchart,
    renderSegment,
    renderFlowchart,
    getLanguageMeta,
    wrapAiTagForFile,
    escapeHtml,
    getShellTokenDoc,
    clearLocalShellFuncs,
    registerLocalShellFunc,
  };
})();
