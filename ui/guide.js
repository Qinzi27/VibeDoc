/**
 * VibeDoc 侧边快捷帮助、当前包库阅读教程与多语言注释速查 (Side Guide & Comment Reference)
 *
 * 在工作区旁侧非阻塞打开（支持停靠右侧 / 左侧），方便初次使用者或协作者一边浏览代码一边对照查看：
 * 1. 🚀 说明与当前库：VibeDoc 极简介绍 + 根据当前打开的文件夹自动生成的包库画像与分步阅读路线（文件一键直达）
 * 2. 💬 各语言注释法：完整覆盖 VibeDoc 支持的 22 种语言/格式的单行注释、多行注释、文档注释与 @AI:* 区块写法，一键复制
 * 3. 🏷️ @AI 协议：5 大语义标签与 @AI:END 规范，自动适配当前打开文件的注释语法
 */

window.VibeGuide = (function () {
  const STORAGE_SIDE = "vibedoc_guide_side";
  const STORAGE_TAB = "vibedoc_guide_tab";

  const savedSide = localStorage.getItem(STORAGE_SIDE);
  const savedTab = localStorage.getItem(STORAGE_TAB);

  const state = {
    bound: false,
    open: false,
    side: savedSide === "left" ? "left" : "right",
    activeTab: ["overview", "comments", "protocol"].includes(savedTab) ? savedTab : "overview",
    commentGroup: "all", // "workspace" | "all" | "code" | "web_doc" | "script_data"
    commentQuery: "",
    toast: "",
    toastTimer: null,
  };

  // 与 core/languages.py 及 ui/renderers.js 完整对齐的 22 种语言注释方法目录
  const LANGUAGE_COMMENTS = [
    {
      id: "javascript",
      icon: "⚡",
      nameZh: "JavaScript / CommonJS / ESM",
      nameEn: "JavaScript / CommonJS / ESM",
      group: "code",
      exts: [".js", ".mjs", ".cjs", ".jsx"],
      line: "// 单行注释",
      block: "/* 多行\n   块注释 */",
      doc: "/** JSDoc 函数说明 */",
      aiOpen: "// @AI:EDIT",
      aiClose: "// @AI:END",
      aiBody: "// 待修改说明\nfunction example() {}",
      tipZh: ".cjs (CommonJS) 与 .mjs (ESM) 均使用 // 和 /* */ 注释；.jsx 在标签内用 {/* 注释 */}。",
      tipEn: "Both .cjs (CommonJS) and .mjs (ESM) use // and /* */; inside JSX markup use {/* comment */}.",
    },
    {
      id: "typescript",
      icon: "🔷",
      nameZh: "TypeScript / TSX",
      nameEn: "TypeScript / TSX",
      group: "code",
      exts: [".ts", ".mts", ".cts", ".tsx"],
      line: "// 单行注释",
      block: "/* 多行\n   块注释 */",
      doc: "/** TSDoc 类型与参数说明 */",
      aiOpen: "// @AI:LOCK",
      aiClose: "// @AI:END",
      aiBody: "export function fmt(v: number): string { return String(v); }",
      tipZh: "注释写法与 JS 相同；.tsx 的 JSX 片段内部需使用 {/* ... */}。",
      tipEn: "Same as JS; inside TSX JSX tags wrap comments as {/* ... */}.",
    },
    {
      id: "python",
      icon: "🐍",
      nameZh: "Python",
      nameEn: "Python",
      group: "code",
      exts: [".py"],
      line: "# 单行注释",
      block: '"""\n多行文档字符串 (Docstring)\n"""',
      doc: '"""函数/类首行文档串"""',
      aiOpen: "# @AI:EDIT",
      aiClose: "# @AI:END",
      aiBody: "def run_task():\n    # 说明该函数作用\n    pass",
      tipZh: "Python 无原生块注释语法，多行普通注释建议每行前加 #；三引号用于模块/类/函数 Docstring。",
      tipEn: "Use # on each line for block comments; triple quotes are docstrings for modules, classes, and functions.",
    },
    {
      id: "shell",
      icon: "🐚",
      nameZh: "Shell / Bash / Zsh",
      nameEn: "Shell / Bash / Zsh",
      group: "script_data",
      exts: [".sh", ".bash", ".zsh"],
      line: "# 单行注释",
      block: ": <<'EOF'\n多行注释块\nEOF",
      doc: "#!/usr/bin/env bash (首行 Shebang)",
      aiOpen: "# @AI:CONTEXT",
      aiClose: "# @AI:END",
      aiBody: "# 部署脚本说明与前置环境变量",
      tipZh: "每行用 # 最稳妥；按住 Option/Alt 悬停命令或开启顶栏「💡 函数释义」可查看 Shell 命令说明。",
      tipEn: "Prefer leading # per line; hold Option/Alt over commands or toggle Hover Tips for built-in explanations.",
    },
    {
      id: "html",
      icon: "🌐",
      nameZh: "HTML",
      nameEn: "HTML",
      group: "web_doc",
      exts: [".html", ".htm"],
      line: "",
      block: "<!-- 单行或多行 HTML 注释 -->",
      doc: "",
      aiOpen: "<!-- @AI:EDIT -->",
      aiClose: "<!-- @AI:END -->",
      aiBody: "<section>页面区块</section>",
      tipZh: "HTML 没有单行注释符号，所有注释及 @AI:* 标签均用 <!-- ... --> 包裹。",
      tipEn: "HTML only supports <!-- ... --> block comments, including for @AI:* tags.",
    },
    {
      id: "css",
      icon: "🎨",
      nameZh: "CSS / SCSS / Less",
      nameEn: "CSS / SCSS / Less",
      group: "web_doc",
      exts: [".css", ".scss", ".less"],
      line: "// 仅 .scss / .less 支持",
      block: "/* 标准 CSS 通用注释 */",
      doc: "",
      aiOpen: "/* @AI:LOCK */",
      aiClose: "/* @AI:END */",
      aiBody: ".card { border-radius: 8px; }",
      tipZh: "纯 .css 文件只能用 /* ... */（不能用 //）；.scss 和 .less 额外支持 // 单行注释。",
      tipEn: "Plain .css only supports /* ... */; .scss and .less also allow // line comments.",
    },
    {
      id: "markdown",
      icon: "📝",
      nameZh: "Markdown / MDX",
      nameEn: "Markdown / MDX",
      group: "web_doc",
      exts: [".md", ".markdown", ".mdx", ".mdc"],
      line: "",
      block: "<!-- 隐藏注释，渲染不可见 -->",
      doc: "{/* .mdx 专用注释 */}",
      aiOpen: "<!-- @AI:CONTEXT -->",
      aiClose: "<!-- @AI:END -->",
      aiBody: "背景与架构约束说明",
      tipZh: "Markdown 使用 HTML 注释 <!-- ... --> 书写隐藏备注和 @AI:* 语义块；.mdx 亦可用 {/* ... */}。",
      tipEn: "Markdown uses HTML comments <!-- ... --> for hidden notes and @AI:* blocks; .mdx also supports {/* ... */}.",
    },
    {
      id: "txt",
      icon: "📄",
      nameZh: "Plain Text (.txt)",
      nameEn: "Plain Text (.txt)",
      group: "web_doc",
      exts: [".txt"],
      line: "# 约定单行注释",
      block: "",
      doc: "==== 章节横幅 ====",
      aiOpen: "# @AI:CONSTRAINT",
      aiClose: "# @AI:END",
      aiBody: "# 架构规则或不可违背的约束",
      tipZh: "VibeDoc 约定 .txt 使用 # @AI:* 标记语义块，并用 ==== / ---- 识别顶部横幅标题。",
      tipEn: "VibeDoc recognizes # @AI:* tags and ==== / ---- banner headings in .txt documents.",
    },
    {
      id: "yaml",
      icon: "⚙️",
      nameZh: "YAML",
      nameEn: "YAML",
      group: "web_doc",
      exts: [".yaml", ".yml"],
      line: "# 单行注释",
      block: "",
      doc: "",
      aiOpen: "# @AI:CONTEXT",
      aiClose: "# @AI:END",
      aiBody: "service: vibedoc",
      tipZh: "YAML 仅支持 # 单行注释（# 后通常留一个空格），没有多行块注释语法。",
      tipEn: "YAML only supports # line comments (no block comment syntax).",
    },
    {
      id: "toml",
      icon: "⚙️",
      nameZh: "TOML",
      nameEn: "TOML",
      group: "web_doc",
      exts: [".toml"],
      line: "# 单行注释",
      block: "",
      doc: "",
      aiOpen: "# @AI:CONTEXT",
      aiClose: "# @AI:END",
      aiBody: '[project]\nname = "demo"',
      tipZh: "TOML 仅支持 # 单行注释，常用于 pyproject.toml 与 Cargo.toml。",
      tipEn: "TOML supports # line comments only (used in pyproject.toml and Cargo.toml).",
    },
    {
      id: "json",
      icon: "⚙️",
      nameZh: "JSON / JSONC",
      nameEn: "JSON / JSONC",
      group: "web_doc",
      exts: [".json"],
      line: "// 仅 JSONC (如 tsconfig.json)",
      block: "/* 仅 JSONC 支持 */",
      doc: '"_comment": "标准 JSON 替代法"',
      aiOpen: "// @AI:CONTEXT",
      aiClose: "// @AI:END",
      aiBody: '{\n  "name": "example"\n}',
      tipZh: "严格标准 JSON 不允许注释（否则 JSON.parse 会报错）；tsconfig 等 JSONC 文件允许 // 和 /* */。",
      tipEn: "Strict JSON forbids comments (use JSONC tools like tsconfig.json for //, or add a _comment key).",
    },
    {
      id: "go",
      icon: "🐹",
      nameZh: "Go",
      nameEn: "Go",
      group: "code",
      exts: [".go"],
      line: "// 单行注释",
      block: "/* 多行注释 */",
      doc: "// FuncName 紧贴声明上方作为 Godoc",
      aiOpen: "// @AI:LOCK",
      aiClose: "// @AI:END",
      aiBody: "func Serve() error { return nil }",
      tipZh: "Go 社区推荐紧贴函数上方用 // 写 Godoc 注释。",
      tipEn: "Go idiom prefers // comments directly above declarations for Godoc.",
    },
    {
      id: "rust",
      icon: "🦀",
      nameZh: "Rust",
      nameEn: "Rust",
      group: "code",
      exts: [".rs"],
      line: "// 单行注释",
      block: "/* 可嵌套的多行注释 */",
      doc: "/// 项文档注释 · //! 模块级文档",
      aiOpen: "// @AI:LOCK",
      aiClose: "// @AI:END",
      aiBody: "pub fn parse() -> bool { true }",
      tipZh: "Rust 的 /* ... */ 块注释支持嵌套；/// 生成 Rustdoc。",
      tipEn: "Rust /* ... */ comments can be nested; /// and //! generate Rustdoc.",
    },
    {
      id: "c",
      icon: "⚙️",
      nameZh: "C",
      nameEn: "C",
      group: "code",
      exts: [".c", ".h"],
      line: "// C99+ 单行注释",
      block: "/* 多行块注释 */",
      doc: "/** Doxygen 文档注释 */",
      aiOpen: "// @AI:LOCK",
      aiClose: "// @AI:END",
      aiBody: "int compute(int x) { return x; }",
      tipZh: "严格 C89/ANSI C 仅支持 /* ... */；C99 及以后均支持 //。",
      tipEn: "ANSI C89 only permits /* ... */; C99+ supports //.",
    },
    {
      id: "cpp",
      icon: "⚙️",
      nameZh: "C++",
      nameEn: "C++",
      group: "code",
      exts: [".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"],
      line: "// 单行注释",
      block: "/* 多行块注释 */",
      doc: "/// 或 /** Doxygen 注释 */",
      aiOpen: "// @AI:EDIT",
      aiClose: "// @AI:END",
      aiBody: "void update() {}",
      tipZh: "单行 // 与块注释 /* */ 均通用，/* */ 不可嵌套。",
      tipEn: "Supports // and non-nested /* ... */ comments.",
    },
    {
      id: "java",
      icon: "☕",
      nameZh: "Java",
      nameEn: "Java",
      group: "code",
      exts: [".java"],
      line: "// 单行注释",
      block: "/* 多行块注释 */",
      doc: "/** Javadoc 文档注释 */",
      aiOpen: "// @AI:LOCK",
      aiClose: "// @AI:END",
      aiBody: "public void run() {}",
      tipZh: "类与公开方法推荐使用 /** ... */ Javadoc 注释。",
      tipEn: "Use /** ... */ for Javadoc on public classes and methods.",
    },
    {
      id: "cs",
      icon: "🔷",
      nameZh: "C#",
      nameEn: "C#",
      group: "code",
      exts: [".cs"],
      line: "// 单行注释",
      block: "/* 多行块注释 */",
      doc: "/// <summary>XML 文档注释</summary>",
      aiOpen: "// @AI:EDIT",
      aiClose: "// @AI:END",
      aiBody: "public void Execute() {}",
      tipZh: "三斜杠 /// 用于生成 .NET XML 文档注释。",
      tipEn: "Triple-slash /// writes .NET XML documentation comments.",
    },
    {
      id: "swift",
      icon: "🦅",
      nameZh: "Swift",
      nameEn: "Swift",
      group: "code",
      exts: [".swift"],
      line: "// 单行注释",
      block: "/* 支持嵌套的块注释 */",
      doc: "/// Markdown 文档注释 · // MARK: 分组",
      aiOpen: "// @AI:EDIT",
      aiClose: "// @AI:END",
      aiBody: "func load() {}",
      tipZh: "Swift 块注释 /* ... */ 支持嵌套，/// 支持 Markdown 文档。",
      tipEn: "Swift allows nested /* ... */ comments and Markdown in /// doc comments.",
    },
    {
      id: "kotlin",
      icon: "🟣",
      nameZh: "Kotlin",
      nameEn: "Kotlin",
      group: "code",
      exts: [".kt", ".kts"],
      line: "// 单行注释",
      block: "/* 支持嵌套的块注释 */",
      doc: "/** KDoc 文档注释 */",
      aiOpen: "// @AI:EDIT",
      aiClose: "// @AI:END",
      aiBody: "fun handle() {}",
      tipZh: "Kotlin 块注释支持嵌套，公开 API 使用 /** ... */ KDoc。",
      tipEn: "Kotlin supports nested /* ... */ comments and /** ... */ KDoc.",
    },
    {
      id: "r",
      icon: "📊",
      nameZh: "R",
      nameEn: "R",
      group: "script_data",
      exts: [".r"],
      line: "# 单行注释",
      block: "",
      doc: "#' Roxygen2 包文档注释",
      aiOpen: "# @AI:EDIT",
      aiClose: "# @AI:END",
      aiBody: "fit_model <- function(df) { df }",
      tipZh: "R 无原生多行注释符号，连续多行加 #；写 R 包时用 #' 编写 Roxygen2 文档。",
      tipEn: "R uses # per line; use #' for Roxygen2 package documentation.",
    },
    {
      id: "sql",
      icon: "🗄️",
      nameZh: "SQL",
      nameEn: "SQL",
      group: "script_data",
      exts: [".sql"],
      line: "-- 单行注释（-- 后建议加空格）",
      block: "/* 多行块注释 */",
      doc: "",
      aiOpen: "-- @AI:CONSTRAINT",
      aiClose: "-- @AI:END",
      aiBody: "SELECT * FROM users;",
      tipZh: "MySQL 要求 -- 后必须跟一个空格；跨数据库最通用的多行写法是 /* ... */。",
      tipEn: "Include a space after -- (required by MySQL); /* ... */ works across SQL dialects.",
    },
    {
      id: "julia",
      icon: "🔬",
      nameZh: "Julia",
      nameEn: "Julia",
      group: "script_data",
      exts: [".jl"],
      line: "# 单行注释",
      block: "#= 可嵌套的多行注释 =#",
      doc: '"""函数上方文档字符串"""',
      aiOpen: "# @AI:EDIT",
      aiClose: "# @AI:END",
      aiBody: "function solve(x)\n    return x\nend",
      tipZh: "Julia 用 #= ... =# 表示可嵌套块注释，函数上方三引号自动绑定为文档。",
      tipEn: "Julia supports nested #= ... =# block comments and triple-quoted docstrings.",
    },
    {
      id: "lua",
      icon: "🌙",
      nameZh: "Lua",
      nameEn: "Lua",
      group: "script_data",
      exts: [".lua"],
      line: "-- 单行注释",
      block: "--[[\n多行块注释\n]]",
      doc: "--- EmmyLua / LuaLS 类型注释",
      aiOpen: "-- @AI:EDIT",
      aiClose: "-- @AI:END",
      aiBody: "local function init()\nend",
      tipZh: "若块注释内部含 ]]，可用 --[=[ ... ]=] 避免提前闭合。",
      tipEn: "Use --[=[ ... ]=] if the commented block itself contains ]].",
    },
    {
      id: "ruby",
      icon: "💎",
      nameZh: "Ruby",
      nameEn: "Ruby",
      group: "script_data",
      exts: [".rb"],
      line: "# 单行注释",
      block: "=begin\n多行注释（须顶格写）\n=end",
      doc: "# YARD / RDoc 注释",
      aiOpen: "# @AI:EDIT",
      aiClose: "# @AI:END",
      aiBody: "def process\nend",
      tipZh: "=begin 与 =end 必须位于行首无缩进；日常更推荐每行前加 #。",
      tipEn: "=begin and =end must start at column 0; leading # per line is more idiomatic.",
    },
  ];

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function esc(str) {
    return window.VibeRendererRegistry && window.VibeRendererRegistry.escapeHtml
      ? window.VibeRendererRegistry.escapeHtml(str)
      : String(str || "")
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
  }

  function getHostState() {
    return window.VibeDocHost ? window.VibeDocHost.getState() : {};
  }

  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_e) {
        // Fallback below
      }
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (_e) {
      return false;
    }
  }

  function showToast(msg) {
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toast = msg;
    const slot = document.getElementById("guide-toast-slot");
    if (slot) slot.innerHTML = `<div class="guide-toast">${esc(msg)}</div>`;
    state.toastTimer = setTimeout(() => {
      state.toast = "";
      const s = document.getElementById("guide-toast-slot");
      if (s) s.innerHTML = "";
    }, 2200);
  }

  function findLanguageForFile(filepath) {
    const fn = String(filepath || "").trim().toLowerCase();
    const dot = fn.lastIndexOf(".");
    if (dot === -1) return null;
    const ext = fn.slice(dot);
    return LANGUAGE_COMMENTS.find((l) => l.exts.includes(ext)) || null;
  }

  function getWorkspaceLanguageIds(profile) {
    const counts = (profile && profile.ext_counts) || {};
    const exts = Object.keys(counts).map((e) => e.toLowerCase());
    const ids = new Set();
    LANGUAGE_COMMENTS.forEach((lang) => {
      if (lang.exts.some((ext) => exts.includes(ext))) {
        ids.add(lang.id);
      }
    });
    return ids;
  }

  function pickFilesMatching(files, predicates, limit) {
    const out = [];
    for (const pred of predicates) {
      for (const f of files) {
        if (out.includes(f)) continue;
        if (pred(f, f.toLowerCase())) {
          out.push(f);
          if (out.length >= limit) return out;
        }
      }
    }
    return out;
  }

  function getPackageReadingHints(projType, extCounts) {
    const hasCjs = Boolean(extCounts && (extCounts[".cjs"] || extCounts[".mjs"]));
    if (projType === "ai_skill_single" || projType === "ai_skills_collection") {
      return {
        focusZh: "这是一个 AI Skill 包库：先读 SKILL.md 顶部的名称/触发说明与操作流程，再点进 scripts/ 脚本与 references/ 参考资料。",
        focusEn: "This is an AI Skill package: read SKILL.md frontmatter and workflow first, then inspect scripts/ and references/.",
        tip3Zh: "在渲染器中可直接点击文档内的相对链接跳转到配套脚本；打开流程图目录可看清脚本调用链。",
        tip3En: "Click relative links inside SKILL.md to jump straight to helper scripts, and use Flowchart view to inspect call edges.",
      };
    }
    if (projType === "js_node_project" || projType === "ts_project") {
      return {
        focusZh: hasCjs
          ? "这是一个 JS / Node 包库（包含 .cjs / .mjs 模块）：先看 package.json 的 main / exports / scripts 入口，再顺着 require() 与 module.exports 或 import/export 梳理核心模块。"
          : "这是一个 JS / TS 包库：先看 package.json 与 tsconfig.json 确认入口与依赖，再按 src/ 或核心入口文件阅读导出接口。",
        focusEn: hasCjs
          ? "This is a JS/Node package (with .cjs/.mjs modules): check package.json main/exports/scripts first, then trace require()/module.exports or ESM imports."
          : "This is a JS/TS package: inspect package.json and tsconfig.json first, then follow exported entry modules.",
        tip3Zh: "切到「🗺️ 流程图目录」可查看函数/模块依赖调用关系；若某 .cjs 文件较长，可点击任意代码块聚焦阅读或记入待定事项。",
        tip3En: "Switch to Flowchart view to inspect function calls; click any code block to focus-read or log improvements in Backlog.",
      };
    }
    if (projType === "python_project") {
      return {
        focusZh: "这是一个 Python 包库：先看 README 与 pyproject.toml / requirements.txt 了解依赖，再查看入口脚本或核心模块的顶层类/函数分块。",
        focusEn: "This is a Python package: start with README and pyproject.toml/requirements.txt, then scan top-level classes and functions.",
        tip3Zh: "VibeDoc 会自动把 Python 文件按依赖导入、类与函数分块折叠，切到「🗺️ 流程图目录」即可一眼看清调用关系。",
        tip3En: "VibeDoc automatically groups imports, classes, and functions into interactive cards and a call flowchart.",
      };
    }
    if (projType === "vibedoc_workspace") {
      return {
        focusZh: "当前是 VibeDoc 默认示例项目：可先读 README.md 了解核心理念，再点开 examples/ 体验多语言分块渲染与 @AI:* 标签效果。",
        focusEn: "You are viewing the default VibeDoc workspace: read README.md first, then explore examples/ for multi-language blocks and @AI:* tags.",
        tip3Zh: "点击顶部「📂 选择目录」或粘贴路径即可随时切换去阅读本机任意其他包库文件夹。",
        tip3En: "Use Browse or paste any local folder path in the left sidebar to inspect another package or repo.",
      };
    }
    return {
      focusZh: "推荐按「总览文档 → 配置文件 → 核心入口源码」的顺序自顶向下阅读本文件夹，边读边在侧栏记录后续计划。",
      focusEn: "Read this folder top-down: overview docs → package config → core entry files, noting ideas in the side Backlog as you go.",
      tip3Zh: "点击左侧任意文件后，可随时在「📦 架构渲染器 / 🗺️ 流程图目录 / 📝 纯文本无损」之间无损切换。",
      tip3En: "Open any file from the tree and switch losslessly between Renderer, Flowchart, and Raw Text views.",
    };
  }

  function renderFileJumpPills(fileList) {
    if (!fileList || !fileList.length) return "";
    return `<div class="guide-jump-row">${fileList
      .map(
        (fp) =>
          `<button type="button" class="guide-file-pill" data-open-file="${esc(fp)}" title="${esc(fp)}">📄 ${esc(fp)}</button>`
      )
      .join("")}</div>`;
  }

  // ---------------------------------------------------------------------------
  // Tab 1: 简单说明 + 当前使用包库的简单教程
  // ---------------------------------------------------------------------------
  function renderOverviewTab() {
    const host = getHostState();
    const profile = host.workspaceProfile || null;
    const files = Array.isArray(host.workspaceFiles) ? host.workspaceFiles : [];
    const currentFile = host.currentFile || "";
    const curLang = findLanguageForFile(currentFile);

    const wsName = (profile && profile.name) || txt("当前文件夹", "Current Folder");
    const typeBadge = profile
      ? isEn()
        ? profile.badge_en || profile.type_label_en
        : profile.badge_zh || profile.type_label_zh
      : txt("📁 本地文件夹", "📁 Local Folder");
    const extCounts = (profile && profile.ext_counts) || {};
    const topExts = Object.entries(extCounts)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8);

    const hints = getPackageReadingHints(profile && profile.project_type, extCounts);

    // 动态发现当前文件夹里的真实入口文件，方便读者一步步点开
    const docEntries = pickFilesMatching(
      files,
      [
        (f, low) => low === "skill.md",
        (f, low) => low === "readme.md",
        (f, low) => low.endsWith("/skill.md"),
        (f, low) => low.endsWith("/readme.md"),
        (f, low) => low.startsWith("docs/") && low.endsWith(".md"),
      ],
      3
    );

    const configEntries = pickFilesMatching(
      files,
      [
        (f, low) =>
          [
            "package.json",
            "pyproject.toml",
            "requirements.txt",
            "cargo.toml",
            "go.mod",
            "tsconfig.json",
            "plugin.json",
            "pom.xml",
            "package.swift",
          ].includes(low),
        (f, low) => low.endsWith("/package.json") || low.endsWith("plugin.json"),
      ],
      3
    );

    const codeEntries = pickFilesMatching(
      files,
      [
        (f, low) =>
          /^(index|main|app|cli|server|init)\.(cjs|mjs|js|ts|tsx|py|go|rs|sh)$/.test(low),
        (f, low) =>
          /^(src|core|lib|scripts|examples)\/[^/]+\.(cjs|mjs|js|ts|tsx|py|go|rs|sh)$/.test(low),
        (f, low) => /\.(cjs|mjs|js|ts|tsx|py|go|rs|sh|java|cpp|c|rb|lua|sql|r)$/.test(low),
      ],
      3
    );

    const extChipsHtml = topExts.length
      ? `<div class="guide-ext-row">${topExts
          .map(([ext, cnt]) => {
            const matched = LANGUAGE_COMMENTS.find((l) => l.exts.includes(ext.toLowerCase()));
            const langIdAttr = matched ? `data-jump-lang="${esc(matched.id)}"` : "";
            const titleTip = matched
              ? txt(`点击查看 ${ext} 注释写法`, `Click to view ${ext} comment syntax`)
              : ext;
            return `<button type="button" class="guide-ext-chip" ${langIdAttr} title="${esc(titleTip)}"><code>${esc(ext)}</code> <span>${cnt}</span></button>`;
          })
          .join("")}</div>`
      : "";

    const curFileHintHtml = currentFile
      ? `
        <div class="guide-cur-file-bar">
          <span>${txt("正在阅读：", "Reading: ")}<code>${esc(currentFile)}</code></span>
          ${
            curLang
              ? `<button type="button" class="btn-link-xs" data-jump-lang="${esc(curLang.id)}">${txt("查看本语言注释 →", "Comment syntax →")}</button>`
              : ""
          }
        </div>
      `
      : "";

    const ico = (name, size) => (window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13 }) : "");

    return `
      <section class="guide-section">
        <div class="guide-section-title">${ico("sparkles", 13)} ${txt("VibeDoc 简介", "What is VibeDoc")}</div>
        <p class="guide-lead">
          ${txt(
            "沿函数调用阅读源码，用 @AI:* 标注可修改的范围，在写回前审查候选改动。",
            "Follow function calls, mark editable regions with @AI:* tags, and review proposed changes before applying them."
          )}
        </p>
        <div class="guide-mode-grid">
          <button type="button" class="guide-mode-card" data-switch-mode="blocks">
            <strong>${ico("blocks", 13)} ${txt("架构渲染", "Blocks")}</strong>
            <span>${txt("自动分块高亮，点击区块原位或弹窗修改", "Auto-chunked cards; click any block to edit")}</span>
          </button>
          <button type="button" class="guide-mode-card" data-switch-mode="flowchart">
            <strong>${ico("flowchart", 13)} ${txt("流程图", "Flowchart")}</strong>
            <span>${txt("一览章节、函数结构与调用依赖关系", "Visual map of sections, functions & calls")}</span>
          </button>
          <button type="button" class="guide-mode-card" data-switch-mode="raw">
            <strong>${ico("source", 13)} ${txt("源码", "Source")}</strong>
            <span>${txt("直接编辑完整原始文本，不丢失任何字符", "Edit exact raw source with zero loss")}</span>
          </button>
          <button type="button" class="guide-mode-card" data-switch-mode="review">
            <strong>${ico("shield-check", 13)} ${txt("变更审查", "Review")}</strong>
            <span>${txt("筛选审查队列，查看调用图、并排差异和 QC 预览", "Filter proposals and inspect calls, side-by-side diffs and QC previews")}</span>
          </button>
          <button type="button" class="guide-mode-card" data-switch-mode="lab">
            <strong>${ico("flask", 13)} ${txt("协作 Lab", "Collab Lab")}</strong>
            <span>${txt("编译受控上下文、门禁校验与 AI 改盘盯防", "Compile scoped prompts & guard locked blocks")}</span>
          </button>
          <button type="button" class="guide-mode-card" data-switch-mode="project">
            <strong>${ico("layers", 13)} ${txt("项目架构", "Project Map")}</strong>
            <span>${txt("追踪依赖路径，查看提案和 Git 改动涉及的函数与调用", "Trace dependencies and inspect function changes in proposals and Git diffs")}</span>
          </button>
        </div>
      </section>

      <section class="guide-section">
        <div class="guide-section-title">${ico("git-branch", 13)} Git</div>
        <p class="guide-lead">${txt(
          "在侧栏点 Git。分支图可沿父提交对比架构，逐行追溯可查 HEAD 中的作者。打开改动对比，选「文档与表格」核对章节或单元格。",
          "Choose Git in the sidebar. Compare a commit to a parent, inspect authors in Blame, or open Git diff → Docs & tables to review sections and cells."
        )}</p>
        <p class="guide-lead">${txt(
          "在 AI 修改记录中核对提案与磁盘、HEAD 的差异。版本控制只操作已保存文件，提交会包含整个暂存区，拉取仅允许快进。",
          "AI changes compares proposals with saved files and HEAD. Source control uses saved files, commits the whole index and only pulls by fast-forward."
        )}</p>
      </section>

      <section class="guide-section">
        <div class="guide-section-title">${ico("compass", 13)} ${txt("内容导航与表格", "Contents and tables")}</div>
        <p class="guide-lead">${txt(
          "在「架构渲染」点内容导航，按标题或起始行号（如 L12）搜索。点标题读正文，点行号看源码。勾选任务后按 ⌘S / Ctrl+S 保存。",
          "In Blocks, open Contents and search by title or starting line (e.g. L12). Select a title to read or a line number for source. Save task changes with ⌘S / Ctrl+S."
        )}</p>
        <p class="guide-lead">${txt(
          "打开 CSV、TSV 或在 Markdown 中点「探索表格」，选「条形图」比较数值。点击条形回到对应行。筛选和排序只改变视图。",
          "Open CSV or TSV files, or choose Explore table in Markdown. In Bar chart, select a bar to return to its row. Filters and sorting affect only the view."
        )}</p>
      </section>

      <section class="guide-section">
        <div class="guide-section-title">${ico("book-open", 13)} ${txt("阅读当前项目导览", "Quick Guide for This Folder")}</div>
        <div class="guide-repo-card">
          <div class="guide-repo-head">
            <span class="guide-repo-name">${ico("folder", 13)} ${esc(wsName)}</span>
            <span class="guide-repo-badge">${esc(typeBadge)}</span>
          </div>
          <div class="guide-repo-focus">${esc(hints.focusZh && isEn() ? hints.focusEn : hints.focusZh)}</div>
          ${extChipsHtml}
          ${curFileHintHtml}
        </div>

        <ol class="guide-steps">
          <li>
            <div class="guide-step-head"><strong>${txt("先看入口说明，建立全局印象", "Start with overview docs")}</strong></div>
            <div class="guide-step-desc">
              ${txt("优先打开 README / SKILL.md 了解这个包库解决什么问题、包含哪些模块。", "Open README or SKILL.md first to grasp purpose and structure.")}
            </div>
            ${renderFileJumpPills(docEntries)}
          </li>
          <li>
            <div class="guide-step-head"><strong>${txt("查看包配置与依赖清单", "Inspect package manifest & config")}</strong></div>
            <div class="guide-step-desc">
              ${txt("核对入口文件、依赖库、脚本命令（如 package.json / pyproject.toml / tsconfig）。", "Check entrypoints, dependencies, and scripts in manifest files.")}
            </div>
            ${
              configEntries.length
                ? renderFileJumpPills(configEntries)
                : `<div class="guide-step-note">${txt("当前目录树未检测到常见顶层配置文件，可直接看下方核心源码。", "No top-level manifest detected; continue to core files below.")}</div>`
            }
          </li>
          <li>
            <div class="guide-step-head"><strong>${txt("按区块与流程图精读核心代码", "Trace core modules via Blocks & Flowchart")}</strong></div>
            <div class="guide-step-desc">${esc(isEn() ? hints.tip3En : hints.tip3Zh)}</div>
            ${renderFileJumpPills(codeEntries)}
          </li>
          <li>
            <div class="guide-step-head"><strong>${txt("边读边记待定事项，随时标注注释", "Log ideas in Backlog & annotate")}</strong></div>
            <div class="guide-step-desc">
              ${txt(
                "发现需要优化的地方（例如 .cjs 可读性、新增工具），直接记进侧栏「待定」；需要写注释或 @AI:* 标签时切到上方「注释」速查直接复制。",
                "Capture planned features or apps in the side Backlog panel, and grab exact comment / @AI:* syntax from the Comments tab."
              )}
            </div>
          </li>
        </ol>
      </section>

      <section class="guide-section">
        <div class="guide-section-title">${ico("keyboard", 13)} ${txt("常用快捷键", "Keyboard Shortcuts")}</div>
        <div class="guide-shortcut-list">
          <div><kbd>⌘/Ctrl</kbd> + <kbd>B</kbd> <span>${txt("展开 / 收起左侧目录栏（也可拖拽边线调宽）", "Toggle left sidebar (drag edge to resize)")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>\\</kbd> <span>${txt("展开 / 收起右侧功能面板（支持停靠 / 浮窗）", "Toggle right inspector (docked / floating)")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>⇧</kbd> + <kbd>F</kbd> <span>${txt("专注阅读模式（一键隐藏 / 恢复双侧栏）", "Focus mode (hide / restore both sidebars)")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>1–3</kbd> <span>${txt("架构渲染 / 流程图 / 源码", "Blocks / Flowchart / Source")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>4</kbd> <span>${txt("变更审查", "Review")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>5</kbd> <span>${txt("协作 Lab", "Collab Lab")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>6</kbd> <span>${txt("项目架构", "Project Map")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>S</kbd> <span>${txt("保存当前修改", "Save changes")}</span></div>
          <div><kbd>⌘/Ctrl</kbd> + <kbd>Enter</kbd> <span>${txt("保存当前编辑区块 / 提交待定备注", "Save active block / submit note")}</span></div>
          <div><kbd>Option / Alt</kbd> + ${txt("悬停", "Hover")} <span>${txt("在 Shell 脚本中临时查看命令释义", "Peek Shell command docs")}</span></div>
        </div>
      </section>

      <section class="guide-section">
        <details class="ts-group">
          <summary>${ico("plug", 13)} ${txt("开放扩展接口 (Developer APIs)", "Extension APIs")}</summary>
          <div style="font-size:11.5px;color:var(--text-secondary);display:flex;flex-direction:column;gap:4px;padding-top:6px;">
            <div>• <code>VibeThemeRegistry.register()</code></div>
            <div>• <code>VibeI18n.extend()</code></div>
            <div>• <code>VibeRendererRegistry.registerFormat()</code></div>
            <div>• <code>VibeRendererRegistry.registerTagCard()</code></div>
            <div>• <code>VibeRendererRegistry.registerFlowchart()</code></div>
          </div>
        </details>
      </section>
    `;
  }

  // ---------------------------------------------------------------------------
  // Tab 2: 不同语言的注释方法速查表
  // ---------------------------------------------------------------------------
  function buildCopySnippet(lang) {
    return `${lang.aiOpen}\n${lang.aiBody}\n${lang.aiClose}`;
  }

  function renderLanguageCard(lang, opts) {
    opts = opts || {};
    const isCurrent = Boolean(opts.isCurrent);
    const inWorkspace = Boolean(opts.inWorkspace);
    const name = isEn() ? lang.nameEn : lang.nameZh;
    const tip = isEn() ? lang.tipEn : lang.tipZh;
    const noLine = txt("无（仅块注释）", "None (block only)");
    const noBlock = txt("无原生语法（每行加单行符）", "None (repeat line prefix)");

    const ico = (name, size) => (window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 12 }) : "");
    return `
      <article class="guide-lang-card ${isCurrent ? "guide-lang-current" : ""}" data-lang-id="${esc(lang.id)}">
        <div class="guide-lang-head">
          <div class="guide-lang-title">
            <span class="guide-lang-ico">${ico("file-code", 13)}</span>
            <strong>${esc(name)}</strong>
            ${isCurrent ? `<span class="guide-pill-accent">${txt("当前文件", "Active")}</span>` : ""}
            ${!isCurrent && inWorkspace ? `<span class="guide-pill-soft">${txt("本库用到", "In Repo")}</span>` : ""}
          </div>
          <button type="button" class="btn btn-xs guide-copy-lang" data-copy-lang="${esc(lang.id)}" title="${txt("复制该语言的 @AI:* 区块注释模板", "Copy @AI:* comment template")}">${ico("copy", 12)} ${txt("复制模板", "Copy")}</button>
        </div>

        <div class="guide-lang-exts">
          ${lang.exts.map((e) => `<span class="guide-ext-tag">${esc(e)}</span>`).join("")}
        </div>

        <div class="guide-syntax-grid">
          <div class="guide-syntax-row">
            <span class="guide-syntax-label">${txt("单行注释", "Line")}</span>
            ${lang.line ? `<code class="guide-code-chip">${esc(lang.line)}</code>` : `<span class="guide-muted-val">${noLine}</span>`}
          </div>
          <div class="guide-syntax-row">
            <span class="guide-syntax-label">${txt("多行 / 块", "Block")}</span>
            ${lang.block ? `<code class="guide-code-chip guide-code-pre">${esc(lang.block)}</code>` : `<span class="guide-muted-val">${noBlock}</span>`}
          </div>
          ${
            lang.doc
              ? `
            <div class="guide-syntax-row">
              <span class="guide-syntax-label">${txt("文档 / 特殊", "Doc")}</span>
              <code class="guide-code-chip">${esc(lang.doc)}</code>
            </div>
          `
              : ""
          }
        </div>

        <div class="guide-ai-example">
          <div class="guide-ai-example-label">${txt("VibeDoc @AI 标注写法：", "VibeDoc @AI block syntax:")}</div>
          <pre class="guide-code-block">${esc(buildCopySnippet(lang))}</pre>
        </div>

        ${tip ? `<div class="guide-lang-tip">${ico("info", 12)} <span>${esc(tip)}</span></div>` : ""}
      </article>
    `;
  }

  function renderCommentsListHtml() {
    const host = getHostState();
    const currentLang = findLanguageForFile(host.currentFile || "");
    const wsLangIds = getWorkspaceLanguageIds(host.workspaceProfile);
    const q = state.commentQuery.trim().toLowerCase();

    let list = LANGUAGE_COMMENTS.filter((lang) => {
      if (state.commentGroup === "workspace" && !wsLangIds.has(lang.id)) return false;
      if (["code", "web_doc", "script_data"].includes(state.commentGroup) && lang.group !== state.commentGroup) {
        return false;
      }
      if (q) {
        const hay = `${lang.id} ${lang.nameZh} ${lang.nameEn} ${lang.exts.join(" ")} ${lang.line} ${lang.block} ${lang.tipZh}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    // 当前打开文件语言置顶，其次是当前目录实际用到的语言
    list = list.slice().sort((a, b) => {
      const aCur = currentLang && a.id === currentLang.id ? 2 : wsLangIds.has(a.id) ? 1 : 0;
      const bCur = currentLang && b.id === currentLang.id ? 2 : wsLangIds.has(b.id) ? 1 : 0;
      return bCur - aCur;
    });

    if (!list.length) {
      return `<div class="backlog-empty">${txt("没有匹配的语言，试试清空搜索或切回「全部」", "No matching languages. Try clearing the filter.")}</div>`;
    }

    return list
      .map((lang) =>
        renderLanguageCard(lang, {
          isCurrent: Boolean(currentLang && lang.id === currentLang.id),
          inWorkspace: wsLangIds.has(lang.id),
        })
      )
      .join("");
  }

  function renderCommentsTab() {
    const host = getHostState();
    const wsLangIds = getWorkspaceLanguageIds(host.workspaceProfile);
    const wsCount = wsLangIds.size;

    const ico = (name, size) => (window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 12 }) : "");
    return `
      <div class="guide-comments-toolbar">
        <div class="search-input-wrap">
          <span class="search-input-ico">${ico("search", 12)}</span>
          <input
            id="guide-comment-search"
            type="text"
            class="backlog-search-input"
            value="${esc(state.commentQuery)}"
            placeholder="${txt("搜语言或后缀（如 cjs, py, html, sql, rust...）", "Search language or ext (cjs, py, html, sql...)")}"
            autocomplete="off"
          />
        </div>
        <div class="guide-chip-filters">
          ${
            wsCount > 0
              ? `<button type="button" class="guide-filter-chip ${state.commentGroup === "workspace" ? "active" : ""}" data-cgroup="workspace">${txt("本库用到", "In Repo")} (${wsCount})</button>`
              : ""
          }
          <button type="button" class="guide-filter-chip ${state.commentGroup === "all" ? "active" : ""}" data-cgroup="all">${txt("全部", "All")} (${LANGUAGE_COMMENTS.length})</button>
          <button type="button" class="guide-filter-chip ${state.commentGroup === "code" ? "active" : ""}" data-cgroup="code">${txt("代码", "Code")}</button>
          <button type="button" class="guide-filter-chip ${state.commentGroup === "web_doc" ? "active" : ""}" data-cgroup="web_doc">${txt("Web/文档", "Web/Docs")}</button>
          <button type="button" class="guide-filter-chip ${state.commentGroup === "script_data" ? "active" : ""}" data-cgroup="script_data">${txt("脚本/数据", "Script/Data")}</button>
        </div>
      </div>

      <div id="guide-comments-list" class="guide-comments-list">
        ${renderCommentsListHtml()}
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Tab 3: @AI:* 语义协议速查（自动按当前打开文件生成对应注释语法）
  // ---------------------------------------------------------------------------
  function formatTagLine(lang, tagText) {
    if (!lang) return `# ${tagText}`;
    if (!lang.line && lang.block) {
      if (lang.id === "html" || lang.id === "markdown") return `<!-- ${tagText} -->`;
      return `/* ${tagText} */`;
    }
    const prefix = lang.id === "css" ? "/*" : (lang.line || "#").split(" ")[0];
    if (prefix === "/*") return `/* ${tagText} */`;
    return `${prefix} ${tagText}`;
  }

  function renderProtocolTab() {
    const host = getHostState();
    const curLang = findLanguageForFile(host.currentFile || "") || LANGUAGE_COMMENTS[0];
    const sampleSnippet = [
      formatTagLine(curLang, "@AI:CONTEXT"),
      formatTagLine(curLang, txt("模块背景说明：说明此文件职责与输入输出", "Module context: explain purpose and I/O")),
      formatTagLine(curLang, "@AI:END"),
      "",
      formatTagLine(curLang, "@AI:CONSTRAINT"),
      formatTagLine(curLang, "FORBID_IMPORT: requests"),
      formatTagLine(curLang, "@AI:END"),
      "",
      formatTagLine(curLang, "@AI:LOCK"),
      formatTagLine(curLang, txt("核心稳定实现（保护区，AI 不可改动）", "Protected implementation (AI must not modify)")),
      formatTagLine(curLang, "@AI:END"),
      "",
      formatTagLine(curLang, "@AI:EDIT"),
      formatTagLine(curLang, txt("优先修改目标区域", "Priority target area for AI edits")),
      formatTagLine(curLang, "@AI:END"),
    ].join("\n");

    const tags = [
      {
        tag: "@AI:LOCK",
        cls: "tag-lock",
        title: txt("保护区域（不可修改）", "Protected (Do not modify)"),
        desc: txt("自动折叠实现细节，只展示签名与作用注释；弹窗/行内均需人工临时解锁才能改。", "Folds body to signature + summary; requires explicit manual unlock to edit."),
      },
      {
        tag: "@AI:EDIT",
        cls: "tag-edit",
        title: txt("修改目标（优先检查与编辑）", "Edit Target (Priority)"),
        desc: txt("焦点高亮展开，方便人和 AI 聚焦当前任务范围。", "Highlighted and expanded to focus human and AI edits."),
      },
      {
        tag: "@AI:CONSTRAINT",
        cls: "tag-constraint",
        title: txt("硬红线约束（必须遵守）", "Hard Constraint (Must obey)"),
        desc: txt("支持 FORBID / FORBID_IMPORT 等规则，可在「🧪 协作 Lab」中自动门禁检查。", "Supports FORBID / FORBID_IMPORT rules checked automatically in Collab Lab."),
      },
      {
        tag: "@AI:CONTEXT",
        cls: "tag-context",
        title: txt("背景说明（按需阅读）", "Background Context"),
        desc: txt("展示模块架构背景与设计意图卡片。", "Renders a clean context banner explaining design intent."),
      },
      {
        tag: "@AI:SKIP",
        cls: "tag-skip",
        title: txt("无关注释（可忽略）", "Skip / Scratch Note"),
        desc: txt("视觉弱化收起，原文保留；硬编译上下文给 AI 时可自动裁剪省 Token。", "Dimmed & collapsed; can be stripped when compiling AI context to save tokens."),
      },
    ];

    const ico = (name, size) => (window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 12 }) : "");
    const tagIconName = { "tag-lock": "lock", "tag-edit": "edit", "tag-constraint": "shield", "tag-context": "book-open", "tag-skip": "skip" };
    const protoSt =
      window.VibeProtocolImport && window.VibeProtocolImport.getStatus
        ? window.VibeProtocolImport.getStatus()
        : null;
    const protoInstalled = Boolean(protoSt && protoSt.initialized);
    const protoSummary = protoInstalled
      ? txt(
          `当前目录已接入 ${protoSt.installed_count}/${protoSt.total_targets} 个 AI 工具规范文件（支持随时预览 Diff 更新）`,
          `${protoSt.installed_count}/${protoSt.total_targets} AI rule file(s) active in this folder`
        )
      : txt(
          "智能探测当前目录与本机已装 Agent（AGENTS.md / Claude / Gemini / Cursor / Windsurf / Copilot / Cline），以单一真相源 + 精简指针幂等写入",
          "Auto-detect active agents (AGENTS.md, Claude, Gemini, Cursor, Windsurf, Copilot, Cline) and import safely with Single Source + Pointers"
        );
    return `
      <div class="guide-proto-import-card">
        <div class="guide-proto-import-info">
          <div class="guide-proto-import-title">
            ${ico("shield-check", 13)}
            <span>${esc(
              protoInstalled
                ? txt("当前目录已接入 @AI 规范", "@AI:* Protocol Installed")
                : txt("新目录一键导入 @AI 规范", "Import @AI:* Rules to Folder")
            )}</span>
          </div>
          <div class="guide-proto-import-sub">${esc(protoSummary)}</div>
        </div>
        <button type="button" id="guide-open-proto-import" class="btn btn-xs btn-primary">
          ${ico("sparkles", 12)}
          <span>${esc(protoInstalled ? txt("管理 / 更新…", "Manage…") : txt("一键导入…", "Import…"))}</span>
        </button>
      </div>

      <section class="guide-section">
        <div class="guide-section-title">${ico("tag", 13)} ${txt("五大 @AI:* 语义标签 + @AI:END", "Core @AI:* Tags & @AI:END")}</div>
        <div class="guide-tag-list">
          ${tags
            .map(
              (t) => `
            <div class="guide-tag-card ${t.cls}">
              <div class="guide-tag-head">
                <span class="guide-tag-ico">${ico(tagIconName[t.cls] || "tag", 12)}</span>
                <code>${t.tag}</code>
                <span>${esc(t.title)}</span>
              </div>
              <div class="guide-tag-desc">${esc(t.desc)}</div>
            </div>
          `
            )
            .join("")}
        </div>
      </section>

      <section class="guide-section">
        <div class="guide-proto-head">
          <div class="guide-section-title" style="margin-bottom:0;">
            ${ico("file-code", 13)} ${txt("当前文件格式示例：", "Live syntax for: ")} ${esc(isEn() ? curLang.nameEn : curLang.nameZh)}
          </div>
          <button type="button" id="guide-copy-proto" class="btn btn-xs btn-primary">${ico("copy", 12)} ${txt("复制示例", "Copy")}</button>
        </div>
        <pre id="guide-proto-pre" class="guide-code-block">${esc(sampleSnippet)}</pre>
        <div class="guide-lang-tip">
          ${ico("info", 12)} <span>${txt("提示：点击任意代码块选择「弹窗编辑」，可直接通过下拉菜单一键包裹/切换 @AI:* 标签，系统会自动匹配该文件的注释符号。", "Tip: Click any block and choose Popup Edit to wrap or switch @AI:* tags automatically with the file's native comment syntax.")}</span>
        </div>
      </section>
    `;
  }

  // ---------------------------------------------------------------------------
  // 主面板渲染与事件绑定（统一托管于右侧检查器 VibeLayout）
  // ---------------------------------------------------------------------------
  function isVisibleInLayout() {
    if (window.VibeLayout) {
      const s = window.VibeLayout.getState();
      return Boolean(s.rightOpen && s.rightTab === "guide");
    }
    return state.open;
  }

  function applyDrawerDom() {
    if (window.VibeLayout) return;
    const drawer = document.getElementById("guide-drawer");
    const btn = document.getElementById("btn-toggle-guide");
    if (drawer) {
      drawer.classList.toggle("hidden", !state.open);
      drawer.classList.toggle("guide-dock-left", state.side === "left");
    }
    if (btn) {
      btn.classList.toggle("active", state.open);
    }
  }

  function render() {
    applyDrawerDom();
    if (!isVisibleInLayout()) return;
    const root = document.getElementById("guide-panel-root");
    if (!root) return;

    const bodyHtml =
      state.activeTab === "comments"
        ? renderCommentsTab()
        : state.activeTab === "protocol"
        ? renderProtocolTab()
        : renderOverviewTab();

    const ico = (name, size) => (window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 12 }) : "");
    root.innerHTML = `
      <div class="guide-header">
        <div class="guide-tabs" role="tablist">
          <button type="button" class="guide-tab ${state.activeTab === "overview" ? "active" : ""}" data-guide-tab="overview">${ico("compass", 12)} ${txt("当前库", "This Repo")}</button>
          <button type="button" class="guide-tab ${state.activeTab === "comments" ? "active" : ""}" data-guide-tab="comments">${ico("code", 12)} ${txt("注释速查", "Comments")}</button>
          <button type="button" class="guide-tab ${state.activeTab === "protocol" ? "active" : ""}" data-guide-tab="protocol">${ico("tag", 12)} ${txt("@AI 协议", "@AI Tags")}</button>
        </div>
      </div>

      <div id="guide-toast-slot" class="guide-toast-slot">${state.toast ? `<div class="guide-toast">${esc(state.toast)}</div>` : ""}</div>

      <div class="guide-body">${bodyHtml}</div>
    `;

    bindEvents(root);
  }

  function bindCommentCardEvents(container) {
    if (!container) return;
    container.querySelectorAll(".guide-copy-lang[data-copy-lang]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const langId = btn.getAttribute("data-copy-lang");
        const lang = LANGUAGE_COMMENTS.find((l) => l.id === langId);
        if (!lang) return;
        const ok = await copyText(buildCopySnippet(lang));
        showToast(
          ok
            ? txt(`已复制 ${lang.nameZh} 注释模板`, `Copied ${lang.nameEn} template`)
            : txt("复制失败", "Copy failed")
        );
      });
    });
  }

  function bindEvents(root) {
    root.querySelectorAll("[data-guide-side]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.side = btn.getAttribute("data-guide-side") === "left" ? "left" : "right";
        localStorage.setItem(STORAGE_SIDE, state.side);
        render();
      });
    });

    const closeBtn = root.querySelector("#guide-btn-close");
    if (closeBtn) closeBtn.addEventListener("click", () => setOpen(false));

    root.querySelectorAll("[data-guide-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.getAttribute("data-guide-tab");
        localStorage.setItem(STORAGE_TAB, state.activeTab);
        render();
      });
    });

    // 视图卡片点击跳转
    root.querySelectorAll("[data-switch-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-switch-mode");
        const tabBtn = document.querySelector(`.mode-tab[data-mode="${mode}"]`);
        if (tabBtn) tabBtn.click();
      });
    });

    // 推荐文件点击直接在主画布打开
    root.querySelectorAll("[data-open-file]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fp = btn.getAttribute("data-open-file");
        if (fp && window.VibeDocHost && window.VibeDocHost.openFile) {
          window.VibeDocHost.openFile(fp);
        }
      });
    });

    // 点击语言胶囊直接跳到「各语言注释法」并聚焦该语言
    root.querySelectorAll("[data-jump-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const langId = btn.getAttribute("data-jump-lang");
        state.activeTab = "comments";
        state.commentGroup = "all";
        state.commentQuery = "";
        localStorage.setItem(STORAGE_TAB, "comments");
        render();
        const card = document.querySelector(`#guide-comments-list .guide-lang-card[data-lang-id="${langId}"]`);
        if (card) {
          card.scrollIntoView({ behavior: "smooth", block: "center" });
          card.classList.add("guide-lang-flash");
          setTimeout(() => card.classList.remove("guide-lang-flash"), 1400);
        }
      });
    });

    // 注释表搜索与分组筛选（搜索时仅局部重绘列表，不丢失输入焦点）
    const searchInput = root.querySelector("#guide-comment-search");
    if (searchInput) {
      searchInput.addEventListener("input", () => {
        state.commentQuery = searchInput.value || "";
        const listEl = document.getElementById("guide-comments-list");
        if (listEl) {
          listEl.innerHTML = renderCommentsListHtml();
          bindCommentCardEvents(listEl);
        }
      });
    }

    root.querySelectorAll("[data-cgroup]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.commentGroup = btn.getAttribute("data-cgroup") || "all";
        render();
      });
    });

    bindCommentCardEvents(root.querySelector("#guide-comments-list"));

    // 复制协议完整示例
    const copyProtoBtn = root.querySelector("#guide-copy-proto");
    const protoPre = root.querySelector("#guide-proto-pre");
    if (copyProtoBtn && protoPre) {
      copyProtoBtn.addEventListener("click", async () => {
        const ok = await copyText(protoPre.textContent || "");
        showToast(ok ? txt("已复制 @AI:* 协议示例", "Copied @AI:* snippet") : txt("复制失败", "Copy failed"));
      });
    }

    const openProtoImportBtn = root.querySelector("#guide-open-proto-import");
    if (openProtoImportBtn) {
      openProtoImportBtn.addEventListener("click", () => {
        if (window.VibeProtocolImport && window.VibeProtocolImport.open) {
          window.VibeProtocolImport.open();
        }
      });
    }
  }

  function setOpen(nextOpen, tabOverride) {
    if (tabOverride && ["overview", "comments", "protocol"].includes(tabOverride)) {
      state.activeTab = tabOverride;
      localStorage.setItem(STORAGE_TAB, tabOverride);
    }
    const targetOpen = typeof nextOpen === "boolean" ? nextOpen : !isVisibleInLayout();
    state.open = targetOpen;
    if (window.VibeLayout) {
      if (targetOpen) {
        window.VibeLayout.openRightPanel("guide");
        render();
      } else {
        window.VibeLayout.closeRightPanel();
      }
      return;
    }
    render();
  }

  function init() {
    if (state.bound) return;
    state.bound = true;

    if (!window.VibeLayout) {
      const btn = document.getElementById("btn-toggle-guide");
      if (btn) {
        btn.addEventListener("click", () => setOpen(!state.open));
      }
    }

    window.addEventListener("vibedoc:workspace-changed", () => {
      if (isVisibleInLayout()) render();
    });

    window.addEventListener("vibedoc:document-loaded", () => {
      if (isVisibleInLayout()) render();
    });

    window.addEventListener("vibedoc:lang-changed", () => {
      if (isVisibleInLayout()) render();
    });

    window.addEventListener("vibedoc:protocol-status", () => {
      if (isVisibleInLayout() && state.activeTab === "protocol") render();
    });

    applyDrawerDom();
    if (isVisibleInLayout()) render();
  }

  return {
    init,
    setOpen,
    renderEmbedded: () => render(),
    toggle: () => setOpen(!isVisibleInLayout()),
    getLanguages: () => LANGUAGE_COMMENTS.slice(),
    getState: () => ({ open: isVisibleInLayout(), side: "right", activeTab: state.activeTab }),
  };
})();
