/**
 * VibeDoc 统一工作区布局与侧栏控制器 (Unified Workspace Layout Controller)
 *
 * 负责以统一、平滑、符合桌面直觉的方式管理：
 * 1. 左侧目录栏 (Left Sidebar)：平滑展开/收起、右缘拖拽调宽（双击还原、过窄自动吸附收起）、左边缘唤出把手、文件/大纲/双区切换
 * 2. 右侧统一检查器 (Right Inspector)：承接「待定事项 / 使用指南 / 主题工作室」三大功能标签，消除多层抽屉互相遮挡；
 *    支持停靠并排 (Docked) 与悬浮覆盖 (Floating) 一键切换、左缘拖拽调宽与右边缘唤出把手
 * 3. 顶栏偏好设置气泡 (Preferences Popover)：收拢编辑方式、函数释义、语言、主题与专注模式，保持顶栏始终单行清爽
 * 4. 快捷键：⌘/Ctrl+B 左侧栏、⌘/Ctrl+\ 右侧栏、⌘/Ctrl+Shift+F 专注阅读、⌘/Ctrl+1~6 主视图切换、Esc 关闭浮层
 */

window.VibeLayout = (function () {
  const KEYS = {
    LEFT_OPEN: "vibedoc_ui_left_open",
    LEFT_WIDTH: "vibedoc_ui_left_width",
    LEFT_VIEW: "vibedoc_ui_left_view",
    RIGHT_OPEN: "vibedoc_ui_right_open",
    RIGHT_TAB: "vibedoc_ui_right_tab",
    RIGHT_WIDTH: "vibedoc_ui_right_width",
    RIGHT_FLOATING: "vibedoc_ui_right_floating",
  };

  const LEFT_MIN = 220;
  const LEFT_MAX = 440;
  const LEFT_DEFAULT = 268;
  const LEFT_SNAP_COLLAPSE = 148;

  const RIGHT_MIN = 280;
  const RIGHT_MAX = 540;
  const RIGHT_DEFAULT = 344;
  const RIGHT_SNAP_COLLAPSE = 172;

  function clamp(val, min, max, fallback) {
    const n = parseInt(val, 10);
    if (!Number.isFinite(n)) return fallback;
    return Math.max(min, Math.min(max, n));
  }

  const savedLeftView = localStorage.getItem(KEYS.LEFT_VIEW);
  const savedRightTab = localStorage.getItem(KEYS.RIGHT_TAB);

  const state = {
    initialized: false,
    leftOpen: localStorage.getItem(KEYS.LEFT_OPEN) !== "0",
    leftWidth: clamp(localStorage.getItem(KEYS.LEFT_WIDTH), LEFT_MIN, LEFT_MAX, LEFT_DEFAULT),
    leftView: ["files", "outline", "both"].includes(savedLeftView) ? savedLeftView : "files",

    // 右侧栏首次访问默认收起，留出充裕阅读画布；用户展开后会记住偏好
    rightOpen: localStorage.getItem(KEYS.RIGHT_OPEN) === "1",
    rightTab: ["backlog", "guide", "theme", "preview"].includes(savedRightTab) ? savedRightTab : "backlog",
    rightWidth: clamp(localStorage.getItem(KEYS.RIGHT_WIDTH), RIGHT_MIN, RIGHT_MAX, RIGHT_DEFAULT),
    rightFloating: localStorage.getItem(KEYS.RIGHT_FLOATING) === "1",

    prefsOpen: false,
    pathEditorOpen: false,
    focusSnapshot: null,
  };

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function isNarrowViewport() {
    return window.innerWidth < 980;
  }

  function persist() {
    localStorage.setItem(KEYS.LEFT_OPEN, state.leftOpen ? "1" : "0");
    localStorage.setItem(KEYS.LEFT_WIDTH, String(state.leftWidth));
    localStorage.setItem(KEYS.LEFT_VIEW, state.leftView);
    localStorage.setItem(KEYS.RIGHT_OPEN, state.rightOpen ? "1" : "0");
    localStorage.setItem(KEYS.RIGHT_TAB, state.rightTab);
    localStorage.setItem(KEYS.RIGHT_WIDTH, String(state.rightWidth));
    localStorage.setItem(KEYS.RIGHT_FLOATING, state.rightFloating ? "1" : "0");
  }

  function syncThemeStudioLifecycle(prevOpen, prevTab) {
    const wasThemeActive = prevOpen && prevTab === "theme";
    const isThemeActive = state.rightOpen && state.rightTab === "theme";
    if (!wasThemeActive && isThemeActive) {
      if (window.VibeThemeStudio && window.VibeThemeStudio.mountInline) {
        window.VibeThemeStudio.mountInline();
      }
    } else if (wasThemeActive && !isThemeActive) {
      if (window.VibeThemeStudio && window.VibeThemeStudio.unmountInline) {
        window.VibeThemeStudio.unmountInline();
      }
    }
  }

  function syncRightPanelModules(prevOpen, prevTab) {
    syncThemeStudioLifecycle(prevOpen, prevTab);

    if (state.rightOpen && state.rightTab === "guide") {
      if (window.VibeGuide && window.VibeGuide.renderEmbedded) {
        window.VibeGuide.renderEmbedded();
      }
    }
    if (state.rightOpen && state.rightTab === "backlog") {
      if (window.VibeBacklog && window.VibeBacklog.renderEmbedded) {
        window.VibeBacklog.renderEmbedded();
      }
    }
    if (state.rightOpen && state.rightTab === "preview") {
      if (window.VibeWebPreview && window.VibeWebPreview.renderEmbedded) {
        window.VibeWebPreview.renderEmbedded();
      }
    }
  }

  function applyDom() {
    const root = document.documentElement;
    root.style.setProperty("--sidebar-width", `${state.leftWidth}px`);
    root.style.setProperty("--right-panel-width", `${state.rightWidth}px`);

    const workspaceEl = document.querySelector(".workspace");
    const leftEl = document.getElementById("left-sidebar");
    const rightEl = document.getElementById("right-inspector");
    const leftReopen = document.getElementById("left-edge-reopen");
    const rightReopen = document.getElementById("right-edge-reopen");
    const leftBtn = document.getElementById("btn-toggle-left-sidebar");
    const rightBtn = document.getElementById("btn-toggle-right-sidebar");
    const floatBtn = document.getElementById("btn-right-float-mode");
    const focusBtn = document.getElementById("btn-prefs-focus-mode");

    const effectiveFloating = state.rightFloating || isNarrowViewport();
    const isFocus = !state.leftOpen && !state.rightOpen;

    if (workspaceEl) {
      workspaceEl.classList.toggle("left-collapsed", !state.leftOpen);
      workspaceEl.classList.toggle("right-collapsed", !state.rightOpen);
      workspaceEl.classList.toggle("right-floating", effectiveFloating);
      workspaceEl.classList.toggle("focus-mode", isFocus);
    }

    if (leftEl) {
      leftEl.classList.toggle("is-collapsed", !state.leftOpen);
      leftEl.setAttribute("aria-hidden", state.leftOpen ? "false" : "true");
      leftEl.setAttribute("data-left-view", state.leftView);
    }

    if (rightEl) {
      rightEl.classList.toggle("is-collapsed", !state.rightOpen);
      rightEl.classList.toggle("is-floating", effectiveFloating);
      rightEl.setAttribute("aria-hidden", state.rightOpen ? "false" : "true");
      rightEl.setAttribute("data-active-tab", state.rightTab);
    }

    if (leftReopen) {
      leftReopen.classList.toggle("visible", !state.leftOpen);
    }
    if (rightReopen) {
      rightReopen.classList.toggle("visible", !state.rightOpen);
    }

    if (leftBtn) {
      leftBtn.classList.toggle("active", state.leftOpen);
      leftBtn.setAttribute("aria-pressed", state.leftOpen ? "true" : "false");
    }
    if (rightBtn) {
      rightBtn.classList.toggle("active", state.rightOpen);
      rightBtn.setAttribute("aria-pressed", state.rightOpen ? "true" : "false");
    }

    // 同步左侧内部「文件 / 大纲 / 双区」视图切换
    document.querySelectorAll("[data-left-view-btn]").forEach((btn) => {
      const v = btn.getAttribute("data-left-view-btn");
      const active = v === state.leftView;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const treeSection = document.getElementById("sidebar-files-pane");
    const outlineSection = document.getElementById("sidebar-outline-pane");
    if (treeSection && outlineSection) {
      treeSection.classList.toggle("pane-hidden", state.leftView === "outline");
      outlineSection.classList.toggle("pane-hidden", state.leftView === "files");
    }

    // 同步顶栏工具按钮激活态
    const mapTopbar = {
      backlog: document.getElementById("btn-toggle-backlog"),
      guide: document.getElementById("btn-toggle-guide"),
      theme: document.getElementById("btn-custom-theme"),
      preview: document.getElementById("btn-toggle-preview"),
    };
    Object.entries(mapTopbar).forEach(([tab, btn]) => {
      if (!btn) return;
      const active = state.rightOpen && state.rightTab === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    // 同步右侧检查器内部标签栏与内容面板
    document.querySelectorAll("[data-right-tab]").forEach((btn) => {
      const tab = btn.getAttribute("data-right-tab");
      const active = tab === state.rightTab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    document.querySelectorAll("[data-right-pane]").forEach((pane) => {
      const paneId = pane.getAttribute("data-right-pane");
      pane.classList.toggle("pane-active", paneId === state.rightTab);
    });

    if (floatBtn) {
      floatBtn.classList.toggle("active", state.rightFloating);
      floatBtn.title = state.rightFloating
        ? txt("当前为悬浮模式，点击切回停靠并排", "Floating overlay · Click to dock side-by-side")
        : txt("当前为停靠并排，点击切为悬浮浮窗", "Docked · Click to float over canvas");
      floatBtn.setAttribute("aria-pressed", state.rightFloating ? "true" : "false");
    }

    if (focusBtn) {
      focusBtn.classList.toggle("active", isFocus);
      focusBtn.textContent = isFocus
        ? txt("退出专注模式（恢复侧栏）", "Exit Focus Mode (Restore Sidebars)")
        : txt("专注阅读（隐藏左右侧栏）", "Focus Mode (Hide Both Sidebars)");
    }

    // 同步偏好气泡开关态
    const prefsBtn = document.getElementById("btn-open-prefs");
    const prefsPop = document.getElementById("prefs-popover");
    if (prefsBtn) {
      prefsBtn.classList.toggle("active", state.prefsOpen);
      prefsBtn.setAttribute("aria-expanded", state.prefsOpen ? "true" : "false");
    }
    if (prefsPop) {
      prefsPop.classList.toggle("open", state.prefsOpen);
      prefsPop.setAttribute("aria-hidden", state.prefsOpen ? "false" : "true");
    }

    // 同步左侧路径输入框折叠态
    const pathRow = document.getElementById("project-path-row");
    const pathToggleBtn = document.getElementById("btn-toggle-path-input");
    if (pathRow) {
      pathRow.classList.toggle("is-open", state.pathEditorOpen);
    }
    if (pathToggleBtn) {
      pathToggleBtn.classList.toggle("active", state.pathEditorOpen);
    }

    window.dispatchEvent(
      new CustomEvent("vibedoc:layout-changed", {
        detail: getState(),
      })
    );
  }

  function setLeftOpen(next) {
    state.leftOpen = Boolean(next);
    state.focusSnapshot = null;
    persist();
    applyDom();
  }

  function toggleLeft() {
    setLeftOpen(!state.leftOpen);
  }

  function setLeftView(view) {
    if (!["files", "outline", "both"].includes(view)) return;
    state.leftView = view;
    if (!state.leftOpen) state.leftOpen = true;
    persist();
    applyDom();
  }

  function openRightPanel(tab) {
    const prevOpen = state.rightOpen;
    const prevTab = state.rightTab;
    if (tab && ["backlog", "guide", "theme", "preview"].includes(tab)) {
      state.rightTab = tab;
    }
    state.rightOpen = true;
    state.focusSnapshot = null;
    persist();
    applyDom();
    syncRightPanelModules(prevOpen, prevTab);
  }

  function closeRightPanel() {
    if (!state.rightOpen) return;
    const prevOpen = state.rightOpen;
    const prevTab = state.rightTab;
    state.rightOpen = false;
    persist();
    applyDom();
    syncRightPanelModules(prevOpen, prevTab);
  }

  function toggleRightPanel(tab) {
    if (tab && ["backlog", "guide", "theme", "preview"].includes(tab)) {
      if (state.rightOpen && state.rightTab === tab) {
        closeRightPanel();
      } else {
        openRightPanel(tab);
      }
      return;
    }
    if (state.rightOpen) closeRightPanel();
    else openRightPanel(state.rightTab);
  }

  function setRightFloating(next) {
    state.rightFloating = Boolean(next);
    persist();
    applyDom();
  }

  function toggleRightFloating() {
    setRightFloating(!state.rightFloating);
  }

  function toggleFocusMode() {
    const isCurrentlyFocus = !state.leftOpen && !state.rightOpen;
    const prevOpen = state.rightOpen;
    const prevTab = state.rightTab;
    if (isCurrentlyFocus) {
      const snap = state.focusSnapshot || { leftOpen: true, rightOpen: false };
      state.leftOpen = snap.leftOpen;
      state.rightOpen = snap.rightOpen;
      state.focusSnapshot = null;
    } else {
      state.focusSnapshot = { leftOpen: state.leftOpen, rightOpen: state.rightOpen };
      state.leftOpen = false;
      state.rightOpen = false;
    }
    persist();
    applyDom();
    syncRightPanelModules(prevOpen, prevTab);
  }

  function setPrefsOpen(next) {
    state.prefsOpen = Boolean(next);
    applyDom();
  }

  function togglePrefs() {
    setPrefsOpen(!state.prefsOpen);
  }

  function setPathEditorOpen(next) {
    state.pathEditorOpen = Boolean(next);
    applyDom();
    if (state.pathEditorOpen) {
      const inp = document.getElementById("project-path-input");
      if (inp) {
        setTimeout(() => {
          inp.focus();
          inp.select();
        }, 60);
      }
    }
  }

  function initResizeSplitter(handleId, side) {
    const handle = document.getElementById(handleId);
    if (!handle) return;

    let dragging = false;
    let startX = 0;
    let startWidth = 0;
    let willSnapCollapse = false;

    const onMove = (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      const raw = side === "left" ? startWidth + dx : startWidth - dx;
      const minW = side === "left" ? LEFT_MIN : RIGHT_MIN;
      const maxW = side === "left" ? LEFT_MAX : RIGHT_MAX;
      const snapThreshold = side === "left" ? LEFT_SNAP_COLLAPSE : RIGHT_SNAP_COLLAPSE;

      willSnapCollapse = raw < snapThreshold;
      handle.classList.toggle("snap-collapse", willSnapCollapse);

      if (!willSnapCollapse) {
        const clamped = Math.max(minW, Math.min(maxW, Math.round(raw)));
        if (side === "left") {
          state.leftWidth = clamped;
          document.documentElement.style.setProperty("--sidebar-width", `${clamped}px`);
        } else {
          state.rightWidth = clamped;
          document.documentElement.style.setProperty("--right-panel-width", `${clamped}px`);
        }
      }
    };

    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove("dragging", "snap-collapse");
      document.body.classList.remove("is-resizing-panel");
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      if (willSnapCollapse) {
        willSnapCollapse = false;
        if (side === "left") setLeftOpen(false);
        else closeRightPanel();
      } else {
        persist();
      }
    };

    handle.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      dragging = true;
      willSnapCollapse = false;
      startX = e.clientX;
      startWidth = side === "left" ? state.leftWidth : state.rightWidth;
      handle.classList.add("dragging");
      document.body.classList.add("is-resizing-panel");
      document.body.style.userSelect = "none";
      document.body.style.cursor = "col-resize";
    });

    // 双击拖拽条快速恢复默认宽度
    handle.addEventListener("dblclick", (e) => {
      e.preventDefault();
      if (side === "left") {
        state.leftWidth = LEFT_DEFAULT;
      } else {
        state.rightWidth = RIGHT_DEFAULT;
      }
      persist();
      applyDom();
    });

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  function initKeyboardShortcuts() {
    // The native picker and web tabs share the same order, including ⌘/Ctrl+6.
    const modeTabs = Array.from(document.querySelectorAll(".mode-tab[data-mode]"));
    const projectTab = modeTabs.find(tab => tab.dataset.mode === "project");
    const projectButton = document.getElementById("btn-project-map");
    projectButton?.addEventListener("click", () => projectTab?.click());

    function syncModeLabels() {
      modeTabs.forEach((tab, index) => {
        const label = window.VibeI18n.t(`tab_${tab.dataset.mode}`);
        const key = index + 1;
        tab.setAttribute("aria-label", label);
        tab.setAttribute("aria-keyshortcuts", `Meta+${key} Control+${key}`);
        tab.dataset.vibeTip = `${label} (⌘${key} / Ctrl+${key})`;
      });
      if (projectButton) {
        projectButton.dataset.vibeTip = txt("查看模块依赖与函数调用", "Explore module dependencies and function calls") + " (⌘6 / Ctrl+6)";
      }
    }
    syncModeLabels();
    window.addEventListener("vibedoc:lang-changed", syncModeLabels);

    window.addEventListener("keydown", (e) => {
      const mod = e.metaKey || e.ctrlKey;
      const tag = document.activeElement && document.activeElement.tagName;
      const isEditingText = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

      if (e.key === "Escape") {
        if (
          (window.VibeDialog && window.VibeDialog.isOpen && window.VibeDialog.isOpen()) ||
          (window.VibeContextMenu && window.VibeContextMenu.isOpen && window.VibeContextMenu.isOpen()) ||
          (window.VibeMenuBar && window.VibeMenuBar.isOpen && window.VibeMenuBar.isOpen())
        ) {
          return;
        }
        const topModalIds = ["vibe-dialog-modal", "command-palette-modal", "settings-modal", "update-modal", "block-modal"];
        for (const mid of topModalIds) {
          const m = document.getElementById(mid);
          if (m && !m.classList.contains("hidden")) {
            return;
          }
        }
        if (state.prefsOpen) {
          setPrefsOpen(false);
          return;
        }
        if (state.pathEditorOpen && document.activeElement && document.activeElement.id === "project-path-input") {
          setPathEditorOpen(false);
          return;
        }
        if (state.rightOpen && (state.rightFloating || isNarrowViewport())) {
          const inRight = document.activeElement && document.activeElement.closest && document.activeElement.closest("#right-inspector");
          if (!isEditingText || inRight) {
            closeRightPanel();
            return;
          }
        }
        return;
      }

      if (!mod) return;

      const keyLower = (e.key || "").toLowerCase();

      // ⌘/Ctrl + B：切换左侧目录栏
      if (keyLower === "b" && !e.shiftKey && !e.altKey) {
        if (!isEditingText) {
          e.preventDefault();
          toggleLeft();
        }
        return;
      }

      // ⌘/Ctrl + \ 或 ⌘/Ctrl + J：切换右侧检查器
      if ((e.key === "\\" || keyLower === "j") && !e.shiftKey && !e.altKey) {
        if (!isEditingText) {
          e.preventDefault();
          toggleRightPanel();
        }
        return;
      }

      // ⌘/Ctrl + Shift + F：专注阅读模式（一键隐藏/恢复双侧栏）
      if (keyLower === "f" && e.shiftKey && !e.altKey) {
        e.preventDefault();
        toggleFocusMode();
        return;
      }

      // ⌘/Ctrl + 1–6：切换主视图
      if (!e.shiftKey && !e.altKey && !isEditingText && /^[1-9]$/.test(e.key)) {
        const tabBtn = modeTabs[Number(e.key) - 1];
        if (tabBtn) {
          e.preventDefault();
          tabBtn.click();
        }
      }
    });
  }

  function syncPrefsSegmentedControls() {
    const editSel = document.getElementById("block-edit-mode");
    const langSel = document.getElementById("lang-select");

    if (editSel) {
      document.querySelectorAll("[data-pref-edit-mode]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-pref-edit-mode") === editSel.value);
      });
    }
    if (langSel) {
      document.querySelectorAll("[data-pref-lang]").forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-pref-lang") === langSel.value);
      });
    }
  }

  function init() {
    if (state.initialized) return;
    state.initialized = true;

    // 顶栏左右侧栏开关
    const leftBtn = document.getElementById("btn-toggle-left-sidebar");
    if (leftBtn) leftBtn.addEventListener("click", () => toggleLeft());

    const rightBtn = document.getElementById("btn-toggle-right-sidebar");
    if (rightBtn) rightBtn.addEventListener("click", () => toggleRightPanel());

    // 边缘唤出把手
    const leftReopen = document.getElementById("left-edge-reopen");
    if (leftReopen) leftReopen.addEventListener("click", () => setLeftOpen(true));

    const rightReopen = document.getElementById("right-edge-reopen");
    if (rightReopen) rightReopen.addEventListener("click", () => openRightPanel(state.rightTab));

    // 左侧内部视图切换（文件 / 大纲 / 双区）
    document.querySelectorAll("[data-left-view-btn]").forEach((btn) => {
      btn.addEventListener("click", () => setLeftView(btn.getAttribute("data-left-view-btn")));
    });

    // 左侧路径输入折叠开关
    const pathToggleBtn = document.getElementById("btn-toggle-path-input");
    if (pathToggleBtn) {
      pathToggleBtn.addEventListener("click", () => setPathEditorOpen(!state.pathEditorOpen));
    }

    // 顶栏右侧三大工具按钮 -> 统一驱动右侧检查器
    const backlogBtn = document.getElementById("btn-toggle-backlog");
    if (backlogBtn) backlogBtn.addEventListener("click", () => toggleRightPanel("backlog"));

    const guideBtn = document.getElementById("btn-toggle-guide");
    if (guideBtn) guideBtn.addEventListener("click", () => toggleRightPanel("guide"));

    const themeBtn = document.getElementById("btn-custom-theme");
    if (themeBtn) themeBtn.addEventListener("click", () => toggleRightPanel("theme"));

    const previewBtn = document.getElementById("btn-toggle-preview");
    if (previewBtn) previewBtn.addEventListener("click", () => toggleRightPanel("preview"));

    // 右侧检查器内部标签切换 + 浮窗/停靠切换 + 关闭
    document.querySelectorAll("[data-right-tab]").forEach((btn) => {
      btn.addEventListener("click", () => openRightPanel(btn.getAttribute("data-right-tab")));
    });

    const floatBtn = document.getElementById("btn-right-float-mode");
    if (floatBtn) floatBtn.addEventListener("click", () => toggleRightFloating());

    const rightCloseBtn = document.getElementById("btn-right-close");
    if (rightCloseBtn) rightCloseBtn.addEventListener("click", () => closeRightPanel());

    // 顶栏偏好设置气泡
    const prefsBtn = document.getElementById("btn-open-prefs");
    const prefsPop = document.getElementById("prefs-popover");
    if (prefsBtn) {
      prefsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        syncPrefsSegmentedControls();
        togglePrefs();
      });
    }

    document.addEventListener("click", (e) => {
      if (!state.prefsOpen) return;
      if (prefsPop && prefsPop.contains(e.target)) return;
      if (prefsBtn && prefsBtn.contains(e.target)) return;
      setPrefsOpen(false);
    });

    // 偏好气泡内快捷分段控件同步到底层 <select>
    document.querySelectorAll("[data-pref-edit-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = btn.getAttribute("data-pref-edit-mode");
        const sel = document.getElementById("block-edit-mode");
        if (sel && sel.value !== val) {
          sel.value = val;
          sel.dispatchEvent(new Event("change"));
        }
        syncPrefsSegmentedControls();
      });
    });

    document.querySelectorAll("[data-pref-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = btn.getAttribute("data-pref-lang");
        const sel = document.getElementById("lang-select");
        if (sel && sel.value !== val) {
          sel.value = val;
          sel.dispatchEvent(new Event("change"));
        }
        syncPrefsSegmentedControls();
      });
    });

    const prefsOpenThemeBtn = document.getElementById("btn-prefs-open-theme");
    if (prefsOpenThemeBtn) {
      prefsOpenThemeBtn.addEventListener("click", () => {
        setPrefsOpen(false);
        openRightPanel("theme");
      });
    }

    const focusBtn = document.getElementById("btn-prefs-focus-mode");
    if (focusBtn) {
      focusBtn.addEventListener("click", () => {
        setPrefsOpen(false);
        toggleFocusMode();
      });
    }

    // 顶栏一键浅色 / 深色模式切换
    function syncColorModeButton() {
      const btn = document.getElementById("btn-toggle-color-mode");
      const ico = document.getElementById("color-mode-icon");
      const statusTheme = document.getElementById("status-theme-name");
      const isDark = document.documentElement.getAttribute("data-vibe-mode") === "dark";
      if (ico && window.VibeIcons) {
        ico.setAttribute("data-icon", isDark ? "sun" : "moon");
        ico.innerHTML = window.VibeIcons.svg(isDark ? "sun" : "moon", { size: 15 });
      }
      if (btn) {
        btn.title = isDark
          ? txt("切换为浅色主题", "Switch to Light theme")
          : txt("切换为深色主题", "Switch to Dark theme");
      }
      if (statusTheme && window.VibeThemeRegistry) {
        const cur = window.VibeThemeRegistry.getCurrent();
        if (cur) {
          statusTheme.textContent =
            cur.nameKey && window.VibeI18n ? window.VibeI18n.t(cur.nameKey) : cur.name;
        }
      }
    }

    const colorModeBtn = document.getElementById("btn-toggle-color-mode");
    if (colorModeBtn) {
      colorModeBtn.addEventListener("click", () => {
        if (window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode) {
          window.VibeThemeRegistry.toggleMode();
        }
      });
    }

    const statusThemeBtn = document.getElementById("status-theme-name");
    if (statusThemeBtn) {
      statusThemeBtn.addEventListener("click", () => openRightPanel("theme"));
    }

    const statusEditModeBtn = document.getElementById("status-edit-mode");
    if (statusEditModeBtn) {
      statusEditModeBtn.addEventListener("click", () => {
        const sel = document.getElementById("block-edit-mode");
        if (!sel) return;
        sel.value = sel.value === "modal" ? "inline" : "modal";
        sel.dispatchEvent(new Event("change"));
        syncPrefsSegmentedControls();
      });
    }

    window.addEventListener("vibedoc:theme-changed", syncColorModeButton);

    initResizeSplitter("left-resize-handle", "left");
    initResizeSplitter("right-resize-handle", "right");
    initKeyboardShortcuts();

    window.addEventListener("resize", () => applyDom());
    window.addEventListener("vibedoc:lang-changed", () => {
      syncPrefsSegmentedControls();
      syncColorModeButton();
      applyDom();
    });

    applyDom();
    syncColorModeButton();
    if (state.rightOpen) {
      syncRightPanelModules(false, null);
    }
  }

  function getState() {
    return {
      leftOpen: state.leftOpen,
      leftWidth: state.leftWidth,
      leftView: state.leftView,
      rightOpen: state.rightOpen,
      rightTab: state.rightTab,
      rightWidth: state.rightWidth,
      rightFloating: state.rightFloating,
      prefsOpen: state.prefsOpen,
    };
  }

  function resetLayout() {
    const prevOpen = state.rightOpen;
    const prevTab = state.rightTab;
    state.leftOpen = true;
    state.leftWidth = LEFT_DEFAULT;
    state.leftView = "files";
    state.rightOpen = false;
    state.rightWidth = RIGHT_DEFAULT;
    state.rightFloating = false;
    state.focusSnapshot = null;
    persist();
    applyDom();
    syncRightPanelModules(prevOpen, prevTab);
  }

  return {
    init,
    getState,
    setLeftOpen,
    toggleLeft,
    setLeftView,
    openRightPanel,
    closeRightPanel,
    toggleRightPanel,
    setRightFloating,
    toggleRightFloating,
    toggleFocusMode,
    resetLayout,
    setPrefsOpen,
    setPathEditorOpen,
    syncPrefsSegmentedControls,
  };
})();
