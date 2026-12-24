/**
 * VibeDoc 主控交互脚本
 * VibeDoc main interaction controller.
 * 连接文档读写 API、主题与渲染器，支持行内和弹窗编辑。
 * Connects document APIs, themes, and renderers with inline and popup editing.
 */

(function () {
  let currentFile = localStorage.getItem("vibedoc_current_file") || "README.md";
  let currentDocData = null;
  let currentRawText = "";
  let currentBaseDigest = "";
  // Checkbox-only drafts preserve the saved segment coordinates.
  let taskDraftText = null;
  let pendingExternalNotice = null;
  // 两种编辑方式共用草稿；模式切换不重置用户输入。
  // Both editing modes share a draft; switching modes preserves user input.
  let activeBlockDraft = null;
  let blockEditMode = localStorage.getItem("vibedoc_block_edit_mode") === "modal" ? "modal" : "inline";
  let documentRequestId = 0;
  let documentLoading = false;
  let rawSaving = false;
  let workspaceLoading = false;
  let workspaceFiles = [];
  let workspaceProfile = null;
  let workspacePresets = [];
  let workspaceFileMeta = {};
  let workspaceModules = [];
  let workspaceEdges = [];
  let workspaceCollabSummary = null;
  let expandedFolders = new Set();
  let expandedLargeFolders = new Set();
  let collapsedExplorerGroups = new Set();
  let explorerMode = localStorage.getItem("vibedoc_explorer_mode") || "modules"; // "modules" | "tree" | "roles"
  if (!["modules", "tree", "roles"].includes(explorerMode)) explorerMode = "modules";
  let explorerFilter = "all"; // "all" | "governed" | "edit" | "code" | "doc"
  let explorerTall = localStorage.getItem("vibedoc_explorer_tall") === "1";
  let collabSelection = new Set();
  let treeSearchQuery = "";
  let openTabs = [];
  let flowZoom = 1;
  let flowDensity = "detailed";

  function ico(name, size, cls) {
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13, className: cls || "" }) : "";
  }

  // DOM 引用
  const fileListEl = document.getElementById("file-list");
  const outlineListEl = document.getElementById("outline-list");
  const currentFilePill = document.getElementById("current-file-pill");
  const currentStatsPill = document.getElementById("current-stats-pill");
  const topbarDirtyDot = document.getElementById("topbar-dirty-dot");
  const workspaceTabsBar = document.getElementById("workspace-tabs-bar");
  const statusLangBadge = document.getElementById("status-lang-badge");
  const statusSemanticSummary = document.getElementById("status-semantic-summary");
  const saveCurrentButton = document.getElementById("btn-save-current");
  const statusSaveState = document.getElementById("status-save-state");
  const statusSaveText = document.getElementById("status-save-text");
  const statusEditMode = document.getElementById("status-edit-mode");
  const viewBlocksEl = document.getElementById("view-blocks");
  const viewRawEl = document.getElementById("view-raw");
  const rawTextarea = document.getElementById("raw-textarea");
  const contentNav = window.VibeContentNav?.create(viewBlocksEl, outlineListEl, stageTask, navigateContent);
  const themeSelect = document.getElementById("theme-select");
  const langSelect = document.getElementById("lang-select");
  const projectPathInput = document.getElementById("project-path-input");
  const projectProfileCard = document.getElementById("project-profile-card");
  const sidebarFileCount = document.getElementById("sidebar-file-count");
  const fileSearchInput = document.getElementById("file-search-input");
  const btnToggleTreeAll = document.getElementById("btn-toggle-tree-all");
  const btnToggleTreeHeight = document.getElementById("btn-toggle-tree-height");
  const explorerModeTabsEl = document.getElementById("explorer-mode-tabs");
  const explorerFilterRowEl = document.getElementById("explorer-filter-row");
  const explorerCollabBarEl = document.getElementById("explorer-collab-bar");
  const btnToggleTooltip = document.getElementById("btn-toggle-tooltip");
  const blockEditModeSelect = document.getElementById("block-edit-mode");

  // 选择性开启的函数/命令释义悬浮窗状态（默认关闭，用户可一键开启或按住 Option/Alt 临时查看）
  let shTooltipEnabled = localStorage.getItem("vibedoc_sh_tooltip") === "1";

  // Modal 引用
  const blockModal = document.getElementById("block-modal");
  const modalTitle = document.getElementById("modal-title");
  const modalLineRange = document.getElementById("modal-line-range");
  const modalTagSelect = document.getElementById("modal-tag-select");
  const modalSigPreview = document.getElementById("modal-sig-preview");
  const modalPurposePreview = document.getElementById("modal-purpose-preview");
  const modalLockGuardBar = document.getElementById("modal-lock-guard-bar");
  const modalLockNoticeText = document.getElementById("modal-lock-notice-text");
  const modalUnlockCheckbox = document.getElementById("modal-unlock-checkbox");
  const modalRawEditor = document.getElementById("modal-raw-editor");
  const modalHashInfo = document.getElementById("modal-hash-info");
  const modalSaveError = document.getElementById("modal-save-error");

  function editText(key) {
    return window.VibeI18n.t(key);
  }

  // 在重绘或切换模式前采集弹窗输入，行内输入由 input 事件同步。
  // Capture popup input before rendering or switching; inline input syncs on input events.
  function captureBlockDraft() {
    if (!activeBlockDraft || activeBlockDraft.mode !== "modal") return;
    activeBlockDraft.value = modalRawEditor.value;
    activeBlockDraft.tag = modalTagSelect.value;
    activeBlockDraft.unlocked = modalUnlockCheckbox.checked;
  }

  // Textareas expose LF endings. The digest always refers to the unmodified disk bytes.
  function setDocumentSnapshot(parsed, text, digest) {
    currentDocData = parsed;
    taskDraftText = null;
    currentRawText = text.replace(/\r\n?/g, "\n");
    currentBaseDigest = digest || "";
    rawTextarea.value = currentRawText;
    hideDraftConflictBanner();
  }

  function closeBlockEditor() {
    if (activeBlockDraft && activeBlockDraft.saving) return;
    const segmentId = activeBlockDraft && activeBlockDraft.segment.id;
    activeBlockDraft = null;
    updateDirtyIndicator();
    blockModal.classList.add("hidden");
    renderBlockCanvas();
    const host = segmentId && viewBlocksEl.querySelector(`.block-segment[data-seg-id="${segmentId}"]`);
    if (host) host.focus({ preventScroll: true });
  }

  function uiConfirm(message, opts) {
    if (window.VibeDialog && window.VibeDialog.confirm) {
      return window.VibeDialog.confirm(Object.assign({ message }, opts || {}));
    }
    return Promise.resolve(window.confirm(message));
  }

  function uiNotify(message, kind) {
    if (window.VibeToast && window.VibeToast.show) {
      window.VibeToast.show(message, { kind: kind || "info" });
    } else if (kind === "err") {
      alert(message);
    }
  }

  // 离开草稿前处理未保存内容；保存期间禁止导航，避免写回目标错位。
  // Handle unsaved drafts before leaving; block navigation during saves to keep the target fixed.
  async function finishBlockEdit() {
    captureBlockDraft();
    if (!activeBlockDraft) return true;
    if (activeBlockDraft.saving) return false;
    if (activeBlockDraft.value !== activeBlockDraft.segment.raw_text) {
      const ok = await uiConfirm(editText("inline_discard"), {
        title: window.VibeI18n && window.VibeI18n.getLang() === "en" ? "Discard Unsaved Changes?" : "放弃未保存修改？",
        confirmLabel: window.VibeI18n && window.VibeI18n.getLang() === "en" ? "Discard" : "放弃并继续",
        tone: "warn",
      });
      if (!ok) return false;
    }
    closeBlockEditor();
    return true;
  }

  async function discardRawDraft() {
    if (rawTextarea.value === currentRawText) return true;
    const ok = await uiConfirm(editText("raw_discard"), {
      title: window.VibeI18n && window.VibeI18n.getLang() === "en" ? "Discard Source Changes?" : "放弃全文未保存修改？",
      confirmLabel: window.VibeI18n && window.VibeI18n.getLang() === "en" ? "Discard" : "放弃并继续",
      tone: "warn",
    });
    if (!ok) return false;
    rawTextarea.value = currentRawText;
    taskDraftText = null;
    refreshContentNavigation();
    updateDirtyIndicator();
    return true;
  }

  async function canLeaveDocument() {
    if (rawSaving || workspaceLoading) return false;
    if (window.VibeCollabLab && window.VibeCollabLab.hasPendingSandboxChanges && window.VibeCollabLab.hasPendingSandboxChanges()) {
      const en = window.VibeI18n && window.VibeI18n.getLang() === "en";
      const msg = en
        ? "Lab sandbox has unapplied boundary changes. Discard them and continue?"
        : "协作 Lab 沙盒中有尚未写回的权限边界变更，放弃并继续？";
      const ok = await uiConfirm(msg, {
        title: en ? "Discard Sandbox Changes?" : "放弃协作沙盒变更？",
        confirmLabel: en ? "Discard" : "放弃并继续",
        tone: "warn",
      });
      if (!ok) return false;
    }
    if (!(await finishBlockEdit())) return false;
    return await discardRawDraft();
  }

  function syncTooltipToggleButton() {
    document.body.classList.toggle("sh-tips-enabled", shTooltipEnabled);
    if (!btnToggleTooltip) return;
    btnToggleTooltip.classList.toggle("active", shTooltipEnabled);
    const key = shTooltipEnabled ? "btn_tooltip_on" : "btn_tooltip_off";
    btnToggleTooltip.setAttribute("data-i18n", key);
    if (window.VibeI18n) {
      btnToggleTooltip.textContent = window.VibeI18n.t(key);
    }
  }

  function renderFileBreadcrumb(filepath) {
    if (!currentFilePill) return;
    const esc = window.VibeRendererRegistry.escapeHtml;
    const parts = String(filepath || "").split("/").filter(Boolean);
    currentFilePill.title = filepath || "";
    if (parts.length <= 1) {
      currentFilePill.innerHTML = `<span class="crumb-file">${esc(filepath || "")}</span>`;
      return;
    }
    const file = parts.pop();
    const dirStr = parts.join(" / ");
    currentFilePill.innerHTML = `<span class="crumb-dir">${esc(dirStr)}</span><span class="crumb-sep">/</span><span class="crumb-file">${esc(file)}</span>`;
  }

  function renderWorkspaceTabs() {
    if (!workspaceTabsBar) return;
    const esc = window.VibeRendererRegistry.escapeHtml;
    if (!openTabs.length) {
      workspaceTabsBar.classList.add("hidden");
      workspaceTabsBar.innerHTML = "";
      return;
    }
    workspaceTabsBar.classList.remove("hidden");
    workspaceTabsBar.innerHTML = openTabs
      .map((path) => {
        const name = path.split("/").pop() || path;
        const active = path === currentFile;
        const fIco = window.VibeIcons ? window.VibeIcons.fileIcon(path, { size: 12 }) : "";
        return `
          <div class="ws-file-tab ${active ? "active" : ""}" role="tab" aria-selected="${active ? "true" : "false"}" data-tab-file="${esc(path)}" title="${esc(path)}">
            ${fIco}
            <span class="ws-file-tab-name">${esc(name)}</span>
            ${
              openTabs.length > 1
                ? `<button type="button" class="ws-file-tab-close" data-close-tab="${esc(path)}" title="关闭标签 / Close Tab" aria-label="Close ${esc(name)}">${ico("x", 11)}</button>`
                : ""
            }
          </div>
        `;
      })
      .join("");

    workspaceTabsBar.querySelectorAll(".ws-file-tab").forEach((tabEl) => {
      tabEl.addEventListener("click", (e) => {
        if (e.target.closest(".ws-file-tab-close")) return;
        const p = tabEl.getAttribute("data-tab-file");
        if (p && p !== currentFile) openDocument(p);
      });
      tabEl.addEventListener("auxclick", (e) => {
        if (e.button === 1 && openTabs.length > 1) {
          e.preventDefault();
          closeWorkspaceTab(tabEl.getAttribute("data-tab-file"));
        }
      });
    });

    workspaceTabsBar.querySelectorAll(".ws-file-tab-close").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        closeWorkspaceTab(btn.getAttribute("data-close-tab"));
      });
    });
  }

  function registerOpenTab(filepath) {
    if (!filepath) return;
    if (!openTabs.includes(filepath)) {
      openTabs.push(filepath);
      if (openTabs.length > 10) openTabs.shift();
    }
    renderWorkspaceTabs();
  }

  async function closeWorkspaceTab(filepath) {
    const idx = openTabs.indexOf(filepath);
    if (idx === -1 || openTabs.length <= 1) return;
    if (filepath === currentFile && !(await canLeaveDocument())) return;
    openTabs.splice(idx, 1);
    if (filepath === currentFile) {
      const next = openTabs[Math.min(idx, openTabs.length - 1)] || openTabs[0];
      if (next) openDocument(next);
    } else {
      renderWorkspaceTabs();
    }
  }

  async function closeOtherWorkspaceTabs(keepPath) {
    if (!openTabs.includes(keepPath)) return;
    if (currentFile !== keepPath && !(await canLeaveDocument())) return;
    openTabs = [keepPath];
    if (currentFile !== keepPath) {
      await openDocument(keepPath);
    } else {
      renderWorkspaceTabs();
    }
  }

  async function closeWorkspaceTabsToRight(anchorPath) {
    const idx = openTabs.indexOf(anchorPath);
    if (idx === -1 || idx >= openTabs.length - 1) return;
    const removed = openTabs.slice(idx + 1);
    if (removed.includes(currentFile) && !(await canLeaveDocument())) return;
    openTabs = openTabs.slice(0, idx + 1);
    if (removed.includes(currentFile)) {
      await openDocument(anchorPath);
    } else {
      renderWorkspaceTabs();
    }
  }

  function hasUnsavedDraft() {
    return Boolean(activeBlockDraft && activeBlockDraft.value !== activeBlockDraft.segment.raw_text)
      || rawTextarea.value !== currentRawText;
  }

  function updateDirtyIndicator() {
    const dirty = hasUnsavedDraft();
    const saving = rawSaving || activeBlockDraft?.saving;
    const locked = activeBlockDraft?.tag === "LOCK" && !activeBlockDraft.unlocked;
    contentNav?.setBusy(Boolean(saving || documentLoading || workspaceLoading || activeBlockDraft), hasManualSourceDraft());
    const conflict = dirty && (pendingExternalNotice || activeBlockDraft?.errorKey === "inline_conflict");
    saveCurrentButton.disabled = !dirty || saving || locked || documentLoading || workspaceLoading;
    saveCurrentButton.classList.toggle("btn-primary", dirty && !locked);
    if (topbarDirtyDot) topbarDirtyDot.classList.toggle("hidden", !dirty);
    if (statusSaveState) {
      statusSaveState.classList.toggle("status-save-dirty", dirty);
      statusSaveState.classList.toggle("status-save-ok", !dirty);
    }
    if (statusSaveText && window.VibeI18n) {
      const key = saving ? "inline_saving" : conflict ? "status_conflict" : dirty ? "status_unsaved" : "status_saved";
      const label = editText(key);
      if (statusSaveText.textContent !== label) statusSaveText.textContent = label;
    }
  }

  function updateStatsPill() {
    if (!currentDocData) return;
    const totalMods = currentDocData.segments.length;
    const aiSegs = currentDocData.segments.filter((s) => s.kind === "ai_block");
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    if (currentStatsPill) {
      currentStatsPill.textContent = isEn
        ? `${currentDocData.total_lines} lines · ${totalMods} blocks`
        : `${currentDocData.total_lines} 行 · ${totalMods} 个区块`;
    }
    if (statusLangBadge) {
      const langTag =
        (currentDocData.language && (currentDocData.language.tag || currentDocData.language.name)) ||
        (currentFile ? (currentFile.split(".").pop() || "TXT").toUpperCase() : "TXT");
      statusLangBadge.textContent = langTag;
    }
    if (statusSemanticSummary) {
      const counts = { LOCK: 0, EDIT: 0, CONSTRAINT: 0, CONTEXT: 0 };
      aiSegs.forEach((s) => {
        if (counts[s.tag] !== undefined) counts[s.tag]++;
      });
      const chips = [];
      if (counts.LOCK) chips.push(`<button type="button" class="status-sem-chip status-sem-lock" data-jump-lab="1" title="@AI:LOCK ×${counts.LOCK}">${ico("lock", 11)} ${counts.LOCK}</button>`);
      if (counts.EDIT) chips.push(`<button type="button" class="status-sem-chip status-sem-edit" data-jump-lab="1" title="@AI:EDIT ×${counts.EDIT}">${ico("edit", 11)} ${counts.EDIT}</button>`);
      if (counts.CONSTRAINT) chips.push(`<button type="button" class="status-sem-chip status-sem-constraint" data-jump-lab="1" title="@AI:CONSTRAINT ×${counts.CONSTRAINT}">${ico("shield", 11)} ${counts.CONSTRAINT}</button>`);
      if (counts.CONTEXT) chips.push(`<button type="button" class="status-sem-chip status-sem-context" data-jump-lab="1" title="@AI:CONTEXT ×${counts.CONTEXT}">${ico("book-open", 11)} ${counts.CONTEXT}</button>`);
      statusSemanticSummary.innerHTML = chips.join("");
      statusSemanticSummary.querySelectorAll("[data-jump-lab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const labTab = document.querySelector('.mode-tab[data-mode="lab"]');
          if (labTab) labTab.click();
        });
      });
    }
    if (statusEditMode && window.VibeI18n) {
      statusEditMode.textContent = window.VibeI18n.t(
        blockEditMode === "modal" ? "edit_mode_modal" : "edit_mode_inline"
      );
    }
    updateDirtyIndicator();
  }

  function applyI18n() {
    if (!window.VibeI18n) return;
    captureBlockDraft();
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      el.textContent = window.VibeI18n.t(key);
    });
    syncTooltipToggleButton();
    if (projectPathInput) {
      projectPathInput.placeholder = window.VibeI18n.t("path_input_placeholder");
    }
    if (fileSearchInput) {
      fileSearchInput.placeholder = window.VibeI18n.t("tree_search_placeholder");
    }
    if (modalLockNoticeText) {
      modalLockNoticeText.innerHTML = window.VibeI18n.t("modal_lock_notice");
    }
    refreshThemeSelect(window.VibeThemeRegistry.getCurrentId());
    if (window.VibeLayout && window.VibeLayout.syncPrefsSegmentedControls) {
      window.VibeLayout.syncPrefsSegmentedControls();
    }
    updateStatsPill();
    renderWorkspaceHeader();
    renderFileList();
    renderBlockCanvas();
    renderOutline();
    if (activeBlockDraft && activeBlockDraft.mode === "modal") renderBlockModal();
  }

  // ---------------------------------------------------------------------------
  // 1. 初始化语言与主题选择器及自定义主题扩展接口
  // ---------------------------------------------------------------------------
  function initThemesAndLang() {
    // 记住编辑偏好，并把已有草稿迁移到新选中的编辑方式。
    // Remember the editing preference and move any existing draft to the selected mode.
    blockEditModeSelect.value = blockEditMode;
    blockEditModeSelect.addEventListener("change", () => {
      if (activeBlockDraft && activeBlockDraft.saving) {
        blockEditModeSelect.value = blockEditMode;
        return;
      }
      captureBlockDraft();
      blockEditMode = blockEditModeSelect.value === "modal" ? "modal" : "inline";
      localStorage.setItem("vibedoc_block_edit_mode", blockEditMode);
      updateStatsPill();
      if (activeBlockDraft) {
        activeBlockDraft.mode = blockEditMode;
        showBlockEditor();
      }
    });
    syncTooltipToggleButton();
    if (btnToggleTooltip) {
      btnToggleTooltip.addEventListener("click", () => {
        shTooltipEnabled = !shTooltipEnabled;
        localStorage.setItem("vibedoc_sh_tooltip", shTooltipEnabled ? "1" : "0");
        if (!shTooltipEnabled) hideShTooltip();
        syncTooltipToggleButton();
      });
    }

    if (langSelect && window.VibeI18n) {
      langSelect.value = window.VibeI18n.getLang();
      langSelect.addEventListener("change", (e) => {
        window.VibeI18n.setLang(e.target.value);
        applyI18n();
      });
    }

    const reg = window.VibeThemeRegistry;
    const saved = reg.getSavedId();
    if (!reg.apply(saved)) reg.apply(reg.getDefaultId());
    refreshThemeSelect(reg.getCurrentId());

    themeSelect.addEventListener("change", (e) => {
      reg.apply(e.target.value);
    });

    // 主题列表或当前主题变化时（主题工作室保存/删除/导入），同步顶栏选择器
    window.addEventListener("vibedoc:themes-updated", () => refreshThemeSelect(reg.getCurrentId()));
    window.addEventListener("vibedoc:theme-changed", () => {
      if (themeSelect.value !== reg.getCurrentId()) refreshThemeSelect(reg.getCurrentId());
    });

    const customThemeBtn = document.getElementById("btn-custom-theme");
    if (customThemeBtn && !window.VibeLayout) {
      customThemeBtn.addEventListener("click", () => {
        window.VibeThemeStudio.open();
      });
    }
    if (window.VibeLayout && window.VibeLayout.syncPrefsSegmentedControls) {
      window.VibeLayout.syncPrefsSegmentedControls();
    }
  }

  function refreshThemeSelect(selectedId) {
    const list = window.VibeThemeRegistry.list();
    const esc = (s) =>
      window.VibeRendererRegistry && window.VibeRendererRegistry.escapeHtml
        ? window.VibeRendererRegistry.escapeHtml(String(s == null ? "" : s))
        : String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    themeSelect.innerHTML = list
      .map((t) => `<option value="${esc(t.id)}" ${t.id === selectedId ? "selected" : ""}>${t.custom ? "✦ " : ""}${esc(t.displayName || t.name)}</option>`)
      .join("");
  }

  // ---------------------------------------------------------------------------
  // 2. 项目文件夹读取器、紧凑项目识别卡片与可折叠层级目录树 (Hierarchical File Tree)
  // ---------------------------------------------------------------------------
  function ensureFileAncestorsExpanded(filepath) {
    if (!filepath || !filepath.includes("/")) return;
    const parts = filepath.split("/");
    let accum = "";
    for (let i = 0; i < parts.length - 1; i++) {
      accum = accum ? `${accum}/${parts[i]}` : parts[i];
      expandedFolders.add(accum);
    }
  }

  function initDefaultTreeExpansion() {
    expandedFolders.clear();
    expandedLargeFolders.clear();
    if (workspaceProfile && workspaceProfile.is_default) {
      expandedFolders.add("examples");
    }
    // 自动展开第一个 Skill 的主目录以及小体积 docs 目录，保持 outputs/attempts/templates 等默认收起
    if (workspaceProfile && Array.isArray(workspaceProfile.skills) && workspaceProfile.skills.length > 0) {
      const firstSkillPath = workspaceProfile.skills[0].path;
      ensureFileAncestorsExpanded(firstSkillPath);
    }
    const docsCount = workspaceFiles.filter((f) => f.startsWith("docs/")).length;
    if (docsCount > 0 && docsCount <= 12) {
      expandedFolders.add("docs");
    }
    if (currentFile && workspaceFiles.includes(currentFile)) {
      ensureFileAncestorsExpanded(currentFile);
    }
  }

  function renderWorkspaceHeader() {
    if (!workspaceProfile) return;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const esc = window.VibeRendererRegistry.escapeHtml;

    // 同步当前项目路径到直接输入框 (Direct Path Input)
    if (projectPathInput && document.activeElement !== projectPathInput) {
      projectPathInput.value = workspaceProfile.display_path || workspaceProfile.path || "";
    }

    // 渲染精简项目识别卡片 (单行类型徽章 + 可点击的 Skill 核心入口芯片，无重复路径与冗余后缀墙)
    if (projectProfileCard) {
      const typeLabel = isEn ? workspaceProfile.type_label_en : workspaceProfile.type_label_zh;
      const skills = workspaceProfile.skills || [];
      let skillsHtml = "";
      if (skills.length > 0) {
        const chipList = skills
          .slice(0, 6)
          .map((sk) => {
            const metaBadges = [];
            if (sk.scripts_count) metaBadges.push(`${sk.scripts_count}s`);
            if (sk.refs_count) metaBadges.push(`${sk.refs_count}r`);
            return `
              <div class="project-skill-chip" data-skill-path="${esc(sk.path)}" data-skill-folder="${esc(sk.folder)}" title="${esc(sk.description || sk.path)}">
                <span class="project-skill-name">${ico("sparkles", 12)} <b>${esc(sk.name)}</b></span>
                <span class="project-skill-meta">${metaBadges.join(" · ") || "SKILL"}</span>
              </div>
            `;
          })
          .join("");
        skillsHtml = `<div class="project-skills-summary">${chipList}</div>`;
      }

      const fileCountText = isEn ? `${workspaceProfile.total_files} files` : `${workspaceProfile.total_files} 个文件`;
      projectProfileCard.innerHTML = `
        <div class="project-profile-top">
          <span class="project-type-badge" title="${esc(typeLabel)}">${ico("folder", 12)} ${esc(typeLabel)}</span>
          <span class="sidebar-count-pill">${esc(fileCountText)}</span>
        </div>
        ${skillsHtml}
      `;

      projectProfileCard.querySelectorAll(".project-skill-chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          const skPath = chip.getAttribute("data-skill-path");
          if (skPath) {
            ensureFileAncestorsExpanded(skPath);
            openDocument(skPath);
          }
        });
      });
    }
  }

  function applyWorkspaceData(data, resetSelection) {
    workspaceFiles = data.files || [];
    workspaceProfile = data.workspace || null;
    workspacePresets = data.presets || [];
    workspaceFileMeta = data.file_meta || {};
    workspaceModules = data.modules || [];
    workspaceEdges = data.edges || [];
    workspaceCollabSummary = data.collab_summary || null;
    if (Object.prototype.hasOwnProperty.call(data, "remote") && window.VibeRemoteSSH && window.VibeRemoteSSH.syncSession) {
      window.VibeRemoteSSH.syncSession(data.remote || null);
    }
    if (resetSelection) {
      collabSelection.clear();
      openTabs = [];
    } else {
      const validSet = new Set(workspaceFiles);
      Array.from(collabSelection).forEach((p) => {
        if (!validSet.has(p)) collabSelection.delete(p);
      });
      openTabs = openTabs.filter((p) => validSet.has(p));
    }
    collapsedExplorerGroups.clear();
    // 在模块视图下，默认只展开前 3 个核心/含 @AI 的模块，避免长列表淹没焦点
    if (workspaceModules.length > 4) {
      workspaceModules.slice(3).forEach((m) => {
        if (!m.files.includes(currentFile)) collapsedExplorerGroups.add(`mod:${m.id}`);
      });
    }
  }

  function notifyCollabSelectionChanged() {
    renderExplorerCollabBar();
    window.dispatchEvent(
      new CustomEvent("vibedoc:collab-selection-changed", {
        detail: { files: Array.from(collabSelection) },
      })
    );
  }

  function toggleCollabFileSelection(filepath) {
    if (!filepath || !workspaceFiles.includes(filepath)) return;
    if (collabSelection.has(filepath)) {
      collabSelection.delete(filepath);
    } else {
      collabSelection.add(filepath);
    }
    renderFileList();
    notifyCollabSelectionChanged();
  }

  function addModuleToCollabSelection(moduleId) {
    const mod = workspaceModules.find((m) => m.id === moduleId);
    if (!mod || !Array.isArray(mod.files)) return;
    const allIn = mod.files.every((f) => collabSelection.has(f));
    if (allIn) {
      mod.files.forEach((f) => collabSelection.delete(f));
    } else {
      mod.files.forEach((f) => collabSelection.add(f));
    }
    renderFileList();
    notifyCollabSelectionChanged();
  }

  function buildFileTree(files) {
    const root = {
      name: "",
      path: "",
      folders: new Map(),
      files: [],
      totalCount: 0,
      hasSkillMd: false,
      tagTotals: { LOCK: 0, EDIT: 0, CONSTRAINT: 0, CONTEXT: 0, SKIP: 0 },
    };
    files.forEach((relPath) => {
      const parts = relPath.split("/");
      const fileName = parts[parts.length - 1];
      const fm = workspaceFileMeta[relPath];
      const tc = (fm && fm.tag_counts) || {};
      let cur = root;
      cur.totalCount++;
      let accumPath = "";
      for (let i = 0; i < parts.length - 1; i++) {
        const dirName = parts[i];
        accumPath = accumPath ? `${accumPath}/${dirName}` : dirName;
        if (!cur.folders.has(dirName)) {
          cur.folders.set(dirName, {
            name: dirName,
            path: accumPath,
            folders: new Map(),
            files: [],
            totalCount: 0,
            hasSkillMd: false,
            tagTotals: { LOCK: 0, EDIT: 0, CONSTRAINT: 0, CONTEXT: 0, SKIP: 0 },
          });
        }
        cur = cur.folders.get(dirName);
        cur.totalCount++;
        ["LOCK", "EDIT", "CONSTRAINT", "CONTEXT", "SKIP"].forEach((k) => {
          cur.tagTotals[k] += tc[k] || 0;
        });
        if (fileName.toUpperCase() === "SKILL.MD") {
          cur.hasSkillMd = true;
        }
      }
      cur.files.push({ name: fileName, path: relPath });
    });

    // 合并仅有单一子目录、无直接文件的空链节点（类似 VS Code Compact Folders），大幅减少目录点击层级
    function compactNode(node) {
      const nextFolders = new Map();
      node.folders.forEach((child) => {
        let cur = child;
        let label = child.name;
        while (cur.files.length === 0 && cur.folders.size === 1) {
          const only = Array.from(cur.folders.values())[0];
          label = `${label}/${only.name}`;
          cur = only;
        }
        compactNode(cur);
        nextFolders.set(cur.path, Object.assign({}, cur, { displayName: label }));
      });
      node.folders = nextFolders;
    }
    compactNode(root);
    return root;
  }

  function renderGovernanceMicroBadges(meta, isSkillMd, extLabel) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    const tc = (meta && meta.tag_counts) || {};
    const pills = [];
    if (tc.LOCK > 0) pills.push(`<span class="tree-gov-dot gov-lock" title="@AI:LOCK ×${tc.LOCK}">L${tc.LOCK}</span>`);
    if (tc.EDIT > 0) pills.push(`<span class="tree-gov-dot gov-edit" title="@AI:EDIT ×${tc.EDIT}">E${tc.EDIT}</span>`);
    if (tc.CONSTRAINT > 0) pills.push(`<span class="tree-gov-dot gov-constraint" title="@AI:CONSTRAINT ×${tc.CONSTRAINT}">C${tc.CONSTRAINT}</span>`);
    if (pills.length > 0) {
      return `<span class="tree-gov-group">${pills.join("")}</span>`;
    }
    if (isSkillMd) return `<span class="tree-skill-tag">SKILL</span>`;
    const linesStr = meta && meta.lines ? ` · ${meta.lines}L` : "";
    return `<span class="tree-ext-tag">${esc(extLabel)}${linesStr}</span>`;
  }

  function renderFileRowHtml(fileObj, opts) {
    const options = opts || {};
    const esc = window.VibeRendererRegistry.escapeHtml;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const f = fileObj.path;
    const name = fileObj.name;
    const meta = workspaceFileMeta[f] || null;
    const upperName = name.toUpperCase();
    const isSkillMd = upperName === "SKILL.MD";
    const extLabel = (name.split(".").pop() || "TXT").toUpperCase();
    const iconHtml = window.VibeIcons ? window.VibeIcons.fileIcon(f, { size: 13 }) : "";

    const isSelected = collabSelection.has(f);
    const govBadges = renderGovernanceMicroBadges(meta, isSkillMd, extLabel);
    const tc = (meta && meta.tag_counts) || {};
    const tipParts = [f];
    if (meta && meta.summary) tipParts.push(meta.summary);
    if (meta) {
      tipParts.push(
        `${meta.lines}L · ~${meta.tokens_est} tok · LOCK:${tc.LOCK || 0} EDIT:${tc.EDIT || 0} RULE:${tc.CONSTRAINT || 0} · Refs:${(meta.outgoing_count || 0) + (meta.incoming_count || 0)}`
      );
    }

    let subHint = "";
    if (options.showSubHint) {
      const relDir = options.stripModulePrefix && meta && meta.dir
        ? meta.dir.replace(new RegExp(`^${options.stripModulePrefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/?`), "")
        : (meta && meta.dir) || "";
      const summary = (meta && meta.summary) || "";
      const hintText = [relDir ? `${relDir}/` : "", summary].filter(Boolean).join(" · ");
      if (hintText) {
        subHint = `<div class="tree-file-sub">${esc(hintText)}</div>`;
      }
    }

    return `
      <div class="tree-file-row ${f === currentFile ? "active" : ""} ${isSelected ? "is-pinned" : ""} ${subHint ? "has-sub" : ""}" data-file="${esc(f)}" title="${esc(tipParts.join("\n"))}">
        <button type="button" class="tree-pin-btn ${isSelected ? "active" : ""}" data-pin-file="${esc(f)}" title="${
          isSelected
            ? isEn
              ? "Remove from Cross-File Working Set"
              : "移出跨文件编排篮"
            : isEn
            ? "Add to Cross-File Working Set"
            : "加入跨文件编排篮"
        }">${isSelected ? ico("check", 10) : ico("plus", 10)}</button>
        <div class="tree-file-body">
          <div class="tree-file-top">
            <div class="tree-file-left">
              <span class="tree-file-ico">${iconHtml}</span>
              <span class="tree-file-name">${esc(name)}</span>
            </div>
            ${govBadges}
          </div>
          ${subHint}
        </div>
      </div>
    `;
  }

  function renderTreeNodeHtml(node, forceExpandAll) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const pinnedFiles = [];
    const regularFiles = [];

    node.files.forEach((fObj) => {
      const up = fObj.name.toUpperCase();
      if (up === "SKILL.MD" || up === "README.MD") {
        pinnedFiles.push(fObj);
      } else {
        regularFiles.push(fObj);
      }
    });

    const folderHtmlList = Array.from(node.folders.values()).map((subFolder) => {
      const isExpanded = forceExpandAll || expandedFolders.has(subFolder.path);
      const chevron = ico(isExpanded ? "chevron-down" : "chevron-right", 12);
      const folderIcon = ico(subFolder.hasSkillMd ? "sparkles" : isExpanded ? "folder-open" : "folder", 13);
      const childrenHtml = isExpanded ? renderTreeNodeHtml(subFolder, forceExpandAll) : "";
      const tt = subFolder.tagTotals || {};
      const folderGov = [];
      if (tt.LOCK > 0) folderGov.push(`<span class="tree-gov-dot gov-lock" title="@AI:LOCK ×${tt.LOCK}">L${tt.LOCK}</span>`);
      if (tt.EDIT > 0) folderGov.push(`<span class="tree-gov-dot gov-edit" title="@AI:EDIT ×${tt.EDIT}">E${tt.EDIT}</span>`);
      return `
        <div class="tree-folder-wrap">
          <div class="tree-folder-row" data-folder-path="${esc(subFolder.path)}" title="${esc(subFolder.path)} (${subFolder.totalCount})">
            <div class="tree-folder-left">
              <span class="tree-chevron">${chevron}</span>
              <span class="tree-folder-ico">${folderIcon}</span>
              <span class="tree-folder-name">${esc(subFolder.displayName || subFolder.name)}</span>
            </div>
            <div class="tree-folder-right">
              ${folderGov.join("")}
              <span class="tree-count-badge">${subFolder.totalCount}</span>
            </div>
          </div>
          <div class="tree-folder-children ${isExpanded ? "" : "collapsed"}">
            ${childrenHtml}
          </div>
        </div>
      `;
    });

    const PAGE_LIMIT = 50;
    const showAllInFolder = expandedLargeFolders.has(node.path || "__ROOT__");
    const visibleRegular = showAllInFolder ? regularFiles : regularFiles.slice(0, PAGE_LIMIT);
    const hiddenCount = regularFiles.length - visibleRegular.length;

    const moreBtnHtml =
      hiddenCount > 0
        ? `<button class="tree-more-btn" data-more-folder="${esc(node.path || "__ROOT__")}">${
            isEn ? `+ Show ${hiddenCount} more files...` : `+ 展开其余 ${hiddenCount} 个文件...`
          }</button>`
        : "";

    return [
      ...pinnedFiles.map((f) => renderFileRowHtml(f)),
      ...folderHtmlList,
      ...visibleRegular.map((f) => renderFileRowHtml(f)),
      moreBtnHtml,
    ].join("");
  }

  function renderModulesViewHtml(filteredFiles, forceExpand) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const allowedSet = new Set(filteredFiles);
    const groups = [];

    if (workspaceModules.length > 0) {
      workspaceModules.forEach((mod) => {
        const modFiles = mod.files.filter((f) => allowedSet.has(f));
        if (modFiles.length) groups.push({ mod, files: modFiles });
      });
    } else if (filteredFiles.length > 0) {
      groups.push({
        mod: { id: "__all__", label: isEn ? "Workspace" : "工作区", icon: "", governed_count: 0, tag_totals: {} },
        files: filteredFiles,
      });
    }

    if (!groups.length) {
      return `<div class="explorer-empty">${isEn ? "No files match filter" : "没有匹配的文件"}</div>`;
    }

    return groups
      .map(({ mod, files }) => {
        const gKey = `mod:${mod.id}`;
        const isCollapsed = !forceExpand && collapsedExplorerGroups.has(gKey);
        const tt = mod.tag_totals || {};
        const allPinned = files.every((f) => collabSelection.has(f));
        const modBadges = [];
        if (tt.LOCK > 0) modBadges.push(`<span class="tree-gov-dot gov-lock" title="@AI:LOCK ×${tt.LOCK}">L${tt.LOCK}</span>`);
        if (tt.EDIT > 0) modBadges.push(`<span class="tree-gov-dot gov-edit" title="@AI:EDIT ×${tt.EDIT}">E${tt.EDIT}</span>`);
        if (tt.CONSTRAINT > 0) modBadges.push(`<span class="tree-gov-dot gov-constraint" title="@AI:CONSTRAINT ×${tt.CONSTRAINT}">C${tt.CONSTRAINT}</span>`);
        const rowsHtml = isCollapsed
          ? ""
          : files
              .map((f) =>
                renderFileRowHtml(
                  { name: f.split("/").pop(), path: f },
                  { showSubHint: true, stripModulePrefix: mod.id === "__root__" ? "" : mod.id }
                )
              )
              .join("");

        return `
          <div class="explorer-group-card">
            <div class="explorer-group-head" data-toggle-group="${esc(gKey)}">
              <div class="explorer-group-left">
                <span class="tree-chevron">${ico(isCollapsed ? "chevron-right" : "chevron-down", 12)}</span>
                <span class="explorer-group-ico">${ico(isCollapsed ? "folder" : "folder-open", 12)}</span>
                <span class="explorer-group-title">${esc(mod.label)}</span>
                <span class="tree-count-badge">${files.length}</span>
              </div>
              <div class="explorer-group-right">
                ${modBadges.join("")}
                <button type="button" class="btn-link-xs explorer-group-pin ${allPinned ? "is-all" : ""}" data-pin-module="${esc(mod.id)}" title="${
                  isEn ? "Toggle entire module in Cross-File Working Set" : "一键将整组模块加入/移出跨文件编排"
                }">${allPinned ? (isEn ? "✓ Added" : "✓ 已选") : isEn ? "+ Group" : "+ 全组"}</button>
              </div>
            </div>
            <div class="explorer-group-body ${isCollapsed ? "collapsed" : ""}">${rowsHtml}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderRolesViewHtml(filteredFiles, forceExpand) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const buckets = [
      { id: "edit_target", icon: "edit", zh: "AI 修改焦点 (@AI:EDIT)", en: "AI Edit Targets (@AI:EDIT)", files: [] },
      { id: "protected", icon: "lock", zh: "守护与红线 (LOCK / RULE)", en: "Protected / Rules (LOCK / RULE)", files: [] },
      { id: "annotated", icon: "book-open", zh: "背景与注释 (CONTEXT / SKIP)", en: "Context / Notes", files: [] },
      { id: "plain", icon: "file-text", zh: "普通未标注文件", en: "Unmarked Files", files: [] },
    ];
    const bucketMap = new Map(buckets.map((b) => [b.id, b]));
    filteredFiles.forEach((f) => {
      const meta = workspaceFileMeta[f];
      const lvl = (meta && meta.governed_level) || "plain";
      (bucketMap.get(lvl) || bucketMap.get("plain")).files.push(f);
    });

    const activeBuckets = buckets.filter((b) => b.files.length > 0);
    if (!activeBuckets.length) {
      return `<div class="explorer-empty">${isEn ? "No files match filter" : "没有匹配的文件"}</div>`;
    }

    return activeBuckets
      .map((b) => {
        const gKey = `role:${b.id}`;
        const isCollapsed = !forceExpand && collapsedExplorerGroups.has(gKey);
        const rowsHtml = isCollapsed
          ? ""
          : b.files
              .map((f) => renderFileRowHtml({ name: f.split("/").pop(), path: f }, { showSubHint: true }))
              .join("");
        return `
          <div class="explorer-group-card role-bucket-${esc(b.id)}">
            <div class="explorer-group-head" data-toggle-group="${esc(gKey)}">
              <div class="explorer-group-left">
                <span class="tree-chevron">${ico(isCollapsed ? "chevron-right" : "chevron-down", 12)}</span>
                <span class="explorer-group-ico">${ico(b.icon, 12)}</span>
                <span class="explorer-group-title">${esc(isEn ? b.en : b.zh)}</span>
              </div>
              <span class="tree-count-badge">${b.files.length}</span>
            </div>
            <div class="explorer-group-body ${isCollapsed ? "collapsed" : ""}">${rowsHtml}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderExplorerControls() {
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    if (explorerModeTabsEl) {
      const meta = {
        modules: { icon: "layers", label: isEn ? "Modules" : "模块" },
        tree: { icon: "list-tree", label: isEn ? "Tree" : "目录树" },
        roles: { icon: "target", label: isEn ? "Roles" : "角色" },
      };
      explorerModeTabsEl.querySelectorAll(".explorer-mode-tab").forEach((btn) => {
        const m = btn.getAttribute("data-explorer-mode");
        btn.classList.toggle("active", m === explorerMode);
        if (meta[m]) {
          btn.innerHTML = `${ico(meta[m].icon, 12)}<span>${meta[m].label}</span>`;
        }
      });
    }
    if (btnToggleTreeHeight) {
      btnToggleTreeHeight.textContent = explorerTall
        ? isEn
          ? "Compact"
          : "标准"
        : isEn
        ? "Expand"
        : "展开";
    }
    if (fileListEl) {
      fileListEl.classList.toggle("is-tall", explorerTall);
    }
    if (btnToggleTreeAll) {
      btnToggleTreeAll.style.display = explorerMode === "tree" ? "" : "none";
    }
    if (explorerFilterRowEl) {
      const governedCnt = workspaceFiles.filter((f) => workspaceFileMeta[f] && workspaceFileMeta[f].has_ai_tags).length;
      const editCnt = workspaceFiles.filter((f) => workspaceFileMeta[f] && workspaceFileMeta[f].tag_counts && workspaceFileMeta[f].tag_counts.EDIT > 0).length;
      const chips = [
        { id: "all", label: isEn ? "All" : "全部" },
        { id: "governed", label: `@AI ${governedCnt}` },
        { id: "edit", label: `EDIT ${editCnt}` },
        { id: "code", label: isEn ? "Code" : "代码" },
        { id: "doc", label: isEn ? "Docs" : "文档" },
      ];
      explorerFilterRowEl.innerHTML = chips
        .map(
          (c) =>
            `<button type="button" class="explorer-filter-chip ${explorerFilter === c.id ? "active" : ""}" data-exp-filter="${c.id}">${c.label}</button>`
        )
        .join("");
      explorerFilterRowEl.querySelectorAll("[data-exp-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          explorerFilter = btn.getAttribute("data-exp-filter") || "all";
          renderFileList();
        });
      });
    }
  }

  function renderExplorerCollabBar() {
    if (!explorerCollabBarEl) return;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const count = collabSelection.size;
    if (count === 0) {
      explorerCollabBarEl.classList.add("hidden");
      explorerCollabBarEl.innerHTML = "";
      return;
    }
    explorerCollabBarEl.classList.remove("hidden");
    explorerCollabBarEl.innerHTML = `
      <span class="explorer-collab-count">${ico("link", 12)} ${isEn ? `${count} selected` : `已选 ${count} 个文件`}</span>
      <div class="explorer-collab-actions">
        <button type="button" id="btn-explorer-open-multi" class="btn btn-primary btn-xs">${ico("flask", 11)} ${isEn ? "Orchestrate" : "跨文件编排"}</button>
        <button type="button" id="btn-explorer-clear-multi" class="btn-link-xs">${isEn ? "Clear" : "清空"}</button>
      </div>
    `;
    const openBtn = explorerCollabBarEl.querySelector("#btn-explorer-open-multi");
    if (openBtn) {
      openBtn.addEventListener("click", () => {
        if (window.VibeDocHost && window.VibeDocHost.openLabMultifile) {
          window.VibeDocHost.openLabMultifile(Array.from(collabSelection));
        }
      });
    }
    const clearBtn = explorerCollabBarEl.querySelector("#btn-explorer-clear-multi");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        collabSelection.clear();
        renderFileList();
        notifyCollabSelectionChanged();
      });
    }
  }

  function getFilteredWorkspaceFiles() {
    const q = treeSearchQuery.trim().toLowerCase();
    return workspaceFiles.filter((f) => {
      const meta = workspaceFileMeta[f];
      if (explorerFilter === "governed" && !(meta && meta.has_ai_tags)) return false;
      if (explorerFilter === "edit" && !(meta && meta.tag_counts && meta.tag_counts.EDIT > 0)) return false;
      if (explorerFilter === "code") {
        const cat = meta && meta.language && meta.language.category;
        if (cat && !["code", "markup", "style"].includes(cat)) return false;
      }
      if (explorerFilter === "doc") {
        const cat = meta && meta.language && meta.language.category;
        if (cat && !["doc", "config"].includes(cat)) return false;
      }
      if (q) {
        const hay = `${f} ${(meta && meta.summary) || ""} ${(meta && meta.module_label) || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderFileList() {
    if (!fileListEl) return;
    renderExplorerControls();
    const q = treeSearchQuery.trim();
    const filtered = getFilteredWorkspaceFiles();

    if (sidebarFileCount) {
      sidebarFileCount.textContent =
        q || explorerFilter !== "all" ? `${filtered.length}/${workspaceFiles.length}` : `${workspaceFiles.length}`;
    }

    const forceExpand = Boolean(q || explorerFilter !== "all");
    if (explorerMode === "modules") {
      fileListEl.innerHTML = renderModulesViewHtml(filtered, forceExpand);
    } else if (explorerMode === "roles") {
      fileListEl.innerHTML = renderRolesViewHtml(filtered, forceExpand);
    } else {
      const treeRoot = buildFileTree(filtered);
      fileListEl.innerHTML = renderTreeNodeHtml(treeRoot, forceExpand);
    }

    // 绑定模块/角色分组折叠
    fileListEl.querySelectorAll("[data-toggle-group]").forEach((head) => {
      head.addEventListener("click", (e) => {
        if (e.target.closest("[data-pin-module]")) return;
        const key = head.getAttribute("data-toggle-group");
        if (!key) return;
        if (collapsedExplorerGroups.has(key)) collapsedExplorerGroups.delete(key);
        else collapsedExplorerGroups.add(key);
        renderFileList();
      });
    });

    // 绑定模块一键全选加入跨文件编排篮
    fileListEl.querySelectorAll("[data-pin-module]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const modId = btn.getAttribute("data-pin-module");
        if (modId) addModuleToCollabSelection(modId);
      });
    });

    // 绑定单文件加入/移出跨文件编排篮
    fileListEl.querySelectorAll("[data-pin-file]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const f = btn.getAttribute("data-pin-file");
        if (f) toggleCollabFileSelection(f);
      });
    });

    // 绑定目录折叠/展开点击事件
    fileListEl.querySelectorAll(".tree-folder-row").forEach((row) => {
      row.addEventListener("click", (e) => {
        e.stopPropagation();
        const folderPath = row.getAttribute("data-folder-path");
        if (!folderPath) return;
        if (expandedFolders.has(folderPath)) {
          expandedFolders.delete(folderPath);
        } else {
          expandedFolders.add(folderPath);
        }
        renderFileList();
      });
    });

    // 绑定“展开其余 N 个文件”按钮
    fileListEl.querySelectorAll(".tree-more-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const folderKey = btn.getAttribute("data-more-folder");
        if (folderKey) {
          expandedLargeFolders.add(folderKey);
          renderFileList();
        }
      });
    });

    // 绑定文件点击打开事件
    fileListEl.querySelectorAll(".tree-file-row").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest(".tree-pin-btn")) return;
        const f = row.getAttribute("data-file");
        if (f) openDocument(f);
      });
    });

    // 更新“收起目录 / 展开目录”按钮文案
    if (btnToggleTreeAll && window.VibeI18n) {
      const hasExpanded = expandedFolders.size > 0;
      btnToggleTreeAll.textContent = window.VibeI18n.t(hasExpanded ? "btn_collapse_all" : "btn_expand_all");
    }
    renderExplorerCollabBar();
  }

  async function refreshWorkspaceIndex() {
    try {
      const res = await fetch("/api/workspace/graph");
      if (!res.ok) return null;
      const data = await res.json();
      if (data && data.ok) {
        workspaceFileMeta = data.files_meta || {};
        workspaceModules = data.modules || [];
        workspaceEdges = data.edges || [];
        workspaceCollabSummary = data.summary || null;
        renderFileList();
        window.dispatchEvent(new CustomEvent("vibedoc:workspace-graph-updated", { detail: data }));
      }
      return data;
    } catch (_e) {
      return null;
    }
  }

  async function loadFileList() {
    const res = await fetch("/api/files");
    const data = await res.json();
    applyWorkspaceData(data, false);
    initDefaultTreeExpansion();
    renderWorkspaceHeader();
    renderFileList();
    window.dispatchEvent(new CustomEvent("vibedoc:workspace-changed", { detail: { workspace: workspaceProfile } }));
    return data;
  }

  async function switchWorkspace(targetPath) {
    if (!(await canLeaveDocument())) return;
    // 工作区切换时冻结旧文档，防止异步响应把草稿和路径错配。
    // Freeze the old document during workspace changes to prevent drafts from being paired with a new path.
    workspaceLoading = true;
    ++documentRequestId;
    documentLoading = false;
    rawTextarea.readOnly = true;
    document.getElementById("btn-save-raw").disabled = true;
    try {
      const res = await fetch("/api/workspace/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: targetPath }),
      });
      const data = await res.json();
      if (!data.ok) {
        uiNotify(data.error || "Failed to open folder", "err");
        return;
      }
      treeSearchQuery = "";
      explorerFilter = "all";
      if (fileSearchInput) fileSearchInput.value = "";
      const nextFile = data.initial_file || (data.files && data.files[0]) || "";
      if (nextFile) currentFile = nextFile;
      applyWorkspaceData(data, true);
      initDefaultTreeExpansion();
      if (projectPathInput && workspaceProfile) {
        projectPathInput.value = workspaceProfile.display_path || workspaceProfile.path || "";
      }
      if (window.VibeLayout && window.VibeLayout.setPathEditorOpen) {
        window.VibeLayout.setPathEditorOpen(false);
      }
      renderWorkspaceHeader();
      renderFileList();
      window.dispatchEvent(new CustomEvent("vibedoc:workspace-changed", { detail: { workspace: workspaceProfile } }));
      workspaceLoading = false;
      if (nextFile) {
        await openDocument(nextFile);
      } else {
        clearDocumentView();
      }
    } finally {
      workspaceLoading = false;
      rawTextarea.readOnly = documentLoading || rawSaving;
      document.getElementById("btn-save-raw").disabled = documentLoading || rawSaving;
    }
  }

  // 空项目不继续显示上一个项目的文档，避免错误的保存目标。
  // Empty workspaces must not retain the previous document or its save target.
  function clearDocumentView() {
    currentFile = "";
    setDocumentSnapshot(null, "", "");
    contentNav?.clear();
    const en = window.VibeI18n && window.VibeI18n.getLang() === "en";
    viewBlocksEl.innerHTML = `
      <div class="doc-state-card">
        <div class="doc-state-ico">${ico("folder-open", 20)}</div>
        <div class="doc-state-title">${en ? "No documents in this workspace" : "当前目录暂无可渲染文档"}</div>
        <div class="doc-state-desc">${en ? "Create a new @AI-annotated document or switch to another local project folder." : "你可以直接新建一份支持 @AI:* 协议的文档，或切换到其他本地项目目录。"}</div>
        <div class="doc-state-actions">
          <button type="button" class="btn btn-primary" data-empty-act="new">${ico("file-plus", 13)}<span>${en ? "New Document" : "新建文档"}</span></button>
          <button type="button" class="btn" data-empty-act="open">${ico("folder-open", 13)}<span>${en ? "Open Folder…" : "打开其他文件夹…"}</span></button>
        </div>
      </div>
    `;
    const newBtn = viewBlocksEl.querySelector('[data-empty-act="new"]');
    const openBtn = viewBlocksEl.querySelector('[data-empty-act="open"]');
    if (newBtn) newBtn.addEventListener("click", () => document.getElementById("btn-new-file").click());
    if (openBtn) openBtn.addEventListener("click", () => document.getElementById("btn-pick-folder").click());
    outlineListEl.replaceChildren();
    document.getElementById("flowchart-stage-container").replaceChildren();
    currentFilePill.textContent = "—";
    currentStatsPill.textContent = "";
  }

  function renderDocumentLoadingSkeleton() {
    viewBlocksEl.innerHTML = `
      <div class="doc-skeleton-wrap" aria-busy="true">
        <div class="doc-skeleton-card">
          <div class="doc-skeleton-line" style="width:38%"></div>
          <div class="doc-skeleton-line" style="width:76%"></div>
        </div>
        <div class="doc-skeleton-card">
          <div class="doc-skeleton-line" style="width:28%"></div>
          <div class="doc-skeleton-line" style="width:92%"></div>
          <div class="doc-skeleton-line" style="width:64%"></div>
        </div>
        <div class="doc-skeleton-card">
          <div class="doc-skeleton-line" style="width:34%"></div>
          <div class="doc-skeleton-line" style="width:84%"></div>
        </div>
      </div>
    `;
  }

  function renderDocumentErrorState(filepath, reason) {
    contentNav?.clear();
    const esc = window.VibeRendererRegistry.escapeHtml;
    const en = window.VibeI18n && window.VibeI18n.getLang() === "en";
    viewBlocksEl.innerHTML = `
      <div class="doc-state-card is-error" role="alert">
        <div class="doc-state-ico">${ico("alert-triangle", 20)}</div>
        <div class="doc-state-title">${en ? "Unable to load document" : "文档加载失败"}</div>
        <div class="doc-state-desc">${esc(filepath || "")}${reason ? ` · ${esc(reason)}` : ""}</div>
        <div class="doc-state-actions">
          <button type="button" class="btn btn-primary" data-err-retry="1">${ico("refresh-cw", 13)}<span>${en ? "Retry" : "重试"}</span></button>
        </div>
      </div>
    `;
    const retryBtn = viewBlocksEl.querySelector("[data-err-retry]");
    if (retryBtn && filepath) retryBtn.addEventListener("click", () => openDocument(filepath));
  }

  function initProjectReaderControls() {
    const btnPick = document.getElementById("btn-pick-folder");
    const btnLoadPath = document.getElementById("btn-load-path");
    const btnResetWorkspace = document.getElementById("btn-reset-workspace");

    if (btnPick) {
      btnPick.addEventListener("click", async () => {
        if (!(await canLeaveDocument())) return;
        if (window.__VIBEDOC_NATIVE_APP__) {
          const curDir = (workspaceProfile && workspaceProfile.path) || "";
          const pickedPath = window.prompt("__VIBEDOC_PICK_FOLDER__", curDir);
          if (pickedPath && pickedPath.trim()) {
            await switchWorkspace(pickedPath.trim());
          }
          return;
        }

        workspaceLoading = true;
        ++documentRequestId;
        documentLoading = false;
        rawTextarea.readOnly = true;
        document.getElementById("btn-save-raw").disabled = true;
        try {
          const res = await fetch("/api/workspace/pick", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({}),
          });
          const data = await res.json();
          if (data.cancelled) return;
          if (!data.ok) {
            uiNotify(data.error || "Folder picker failed", "err");
            return;
          }
          treeSearchQuery = "";
          explorerFilter = "all";
          if (fileSearchInput) fileSearchInput.value = "";
          const nextFile = data.initial_file || (data.files && data.files[0]) || "";
          if (nextFile) currentFile = nextFile;
          applyWorkspaceData(data, true);
          initDefaultTreeExpansion();
          renderWorkspaceHeader();
          renderFileList();
          window.dispatchEvent(new CustomEvent("vibedoc:workspace-changed", { detail: { workspace: workspaceProfile } }));
          workspaceLoading = false;
          if (nextFile) await openDocument(nextFile);
          else clearDocumentView();
        } finally {
          workspaceLoading = false;
          rawTextarea.readOnly = documentLoading || rawSaving;
          document.getElementById("btn-save-raw").disabled = documentLoading || rawSaving;
        }
      });
    }

    if (btnLoadPath && projectPathInput) {
      const triggerLoadInput = async () => {
        const val = projectPathInput.value.trim();
        if (!val) return;
        await switchWorkspace(val);
      };
      btnLoadPath.addEventListener("click", triggerLoadInput);
      projectPathInput.addEventListener("keydown", async (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          await triggerLoadInput();
        }
      });
    }

    if (btnResetWorkspace) {
      btnResetWorkspace.addEventListener("click", async () => {
        await switchWorkspace("default");
      });
    }

    if (fileSearchInput) {
      fileSearchInput.addEventListener("input", (e) => {
        treeSearchQuery = e.target.value || "";
        renderFileList();
      });
    }

    if (explorerModeTabsEl) {
      explorerModeTabsEl.querySelectorAll(".explorer-mode-tab").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextMode = btn.getAttribute("data-explorer-mode");
          if (!nextMode || nextMode === explorerMode) return;
          explorerMode = nextMode;
          localStorage.setItem("vibedoc_explorer_mode", explorerMode);
          renderFileList();
        });
      });
    }

    if (btnToggleTreeHeight) {
      btnToggleTreeHeight.addEventListener("click", () => {
        explorerTall = !explorerTall;
        localStorage.setItem("vibedoc_explorer_tall", explorerTall ? "1" : "0");
        renderFileList();
      });
    }

    if (btnToggleTreeAll) {
      btnToggleTreeAll.addEventListener("click", () => {
        if (expandedFolders.size > 0) {
          expandedFolders.clear();
        } else {
          // 展开所有一级目录
          workspaceFiles.forEach((f) => {
            if (f.includes("/")) expandedFolders.add(f.split("/")[0]);
          });
        }
        renderFileList();
      });
    }
  }

  function displayDocument(filepath, data) {
    currentFile = filepath;
    localStorage.setItem("vibedoc_current_file", filepath);
    ensureFileAncestorsExpanded(filepath);
    setDocumentSnapshot(data.parsed, data.raw_text, data.base_digest);

    // 确保 .txt 文档的 ==== / ---- 抬头横幅始终注入流程图目录节点
    if (
      filepath.toLowerCase().endsWith(".txt") &&
      currentDocData &&
      currentDocData.flowchart &&
      Array.isArray(currentDocData.flowchart.nodes) &&
      !currentDocData.flowchart.nodes.some((n) => n.node_type === "heading")
    ) {
      const firstSeg = (currentDocData.segments || [])[0];
      if (firstSeg && firstSeg.kind === "text") {
        const sLines = firstSeg.raw_text.split("\n");
        let idx = 0;
        while (idx < sLines.length && !/^[=-]{4,}$/.test(sLines[idx].trim())) idx++;
        if (idx < sLines.length) {
          const bStart = idx;
          idx++;
          const bContent = [];
          while (idx < sLines.length && !/^[=-]{4,}$/.test(sLines[idx].trim())) {
            if (sLines[idx].trim()) bContent.push(sLines[idx].trim());
            idx++;
          }
          if (idx < sLines.length && bContent.length > 0) {
            currentDocData.flowchart.nodes.unshift({
              id: `txt_banner_${firstSeg.id}_${bStart}`,
              seg_id: firstSeg.id,
              node_type: "heading",
              level: 1,
              tag: "SECTION",
              title: bContent[0],
              subtitle: bContent.slice(1).join(" · ") || `L${firstSeg.start_line + bStart}`,
              start_line: firstSeg.start_line + bStart,
              end_line: firstSeg.start_line + idx,
            });
          }
        }
      }
    }

    renderFileBreadcrumb(filepath);
    registerOpenTab(filepath);
    updateStatsPill();

    renderBlockCanvas();
    renderOutline();
    renderFileList();
    window.dispatchEvent(new CustomEvent("vibedoc:document-loaded", { detail: { path: filepath } }));
  }

  async function openDocument(filepath, targetAnchorOrLine, mapTarget) {
    if (!(await canLeaveDocument())) return false;
    if (mapTarget && (mapTarget.workspace !== workspaceProfile?.path || !mapTarget.active())) return false;
    // 只应用最后一次读取响应；等待期间不允许基于旧文档新建草稿。
    // Apply only the latest read response; do not start drafts against the old document while loading.
    const requestId = ++documentRequestId;
    documentLoading = true;
    rawTextarea.readOnly = true;
    document.getElementById("btn-save-raw").disabled = true;
    const skeletonTimer = window.setTimeout(() => {
      if (!mapTarget && documentLoading && requestId === documentRequestId) {
        renderDocumentLoadingSkeleton();
      }
    }, 120);
    try {
      const res = await fetch(`/api/document?path=${encodeURIComponent(filepath)}`);
      window.clearTimeout(skeletonTimer);
      if (requestId !== documentRequestId) return false;
      if (!res.ok) {
        if (mapTarget) return false;
        const fallback =
          (workspaceProfile && workspaceProfile.skills && workspaceProfile.skills[0] && workspaceProfile.skills[0].path) ||
          workspaceFiles[0];
        if (fallback && filepath !== fallback) {
          return openDocument(fallback);
        }
        renderDocumentErrorState(filepath, `HTTP ${res.status}`);
        return false;
      }
      const data = await res.json();
      if (requestId !== documentRequestId) return false;
      if (mapTarget && (!mapTarget.active() || mapTarget.workspace !== workspaceProfile?.path ||
          data.path !== filepath || (mapTarget.digest && mapTarget.digest !== data.base_digest))) return false;
      displayDocument(filepath, data);
      if (targetAnchorOrLine) {
        scrollToAnchorOrLine(targetAnchorOrLine);
      } else if (viewBlocksEl.style.display !== "none") {
        viewBlocksEl.closest(".main-stage").scrollTop = 0;
      }
      return true;
    } catch (err) {
      window.clearTimeout(skeletonTimer);
      if (!mapTarget && requestId === documentRequestId) {
        renderDocumentErrorState(filepath, err && err.message ? err.message : "");
      }
      return false;
    } finally {
      window.clearTimeout(skeletonTimer);
      if (requestId === documentRequestId) {
        documentLoading = false;
        rawTextarea.readOnly = rawSaving;
        document.getElementById("btn-save-raw").disabled = rawSaving;
        updateDirtyIndicator();
      }
    }
  }

  // ---------------------------------------------------------------------------
  // 3. 渲染主画布、处理文档内所有超链接点击与左侧 @AI:* 架构大纲
  // ---------------------------------------------------------------------------
  function normalizeRelativePath(baseDir, relTarget) {
    const combined = baseDir ? `${baseDir}/${relTarget}` : relTarget;
    const parts = combined.split("/");
    const resolved = [];
    for (const p of parts) {
      if (!p || p === ".") continue;
      if (p === "..") {
        resolved.pop();
      } else {
        resolved.push(p);
      }
    }
    return resolved.join("/");
  }

  function resolveReferencedWorkspaceFile(refPath) {
    if (!refPath || !workspaceFiles.length) return null;
    let cleanRef = decodeURIComponent(refPath.trim()).split("#")[0].split("?")[0];
    if (cleanRef.startsWith("file://")) {
      cleanRef = cleanRef.replace(/^file:\/\//, "");
      if (workspaceProfile && workspaceProfile.path && cleanRef.startsWith(workspaceProfile.path + "/")) {
        cleanRef = cleanRef.slice(workspaceProfile.path.length + 1);
      }
    }
    cleanRef = cleanRef.replace(/^\.\//, "");
    if (!cleanRef) return null;

    const tryMatchWithExts = (basePath) => {
      if (!basePath) return null;
      if (workspaceFiles.includes(basePath)) return basePath;
      const tail = basePath.split("/").pop() || "";
      if (!tail.includes(".")) {
        const suffixes = [".cjs", ".js", ".mjs", ".json", ".ts", ".tsx", ".jsx", "/index.cjs", "/index.js", "/index.mjs", "/index.ts"];
        for (const ext of suffixes) {
          const cand = basePath + ext;
          if (workspaceFiles.includes(cand)) return cand;
        }
      }
      return null;
    };

    // 1. 相对于当前打开文档所在目录解析 (支持 ./、../ 以及 CommonJS 无后缀 require('./config'))
    const curDir = currentFile.includes("/") ? currentFile.slice(0, currentFile.lastIndexOf("/")) : "";
    if (curDir) {
      const relMatch = tryMatchWithExts(normalizeRelativePath(curDir, cleanRef));
      if (relMatch) return relMatch;
    }

    // 2. 直接相对于工作区根目录匹配
    const rootMatch = tryMatchWithExts(normalizeRelativePath("", cleanRef));
    if (rootMatch) return rootMatch;

    // 3. 后缀模糊匹配（例如在根 README 引用某个子技能内的文件）
    const suffixMatch = workspaceFiles.find(
      (f) => f === cleanRef || f.endsWith("/" + cleanRef) || f.toLowerCase().endsWith("/" + cleanRef.toLowerCase())
    );
    return suffixMatch || null;
  }

  function scrollToAnchorOrLine(hashStr) {
    if (!hashStr) return;
    const clean = decodeURIComponent(hashStr.replace(/^#/, "")).trim();
    if (!clean) return;

    // 1. 行号定位 (#L20 或 #L20-L30)
    const lineMatch = clean.match(/^L?(\d+)/i);
    if (lineMatch && currentDocData) {
      const lineNum = parseInt(lineMatch[1], 10);
      const seg = currentDocData.segments.find((s) => lineNum >= s.start_line && lineNum <= s.end_line);
      if (seg) {
        const dom = viewBlocksEl.querySelector(`[data-seg-id="${seg.id}"]`);
        if (dom) {
          dom.scrollIntoView({ behavior: "smooth", block: "center" });
          return;
        }
      }
    }

    // 2. 章节标题文本或 slug 匹配
    const slugify = (str) =>
      String(str || "")
        .toLowerCase()
        .replace(/[^\w\u4e00-\u9fa5\- ]+/g, "")
        .trim()
        .replace(/\s+/g, "-");
    const targetSlug = slugify(clean);
    const headings = viewBlocksEl.querySelectorAll(".md-heading, .txt-banner-title, .flow-node-title");
    for (const h of headings) {
      const text = (h.textContent || "").trim();
      if (text.toLowerCase().includes(clean.toLowerCase()) || slugify(text) === targetSlug) {
        h.scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
    }
  }

  async function handleHyperlinkClick(rawHref) {
    if (!rawHref) return;
    const href = rawHref.trim();

    // 1. 当前文档内锚点跳转 (#section)
    if (href.startsWith("#")) {
      scrollToAnchorOrLine(href);
      return;
    }

    // 2. 外部网页链接 (http:// / https:// / mailto:) -> 调用系统默认浏览器打开
    if (/^(https?:\/\/|mailto:)/i.test(href)) {
      await fetch("/api/open_external", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: href }),
      });
      return;
    }

    // 3. 项目内相对路径或 file:// 链接 -> 直接在 VibeDoc 内打开目标文档并定位
    const hashIdx = href.indexOf("#");
    const hashPart = hashIdx >= 0 ? href.slice(hashIdx) : "";
    const targetFile = resolveReferencedWorkspaceFile(href);
    if (targetFile) {
      await openDocument(targetFile, hashPart);
      return;
    }

    // 4. 若是 file:// 指向工作区外部的本地文件或目录，尝试切换工作区或用系统打开
    if (href.startsWith("file://")) {
      const fsPath = decodeURIComponent(href.replace(/^file:\/\//, "").split("#")[0]);
      await switchWorkspace(fsPath);
    }
  }

  // 悬浮窗单例：用于即时展示 Shell 常见函数 / 内置命令 / 脚本内自定义函数的意义说明
  let shTooltipEl = null;
  function ensureShTooltip() {
    if (!shTooltipEl) {
      shTooltipEl = document.createElement("div");
      shTooltipEl.id = "sh-hover-tooltip";
      shTooltipEl.className = "sh-hover-tooltip hidden";
      document.body.appendChild(shTooltipEl);
    }
    return shTooltipEl;
  }

  function showShTooltip(targetEl, evt) {
    // 仅在顶栏开启了「💡 函数释义: 开」或用户按住 Option/Alt 键悬停时才弹出释义悬浮窗
    if (!shTooltipEnabled && !(evt && evt.altKey)) return;

    const token = targetEl.getAttribute("data-sh-token");
    if (!token || !window.VibeRendererRegistry.getShellTokenDoc) return;
    const doc = window.VibeRendererRegistry.getShellTokenDoc(token);
    if (!doc) return;

    const tip = ensureShTooltip();
    const esc = window.VibeRendererRegistry.escapeHtml;
    const formattedDesc = esc(doc.desc)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, '<code class="sh-tip-inline-code">$1</code>');

    tip.innerHTML = `
      <div class="sh-tip-head">
        <span class="sh-tip-cat">${esc(doc.category)}</span>
        <code class="sh-tip-token">${esc(doc.token)}</code>
      </div>
      <div class="sh-tip-body">${formattedDesc}</div>
    `;
    tip.classList.remove("hidden");

    const rect = targetEl.getBoundingClientRect();
    const tipRect = tip.getBoundingClientRect();
    let top = rect.top - tipRect.height - 8;
    if (top < 12) {
      top = rect.bottom + 8;
    }
    let left = rect.left + rect.width / 2 - tipRect.width / 2;
    left = Math.max(12, Math.min(left, window.innerWidth - tipRect.width - 12));

    tip.style.top = `${Math.round(top)}px`;
    tip.style.left = `${Math.round(left)}px`;
  }

  function hideShTooltip() {
    if (shTooltipEl) {
      shTooltipEl.classList.add("hidden");
    }
  }

  function hasManualSourceDraft() {
    return rawTextarea.value !== currentRawText && rawTextarea.value !== taskDraftText;
  }

  function refreshContentNavigation() {
    if (!contentNav || !currentDocData) return;
    contentNav.update(currentFile, taskDraftText ?? currentRawText, currentDocData, taskDraftText !== null, workspaceProfile?.path);
    contentNav.setBusy(Boolean(rawSaving || documentLoading || workspaceLoading || activeBlockDraft), hasManualSourceDraft());
  }

  function stageTask(item) {
    if (documentLoading || workspaceLoading || rawSaving || activeBlockDraft || !currentDocData || hasManualSourceDraft()) return;
    const text = window.VibeContentIndex.toggleTask(rawTextarea.value, item, currentRawText);
    if (text === null) return;
    taskDraftText = text === currentRawText ? null : text;
    rawTextarea.value = text;
    refreshContentNavigation();
    updateDirtyIndicator();
  }

  function navigateContent(item, source) {
    if (documentLoading || workspaceLoading || rawSaving || !currentDocData || hasManualSourceDraft()) return;
    if (source && activeBlockDraft) return;
    const tab = document.querySelector(source ? '.mode-tab[data-mode="raw"]' : '.mode-tab[data-mode="blocks"]');
    tab?.click();
    if (source) {
      revealSourceLine(item.line);
      return;
    }
    const target = viewBlocksEl.querySelector(`[data-content-line="${item.line}"]`) ||
      viewBlocksEl.querySelector(`.block-segment[data-seg-id="${item.segId}"]`);
    if (!target) return;
    target.scrollIntoView({ block: "center" });
    viewBlocksEl.querySelector(".cn-target")?.classList.remove("cn-target");
    target.classList.add("cn-target");
  }

  function renderBlockCanvas() {
    if (!currentDocData) return;
    hideShTooltip();

    // 预扫描当前 Shell 脚本内的所有自定义函数，确保跨段调用也能高亮并悬浮显示函数释义
    if (window.VibeRendererRegistry.clearLocalShellFuncs) {
      window.VibeRendererRegistry.clearLocalShellFuncs();
      if (/\.(sh|bash|zsh)$/i.test(currentFile || "")) {
        currentDocData.segments.forEach((seg) => {
          const lines = (seg.raw_text || "").split("\n");
          const comments = [];
          lines.forEach((l) => {
            const t = l.trim();
            if (t.startsWith("#") && !t.startsWith("#!")) {
              const c = t.replace(/^#+\s*[=-]*\s*|\s*[=-]*$/g, "").trim();
              if (c && !/^[-=*_~]{3,}$/.test(c) && !c.startsWith("@AI:")) {
                comments.push(c);
              }
            } else if (t) {
              const fnM =
                t.match(/^function\s+([a-zA-Z_][a-zA-Z0-9_-]*)\s*(?:\(\s*\))?\s*\{?/) ||
                t.match(/^([a-zA-Z_][a-zA-Z0-9_-]*)\s*\(\s*\)\s*\{?/);
              if (fnM) {
                window.VibeRendererRegistry.registerLocalShellFunc(fnM[1], {
                  line: seg.start_line,
                  desc: seg.purpose_comment || comments.join(" · ") || `定义于 L${seg.start_line}-${seg.end_line} 的脚本函数`,
                });
              }
            }
          });
        });
      }
    }

    // 每个解析块只使用一个容器，避免嵌套卡片重复打开同一份原文。
    // Use one host per parsed block so nested cards cannot open duplicate copies of its source.
    const html = currentDocData.segments
      .map((seg) => {
        const editing = activeBlockDraft && activeBlockDraft.mode === "inline" && activeBlockDraft.segment.id === seg.id;
        const body = editing ? renderInlineEditorMarkup(seg) : window.VibeRendererRegistry.renderSegment(seg, currentFile);
        const esc = window.VibeRendererRegistry.escapeHtml;
        return `<div class="block-segment" data-seg-id="${esc(seg.id)}" tabindex="-1">${body}</div>`;
      })
      .join("");
    viewBlocksEl.innerHTML = html;
    window.VibeTableExplorer?.mount(viewBlocksEl, currentDocData.segments);
    refreshContentNavigation();

    // 0. 绑定所有 Shell 常见函数/命令/内置变量的悬浮窗释义 (.sh-has-tip)
    viewBlocksEl.querySelectorAll(".sh-has-tip[data-sh-token]").forEach((tokEl) => {
      tokEl.addEventListener("mouseenter", (e) => showShTooltip(tokEl, e));
      tokEl.addEventListener("mouseleave", hideShTooltip);
    });

    // 1. 优先绑定画布内所有超链接 (.md-link) 与行内文件引用 (.md-file-ref) 点击事件
    viewBlocksEl.querySelectorAll("[data-vibe-href], a.md-link").forEach((linkEl) => {
      linkEl.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const rawHref = linkEl.getAttribute("data-vibe-href") || linkEl.getAttribute("href") || "";
        handleHyperlinkClick(rawHref);
      });
    });

    // 统一块级点击入口，保留链接与选词行为，编辑器内部点击不重新打开。
    // Route clicks once per block, preserving links and selection without reopening editor controls.
    viewBlocksEl.querySelectorAll(".block-segment").forEach((host) => {
      host.addEventListener("click", (e) => {
        if (e.target.closest(".inline-block-editor, a, button, input, select, textarea, [data-vibe-href]")) return;
        const sel = window.getSelection ? window.getSelection().toString().trim() : "";
        if (sel.length > 0 && !(e.target && e.target.closest && e.target.closest(".module-edit-pill"))) {
          return;
        }
        const segId = host.dataset.segId;
        const seg = currentDocData.segments.find((s) => s.id === segId);
        if (seg) openBlockEditor(seg);
      });
      host.addEventListener("keydown", (e) => {
        if (!e.target.matches(".ai-card, .py-interactive-block, .block-segment")) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          const seg = currentDocData.segments.find((s) => s.id === host.dataset.segId);
          if (seg) openBlockEditor(seg);
        }
      });
    });
    bindInlineEditor();
  }

  function bindFlowchartClicks(rootEl) {
    if (!rootEl || !currentDocData) return;

    // 点击 🔗 scripts/... 或 references/... 依赖徽章时，若目标文件在当前项目中存在则直接打开
    rootEl.querySelectorAll(".flow-call-badge").forEach((badgeEl) => {
      badgeEl.addEventListener("click", (e) => {
        const refPath = badgeEl.getAttribute("data-ref-path") || "";
        const targetFile = resolveReferencedWorkspaceFile(refPath);
        if (targetFile) {
          e.stopPropagation();
          openDocument(targetFile);
        }
      });
    });

    rootEl.querySelectorAll(".flow-node").forEach((nodeEl) => {
      nodeEl.addEventListener("click", () => {
        const segId = nodeEl.dataset.segId;
        const nodeType = nodeEl.dataset.nodeType;
        const seg = currentDocData.segments.find((s) => s.id === segId);
        if (!seg) return;
        if (nodeType === "ai_block" || nodeType === "code_symbol" || rootEl.id === "flowchart-stage-container") {
          openBlockEditor(seg);
        } else {
          // 侧边栏点击章节/阶段节点时，切换到渲染视图并平滑滚动定位到对应模块
          const blocksTab = document.querySelector('.mode-tab[data-mode="blocks"]');
          if (blocksTab) blocksTab.click();
          const targetDom = viewBlocksEl.querySelector(`[data-seg-id="${segId}"]`);
          if (targetDom) targetDom.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
      nodeEl.addEventListener("dblclick", () => {
        const segId = nodeEl.dataset.segId;
        const seg = currentDocData.segments.find((s) => s.id === segId);
        if (seg) openBlockEditor(seg);
      });
    });
  }

  function drawFlowchartCallArcs(stageEl, fc) {
    if (!stageEl || !fc || !Array.isArray(fc.edges)) return;
    const pipeline = stageEl.querySelector(".flowchart-pipeline.flowchart-canvas");
    if (!pipeline) return;
    const existingSvg = pipeline.querySelector(".flow-edges-svg");
    if (existingSvg) existingSvg.remove();

    const callEdges = fc.edges.filter((e) => e.kind === "call" && e.from && e.to && e.from !== e.to);
    if (!callEdges.length) return;

    const pRect = pipeline.getBoundingClientRect();
    if (!pRect.width || !pRect.height) return;
    const scale = flowZoom || 1;
    const nodePos = new Map();
    pipeline.querySelectorAll(".flow-node[data-node-id]").forEach((el) => {
      const r = el.getBoundingClientRect();
      nodePos.set(el.dataset.nodeId, {
        right: (r.right - pRect.left) / scale,
        midY: (r.top + r.height / 2 - pRect.top) / scale,
        el,
      });
    });

    const validEdges = callEdges.filter((e) => nodePos.has(e.from) && nodePos.has(e.to));
    if (!validEdges.length) return;

    const svgW = Math.ceil(pRect.width / scale) + 84;
    const svgH = Math.ceil(pRect.height / scale) + 16;
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "flow-edges-svg");
    svg.setAttribute("width", String(svgW));
    svg.setAttribute("height", String(svgH));
    svg.setAttribute("viewBox", `0 0 ${svgW} ${svgH}`);

    const defs = document.createElementNS(svgNS, "defs");
    defs.innerHTML = `<marker id="vibe-flow-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 1 2 L 8 5 L 1 8 z" fill="currentColor"/></marker>`;
    svg.appendChild(defs);

    validEdges.forEach((edge, idx) => {
      const a = nodePos.get(edge.from);
      const b = nodePos.get(edge.to);
      const xStart = a.right + 4;
      const xEnd = b.right + 8;
      const laneOffset = 22 + (idx % 4) * 16;
      const ctrlX = Math.max(xStart, xEnd) + laneOffset;
      const path = document.createElementNS(svgNS, "path");
      path.setAttribute("class", "flow-call-arc");
      path.setAttribute("data-from", edge.from);
      path.setAttribute("data-to", edge.to);
      path.setAttribute("d", `M ${xStart} ${a.midY} C ${ctrlX} ${a.midY}, ${ctrlX} ${b.midY}, ${xEnd} ${b.midY}`);
      path.setAttribute("marker-end", "url(#vibe-flow-arrow)");
      svg.appendChild(path);
    });
    pipeline.appendChild(svg);

    // Interactive highlight for hovered node & linked call edges
    pipeline.querySelectorAll(".flow-node[data-node-id]").forEach((nodeEl) => {
      const nid = nodeEl.dataset.nodeId;
      nodeEl.addEventListener("mouseenter", () => {
        const linkedIds = new Set([nid]);
        let hasLink = false;
        svg.querySelectorAll(".flow-call-arc").forEach((arc) => {
          const match = arc.dataset.from === nid || arc.dataset.to === nid;
          arc.classList.toggle("is-active", match);
          arc.classList.toggle("is-dim", !match);
          if (match) {
            hasLink = true;
            linkedIds.add(arc.dataset.from);
            linkedIds.add(arc.dataset.to);
          }
        });
        if (hasLink) {
          pipeline.querySelectorAll(".flow-node[data-node-id]").forEach((n) => {
            n.classList.toggle("is-linked", linkedIds.has(n.dataset.nodeId));
            n.classList.toggle("is-dimmed", !linkedIds.has(n.dataset.nodeId));
          });
        }
      });
      nodeEl.addEventListener("mouseleave", () => {
        svg.querySelectorAll(".flow-call-arc").forEach((arc) => {
          arc.classList.remove("is-active", "is-dim");
        });
        pipeline.querySelectorAll(".flow-node[data-node-id]").forEach((n) => {
          n.classList.remove("is-linked", "is-dimmed");
        });
      });
    });
  }

  function applyFlowchartTransform() {
    const stageFc = document.getElementById("flowchart-stage-container");
    const readout = document.getElementById("flow-zoom-readout");
    if (stageFc) {
      stageFc.style.transform = `scale(${flowZoom})`;
      stageFc.classList.toggle("is-compact", flowDensity === "compact");
    }
    if (readout) {
      readout.textContent = `${Math.round(flowZoom * 100)}%`;
    }
    document.querySelectorAll("[data-flow-density]").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-flow-density") === flowDensity);
    });
  }

  function initFlowchartControls() {
    const zoomIn = document.getElementById("btn-flow-zoom-in");
    const zoomOut = document.getElementById("btn-flow-zoom-out");
    const zoomReset = document.getElementById("btn-flow-zoom-reset");
    const viewport = document.getElementById("flowchart-viewport");

    const setZoom = (next) => {
      flowZoom = Math.max(0.6, Math.min(1.5, Math.round(next * 100) / 100));
      applyFlowchartTransform();
    };

    if (zoomIn) zoomIn.addEventListener("click", () => setZoom(flowZoom + 0.1));
    if (zoomOut) zoomOut.addEventListener("click", () => setZoom(flowZoom - 0.1));
    if (zoomReset) {
      zoomReset.addEventListener("click", () => {
        flowZoom = 1;
        applyFlowchartTransform();
        if (viewport) {
          viewport.scrollTo({ top: 0, left: 0, behavior: "smooth" });
        }
      });
    }
    document.querySelectorAll("[data-flow-density]").forEach((btn) => {
      btn.addEventListener("click", () => {
        flowDensity = btn.getAttribute("data-flow-density") === "compact" ? "compact" : "detailed";
        applyFlowchartTransform();
        const stageFc = document.getElementById("flowchart-stage-container");
        if (stageFc && currentDocData) {
          requestAnimationFrame(() => drawFlowchartCallArcs(stageFc, currentDocData.flowchart));
        }
      });
    });

    if (viewport) {
      viewport.addEventListener(
        "wheel",
        (e) => {
          if (e.ctrlKey || e.metaKey) {
            e.preventDefault();
            setZoom(flowZoom + (e.deltaY < 0 ? 0.08 : -0.08));
          }
        },
        { passive: false }
      );
      let panning = false;
      let startX = 0;
      let startY = 0;
      let startScrollL = 0;
      let startScrollT = 0;
      viewport.addEventListener("mousedown", (e) => {
        if (e.button !== 0 || e.target.closest(".flow-node, button, a")) return;
        panning = true;
        startX = e.clientX;
        startY = e.clientY;
        startScrollL = viewport.scrollLeft;
        startScrollT = viewport.scrollTop;
        viewport.classList.add("is-panning");
      });
      window.addEventListener("mousemove", (e) => {
        if (!panning) return;
        viewport.scrollLeft = startScrollL - (e.clientX - startX);
        viewport.scrollTop = startScrollT - (e.clientY - startY);
      });
      window.addEventListener("mouseup", () => {
        if (!panning) return;
        panning = false;
        viewport.classList.remove("is-panning");
      });
    }
  }

  function renderOutline() {
    if (!currentDocData) return;
    const fc = currentDocData.flowchart;
    const outlineCountEl = document.getElementById("sidebar-outline-count");
    const fcNodes = fc && Array.isArray(fc.nodes) ? fc.nodes.length : 0;
    const fcCalls = fc && Array.isArray(fc.edges) ? fc.edges.filter((e) => e.kind === "call").length : 0;
    if (outlineCountEl && !contentNav) {
      outlineCountEl.textContent = fcNodes > 0 ? String(fcNodes) : "";
    }
    const metaPill = document.getElementById("flowchart-meta-pill");
    if (metaPill) {
      const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
      metaPill.textContent = isEn
        ? `${fcNodes} nodes · ${fcCalls} calls`
        : `${fcNodes} 节点 · ${fcCalls} 调用`;
    }
    outlineListEl.innerHTML = window.VibeRendererRegistry.renderFlowchart(fc, "sidebar");
    bindFlowchartClicks(outlineListEl);

    const stageFc = document.getElementById("flowchart-stage-container");
    if (stageFc) {
      stageFc.innerHTML = window.VibeRendererRegistry.renderFlowchart(fc, "canvas");
      bindFlowchartClicks(stageFc);
      applyFlowchartTransform();
      requestAnimationFrame(() => drawFlowchartCallArcs(stageFc, fc));
    }
  }

  // ---------------------------------------------------------------------------
  // 4. 行内与弹窗编辑共享草稿和保存流程。
  // 4. Inline and popup editors share their draft and save flow.
  // ---------------------------------------------------------------------------
  async function openBlockEditor(seg, forcedMode) {
    if (documentLoading || rawSaving || workspaceLoading) return;
    captureBlockDraft();
    if (activeBlockDraft && activeBlockDraft.segment.id === seg.id) {
      if (forcedMode === "inline" || forcedMode === "modal") {
        activeBlockDraft.mode = forcedMode;
      }
      showBlockEditor();
      return;
    }
    if (!(await canLeaveDocument())) return;
    activeBlockDraft = {
      segment: seg,
      path: currentFile,
      workspace: workspaceProfile && workspaceProfile.path,
      baseText: currentRawText,
      baseDigest: currentBaseDigest,
      value: seg.raw_text,
      tag: seg.kind === "ai_block" ? seg.tag : "NONE",
      unlocked: false,
      mode: forcedMode === "inline" || forcedMode === "modal" ? forcedMode : blockEditMode,
      saving: false,
      errorKey: "",
    };
    showBlockEditor();
  }

  function showBlockEditor() {
    if (!activeBlockDraft) return;
    blockModal.classList.toggle("hidden", activeBlockDraft.mode !== "modal");
    renderBlockCanvas();
    if (activeBlockDraft.mode === "modal") {
      renderBlockModal();
      modalRawEditor.focus();
    } else {
      const blocksTab = document.querySelector('.mode-tab[data-mode="blocks"]');
      blocksTab.click();
      const editor = viewBlocksEl.querySelector(".inline-editor-textarea");
      if (editor) {
        editor.focus({ preventScroll: true });
        editor.closest(".inline-block-editor").scrollIntoView({ block: "nearest" });
      }
    }
  }

  function renderInlineEditorMarkup(seg) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    // 原文通过 textarea.value 注入，避免文档内容被当作编辑器 HTML。
    // Assign source through textarea.value so document text cannot become editor HTML.
    return `<section class="inline-block-editor" aria-label="${esc(editText("inline_editor_title"))}">
      <div class="inline-editor-header">
        <div class="inline-editor-heading">
          <label class="inline-editor-title" for="inline-source-editor">${esc(editText("inline_editor_title"))}</label>
          <span class="inline-editor-range">L${seg.start_line}–${seg.end_line}</span>
          <span class="inline-editor-status" aria-live="polite"></span>
        </div>
        <div class="inline-editor-actions">
          <button class="btn inline-popup" type="button">${esc(editText("edit_mode_modal"))}</button>
          <button class="btn inline-cancel" type="button">${esc(editText("inline_cancel"))}</button>
          <button class="btn btn-primary inline-save" type="button">${esc(editText("inline_save"))}</button>
        </div>
      </div>
      <div class="inline-editor-lock" ${activeBlockDraft.tag === "LOCK" ? "" : "hidden"}>
        <span>${esc(editText("inline_locked"))}</span>
        <label class="inline-editor-unlock"><input type="checkbox" /> ${esc(editText("inline_unlock"))}</label>
      </div>
      <textarea id="inline-source-editor" class="inline-editor-textarea" spellcheck="false" autocapitalize="off" autocomplete="off" aria-describedby="inline-editor-hint"></textarea>
      <div class="inline-editor-footer" id="inline-editor-hint">${esc(editText("inline_hint"))}</div>
      <div class="inline-editor-error" role="alert" hidden></div>
    </section>`;
  }

  function bindInlineEditor() {
    const editor = viewBlocksEl.querySelector(".inline-editor-textarea");
    const draft = activeBlockDraft;
    if (!editor || !draft || draft.mode !== "inline") return;
    editor.value = draft.value;
    const unlock = viewBlocksEl.querySelector(".inline-editor-unlock input");
    unlock.checked = draft.unlocked;
    unlock.addEventListener("change", () => {
      draft.unlocked = unlock.checked;
      syncBlockEditorControls();
      if (draft.unlocked) editor.focus();
    });
    const resizeEditor = () => {
      editor.style.height = "auto";
      editor.style.height = `${Math.min(Math.max(editor.scrollHeight + 2, 160), window.innerHeight * 0.65)}px`;
    };
    editor.addEventListener("input", () => {
      draft.value = editor.value;
      resizeEditor();
      syncBlockEditorControls();
    });
    editor.addEventListener("keydown", (e) => {
      if (e.isComposing) return;
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        saveCurrentDocument();
      } else if (e.key === "Escape") {
        e.preventDefault();
        finishBlockEdit();
      } else if (e.key === "Tab" && !e.shiftKey && !editor.readOnly) {
        // 在源码中插入四个空格；Shift+Tab 保留原生反向焦点导航。
        // Insert four spaces in source; Shift+Tab retains native backward focus navigation.
        e.preventDefault();
        editor.setRangeText("    ", editor.selectionStart, editor.selectionEnd, "end");
        editor.dispatchEvent(new Event("input"));
      }
    });
    viewBlocksEl.querySelector(".inline-save").addEventListener("click", saveCurrentDocument);
    viewBlocksEl.querySelector(".inline-cancel").addEventListener("click", closeBlockEditor);
    viewBlocksEl.querySelector(".inline-popup").addEventListener("click", () => {
      blockEditModeSelect.value = "modal";
      blockEditModeSelect.dispatchEvent(new Event("change"));
    });
    resizeEditor();
    syncBlockEditorControls();
  }

  function syncBlockEditorControls() {
    updateDirtyIndicator();
    const draft = activeBlockDraft;
    if (!draft) return;
    const locked = draft.tag === "LOCK" && !draft.unlocked;
    blockEditModeSelect.disabled = draft.saving;
    if (draft.mode === "inline") {
      const root = viewBlocksEl.querySelector(".inline-block-editor");
      if (!root) return;
      root.querySelector("textarea").readOnly = locked || draft.saving;
      root.querySelector(".inline-save").disabled = locked || draft.saving;
      root.querySelector(".inline-save").textContent = editText(draft.saving ? "inline_saving" : "inline_save");
      root.querySelector(".inline-cancel").disabled = draft.saving;
      root.querySelector(".inline-popup").disabled = draft.saving;
      root.querySelector("input").disabled = draft.saving;
      root.querySelector(".inline-editor-status").textContent = draft.value !== draft.segment.raw_text ? editText("inline_unsaved") : "";
      const error = root.querySelector(".inline-editor-error");
      error.hidden = !draft.errorKey;
      error.textContent = draft.errorKey ? editText(draft.errorKey) : "";
    } else {
      modalRawEditor.disabled = locked || draft.saving;
      modalTagSelect.disabled = draft.saving;
      modalUnlockCheckbox.disabled = draft.saving;
      document.getElementById("btn-save-modal").disabled = locked || draft.saving;
      document.getElementById("btn-save-modal").textContent = editText(draft.saving ? "inline_saving" : "btn_save_modal");
      document.getElementById("btn-cancel-modal").disabled = draft.saving;
      document.getElementById("btn-close-modal").disabled = draft.saving;
      document.getElementById("btn-edit-inline").disabled = draft.saving;
      modalSaveError.hidden = !draft.errorKey;
      modalSaveError.textContent = draft.errorKey ? editText(draft.errorKey) : "";
    }
  }

  function saveCurrentDocument() {
    if (!currentFile || !currentDocData || documentLoading || workspaceLoading || rawSaving) return;
    if (activeBlockDraft) return saveBlockDraft();
    if (rawTextarea.value !== currentRawText) return saveRawDocument();
  }

  async function saveBlockDraft() {
    captureBlockDraft();
    const draft = activeBlockDraft;
    if (!draft || draft.saving || (draft.tag === "LOCK" && !draft.unlocked)) return;
    if (draft.value === draft.segment.raw_text) {
      closeBlockEditor();
      return;
    }
    draft.saving = true;
    draft.errorKey = "";
    syncBlockEditorControls();
    const stage = viewBlocksEl.closest(".main-stage");
    const scrollTop = stage.scrollTop;
    try {
      // 写回固定的文档快照；服务端拒绝已变化的内容或工作区。
      // Save against the captured document snapshot; the server rejects changed content or workspaces.
      const res = await fetch("/api/segment/update", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: draft.path,
          start_line: draft.segment.start_line,
          end_line: draft.segment.end_line,
          new_raw_text: draft.value,
          expected_content: draft.baseText,
          expected_base_digest: draft.baseDigest || undefined,
          expected_workspace: draft.workspace,
        }),
      });
      if (res.status === 409) {
        draft.errorKey = "inline_conflict";
        showDraftConflictBanner(draft.path, { source: "save_conflict" });
        return;
      }
      let out = await res.json();
      if (!res.ok || !out.ok) throw new Error("Block save failed");
      // 兼容尚未重启的旧服务：成功写入后补读文档，不重复提交修改。
      // Support older running servers by fetching the saved document without resubmitting the edit.
      if (!out.parsed || typeof out.raw_text !== "string") {
        const refresh = await fetch(`/api/document?path=${encodeURIComponent(draft.path)}`);
        if (!refresh.ok) throw new Error("Document refresh failed");
        out = await refresh.json();
        if (!out.parsed || typeof out.raw_text !== "string") throw new Error("Document refresh failed");
      }
      activeBlockDraft = null;
      setDocumentSnapshot(out.parsed, out.raw_text, out.base_digest);
      blockModal.classList.add("hidden");
      updateStatsPill();
      renderBlockCanvas();
      renderOutline();
      window.dispatchEvent(new CustomEvent("vibedoc:document-loaded", { detail: { path: currentFile } }));
      window.dispatchEvent(new CustomEvent("vibedoc:document-saved", { detail: { path: draft.path, source: "segment" } }));
      stage.scrollTop = scrollTop;
    } catch (error) {
      draft.errorKey = "inline_save_error";
    } finally {
      draft.saving = false;
      blockEditModeSelect.disabled = false;
      syncBlockEditorControls();
    }
  }

  function renderBlockModal() {
    const draft = activeBlockDraft;
    const seg = draft.segment;
    const i18n = window.VibeI18n;
    const tag = draft.tag;
    const hasAiTag = tag !== "NONE";

    if (hasAiTag) {
      const meaning = i18n ? i18n.t(`tag_meaning_${tag}`) : seg.meaning || "";
      const behavior = i18n ? i18n.t(`tag_behavior_${tag}`) : seg.behavior || "";
      modalTitle.textContent = `@AI:${tag} · ${meaning} (${behavior})`;
    } else {
      const quickTitle = i18n ? i18n.t("modal_quick_edit_title") : "✏️ 模块快速编辑";
      modalTitle.textContent = seg.signature
        ? `${quickTitle} · ${seg.signature}`
        : `${quickTitle} (L${seg.start_line}-${seg.end_line})`;
    }

    modalLineRange.textContent = `L${seg.start_line}-${seg.end_line}`;
    modalTagSelect.value = tag;
    modalSigPreview.textContent = seg.signature || `Module L${seg.start_line}-${seg.end_line}`;
    const langMeta = window.VibeRendererRegistry.getLanguageMeta ? window.VibeRendererRegistry.getLanguageMeta(currentFile) : null;
    const purposePrefix = (langMeta && (langMeta.commentLine || (langMeta.commentBlock && langMeta.commentBlock[0]))) || "#";
    modalPurposePreview.textContent = seg.purpose_comment ? `${purposePrefix} ${seg.purpose_comment}` : "";
    modalRawEditor.value = draft.value;
    const hashLabel = i18n ? i18n.t("hash_prefix") : "区块完整性指纹 SHA-256:";
    modalHashInfo.textContent = `${hashLabel} #${seg.block_hash || "-"}`;

    const isLock = tag === "LOCK";
    modalLockGuardBar.style.display = isLock ? "flex" : "none";
    modalUnlockCheckbox.checked = draft.unlocked;

    blockModal.classList.remove("hidden");
    syncBlockEditorControls();
  }

  modalUnlockCheckbox.addEventListener("change", () => {
    captureBlockDraft();
    syncBlockEditorControls();
  });

  modalRawEditor.addEventListener("input", () => {
    captureBlockDraft();
    updateDirtyIndicator();
  });

  // 切换标签时沿用原有标记转换，并同步共享草稿。
  // Retain the existing tag conversion and synchronize the shared draft when tags change.
  modalTagSelect.addEventListener("change", (e) => {
    const newTag = e.target.value;
    const lines = modalRawEditor.value.split("\n");
    const firstLineHasAi = lines.length > 0 && /@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)/i.test(lines[0]);

    if (newTag === "NONE") {
      if (firstLineHasAi) {
        lines.shift();
        if (lines.length > 0 && /@AI:END/i.test(lines[lines.length - 1])) {
          lines.pop();
        }
        modalRawEditor.value = lines.join("\n");
      }
    } else if (firstLineHasAi) {
      lines[0] = lines[0].replace(/@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)/i, `@AI:${newTag}`);
      modalRawEditor.value = lines.join("\n");
    } else {
      modalRawEditor.value = window.VibeRendererRegistry.wrapAiTagForFile
        ? window.VibeRendererRegistry.wrapAiTagForFile(currentFile, newTag, lines)
        : [`# @AI:${newTag}`, ...lines].join("\n");
    }

    const isLock = newTag === "LOCK";
    modalLockGuardBar.style.display = isLock ? "flex" : "none";
    if (!isLock) {
      modalRawEditor.disabled = false;
    } else {
      modalRawEditor.disabled = !modalUnlockCheckbox.checked;
    }
    captureBlockDraft();
    syncBlockEditorControls();
  });

  document.getElementById("btn-close-modal").addEventListener("click", finishBlockEdit);
  document.getElementById("btn-cancel-modal").addEventListener("click", closeBlockEditor);
  document.getElementById("btn-save-modal").addEventListener("click", saveCurrentDocument);
  document.getElementById("btn-edit-inline").addEventListener("click", () => {
    blockEditModeSelect.value = "inline";
    blockEditModeSelect.dispatchEvent(new Event("change"));
  });

  // ---------------------------------------------------------------------------
  // 4b. 未保存草稿与外部磁盘变更保护横幅 (A13)
  // ---------------------------------------------------------------------------
  const draftConflictBanner = document.getElementById("draft-conflict-banner");
  const draftConflictText = document.getElementById("draft-conflict-text");
  const draftComparePanel = document.getElementById("draft-compare-panel");
  const draftCompareLeft = document.getElementById("draft-compare-left");
  const draftCompareRight = document.getElementById("draft-compare-right");

  function hideDraftConflictBanner() {
    pendingExternalNotice = null;
    updateDirtyIndicator();
    if (draftConflictBanner) draftConflictBanner.classList.add("hidden");
    if (draftComparePanel) draftComparePanel.classList.add("hidden");
  }

  function showDraftConflictBanner(filepath, info) {
    pendingExternalNotice = { filepath, info: info || {} };
    updateDirtyIndicator();
    if (draftConflictText) {
      const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
      const src = (info && info.source) || "external";
      draftConflictText.textContent = isEn
        ? `Disk file "${filepath}" changed (${src}). Your unsaved draft has been preserved without silent overwrite.`
        : `磁盘文件「${filepath}」已更新 (${src})，您的未保存草稿已完整保留（未被静默覆盖）。`;
    }
    if (draftConflictBanner) draftConflictBanner.classList.remove("hidden");
  }

  const btnDraftCompare = document.getElementById("btn-draft-compare");
  if (btnDraftCompare) {
    btnDraftCompare.addEventListener("click", async () => {
      if (!pendingExternalNotice || !draftComparePanel) return;
      captureBlockDraft();
      const draftVal =
        activeBlockDraft && activeBlockDraft.value !== activeBlockDraft.segment.raw_text
          ? activeBlockDraft.value
          : rawTextarea.value;
      try {
        const res = await fetch(`/api/document?path=${encodeURIComponent(pendingExternalNotice.filepath)}`);
        const disk = await res.json();
        if (draftCompareLeft) draftCompareLeft.textContent = draftVal;
        if (draftCompareRight) draftCompareRight.textContent = disk.raw_text || "";
        draftComparePanel.classList.toggle("hidden");
      } catch (_e) {
        draftComparePanel.classList.remove("hidden");
      }
    });
  }
  const btnDraftKeep = document.getElementById("btn-draft-keep");
  if (btnDraftKeep) {
    btnDraftKeep.addEventListener("click", () => hideDraftConflictBanner());
  }
  const btnDraftReload = document.getElementById("btn-draft-reload");
  if (btnDraftReload) {
    btnDraftReload.addEventListener("click", async () => {
      if (!pendingExternalNotice || rawSaving || activeBlockDraft?.saving) return;
      const targetPath = pendingExternalNotice.filepath;
      taskDraftText = null;
      activeBlockDraft = null;
      blockModal.classList.add("hidden");
      rawTextarea.value = currentRawText;
      hideDraftConflictBanner();
      await openDocument(targetPath);
    });
  }

  // ---------------------------------------------------------------------------
  // 5. 纯文本无损保存与新建文件
  // ---------------------------------------------------------------------------
  saveCurrentButton.addEventListener("click", saveCurrentDocument);
  document.getElementById("btn-save-raw").addEventListener("click", saveCurrentDocument);

  async function saveRawDocument() {
    // 固定全文保存目标并携带基线摘要，避免静默覆盖外部修改（A11/A12/A13）。
    const path = currentFile;
    const content = rawTextarea.value;
    const expectedContent = currentRawText;
    const expectedDigest = currentBaseDigest;
    const button = document.getElementById("btn-save-raw");
    rawSaving = true;
    updateDirtyIndicator();
    rawTextarea.readOnly = true;
    button.disabled = true;
    try {
      const res = await fetch("/api/document/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path,
          content,
          include_parsed: true,
          expected_content: expectedContent,
          expected_base_digest: expectedDigest || undefined,
          expected_workspace: workspaceProfile && workspaceProfile.path,
        }),
      });
      if (res.status === 409) {
        showDraftConflictBanner(path, { source: "save_conflict" });
        return;
      }
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.error || "Document save failed");
      if (out.parsed) {
        displayDocument(path, out);
      } else {
        // Older backends do not include the parsed document in save responses.
        setDocumentSnapshot(currentDocData, out.raw_text ?? content, out.base_digest);
        rawSaving = false;
        await openDocument(path);
      }
      window.dispatchEvent(new CustomEvent("vibedoc:document-saved", { detail: { path, source: "raw" } }));
      uiNotify(
        window.VibeI18n && window.VibeI18n.getLang() === "en" ? `Saved ${path}` : `已保存 ${path}`,
        "ok"
      );
    } catch (error) {
      uiNotify(editText("inline_save_error"), "err");
    } finally {
      rawSaving = false;
      rawTextarea.readOnly = documentLoading || workspaceLoading;
      button.disabled = documentLoading || workspaceLoading;
      updateDirtyIndicator();
    }
  }

  document.getElementById("btn-new-file").addEventListener("click", async () => {
    if (!(await canLeaveDocument())) return;
    const en = window.VibeI18n && window.VibeI18n.getLang() === "en";
    const name =
      window.VibeDialog && window.VibeDialog.prompt
        ? await window.VibeDialog.prompt({
            title: en ? "Create New Document" : "新建文档",
            message: en
              ? "Enter a relative file path inside the current workspace (e.g. .md, .txt, .py):"
              : "请输入当前项目内的相对文件路径（建议使用 .txt、.md 或 .py）：",
            defaultValue: "examples/new_module.txt",
            placeholder: "examples/new_module.txt",
            confirmLabel: en ? "Create" : "创建并打开",
            selectStem: true,
            validator(v) {
              const trimmed = String(v || "").trim();
              if (!trimmed) return en ? "Filename cannot be empty." : "文件名不能为空";
              if (trimmed.includes("..") || trimmed.startsWith("/")) {
                return en ? "Path must stay inside the current workspace." : "请输入工作区内的相对路径";
              }
              return "";
            },
          })
        : prompt("输入新建文件名（建议 .txt 或 .md）：", "examples/new_module.txt");
    if (!name || !name.trim()) return;
    const cleanName = name.trim();
    const template = [
      "# @AI:CONTEXT",
      "# 新建架构模板文档，打开即是纯文本。",
      "",
      "# @AI:LOCK",
      "def core_step():",
      "    # 核心保护函数：只渲染函数名与本行作用注释。",
      "    return True",
      "",
      "# @AI:EDIT",
      "def custom_step():",
      "    # 待修改区域：请在此处补充业务逻辑。",
      "    pass",
      "",
    ].join("\n");

    const res = await fetch("/api/document/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: cleanName,
        content: template,
        allow_create: true,
        expected_base_digest: "",
        expected_workspace: workspaceProfile && workspaceProfile.path,
      }),
    });
    if (!res.ok) {
      const message = res.status === 409
        ? (en ? `File already exists or workspace changed. Check ${cleanName}` : `文件已存在或工作区已变更，请核对 ${cleanName}`)
        : (en ? `Failed to create ${cleanName}` : `新建文档失败：${cleanName}`);
      uiNotify(message, "err");
      return;
    }
    await openDocument(cleanName);
    uiNotify(en ? `Created ${cleanName}` : `已新建文档 ${cleanName}`, "ok");
  });

  // ---------------------------------------------------------------------------
  // 6. 顶部视图模式切换 (架构渲染器 / 流程图目录 / 纯文本无损 / 变更审查 / 协作 Lab / 项目架构) 与宿主接口
  // ---------------------------------------------------------------------------
  const viewFlowchartEl = document.getElementById("view-flowchart");
  const viewReviewEl = document.getElementById("view-review");
  const viewLabEl = document.getElementById("view-lab");
  const viewProjectEl = document.getElementById("view-project");

  // Measure the wrapped prefix at the editor's actual width, without changing its value or undo stack.
  function revealSourceLine(line) {
    const text = rawTextarea.value;
    let start = 0;
    for (let n = 1; n < line; n++) {
      const newline = text.indexOf("\n", start);
      if (newline < 0) return;
      start = newline + 1;
    }
    const end = text.indexOf("\n", start);
    rawTextarea.focus({preventScroll: true});
    rawTextarea.setSelectionRange(start, end < 0 ? text.length : end);
    const style = getComputedStyle(rawTextarea);
    const prefix = document.createElement("div");
    Object.assign(prefix.style, {
      position:"absolute", visibility:"hidden", pointerEvents:"none",
      width:rawTextarea.clientWidth + "px", boxSizing:"border-box", padding:style.padding,
      font:style.font, letterSpacing:style.letterSpacing, lineHeight:style.lineHeight,
      whiteSpace:"pre-wrap", overflowWrap:"break-word", tabSize:style.tabSize,
    });
    prefix.textContent = text.slice(0, start) + " ";
    rawTextarea.after(prefix);
    rawTextarea.scrollTop = Math.max(0, prefix.offsetHeight - rawTextarea.clientHeight / 2);
    prefix.remove();
    rawTextarea.scrollIntoView({block:"nearest"});
  }

  window.VibeDocHost = {
    saveCurrentDocument,
    openContents() { contentNav?.open(); },
    getState() {
      return {
        currentFile,
        currentDocData,
        currentRawText,
        currentBaseDigest,
        workspaceProfile,
        workspaceFiles,
        workspaceFileMeta,
        workspaceModules,
        workspaceEdges,
        workspaceCollabSummary,
        collabSelection: Array.from(collabSelection),
      };
    },
    getWorkspaceMeta() {
      return {
        files: workspaceFiles,
        fileMeta: workspaceFileMeta,
        modules: workspaceModules,
        edges: workspaceEdges,
        collabSummary: workspaceCollabSummary,
      };
    },
    getCollabSelection() {
      return Array.from(collabSelection);
    },
    setCollabSelection(paths) {
      const validSet = new Set(workspaceFiles);
      collabSelection = new Set((paths || []).filter((p) => validSet.has(p)));
      renderFileList();
      notifyCollabSelectionChanged();
    },
    toggleCollabFile(path) {
      toggleCollabFileSelection(path);
    },
    refreshWorkspaceIndex() {
      return refreshWorkspaceIndex();
    },
    refreshWorkspaceFiles() {
      return loadFileList();
    },
    async applyRemoteWorkspacePayload(data) {
      if (!data || !data.ok) return;
      if (!(await canLeaveDocument())) return;
      workspaceLoading = true;
      ++documentRequestId;
      documentLoading = false;
      rawTextarea.readOnly = true;
      document.getElementById("btn-save-raw").disabled = true;
      try {
        treeSearchQuery = "";
        explorerFilter = "all";
        if (fileSearchInput) fileSearchInput.value = "";
        const nextFile = data.initial_file || (data.files && data.files[0]) || "";
        if (nextFile) currentFile = nextFile;
        applyWorkspaceData(data, true);
        initDefaultTreeExpansion();
        if (projectPathInput && workspaceProfile) {
          projectPathInput.value = workspaceProfile.display_path || workspaceProfile.path || "";
        }
        renderWorkspaceHeader();
        renderFileList();
        window.dispatchEvent(new CustomEvent("vibedoc:workspace-changed", { detail: { workspace: workspaceProfile } }));
        workspaceLoading = false;
        if (nextFile) {
          await openDocument(nextFile);
        } else {
          clearDocumentView();
        }
      } finally {
        workspaceLoading = false;
        rawTextarea.readOnly = documentLoading || rawSaving;
        document.getElementById("btn-save-raw").disabled = documentLoading || rawSaving;
      }
    },
    hasUnsavedDraft() {
      captureBlockDraft();
      return hasUnsavedDraft();
    },
    notifyExternalChange(filepath, info) {
      if (filepath === currentFile && this.hasUnsavedDraft()) {
        showDraftConflictBanner(filepath, info);
      }
    },
    applyExternalDocumentUpdate(parsed, rawText, baseDigest) {
      if (this.hasUnsavedDraft()) {
        showDraftConflictBanner(currentFile, { source: "external_update" });
        return;
      }
      // A clean block editor may still reference the previous line ranges and digest.
      if (activeBlockDraft) closeBlockEditor();
      setDocumentSnapshot(parsed, rawText, baseDigest);
      updateStatsPill();
      renderBlockCanvas();
      renderOutline();
      renderFileList();
      refreshWorkspaceIndex();
    },
    async openFile(filepath) {
      if (filepath && filepath !== currentFile) {
        await openDocument(filepath);
      }
    },
    async openMapSource(path, line, digest, workspace, active) {
      if (this.hasUnsavedDraft()) return "draft";
      if (!await openDocument(path, null, {digest, workspace, active})) return "stale";
      if (currentFile !== path || !active()) return "stale";
      document.querySelector('.mode-tab[data-mode="raw"]')?.click();
      if (Number.isSafeInteger(line) && line > 0) {
        requestAnimationFrame(() => {
          if (currentFile === path && currentBaseDigest === digest && viewRawEl.style.display !== "none") {
            revealSourceLine(line);
          }
        });
      }
      return "ok";
    },
    async reloadCurrentDocument() {
      if (currentFile && !this.hasUnsavedDraft()) {
        await openDocument(currentFile);
      } else if (currentFile && this.hasUnsavedDraft()) {
        showDraftConflictBanner(currentFile, { source: "disk_reload" });
      }
    },
    jumpToSegment(segId) {
      const blocksTab = document.querySelector('.mode-tab[data-mode="blocks"]');
      if (blocksTab) blocksTab.click();
      const targetDom = viewBlocksEl.querySelector(`[data-seg-id="${segId}"]`);
      if (targetDom) targetDom.scrollIntoView({ behavior: "smooth", block: "center" });
    },
    async sendTaskToLab(taskBrief, linkedFile) {
      if (linkedFile && linkedFile !== currentFile) {
        await openDocument(linkedFile);
      }
      if (window.VibeCollabLab && window.VibeCollabLab.setTaskBrief) {
        window.VibeCollabLab.setTaskBrief(taskBrief || "");
      }
      const labTab = document.querySelector('.mode-tab[data-mode="lab"]');
      if (labTab) labTab.click();
    },
    openLabMultifile(paths) {
      const labTab = document.querySelector('.mode-tab[data-mode="lab"]');
      if (window.VibeCollabLab && window.VibeCollabLab.openMultifileWith) {
        window.VibeCollabLab.openMultifileWith(paths || Array.from(collabSelection));
      }
      if (labTab) labTab.click();
    },
    redrawDocumentFlowchart() {
      if (currentDocData) {
        const stageFc = document.getElementById("flowchart-stage-container");
        if (stageFc) drawFlowchartCallArcs(stageFc, currentDocData.flowchart);
      }
    },
    getOpenTabs() {
      return openTabs.slice();
    },
    closeTab(filepath) {
      return closeWorkspaceTab(filepath);
    },
    closeOtherTabs(filepath) {
      return closeOtherWorkspaceTabs(filepath);
    },
    closeTabsToRight(filepath) {
      return closeWorkspaceTabsToRight(filepath);
    },
    openBlockEditorById(segId, forcedMode) {
      if (!currentDocData || !Array.isArray(currentDocData.segments)) return;
      const seg = currentDocData.segments.find((s) => s.id === segId);
      if (seg) openBlockEditor(seg, forcedMode);
    },
  };

  if (rawTextarea) {
    rawTextarea.addEventListener("input", () => {
      if (taskDraftText !== null) {
        taskDraftText = null;
        refreshContentNavigation();
      }
      updateDirtyIndicator();
    });
  }

  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (rawSaving || workspaceLoading) return;
      const mode = btn.dataset.mode;
      // 切换到变更审查或协作 Lab 时保留人工草稿不丢弃；仅在块/全文互斥切换且存在未保存草稿时弹窗确认
      if (mode === "raw" && activeBlockDraft) {
        if (!(await finishBlockEdit())) return;
      }
      if ((mode === "blocks" || mode === "flowchart") && hasManualSourceDraft()) {
        if (!(await discardRawDraft())) return;
      }
      document.querySelectorAll(".mode-tab").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      viewBlocksEl.style.display = mode === "blocks" ? "flex" : "none";
      if (viewFlowchartEl) viewFlowchartEl.style.display = mode === "flowchart" ? "flex" : "none";
      viewRawEl.style.display = mode === "raw" ? "flex" : "none";
      if (viewReviewEl) viewReviewEl.style.display = mode === "review" ? "flex" : "none";
      if (viewLabEl) viewLabEl.style.display = mode === "lab" ? "flex" : "none";
      if (viewProjectEl) viewProjectEl.style.display = mode === "project" ? "flex" : "none";
      if (mode === "project") window.VibeProjectMap?.onActivate();
      else window.VibeProjectMap?.onDeactivate();
      window.dispatchEvent(new CustomEvent("vibedoc:mode-changed", { detail: { mode } }));
      if (mode === "flowchart" && currentDocData) {
        const stageFc = document.getElementById("flowchart-stage-container");
        requestAnimationFrame(() => drawFlowchartCallArcs(stageFc, currentDocData.flowchart));
      }
      if (window.VibeFlowchartStudio) {
        if (mode === "flowchart") window.VibeFlowchartStudio.onActivate();
        else window.VibeFlowchartStudio.onDeactivate();
      }
      if (window.VibeReview) {
        if (mode === "review") window.VibeReview.onActivate();
        else window.VibeReview.onDeactivate();
      }
      if (window.VibeCollabLab) {
        if (mode === "lab") window.VibeCollabLab.onActivate();
        else window.VibeCollabLab.onDeactivate();
      }
    });
  });

  if (window.VibeLayout) window.VibeLayout.init();
  if (window.VibeFlowchartStudio) window.VibeFlowchartStudio.init();
  if (window.VibeReview) window.VibeReview.init();
  window.VibeProjectMap?.init();
  if (window.VibeCollabLab) window.VibeCollabLab.init();
  if (window.VibeBacklog) window.VibeBacklog.init();
  if (window.VibeGuide) window.VibeGuide.init();
  if (window.VibeUpdater) window.VibeUpdater.init();
  if (window.VibeProtocolImport) window.VibeProtocolImport.init();
  if (window.VibeCommandPalette) window.VibeCommandPalette.init();
  if (window.VibeMenuBar) window.VibeMenuBar.init();
  if (window.VibeSettings) window.VibeSettings.init();
  if (window.VibeContextMenu) window.VibeContextMenu.init();
  if (window.VibeTooltip) window.VibeTooltip.init();
  if (window.VibeNativeShellBridge) window.VibeNativeShellBridge.init();
  else if (window.VibeSwiftUIBridge) window.VibeSwiftUIBridge.init();
  initFlowchartControls();

  // 浏览器刷新或关闭时提醒尚未保存的块/全文草稿。
  // Warn before browser reload or close when a block or full-document draft remains unsaved.
  window.addEventListener("beforeunload", (event) => {
    captureBlockDraft();
    if (hasUnsavedDraft()) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  // 启动初始化
  initThemesAndLang();
  initProjectReaderControls();
  applyI18n();
  loadFileList().then((data) => {
    const files = (data && data.files) || [];
    const initFile = (data && data.initial_file) || files[0] || "README.md";
    const isNoisyCached = /\/(templates|outputs|output|attempts)\//i.test(currentFile || "");
    const target = files.includes(currentFile) && !isNoisyCached ? currentFile : initFile;
    currentFile = target;
    initDefaultTreeExpansion();
    openDocument(target);
  });
})();
