/**
 * VibeDoc 主题注册与多语言国际化接口 (Theme & I18n Registry API)
 * 1. VibeThemeRegistry: 极简 CSS 变量主题系统，支持安装/切换不同主题
 * 2. VibeI18n: 中/英双语切换与自定义词条扩展接口
 */

window.VibeI18n = (function () {
  let currentLang = localStorage.getItem("vibedoc_lang") || "zh";

  const dictionaries = {
    zh: {
      tab_blocks: "📦 架构渲染器",
      tab_flowchart: "🗺️ 流程图目录",
      tab_raw: "📝 纯文本无损",
      tab_lab: "🧪 协作 Lab",
      label_theme: "主题:",
      label_lang: "语言:",
      // 行内编辑与弹窗编辑共用模式选择词条。 / Inline and popup editing share these mode labels.
      label_edit_mode: "编辑:",
      edit_mode_inline: "行内编辑",
      edit_mode_modal: "弹窗编辑",
      inline_editor_title: "原文编辑",
      inline_save: "保存",
      inline_cancel: "取消",
      inline_saving: "保存中…",
      inline_hint: "⌘/Ctrl + Enter 保存 · Esc 取消",
      inline_unsaved: "有未保存修改",
      inline_discard: "当前区块有未保存修改，放弃并继续？",
      raw_discard: "全文有未保存修改，放弃并继续？",
      inline_save_error: "保存失败，修改内容已保留。",
      inline_locked: "此区块已锁定，解锁后可编辑",
      inline_unlock: "临时解锁",
      inline_conflict: "文件已发生变化，请保留当前修改并重新打开后重试。",
      btn_theme_api: "🎨 主题接口",
      sidebar_docs: "核心文档列表",
      btn_new_file: "+ 新建文档",
      sidebar_flowchart: "🗺️ 流程图目录 (点击定位/编辑)",
      sidebar_ext_title: "开放扩展接口：",
      flowchart_stage_title: "🗺️ 文档架构流程图目录",
      flowchart_stage_desc: "自动提取章节与 @AI:* 语义块，识别函数调用关系，点击任意节点按所选编辑方式查看或修改",
      raw_stage_title: "纯文本无损源码 (打开即文字，不丢信息)",
      btn_save_raw: "💾 保存纯文本修改",
      folded_lines: "已折叠 {n} 行",
      py_imports: "依赖导入",
      py_header_default: "Python 模块头文件",
      section_badge: "章节",
      flow_empty: "当前文档暂无结构节点",
      btn_close: "✕ 关闭",
      modal_tag_label: "标签类型 (@AI:* 协议切换):",
      modal_sig_label: "识别出的函数签名 / 核心标识:",
      modal_lock_notice: "🔒 当前方块处于 <strong>@AI:LOCK 保护状态</strong>（默认只读，防止误改）",
      modal_unlock_label: "人工临时解锁修改",
      modal_editor_label: "完整代码块内容（包含折叠隐藏的实现细节，修改后将精准写回原文件对应行）：",
      btn_cancel: "取消",
      btn_save_modal: "💾 保存写回原文档",
      hash_prefix: "区块完整性指纹 SHA-256:",
      tag_opt_NONE: "📄 普通模块 — 无 @AI 标签 (直接快速编辑并无损写回)",
      tag_opt_LOCK: "@AI:LOCK — 保护区域 (不允许修改)",
      tag_opt_EDIT: "@AI:EDIT — 修改目标 (优先检查并修改)",
      tag_opt_SKIP: "@AI:SKIP — 无关注释 (可以忽略其内容)",
      tag_opt_CONSTRAINT: "@AI:CONSTRAINT — 关键约束 (必须阅读并遵守)",
      tag_opt_CONTEXT: "@AI:CONTEXT — 背景说明 (需要时阅读)",
      tag_meaning_LOCK: "保护区域",
      tag_behavior_LOCK: "不允许修改",
      tag_meaning_EDIT: "修改目标",
      tag_behavior_EDIT: "优先检查并修改",
      tag_meaning_SKIP: "无关注释",
      tag_behavior_SKIP: "可以忽略其内容",
      tag_meaning_CONSTRAINT: "关键约束",
      tag_behavior_CONSTRAINT: "必须阅读并遵守",
      tag_meaning_CONTEXT: "背景说明",
      tag_behavior_CONTEXT: "需要时阅读",
      theme_macos_native: "MacBook 原生清透",
      theme_paper_light: "极简纸白",
      theme_slate_dark: "Mac 暗夜深空",
      theme_warm_sepia: "羊皮纸暖色",
      btn_open_folder: "📂 选择目录",
      btn_load_path: "读取",
      btn_reset_workspace: "↺ 默认",
      path_input_placeholder: "输入或粘贴项目路径 (回车读取)",
      tree_search_placeholder: "🔍 过滤文件名或目录...",
      btn_collapse_all: "收起目录",
      btn_expand_all: "展开目录",
      sidebar_project_title: "当前项目",
      sidebar_docs: "项目目录树",
      filter_all: "全部",
      btn_tooltip_off: "💡 函数释义: 关",
      btn_tooltip_on: "💡 函数释义: 开",
      btn_backlog_label: "📌 待定事项",
      btn_guide_label: "📖 使用指南",
      modal_quick_edit_title: "✏️ 模块快速编辑",
    },
    en: {
      tab_blocks: "📦 Renderer",
      tab_flowchart: "🗺️ Flowchart",
      tab_raw: "📝 Raw Text",
      tab_lab: "🧪 Collab Lab",
      label_theme: "Theme:",
      label_lang: "Lang:",
      // 行内编辑与弹窗编辑共用模式选择词条。 / Inline and popup editing share these mode labels.
      label_edit_mode: "Edit:",
      edit_mode_inline: "Inline",
      edit_mode_modal: "Popup",
      inline_editor_title: "Source editor",
      inline_save: "Save",
      inline_cancel: "Cancel",
      inline_saving: "Saving…",
      inline_hint: "⌘/Ctrl + Enter to save · Esc to cancel",
      inline_unsaved: "Unsaved changes",
      inline_discard: "This block has unsaved changes. Discard them and continue?",
      raw_discard: "The full document has unsaved changes. Discard them and continue?",
      inline_save_error: "Save failed. Your changes have been kept.",
      inline_locked: "This block is locked. Unlock it to edit.",
      inline_unlock: "Temporarily unlock",
      inline_conflict: "The file has changed. Keep your edits and reopen it before trying again.",
      btn_theme_api: "🎨 Theme API",
      sidebar_docs: "Project Tree",
      btn_new_file: "+ New File",
      sidebar_flowchart: "🗺️ Flowchart Outline (Locate / Edit)",
      sidebar_ext_title: "Extension APIs:",
      flowchart_stage_title: "🗺️ Architecture Flowchart Directory",
      flowchart_stage_desc: "Auto-extracts sections, @AI:* blocks, and function call edges. Click any node to inspect or edit using the selected editing mode.",
      raw_stage_title: "Lossless Plain Text Source (Zero Information Loss)",
      btn_save_raw: "💾 Save Raw Text",
      folded_lines: "{n} lines folded",
      py_imports: "Imports",
      py_header_default: "Python Module Header",
      section_badge: "SEC",
      flow_empty: "No structural nodes in document",
      btn_close: "✕ Close",
      modal_tag_label: "Tag Type (@AI:* Protocol):",
      modal_sig_label: "Extracted Signature / Identifier:",
      modal_lock_notice: "🔒 Protected by <strong>@AI:LOCK</strong> (Read-only by default to prevent accidental edits)",
      modal_unlock_label: "Unlock to Edit",
      modal_editor_label: "Full Block Content (Includes folded implementation; saves losslessly back to file):",
      btn_cancel: "Cancel",
      btn_save_modal: "💾 Save to File",
      hash_prefix: "Block Integrity SHA-256:",
      tag_opt_NONE: "📄 Standard Module — No @AI Tag (Quick Edit & Lossless Save)",
      tag_opt_LOCK: "@AI:LOCK — Protected Region (Do Not Modify)",
      tag_opt_EDIT: "@AI:EDIT — Edit Target (Priority Modification)",
      tag_opt_SKIP: "@AI:SKIP — Ignored Note (Skip Content)",
      tag_opt_CONSTRAINT: "@AI:CONSTRAINT — Critical Constraint (Must Obey)",
      tag_opt_CONTEXT: "@AI:CONTEXT — Background Context (Read on Demand)",
      tag_meaning_LOCK: "Protected",
      tag_behavior_LOCK: "Do not modify",
      tag_meaning_EDIT: "Edit Target",
      tag_behavior_EDIT: "Inspect & modify first",
      tag_meaning_SKIP: "Scratch Note",
      tag_behavior_SKIP: "Ignore content",
      tag_meaning_CONSTRAINT: "Constraint",
      tag_behavior_CONSTRAINT: "Must read & obey",
      tag_meaning_CONTEXT: "Context",
      tag_behavior_CONTEXT: "Read when needed",
      theme_macos_native: "MacBook Native",
      theme_paper_light: "Paper Light",
      theme_slate_dark: "Space Gray Dark",
      theme_warm_sepia: "Warm Sepia",
      btn_open_folder: "📂 Browse",
      btn_load_path: "Load",
      btn_reset_workspace: "↺ Default",
      path_input_placeholder: "Enter or paste folder path...",
      tree_search_placeholder: "🔍 Filter files or folders...",
      btn_collapse_all: "Collapse All",
      btn_expand_all: "Expand All",
      sidebar_project_title: "Project",
      filter_all: "All",
      btn_tooltip_off: "💡 Hover Tips: OFF",
      btn_tooltip_on: "💡 Hover Tips: ON",
      btn_backlog_label: "📌 Backlog",
      btn_guide_label: "📖 Quick Guide",
      modal_quick_edit_title: "✏️ Module Quick Edit",
    },
  };

  function t(key, params) {
    const dict = dictionaries[currentLang] || dictionaries.zh;
    let str = dict[key] !== undefined ? dict[key] : key;
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        str = str.replace(`{${k}}`, v);
      });
    }
    return str;
  }

  function getLang() {
    return currentLang;
  }

  function setLang(lang) {
    if (!dictionaries[lang]) return;
    currentLang = lang;
    localStorage.setItem("vibedoc_lang", lang);
    window.dispatchEvent(new CustomEvent("vibedoc:lang-changed", { detail: { lang } }));
  }

  function extend(lang, extraDict) {
    dictionaries[lang] = Object.assign({}, dictionaries[lang] || {}, extraDict);
  }

  return { t, getLang, setLang, extend };
})();

/**
 * VibeThemeRegistry v2 —— 可客制化主题接口
 *
 * 主题配置 (ThemeConfig):
 * {
 *   name / nameKey   : 显示名（nameKey 走 VibeI18n 词条）
 *   description      : 描述
 *   mode             : "light" | "dark"   —— 写入 <html data-vibe-mode> 与 color-scheme
 *   extends          : 父主题 id           —— 继承父主题的 variables / fonts / css，只写差异即可
 *   variables        : { "--token": value } —— 任意 CSS 变量（颜色、字体、圆角、阴影、布局尺寸……）
 *   fonts            : [url]               —— 额外加载的字体样式表（离线时自动回退到字体栈）
 *   css              : string              —— 附加 CSS，可改结构样式（只在该主题激活时注入）
 * }
 *
 * API:
 *   register(id, cfg)          注册（内置/插件）主题
 *   apply(id)                  应用主题（会清除上一个主题设置的变量，避免残留）
 *   saveCustom(id, cfg)        注册并持久化到 localStorage（刷新后仍在）
 *   remove(id)                 删除自定义主题
 *   exportTheme(id)            导出为 JSON 字符串（已展开继承链）
 *   importTheme(json)          从 JSON 导入并保存
 *   preview(vars, css)         在当前主题上实时叠加预览（不保存）
 *   clearPreview()             撤销预览
 *   resolve(id)                取得展开继承后的完整主题
 *   list() / getCurrent() / getDefaultId() / getSavedId()
 *
 * 事件: vibedoc:theme-changed (detail=主题) / vibedoc:themes-updated (主题列表变化)
 */
window.VibeThemeRegistry = (function () {
  const STORAGE_THEME = "vibedoc_theme";
  const STORAGE_CUSTOM = "vibedoc_custom_themes";
  const DEFAULT_THEME = "claude";

  const themes = new Map();
  let currentThemeId = null;
  let appliedKeys = [];

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 隐私模式等忽略 */ } },
  };

  function normalizeVars(vars) {
    const out = {};
    Object.entries(vars || {}).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      out[k.startsWith("--") ? k : `--${k}`] = String(v);
    });
    return out;
  }

  function register(id, cfg, opts) {
    opts = opts || {};
    if (!id || !cfg || (!cfg.variables && !cfg.extends)) {
      throw new Error("Invalid theme config: must provide id and variables (or extends)");
    }
    themes.set(id, {
      id,
      nameKey: cfg.nameKey || "",
      name: cfg.name || id,
      description: cfg.description || "",
      mode: cfg.mode || "",
      extends: cfg.extends && cfg.extends !== id ? cfg.extends : null,
      variables: normalizeVars(cfg.variables),
      fonts: Array.isArray(cfg.fonts) ? cfg.fonts.slice() : [],
      css: cfg.css || "",
      custom: !!opts.custom,
    });
    if (opts.custom) persistCustom();
    window.dispatchEvent(new CustomEvent("vibedoc:themes-updated", { detail: { id } }));
    return themes.get(id);
  }

  /** 展开继承链：父 → 子依次覆盖 */
  function resolve(id) {
    const chain = [];
    const seen = new Set();
    let cur = themes.get(id);
    while (cur && !seen.has(cur.id)) {
      chain.unshift(cur);
      seen.add(cur.id);
      cur = cur.extends ? themes.get(cur.extends) : null;
    }
    if (!chain.length) return null;
    const own = chain[chain.length - 1];
    const resolved = { ...own, variables: {}, fonts: [], css: "", mode: "light" };
    chain.forEach((th) => {
      Object.assign(resolved.variables, th.variables);
      th.fonts.forEach((f) => { if (!resolved.fonts.includes(f)) resolved.fonts.push(f); });
      if (th.css) resolved.css += `\n/* theme: ${th.id} */\n${th.css}`;
      if (th.mode) resolved.mode = th.mode;
    });
    return resolved;
  }

  function setFonts(urls) {
    document.querySelectorAll("link[data-vibe-theme-font]").forEach((el) => {
      if (!urls.includes(el.href)) el.remove();
    });
    urls.forEach((url) => {
      const exists = Array.from(document.querySelectorAll("link[data-vibe-theme-font]")).some((el) => el.href === url);
      if (exists) return;
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = url;
      link.setAttribute("data-vibe-theme-font", "");
      document.head.appendChild(link);
    });
  }

  function setCss(css) {
    let el = document.getElementById("vibe-theme-css");
    if (!el) {
      el = document.createElement("style");
      el.id = "vibe-theme-css";
      document.head.appendChild(el);
    }
    el.textContent = css || "";
  }

  function paint(vars, mode, css, fonts, themeId) {
    const root = document.documentElement;
    appliedKeys.forEach((k) => root.style.removeProperty(k));
    appliedKeys = [];
    Object.entries(vars).forEach(([k, v]) => {
      root.style.setProperty(k, v);
      appliedKeys.push(k);
    });
    root.setAttribute("data-vibe-theme", themeId);
    root.setAttribute("data-vibe-mode", mode || "light");
    root.style.colorScheme = mode === "dark" ? "dark" : "light";
    setCss(css);
    setFonts(fonts || []);
  }

  function apply(id) {
    const resolved = resolve(id);
    if (!resolved) return false;
    paint(resolved.variables, resolved.mode, resolved.css, resolved.fonts, id);
    currentThemeId = id;
    store.set(STORAGE_THEME, id);
    window.dispatchEvent(new CustomEvent("vibedoc:theme-changed", { detail: resolved }));
    return true;
  }

  /** 实时预览：在当前主题之上叠加变量/CSS/模式，不保存 */
  function preview(vars, css, mode) {
    const base = resolve(currentThemeId) || { variables: {}, css: "", fonts: [], mode: "light" };
    paint(
      Object.assign({}, base.variables, normalizeVars(vars)),
      mode || base.mode,
      css !== undefined ? css : base.css,
      base.fonts,
      currentThemeId || ""
    );
  }

  function clearPreview() {
    if (currentThemeId) apply(currentThemeId);
  }

  function persistCustom() {
    const data = Array.from(themes.values())
      .filter((th) => th.custom)
      .map((th) => ({
        id: th.id, name: th.name, description: th.description, mode: th.mode,
        extends: th.extends, variables: th.variables, fonts: th.fonts, css: th.css,
      }));
    store.set(STORAGE_CUSTOM, JSON.stringify(data));
  }

  function loadCustom() {
    try {
      const data = JSON.parse(store.get(STORAGE_CUSTOM) || "[]");
      data.forEach((cfg) => {
        if (cfg && cfg.id && !themes.has(cfg.id)) {
          register(cfg.id, cfg, { custom: false });
          themes.get(cfg.id).custom = true;
        }
      });
    } catch (e) {
      console.warn("[VibeTheme] custom themes corrupted, ignored", e);
    }
  }

  function saveCustom(id, cfg) {
    const existing = themes.get(id);
    if (existing && !existing.custom) throw new Error(`"${id}" is a built-in theme`);
    return register(id, cfg, { custom: true });
  }

  function remove(id) {
    const th = themes.get(id);
    if (!th || !th.custom) return false;
    themes.delete(id);
    persistCustom();
    if (currentThemeId === id) apply(th.extends && themes.has(th.extends) ? th.extends : DEFAULT_THEME);
    window.dispatchEvent(new CustomEvent("vibedoc:themes-updated", { detail: { id, removed: true } }));
    return true;
  }

  function exportTheme(id) {
    const r = resolve(id || currentThemeId);
    if (!r) return "";
    return JSON.stringify(
      { id: r.id, name: r.name, description: r.description, mode: r.mode, extends: r.extends, variables: r.variables, fonts: r.fonts, css: themes.get(r.id).css },
      null,
      2
    );
  }

  function importTheme(json) {
    const cfg = typeof json === "string" ? JSON.parse(json) : json;
    if (!cfg || !cfg.id) throw new Error("Theme JSON must contain an id");
    let id = cfg.id;
    if (themes.has(id) && !themes.get(id).custom) id = `${id}-custom`;
    if (cfg.extends && !themes.has(cfg.extends)) delete cfg.extends;
    return saveCustom(id, cfg);
  }

  function list() {
    return Array.from(themes.values()).map((th) => {
      const r = resolve(th.id);
      return {
        ...th,
        mode: r.mode,
        displayName: th.nameKey && window.VibeI18n ? window.VibeI18n.t(th.nameKey) : th.name,
        swatch: [r.variables["--bg-app"], r.variables["--bg-surface"], r.variables["--accent-primary"], r.variables["--text-main"]],
      };
    });
  }

  function getCurrent() {
    return themes.get(currentThemeId);
  }

  function getCurrentId() {
    return currentThemeId;
  }

  function getDefaultId() {
    return DEFAULT_THEME;
  }

  function getSavedId() {
    const saved = store.get(STORAGE_THEME);
    return saved && themes.has(saved) ? saved : DEFAULT_THEME;
  }

  // 1. MacBook 原生清透主题
  register("macos-native", {
    nameKey: "theme_macos_native",
    name: "MacBook 原生清透",
    variables: {
      "--bg-app": "#f5f5f7",
      "--bg-surface": "#ffffff",
      "--bg-muted": "#ebebf0",
      "--bg-code": "#f5f5f7",
      "--text-main": "#1d1d1f",
      "--text-secondary": "#515154",
      "--text-muted": "#86868b",
      "--border-color": "#d2d2d7",
      "--accent-primary": "#0071e3",
      "--lock-bg": "#fff7f8",
      "--lock-border": "#e11d48",
      "--lock-badge": "#be123c",
      "--edit-bg": "#f4f9ff",
      "--edit-border": "#0071e3",
      "--edit-badge": "#0066cc",
      "--skip-bg": "#f5f5f7",
      "--skip-border": "#a1a1a6",
      "--skip-badge": "#6e6e73",
      "--constraint-bg": "#faf6ff",
      "--constraint-border": "#8944ab",
      "--constraint-badge": "#7a389b",
      "--context-bg": "#f3fbf6",
      "--context-border": "#248a3d",
      "--context-badge": "#1e7e34",
    },
  });

  // 2. 极简纸白主题
  register("paper-light", {
    nameKey: "theme_paper_light",
    name: "极简纸白",
    variables: {
      "--bg-app": "#f7f7f5",
      "--bg-surface": "#ffffff",
      "--bg-muted": "#f0f0ec",
      "--bg-code": "#f4f5f7",
      "--text-main": "#1f2328",
      "--text-secondary": "#57606a",
      "--text-muted": "#8c959f",
      "--border-color": "#e1e4e8",
      "--accent-primary": "#2563eb",
      "--lock-bg": "#fff8f6",
      "--lock-border": "#e11d48",
      "--lock-badge": "#be123c",
      "--edit-bg": "#f0f7ff",
      "--edit-border": "#2563eb",
      "--edit-badge": "#1d4ed8",
      "--skip-bg": "#f6f8fa",
      "--skip-border": "#9ca3af",
      "--skip-badge": "#6b7280",
      "--constraint-bg": "#faf5ff",
      "--constraint-border": "#9333ea",
      "--constraint-badge": "#7e22ce",
      "--context-bg": "#f0fdf4",
      "--context-border": "#16a34a",
      "--context-badge": "#15803d",
    },
  });

  // 3. Mac 暗夜深空主题
  register("slate-dark", {
    nameKey: "theme_slate_dark",
    name: "Mac 暗夜深空",
    mode: "dark",
    variables: {
      "--shadow-sm": "0 1px 2px rgba(0, 0, 0, 0.3)",
      "--shadow-md": "0 4px 14px rgba(0, 0, 0, 0.35)",
      "--shadow-lg": "0 16px 40px rgba(0, 0, 0, 0.5)",
      "--overlay-bg": "rgba(0, 0, 0, 0.6)",
      "--bg-app": "#1c1c1e",
      "--bg-surface": "#2c2c2e",
      "--bg-muted": "#3a3a3c",
      "--bg-code": "#161618",
      "--text-main": "#f5f5f7",
      "--text-secondary": "#a1a1a6",
      "--text-muted": "#6e6e73",
      "--border-color": "#38383a",
      "--accent-primary": "#0a84ff",
      "--lock-bg": "rgba(225, 29, 72, 0.12)",
      "--lock-border": "#f43f5e",
      "--lock-badge": "#e11d48",
      "--edit-bg": "rgba(10, 132, 255, 0.12)",
      "--edit-border": "#0a84ff",
      "--edit-badge": "#0071e3",
      "--skip-bg": "rgba(142, 142, 147, 0.08)",
      "--skip-border": "#636366",
      "--skip-badge": "#636366",
      "--constraint-bg": "rgba(191, 90, 242, 0.12)",
      "--constraint-border": "#bf5af2",
      "--constraint-badge": "#9333ea",
      "--context-bg": "rgba(48, 209, 88, 0.12)",
      "--context-border": "#30d158",
      "--context-badge": "#16a34a",
    },
  });

  // 4. 羊皮纸暖色主题
  register("warm-sepia", {
    nameKey: "theme_warm_sepia",
    name: "羊皮纸暖色",
    variables: {
      "--bg-app": "#f4ecd8",
      "--bg-surface": "#fbf6e9",
      "--bg-muted": "#ece2c8",
      "--bg-code": "#f0e6cc",
      "--text-main": "#2c241b",
      "--text-secondary": "#5c4f3d",
      "--text-muted": "#8a7963",
      "--border-color": "#dcd0b4",
      "--accent-primary": "#b45309",
      "--lock-bg": "#faeee9",
      "--lock-border": "#c2410c",
      "--lock-badge": "#9a3412",
      "--edit-bg": "#eef4f8",
      "--edit-border": "#0369a1",
      "--edit-badge": "#075985",
      "--skip-bg": "#f2ead7",
      "--skip-border": "#a1947c",
      "--skip-badge": "#786c58",
      "--constraint-bg": "#f5ecf8",
      "--constraint-border": "#7e22ce",
      "--constraint-badge": "#6b21a8",
      "--context-bg": "#ecf5ec",
      "--context-border": "#15803d",
      "--context-badge": "#166534",
    },
  });


  // ---------------------------------------------------------------------------
  // 5. Claude 风格主题（浅色）：暖白纸面 · 陶土橙强调 · 衬线阅读排版
  // ---------------------------------------------------------------------------
  register("claude", {
    nameKey: "theme_claude",
    name: "Claude 暖白",
    description: "Warm ivory paper, terracotta accent, serif reading typography.",
    mode: "light",
    fonts: [
      "https://fonts.googleapis.com/css2?family=Source+Serif+4:ital,opsz,wght@0,8..60,400;0,8..60,500;0,8..60,600;1,8..60,400&display=swap",
    ],
    variables: {
      // 排版
      "--font-sans": 'ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
      "--font-serif": '"Tiempos Text", "Source Serif 4", "Iowan Old Style", Georgia, "Songti SC", "Noto Serif SC", serif',
      "--font-heading": "var(--font-serif)",
      "--font-reading": "var(--font-serif)",
      "--font-mono": '"JetBrains Mono", "SF Mono", SFMono-Regular, Menlo, Consolas, monospace',
      "--font-size-base": "14px",
      // 形状
      "--radius-xs": "6px",
      "--radius-sm": "8px",
      "--radius-md": "12px",
      "--radius-lg": "16px",
      // 表面
      "--bg-app": "#faf9f5",
      "--bg-surface": "#ffffff",
      "--sidebar-bg": "#f5f4ed",
      "--topbar-bg": "#faf9f5",
      "--bg-muted": "#f0eee6",
      "--bg-code": "#f5f4ed",
      "--border-color": "#e8e6dc",
      "--border-strong": "#d6d3c7",
      // 文字
      "--text-main": "#141413",
      "--text-secondary": "#3d3d3a",
      "--text-muted": "#83827d",
      // 强调
      "--accent-primary": "#c96442",
      "--accent-hover": "#b4583a",
      "--accent-soft": "rgba(201, 100, 66, 0.12)",
      "--text-on-accent": "#ffffff",
      // 光影
      "--shadow-sm": "0 1px 2px rgba(20, 20, 19, 0.04), 0 0 0 0.5px rgba(20, 20, 19, 0.04)",
      "--shadow-md": "0 4px 16px rgba(20, 20, 19, 0.06)",
      "--shadow-lg": "0 24px 60px rgba(20, 20, 19, 0.16), 0 0 0 0.5px rgba(20, 20, 19, 0.08)",
      "--overlay-bg": "rgba(31, 30, 29, 0.28)",
      // @AI:* 语义色 —— 低饱和大地色系
      "--lock-bg": "#faf0ed",
      "--lock-border": "#b04a3f",
      "--lock-badge": "#a33f35",
      "--edit-bg": "#fcf4ef",
      "--edit-border": "#c96442",
      "--edit-badge": "#c15f3c",
      "--skip-bg": "#f5f4ed",
      "--skip-border": "#b7b5a9",
      "--skip-badge": "#8d8b82",
      "--constraint-bg": "#f6f2f8",
      "--constraint-border": "#8a6aa8",
      "--constraint-badge": "#77589a",
      "--context-bg": "#f1f5ec",
      "--context-border": "#6f8f5e",
      "--context-badge": "#5c7c4c",
      // 其他
      "--lang-py": "#4a6f8f",
      "--lang-js": "#c08a2e",
      "--lang-js-kw": "#a9761f",
      "--status-pass": "#5c7c4c",
      "--status-fail": "#a33f35",
      "--mark-bg": "rgba(217, 119, 87, 0.18)",
      "--important-color": "#77589a",
      "--important-bg": "rgba(138, 106, 168, 0.08)",
    },
    css: `
.topbar { border-bottom-color: transparent; box-shadow: 0 1px 0 var(--border-color); }
.brand-title { font-family: var(--font-heading); font-weight: 500; font-size: 18px; letter-spacing: -0.01em; }
.file-pill { border-radius: 999px; padding: 2px 10px; background: transparent; }
.mode-tabs { border-radius: 999px; padding: 3px; background: var(--bg-muted); border-color: transparent; }
.mode-tab { border-radius: 999px; padding: 4px 14px; font-size: 12.5px; transition: background .15s ease, color .15s ease; }
.mode-tab:hover { color: var(--text-main); }
.mode-tab.active { background: var(--bg-surface); box-shadow: var(--shadow-sm), 0 0 0 0.5px var(--border-strong); }
.btn, .select-control { border-radius: var(--radius-sm); border-color: var(--border-color); }
.sidebar { border-right-color: var(--border-color); padding: 14px 12px; }
.sidebar-section-title { text-transform: none; letter-spacing: 0; font-size: 12px; font-weight: 500; color: var(--text-muted); }
.file-item, .outline-item { border-radius: var(--radius-sm); }
.file-item.active { background: var(--bg-surface); box-shadow: var(--shadow-sm), 0 0 0 0.5px var(--border-color); font-weight: 500; }
.main-stage { padding: 20px 24px; }
#view-blocks { padding: 32px 44px; border-radius: var(--radius-lg); box-shadow: var(--shadow-sm); }
.md-heading { font-weight: 500; letter-spacing: -0.012em; color: var(--text-main); }
.md-h1 { font-size: 28px; border-bottom: none; padding-bottom: 4px; margin: 6px 0 10px; }
.md-h2 { font-size: 20px; margin-top: 18px; }
.md-h3 { font-size: 16.5px; margin-top: 14px; font-weight: 600; }
.md-para, .md-list, .md-ol-body { font-size: 15.5px; line-height: 1.72; color: var(--text-main); }
.md-quote { border-left: 2px solid var(--border-strong); font-style: italic; }
.md-code-block { border-radius: var(--radius-md); padding: 12px 14px; }
.md-table th { font-family: var(--font-sans); font-weight: 500; }
.inline-code { color: var(--accent-hover); background: var(--accent-soft); }
.ai-card { border-radius: var(--radius-sm); border-left-width: 3px; }
.ai-badge, .flow-node-badge { border-radius: 4px; padding: 1px 6px; letter-spacing: 0.3px; }
.txt-banner-card { background: var(--bg-surface); border-bottom: 1px solid var(--border-color); border-left: 3px solid var(--accent-primary); }
.txt-banner-title { font-family: var(--font-heading); font-weight: 500; font-size: 18px; }
.panel-box { border-radius: var(--radius-lg); box-shadow: var(--shadow-sm); }
.modal-backdrop { backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px); }
.modal-window { border-radius: var(--radius-lg); }
.modal-header { background: var(--bg-surface); }
.modal-header strong { font-family: var(--font-heading); font-weight: 500; font-size: 16px; }
.flow-node { border-radius: var(--radius-sm); }
.project-type-badge { background: var(--accent-soft); color: var(--accent-hover); border-color: transparent; }
`,
  });

  // ---------------------------------------------------------------------------
  // 6. Claude 风格主题（深色）：继承浅色结构，只覆盖色彩
  // ---------------------------------------------------------------------------
  register("claude-dark", {
    nameKey: "theme_claude_dark",
    name: "Claude 夜读",
    extends: "claude",
    mode: "dark",
    variables: {
      "--bg-app": "#262624",
      "--bg-surface": "#30302e",
      "--sidebar-bg": "#1f1e1d",
      "--topbar-bg": "#262624",
      "--bg-muted": "#3a3a37",
      "--bg-code": "#1f1e1d",
      "--border-color": "#3f3e3a",
      "--border-strong": "#57564f",
      "--text-main": "#faf9f5",
      "--text-secondary": "#c2c0b6",
      "--text-muted": "#9c9a92",
      "--accent-primary": "#d97757",
      "--accent-hover": "#e58b6d",
      "--accent-soft": "rgba(217, 119, 87, 0.16)",
      "--text-on-accent": "#ffffff",
      "--shadow-sm": "0 1px 2px rgba(0, 0, 0, 0.25)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.35)",
      "--shadow-lg": "0 24px 60px rgba(0, 0, 0, 0.55), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--overlay-bg": "rgba(10, 10, 9, 0.55)",
      "--lock-bg": "rgba(214, 104, 92, 0.12)",
      "--lock-border": "#d6685c",
      "--lock-badge": "#b9554a",
      "--edit-bg": "rgba(217, 119, 87, 0.12)",
      "--edit-border": "#d97757",
      "--edit-badge": "#c96442",
      "--skip-bg": "rgba(156, 154, 146, 0.08)",
      "--skip-border": "#6b6a64",
      "--skip-badge": "#6b6a64",
      "--constraint-bg": "rgba(169, 140, 200, 0.12)",
      "--constraint-border": "#a98cc8",
      "--constraint-badge": "#8a6aa8",
      "--context-bg": "rgba(140, 176, 120, 0.12)",
      "--context-border": "#8cb078",
      "--context-badge": "#6f8f5e",
      "--lang-py": "#7fa3c4",
      "--lang-js": "#d9a94e",
      "--lang-js-kw": "#e0b25c",
      "--status-pass": "#8cb078",
      "--status-fail": "#d6685c",
      "--mark-bg": "rgba(217, 119, 87, 0.28)",
      "--important-color": "#b79ad3",
      "--important-bg": "rgba(169, 140, 200, 0.1)",
    },
  });

  loadCustom();

  return {
    register,
    apply,
    resolve,
    preview,
    clearPreview,
    saveCustom,
    remove,
    exportTheme,
    importTheme,
    list,
    getCurrent,
    getCurrentId,
    getDefaultId,
    getSavedId,
  };
})();

// 主题相关新增词条
window.VibeI18n.extend("zh", {
  theme_claude: "Claude 暖白",
  theme_claude_dark: "Claude 夜读",
  btn_theme_api: "🎨 主题工作室",
});
window.VibeI18n.extend("en", {
  theme_claude: "Claude Ivory",
  theme_claude_dark: "Claude Night",
  btn_theme_api: "🎨 Theme Studio",
});

// 尽早应用已保存主题，避免首屏闪烁（main.js 初始化时会再次同步）
window.VibeThemeRegistry.apply(window.VibeThemeRegistry.getSavedId());
