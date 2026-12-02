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
  let expandedFolders = new Set();
  let expandedLargeFolders = new Set();
  let treeSearchQuery = "";

  // DOM 引用
  const fileListEl = document.getElementById("file-list");
  const outlineListEl = document.getElementById("outline-list");
  const currentFilePill = document.getElementById("current-file-pill");
  const currentStatsPill = document.getElementById("current-stats-pill");
  const viewBlocksEl = document.getElementById("view-blocks");
  const viewRawEl = document.getElementById("view-raw");
  const rawTextarea = document.getElementById("raw-textarea");
  const themeSelect = document.getElementById("theme-select");
  const langSelect = document.getElementById("lang-select");
  const projectPathInput = document.getElementById("project-path-input");
  const projectProfileCard = document.getElementById("project-profile-card");
  const sidebarFileCount = document.getElementById("sidebar-file-count");
  const fileSearchInput = document.getElementById("file-search-input");
  const btnToggleTreeAll = document.getElementById("btn-toggle-tree-all");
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

  function closeBlockEditor() {
    if (activeBlockDraft && activeBlockDraft.saving) return;
    const segmentId = activeBlockDraft && activeBlockDraft.segment.id;
    activeBlockDraft = null;
    blockModal.classList.add("hidden");
    renderBlockCanvas();
    const host = segmentId && viewBlocksEl.querySelector(`.block-segment[data-seg-id="${segmentId}"]`);
    if (host) host.focus({ preventScroll: true });
  }

  // 离开草稿前处理未保存内容；保存期间禁止导航，避免写回目标错位。
  // Handle unsaved drafts before leaving; block navigation during saves to keep the target fixed.
  function finishBlockEdit() {
    captureBlockDraft();
    if (!activeBlockDraft) return true;
    if (activeBlockDraft.saving) return false;
    if (activeBlockDraft.value !== activeBlockDraft.segment.raw_text && !window.confirm(editText("inline_discard"))) return false;
    closeBlockEditor();
    return true;
  }

  function discardRawDraft() {
    if (rawTextarea.value === currentRawText) return true;
    if (!window.confirm(editText("raw_discard"))) return false;
    rawTextarea.value = currentRawText;
    return true;
  }

  function canLeaveDocument() {
    if (rawSaving || workspaceLoading) return false;
    if (window.VibeCollabLab && window.VibeCollabLab.hasPendingSandboxChanges && window.VibeCollabLab.hasPendingSandboxChanges()) {
      const msg =
        window.VibeI18n && window.VibeI18n.getLang() === "en"
          ? "Lab sandbox has unapplied boundary changes. Discard them and continue?"
          : "协作 Lab 沙盒中有尚未写回的权限边界变更，放弃并继续？";
      if (!window.confirm(msg)) return false;
    }
    return finishBlockEdit() && discardRawDraft();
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

  function updateStatsPill() {
    if (!currentDocData) return;
    const totalMods = currentDocData.segments.length;
    const aiCount = currentDocData.segments.filter((s) => s.kind === "ai_block").length;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    if (aiCount > 0) {
      currentStatsPill.textContent = isEn
        ? `${currentDocData.total_lines} lines · ${totalMods} modules (${aiCount} @AI)`
        : `${currentDocData.total_lines} 行 · ${totalMods} 个模块 (${aiCount} @AI)`;
    } else {
      currentStatsPill.textContent = isEn
        ? `${currentDocData.total_lines} lines · ${totalMods} modules`
        : `${currentDocData.total_lines} 行 · ${totalMods} 个模块`;
    }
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

    document.getElementById("btn-custom-theme").addEventListener("click", () => {
      window.VibeThemeStudio.open();
    });
  }

  function refreshThemeSelect(selectedId) {
    const list = window.VibeThemeRegistry.list();
    themeSelect.innerHTML = list
      .map((t) => `<option value="${t.id}" ${t.id === selectedId ? "selected" : ""}>${t.custom ? "✦ " : ""}${t.displayName || t.name}</option>`)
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
            if (sk.scripts_count) metaBadges.push(`⚙ ${sk.scripts_count}`);
            if (sk.refs_count) metaBadges.push(`📚 ${sk.refs_count}`);
            return `
              <div class="project-skill-chip" data-skill-path="${esc(sk.path)}" data-skill-folder="${esc(sk.folder)}" title="${esc(sk.description || sk.path)}">
                <span style="overflow:hidden;text-overflow:ellipsis;">🧩 <b>${esc(sk.name)}</b></span>
                <span style="font-size:10px;color:var(--text-muted);font-family:var(--font-mono);flex-shrink:0;">${metaBadges.join(" · ") || "SKILL.md"}</span>
              </div>
            `;
          })
          .join("");
        skillsHtml = `<div class="project-skills-summary">${chipList}</div>`;
      }

      const fileCountText = isEn ? `${workspaceProfile.total_files} files` : `${workspaceProfile.total_files} 个文件`;
      projectProfileCard.innerHTML = `
        <div class="project-profile-top">
          <span class="project-type-badge" title="${esc(typeLabel)}">${esc(workspaceProfile.type_icon || "📁")} ${esc(typeLabel)}</span>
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

  function buildFileTree(files) {
    const root = { name: "", path: "", folders: new Map(), files: [], totalCount: 0, hasSkillMd: false };
    files.forEach((relPath) => {
      const parts = relPath.split("/");
      const fileName = parts[parts.length - 1];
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
          });
        }
        cur = cur.folders.get(dirName);
        cur.totalCount++;
        if (fileName.toUpperCase() === "SKILL.MD") {
          cur.hasSkillMd = true;
        }
      }
      cur.files.push({ name: fileName, path: relPath });
    });
    return root;
  }

  function renderFileRowHtml(fileObj) {
    const esc = window.VibeRendererRegistry.escapeHtml;
    const f = fileObj.path;
    const name = fileObj.name;
    const upperName = name.toUpperCase();
    const isSkillMd = upperName === "SKILL.MD";
    const isReadme = upperName === "README.MD";
    const extLabel = (name.split(".").pop() || "TXT").toUpperCase();
    const langMeta = window.VibeRendererRegistry.getLanguageMeta ? window.VibeRendererRegistry.getLanguageMeta(f) : null;
    const icon = isSkillMd
      ? "🧩"
      : isReadme
      ? "📘"
      : (langMeta && langMeta.icon) || "📄";

    const rightBadge = isSkillMd
      ? `<span class="tree-skill-tag">SKILL</span>`
      : `<span class="tree-ext-tag">${esc(extLabel)}</span>`;

    return `
      <div class="tree-file-row ${f === currentFile ? "active" : ""}" data-file="${esc(f)}" title="${esc(f)}">
        <div class="tree-file-left">
          <span style="flex-shrink:0;font-size:12px;">${icon}</span>
          <span class="tree-file-name">${esc(name)}</span>
        </div>
        ${rightBadge}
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
      const chevron = isExpanded ? "▾" : "▸";
      const folderIcon = subFolder.hasSkillMd ? "🧩" : "📁";
      const childrenHtml = isExpanded ? renderTreeNodeHtml(subFolder, forceExpandAll) : "";
      return `
        <div class="tree-folder-wrap">
          <div class="tree-folder-row" data-folder-path="${esc(subFolder.path)}" title="${esc(subFolder.path)} (${subFolder.totalCount})">
            <div class="tree-folder-left">
              <span class="tree-chevron">${chevron}</span>
              <span style="flex-shrink:0;font-size:12px;">${folderIcon}</span>
              <span class="tree-folder-name">${esc(subFolder.name)}</span>
            </div>
            <span class="tree-count-badge">${subFolder.totalCount}</span>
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

    // 在每个目录内：1. 置顶入口文档 (SKILL.md / README.md) -> 2. 子文件夹 -> 3. 普通文件
    return [
      ...pinnedFiles.map(renderFileRowHtml),
      ...folderHtmlList,
      ...visibleRegular.map(renderFileRowHtml),
      moreBtnHtml,
    ].join("");
  }

  function renderFileList() {
    if (!fileListEl) return;
    const q = treeSearchQuery.trim().toLowerCase();
    const filtered = q
      ? workspaceFiles.filter((f) => f.toLowerCase().includes(q))
      : workspaceFiles;

    if (sidebarFileCount) {
      sidebarFileCount.textContent = q ? `${filtered.length}/${workspaceFiles.length}` : `${workspaceFiles.length}`;
    }

    const treeRoot = buildFileTree(filtered);
    fileListEl.innerHTML = renderTreeNodeHtml(treeRoot, Boolean(q));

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
      row.addEventListener("click", () => {
        const f = row.getAttribute("data-file");
        if (f) openDocument(f);
      });
    });

    // 更新“收起目录 / 展开目录”按钮文案
    if (btnToggleTreeAll && window.VibeI18n) {
      const hasExpanded = expandedFolders.size > 0;
      btnToggleTreeAll.textContent = window.VibeI18n.t(hasExpanded ? "btn_collapse_all" : "btn_expand_all");
    }
  }

  async function loadFileList() {
    const res = await fetch("/api/files");
    const data = await res.json();
    workspaceFiles = data.files || [];
    workspaceProfile = data.workspace || null;
    workspacePresets = data.presets || [];
    initDefaultTreeExpansion();
    renderWorkspaceHeader();
    renderFileList();
    window.dispatchEvent(new CustomEvent("vibedoc:workspace-changed", { detail: { workspace: workspaceProfile } }));
    return data;
  }

  async function switchWorkspace(targetPath) {
    if (!canLeaveDocument()) return;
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
        alert(data.error || "Failed to open folder");
        return;
      }
      treeSearchQuery = "";
      if (fileSearchInput) fileSearchInput.value = "";
      workspaceFiles = data.files || [];
      workspaceProfile = data.workspace || null;
      workspacePresets = data.presets || [];
      const nextFile = data.initial_file || workspaceFiles[0] || "";
      if (nextFile) currentFile = nextFile;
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
  }

  // 空项目不继续显示上一个项目的文档，避免错误的保存目标。
  // Empty workspaces must not retain the previous document or its save target.
  function clearDocumentView() {
    currentFile = "";
    currentDocData = null;
    currentRawText = "";
    rawTextarea.value = "";
    viewBlocksEl.replaceChildren();
    outlineListEl.replaceChildren();
    document.getElementById("flowchart-stage-container").replaceChildren();
    currentFilePill.textContent = "—";
    currentStatsPill.textContent = "";
  }

  function initProjectReaderControls() {
    const btnPick = document.getElementById("btn-pick-folder");
    const btnLoadPath = document.getElementById("btn-load-path");
    const btnResetWorkspace = document.getElementById("btn-reset-workspace");

    if (btnPick) {
      btnPick.addEventListener("click", async () => {
        if (!canLeaveDocument()) return;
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
            alert(data.error || "Folder picker failed");
            return;
          }
          treeSearchQuery = "";
          if (fileSearchInput) fileSearchInput.value = "";
          workspaceFiles = data.files || [];
          workspaceProfile = data.workspace || null;
          workspacePresets = data.presets || [];
          const nextFile = data.initial_file || workspaceFiles[0] || "";
          if (nextFile) currentFile = nextFile;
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

  async function openDocument(filepath, targetAnchorOrLine) {
    if (!canLeaveDocument()) return false;
    // 只应用最后一次读取响应；等待期间不允许基于旧文档新建草稿。
    // Apply only the latest read response; do not start drafts against the old document while loading.
    const requestId = ++documentRequestId;
    documentLoading = true;
    rawTextarea.readOnly = true;
    document.getElementById("btn-save-raw").disabled = true;
    try {
      const res = await fetch(`/api/document?path=${encodeURIComponent(filepath)}`);
      if (requestId !== documentRequestId) return false;
      if (!res.ok) {
        const fallback =
          (workspaceProfile && workspaceProfile.skills && workspaceProfile.skills[0] && workspaceProfile.skills[0].path) ||
          workspaceFiles[0];
        if (fallback && filepath !== fallback) {
          return openDocument(fallback);
        }
        return;
      }
      const data = await res.json();
      if (requestId !== documentRequestId) return false;
      currentFile = filepath;
      localStorage.setItem("vibedoc_current_file", filepath);
      ensureFileAncestorsExpanded(filepath);
      currentDocData = data.parsed;
      currentRawText = data.raw_text;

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

      currentFilePill.textContent = filepath;
      updateStatsPill();
      rawTextarea.value = currentRawText;

      renderBlockCanvas();
      renderOutline();
      renderFileList();
      window.dispatchEvent(new CustomEvent("vibedoc:document-loaded", { detail: { path: filepath } }));

      if (targetAnchorOrLine) {
        scrollToAnchorOrLine(targetAnchorOrLine);
      } else {
        viewBlocksEl.scrollTop = 0;
      }
      return true;
    } finally {
      if (requestId === documentRequestId) {
        documentLoading = false;
        rawTextarea.readOnly = rawSaving;
        document.getElementById("btn-save-raw").disabled = rawSaving;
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

    // 1. 相对于当前打开文档所在目录解析 (支持 ./、../ 以及同级子目录如 references/xxx.md)
    const curDir = currentFile.includes("/") ? currentFile.slice(0, currentFile.lastIndexOf("/")) : "";
    if (curDir) {
      const relCandidate = normalizeRelativePath(curDir, cleanRef);
      if (workspaceFiles.includes(relCandidate)) return relCandidate;
    }

    // 2. 直接相对于工作区根目录匹配
    const rootCandidate = normalizeRelativePath("", cleanRef);
    if (workspaceFiles.includes(rootCandidate)) return rootCandidate;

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

  function renderOutline() {
    if (!currentDocData) return;
    const fc = currentDocData.flowchart;
    outlineListEl.innerHTML = window.VibeRendererRegistry.renderFlowchart(fc, "sidebar");
    bindFlowchartClicks(outlineListEl);

    const stageFc = document.getElementById("flowchart-stage-container");
    if (stageFc) {
      stageFc.innerHTML = window.VibeRendererRegistry.renderFlowchart(fc, "canvas");
      bindFlowchartClicks(stageFc);
    }
  }

  // ---------------------------------------------------------------------------
  // 4. 行内与弹窗编辑共享草稿和保存流程。
  // 4. Inline and popup editors share their draft and save flow.
  // ---------------------------------------------------------------------------
  function openBlockEditor(seg) {
    if (documentLoading || rawSaving || workspaceLoading) return;
    captureBlockDraft();
    if (activeBlockDraft && activeBlockDraft.segment.id === seg.id) {
      showBlockEditor();
      return;
    }
    if (!canLeaveDocument()) return;
    activeBlockDraft = {
      segment: seg,
      path: currentFile,
      workspace: workspaceProfile && workspaceProfile.path,
      baseText: currentRawText,
      value: seg.raw_text,
      tag: seg.kind === "ai_block" ? seg.tag : "NONE",
      unlocked: false,
      mode: blockEditMode,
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
        saveBlockDraft();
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
    viewBlocksEl.querySelector(".inline-save").addEventListener("click", saveBlockDraft);
    viewBlocksEl.querySelector(".inline-cancel").addEventListener("click", closeBlockEditor);
    viewBlocksEl.querySelector(".inline-popup").addEventListener("click", () => {
      blockEditModeSelect.value = "modal";
      blockEditModeSelect.dispatchEvent(new Event("change"));
    });
    resizeEditor();
    syncBlockEditorControls();
  }

  function syncBlockEditorControls() {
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
          expected_workspace: draft.workspace,
        }),
      });
      if (res.status === 409) {
        draft.errorKey = "inline_conflict";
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
      currentDocData = out.parsed;
      currentRawText = out.raw_text;
      rawTextarea.value = currentRawText;
      activeBlockDraft = null;
      blockModal.classList.add("hidden");
      updateStatsPill();
      renderBlockCanvas();
      renderOutline();
      window.dispatchEvent(new CustomEvent("vibedoc:document-loaded", { detail: { path: currentFile } }));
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

  modalRawEditor.addEventListener("input", captureBlockDraft);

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
  document.getElementById("btn-save-modal").addEventListener("click", saveBlockDraft);
  document.getElementById("btn-edit-inline").addEventListener("click", () => {
    blockEditModeSelect.value = "inline";
    blockEditModeSelect.dispatchEvent(new Event("change"));
  });

  // ---------------------------------------------------------------------------
  // 5. 纯文本无损保存与新建文件
  // ---------------------------------------------------------------------------
  document.getElementById("btn-save-raw").addEventListener("click", async () => {
    if (!currentFile || rawSaving || documentLoading || workspaceLoading || !finishBlockEdit()) return;
    // 固定全文保存目标，并在刷新前更新基线，避免把已保存内容误判为草稿。
    // Pin the full-document save target and update its baseline before reloading to avoid false draft warnings.
    const path = currentFile;
    const content = rawTextarea.value;
    const button = document.getElementById("btn-save-raw");
    rawSaving = true;
    rawTextarea.readOnly = true;
    button.disabled = true;
    try {
      const res = await fetch("/api/document/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, content }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error("Document save failed");
      currentRawText = content;
      rawSaving = false;
      await openDocument(path);
    } catch (error) {
      alert(editText("inline_save_error"));
    } finally {
      rawSaving = false;
      rawTextarea.readOnly = false;
      button.disabled = false;
    }
  });

  document.getElementById("btn-new-file").addEventListener("click", async () => {
    if (!canLeaveDocument()) return;
    const name = prompt("输入新建文件名（建议 .txt 或 .md）：", "examples/new_module.txt");
    if (!name) return;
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

    await fetch("/api/document/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: name, content: template }),
    });
    await openDocument(name);
  });

  // ---------------------------------------------------------------------------
  // 6. 顶部视图模式切换 (架构渲染器 / 流程图目录 / 纯文本无损 / 协作 Lab) 与宿主接口
  // ---------------------------------------------------------------------------
  const viewFlowchartEl = document.getElementById("view-flowchart");
  const viewLabEl = document.getElementById("view-lab");

  window.VibeDocHost = {
    getState() {
      return { currentFile, currentDocData, currentRawText, workspaceProfile, workspaceFiles };
    },
    hasUnsavedDraft() {
      captureBlockDraft();
      const dirtyBlock = Boolean(activeBlockDraft && activeBlockDraft.value !== activeBlockDraft.segment.raw_text);
      const dirtyRaw = rawTextarea.value !== currentRawText;
      return dirtyBlock || dirtyRaw;
    },
    applyExternalDocumentUpdate(parsed, rawText) {
      currentDocData = parsed;
      currentRawText = rawText;
      rawTextarea.value = currentRawText;
      updateStatsPill();
      renderBlockCanvas();
      renderOutline();
      renderFileList();
    },
    async openFile(filepath) {
      if (filepath && filepath !== currentFile) {
        await openDocument(filepath);
      }
    },
    async reloadCurrentDocument() {
      if (currentFile && !this.hasUnsavedDraft()) {
        await openDocument(currentFile);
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
  };

  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (rawSaving || workspaceLoading) return;
      const mode = btn.dataset.mode;
      if (mode === "raw" && !finishBlockEdit()) return;
      if (mode !== "raw" && !discardRawDraft()) return;
      document.querySelectorAll(".mode-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      viewBlocksEl.style.display = mode === "blocks" ? "flex" : "none";
      if (viewFlowchartEl) viewFlowchartEl.style.display = mode === "flowchart" ? "flex" : "none";
      viewRawEl.style.display = mode === "raw" ? "flex" : "none";
      if (viewLabEl) viewLabEl.style.display = mode === "lab" ? "flex" : "none";
      if (window.VibeCollabLab) {
        if (mode === "lab") window.VibeCollabLab.onActivate();
        else window.VibeCollabLab.onDeactivate();
      }
    });
  });

  if (window.VibeCollabLab) window.VibeCollabLab.init();
  if (window.VibeBacklog) window.VibeBacklog.init();
  if (window.VibeGuide) window.VibeGuide.init();

  // 浏览器刷新或关闭时提醒尚未保存的块/全文草稿。
  // Warn before browser reload or close when a block or full-document draft remains unsaved.
  window.addEventListener("beforeunload", (event) => {
    captureBlockDraft();
    const dirtyBlock = activeBlockDraft && activeBlockDraft.value !== activeBlockDraft.segment.raw_text;
    if (dirtyBlock || rawTextarea.value !== currentRawText) {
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
