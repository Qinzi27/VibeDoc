/**
 * VibeDoc 主控交互脚本
 * 连接后端解析/校验 API 与前端可插拔主题 (VibeThemeRegistry) 和渲染器 (VibeRendererRegistry)
 */

(function () {
  let currentFile = localStorage.getItem("vibedoc_current_file") || "README.md";
  let currentDocData = null;
  let currentRawText = "";
  let activeModalSegment = null;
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

  function updateStatsPill() {
    if (!currentDocData) return;
    const aiCount = currentDocData.segments.filter((s) => s.kind === "ai_block").length;
    const isEn = window.VibeI18n && window.VibeI18n.getLang() === "en";
    currentStatsPill.textContent = isEn
      ? `${currentDocData.total_lines} lines · ${aiCount} @AI blocks`
      : `${currentDocData.total_lines} 行 · ${aiCount} 个 @AI 方块`;
  }

  function applyI18n() {
    if (!window.VibeI18n) return;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      el.textContent = window.VibeI18n.t(key);
    });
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
  }

  // ---------------------------------------------------------------------------
  // 1. 初始化语言与主题选择器及自定义主题扩展接口
  // ---------------------------------------------------------------------------
  function initThemesAndLang() {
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
    const icon = isSkillMd
      ? "🧩"
      : isReadme
      ? "📘"
      : f.endsWith(".py")
      ? "🐍"
      : f.endsWith(".js") || f.endsWith(".mjs") || f.endsWith(".cjs") || f.endsWith(".ts")
      ? "⚡"
      : f.endsWith(".md") || f.endsWith(".mdx") || f.endsWith(".mdc")
      ? "📝"
      : f.endsWith(".json") || f.endsWith(".yaml") || f.endsWith(".yml") || f.endsWith(".toml")
      ? "⚙️"
      : f.endsWith(".sh")
      ? "🐚"
      : "📄";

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
    return data;
  }

  async function switchWorkspace(targetPath) {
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
    if (nextFile) {
      await openDocument(nextFile);
    }
  }

  function initProjectReaderControls() {
    const btnPick = document.getElementById("btn-pick-folder");
    const btnLoadPath = document.getElementById("btn-load-path");
    const btnResetWorkspace = document.getElementById("btn-reset-workspace");

    if (btnPick) {
      btnPick.addEventListener("click", async () => {
        if (window.__VIBEDOC_NATIVE_APP__) {
          const curDir = (workspaceProfile && workspaceProfile.path) || "";
          const pickedPath = window.prompt("__VIBEDOC_PICK_FOLDER__", curDir);
          if (pickedPath && pickedPath.trim()) {
            await switchWorkspace(pickedPath.trim());
          }
          return;
        }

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
        if (nextFile) await openDocument(nextFile);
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
    currentFile = filepath;
    localStorage.setItem("vibedoc_current_file", filepath);
    ensureFileAncestorsExpanded(filepath);

    const res = await fetch(`/api/document?path=${encodeURIComponent(filepath)}`);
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

    if (targetAnchorOrLine) {
      scrollToAnchorOrLine(targetAnchorOrLine);
    } else {
      viewBlocksEl.scrollTop = 0;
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

  function renderBlockCanvas() {
    if (!currentDocData) return;
    const html = currentDocData.segments
      .map((seg) => window.VibeRendererRegistry.renderSegment(seg, currentFile))
      .join("");
    viewBlocksEl.innerHTML = html;

    // 1. 优先绑定画布内所有超链接 (.md-link) 与行内文件引用 (.md-file-ref) 点击事件
    viewBlocksEl.querySelectorAll("[data-vibe-href], a.md-link").forEach((linkEl) => {
      linkEl.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const rawHref = linkEl.getAttribute("data-vibe-href") || linkEl.getAttribute("href") || "";
        handleHyperlinkClick(rawHref);
      });
    });

    // 2. 绑定所有 @AI:* 方块及 Python/JS 头文件/代码块的点击事件 -> 打开窗口化修改器
    viewBlocksEl.querySelectorAll(".ai-card, .py-interactive-block").forEach((card) => {
      card.addEventListener("click", () => {
        const segId = card.dataset.segId;
        const seg = currentDocData.segments.find((s) => s.id === segId);
        if (seg) openBlockModal(seg);
      });
    });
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
        if (nodeType === "ai_block") {
          openBlockModal(seg);
        } else {
          // 若点击的是章节标题节点，切换到渲染视图并平滑滚动定位到该段落
          const blocksTab = document.querySelector('.mode-tab[data-mode="blocks"]');
          if (blocksTab) blocksTab.click();
          const targetDom = viewBlocksEl.querySelector(`[data-seg-id="${segId}"]`);
          if (targetDom) targetDom.scrollIntoView({ behavior: "smooth", block: "center" });
        }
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
  // 4. 窗口化方块查看与修改器 (Modal Inspector & Editor)
  // ---------------------------------------------------------------------------
  function openBlockModal(seg) {
    activeModalSegment = seg;
    const i18n = window.VibeI18n;
    const tag = seg.tag || "CONTEXT";
    const meaning = i18n ? i18n.t(`tag_meaning_${tag}`) : seg.meaning || "";
    const behavior = i18n ? i18n.t(`tag_behavior_${tag}`) : seg.behavior || "";
    modalTitle.textContent = seg.tag
      ? `@AI:${tag} · ${meaning} (${behavior})`
      : `L${seg.start_line}-${seg.end_line}`;
    modalLineRange.textContent = `L${seg.start_line}-${seg.end_line}`;
    modalTagSelect.value = seg.tag || "CONTEXT";
    modalSigPreview.textContent = seg.signature || "-";
    modalPurposePreview.textContent = seg.purpose_comment ? `# ${seg.purpose_comment}` : "";
    modalRawEditor.value = seg.raw_text;
    const hashLabel = i18n ? i18n.t("hash_prefix") : "区块完整性指纹 SHA-256:";
    modalHashInfo.textContent = `${hashLabel} #${seg.block_hash}`;

    const isLock = seg.tag === "LOCK";
    modalLockGuardBar.style.display = isLock ? "flex" : "none";
    modalUnlockCheckbox.checked = false;
    modalRawEditor.disabled = isLock;

    blockModal.classList.remove("hidden");
  }

  function closeBlockModal() {
    blockModal.classList.add("hidden");
    activeModalSegment = null;
  }

  modalUnlockCheckbox.addEventListener("change", (e) => {
    modalRawEditor.disabled = !e.target.checked;
  });

  // 当切换标签下拉框时，同步更新首行 # @AI:TAG
  modalTagSelect.addEventListener("change", (e) => {
    const newTag = e.target.value;
    const lines = modalRawEditor.value.split("\n");
    if (lines.length > 0 && /@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)/i.test(lines[0])) {
      lines[0] = lines[0].replace(/@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)/i, `@AI:${newTag}`);
      modalRawEditor.value = lines.join("\n");
    }
    const isLock = newTag === "LOCK";
    modalLockGuardBar.style.display = isLock ? "flex" : "none";
    if (!isLock) {
      modalRawEditor.disabled = false;
    } else {
      modalRawEditor.disabled = !modalUnlockCheckbox.checked;
    }
  });

  document.getElementById("btn-close-modal").addEventListener("click", closeBlockModal);
  document.getElementById("btn-cancel-modal").addEventListener("click", closeBlockModal);

  document.getElementById("btn-save-modal").addEventListener("click", async () => {
    if (!activeModalSegment) return;
    const res = await fetch("/api/segment/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: currentFile,
        start_line: activeModalSegment.start_line,
        end_line: activeModalSegment.end_line,
        new_raw_text: modalRawEditor.value,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      closeBlockModal();
      await openDocument(currentFile);
    }
  });

  // ---------------------------------------------------------------------------
  // 5. 纯文本无损保存与新建文件
  // ---------------------------------------------------------------------------
  document.getElementById("btn-save-raw").addEventListener("click", async () => {
    const res = await fetch("/api/document/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: currentFile,
        content: rawTextarea.value,
      }),
    });
    const out = await res.json();
    if (out.ok) {
      await openDocument(currentFile);
      alert("已无损保存至 " + currentFile);
    }
  });

  document.getElementById("btn-new-file").addEventListener("click", async () => {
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
  // 6. 顶部视图模式切换 (架构渲染器 / 流程图目录 / 纯文本无损)
  // ---------------------------------------------------------------------------
  const viewFlowchartEl = document.getElementById("view-flowchart");
  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".mode-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const mode = btn.dataset.mode;
      viewBlocksEl.style.display = mode === "blocks" ? "flex" : "none";
      if (viewFlowchartEl) viewFlowchartEl.style.display = mode === "flowchart" ? "flex" : "none";
      viewRawEl.style.display = mode === "raw" ? "flex" : "none";
    });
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
