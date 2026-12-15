/**
 * VibeDoc 主题注册与多语言国际化接口 (Theme & I18n Registry API)
 * 1. VibeI18n: 中/英双语切换与自定义词条扩展接口
 * 2. VibeThemeRegistry v2: CSS 变量驱动的主题系统，内置 VibeDoc 晴空浅色/曜石深色默认主题，
 *    完整保留历史内置主题与自定义主题 JSON 兼容性。
 */

window.VibeI18n = (function () {
  let currentLang = localStorage.getItem("vibedoc_lang") || "zh";

  const dictionaries = {
    zh: {
      tab_blocks: "架构渲染",
      tab_flowchart: "流程图",
      tab_raw: "源码",
      tab_review: "变更审查",
      tab_lab: "协作 Lab",
      tab_project: "项目架构",
      label_theme: "主题:",
      label_lang: "语言:",
      label_edit_mode: "编辑:",
      edit_mode_inline: "行内编辑",
      edit_mode_modal: "弹窗编辑",
      inline_editor_title: "原文编辑",
      inline_save: "保存",
      inline_cancel: "取消",
      inline_saving: "保存中…",
      inline_hint: "⌘/Ctrl + S 或 ⌘/Ctrl + Enter 保存 · Esc 取消",
      inline_unsaved: "有未保存修改",
      inline_discard: "当前区块有未保存修改，放弃并继续？",
      raw_discard: "全文有未保存修改，放弃并继续？",
      inline_save_error: "保存失败，修改内容已保留。",
      inline_locked: "此区块已锁定，解锁后可编辑",
      inline_unlock: "临时解锁",
      inline_conflict: "文件已发生变化，请保留当前修改并重新打开后重试。",
      btn_theme_api: "主题工作室",
      sidebar_docs: "项目目录树",
      btn_new_file: "新建文档",
      sidebar_flowchart: "文档大纲",
      sidebar_ext_title: "开放扩展接口：",
      flowchart_stage_title: "文档架构流程图",
      flowchart_stage_desc: "自动提取章节、@AI:* 语义块与函数调用链路，点击节点即可定位或编辑",
      raw_stage_title: "纯文本无损源码",
      raw_stage_desc: "打开即文字，直接写回原始文本文件",
      btn_save_raw: "保存修改",
      folded_lines: "已折叠 {n} 行",
      py_imports: "依赖导入",
      py_header_default: "Python 模块头文件",
      section_badge: "章节",
      flow_empty: "当前文档暂无结构节点",
      btn_close: "关闭",
      modal_tag_label: "标签类型 (@AI:* 协议切换)",
      modal_sig_label: "识别出的函数签名 / 核心标识",
      modal_lock_notice: "当前区块处于 <strong>@AI:LOCK 保护状态</strong>（默认只读，防止误改）",
      modal_unlock_label: "人工临时解锁修改",
      modal_editor_label: "完整代码块内容（包含折叠隐藏的实现细节，修改后精准写回对应行）",
      btn_cancel: "取消",
      btn_save_modal: "保存写回原文档",
      hash_prefix: "完整性指纹 SHA-256:",
      tag_opt_NONE: "普通模块 — 无 @AI 标签（直接编辑并无损写回）",
      tag_opt_LOCK: "@AI:LOCK — 保护区域（不允许修改）",
      tag_opt_EDIT: "@AI:EDIT — 修改目标（优先检查并修改）",
      tag_opt_SKIP: "@AI:SKIP — 无关注释（可忽略内容）",
      tag_opt_CONSTRAINT: "@AI:CONSTRAINT — 关键约束（必须阅读并遵守）",
      tag_opt_CONTEXT: "@AI:CONTEXT — 背景说明（按需阅读）",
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
      theme_vibedoc_light: "VibeDoc 晴空浅色",
      theme_vibedoc_dark: "VibeDoc 曜石深色",
      theme_macos_native: "MacBook 原生清透",
      theme_paper_light: "极简纸白",
      theme_slate_dark: "Mac 暗夜深空",
      theme_warm_sepia: "羊皮纸暖色",
      theme_claude: "Claude 暖白",
      theme_claude_dark: "Claude 夜读",
      theme_ink_paper: "水墨宣纸",
      theme_ink_night: "墨夜朱砂",
      theme_celadon: "青瓷",
      theme_pine_night: "松林夜",
      theme_sakura: "樱花",
      theme_sakura_night: "夜樱",
      theme_contrast_light: "高对比 · 浅色",
      theme_contrast_dark: "高对比 · 深色",
      btn_open_folder: "打开",
      btn_load_path: "读取",
      btn_reset_workspace: "默认",
      path_input_placeholder: "输入或粘贴项目路径（回车读取）",
      tree_search_placeholder: "过滤文件名、模块或用途...",
      btn_collapse_all: "收起",
      btn_expand_all: "展开",
      sidebar_project_title: "当前项目",
      filter_all: "全部",
      btn_tooltip_off: "已关闭",
      btn_tooltip_on: "已开启",
      btn_backlog_label: "待定事项",
      btn_guide_label: "使用指南",
      btn_backlog_short: "待定",
      btn_guide_short: "指南",
      btn_theme_short: "主题",
      btn_preview_short: "预览",
      left_tab_files: "文件",
      left_tab_outline: "大纲",
      prefs_title: "偏好与工作区",
      label_edit_mode_clean: "区块编辑方式",
      prefs_hover_title: "函数 / 命令悬浮释义",
      prefs_hover_sub: "关闭时可按住 Option / Alt 临时查看",
      label_lang_clean: "界面语言",
      label_theme_clean: "外观主题",
      prefs_customize_theme: "定制配色",
      sc_left: "左侧栏",
      sc_right: "右侧栏",
      sc_focus: "专注",
      sc_views: "视图",
      modal_quick_edit_title: "模块快速编辑",
      status_saved: "已保存",
      status_unsaved: "未保存修改",
      status_conflict: "保存冲突 · 草稿已保留",
      status_saving: "保存中…",
      flow_fit: "重置",
      flow_compact: "紧凑",
      flow_detailed: "详览",
      tip_toggle_color_mode: "切换浅色 / 深色外观",
      cmd_trigger_title: "快速跳转与命令面板 (⌘K / Ctrl+K)",
      cmd_placeholder: "搜索文件、大纲区块、视图、主题或操作…",
      cmd_empty: "未找到匹配的文件或命令",
      cmd_group_files: "项目文件",
      cmd_group_outline: "当前文档区块",
      cmd_group_views: "工作区视图",
      cmd_group_actions: "快捷操作",
      cmd_group_themes: "切换外观主题",
      cmd_hint_nav: "↑↓ 选择 · ↵ 执行 · Esc 关闭",
      sc_cmd: "命令",
      upd_section_title: "软件更新",
      upd_auto_check: "自动检查更新",
      upd_auto_check_sub: "启动后按周期静默检查 GitHub Releases",
      upd_auto_download: "自动下载更新",
      upd_auto_download_sub: "发现新版本时在后台自动下载安装包并校验",
      upd_include_pre: "包含预发布版本（Beta / RC）",
      upd_btn_check: "检查更新",
      upd_btn_details: "更新详情…",
      upd_modal_title: "软件更新",
      upd_current_ver: "当前版本",
      upd_latest_ver: "最新版本",
      upd_status_idle: "点击检查最新发行版本",
      upd_status_checking: "正在检查更新…",
      upd_status_up_to_date: "当前已是最新版本",
      upd_status_available: "发现新版本 v{v}",
      upd_status_downloading: "正在后台下载 v{v}…",
      upd_status_downloaded: "v{v} 已下载就绪",
      upd_status_error: "更新检查或下载失败",
      upd_btn_download: "立即下载安装包",
      upd_btn_cancel: "取消下载",
      upd_btn_install: "打开安装包",
      upd_btn_reveal: "在文件夹中显示",
      upd_btn_release_page: "查看 Release 说明",
      upd_btn_skip: "跳过此版本",
      upd_sha_verified: "SHA-256 校验通过",
      upd_sha_unverified: "已计算 SHA-256",
      upd_notes_title: "更新日志",
      upd_notes_empty: "暂无更新说明，可前往 GitHub Release 页面查看详情。",
      upd_pill_available: "新版本 v{v}",
      upd_pill_downloading: "下载中 {p}%",
      upd_pill_ready: "更新就绪 v{v}",
      menu_file: "文件",
      menu_edit: "编辑",
      menu_view: "视图",
      menu_window: "窗口",
      menu_help: "帮助",
      menu_settings: "设置",
      settings_title: "设置",
      settings_open_full: "打开完整设置…",
      settings_nav_general: "通用",
      settings_nav_appearance: "外观与主题",
      settings_nav_editor: "编辑与工作区",
      settings_nav_updates: "软件更新",
      settings_nav_shortcuts: "快捷键与关于",
    },
    en: {
      tab_blocks: "Blocks",
      tab_flowchart: "Flowchart",
      tab_raw: "Source",
      tab_review: "Review",
      tab_lab: "Collab Lab",
      tab_project: "Project Map",
      label_theme: "Theme:",
      label_lang: "Lang:",
      label_edit_mode: "Edit:",
      edit_mode_inline: "Inline",
      edit_mode_modal: "Popup",
      inline_editor_title: "Source editor",
      inline_save: "Save",
      inline_cancel: "Cancel",
      inline_saving: "Saving…",
      inline_hint: "⌘/Ctrl + S or ⌘/Ctrl + Enter to save · Esc to cancel",
      inline_unsaved: "Unsaved changes",
      inline_discard: "This block has unsaved changes. Discard them and continue?",
      raw_discard: "The full document has unsaved changes. Discard them and continue?",
      inline_save_error: "Save failed. Your changes have been kept.",
      inline_locked: "This block is locked. Unlock it to edit.",
      inline_unlock: "Temporarily unlock",
      inline_conflict: "The file has changed. Keep your edits and reopen it before trying again.",
      btn_theme_api: "Theme Studio",
      sidebar_docs: "Project Tree",
      btn_new_file: "New File",
      sidebar_flowchart: "Document Outline",
      sidebar_ext_title: "Extension APIs:",
      flowchart_stage_title: "Architecture Flowchart",
      flowchart_stage_desc: "Auto-extracts sections, @AI:* semantic blocks, and call chains. Click any node to locate or edit.",
      raw_stage_title: "Lossless Plain Text Source",
      raw_stage_desc: "Plain text on disk with zero information loss",
      btn_save_raw: "Save Changes",
      folded_lines: "{n} lines folded",
      py_imports: "Imports",
      py_header_default: "Python Module Header",
      section_badge: "SEC",
      flow_empty: "No structural nodes in document",
      btn_close: "Close",
      modal_tag_label: "Tag Type (@AI:* Protocol)",
      modal_sig_label: "Extracted Signature / Identifier",
      modal_lock_notice: "Protected by <strong>@AI:LOCK</strong> (read-only by default to prevent accidental edits)",
      modal_unlock_label: "Unlock to Edit",
      modal_editor_label: "Full Block Content (includes folded implementation; saves losslessly back to file)",
      btn_cancel: "Cancel",
      btn_save_modal: "Save to File",
      hash_prefix: "Integrity SHA-256:",
      tag_opt_NONE: "Standard Module — No @AI Tag (Quick Edit & Lossless Save)",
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
      theme_vibedoc_light: "VibeDoc Light",
      theme_vibedoc_dark: "VibeDoc Dark",
      theme_macos_native: "MacBook Native",
      theme_paper_light: "Paper Light",
      theme_slate_dark: "Space Gray Dark",
      theme_warm_sepia: "Warm Sepia",
      theme_claude: "Claude Ivory",
      theme_claude_dark: "Claude Night",
      theme_ink_paper: "Ink & Paper",
      theme_ink_night: "Ink Night",
      theme_celadon: "Celadon",
      theme_pine_night: "Pine Night",
      theme_sakura: "Sakura",
      theme_sakura_night: "Night Sakura",
      theme_contrast_light: "High Contrast Light",
      theme_contrast_dark: "High Contrast Dark",
      btn_open_folder: "Open",
      btn_load_path: "Load",
      btn_reset_workspace: "Default",
      path_input_placeholder: "Enter or paste folder path...",
      tree_search_placeholder: "Filter files, modules, or roles...",
      btn_collapse_all: "Collapse",
      btn_expand_all: "Expand",
      sidebar_project_title: "Project",
      filter_all: "All",
      btn_tooltip_off: "Off",
      btn_tooltip_on: "On",
      btn_backlog_label: "Backlog",
      btn_guide_label: "Quick Guide",
      btn_backlog_short: "Backlog",
      btn_guide_short: "Guide",
      btn_theme_short: "Theme",
      btn_preview_short: "Preview",
      left_tab_files: "Files",
      left_tab_outline: "Outline",
      prefs_title: "Workspace Preferences",
      label_edit_mode_clean: "Block Editing",
      prefs_hover_title: "Hover Explanations",
      prefs_hover_sub: "Hold Option / Alt to peek when off",
      label_lang_clean: "Language",
      label_theme_clean: "Appearance",
      prefs_customize_theme: "Customize",
      sc_left: "Left",
      sc_right: "Right",
      sc_focus: "Focus",
      sc_views: "Views",
      modal_quick_edit_title: "Module Quick Edit",
      status_saved: "Saved",
      status_unsaved: "Unsaved changes",
      status_conflict: "Conflict · Draft kept",
      status_saving: "Saving…",
      flow_fit: "Reset",
      flow_compact: "Compact",
      flow_detailed: "Detailed",
      tip_toggle_color_mode: "Toggle Light / Dark appearance",
      cmd_trigger_title: "Quick Open & Command Palette (⌘K / Ctrl+K)",
      cmd_placeholder: "Search files, blocks, views, themes, or actions…",
      cmd_empty: "No matching files or commands",
      cmd_group_files: "Project Files",
      cmd_group_outline: "Document Blocks",
      cmd_group_views: "Workspace Views",
      cmd_group_actions: "Quick Actions",
      cmd_group_themes: "Switch Theme",
      cmd_hint_nav: "↑↓ Navigate · ↵ Run · Esc Close",
      sc_cmd: "Palette",
      upd_section_title: "Software Updates",
      upd_auto_check: "Check automatically",
      upd_auto_check_sub: "Silently check GitHub Releases on launch",
      upd_auto_download: "Auto-download updates",
      upd_auto_download_sub: "Download & verify installer in background",
      upd_include_pre: "Include pre-releases (Beta / RC)",
      upd_btn_check: "Check Now",
      upd_btn_details: "Details…",
      upd_modal_title: "Software Update",
      upd_current_ver: "Installed",
      upd_latest_ver: "Latest",
      upd_status_idle: "Click to check for new releases",
      upd_status_checking: "Checking for updates…",
      upd_status_up_to_date: "VibeDoc is up to date",
      upd_status_available: "Update v{v} available",
      upd_status_downloading: "Downloading v{v}…",
      upd_status_downloaded: "v{v} ready to install",
      upd_status_error: "Update check or download failed",
      upd_btn_download: "Download Installer",
      upd_btn_cancel: "Cancel Download",
      upd_btn_install: "Open Installer",
      upd_btn_reveal: "Show in Folder",
      upd_btn_release_page: "Release Notes",
      upd_btn_skip: "Skip Version",
      upd_sha_verified: "SHA-256 Verified",
      upd_sha_unverified: "SHA-256 Computed",
      upd_notes_title: "Release Notes",
      upd_notes_empty: "No release notes included. View details on GitHub Releases.",
      upd_pill_available: "Update v{v}",
      upd_pill_downloading: "Updating {p}%",
      upd_pill_ready: "Install v{v}",
      menu_file: "File",
      menu_edit: "Edit",
      menu_view: "View",
      menu_window: "Window",
      menu_help: "Help",
      menu_settings: "Settings",
      settings_title: "Settings",
      settings_open_full: "All Settings…",
      settings_nav_general: "General",
      settings_nav_appearance: "Appearance",
      settings_nav_editor: "Editor & Layout",
      settings_nav_updates: "Updates",
      settings_nav_shortcuts: "Shortcuts & About",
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
 * 兼容所有历史内置主题与 localStorage 自定义主题格式。
 */
window.VibeThemeRegistry = (function () {
  const STORAGE_THEME = "vibedoc_theme";
  const STORAGE_CUSTOM = "vibedoc_custom_themes";
  const DEFAULT_THEME = "vibedoc-light";

  const themes = new Map();
  let currentThemeId = null;
  let appliedKeys = [];

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } },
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

  function isSafeHttpsFontUrl(raw) {
    if (typeof raw !== "string") return false;
    const trimmed = raw.trim();
    if (!trimmed || /[\r\n\s]/.test(trimmed)) return false;
    if (typeof URL === "function") {
      try {
        const u = new URL(trimmed);
        return u.protocol === "https:" && Boolean(u.hostname);
      } catch (_e) {
        return false;
      }
    }
    return /^https:\/\/[^/?#]+\S*$/i.test(trimmed);
  }

  function setFonts(urls) {
    const safeUrls = (Array.isArray(urls) ? urls : []).filter(isSafeHttpsFontUrl);
    document.querySelectorAll("link[data-vibe-theme-font]").forEach((el) => {
      if (!safeUrls.includes(el.href)) el.remove();
    });
    safeUrls.forEach((url) => {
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

  function toggleMode() {
    const cur = resolve(currentThemeId || DEFAULT_THEME);
    const isDark = cur && cur.mode === "dark";
    const pairs = {
      "vibedoc-light": "vibedoc-dark",
      "vibedoc-dark": "vibedoc-light",
      "claude": "claude-dark",
      "claude-dark": "claude",
      "macos-native": "slate-dark",
      "paper-light": "slate-dark",
      "warm-sepia": "claude-dark",
      "slate-dark": "macos-native",
      "ink-paper": "ink-night",
      "ink-night": "ink-paper",
      "celadon": "pine-night",
      "pine-night": "celadon",
      "sakura": "sakura-night",
      "sakura-night": "sakura",
      "contrast-light": "contrast-dark",
      "contrast-dark": "contrast-light",
    };
    const next = pairs[currentThemeId] || (isDark ? "vibedoc-light" : "vibedoc-dark");
    apply(next);
    return next;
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

  function inspectThemeImport(json) {
    const cfg = typeof json === "string" ? JSON.parse(json) : json;
    if (!cfg || typeof cfg !== "object" || !cfg.id) {
      throw new Error("Theme JSON must contain an id");
    }
    const cssText = typeof cfg.css === "string" ? cfg.css.trim() : "";
    const rawFonts = Array.isArray(cfg.fonts) ? cfg.fonts : [];
    const fonts = [];
    const invalidFonts = [];
    rawFonts.forEach((u) => {
      if (isSafeHttpsFontUrl(u)) fonts.push(String(u).trim());
      else invalidFonts.push(String(u));
    });
    return {
      cfg,
      hasCss: cssText.length > 0,
      cssText,
      fonts,
      invalidFonts,
    };
  }

  function importTheme(json) {
    const info = inspectThemeImport(json);
    if (info.invalidFonts.length > 0) {
      throw new Error(`Font URLs must use https:// (rejected: ${info.invalidFonts[0]})`);
    }
    const cfg = Object.assign({}, info.cfg, { fonts: info.fonts });
    let id = String(cfg.id);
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

  // ---------------------------------------------------------------------------
  // 1. VibeDoc 晴空浅色（默认品牌主题 — Designed for Human & AI）
  // ---------------------------------------------------------------------------
  register("vibedoc-light", {
    nameKey: "theme_vibedoc_light",
    name: "VibeDoc 晴空浅色",
    description: "Refined neutral light canvas with calm violet-indigo accent and semantic protocol clarity.",
    mode: "light",
    variables: {
      "--font-sans": '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
      "--font-heading": '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", "Inter", "PingFang SC", "Microsoft YaHei", sans-serif',
      "--font-reading": '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
      "--font-mono": '"JetBrains Mono", "SF Mono", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace',
      "--font-size-base": "14px",
      "--radius-xs": "4px",
      "--radius-sm": "6px",
      "--radius-md": "8px",
      "--radius-lg": "12px",
      "--bg-app": "#f7f7f5",
      "--bg-surface": "#ffffff",
      "--bg-elevated": "#ffffff",
      "--sidebar-bg": "#f1f2f0",
      "--topbar-bg": "#f7f7f5",
      "--statusbar-bg": "#f1f2f0",
      "--bg-muted": "#eaeae7",
      "--bg-code": "#f4f4f2",
      "--border-color": "#e2e3e6",
      "--border-subtle": "#ebecee",
      "--border-strong": "#cdd0d7",
      "--text-main": "#292a30",
      "--text-secondary": "#565a64",
      "--text-muted": "#737780",
      "--accent-primary": "#7868bd",
      "--accent-solid": "#6c5cb3",
      "--accent-hover": "#5e4ea6",
      "--accent-soft": "rgba(120, 104, 189, 0.11)",
      "--accent-border": "rgba(120, 104, 189, 0.32)",
      "--text-on-accent": "#ffffff",
      "--shadow-sm": "0 1px 2px rgba(20, 22, 28, 0.05), 0 0 0 0.5px rgba(20, 22, 28, 0.04)",
      "--shadow-md": "0 4px 14px rgba(20, 22, 28, 0.07), 0 1px 3px rgba(20, 22, 28, 0.04)",
      "--shadow-lg": "0 18px 46px rgba(20, 22, 28, 0.14), 0 0 0 0.5px rgba(20, 22, 28, 0.06)",
      "--overlay-bg": "rgba(23, 24, 28, 0.36)",
      // @AI:* Semantic Tokens (LOCK Amber / EDIT Green / SKIP Gray / CONSTRAINT Purple / CONTEXT Blue)
      "--lock-bg": "rgba(217, 119, 6, 0.055)",
      "--lock-border": "#d97706",
      "--lock-badge": "#b45309",
      "--lock-tint": "rgba(217, 119, 6, 0.13)",
      "--edit-bg": "rgba(27, 138, 90, 0.055)",
      "--edit-border": "#1e9260",
      "--edit-badge": "#16794f",
      "--edit-tint": "rgba(27, 138, 90, 0.13)",
      "--skip-bg": "rgba(115, 119, 128, 0.055)",
      "--skip-border": "#989da6",
      "--skip-badge": "#5f646e",
      "--skip-tint": "rgba(115, 119, 128, 0.13)",
      "--constraint-bg": "rgba(120, 104, 189, 0.065)",
      "--constraint-border": "#7868bd",
      "--constraint-badge": "#604fa8",
      "--constraint-tint": "rgba(120, 104, 189, 0.14)",
      "--context-bg": "rgba(45, 111, 212, 0.055)",
      "--context-border": "#3b7be0",
      "--context-badge": "#2563c7",
      "--context-tint": "rgba(45, 111, 212, 0.12)",
      "--status-pass": "#16794f",
      "--status-fail": "#c83349",
      "--status-warn": "#b45309",
      "--important-color": "#7868bd",
      "--important-bg": "rgba(120, 104, 189, 0.08)",
    },
  });

  // ---------------------------------------------------------------------------
  // 2. VibeDoc 曜石深色（品牌深色主题 — Linear / Cursor 级克制深色）
  // ---------------------------------------------------------------------------
  register("vibedoc-dark", {
    nameKey: "theme_vibedoc_dark",
    name: "VibeDoc 曜石深色",
    description: "Low-glare obsidian workspace with calibrated contrast and luminous violet accent.",
    extends: "vibedoc-light",
    mode: "dark",
    variables: {
      "--bg-app": "#17181c",
      "--bg-surface": "#25262c",
      "--bg-elevated": "#2b2d35",
      "--sidebar-bg": "#1c1e23",
      "--topbar-bg": "#17181c",
      "--statusbar-bg": "#17181c",
      "--bg-muted": "#2c2e36",
      "--bg-code": "#1a1b20",
      "--border-color": "#34363d",
      "--border-subtle": "#292b32",
      "--border-strong": "#464954",
      "--text-main": "#e8e9ed",
      "--text-secondary": "#b4b9c4",
      "--text-muted": "#9299a4",
      "--accent-primary": "#9385d5",
      "--accent-solid": "#7564c0",
      "--accent-hover": "#a699e0",
      "--accent-soft": "rgba(147, 133, 213, 0.16)",
      "--accent-border": "rgba(147, 133, 213, 0.36)",
      "--text-on-accent": "#ffffff",
      "--shadow-sm": "0 1px 3px rgba(0, 0, 0, 0.32), 0 0 0 0.5px rgba(255, 255, 255, 0.05)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.38), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--shadow-lg": "0 22px 54px rgba(0, 0, 0, 0.56), 0 0 0 0.5px rgba(255, 255, 255, 0.08)",
      "--overlay-bg": "rgba(10, 11, 14, 0.62)",
      "--lock-bg": "rgba(245, 158, 11, 0.075)",
      "--lock-border": "#e5a032",
      "--lock-badge": "#f0b44c",
      "--lock-tint": "rgba(245, 158, 11, 0.16)",
      "--edit-bg": "rgba(61, 182, 126, 0.075)",
      "--edit-border": "#3db67e",
      "--edit-badge": "#5cd099",
      "--edit-tint": "rgba(61, 182, 126, 0.16)",
      "--skip-bg": "rgba(146, 153, 164, 0.07)",
      "--skip-border": "#6e7480",
      "--skip-badge": "#a8afb9",
      "--skip-tint": "rgba(146, 153, 164, 0.15)",
      "--constraint-bg": "rgba(147, 133, 213, 0.09)",
      "--constraint-border": "#9385d5",
      "--constraint-badge": "#b3a6ea",
      "--constraint-tint": "rgba(147, 133, 213, 0.18)",
      "--context-bg": "rgba(94, 155, 240, 0.08)",
      "--context-border": "#5e9bf0",
      "--context-badge": "#82b6f7",
      "--context-tint": "rgba(94, 155, 240, 0.16)",
      "--status-pass": "#54c68e",
      "--status-fail": "#f06d7d",
      "--status-warn": "#ebb04d",
      "--important-color": "#b0a3e6",
      "--important-bg": "rgba(147, 133, 213, 0.12)",
    },
  });

  // ---------------------------------------------------------------------------
  // 3. MacBook 原生清透主题（保留兼容）
  // ---------------------------------------------------------------------------
  register("macos-native", {
    nameKey: "theme_macos_native",
    name: "MacBook 原生清透",
    mode: "light",
    variables: {
      "--bg-app": "#f5f5f7",
      "--bg-surface": "#ffffff",
      "--sidebar-bg": "#f0f0f3",
      "--topbar-bg": "#f5f5f7",
      "--statusbar-bg": "#f0f0f3",
      "--bg-muted": "#ebebf0",
      "--bg-code": "#f5f5f7",
      "--text-main": "#1d1d1f",
      "--text-secondary": "#515154",
      "--text-muted": "#86868b",
      "--border-color": "#d8d8de",
      "--border-strong": "#c4c4cc",
      "--accent-primary": "#0071e3",
      "--accent-solid": "#0071e3",
      "--accent-hover": "#0060c2",
      "--accent-soft": "rgba(0, 113, 227, 0.11)",
      "--lock-bg": "rgba(217, 119, 6, 0.06)",
      "--lock-border": "#d97706",
      "--lock-badge": "#b45309",
      "--edit-bg": "rgba(36, 138, 61, 0.06)",
      "--edit-border": "#248a3d",
      "--edit-badge": "#1e7e34",
      "--skip-bg": "#f5f5f7",
      "--skip-border": "#a1a1a6",
      "--skip-badge": "#6e6e73",
      "--constraint-bg": "rgba(137, 68, 171, 0.06)",
      "--constraint-border": "#8944ab",
      "--constraint-badge": "#7a389b",
      "--context-bg": "rgba(0, 113, 227, 0.055)",
      "--context-border": "#0071e3",
      "--context-badge": "#0066cc",
    },
  });

  // ---------------------------------------------------------------------------
  // 4. 极简纸白主题（保留兼容）
  // ---------------------------------------------------------------------------
  register("paper-light", {
    nameKey: "theme_paper_light",
    name: "极简纸白",
    mode: "light",
    variables: {
      "--bg-app": "#f7f7f5",
      "--bg-surface": "#ffffff",
      "--sidebar-bg": "#f2f2ee",
      "--topbar-bg": "#f7f7f5",
      "--statusbar-bg": "#f2f2ee",
      "--bg-muted": "#f0f0ec",
      "--bg-code": "#f4f5f7",
      "--text-main": "#1f2328",
      "--text-secondary": "#57606a",
      "--text-muted": "#8c959f",
      "--border-color": "#e1e4e8",
      "--border-strong": "#cdd2d8",
      "--accent-primary": "#2563eb",
      "--accent-solid": "#2563eb",
      "--accent-hover": "#1d4ed8",
      "--accent-soft": "rgba(37, 99, 235, 0.10)",
      "--lock-bg": "rgba(217, 119, 6, 0.06)",
      "--lock-border": "#d97706",
      "--lock-badge": "#b45309",
      "--edit-bg": "rgba(22, 163, 74, 0.06)",
      "--edit-border": "#16a34a",
      "--edit-badge": "#15803d",
      "--skip-bg": "#f6f8fa",
      "--skip-border": "#9ca3af",
      "--skip-badge": "#6b7280",
      "--constraint-bg": "rgba(147, 51, 234, 0.06)",
      "--constraint-border": "#9333ea",
      "--constraint-badge": "#7e22ce",
      "--context-bg": "rgba(37, 99, 235, 0.055)",
      "--context-border": "#2563eb",
      "--context-badge": "#1d4ed8",
    },
  });

  // ---------------------------------------------------------------------------
  // 5. Mac 暗夜深空主题（补全深色变量，修复对比度）
  // ---------------------------------------------------------------------------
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
      "--bg-surface": "#28282b",
      "--sidebar-bg": "#212124",
      "--topbar-bg": "#1c1c1e",
      "--statusbar-bg": "#1c1c1e",
      "--bg-muted": "#343438",
      "--bg-code": "#161618",
      "--text-main": "#f5f5f7",
      "--text-secondary": "#b2b2b8",
      "--text-muted": "#8e8e93",
      "--border-color": "#38383c",
      "--border-strong": "#4c4c52",
      "--accent-primary": "#0a84ff",
      "--accent-solid": "#0a84ff",
      "--accent-hover": "#409cff",
      "--accent-soft": "rgba(10, 132, 255, 0.16)",
      "--lock-bg": "rgba(255, 159, 10, 0.09)",
      "--lock-border": "#ff9f0a",
      "--lock-badge": "#ffb340",
      "--edit-bg": "rgba(48, 209, 88, 0.09)",
      "--edit-border": "#30d158",
      "--edit-badge": "#5ce07d",
      "--skip-bg": "rgba(142, 142, 147, 0.09)",
      "--skip-border": "#6e6e73",
      "--skip-badge": "#aeaeb2",
      "--constraint-bg": "rgba(191, 90, 242, 0.1)",
      "--constraint-border": "#bf5af2",
      "--constraint-badge": "#d48cf7",
      "--context-bg": "rgba(10, 132, 255, 0.1)",
      "--context-border": "#0a84ff",
      "--context-badge": "#5ac8fa",
      "--status-pass": "#30d158",
      "--status-fail": "#ff453a",
      "--status-warn": "#ff9f0a",
    },
  });

  // ---------------------------------------------------------------------------
  // 6. 羊皮纸暖色主题（保留兼容）
  // ---------------------------------------------------------------------------
  register("warm-sepia", {
    nameKey: "theme_warm_sepia",
    name: "羊皮纸暖色",
    mode: "light",
    variables: {
      "--bg-app": "#f4ecd8",
      "--bg-surface": "#fbf6e9",
      "--sidebar-bg": "#efe5ce",
      "--topbar-bg": "#f4ecd8",
      "--statusbar-bg": "#efe5ce",
      "--bg-muted": "#ece2c8",
      "--bg-code": "#f0e6cc",
      "--text-main": "#2c241b",
      "--text-secondary": "#5c4f3d",
      "--text-muted": "#8a7963",
      "--border-color": "#dcd0b4",
      "--border-strong": "#c8b998",
      "--accent-primary": "#b45309",
      "--accent-solid": "#b45309",
      "--accent-hover": "#92400e",
      "--accent-soft": "rgba(180, 83, 9, 0.11)",
      "--lock-bg": "rgba(194, 65, 12, 0.07)",
      "--lock-border": "#c2410c",
      "--lock-badge": "#9a3412",
      "--edit-bg": "rgba(21, 128, 61, 0.07)",
      "--edit-border": "#15803d",
      "--edit-badge": "#166534",
      "--skip-bg": "#f2ead7",
      "--skip-border": "#a1947c",
      "--skip-badge": "#6e624e",
      "--constraint-bg": "rgba(126, 34, 206, 0.07)",
      "--constraint-border": "#7e22ce",
      "--constraint-badge": "#6b21a8",
      "--context-bg": "rgba(3, 105, 161, 0.07)",
      "--context-border": "#0369a1",
      "--context-badge": "#075985",
    },
  });

  // ---------------------------------------------------------------------------
  // 7. Claude 暖白主题（保留兼容，修复覆盖冲突）
  // ---------------------------------------------------------------------------
  register("claude", {
    nameKey: "theme_claude",
    name: "Claude 暖白",
    description: "Warm ivory paper, terracotta accent, serif reading typography.",
    mode: "light",
    variables: {
      "--font-sans": 'ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
      "--font-serif": '"Tiempos Text", "Source Serif 4", "Iowan Old Style", Georgia, "Songti SC", "Noto Serif SC", serif',
      "--font-heading": "var(--font-serif)",
      "--font-reading": "var(--font-serif)",
      "--font-mono": '"JetBrains Mono", "SF Mono", SFMono-Regular, Menlo, Consolas, monospace',
      "--font-size-base": "14px",
      "--radius-xs": "4px",
      "--radius-sm": "6px",
      "--radius-md": "10px",
      "--radius-lg": "14px",
      "--bg-app": "#faf9f5",
      "--bg-surface": "#ffffff",
      "--sidebar-bg": "#f5f4ed",
      "--topbar-bg": "#faf9f5",
      "--statusbar-bg": "#f5f4ed",
      "--bg-muted": "#f0eee6",
      "--bg-code": "#f5f4ed",
      "--border-color": "#e8e6dc",
      "--border-strong": "#d6d3c7",
      "--text-main": "#141413",
      "--text-secondary": "#3d3d3a",
      "--text-muted": "#7d7b74",
      "--accent-primary": "#c96442",
      "--accent-solid": "#c96442",
      "--accent-hover": "#b4583a",
      "--accent-soft": "rgba(201, 100, 66, 0.12)",
      "--text-on-accent": "#ffffff",
      "--shadow-sm": "0 1px 2px rgba(20, 20, 19, 0.04), 0 0 0 0.5px rgba(20, 20, 19, 0.04)",
      "--shadow-md": "0 4px 16px rgba(20, 20, 19, 0.06)",
      "--shadow-lg": "0 24px 60px rgba(20, 20, 19, 0.16), 0 0 0 0.5px rgba(20, 20, 19, 0.08)",
      "--overlay-bg": "rgba(31, 30, 29, 0.28)",
      "--lock-bg": "rgba(184, 115, 38, 0.07)",
      "--lock-border": "#c27a2c",
      "--lock-badge": "#9e5f1a",
      "--edit-bg": "rgba(92, 124, 76, 0.07)",
      "--edit-border": "#6f8f5e",
      "--edit-badge": "#527044",
      "--skip-bg": "#f5f4ed",
      "--skip-border": "#b7b5a9",
      "--skip-badge": "#7a786e",
      "--constraint-bg": "rgba(138, 106, 168, 0.07)",
      "--constraint-border": "#8a6aa8",
      "--constraint-badge": "#77589a",
      "--context-bg": "rgba(74, 111, 143, 0.07)",
      "--context-border": "#5882a8",
      "--context-badge": "#436b8f",
      "--lang-py": "#4a6f8f",
      "--lang-js": "#c08a2e",
      "--lang-js-kw": "#a9761f",
      "--status-pass": "#5c7c4c",
      "--status-fail": "#b04a3f",
      "--mark-bg": "rgba(217, 119, 87, 0.18)",
      "--important-color": "#77589a",
      "--important-bg": "rgba(138, 106, 168, 0.08)",
    },
    css: `
.brand-title { font-family: var(--font-heading); font-weight: 600; }
.md-heading { font-family: var(--font-heading); font-weight: 500; }
.md-para, .md-list, .md-ol-body { font-family: var(--font-reading); }
`,
  });

  // ---------------------------------------------------------------------------
  // 8. Claude 夜读主题（保留兼容）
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
      "--statusbar-bg": "#1f1e1d",
      "--bg-muted": "#3a3a37",
      "--bg-code": "#1f1e1d",
      "--border-color": "#3f3e3a",
      "--border-strong": "#57564f",
      "--text-main": "#faf9f5",
      "--text-secondary": "#c2c0b6",
      "--text-muted": "#9c9a92",
      "--accent-primary": "#d97757",
      "--accent-solid": "#c96442",
      "--accent-hover": "#e58b6d",
      "--accent-soft": "rgba(217, 119, 87, 0.16)",
      "--text-on-accent": "#ffffff",
      "--shadow-sm": "0 1px 2px rgba(0, 0, 0, 0.25)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.35)",
      "--shadow-lg": "0 24px 60px rgba(0, 0, 0, 0.55), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--overlay-bg": "rgba(10, 10, 9, 0.55)",
      "--lock-bg": "rgba(219, 154, 72, 0.10)",
      "--lock-border": "#db9a48",
      "--lock-badge": "#e6b065",
      "--edit-bg": "rgba(140, 176, 120, 0.11)",
      "--edit-border": "#8cb078",
      "--edit-badge": "#a5c792",
      "--skip-bg": "rgba(156, 154, 146, 0.09)",
      "--skip-border": "#6b6a64",
      "--skip-badge": "#b0aea6",
      "--constraint-bg": "rgba(169, 140, 200, 0.11)",
      "--constraint-border": "#a98cc8",
      "--constraint-badge": "#c3a9df",
      "--context-bg": "rgba(127, 163, 196, 0.11)",
      "--context-border": "#7fa3c4",
      "--context-badge": "#9dbdd9",
      "--lang-py": "#7fa3c4",
      "--lang-js": "#d9a94e",
      "--lang-js-kw": "#e0b25c",
      "--status-pass": "#8cb078",
      "--status-fail": "#e07a6f",
      "--mark-bg": "rgba(217, 119, 87, 0.28)",
      "--important-color": "#b79ad3",
      "--important-bg": "rgba(169, 140, 200, 0.1)",
    },
  });

  // >>> extra-themes:begin (generated by tools/gen_themes.py — edit palettes there and re-run, not here)
  // ---------------------------------------------------------------------------
  // 9. 水墨宣纸 · Ink & Paper
  // ---------------------------------------------------------------------------
  register("ink-paper", {
    nameKey: "theme_ink_paper",
    name: "水墨宣纸",
    description: "Rice-paper canvas, ink-black type, vermilion seal accent and serif reading.",
    mode: "light",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-serif": "\"Iowan Old Style\", \"Source Serif 4\", Georgia, \"Songti SC\", \"STSong\", \"Noto Serif SC\", \"Source Han Serif SC\", SimSun, serif",
      "--font-heading": "var(--font-serif)",
      "--font-reading": "var(--font-serif)",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "2px",
      "--radius-sm": "4px",
      "--radius-md": "6px",
      "--radius-lg": "9px",
      "--radius-xl": "12px",
      "--bg-app": "#f6f4ef",
      "--bg-surface": "#fdfcf9",
      "--bg-elevated": "#ffffff",
      "--sidebar-bg": "#efece5",
      "--topbar-bg": "#f6f4ef",
      "--statusbar-bg": "#efece5",
      "--bg-muted": "#e9e5dc",
      "--bg-code": "#f3f0e9",
      "--border-color": "#e0dacd",
      "--border-subtle": "#ebe7de",
      "--border-strong": "#c7bfb0",
      "--text-main": "#1c1b19",
      "--text-secondary": "#47443d",
      "--text-muted": "#67635a",
      "--bg-hover": "rgba(28, 27, 25, 0.05)",
      "--bg-active": "rgba(168, 49, 36, 0.1)",
      "--accent-primary": "#a83124",
      "--accent-solid": "#a12f24",
      "--accent-hover": "#87271d",
      "--accent-soft": "rgba(168, 49, 36, 0.11)",
      "--accent-border": "rgba(168, 49, 36, 0.32)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(168, 49, 36, 0.3)",
      "--shadow-xs": "0 1px 1px rgba(42, 33, 24, 0.04)",
      "--shadow-sm": "0 1px 2px rgba(42, 33, 24, 0.05), 0 0 0 0.5px rgba(42, 33, 24, 0.05)",
      "--shadow-md": "0 4px 14px rgba(42, 33, 24, 0.07), 0 1px 3px rgba(42, 33, 24, 0.04)",
      "--shadow-lg": "0 18px 46px rgba(42, 33, 24, 0.14), 0 0 0 0.5px rgba(42, 33, 24, 0.06)",
      "--shadow-card": "0 3px 12px rgba(42, 33, 24, 0.06)",
      "--overlay-bg": "rgba(42, 33, 24, 0.34)",
      "--lock-bg": "rgba(176, 108, 28, 0.06)",
      "--lock-border": "#b06c1c",
      "--lock-badge": "#87500e",
      "--lock-tint": "rgba(176, 108, 28, 0.13)",
      "--edit-bg": "rgba(63, 127, 91, 0.06)",
      "--edit-border": "#3f7f5b",
      "--edit-badge": "#2b6143",
      "--edit-tint": "rgba(63, 127, 91, 0.13)",
      "--skip-bg": "rgba(163, 158, 147, 0.06)",
      "--skip-border": "#a39e93",
      "--skip-badge": "#5e5a51",
      "--skip-tint": "rgba(163, 158, 147, 0.13)",
      "--constraint-bg": "rgba(111, 91, 145, 0.06)",
      "--constraint-border": "#6f5b91",
      "--constraint-badge": "#56467a",
      "--constraint-tint": "rgba(111, 91, 145, 0.13)",
      "--context-bg": "rgba(64, 112, 143, 0.06)",
      "--context-border": "#40708f",
      "--context-badge": "#2d5672",
      "--context-tint": "rgba(64, 112, 143, 0.13)",
      "--status-pass": "#2b6643",
      "--status-pass-bg": "rgba(43, 102, 67, 0.09)",
      "--status-pass-border": "rgba(43, 102, 67, 0.28)",
      "--status-warn": "#87500e",
      "--status-warn-bg": "rgba(135, 80, 14, 0.09)",
      "--status-warn-border": "rgba(135, 80, 14, 0.28)",
      "--status-fail": "#aa2f25",
      "--status-fail-bg": "rgba(170, 47, 37, 0.09)",
      "--status-fail-border": "rgba(170, 47, 37, 0.28)",
      "--diff-add-bg": "rgba(43, 102, 67, 0.1)",
      "--diff-add-gutter": "rgba(43, 102, 67, 0.18)",
      "--diff-add-text": "#22633c",
      "--diff-del-bg": "rgba(170, 47, 37, 0.09)",
      "--diff-del-gutter": "rgba(170, 47, 37, 0.17)",
      "--diff-del-text": "#9e281f",
      "--diff-hunk-bg": "rgba(168, 49, 36, 0.07)",
      "--diff-hunk-text": "#56467a",
      "--code-kw": "#9b2f24",
      "--code-fn": "#2d5672",
      "--code-str": "#3a6634",
      "--code-num": "#8f5310",
      "--code-type": "#2a6662",
      "--code-tag": "#a3392a",
      "--code-attr": "#654a87",
      "--code-prop": "#2c5a82",
      "--code-comment": "#6f6a60",
      "--mark-bg": "rgba(212, 160, 23, 0.22)",
      "--important-color": "#a83124",
      "--important-bg": "rgba(168, 49, 36, 0.08)",
    },
    css: `
.brand-title { font-family: var(--font-heading); font-weight: 600; letter-spacing: 0.01em; }
.md-heading { font-family: var(--font-heading); font-weight: 600; }
.md-para, .md-list, .md-ol-body { font-family: var(--font-reading); }
`,
  });

  // ---------------------------------------------------------------------------
  // 10. 墨夜朱砂 · Ink Night
  // ---------------------------------------------------------------------------
  register("ink-night", {
    nameKey: "theme_ink_night",
    name: "墨夜朱砂",
    description: "Warm ink-black workspace with paper-tone type and luminous vermilion accent.",
    mode: "dark",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-serif": "\"Iowan Old Style\", \"Source Serif 4\", Georgia, \"Songti SC\", \"STSong\", \"Noto Serif SC\", \"Source Han Serif SC\", SimSun, serif",
      "--font-heading": "var(--font-serif)",
      "--font-reading": "var(--font-serif)",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "2px",
      "--radius-sm": "4px",
      "--radius-md": "6px",
      "--radius-lg": "9px",
      "--radius-xl": "12px",
      "--bg-app": "#151413",
      "--bg-surface": "#1f1d1b",
      "--bg-elevated": "#272522",
      "--sidebar-bg": "#191817",
      "--topbar-bg": "#151413",
      "--statusbar-bg": "#121110",
      "--bg-muted": "#2b2926",
      "--bg-code": "#131211",
      "--border-color": "#35322d",
      "--border-subtle": "#2a2724",
      "--border-strong": "#4a4640",
      "--text-main": "#ede8dd",
      "--text-secondary": "#c2bbad",
      "--text-muted": "#9d9688",
      "--bg-hover": "rgba(237, 232, 221, 0.07)",
      "--bg-active": "rgba(230, 109, 89, 0.16)",
      "--accent-primary": "#e66d59",
      "--accent-solid": "#b3362a",
      "--accent-hover": "#ef8775",
      "--accent-soft": "rgba(230, 109, 89, 0.16)",
      "--accent-border": "rgba(230, 109, 89, 0.38)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(230, 109, 89, 0.38)",
      "--shadow-xs": "0 1px 2px rgba(0, 0, 0, 0.3)",
      "--shadow-sm": "0 1px 3px rgba(0, 0, 0, 0.34), 0 0 0 0.5px rgba(255, 255, 255, 0.05)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.4), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--shadow-lg": "0 22px 54px rgba(0, 0, 0, 0.58), 0 0 0 0.5px rgba(255, 255, 255, 0.08)",
      "--shadow-card": "0 4px 16px rgba(0, 0, 0, 0.36)",
      "--overlay-bg": "rgba(0, 0, 0, 0.66)",
      "--lock-bg": "rgba(214, 154, 76, 0.085)",
      "--lock-border": "#d69a4c",
      "--lock-badge": "#e9b670",
      "--lock-tint": "rgba(214, 154, 76, 0.17)",
      "--edit-bg": "rgba(95, 174, 128, 0.085)",
      "--edit-border": "#5fae80",
      "--edit-badge": "#86cba1",
      "--edit-tint": "rgba(95, 174, 128, 0.17)",
      "--skip-bg": "rgba(111, 106, 97, 0.085)",
      "--skip-border": "#6f6a61",
      "--skip-badge": "#aea798",
      "--skip-tint": "rgba(111, 106, 97, 0.17)",
      "--constraint-bg": "rgba(158, 137, 198, 0.085)",
      "--constraint-border": "#9e89c6",
      "--constraint-badge": "#bdaade",
      "--constraint-tint": "rgba(158, 137, 198, 0.17)",
      "--context-bg": "rgba(111, 157, 194, 0.085)",
      "--context-border": "#6f9dc2",
      "--context-badge": "#98bcda",
      "--context-tint": "rgba(111, 157, 194, 0.17)",
      "--status-pass": "#72c495",
      "--status-pass-bg": "rgba(114, 196, 149, 0.12)",
      "--status-pass-border": "rgba(114, 196, 149, 0.32)",
      "--status-warn": "#e4b062",
      "--status-warn-bg": "rgba(228, 176, 98, 0.12)",
      "--status-warn-border": "rgba(228, 176, 98, 0.32)",
      "--status-fail": "#f2826f",
      "--status-fail-bg": "rgba(242, 130, 111, 0.12)",
      "--status-fail-border": "rgba(242, 130, 111, 0.32)",
      "--diff-add-bg": "rgba(114, 196, 149, 0.14)",
      "--diff-add-gutter": "rgba(114, 196, 149, 0.26)",
      "--diff-add-text": "#8fd6aa",
      "--diff-del-bg": "rgba(242, 130, 111, 0.14)",
      "--diff-del-gutter": "rgba(242, 130, 111, 0.26)",
      "--diff-del-text": "#f7a093",
      "--diff-hunk-bg": "rgba(230, 109, 89, 0.12)",
      "--diff-hunk-text": "#c4b3e4",
      "--code-kw": "#ef917f",
      "--code-fn": "#93b9da",
      "--code-str": "#a3d19f",
      "--code-num": "#e5b06c",
      "--code-type": "#7fc6bf",
      "--code-tag": "#f09479",
      "--code-attr": "#bfa9e1",
      "--code-prop": "#97bce4",
      "--code-comment": "#8b8478",
      "--mark-bg": "rgba(228, 176, 98, 0.26)",
      "--important-color": "#ef8775",
      "--important-bg": "rgba(239, 135, 117, 0.12)",
    },
    css: `
.brand-title { font-family: var(--font-heading); font-weight: 600; letter-spacing: 0.01em; }
.md-heading { font-family: var(--font-heading); font-weight: 600; }
.md-para, .md-list, .md-ol-body { font-family: var(--font-reading); }
`,
  });

  // ---------------------------------------------------------------------------
  // 11. 青瓷 · Celadon
  // ---------------------------------------------------------------------------
  register("celadon", {
    nameKey: "theme_celadon",
    name: "青瓷",
    description: "Pale jade glaze with deep teal accent — a low-glare canvas for long reading sessions.",
    mode: "light",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "4px",
      "--radius-sm": "7px",
      "--radius-md": "10px",
      "--radius-lg": "14px",
      "--radius-xl": "16px",
      "--bg-app": "#edf2ee",
      "--bg-surface": "#f8fbf8",
      "--bg-elevated": "#ffffff",
      "--sidebar-bg": "#e5ede7",
      "--topbar-bg": "#edf2ee",
      "--statusbar-bg": "#e5ede7",
      "--bg-muted": "#dde7e0",
      "--bg-code": "#ecf2ee",
      "--border-color": "#d2ddd5",
      "--border-subtle": "#dfe7e1",
      "--border-strong": "#b5c6ba",
      "--text-main": "#1c2924",
      "--text-secondary": "#40514a",
      "--text-muted": "#56675f",
      "--bg-hover": "rgba(28, 41, 36, 0.05)",
      "--bg-active": "rgba(27, 101, 89, 0.1)",
      "--accent-primary": "#1b6559",
      "--accent-solid": "#1d675c",
      "--accent-hover": "#15534a",
      "--accent-soft": "rgba(27, 101, 89, 0.11)",
      "--accent-border": "rgba(27, 101, 89, 0.32)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(27, 101, 89, 0.3)",
      "--shadow-xs": "0 1px 1px rgba(22, 48, 42, 0.04)",
      "--shadow-sm": "0 1px 2px rgba(22, 48, 42, 0.05), 0 0 0 0.5px rgba(22, 48, 42, 0.05)",
      "--shadow-md": "0 4px 14px rgba(22, 48, 42, 0.07), 0 1px 3px rgba(22, 48, 42, 0.04)",
      "--shadow-lg": "0 18px 46px rgba(22, 48, 42, 0.14), 0 0 0 0.5px rgba(22, 48, 42, 0.06)",
      "--shadow-card": "0 3px 12px rgba(22, 48, 42, 0.06)",
      "--overlay-bg": "rgba(22, 48, 42, 0.34)",
      "--lock-bg": "rgba(189, 122, 34, 0.06)",
      "--lock-border": "#bd7a22",
      "--lock-badge": "#8a5410",
      "--lock-tint": "rgba(189, 122, 34, 0.13)",
      "--edit-bg": "rgba(47, 138, 85, 0.06)",
      "--edit-border": "#2f8a55",
      "--edit-badge": "#1f6640",
      "--edit-tint": "rgba(47, 138, 85, 0.13)",
      "--skip-bg": "rgba(151, 164, 156, 0.06)",
      "--skip-border": "#97a49c",
      "--skip-badge": "#55625b",
      "--skip-tint": "rgba(151, 164, 156, 0.13)",
      "--constraint-bg": "rgba(120, 97, 174, 0.06)",
      "--constraint-border": "#7861ae",
      "--constraint-badge": "#5b4791",
      "--constraint-tint": "rgba(120, 97, 174, 0.13)",
      "--context-bg": "rgba(56, 118, 178, 0.06)",
      "--context-border": "#3876b2",
      "--context-badge": "#275d94",
      "--context-tint": "rgba(56, 118, 178, 0.13)",
      "--status-pass": "#1f6a3b",
      "--status-pass-bg": "rgba(31, 106, 59, 0.09)",
      "--status-pass-border": "rgba(31, 106, 59, 0.28)",
      "--status-warn": "#8a5410",
      "--status-warn-bg": "rgba(138, 84, 16, 0.09)",
      "--status-warn-border": "rgba(138, 84, 16, 0.28)",
      "--status-fail": "#b0303d",
      "--status-fail-bg": "rgba(176, 48, 61, 0.09)",
      "--status-fail-border": "rgba(176, 48, 61, 0.28)",
      "--diff-add-bg": "rgba(31, 106, 59, 0.1)",
      "--diff-add-gutter": "rgba(31, 106, 59, 0.18)",
      "--diff-add-text": "#1b6237",
      "--diff-del-bg": "rgba(176, 48, 61, 0.09)",
      "--diff-del-gutter": "rgba(176, 48, 61, 0.17)",
      "--diff-del-text": "#a82a37",
      "--diff-hunk-bg": "rgba(27, 101, 89, 0.07)",
      "--diff-hunk-text": "#5b4791",
      "--code-kw": "#86357a",
      "--code-fn": "#215f8a",
      "--code-str": "#2a6e3a",
      "--code-num": "#985410",
      "--code-type": "#1c6a63",
      "--code-tag": "#a8432a",
      "--code-attr": "#664ba2",
      "--code-prop": "#285c97",
      "--code-comment": "#5f6f67",
      "--mark-bg": "rgba(217, 165, 32, 0.22)",
      "--important-color": "#1b6559",
      "--important-bg": "rgba(27, 101, 89, 0.08)",
    },
  });

  // ---------------------------------------------------------------------------
  // 12. 松林夜 · Pine Night
  // ---------------------------------------------------------------------------
  register("pine-night", {
    nameKey: "theme_pine_night",
    name: "松林夜",
    description: "Deep evergreen dark mode with jade accent and soft mint type.",
    mode: "dark",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "4px",
      "--radius-sm": "7px",
      "--radius-md": "10px",
      "--radius-lg": "14px",
      "--radius-xl": "16px",
      "--bg-app": "#121815",
      "--bg-surface": "#1a221e",
      "--bg-elevated": "#212b26",
      "--sidebar-bg": "#151c18",
      "--topbar-bg": "#121815",
      "--statusbar-bg": "#0f1412",
      "--bg-muted": "#26312b",
      "--bg-code": "#0f1412",
      "--border-color": "#2d3933",
      "--border-subtle": "#222b26",
      "--border-strong": "#40504a",
      "--text-main": "#e2ece6",
      "--text-secondary": "#b2c3b9",
      "--text-muted": "#8fa298",
      "--bg-hover": "rgba(226, 236, 230, 0.07)",
      "--bg-active": "rgba(95, 197, 157, 0.16)",
      "--accent-primary": "#5fc59d",
      "--accent-solid": "#21765a",
      "--accent-hover": "#82d6b4",
      "--accent-soft": "rgba(95, 197, 157, 0.16)",
      "--accent-border": "rgba(95, 197, 157, 0.38)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(95, 197, 157, 0.38)",
      "--shadow-xs": "0 1px 2px rgba(0, 0, 0, 0.3)",
      "--shadow-sm": "0 1px 3px rgba(0, 0, 0, 0.34), 0 0 0 0.5px rgba(255, 255, 255, 0.05)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.4), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--shadow-lg": "0 22px 54px rgba(0, 0, 0, 0.58), 0 0 0 0.5px rgba(255, 255, 255, 0.08)",
      "--shadow-card": "0 4px 16px rgba(0, 0, 0, 0.36)",
      "--overlay-bg": "rgba(0, 0, 0, 0.66)",
      "--lock-bg": "rgba(219, 165, 82, 0.085)",
      "--lock-border": "#dba552",
      "--lock-badge": "#ecbe74",
      "--lock-tint": "rgba(219, 165, 82, 0.17)",
      "--edit-bg": "rgba(79, 184, 126, 0.085)",
      "--edit-border": "#4fb87e",
      "--edit-badge": "#7ad3a0",
      "--edit-tint": "rgba(79, 184, 126, 0.17)",
      "--skip-bg": "rgba(102, 116, 108, 0.085)",
      "--skip-border": "#66746c",
      "--skip-badge": "#a6b4ab",
      "--skip-tint": "rgba(102, 116, 108, 0.17)",
      "--constraint-bg": "rgba(166, 143, 213, 0.085)",
      "--constraint-border": "#a68fd5",
      "--constraint-badge": "#c3b0ee",
      "--constraint-tint": "rgba(166, 143, 213, 0.17)",
      "--context-bg": "rgba(105, 166, 214, 0.085)",
      "--context-border": "#69a6d6",
      "--context-badge": "#92c0e6",
      "--context-tint": "rgba(105, 166, 214, 0.17)",
      "--status-pass": "#66cd92",
      "--status-pass-bg": "rgba(102, 205, 146, 0.12)",
      "--status-pass-border": "rgba(102, 205, 146, 0.32)",
      "--status-warn": "#e8b65c",
      "--status-warn-bg": "rgba(232, 182, 92, 0.12)",
      "--status-warn-border": "rgba(232, 182, 92, 0.32)",
      "--status-fail": "#f48682",
      "--status-fail-bg": "rgba(244, 134, 130, 0.12)",
      "--status-fail-border": "rgba(244, 134, 130, 0.32)",
      "--diff-add-bg": "rgba(102, 205, 146, 0.14)",
      "--diff-add-gutter": "rgba(102, 205, 146, 0.26)",
      "--diff-add-text": "#8fe0b0",
      "--diff-del-bg": "rgba(244, 134, 130, 0.14)",
      "--diff-del-gutter": "rgba(244, 134, 130, 0.26)",
      "--diff-del-text": "#f8a3a0",
      "--diff-hunk-bg": "rgba(95, 197, 157, 0.12)",
      "--diff-hunk-text": "#c7b6f0",
      "--code-kw": "#c6a8f0",
      "--code-fn": "#83baea",
      "--code-str": "#93d7a4",
      "--code-num": "#e8b26c",
      "--code-type": "#71d1c4",
      "--code-tag": "#f09576",
      "--code-attr": "#c3aaef",
      "--code-prop": "#8abdef",
      "--code-comment": "#7d8f85",
      "--mark-bg": "rgba(232, 182, 92, 0.26)",
      "--important-color": "#82d6b4",
      "--important-bg": "rgba(130, 214, 180, 0.12)",
    },
  });

  // ---------------------------------------------------------------------------
  // 13. 樱花 · Sakura
  // ---------------------------------------------------------------------------
  register("sakura", {
    nameKey: "theme_sakura",
    name: "樱花",
    description: "Soft blush canvas with rose-plum accent and gently rounded cards.",
    mode: "light",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "5px",
      "--radius-sm": "8px",
      "--radius-md": "12px",
      "--radius-lg": "16px",
      "--radius-xl": "18px",
      "--bg-app": "#fbf4f5",
      "--bg-surface": "#fffafb",
      "--bg-elevated": "#ffffff",
      "--sidebar-bg": "#f6eaed",
      "--topbar-bg": "#fbf4f5",
      "--statusbar-bg": "#f6eaed",
      "--bg-muted": "#f1e2e6",
      "--bg-code": "#f9eff2",
      "--border-color": "#ecd8dd",
      "--border-subtle": "#f3e5e9",
      "--border-strong": "#d9bdc5",
      "--text-main": "#2c2125",
      "--text-secondary": "#58464c",
      "--text-muted": "#735f66",
      "--bg-hover": "rgba(44, 33, 37, 0.05)",
      "--bg-active": "rgba(163, 51, 90, 0.1)",
      "--accent-primary": "#a3335a",
      "--accent-solid": "#a3335a",
      "--accent-hover": "#872a4a",
      "--accent-soft": "rgba(163, 51, 90, 0.11)",
      "--accent-border": "rgba(163, 51, 90, 0.32)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(163, 51, 90, 0.3)",
      "--shadow-xs": "0 1px 1px rgba(58, 24, 36, 0.04)",
      "--shadow-sm": "0 1px 2px rgba(58, 24, 36, 0.05), 0 0 0 0.5px rgba(58, 24, 36, 0.05)",
      "--shadow-md": "0 4px 14px rgba(58, 24, 36, 0.07), 0 1px 3px rgba(58, 24, 36, 0.04)",
      "--shadow-lg": "0 18px 46px rgba(58, 24, 36, 0.14), 0 0 0 0.5px rgba(58, 24, 36, 0.06)",
      "--shadow-card": "0 3px 12px rgba(58, 24, 36, 0.06)",
      "--overlay-bg": "rgba(58, 24, 36, 0.34)",
      "--lock-bg": "rgba(195, 122, 32, 0.06)",
      "--lock-border": "#c37a20",
      "--lock-badge": "#8f550e",
      "--lock-tint": "rgba(195, 122, 32, 0.13)",
      "--edit-bg": "rgba(46, 138, 93, 0.06)",
      "--edit-border": "#2e8a5d",
      "--edit-badge": "#1f6a46",
      "--edit-tint": "rgba(46, 138, 93, 0.13)",
      "--skip-bg": "rgba(170, 153, 159, 0.06)",
      "--skip-border": "#aa999f",
      "--skip-badge": "#665860",
      "--skip-tint": "rgba(170, 153, 159, 0.13)",
      "--constraint-bg": "rgba(138, 91, 181, 0.06)",
      "--constraint-border": "#8a5bb5",
      "--constraint-badge": "#6c4396",
      "--constraint-tint": "rgba(138, 91, 181, 0.13)",
      "--context-bg": "rgba(59, 120, 194, 0.06)",
      "--context-border": "#3b78c2",
      "--context-badge": "#2a5fa2",
      "--context-tint": "rgba(59, 120, 194, 0.13)",
      "--status-pass": "#21704a",
      "--status-pass-bg": "rgba(33, 112, 74, 0.09)",
      "--status-pass-border": "rgba(33, 112, 74, 0.28)",
      "--status-warn": "#8f550e",
      "--status-warn-bg": "rgba(143, 85, 14, 0.09)",
      "--status-warn-border": "rgba(143, 85, 14, 0.28)",
      "--status-fail": "#b82d47",
      "--status-fail-bg": "rgba(184, 45, 71, 0.09)",
      "--status-fail-border": "rgba(184, 45, 71, 0.28)",
      "--diff-add-bg": "rgba(33, 112, 74, 0.1)",
      "--diff-add-gutter": "rgba(33, 112, 74, 0.18)",
      "--diff-add-text": "#1d6a43",
      "--diff-del-bg": "rgba(184, 45, 71, 0.09)",
      "--diff-del-gutter": "rgba(184, 45, 71, 0.17)",
      "--diff-del-text": "#ab2841",
      "--diff-hunk-bg": "rgba(163, 51, 90, 0.07)",
      "--diff-hunk-text": "#6c4396",
      "--code-kw": "#a3316a",
      "--code-fn": "#2b62a3",
      "--code-str": "#2a7547",
      "--code-num": "#a1530e",
      "--code-type": "#1b6e6a",
      "--code-tag": "#b0422d",
      "--code-attr": "#7546aa",
      "--code-prop": "#2f5ea3",
      "--code-comment": "#7a6a70",
      "--mark-bg": "rgba(240, 168, 192, 0.22)",
      "--important-color": "#a3335a",
      "--important-bg": "rgba(163, 51, 90, 0.08)",
    },
  });

  // ---------------------------------------------------------------------------
  // 14. 夜樱 · Night Sakura
  // ---------------------------------------------------------------------------
  register("sakura-night", {
    nameKey: "theme_sakura_night",
    name: "夜樱",
    description: "Plum-black evening palette with petal-pink accent.",
    mode: "dark",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "14px",
      "--radius-xs": "5px",
      "--radius-sm": "8px",
      "--radius-md": "12px",
      "--radius-lg": "16px",
      "--radius-xl": "18px",
      "--bg-app": "#1a1418",
      "--bg-surface": "#241c21",
      "--bg-elevated": "#2c2229",
      "--sidebar-bg": "#1e171c",
      "--topbar-bg": "#1a1418",
      "--statusbar-bg": "#161115",
      "--bg-muted": "#31272d",
      "--bg-code": "#151014",
      "--border-color": "#3b2f36",
      "--border-subtle": "#2e242a",
      "--border-strong": "#54444c",
      "--text-main": "#f3e7ec",
      "--text-secondary": "#cdb9c2",
      "--text-muted": "#a8949d",
      "--bg-hover": "rgba(243, 231, 236, 0.07)",
      "--bg-active": "rgba(242, 135, 171, 0.16)",
      "--accent-primary": "#f287ab",
      "--accent-solid": "#b9395f",
      "--accent-hover": "#f7a6c1",
      "--accent-soft": "rgba(242, 135, 171, 0.16)",
      "--accent-border": "rgba(242, 135, 171, 0.38)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 2.5px rgba(242, 135, 171, 0.38)",
      "--shadow-xs": "0 1px 2px rgba(0, 0, 0, 0.3)",
      "--shadow-sm": "0 1px 3px rgba(0, 0, 0, 0.34), 0 0 0 0.5px rgba(255, 255, 255, 0.05)",
      "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.4), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
      "--shadow-lg": "0 22px 54px rgba(0, 0, 0, 0.58), 0 0 0 0.5px rgba(255, 255, 255, 0.08)",
      "--shadow-card": "0 4px 16px rgba(0, 0, 0, 0.36)",
      "--overlay-bg": "rgba(0, 0, 0, 0.66)",
      "--lock-bg": "rgba(226, 162, 78, 0.085)",
      "--lock-border": "#e2a24e",
      "--lock-badge": "#eebc70",
      "--lock-tint": "rgba(226, 162, 78, 0.17)",
      "--edit-bg": "rgba(94, 189, 137, 0.085)",
      "--edit-border": "#5ebd89",
      "--edit-badge": "#83d4a5",
      "--edit-tint": "rgba(94, 189, 137, 0.17)",
      "--skip-bg": "rgba(111, 98, 105, 0.085)",
      "--skip-border": "#6f6269",
      "--skip-badge": "#b6a6ad",
      "--skip-tint": "rgba(111, 98, 105, 0.17)",
      "--constraint-bg": "rgba(178, 148, 226, 0.085)",
      "--constraint-border": "#b294e2",
      "--constraint-badge": "#cab3f1",
      "--constraint-tint": "rgba(178, 148, 226, 0.17)",
      "--context-bg": "rgba(115, 167, 224, 0.085)",
      "--context-border": "#73a7e0",
      "--context-badge": "#9bc0eb",
      "--context-tint": "rgba(115, 167, 224, 0.17)",
      "--status-pass": "#6acb95",
      "--status-pass-bg": "rgba(106, 203, 149, 0.12)",
      "--status-pass-border": "rgba(106, 203, 149, 0.32)",
      "--status-warn": "#ecb562",
      "--status-warn-bg": "rgba(236, 181, 98, 0.12)",
      "--status-warn-border": "rgba(236, 181, 98, 0.32)",
      "--status-fail": "#f68f8f",
      "--status-fail-bg": "rgba(246, 143, 143, 0.12)",
      "--status-fail-border": "rgba(246, 143, 143, 0.32)",
      "--diff-add-bg": "rgba(106, 203, 149, 0.14)",
      "--diff-add-gutter": "rgba(106, 203, 149, 0.26)",
      "--diff-add-text": "#93e0b3",
      "--diff-del-bg": "rgba(246, 143, 143, 0.14)",
      "--diff-del-gutter": "rgba(246, 143, 143, 0.26)",
      "--diff-del-text": "#f9a8b3",
      "--diff-hunk-bg": "rgba(242, 135, 171, 0.12)",
      "--diff-hunk-text": "#d1bdf4",
      "--code-kw": "#f39fc4",
      "--code-fn": "#93bdf1",
      "--code-str": "#9cd7ab",
      "--code-num": "#edb26f",
      "--code-type": "#7dd1c9",
      "--code-tag": "#f39d82",
      "--code-attr": "#cbaef3",
      "--code-prop": "#97c0f2",
      "--code-comment": "#93838b",
      "--mark-bg": "rgba(242, 135, 171, 0.26)",
      "--important-color": "#f7a6c1",
      "--important-bg": "rgba(247, 166, 193, 0.12)",
    },
  });

  // ---------------------------------------------------------------------------
  // 15. 高对比 · 浅色 · High Contrast Light
  // ---------------------------------------------------------------------------
  register("contrast-light", {
    nameKey: "theme_contrast_light",
    name: "高对比 · 浅色",
    description: "Maximum legibility: pure white, black type, strong outlines (WCAG AAA text).",
    mode: "light",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "15px",
      "--radius-xs": "3px",
      "--radius-sm": "4px",
      "--radius-md": "6px",
      "--radius-lg": "8px",
      "--radius-xl": "10px",
      "--bg-app": "#ffffff",
      "--bg-surface": "#ffffff",
      "--bg-elevated": "#ffffff",
      "--sidebar-bg": "#f2f2f2",
      "--topbar-bg": "#ffffff",
      "--statusbar-bg": "#f2f2f2",
      "--bg-muted": "#e6e6e6",
      "--bg-code": "#f5f5f5",
      "--border-color": "#6b6b6b",
      "--border-subtle": "#9a9a9a",
      "--border-strong": "#1a1a1a",
      "--text-main": "#000000",
      "--text-secondary": "#1f1f1f",
      "--text-muted": "#3d3d3d",
      "--bg-hover": "rgba(0, 0, 0, 0.05)",
      "--bg-active": "rgba(0, 64, 192, 0.1)",
      "--accent-primary": "#0040c0",
      "--accent-solid": "#0037a6",
      "--accent-hover": "#002a80",
      "--accent-soft": "rgba(0, 64, 192, 0.11)",
      "--accent-border": "rgba(0, 64, 192, 0.32)",
      "--text-on-accent": "#ffffff",
      "--focus-ring": "0 0 0 3px #0040c0",
      "--shadow-xs": "0 0 0 1px rgba(0, 0, 0, 0.5)",
      "--shadow-sm": "0 0 0 1px rgba(0, 0, 0, 0.6)",
      "--shadow-md": "0 0 0 1px rgba(0, 0, 0, 0.7), 0 4px 12px rgba(0, 0, 0, 0.12)",
      "--shadow-lg": "0 0 0 1.5px rgba(0, 0, 0, 0.85), 0 16px 40px rgba(0, 0, 0, 0.2)",
      "--shadow-card": "0 0 0 1px rgba(0, 0, 0, 0.6)",
      "--overlay-bg": "rgba(0, 0, 0, 0.34)",
      "--lock-bg": "rgba(138, 75, 0, 0.06)",
      "--lock-border": "#8a4b00",
      "--lock-badge": "#6b3a00",
      "--lock-tint": "rgba(138, 75, 0, 0.13)",
      "--edit-bg": "rgba(11, 107, 47, 0.06)",
      "--edit-border": "#0b6b2f",
      "--edit-badge": "#06521f",
      "--edit-tint": "rgba(11, 107, 47, 0.13)",
      "--skip-bg": "rgba(92, 92, 92, 0.06)",
      "--skip-border": "#5c5c5c",
      "--skip-badge": "#333333",
      "--skip-tint": "rgba(92, 92, 92, 0.13)",
      "--constraint-bg": "rgba(90, 46, 166, 0.06)",
      "--constraint-border": "#5a2ea6",
      "--constraint-badge": "#46218a",
      "--constraint-tint": "rgba(90, 46, 166, 0.13)",
      "--context-bg": "rgba(10, 82, 163, 0.06)",
      "--context-border": "#0a52a3",
      "--context-badge": "#073f80",
      "--context-tint": "rgba(10, 82, 163, 0.13)",
      "--status-pass": "#0a5a25",
      "--status-pass-bg": "rgba(10, 90, 37, 0.09)",
      "--status-pass-border": "rgba(10, 90, 37, 0.28)",
      "--status-warn": "#6b3a00",
      "--status-warn-bg": "rgba(107, 58, 0, 0.09)",
      "--status-warn-border": "rgba(107, 58, 0, 0.28)",
      "--status-fail": "#8f0018",
      "--status-fail-bg": "rgba(143, 0, 24, 0.09)",
      "--status-fail-border": "rgba(143, 0, 24, 0.28)",
      "--diff-add-bg": "rgba(10, 90, 37, 0.1)",
      "--diff-add-gutter": "rgba(10, 90, 37, 0.18)",
      "--diff-add-text": "#064d1c",
      "--diff-del-bg": "rgba(143, 0, 24, 0.09)",
      "--diff-del-gutter": "rgba(143, 0, 24, 0.17)",
      "--diff-del-text": "#930018",
      "--diff-hunk-bg": "rgba(0, 64, 192, 0.07)",
      "--diff-hunk-text": "#46218a",
      "--code-kw": "#6a1b9a",
      "--code-fn": "#003c96",
      "--code-str": "#0a561d",
      "--code-num": "#7f3a00",
      "--code-type": "#005356",
      "--code-tag": "#951b00",
      "--code-attr": "#56208e",
      "--code-prop": "#003f85",
      "--code-comment": "#454545",
      "--mark-bg": "rgba(255, 212, 0, 0.22)",
      "--important-color": "#0040c0",
      "--important-bg": "rgba(0, 64, 192, 0.08)",
    },
  });

  // ---------------------------------------------------------------------------
  // 16. 高对比 · 深色 · High Contrast Dark
  // ---------------------------------------------------------------------------
  register("contrast-dark", {
    nameKey: "theme_contrast_dark",
    name: "高对比 · 深色",
    description: "Pure black canvas, white type and signal-yellow accent for low vision and bright rooms.",
    mode: "dark",
    variables: {
      "--font-sans": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-heading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-reading": "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI\", \"Inter\", \"PingFang SC\", \"Hiragino Sans GB\", \"Microsoft YaHei\", sans-serif",
      "--font-mono": "\"JetBrains Mono\", \"SF Mono\", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace",
      "--font-size-base": "15px",
      "--radius-xs": "3px",
      "--radius-sm": "4px",
      "--radius-md": "6px",
      "--radius-lg": "8px",
      "--radius-xl": "10px",
      "--bg-app": "#000000",
      "--bg-surface": "#0a0a0a",
      "--bg-elevated": "#141414",
      "--sidebar-bg": "#050505",
      "--topbar-bg": "#000000",
      "--statusbar-bg": "#000000",
      "--bg-muted": "#1f1f1f",
      "--bg-code": "#0d0d0d",
      "--border-color": "#8a8a8a",
      "--border-subtle": "#5c5c5c",
      "--border-strong": "#e6e6e6",
      "--text-main": "#ffffff",
      "--text-secondary": "#e8e8e8",
      "--text-muted": "#c4c4c4",
      "--bg-hover": "rgba(255, 255, 255, 0.07)",
      "--bg-active": "rgba(255, 214, 10, 0.16)",
      "--accent-primary": "#ffd60a",
      "--accent-solid": "#ffd60a",
      "--accent-hover": "#ffe45c",
      "--accent-soft": "rgba(255, 214, 10, 0.16)",
      "--accent-border": "rgba(255, 214, 10, 0.38)",
      "--text-on-accent": "#000000",
      "--focus-ring": "0 0 0 3px #ffd60a",
      "--shadow-xs": "0 0 0 1px rgba(255, 255, 255, 0.4)",
      "--shadow-sm": "0 0 0 1px rgba(255, 255, 255, 0.5)",
      "--shadow-md": "0 0 0 1px rgba(255, 255, 255, 0.6)",
      "--shadow-lg": "0 0 0 1.5px rgba(255, 255, 255, 0.8), 0 20px 50px rgba(0, 0, 0, 0.8)",
      "--shadow-card": "0 0 0 1px rgba(255, 255, 255, 0.5)",
      "--overlay-bg": "rgba(0, 0, 0, 0.66)",
      "--lock-bg": "rgba(255, 176, 32, 0.085)",
      "--lock-border": "#ffb020",
      "--lock-badge": "#ffc54d",
      "--lock-tint": "rgba(255, 176, 32, 0.17)",
      "--edit-bg": "rgba(61, 220, 132, 0.085)",
      "--edit-border": "#3ddc84",
      "--edit-badge": "#6ff0a6",
      "--edit-tint": "rgba(61, 220, 132, 0.17)",
      "--skip-bg": "rgba(160, 160, 160, 0.085)",
      "--skip-border": "#a0a0a0",
      "--skip-badge": "#d4d4d4",
      "--skip-tint": "rgba(160, 160, 160, 0.17)",
      "--constraint-bg": "rgba(201, 162, 255, 0.085)",
      "--constraint-border": "#c9a2ff",
      "--constraint-badge": "#dcc2ff",
      "--constraint-tint": "rgba(201, 162, 255, 0.17)",
      "--context-bg": "rgba(92, 200, 255, 0.085)",
      "--context-border": "#5cc8ff",
      "--context-badge": "#8fdbff",
      "--context-tint": "rgba(92, 200, 255, 0.17)",
      "--status-pass": "#3ddc84",
      "--status-pass-bg": "rgba(61, 220, 132, 0.12)",
      "--status-pass-border": "rgba(61, 220, 132, 0.32)",
      "--status-warn": "#ffc54d",
      "--status-warn-bg": "rgba(255, 197, 77, 0.12)",
      "--status-warn-border": "rgba(255, 197, 77, 0.32)",
      "--status-fail": "#ff8f8f",
      "--status-fail-bg": "rgba(255, 143, 143, 0.12)",
      "--status-fail-border": "rgba(255, 143, 143, 0.32)",
      "--diff-add-bg": "rgba(61, 220, 132, 0.14)",
      "--diff-add-gutter": "rgba(61, 220, 132, 0.26)",
      "--diff-add-text": "#7ef5aa",
      "--diff-del-bg": "rgba(255, 143, 143, 0.14)",
      "--diff-del-gutter": "rgba(255, 143, 143, 0.26)",
      "--diff-del-text": "#ff9e9e",
      "--diff-hunk-bg": "rgba(255, 214, 10, 0.12)",
      "--diff-hunk-text": "#dcc2ff",
      "--code-kw": "#ff9bd2",
      "--code-fn": "#7cc7ff",
      "--code-str": "#7ef0a0",
      "--code-num": "#ffc46b",
      "--code-type": "#5ff0e0",
      "--code-tag": "#ff9a7a",
      "--code-attr": "#d4b0ff",
      "--code-prop": "#8ecbff",
      "--code-comment": "#b5b5b5",
      "--mark-bg": "rgba(255, 214, 10, 0.26)",
      "--important-color": "#ffd60a",
      "--important-bg": "rgba(255, 214, 10, 0.12)",
    },
  });

  // <<< extra-themes:end

  loadCustom();

  return {
    register,
    apply,
    toggleMode,
    resolve,
    preview,
    clearPreview,
    saveCustom,
    remove,
    exportTheme,
    inspectThemeImport,
    isSafeHttpsFontUrl,
    importTheme,
    list,
    getCurrent,
    getCurrentId,
    getDefaultId,
    getSavedId,
  };
})();

// 尽早应用已保存主题，避免首屏闪烁（main.js 初始化时会再次同步）
window.VibeThemeRegistry.apply(window.VibeThemeRegistry.getSavedId());
