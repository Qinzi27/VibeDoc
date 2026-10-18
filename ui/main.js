/**
 * VibeDoc 主控交互脚本
 * 连接后端解析/校验 API 与前端可插拔主题 (VibeThemeRegistry) 和渲染器 (VibeRendererRegistry)
 */

(function () {
  let currentFile = "examples/mlx_inference.py";
  let currentDocData = null;
  let currentRawText = "";
  let activeModalSegment = null;

  // DOM 引用
  const fileListEl = document.getElementById("file-list");
  const outlineListEl = document.getElementById("outline-list");
  const currentFilePill = document.getElementById("current-file-pill");
  const currentStatsPill = document.getElementById("current-stats-pill");
  const viewBlocksEl = document.getElementById("view-blocks");
  const viewRawEl = document.getElementById("view-raw");
  const rawTextarea = document.getElementById("raw-textarea");
  const themeSelect = document.getElementById("theme-select");

  // Modal 引用
  const blockModal = document.getElementById("block-modal");
  const modalTitle = document.getElementById("modal-title");
  const modalLineRange = document.getElementById("modal-line-range");
  const modalTagSelect = document.getElementById("modal-tag-select");
  const modalSigPreview = document.getElementById("modal-sig-preview");
  const modalPurposePreview = document.getElementById("modal-purpose-preview");
  const modalLockGuardBar = document.getElementById("modal-lock-guard-bar");
  const modalUnlockCheckbox = document.getElementById("modal-unlock-checkbox");
  const modalRawEditor = document.getElementById("modal-raw-editor");
  const modalHashInfo = document.getElementById("modal-hash-info");

  // ---------------------------------------------------------------------------
  // 1. 初始化主题选择器与自定义主题扩展接口
  // ---------------------------------------------------------------------------
  function initThemes() {
    const saved = localStorage.getItem("vibedoc_theme") || "macos-native";
    refreshThemeSelect(saved);
    window.VibeThemeRegistry.apply(saved);

    themeSelect.addEventListener("change", (e) => {
      window.VibeThemeRegistry.apply(e.target.value);
    });

    document.getElementById("btn-custom-theme").addEventListener("click", () => {
      const sample = JSON.stringify(
        {
          id: "forest-mint",
          name: "薄荷森系 (Custom Mint)",
          variables: {
            "--bg-app": "#eef6f0",
            "--bg-surface": "#ffffff",
            "--bg-muted": "#dfeee3",
            "--bg-code": "#f2f8f4",
            "--text-main": "#14291b",
            "--text-secondary": "#3b5944",
            "--text-muted": "#6c8c76",
            "--border-color": "#c5decb",
            "--accent-primary": "#0d9488",
          },
        },
        null,
        2
      );
      const input = prompt(
        "输入自定义主题 JSON（调用 VibeThemeRegistry.register 接口安装并切换）：",
        sample
      );
      if (!input) return;
      try {
        const cfg = JSON.parse(input);
        const curr = window.VibeThemeRegistry.getCurrent();
        cfg.variables = Object.assign({}, curr ? curr.variables : {}, cfg.variables || {});
        window.VibeThemeRegistry.register(cfg.id, cfg);
        refreshThemeSelect(cfg.id);
        window.VibeThemeRegistry.apply(cfg.id);
      } catch (err) {
        alert("主题 JSON 解析失败: " + err.message);
      }
    });
  }

  function refreshThemeSelect(selectedId) {
    const list = window.VibeThemeRegistry.list();
    themeSelect.innerHTML = list
      .map((t) => `<option value="${t.id}" ${t.id === selectedId ? "selected" : ""}>${t.name}</option>`)
      .join("");
  }

  // ---------------------------------------------------------------------------
  // 2. 加载文件列表与文档解析结果
  // ---------------------------------------------------------------------------
  async function loadFileList() {
    const res = await fetch("/api/files");
    const data = await res.json();
    fileListEl.innerHTML = data.files
      .map(
        (f) => {
          const extLabel = (f.split(".").pop() || "TXT").toUpperCase();
          return `
        <li class="file-item ${f === currentFile ? "active" : ""}" data-file="${f}">
          <span>📄 ${f.replace(/^examples\//, "")}</span>
          <span style="font-size:11px;color:var(--text-muted);">${extLabel}</span>
        </li>
      `;
        }
      )
      .join("");

    fileListEl.querySelectorAll(".file-item").forEach((el) => {
      el.addEventListener("click", () => {
        openDocument(el.dataset.file);
      });
    });
  }

  async function openDocument(filepath) {
    currentFile = filepath;
    const res = await fetch(`/api/document?path=${encodeURIComponent(filepath)}`);
    const data = await res.json();
    currentDocData = data.parsed;
    currentRawText = data.raw_text;

    currentFilePill.textContent = filepath;
    currentStatsPill.textContent = `${currentDocData.total_lines} 行 · ${
      currentDocData.segments.filter((s) => s.kind === "ai_block").length
    } 个 @AI 方块`;
    rawTextarea.value = currentRawText;

    renderBlockCanvas();
    renderOutline();
    loadFileList();
  }

  // ---------------------------------------------------------------------------
  // 3. 渲染主画布与左侧 @AI:* 架构大纲
  // ---------------------------------------------------------------------------
  function renderBlockCanvas() {
    if (!currentDocData) return;
    const html = currentDocData.segments
      .map((seg) => window.VibeRendererRegistry.renderSegment(seg, currentFile))
      .join("");
    viewBlocksEl.innerHTML = html;

    // 绑定所有 @AI:* 方块的点击事件 -> 打开窗口化修改器
    viewBlocksEl.querySelectorAll(".ai-card").forEach((card) => {
      card.addEventListener("click", () => {
        const segId = card.dataset.segId;
        const seg = currentDocData.segments.find((s) => s.id === segId);
        if (seg) openBlockModal(seg);
      });
    });
  }

  function bindFlowchartClicks(rootEl) {
    if (!rootEl || !currentDocData) return;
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
    modalTitle.textContent = `@AI:${seg.tag} · ${seg.meaning} (${seg.behavior})`;
    modalLineRange.textContent = `行 ${seg.start_line}-${seg.end_line}`;
    modalTagSelect.value = seg.tag || "LOCK";
    modalSigPreview.textContent = seg.signature || "(无函数签名)";
    modalPurposePreview.textContent = seg.purpose_comment ? `# ${seg.purpose_comment}` : "";
    modalRawEditor.value = seg.raw_text;
    modalHashInfo.textContent = `区块完整性指纹 SHA-256: #${seg.block_hash}`;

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
  initThemes();
  openDocument(currentFile);
})();
