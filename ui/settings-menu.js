/**
 * VibeDoc 桌面应用菜单栏与双栏设置中心控制器 (ui/settings-menu.js)
 *
 * 提供两大标准桌面体验：
 * 1. window.VibeMenuBar:
 *    - 顶部 File / Edit / View / Window / Help（文件 / 编辑 / 视图 / 窗口 / 帮助）菜单栏
 *    - 支持点击展开、展开态悬停切换、键盘方向键导航、实时状态勾选 (✓)、跨平台快捷键显示 (⌘ / Ctrl+)
 *    - 同时供 macOS 原生菜单栏 (VibeDocLauncher.m) 通过 window.VibeMenuBar.execAction(id) 直接调用
 * 2. window.VibeSettings:
 *    - 独立双栏设置界面 (#settings-modal，快捷键 ⌘, / Ctrl+,)
 *    - 5 大分区：通用 / 外观与主题（实时色板画廊）/ 编辑与工作区 / 软件更新（含自动检查与自动下载开关）/ 快捷键与关于
 */

(function () {
  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function esc(str) {
    if (window.VibeRendererRegistry && window.VibeRendererRegistry.escapeHtml) {
      return window.VibeRendererRegistry.escapeHtml(String(str == null ? "" : str));
    }
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ico(name, size) {
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13 }) : "";
  }

  function isMac() {
    return /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent || "");
  }

  function modKey() {
    return isMac() ? "⌘" : "Ctrl+";
  }

  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return "0 B";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function getActiveMode() {
    const active = document.querySelector(".mode-tab.active");
    return active ? active.getAttribute("data-mode") : "blocks";
  }

  function getExplorerMode() {
    const active = document.querySelector(".explorer-mode-tab.active");
    return active ? active.getAttribute("data-explorer-mode") : "modules";
  }

  function switchViewMode(mode) {
    const btn = document.querySelector(`.mode-tab[data-mode="${mode}"]`);
    if (btn) btn.click();
  }

  function triggerSave() {
    const blockModal = document.getElementById("block-modal");
    if (blockModal && !blockModal.classList.contains("hidden")) {
      const saveModalBtn = document.getElementById("btn-save-modal");
      if (saveModalBtn && !saveModalBtn.disabled) {
        saveModalBtn.click();
        return;
      }
    }
    const inlineSave = document.querySelector(".inline-block-editor .btn-inline-save");
    if (inlineSave && !inlineSave.disabled) {
      inlineSave.click();
      return;
    }
    const rawSave = document.getElementById("btn-save-raw");
    if (rawSave && !rawSave.disabled && getActiveMode() === "raw") {
      rawSave.click();
    }
  }

  function focusFileSearch() {
    if (window.VibeLayout) {
      window.VibeLayout.setLeftOpen(true);
      if (window.VibeLayout.getState().leftView === "outline") {
        window.VibeLayout.setLeftView("files");
      }
    }
    const inp = document.getElementById("file-search-input");
    if (inp) {
      window.setTimeout(() => {
        inp.focus();
        inp.select();
      }, 40);
    }
  }

  function toggleFullscreen() {
    try {
      if (!document.fullscreenElement) {
        if (document.documentElement.requestFullscreen) {
          document.documentElement.requestFullscreen();
        }
      } else if (document.exitFullscreen) {
        document.exitFullscreen();
      }
    } catch (_) {}
  }

  function closeCurrentFileTab() {
    const closeBtn = document.querySelector(".ws-file-tab.active .ws-file-tab-close");
    if (closeBtn) closeBtn.click();
  }

  function safeExecEditCommand(cmd) {
    try {
      document.execCommand(cmd);
    } catch (_) {}
  }

  // ===========================================================================
  // 1. Unified Desktop Action Dispatcher (shared by Web Menu Bar & macOS Menu)
  // ===========================================================================
  function execAction(actionId) {
    switch (actionId) {
      // File
      case "file:new": {
        const btn = document.getElementById("btn-new-file");
        if (btn) btn.click();
        break;
      }
      case "file:open-folder": {
        const btn = document.getElementById("btn-pick-folder");
        if (btn) btn.click();
        break;
      }
      case "file:remote-ssh": {
        if (window.VibeRemoteSSH && window.VibeRemoteSSH.openModal) {
          window.VibeRemoteSSH.openModal();
        }
        break;
      }
      case "view:web-preview": {
        if (window.VibeLayout) window.VibeLayout.openRightPanel("preview");
        break;
      }
      case "file:paste-path": {
        if (window.VibeLayout) {
          window.VibeLayout.setLeftOpen(true);
          window.VibeLayout.setPathEditorOpen(true);
        }
        break;
      }
      case "file:import-protocol":
        if (window.VibeProtocolImport && window.VibeProtocolImport.open) {
          window.VibeProtocolImport.open();
        }
        break;
      case "file:save":
        triggerSave();
        break;
      case "file:reload-doc":
        if (window.VibeDocHost && window.VibeDocHost.reloadCurrentDocument) {
          window.VibeDocHost.reloadCurrentDocument();
        }
        break;
      case "file:reset-workspace": {
        const btn = document.getElementById("btn-reset-workspace");
        if (btn) btn.click();
        break;
      }
      case "file:settings":
        window.VibeSettings.open("general");
        break;
      case "file:check-updates":
        window.VibeSettings.open("updates", { checkUpdates: true });
        break;

      // Edit
      case "edit:undo":
        safeExecEditCommand("undo");
        break;
      case "edit:redo":
        safeExecEditCommand("redo");
        break;
      case "edit:cut":
        safeExecEditCommand("cut");
        break;
      case "edit:copy":
        safeExecEditCommand("copy");
        break;
      case "edit:paste":
        safeExecEditCommand("paste");
        break;
      case "edit:select-all":
        safeExecEditCommand("selectAll");
        break;
      case "edit:find-files":
        focusFileSearch();
        break;
      case "edit:command-palette":
        if (window.VibeCommandPalette) window.VibeCommandPalette.open();
        break;
      case "edit:mode-inline": {
        const sel = document.getElementById("block-edit-mode");
        if (sel && sel.value !== "inline") {
          sel.value = "inline";
          sel.dispatchEvent(new Event("change"));
          if (window.VibeLayout) window.VibeLayout.syncPrefsSegmentedControls();
        }
        break;
      }
      case "edit:mode-modal": {
        const sel = document.getElementById("block-edit-mode");
        if (sel && sel.value !== "modal") {
          sel.value = "modal";
          sel.dispatchEvent(new Event("change"));
          if (window.VibeLayout) window.VibeLayout.syncPrefsSegmentedControls();
        }
        break;
      }
      case "edit:toggle-tooltip": {
        const btn = document.getElementById("btn-toggle-tooltip");
        if (btn) btn.click();
        break;
      }

      // View
      case "view:blocks":
        switchViewMode("blocks");
        break;
      case "view:flowchart":
        switchViewMode("flowchart");
        break;
      case "view:raw":
        switchViewMode("raw");
        break;
      case "view:review":
        switchViewMode("review");
        break;
      case "view:lab":
        switchViewMode("lab");
        break;
      case "view:toggle-left":
        if (window.VibeLayout) window.VibeLayout.toggleLeft();
        break;
      case "view:left-files":
        if (window.VibeLayout) window.VibeLayout.setLeftView("files");
        break;
      case "view:left-outline":
        if (window.VibeLayout) window.VibeLayout.setLeftView("outline");
        break;
      case "view:left-both":
        if (window.VibeLayout) window.VibeLayout.setLeftView("both");
        break;
      case "view:toggle-right":
        if (window.VibeLayout) window.VibeLayout.toggleRightPanel();
        break;
      case "view:toggle-focus":
        if (window.VibeLayout) window.VibeLayout.toggleFocusMode();
        break;
      case "view:toggle-color-mode":
        if (window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode) {
          window.VibeThemeRegistry.toggleMode();
        }
        break;
      case "view:appearance-settings":
        window.VibeSettings.open("appearance");
        break;
      case "view:reload-app":
        window.location.reload();
        break;

      // Window
      case "window:dock-right":
        if (window.VibeLayout) window.VibeLayout.setRightFloating(false);
        break;
      case "window:float-right":
        if (window.VibeLayout) window.VibeLayout.setRightFloating(true);
        break;
      case "window:panel-backlog":
        if (window.VibeLayout) window.VibeLayout.openRightPanel("backlog");
        break;
      case "window:panel-guide":
        if (window.VibeLayout) window.VibeLayout.openRightPanel("guide");
        break;
      case "window:panel-theme":
        if (window.VibeLayout) window.VibeLayout.openRightPanel("theme");
        break;
      case "window:reset-layout":
        if (window.VibeLayout && window.VibeLayout.resetLayout) {
          window.VibeLayout.resetLayout();
        }
        break;
      case "window:fullscreen":
        toggleFullscreen();
        break;
      case "window:close-tab":
        closeCurrentFileTab();
        break;

      // Help
      case "help:guide":
        if (window.VibeLayout) window.VibeLayout.openRightPanel("guide");
        break;
      case "help:shortcuts":
        window.VibeSettings.open("shortcuts");
        break;
      case "help:updates":
        window.VibeSettings.open("updates", { checkUpdates: true });
        break;
      case "help:about":
        window.VibeSettings.open("shortcuts");
        break;
    }
  }

  // ===========================================================================
  // 2. Desktop Menu Bar Controller (window.VibeMenuBar)
  // ===========================================================================
  window.VibeMenuBar = (function () {
    let initialized = false;
    let activeMenu = null;
    const MENU_ORDER = ["file", "edit", "view", "window", "help"];

    function getMenuItems(menuId) {
      const m = modKey();
      const lay = window.VibeLayout ? window.VibeLayout.getState() : {};
      const activeMode = getActiveMode();
      const editSel = document.getElementById("block-edit-mode");
      const editMode = editSel ? editSel.value : "inline";
      const tooltipOn = document.body.classList.contains("sh-tips-enabled");
      const isFocus = !lay.leftOpen && !lay.rightOpen;
      const hasClosableTab = Boolean(document.querySelector(".ws-file-tab.active .ws-file-tab-close"));
      const isDark = document.documentElement.getAttribute("data-vibe-mode") === "dark";

      if (menuId === "file") {
        return [
          { id: "file:new", label: txt("新建文档", "New Document"), kbd: `${m}N` },
          { id: "file:open-folder", label: txt("打开项目文件夹…", "Open Folder…"), kbd: `${m}O` },
          { id: "file:remote-ssh", label: txt("连接 Remote-SSH 服务器…", "Connect Remote-SSH…") },
          { id: "file:paste-path", label: txt("输入 / 粘贴项目路径", "Open Path…") },
          { type: "sep" },
          { id: "file:import-protocol", label: txt("一键导入 @AI 协作规范…", "Import @AI:* Protocol Rules…") },
          { type: "sep" },
          { id: "file:save", label: txt("保存当前修改", "Save"), kbd: `${m}S` },
          { id: "file:reload-doc", label: txt("重新加载当前文档", "Revert / Reload Document") },
          { id: "file:reset-workspace", label: txt("恢复默认示例项目", "Reset to Sample Workspace") },
          { type: "sep" },
          { id: "file:settings", label: txt("设置…", "Settings…"), kbd: `${m},` },
          { id: "file:check-updates", label: txt("检查软件更新…", "Check for Updates…") },
        ];
      }

      if (menuId === "edit") {
        return [
          { id: "edit:undo", label: txt("撤销", "Undo"), kbd: `${m}Z` },
          { id: "edit:redo", label: txt("重做", "Redo"), kbd: isMac() ? "⇧⌘Z" : "Ctrl+Y" },
          { type: "sep" },
          { id: "edit:cut", label: txt("剪切", "Cut"), kbd: `${m}X` },
          { id: "edit:copy", label: txt("拷贝", "Copy"), kbd: `${m}C` },
          { id: "edit:paste", label: txt("粘贴", "Paste"), kbd: `${m}V` },
          { id: "edit:select-all", label: txt("全选", "Select All"), kbd: `${m}A` },
          { type: "sep" },
          { id: "edit:find-files", label: txt("搜索项目文件", "Find in Files"), kbd: `${m}F` },
          { id: "edit:command-palette", label: txt("命令面板…", "Command Palette…"), kbd: `${m}K` },
          { type: "sep" },
          { type: "hint", label: txt("区块编辑方式", "Block Editing Mode") },
          { id: "edit:mode-inline", label: txt("行内编辑", "Inline Editing"), checked: editMode === "inline" },
          { id: "edit:mode-modal", label: txt("弹窗编辑", "Popup Editing"), checked: editMode === "modal" },
          { type: "sep" },
          { id: "edit:toggle-tooltip", label: txt("函数 / 命令悬浮释义", "Hover Explanations"), checked: tooltipOn },
        ];
      }

      if (menuId === "view") {
        return [
          { id: "view:blocks", label: txt("架构渲染", "Blocks View"), kbd: `${m}1`, checked: activeMode === "blocks" },
          { id: "view:flowchart", label: txt("流程图", "Flowchart View"), kbd: `${m}2`, checked: activeMode === "flowchart" },
          { id: "view:raw", label: txt("纯文本源码", "Source View"), kbd: `${m}3`, checked: activeMode === "raw" },
          { id: "view:review", label: txt("变更审查", "Change Review"), kbd: `${m}4`, checked: activeMode === "review" },
          { id: "view:lab", label: txt("协作 Lab", "Collaboration Lab"), kbd: `${m}5`, checked: activeMode === "lab" },
          { type: "sep" },
          { id: "view:toggle-left", label: txt("显示左侧目录栏", "Show Project Navigator"), kbd: `${m}B`, checked: Boolean(lay.leftOpen) },
          { id: "view:left-files", label: txt("左侧视图：仅文件", "Navigator: Files Only"), checked: lay.leftView === "files" },
          { id: "view:left-outline", label: txt("左侧视图：仅大纲", "Navigator: Outline Only"), checked: lay.leftView === "outline" },
          { id: "view:left-both", label: txt("左侧视图：文件 + 大纲", "Navigator: Split Files & Outline"), checked: lay.leftView === "both" },
          { type: "sep" },
          { id: "view:toggle-right", label: txt("显示右侧检查器", "Show Right Inspector"), kbd: `${m}\\`, checked: Boolean(lay.rightOpen) },
          { id: "view:web-preview", label: txt("网页实时预览面板", "Live Web Preview Panel"), checked: Boolean(lay.rightOpen && lay.rightTab === "preview") },
          { id: "view:toggle-focus", label: txt("专注阅读模式", "Focus Mode"), kbd: isMac() ? "⇧⌘F" : "Ctrl+Shift+F", checked: isFocus },
          { type: "sep" },
          { id: "view:toggle-color-mode", label: isDark ? txt("切换为浅色外观", "Switch to Light Mode") : txt("切换为深色外观", "Switch to Dark Mode") },
          { id: "view:appearance-settings", label: txt("外观与主题设置…", "Appearance & Themes…") },
          { id: "view:reload-app", label: txt("重新加载界面", "Reload Window"), kbd: `${m}R` },
        ];
      }

      if (menuId === "window") {
        return [
          { type: "hint", label: txt("右侧检查器形态", "Right Inspector Style") },
          { id: "window:dock-right", label: txt("停靠并排", "Docked Side-by-Side"), checked: !lay.rightFloating },
          { id: "window:float-right", label: txt("悬浮浮窗", "Floating Overlay"), checked: Boolean(lay.rightFloating) },
          { type: "sep" },
          { id: "window:panel-backlog", label: txt("待定事项", "Project Backlog"), checked: Boolean(lay.rightOpen && lay.rightTab === "backlog") },
          { id: "window:panel-guide", label: txt("使用指南与协议速查", "Quick Guide & Protocol"), checked: Boolean(lay.rightOpen && lay.rightTab === "guide") },
          { id: "window:panel-theme", label: txt("主题工作室", "Theme Studio"), checked: Boolean(lay.rightOpen && lay.rightTab === "theme") },
          { type: "sep" },
          { id: "window:reset-layout", label: txt("重置默认分栏布局", "Reset Default Layout") },
          { id: "window:fullscreen", label: document.fullscreenElement ? txt("退出全屏", "Exit Full Screen") : txt("进入全屏", "Toggle Full Screen") },
          { id: "window:close-tab", label: txt("关闭当前文件标签", "Close Active File Tab"), disabled: !hasClosableTab },
        ];
      }

      if (menuId === "help") {
        return [
          { id: "help:guide", label: txt("VibeDoc 使用指南", "VibeDoc Quick Guide") },
          { id: "help:shortcuts", label: txt("键盘快捷键速查", "Keyboard Shortcuts") },
          { type: "sep" },
          { id: "help:updates", label: txt("检查软件更新…", "Check for Updates…") },
          { id: "help:about", label: txt("关于 VibeDoc", "About VibeDoc") },
        ];
      }

      return [];
    }

    function renderMenuPanel(menuId) {
      const panel = document.querySelector(`[data-menu-panel="${menuId}"]`);
      if (!panel) return;
      const items = getMenuItems(menuId);
      panel.innerHTML = items
        .map((item) => {
          if (item.type === "sep") return '<div class="menu-sep" role="separator"></div>';
          if (item.type === "hint") return `<div class="menu-section-hint">${esc(item.label)}</div>`;
          const checkHtml = item.checked ? ico("check", 12) : "";
          const kbdHtml = item.kbd ? `<span class="menu-action-kbd">${esc(item.kbd)}</span>` : "";
          const dis = item.disabled ? "disabled" : "";
          return `
            <button type="button" class="menu-action-item" role="menuitem" data-menu-action="${esc(item.id)}" ${dis}>
              <span class="menu-action-check">${checkHtml}</span>
              <span class="menu-action-label">${esc(item.label)}</span>
              ${kbdHtml}
            </button>
          `;
        })
        .join("");
    }

    function closeAll() {
      activeMenu = null;
      document.querySelectorAll("[data-menu-wrap]").forEach((wrap) => {
        wrap.classList.remove("is-open");
        const trigger = wrap.querySelector("[data-menu-trigger]");
        const panel = wrap.querySelector("[data-menu-panel]");
        if (trigger) trigger.setAttribute("aria-expanded", "false");
        if (panel) panel.setAttribute("aria-hidden", "true");
      });
    }

    function openMenu(menuId) {
      if (!MENU_ORDER.includes(menuId)) return;
      if (window.VibeLayout && window.VibeLayout.setPrefsOpen) {
        window.VibeLayout.setPrefsOpen(false);
      }
      closeAll();
      activeMenu = menuId;
      renderMenuPanel(menuId);
      const wrap = document.querySelector(`[data-menu-wrap="${menuId}"]`);
      if (!wrap) return;
      wrap.classList.add("is-open");
      const trigger = wrap.querySelector("[data-menu-trigger]");
      const panel = wrap.querySelector("[data-menu-panel]");
      if (trigger) trigger.setAttribute("aria-expanded", "true");
      if (panel) panel.setAttribute("aria-hidden", "false");
    }

    function syncShortcutsHint() {
      const kbdEl = document.getElementById("menubar-settings-kbd");
      if (kbdEl) kbdEl.textContent = `${modKey()},`;
    }

    function init() {
      if (initialized) return;
      initialized = true;
      syncShortcutsHint();

      const bar = document.getElementById("app-menubar");
      if (!bar) return;

      bar.querySelectorAll("[data-menu-trigger]").forEach((btn) => {
        const menuId = btn.getAttribute("data-menu-trigger");
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          if (activeMenu === menuId) closeAll();
          else openMenu(menuId);
        });
        btn.addEventListener("mouseenter", () => {
          if (activeMenu && activeMenu !== menuId) {
            openMenu(menuId);
          }
        });
      });

      bar.addEventListener("click", (e) => {
        const actBtn = e.target.closest("[data-menu-action]");
        if (!actBtn || actBtn.disabled) return;
        const actionId = actBtn.getAttribute("data-menu-action");
        closeAll();
        execAction(actionId);
      });

      const settingsBtn = document.getElementById("btn-menubar-settings");
      if (settingsBtn) {
        settingsBtn.addEventListener("click", () => {
          closeAll();
          window.VibeSettings.open("general");
        });
      }

      document.addEventListener("click", (e) => {
        if (!activeMenu) return;
        if (bar.contains(e.target)) return;
        closeAll();
      });

      window.addEventListener("keydown", (e) => {
        if (activeMenu) {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            closeAll();
            return;
          }
          if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
            e.preventDefault();
            const idx = MENU_ORDER.indexOf(activeMenu);
            const next = (idx + (e.key === "ArrowRight" ? 1 : -1) + MENU_ORDER.length) % MENU_ORDER.length;
            openMenu(MENU_ORDER[next]);
            return;
          }
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            const panel = document.querySelector(`[data-menu-panel="${activeMenu}"]`);
            if (panel) {
              const items = Array.from(panel.querySelectorAll(".menu-action-item:not(:disabled)"));
              if (items.length) {
                e.preventDefault();
                const curIdx = items.findIndex((el) => el.classList.contains("is-focused"));
                items.forEach((el) => el.classList.remove("is-focused"));
                const nextIdx =
                  curIdx === -1
                    ? e.key === "ArrowDown" ? 0 : items.length - 1
                    : (curIdx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
                items[nextIdx].classList.add("is-focused");
                items[nextIdx].focus();
              }
            }
            return;
          }
        }

        const mod = e.metaKey || e.ctrlKey;
        if (!mod || e.altKey) return;
        const keyLower = (e.key || "").toLowerCase();
        const tag = document.activeElement && document.activeElement.tagName;
        const isEditingText = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

        // ⌘, / Ctrl+, -> 打开设置界面
        if (e.key === "," && !e.shiftKey) {
          e.preventDefault();
          closeAll();
          if (window.VibeSettings.isOpen()) window.VibeSettings.close();
          else window.VibeSettings.open();
          return;
        }

        // ⌘S / Ctrl+S -> 保存当前修改
        if (keyLower === "s" && !e.shiftKey) {
          e.preventDefault();
          triggerSave();
          return;
        }

        // ⌘O / Ctrl+O -> 打开本地项目文件夹
        if (keyLower === "o" && !e.shiftKey && !isEditingText) {
          e.preventDefault();
          execAction("file:open-folder");
          return;
        }

        // ⌘N / Ctrl+N -> 新建文档（仅非输入态，避免浏览器新窗口冲突）
        if (keyLower === "n" && !e.shiftKey && !isEditingText) {
          e.preventDefault();
          execAction("file:new");
          return;
        }
      });

      window.addEventListener("vibedoc:lang-changed", () => {
        syncShortcutsHint();
        if (activeMenu) renderMenuPanel(activeMenu);
      });
    }

    return {
      init,
      openMenu,
      closeAll,
      isOpen: () => Boolean(activeMenu),
      execAction,
    };
  })();

  // ===========================================================================
  // 3. Dedicated Two-Column Settings Center (window.VibeSettings)
  // ===========================================================================
  window.VibeSettings = (function () {
    let initialized = false;
    let isOpenFlag = false;
    let activeTab = "general";

    const TAB_META = {
      general: () => ({
        title: txt("通用设置", "General"),
        desc: txt("界面语言、项目工作区与辅助阅读偏好", "Interface language, project workspace, and reading helpers"),
      }),
      appearance: () => ({
        title: txt("外观与主题", "Appearance & Themes"),
        desc: txt("在浅色、深色以及自定义配色方案之间即时切换", "Switch between Light, Dark, and custom theme presets"),
      }),
      editor: () => ({
        title: txt("编辑与工作区", "Editor & Workspace"),
        desc: txt("区块编辑交互、侧栏布局与文件浏览组织方式", "Block editing mode, pane layout, and explorer grouping"),
      }),
      updates: () => ({
        title: txt("软件更新", "Software Updates"),
        desc: txt("管理自动检查、后台自动下载开关与版本校验", "Control automatic update checks, background downloads, and verification"),
      }),
      shortcuts: () => ({
        title: txt("快捷键与关于", "Shortcuts & About"),
        desc: txt("常用桌面键盘快捷键速查与软件版本信息", "Desktop keyboard shortcuts and VibeDoc version info"),
      }),
    };

    function syncUpdatesBadge() {
      const dot = document.getElementById("settings-updates-dot");
      const verFoot = document.getElementById("settings-sidebar-version");
      const upd = window.VibeUpdater && window.VibeUpdater.getState ? window.VibeUpdater.getState() : null;
      if (verFoot && upd && upd.current_version) {
        verFoot.textContent = `VibeDoc v${upd.current_version}`;
      }
      if (!dot || !upd) return;
      const show = (upd.status === "available" && !upd.is_skipped) || upd.status === "downloading" || upd.status === "downloaded";
      dot.classList.toggle("hidden", !show);
      dot.classList.toggle("is-ready", upd.status === "downloaded");
    }

    function renderGeneralPane() {
      const lang = window.VibeI18n ? window.VibeI18n.getLang() : "zh";
      const tooltipOn = document.body.classList.contains("sh-tips-enabled");
      const host = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : {};
      const wsPath = (host.workspaceProfile && host.workspaceProfile.path) || "";
      const wsName = (host.workspaceProfile && host.workspaceProfile.name) || txt("默认工作区", "Default Workspace");
      const fileCount = Array.isArray(host.workspaceFiles) ? host.workspaceFiles.length : 0;

      return `
        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("语言与交互", "Language & Assistance"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("界面语言", "Interface Language"))}</span>
                <span class="settings-row-sub">${esc(txt("切换菜单、视图、语义标签与提示文案的显示语言", "Switch UI labels, menus, and semantic hints between Chinese and English"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${lang === "zh" ? "active" : ""}" data-set-lang="zh">中文</button>
                <button type="button" class="prefs-seg-btn ${lang === "en" ? "active" : ""}" data-set-lang="en">English</button>
              </div>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("函数 / 命令悬浮释义", "Hover Explanations"))}</span>
                <span class="settings-row-sub">${esc(txt("鼠标悬停在 Shell 命令或自定义函数上时自动展示中文释义（关闭时可按住 Option / Alt 临时查看）", "Show inline documentation tooltips on hover (hold Option / Alt to peek when off)"))}</span>
              </div>
              <button type="button" class="vibe-switch ${tooltipOn ? "is-on" : ""}" role="switch" aria-checked="${tooltipOn ? "true" : "false"}" data-set-toggle="tooltip">
                <span class="vibe-switch-thumb"></span>
              </button>
            </div>
          </div>
        </div>

        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("当前项目工作区", "Active Workspace"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(wsName)} (${fileCount} ${esc(txt("个文件", "files"))})</span>
                ${wsPath ? `<code class="settings-path-code">${esc(wsPath)}</code>` : ""}
              </div>
            </div>
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("工作区目录管理", "Workspace Folder"))}</span>
                <span class="settings-row-sub">${esc(txt("随时切换本地代码仓库、文档目录或恢复 VibeDoc 示例项目", "Open any local folder or restore the built-in VibeDoc sample project"))}</span>
              </div>
              <div class="settings-btn-row">
                <button type="button" class="btn btn-xs" data-set-action="file:open-folder">${ico("folder-open", 12)}<span>${esc(txt("打开文件夹…", "Open Folder…"))}</span></button>
                <button type="button" class="btn btn-xs btn-subtle" data-set-action="file:reset-workspace">${ico("rotate-ccw", 12)}<span>${esc(txt("恢复默认", "Reset Default"))}</span></button>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    function renderAppearancePane() {
      const isDark = document.documentElement.getAttribute("data-vibe-mode") === "dark";
      const reg = window.VibeThemeRegistry;
      const themes = reg && reg.list ? reg.list() : [];
      const cur = reg && reg.getCurrent ? reg.getCurrent() : null;
      const curId = cur ? cur.id : "";

      const cardsHtml = themes
        .map((th) => {
          const resolved = reg.resolve ? reg.resolve(th.id) : th;
          const v = (resolved && resolved.variables) || {};
          const bgApp = v["--bg-app"] || (th.mode === "dark" ? "#17181c" : "#f7f7f5");
          const bgSurf = v["--bg-surface"] || (th.mode === "dark" ? "#25262c" : "#ffffff");
          const accent = v["--accent-primary"] || "#7868bd";
          const label = th.nameKey && window.VibeI18n ? window.VibeI18n.t(th.nameKey) : th.name;
          const active = th.id === curId;
          return `
            <button type="button" class="settings-theme-card ${active ? "is-active" : ""}" data-set-theme="${esc(th.id)}">
              <div class="settings-theme-meta">
                <span class="settings-theme-name">${esc(label)}</span>
                <span class="settings-theme-mode">${esc(th.mode === "dark" ? txt("深色模式", "Dark") : txt("浅色模式", "Light"))}${th.custom ? ` · ${esc(txt("自定义", "Custom"))}` : ""}</span>
              </div>
              <div class="settings-swatches" aria-hidden="true">
                <span class="settings-swatch" style="background:${esc(bgApp)}"></span>
                <span class="settings-swatch" style="background:${esc(bgSurf)}"></span>
                <span class="settings-swatch" style="background:${esc(accent)}"></span>
              </div>
            </button>
          `;
        })
        .join("");

      return `
        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("外观模式", "Color Mode"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("浅色 / 深色外观", "Light / Dark Appearance"))}</span>
                <span class="settings-row-sub">${esc(txt("快速在当前主题对应的浅色与深色模式之间切换", "Toggle between Light and Dark theme variants"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${!isDark ? "active" : ""}" data-set-color-mode="light">${esc(txt("浅色", "Light"))}</button>
                <button type="button" class="prefs-seg-btn ${isDark ? "active" : ""}" data-set-color-mode="dark">${esc(txt("深色", "Dark"))}</button>
              </div>
            </div>
          </div>
        </div>

        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("内置与自定义主题", "Theme Gallery"))}</div>
          <div class="settings-card">
            <div class="settings-theme-grid">${cardsHtml}</div>
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("主题工作室", "Theme Studio"))}</span>
                <span class="settings-row-sub">${esc(txt("微调所有语义色彩 Token，或导入 / 导出自定义主题 JSON 配置", "Customize design tokens or import/export theme JSON presets"))}</span>
              </div>
              <button type="button" class="btn btn-xs" data-set-action="window:panel-theme">${ico("palette", 12)}<span>${esc(txt("打开主题工作室", "Open Theme Studio"))}</span></button>
            </div>
          </div>
        </div>
      `;
    }

    function renderEditorPane() {
      const editSel = document.getElementById("block-edit-mode");
      const editMode = editSel ? editSel.value : "inline";
      const lay = window.VibeLayout ? window.VibeLayout.getState() : { leftView: "files", rightFloating: false };
      const expMode = getExplorerMode();

      return `
        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("编辑交互", "Editing Experience"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("区块编辑方式", "Block Editing Mode"))}</span>
                <span class="settings-row-sub">${esc(txt("行内编辑直接在文档卡片中原位修改；弹窗编辑提供带签名预览与 SHA-256 指纹的独立编辑器", "Inline edits directly inside the block card; Popup opens a dedicated modal editor"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${editMode === "inline" ? "active" : ""}" data-set-edit-mode="inline">${esc(txt("行内编辑", "Inline"))}</button>
                <button type="button" class="prefs-seg-btn ${editMode === "modal" ? "active" : ""}" data-set-edit-mode="modal">${esc(txt("弹窗编辑", "Popup"))}</button>
              </div>
            </div>
          </div>
        </div>

        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("三栏工作区布局", "Workspace Layout"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("左侧目录栏视图", "Project Navigator View"))}</span>
                <span class="settings-row-sub">${esc(txt("选择仅浏览项目文件、仅看当前文档大纲，或上下双区同时显示", "Show project files, document outline, or split both panes"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${lay.leftView === "files" ? "active" : ""}" data-set-left-view="files">${esc(txt("文件", "Files"))}</button>
                <button type="button" class="prefs-seg-btn ${lay.leftView === "outline" ? "active" : ""}" data-set-left-view="outline">${esc(txt("大纲", "Outline"))}</button>
                <button type="button" class="prefs-seg-btn ${lay.leftView === "both" ? "active" : ""}" data-set-left-view="both">${esc(txt("双区", "Split"))}</button>
              </div>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("文件浏览器组织方式", "File Explorer Grouping"))}</span>
                <span class="settings-row-sub">${esc(txt("按架构模块、传统目录树或文件角色视图展示项目文件", "Group files by architecture module, folder tree, or semantic role"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${expMode === "modules" ? "active" : ""}" data-set-explorer="modules">${esc(txt("模块", "Modules"))}</button>
                <button type="button" class="prefs-seg-btn ${expMode === "tree" ? "active" : ""}" data-set-explorer="tree">${esc(txt("目录树", "Tree"))}</button>
                <button type="button" class="prefs-seg-btn ${expMode === "roles" ? "active" : ""}" data-set-explorer="roles">${esc(txt("角色", "Roles"))}</button>
              </div>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("右侧检查器显示模式", "Right Inspector Behavior"))}</span>
                <span class="settings-row-sub">${esc(txt("停靠并排与主画布分屏显示；悬浮浮窗覆盖在画布右侧以留出最大编辑宽度", "Dock side-by-side or float over the main workspace"))}</span>
              </div>
              <div class="prefs-seg">
                <button type="button" class="prefs-seg-btn ${!lay.rightFloating ? "active" : ""}" data-set-right-float="0">${esc(txt("停靠并排", "Docked"))}</button>
                <button type="button" class="prefs-seg-btn ${lay.rightFloating ? "active" : ""}" data-set-right-float="1">${esc(txt("悬浮浮窗", "Floating"))}</button>
              </div>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("恢复默认分栏布局", "Reset Workspace Layout"))}</span>
                <span class="settings-row-sub">${esc(txt("恢复左侧栏与右侧检查器的默认宽度与展开状态", "Restore default sidebar widths and panel visibility"))}</span>
              </div>
              <button type="button" class="btn btn-xs" data-set-action="window:reset-layout">${ico("rotate-ccw", 12)}<span>${esc(txt("重置布局", "Reset Layout"))}</span></button>
            </div>
          </div>
        </div>
      `;
    }

    function renderUpdatesPane() {
      const upd = window.VibeUpdater && window.VibeUpdater.getState ? window.VibeUpdater.getState() : null;
      if (!upd) {
        return `<div class="settings-card"><div class="settings-row"><span class="settings-row-sub">${esc(txt("更新模块未初始化", "Updater unavailable"))}</span></div></div>`;
      }
      const s = upd.settings || {};
      const d = upd.download || {};
      const st = upd.status || "idle";
      const curVer = upd.current_version || "0.8.0";
      const lv = upd.latest_version || curVer;
      const plat = (upd.platform && upd.platform.label) || "Desktop";
      const pct = Math.max(0, Math.min(100, Number(d.progress_pct) || 0));

      let tone = "neutral";
      let iconName = "refresh-cw";
      let title = txt("点击检查最新发行版本", "Click to check for new releases");
      let sub = `${txt("当前版本", "Installed")} v${curVer} · ${plat}`;

      if (st === "checking") {
        tone = "accent";
        title = txt("正在检查更新…", "Checking for updates…");
        sub = `GitHub Releases · ${upd.repo || "Qinzi27/VibeDoc"}`;
      } else if (st === "up_to_date") {
        tone = "pass";
        iconName = "check-circle";
        title = txt("当前已是最新版本", "VibeDoc is up to date");
        sub = `${txt("当前版本", "Installed")} v${curVer} · ${plat}`;
      } else if (st === "available") {
        tone = "accent";
        iconName = "arrow-down-circle";
        title = isEn() ? `Update v${lv} available` : `发现新版本 v${lv}`;
        sub = upd.asset ? `${upd.asset.name}${upd.asset.size ? ` (${formatBytes(upd.asset.size)})` : ""}` : `${txt("请前往 Release 页面下载", "Download from GitHub Releases")}`;
      } else if (st === "downloading") {
        tone = "accent";
        iconName = "download";
        title = isEn() ? `Downloading v${lv}…` : `正在后台下载 v${lv}…`;
        const speedTxt = d.speed_bps > 0 ? ` · ${formatBytes(d.speed_bps)}/s` : "";
        sub = `${d.filename || ""} · ${formatBytes(d.downloaded_bytes)}${d.total_bytes ? ` / ${formatBytes(d.total_bytes)}` : ""}${speedTxt}`;
      } else if (st === "downloaded") {
        tone = "pass";
        iconName = "shield-check";
        title = isEn() ? `v${lv} ready to install` : `v${lv} 已下载就绪`;
        sub = `${d.filename || ""} (${formatBytes(d.downloaded_bytes || d.total_bytes)})`;
      } else if (st === "error") {
        tone = "fail";
        iconName = "alert-triangle";
        title = txt("更新检查或下载失败", "Update check or download failed");
        sub = upd.error || txt("请检查网络连接后重试", "Check network and try again");
      }

      const showProgress = st === "downloading" || st === "downloaded";
      const shaHtml =
        st === "downloaded" && d.sha256_actual
          ? `<div class="update-verify-row">
              <span class="update-verify-chip ${d.sha256_verified ? "is-verified" : ""}">
                ${ico("shield-check", 12)}
                <span>${esc(d.sha256_verified ? txt("SHA-256 校验通过", "SHA-256 Verified") : txt("已计算 SHA-256", "SHA-256 Computed"))}</span>
              </span>
              <code class="update-sha-code">${esc(d.sha256_actual.slice(0, 16))}…</code>
            </div>`
          : "";

      const actionBtns = [];
      if (st === "downloading") {
        actionBtns.push(`<button type="button" class="btn btn-xs" data-set-upd="cancel">${ico("x", 12)}<span>${esc(txt("取消下载", "Cancel"))}</span></button>`);
      } else if (st === "downloaded") {
        actionBtns.push(`<button type="button" class="btn btn-xs" data-set-upd="reveal">${ico("folder-open", 12)}<span>${esc(txt("在文件夹中显示", "Show in Folder"))}</span></button>`);
        actionBtns.push(`<button type="button" class="btn btn-xs btn-primary" data-set-upd="install">${ico("download", 12)}<span>${esc(txt("打开安装包", "Open Installer"))}</span></button>`);
      } else if (st === "available" && upd.asset) {
        actionBtns.push(`<button type="button" class="btn btn-xs btn-primary" data-set-upd="download">${ico("download", 12)}<span>${esc(txt("立即下载安装包", "Download Now"))}</span></button>`);
      } else {
        actionBtns.push(`<button type="button" class="btn btn-xs btn-primary" data-set-upd="check" ${st === "checking" ? "disabled" : ""}>${ico("refresh-cw", 12)}<span>${esc(txt("立即检查更新", "Check for Updates"))}</span></button>`);
      }
      actionBtns.push(`<button type="button" class="btn btn-xs btn-subtle" data-set-upd="release-page">${ico("external-link", 12)}<span>${esc(txt("查看 GitHub Releases", "GitHub Releases"))}</span></button>`);

      const relNotesHtml =
        upd.release && upd.release.body
          ? `<div class="settings-group">
              <div class="settings-group-title">${esc(txt("更新日志", "Release Notes"))}</div>
              <pre class="update-notes-body">${esc(upd.release.body)}</pre>
            </div>`
          : "";

      return `
        <div class="update-status-hero tone-${tone}">
          <div class="update-hero-top">
            <div class="update-hero-icon ${st === "checking" ? "is-spinning" : ""}">${ico(iconName, 18)}</div>
            <div class="update-hero-text">
              <div class="update-hero-title">${esc(title)}</div>
              <div class="update-hero-sub">${esc(sub)}</div>
            </div>
            <span class="update-ver-pill">v${esc(curVer)}${upd.has_update ? ` → v${esc(lv)}` : ""}</span>
          </div>
          ${
            showProgress
              ? `<div class="update-progress-wrap">
                  <div class="update-progress-track">
                    <div class="update-progress-fill ${st === "downloaded" ? "is-complete" : ""}" style="width:${pct}%"></div>
                  </div>
                  <span class="update-progress-pct">${pct.toFixed(0)}%</span>
                </div>`
              : ""
          }
          ${shaHtml}
          <div class="settings-btn-row" style="padding-top:4px;">${actionBtns.join("")}</div>
        </div>

        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("自动更新策略", "Update Preferences"))}</div>
          <div class="settings-card">
            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("自动检查更新", "Check automatically"))}</span>
                <span class="settings-row-sub">${esc(txt("启动后按周期静默检查 GitHub Releases 新版本", "Silently check GitHub Releases on launch"))}</span>
              </div>
              <button type="button" class="vibe-switch ${s.auto_check ? "is-on" : ""}" role="switch" aria-checked="${s.auto_check ? "true" : "false"}" data-set-upd-toggle="auto_check">
                <span class="vibe-switch-thumb"></span>
              </button>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("自动下载更新", "Auto-download updates"))}</span>
                <span class="settings-row-sub">${esc(txt("发现新版本时自动在后台下载对应平台安装包并进行 SHA-256 校验", "Automatically download and verify installers in the background"))}</span>
              </div>
              <button type="button" class="vibe-switch ${s.auto_download ? "is-on" : ""}" role="switch" aria-checked="${s.auto_download ? "true" : "false"}" data-set-upd-toggle="auto_download">
                <span class="vibe-switch-thumb"></span>
              </button>
            </div>

            <div class="settings-row">
              <div class="settings-row-text">
                <span class="settings-row-title">${esc(txt("包含预发布版本（Beta / RC）", "Include pre-releases (Beta / RC)"))}</span>
                <span class="settings-row-sub">${esc(txt("提前体验尚未正式发布的候选版本", "Receive beta and release candidate builds"))}</span>
              </div>
              <button type="button" class="vibe-switch ${s.include_prerelease ? "is-on" : ""}" role="switch" aria-checked="${s.include_prerelease ? "true" : "false"}" data-set-upd-toggle="include_prerelease">
                <span class="vibe-switch-thumb"></span>
              </button>
            </div>
          </div>
        </div>

        ${relNotesHtml}
      `;
    }

    function renderShortcutsPane() {
      const m = modKey();
      const upd = window.VibeUpdater && window.VibeUpdater.getState ? window.VibeUpdater.getState() : null;
      const ver = (upd && upd.current_version) || "0.8.0";
      const plat = (upd && upd.platform && upd.platform.label) || (isMac() ? "macOS" : "Desktop");

      const shortcuts = [
        [txt("打开设置中心", "Open Settings"), `${m},`],
        [txt("快速跳转 / 命令面板", "Command Palette"), `${m}K`],
        [txt("新建文档", "New Document"), `${m}N`],
        [txt("打开本地项目文件夹", "Open Project Folder"), `${m}O`],
        [txt("保存当前修改", "Save Changes"), `${m}S`],
        [txt("展开 / 收起左侧目录栏", "Toggle Project Navigator"), `${m}B`],
        [txt("展开 / 收起右侧检查器", "Toggle Right Inspector"), `${m}\\`],
        [txt("专注阅读模式", "Focus Mode"), isMac() ? "⇧⌘F" : "Ctrl+Shift+F"],
        [txt("切换 5 大工作区视图", "Switch Workspace Views"), `${m}1–5`],
        [txt("关闭当前弹窗 / 浮层", "Dismiss Modal / Menu"), "Esc"],
      ];

      const scHtml = shortcuts
        .map(([label, key]) => `<div class="settings-shortcut-cell"><span>${esc(label)}</span><kbd>${esc(key)}</kbd></div>`)
        .join("");

      return `
        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("键盘快捷键", "Keyboard Shortcuts"))}</div>
          <div class="settings-card">
            <div class="settings-shortcuts-grid">${scHtml}</div>
          </div>
        </div>

        <div class="settings-group">
          <div class="settings-group-title">${esc(txt("关于 VibeDoc", "About VibeDoc"))}</div>
          <div class="settings-card">
            <div class="settings-about-card">
              <img src="/ui/icon.png" alt="VibeDoc" class="settings-about-icon" />
              <div class="settings-about-info">
                <div class="settings-about-name">VibeDoc v${esc(ver)}</div>
                <div class="settings-about-tag">Designed for Human &amp; AI · ${esc(txt("人机协同架构文档与代码编辑器", "Human & AI Collaborative Architecture Editor"))}</div>
                <div class="settings-about-meta">${esc(plat)} · Zero-Dependency Local Engine · GPL-3.0-only</div>
              </div>
              <button type="button" class="btn btn-xs" data-set-action="help:guide">${ico("book-open", 12)}<span>${esc(txt("使用指南", "Guide"))}</span></button>
            </div>
          </div>
        </div>
      `;
    }

    function render() {
      syncUpdatesBadge();
      if (!isOpenFlag) return;

      document.querySelectorAll("[data-settings-tab]").forEach((btn) => {
        const isAct = btn.getAttribute("data-settings-tab") === activeTab;
        btn.classList.toggle("active", isAct);
        btn.setAttribute("aria-selected", isAct ? "true" : "false");
      });

      const meta = (TAB_META[activeTab] || TAB_META.general)();
      const titleEl = document.getElementById("settings-pane-title");
      const descEl = document.getElementById("settings-pane-desc");
      const bodyEl = document.getElementById("settings-pane-body");
      if (titleEl) titleEl.textContent = meta.title;
      if (descEl) descEl.textContent = meta.desc;
      if (!bodyEl) return;

      if (activeTab === "general") bodyEl.innerHTML = renderGeneralPane();
      else if (activeTab === "appearance") bodyEl.innerHTML = renderAppearancePane();
      else if (activeTab === "editor") bodyEl.innerHTML = renderEditorPane();
      else if (activeTab === "updates") bodyEl.innerHTML = renderUpdatesPane();
      else if (activeTab === "shortcuts") bodyEl.innerHTML = renderShortcutsPane();
    }

    function open(tab, opts) {
      const nativeBridge = window.VibeNativeShellBridge || window.VibeSwiftUIBridge;
      if (nativeBridge && nativeBridge.isActive && nativeBridge.isActive()) {
        if (opts && opts.checkUpdates && window.VibeUpdater && window.VibeUpdater.checkNow) {
          window.VibeUpdater.checkNow({ force: true, async: true });
        }
        nativeBridge.openNativeSettings(tab || activeTab || "general");
        return;
      }
      const modal = document.getElementById("settings-modal");
      if (!modal) return;
      if (tab && TAB_META[tab]) activeTab = tab;
      if (window.VibeLayout && window.VibeLayout.setPrefsOpen) {
        window.VibeLayout.setPrefsOpen(false);
      }
      if (window.VibeMenuBar) window.VibeMenuBar.closeAll();
      isOpenFlag = true;
      modal.classList.remove("hidden");
      render();
      if (opts && opts.checkUpdates && window.VibeUpdater && window.VibeUpdater.checkNow) {
        window.VibeUpdater.checkNow({ force: true, async: true });
      }
    }

    function close() {
      const modal = document.getElementById("settings-modal");
      if (!modal) return;
      isOpenFlag = false;
      modal.classList.add("hidden");
    }

    function bindEvents() {
      const modal = document.getElementById("settings-modal");
      const closeBtn = document.getElementById("btn-close-settings-modal");
      const bodyEl = document.getElementById("settings-pane-body");
      const prefsOpenSettings = document.getElementById("btn-prefs-open-settings");

      if (prefsOpenSettings) {
        prefsOpenSettings.addEventListener("click", () => open("general"));
      }

      if (closeBtn) closeBtn.addEventListener("click", close);
      if (modal) {
        modal.addEventListener("click", (e) => {
          if (e.target === modal) close();
        });
      }

      document.querySelectorAll("[data-settings-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.getAttribute("data-settings-tab") || "general";
          render();
        });
      });

      if (bodyEl) {
        bodyEl.addEventListener("click", (e) => {
          const langBtn = e.target.closest("[data-set-lang]");
          if (langBtn) {
            const val = langBtn.getAttribute("data-set-lang");
            const sel = document.getElementById("lang-select");
            if (sel && sel.value !== val) {
              sel.value = val;
              sel.dispatchEvent(new Event("change"));
            }
            render();
            return;
          }

          const toggleEl = e.target.closest("[data-set-toggle]");
          if (toggleEl) {
            if (toggleEl.getAttribute("data-set-toggle") === "tooltip") {
              const btn = document.getElementById("btn-toggle-tooltip");
              if (btn) btn.click();
              render();
            }
            return;
          }

          const colorBtn = e.target.closest("[data-set-color-mode]");
          if (colorBtn) {
            const wantDark = colorBtn.getAttribute("data-set-color-mode") === "dark";
            const isDark = document.documentElement.getAttribute("data-vibe-mode") === "dark";
            if (wantDark !== isDark && window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode) {
              window.VibeThemeRegistry.toggleMode();
            }
            render();
            return;
          }

          const themeBtn = e.target.closest("[data-set-theme]");
          if (themeBtn) {
            const id = themeBtn.getAttribute("data-set-theme");
            if (id && window.VibeThemeRegistry) {
              window.VibeThemeRegistry.apply(id);
              const sel = document.getElementById("theme-select");
              if (sel) sel.value = id;
            }
            render();
            return;
          }

          const editBtn = e.target.closest("[data-set-edit-mode]");
          if (editBtn) {
            const val = editBtn.getAttribute("data-set-edit-mode");
            const sel = document.getElementById("block-edit-mode");
            if (sel && sel.value !== val) {
              sel.value = val;
              sel.dispatchEvent(new Event("change"));
              if (window.VibeLayout) window.VibeLayout.syncPrefsSegmentedControls();
            }
            render();
            return;
          }

          const leftBtn = e.target.closest("[data-set-left-view]");
          if (leftBtn && window.VibeLayout) {
            window.VibeLayout.setLeftView(leftBtn.getAttribute("data-set-left-view"));
            render();
            return;
          }

          const expBtn = e.target.closest("[data-set-explorer]");
          if (expBtn) {
            const mode = expBtn.getAttribute("data-set-explorer");
            const tab = document.querySelector(`.explorer-mode-tab[data-explorer-mode="${mode}"]`);
            if (tab) tab.click();
            render();
            return;
          }

          const floatBtn = e.target.closest("[data-set-right-float]");
          if (floatBtn && window.VibeLayout) {
            window.VibeLayout.setRightFloating(floatBtn.getAttribute("data-set-right-float") === "1");
            render();
            return;
          }

          const updToggle = e.target.closest("[data-set-upd-toggle]");
          if (updToggle && window.VibeUpdater && window.VibeUpdater.updateSettings) {
            const key = updToggle.getAttribute("data-set-upd-toggle");
            const next = updToggle.getAttribute("aria-checked") !== "true";
            updToggle.setAttribute("aria-checked", next ? "true" : "false");
            updToggle.classList.toggle("is-on", next);
            window.VibeUpdater.updateSettings({ [key]: next });
            return;
          }

          const updAct = e.target.closest("[data-set-upd]");
          if (updAct && window.VibeUpdater) {
            const act = updAct.getAttribute("data-set-upd");
            if (act === "check") window.VibeUpdater.checkNow({ force: true, async: true });
            else if (act === "download") window.VibeUpdater.startDownload();
            else if (act === "cancel") window.VibeUpdater.cancelDownload();
            else if (act === "install") window.VibeUpdater.openInstaller(false);
            else if (act === "reveal") window.VibeUpdater.openInstaller(true);
            else if (act === "release-page") {
              const st = window.VibeUpdater.getState();
              if (st && st.releases_url) {
                fetch("/api/open_external", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ url: st.releases_url }),
                }).catch(() => window.open(st.releases_url, "_blank", "noopener"));
              }
            }
            return;
          }

          const actBtn = e.target.closest("[data-set-action]");
          if (actBtn) {
            const act = actBtn.getAttribute("data-set-action");
            close();
            execAction(act);
          }
        });
      }

      window.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && isOpenFlag) {
          e.preventDefault();
          e.stopPropagation();
          close();
        }
      });

      window.addEventListener("vibedoc:update-status", () => render());
      window.addEventListener("vibedoc:theme-changed", () => render());
      window.addEventListener("vibedoc:lang-changed", () => render());
      window.addEventListener("vibedoc:layout-changed", () => {
        if (isOpenFlag && activeTab === "editor") render();
      });
    }

    function init() {
      if (initialized) return;
      initialized = true;
      bindEvents();
      syncUpdatesBadge();
    }

    return {
      init,
      open,
      close,
      isOpen: () => isOpenFlag,
    };
  })();
})();
