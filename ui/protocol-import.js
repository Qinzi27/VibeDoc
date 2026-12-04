/**
 * VibeDoc 项目目录一键导入 @AI:* 多 Agent 协作规范前端模块 (ui/protocol-import.js)
 *
 * 提供：
 * 1. 左侧栏轻量引导提示条 (#protocol-onboarding-banner)：
 *    - 切换到尚未接入 @AI:* 规范的新目录时自动显示（展示已探测到的常用 Agent 数量，支持按目录忽略）
 *    - 导入任一规范文件后自动隐藏
 * 2. 一键导入规范弹窗 (#protocol-import-modal)：
 *    - 覆盖 7 大主流 AI 编程工具：AGENTS.md / CLAUDE.md / GEMINI.md / Cursor / Windsurf / Copilot / Cline(Roo)
 *    - 智能环境探测：依据目录配置特征 + 本机已安装 CLI/IDE 自动分组并仅预勾选正在使用的 Agent
 *    - 两种组织模式：
 *      * 精简指针（推荐）：AGENTS.md 承载完整规范作为单一真相源，其余 Agent 仅写入 5 行核心摘要 + 指向 AGENTS.md 指针
 *      * 完整内联：每个勾选的目标文件各自写入完整自包含规范
 *    - 逐文件实时 Unified Diff 预览 + 幂等区块安全合并与安全移除
 */

window.VibeProtocolImport = (function () {
  const DISMISSED_KEY = "vibedoc_proto_banner_dismissed_v1";
  const LANG_MODE_KEY = "vibedoc_proto_import_lang_mode";
  const SYNC_MODE_KEY = "vibedoc_proto_import_sync_mode";

  let initialized = false;
  let modalOpen = false;
  let loading = false;
  let applying = false;
  let statusData = null;
  let previewData = null;
  let langMode = localStorage.getItem(LANG_MODE_KEY) || "bilingual";
  if (!["bilingual", "zh", "en"].includes(langMode)) langMode = "bilingual";
  let syncMode = localStorage.getItem(SYNC_MODE_KEY) || "pointer";
  if (!["pointer", "inline"].includes(syncMode)) syncMode = "pointer";
  let selectedTargetIds = new Set(["agents_md"]);
  let activePreviewId = "agents_md";
  let initializedSelectionForWorkspace = "";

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

  function loadDismissedPaths() {
    try {
      const raw = JSON.parse(localStorage.getItem(DISMISSED_KEY) || "[]");
      return Array.isArray(raw) ? raw.filter((x) => typeof x === "string") : [];
    } catch (_) {
      return [];
    }
  }

  function isPathDismissed(wsPath) {
    if (!wsPath) return false;
    return loadDismissedPaths().includes(wsPath);
  }

  function dismissPath(wsPath) {
    if (!wsPath) return;
    const list = loadDismissedPaths().filter((p) => p !== wsPath);
    list.push(wsPath);
    while (list.length > 50) list.shift();
    try {
      localStorage.setItem(DISMISSED_KEY, JSON.stringify(list));
    } catch (_) {}
  }

  function clearDismissedPath(wsPath) {
    if (!wsPath) return;
    const list = loadDismissedPaths().filter((p) => p !== wsPath);
    try {
      localStorage.setItem(DISMISSED_KEY, JSON.stringify(list));
    } catch (_) {}
  }

  async function copyText(text) {
    if (!text) return false;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {}
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return Boolean(ok);
    } catch (_) {
      return false;
    }
  }

  function emitStatusEvent() {
    try {
      window.dispatchEvent(new CustomEvent("vibedoc:protocol-status", { detail: statusData }));
    } catch (_) {}
  }

  function actionBadgeInfo(action) {
    switch (action) {
      case "create":
        return { cls: "is-create", label: txt("新建", "Create") };
      case "append":
        return { cls: "is-append", label: txt("安全追加", "Safe Append") };
      case "update":
        return { cls: "is-update", label: txt("更新区块", "Update Block") };
      case "up_to_date":
        return { cls: "is-current", label: txt("已是最新", "Up to Date") };
      case "marker_conflict":
      case "blocked":
        return { cls: "is-blocked", label: txt("安全拦截", "Blocked") };
      default:
        return { cls: "is-current", label: String(action || "") };
    }
  }

  function actionExplain(target) {
    if (!target) return "";
    if (!target.can_apply && target.error) return target.error;
    const kindHint =
      target.block_kind === "pointer"
        ? txt("（精简指针模式：写入 5 行核心摘要并指向 AGENTS.md）", " (Pointer mode: 5-line summary referencing AGENTS.md)")
        : target.is_canonical
        ? txt("（单一真相源：承载完整 @AI:* 协议与本项目语言注释表）", " (Canonical Single Source of Truth with project comment syntax)")
        : txt("（完整内联模式：写入完整自包含规范）", " (Full inline mode: self-contained protocol)");

    switch (target.action) {
      case "create":
        return txt("当前目录尚无此文件，将新建并写入规范", "File does not exist yet and will be created") + kindHint;
      case "append":
        return (
          txt(
            "检测到已有规则文件：将在末尾安全追加 <!-- VIBEDOC:PROTOCOL:START --> 区块，原有内容一字不改",
            "Existing file detected: safely appends fenced block at end without altering your rules"
          ) + kindHint
        );
      case "update":
        return (
          txt(
            "检测到已有 VibeDoc 区块：仅原地更新起止标记内内容，保留您的全部自定义规则",
            "Existing VibeDoc block detected: updates only inside markers while keeping custom rules intact"
          ) + kindHint
        );
      case "up_to_date":
        return txt("该文件已包含与当前模式及目录语言匹配的最新规范区块，无需改动。", "Already matches the latest protocol block for this mode & workspace.");
      default:
        return target.error || "";
    }
  }

  function syncSelectionDefaults(data) {
    if (!data || !Array.isArray(data.targets)) return;
    if (initializedSelectionForWorkspace === data.workspace_path) return;
    initializedSelectionForWorkspace = data.workspace_path || "";
    const next = new Set();
    data.targets.forEach((t) => {
      if (t.can_apply && t.recommended_selected) {
        next.add(t.id);
      }
    });
    if (next.size === 0) {
      const agents = data.targets.find((t) => t.id === "agents_md" && t.can_apply);
      if (agents) next.add(agents.id);
    }
    selectedTargetIds = next;
    const first = data.targets.find((t) => next.has(t.id)) || data.targets[0];
    if (first) activePreviewId = first.id;
  }

  // ---------------------------------------------------------------------------
  // Sidebar Onboarding Banner (#protocol-onboarding-banner)
  // ---------------------------------------------------------------------------
  function renderBanner() {
    const el = document.getElementById("protocol-onboarding-banner");
    if (!el) return;

    const show =
      Boolean(statusData && statusData.ok && !statusData.initialized) &&
      !isPathDismissed(statusData.workspace_path);

    if (!show) {
      el.classList.add("hidden");
      el.innerHTML = "";
      return;
    }

    const detectedTargets = (statusData.targets || []).filter((t) => t.detected && t.can_apply);
    const detCount = detectedTargets.length;
    const subText =
      detCount > 1
        ? txt(
            `已探测到 ${detCount} 个常用 Agent 环境，一键导入统一规范`,
            `Detected ${detCount} active agent target(s) — import unified rules`
          )
        : txt("为 Claude / Cursor / Codex / Gemini 一键导入规范", "Import @AI:* rules for your AI coding agents");

    el.classList.remove("hidden");
    el.innerHTML = `
      <div class="proto-banner-top">
        <div class="proto-banner-title">
          <span class="proto-banner-ico">${ico("shield-check", 13)}</span>
          <span>${esc(txt("未接入 @AI 规范", "No @AI Protocol"))}</span>
        </div>
        <button
          type="button"
          class="proto-banner-dismiss"
          data-proto-dismiss="1"
          title="${esc(txt("此目录不再提示（随时可从文件菜单打开）", "Dismiss for this folder (reopen anytime from File menu)"))}"
          aria-label="Dismiss"
        >${ico("x", 12)}</button>
      </div>
      <div class="proto-banner-sub">${esc(subText)}</div>
      <div class="proto-banner-actions">
        <button type="button" class="btn btn-primary btn-xs proto-banner-cta" data-proto-open="1">
          ${ico("sparkles", 12)}
          <span>${esc(txt("一键导入规范…", "Import Rules…"))}</span>
        </button>
      </div>
    `;

    const openBtn = el.querySelector("[data-proto-open]");
    if (openBtn) {
      openBtn.addEventListener("click", () => open());
    }
    const dismissBtn = el.querySelector("[data-proto-dismiss]");
    if (dismissBtn) {
      dismissBtn.addEventListener("click", () => {
        dismissPath(statusData && statusData.workspace_path);
        renderBanner();
      });
    }
  }

  // ---------------------------------------------------------------------------
  // Unified Diff Renderer
  // ---------------------------------------------------------------------------
  function renderDiffHtml(target, fallbackBlock) {
    if (!target) return "";
    if (!target.can_apply && target.error) {
      return `<div class="proto-diff-blocked">${ico("shield-alert", 15)}<span>${esc(target.error)}</span></div>`;
    }
    const blockToShow = target.block_text || fallbackBlock || "";
    if (target.action === "up_to_date") {
      return `
        <div class="proto-diff-uptodate-note">
          ${ico("check-circle", 14)}
          <span>${esc(txt("当前文件内容与最新规范完全一致，以下为生效区块：", "Already up to date. Active protocol block:"))}</span>
        </div>
        <pre class="proto-raw-preview">${esc(blockToShow)}</pre>
      `;
    }
    const diffStr = target.diff || "";
    if (!diffStr) {
      return `<pre class="proto-raw-preview">${esc(blockToShow)}</pre>`;
    }
    const lines = diffStr.split("\n");
    const html = lines
      .map((line) => {
        let cls = "is-ctx";
        if (line.startsWith("+++") || line.startsWith("---")) cls = "is-meta";
        else if (line.startsWith("@@")) cls = "is-hunk";
        else if (line.startsWith("+")) cls = "is-add";
        else if (line.startsWith("-")) cls = "is-del";
        return `<div class="proto-diff-line ${cls}">${esc(line || " ")}</div>`;
      })
      .join("");
    return `<div class="proto-diff-code" role="region" aria-label="Unified Diff">${html}</div>`;
  }

  function renderTargetRowHtml(t, activeTarget) {
    const badge = actionBadgeInfo(t.action);
    const checked = selectedTargetIds.has(t.id) && t.can_apply;
    const isActive = activeTarget && activeTarget.id === t.id;
    const delta =
      t.added_lines > 0 || t.removed_lines > 0
        ? `<span class="proto-delta">${t.added_lines > 0 ? `<em class="is-add">+${t.added_lines}</em>` : ""}${
            t.removed_lines > 0 ? `<em class="is-del">-${t.removed_lines}</em>` : ""
          }</span>`
        : "";
    const reason = isEn() ? t.detection_reason_en : t.detection_reason_zh;
    const kindLabel = t.is_canonical
      ? txt("主规范", "Canonical")
      : t.block_kind === "pointer"
      ? txt("精简指针", "Pointer")
      : txt("完整内联", "Inline");
    const kindCls = t.is_canonical ? "is-canonical" : t.block_kind === "pointer" ? "is-pointer" : "is-inline";

    return `
      <div class="proto-target-item ${isActive ? "is-active" : ""} ${!t.can_apply ? "is-disabled" : ""}" data-proto-select-row="${esc(t.id)}">
        <input
          type="checkbox"
          class="proto-target-check"
          data-proto-check="${esc(t.id)}"
          ${checked ? "checked" : ""}
          ${!t.can_apply ? "disabled" : ""}
          aria-label="${esc(t.rel_path)}"
        />
        <div class="proto-target-info">
          <div class="proto-target-head">
            <code class="proto-target-path" title="${esc(t.rel_path)}">${esc(t.rel_path)}</code>
            <span class="proto-action-pill ${badge.cls}">${esc(badge.label)}</span>
          </div>
          <div class="proto-target-meta">
            <span class="proto-tool-name">${esc(isEn() ? t.tool_en : t.tool_zh)}</span>
            ${delta}
          </div>
          <div class="proto-target-tags">
            <span class="proto-kind-pill ${kindCls}">${esc(kindLabel)}</span>
            ${reason ? `<span class="proto-detect-tag">${esc(reason)}</span>` : ""}
          </div>
        </div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Modal Rendering
  // ---------------------------------------------------------------------------
  function renderModal() {
    const backdrop = document.getElementById("protocol-import-modal");
    if (!backdrop) return;
    if (!modalOpen) {
      backdrop.classList.add("hidden");
      return;
    }
    backdrop.classList.remove("hidden");

    const data = previewData || statusData;
    const targets = (data && data.targets) || [];
    const detectedTargets = targets.filter((t) => t.detected);
    const otherTargets = targets.filter((t) => !t.detected);
    const activeTarget = targets.find((t) => t.id === activePreviewId) || detectedTargets[0] || targets[0] || null;
    if (activeTarget) activePreviewId = activeTarget.id;

    const detectedLangs = (data && data.detected_languages) || [];
    const realLangs = detectedLangs.filter((l) => l.count > 0);
    const langsHtml = realLangs.length
      ? realLangs
          .slice(0, 6)
          .map(
            (l) =>
              `<span class="proto-lang-chip" title="${esc(l.open_example)} … ${esc(l.end_example)}">${esc(
                isEn() ? l.name_en : l.name_zh
              )} <em>${l.count}</em></span>`
          )
          .join("")
      : `<span class="proto-lang-chip">${esc(txt("通用多语言模板（空/新目录）", "Universal Multi-Language Template"))}</span>`;

    const checkedTargets = targets.filter((t) => selectedTargetIds.has(t.id) && t.can_apply);
    const actionableTargets = checkedTargets.filter((t) => t.action !== "up_to_date");
    const installedCount = data ? Number(data.installed_count) || 0 : 0;

    // Warn gently if pointer mode is active, pointer targets are checked, and AGENTS.md is neither installed nor checked
    const agentsTarget = targets.find((t) => t.id === "agents_md");
    const hasPointerChecked = checkedTargets.some((t) => t.block_kind === "pointer");
    const missingCanonical =
      syncMode === "pointer" &&
      hasPointerChecked &&
      agentsTarget &&
      !agentsTarget.has_protocol &&
      !selectedTargetIds.has("agents_md");

    let applyLabel = txt("一键导入规范", "Import Protocol Rules");
    if (applying) {
      applyLabel = txt("正在写入…", "Applying…");
    } else if (checkedTargets.length === 0) {
      applyLabel = txt("请至少选择 1 个文件", "Select at least 1 file");
    } else if (actionableTargets.length === 0) {
      applyLabel = txt("所选文件均已是最新", "All Selected Up to Date");
    } else {
      applyLabel = txt(
        `一键导入规范（${actionableTargets.length} 个文件）`,
        `Import Protocol (${actionableTargets.length} file${actionableTargets.length > 1 ? "s" : ""})`
      );
    }

    const hostState = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : {};
    const workspaceFiles = Array.isArray(hostState.workspaceFiles) ? hostState.workspaceFiles : [];
    const canOpenActiveInEditor =
      Boolean(activeTarget && activeTarget.exists && workspaceFiles.includes(activeTarget.rel_path));

    backdrop.innerHTML = `
      <div class="modal-window proto-modal-window">
        <div class="proto-modal-header">
          <div class="proto-modal-title-group">
            <div class="proto-modal-icon">${ico("shield-check", 18)}</div>
            <div class="proto-modal-heading">
              <h2 id="proto-modal-title" class="proto-modal-title">${esc(
                txt("一键导入多 Agent @AI:* 协作规范", "Import Multi-Agent @AI:* Protocol")
              )}</h2>
              <p class="proto-modal-subtitle">
                <span class="proto-ws-pill">${ico("folder-open", 11)} ${esc((data && data.workspace_name) || "Workspace")}</span>
                <span>${esc(
                  txt(
                    "已按目录特征与本机 CLI/IDE 智能推荐常用 Agent，支持单一真相源 + 精简指针避免重复漂移",
                    "Auto-detected your active agents; keeps AGENTS.md as Single Source of Truth with lightweight pointers"
                  )
                )}</span>
              </p>
            </div>
          </div>
          <button type="button" class="icon-btn icon-btn-xs" data-proto-close="1" title="${esc(txt("关闭 (Esc)", "Close (Esc)"))}" aria-label="Close">
            ${ico("x", 15)}
          </button>
        </div>

        ${
          loading && !data
            ? `<div class="proto-loading-state">${ico("refresh-cw", 15)} <span>${esc(txt("正在探测当前目录语言与已安装 Agent…", "Detecting workspace languages and installed agents…"))}</span></div>`
            : `
        <div class="proto-modal-body">
          <aside class="proto-left-col">
            <div class="proto-section-block">
              <div class="proto-section-label">${esc(txt("探测到的目录语言（自动适配注释写法）", "Detected Workspace Languages"))}</div>
              <div class="proto-lang-chips">${langsHtml}</div>
            </div>

            <div class="proto-section-block">
              <div class="proto-section-label">${esc(txt("多 Agent 组织方式", "Multi-Agent Sync Mode"))}</div>
              <div class="proto-seg-group proto-seg-2" role="group" aria-label="Sync Mode">
                <button type="button" class="proto-seg-btn ${syncMode === "pointer" ? "active" : ""}" data-proto-sync="pointer">${esc(txt("单一真相源 + 指针", "Single Source + Pointer"))}</button>
                <button type="button" class="proto-seg-btn ${syncMode === "inline" ? "active" : ""}" data-proto-sync="inline">${esc(txt("各文件完整内联", "Full Inline Each"))}</button>
              </div>
              <div class="proto-mode-hint">${esc(
                syncMode === "pointer"
                  ? txt("AGENTS.md 存完整规范；其余 Agent 仅写 5 行核心铁律 + 引用指针，零重复", "Full spec lives in AGENTS.md; other agents get a 5-line summary + pointer")
                  : txt("每个勾选的 Agent 规则文件均独立写入完整规范与注释语法表", "Every selected agent file receives the complete self-contained protocol")
              )}</div>
            </div>

            <div class="proto-section-block">
              <div class="proto-section-label">${esc(txt("规范文案语言", "Rule Document Language"))}</div>
              <div class="proto-seg-group" role="group" aria-label="Rule Language">
                <button type="button" class="proto-seg-btn ${langMode === "bilingual" ? "active" : ""}" data-proto-lang="bilingual">${esc(txt("中英双语", "Bilingual"))}</button>
                <button type="button" class="proto-seg-btn ${langMode === "zh" ? "active" : ""}" data-proto-lang="zh">中文</button>
                <button type="button" class="proto-seg-btn ${langMode === "en" ? "active" : ""}" data-proto-lang="en">English</button>
              </div>
            </div>

            <div class="proto-section-block proto-targets-block">
              <div class="proto-section-row">
                <span class="proto-section-label">${esc(
                  txt(`已探测 / 推荐接入 (${detectedTargets.length})`, `Detected & Recommended (${detectedTargets.length})`)
                )}</span>
                <button type="button" class="btn-link-xs" data-proto-select-recommended="1">${esc(txt("仅选推荐", "Recommended"))}</button>
              </div>

              ${
                missingCanonical
                  ? `<div class="proto-pointer-warn">
                      <span>${esc(txt("精简指针需配合 AGENTS.md 主规范使用", "Pointer mode works best with AGENTS.md"))}</span>
                      <button type="button" class="btn-link-xs" data-proto-add-agents="1">${esc(txt("勾选 AGENTS.md", "+ AGENTS.md"))}</button>
                    </div>`
                  : ""
              }

              <div class="proto-target-list" role="listbox">
                ${detectedTargets.map((t) => renderTargetRowHtml(t, activeTarget)).join("")}
              </div>

              ${
                otherTargets.length > 0
                  ? `
                <div class="proto-section-row proto-other-head">
                  <span class="proto-section-label">${esc(txt(`其他可选 Agent (${otherTargets.length})`, `More Agents (${otherTargets.length})`))}</span>
                  <button type="button" class="btn-link-xs" data-proto-select-all="1">${esc(
                    checkedTargets.length === targets.filter((t) => t.can_apply).length
                      ? txt("取消全选", "Unselect All")
                      : txt("全部勾选", "Select All")
                  )}</button>
                </div>
                <div class="proto-target-list" role="listbox">
                  ${otherTargets.map((t) => renderTargetRowHtml(t, activeTarget)).join("")}
                </div>
              `
                  : ""
              }
            </div>
          </aside>

          <section class="proto-right-col">
            ${
              activeTarget
                ? `
              <div class="proto-preview-head">
                <div class="proto-preview-title-col">
                  <div class="proto-preview-file-row">
                    ${ico("file-code", 14)}
                    <code>${esc(activeTarget.rel_path)}</code>
                    <span class="proto-action-pill ${actionBadgeInfo(activeTarget.action).cls}">${esc(
                      actionBadgeInfo(activeTarget.action).label
                    )}</span>
                  </div>
                  <div class="proto-preview-explain">${esc(actionExplain(activeTarget))}</div>
                </div>
                <div class="proto-preview-tools">
                  ${
                    canOpenActiveInEditor
                      ? `<button type="button" class="btn btn-xs" data-proto-open-file="${esc(activeTarget.rel_path)}">${ico("external-link", 12)}<span>${esc(
                          txt("打开文件", "Open")
                        )}</span></button>`
                      : ""
                  }
                  <button type="button" class="btn btn-xs" data-proto-copy-block="1" title="${esc(txt("复制完整万能 @AI:* 协议规范（可用于任意未列出的 Agent）", "Copy full protocol block for any other agent"))}">${ico("copy", 12)}<span>${esc(
                    txt("复制完整规范", "Copy Full Spec")
                  )}</span></button>
                </div>
              </div>
              <div class="proto-diff-scroll">
                ${renderDiffHtml(activeTarget, data && data.protocol_block)}
              </div>
            `
                : ""
            }
          </section>
        </div>

        <footer class="proto-modal-footer">
          <div class="proto-footer-left">
            <span class="proto-safety-hint">
              ${ico("lock", 12)}
              <span>${esc(txt("仅在起止标记块内幂等合并，绝不覆盖您原有规则", "Idempotent fenced-block merge — never overwrites your rules"))}</span>
            </span>
            ${
              installedCount > 0
                ? `<button type="button" class="btn-link-xs proto-remove-link" data-proto-remove="1" ${applying ? "disabled" : ""}>${esc(
                    txt(`移除已导入区块 (${installedCount})`, `Remove Imported (${installedCount})`)
                  )}</button>`
                : ""
            }
          </div>
          <div class="proto-footer-actions">
            <button type="button" class="btn" data-proto-close="1" ${applying ? "disabled" : ""}>${esc(txt("取消", "Cancel"))}</button>
            <button
              type="button"
              class="btn btn-primary"
              data-proto-apply="1"
              ${applying || checkedTargets.length === 0 || actionableTargets.length === 0 ? "disabled" : ""}
            >
              ${ico("sparkles", 13)}
              <span>${esc(applyLabel)}</span>
            </button>
          </div>
        </footer>
        `
        }
      </div>
    `;

    bindModalEvents(backdrop);
  }

  function bindModalEvents(backdrop) {
    backdrop.querySelectorAll("[data-proto-close]").forEach((btn) => {
      btn.addEventListener("click", () => close());
    });

    backdrop.querySelectorAll("[data-proto-sync]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextMode = btn.getAttribute("data-proto-sync");
        if (!nextMode || nextMode === syncMode) return;
        syncMode = nextMode;
        try {
          localStorage.setItem(SYNC_MODE_KEY, syncMode);
        } catch (_) {}
        loadPreview();
      });
    });

    backdrop.querySelectorAll("[data-proto-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextMode = btn.getAttribute("data-proto-lang");
        if (!nextMode || nextMode === langMode) return;
        langMode = nextMode;
        try {
          localStorage.setItem(LANG_MODE_KEY, langMode);
        } catch (_) {}
        loadPreview();
      });
    });

    const recBtn = backdrop.querySelector("[data-proto-select-recommended]");
    if (recBtn) {
      recBtn.addEventListener("click", () => {
        const targets = ((previewData || statusData) && (previewData || statusData).targets) || [];
        selectedTargetIds.clear();
        targets.forEach((t) => {
          if (t.can_apply && t.recommended_selected) selectedTargetIds.add(t.id);
        });
        renderModal();
      });
    }

    const addAgentsBtn = backdrop.querySelector("[data-proto-add-agents]");
    if (addAgentsBtn) {
      addAgentsBtn.addEventListener("click", () => {
        selectedTargetIds.add("agents_md");
        activePreviewId = "agents_md";
        renderModal();
      });
    }

    const toggleAllBtn = backdrop.querySelector("[data-proto-select-all]");
    if (toggleAllBtn) {
      toggleAllBtn.addEventListener("click", () => {
        const targets = ((previewData || statusData) && (previewData || statusData).targets) || [];
        const applicable = targets.filter((t) => t.can_apply);
        const allChecked = applicable.every((t) => selectedTargetIds.has(t.id));
        if (allChecked) {
          selectedTargetIds.clear();
        } else {
          applicable.forEach((t) => selectedTargetIds.add(t.id));
        }
        renderModal();
      });
    }

    backdrop.querySelectorAll("[data-proto-check]").forEach((chk) => {
      chk.addEventListener("click", (e) => e.stopPropagation());
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-proto-check");
        if (!id) return;
        if (chk.checked) selectedTargetIds.add(id);
        else selectedTargetIds.delete(id);
        activePreviewId = id;
        renderModal();
      });
    });

    backdrop.querySelectorAll("[data-proto-select-row]").forEach((row) => {
      row.addEventListener("click", () => {
        const id = row.getAttribute("data-proto-select-row");
        if (!id || id === activePreviewId) return;
        activePreviewId = id;
        renderModal();
      });
    });

    const copyBtn = backdrop.querySelector("[data-proto-copy-block]");
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        const block = (previewData && previewData.protocol_block) || (statusData && statusData.protocol_block) || "";
        const ok = await copyText(block);
        if (window.VibeToast) {
          window.VibeToast.show(
            ok
              ? txt("已复制完整万能 @AI:* 协议规范（可粘贴到任意 Agent）", "Copied full @AI:* protocol spec")
              : txt("复制失败", "Copy failed"),
            ok ? "ok" : "err"
          );
        }
      });
    }

    const openFileBtn = backdrop.querySelector("[data-proto-open-file]");
    if (openFileBtn) {
      openFileBtn.addEventListener("click", () => {
        const fp = openFileBtn.getAttribute("data-proto-open-file");
        close();
        if (fp && window.VibeDocHost && window.VibeDocHost.openFile) {
          window.VibeDocHost.openFile(fp);
        }
      });
    }

    const applyBtn = backdrop.querySelector("[data-proto-apply]");
    if (applyBtn) {
      applyBtn.addEventListener("click", () => applySelected());
    }

    const removeBtn = backdrop.querySelector("[data-proto-remove]");
    if (removeBtn) {
      removeBtn.addEventListener("click", () => confirmAndRemoveInstalled());
    }
  }

  // ---------------------------------------------------------------------------
  // API Calls
  // ---------------------------------------------------------------------------
  async function refreshStatus() {
    try {
      const url = `/api/workspace/protocol/status?lang=${encodeURIComponent(langMode)}&sync_mode=${encodeURIComponent(syncMode)}`;
      const res = await fetch(url);
      if (!res.ok) return null;
      const data = await res.json();
      if (data && data.ok) {
        statusData = data;
        syncSelectionDefaults(data);
        renderBanner();
        emitStatusEvent();
        return data;
      }
    } catch (_) {}
    return null;
  }

  async function loadPreview() {
    loading = true;
    renderModal();
    try {
      const res = await fetch("/api/workspace/protocol/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lang: langMode, sync_mode: syncMode }),
      });
      const data = await res.json();
      if (data && data.ok) {
        previewData = data;
        statusData = data;
        syncSelectionDefaults(data);
        renderBanner();
        emitStatusEvent();
      }
    } catch (_) {
      if (window.VibeToast) {
        window.VibeToast.err(txt("加载规范预览失败，请重试", "Failed to load protocol preview"));
      }
    } finally {
      loading = false;
      renderModal();
    }
  }

  async function applySelected() {
    const targets = Array.from(selectedTargetIds);
    if (!targets.length || applying) return;
    applying = true;
    renderModal();

    try {
      const res = await fetch("/api/workspace/protocol/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ targets, lang: langMode, sync_mode: syncMode }),
      });
      const data = await res.json();
      if (!data.ok && !data.partial_ok) {
        if (window.VibeToast) {
          window.VibeToast.err(data.error || txt("导入规范失败", "Failed to import protocol rules"));
        }
        return;
      }

      if (data.status) {
        previewData = data.status;
        statusData = data.status;
        clearDismissedPath(data.status.workspace_path);
        renderBanner();
        emitStatusEvent();
      }

      const c = data.counts || {};
      const parts = [];
      if (c.created) parts.push(txt(`新建 ${c.created} 个`, `created ${c.created}`));
      if (c.appended) parts.push(txt(`安全追加 ${c.appended} 个`, `appended ${c.appended}`));
      if (c.updated) parts.push(txt(`更新 ${c.updated} 个`, `updated ${c.updated}`));
      if (!parts.length && c.up_to_date) parts.push(txt("均已是最新", "already up to date"));
      if (c.failed) parts.push(txt(`跳过异常 ${c.failed} 个`, `${c.failed} failed`));

      if (window.VibeToast) {
        window.VibeToast.show(
          txt(`@AI:* 规范已导入：${parts.join("，")}`, `@AI:* protocol imported: ${parts.join(", ")}`),
          c.failed ? "warn" : "ok"
        );
      }

      if (window.VibeDocHost && window.VibeDocHost.refreshWorkspaceFiles) {
        window.VibeDocHost.refreshWorkspaceFiles();
      }
    } catch (err) {
      if (window.VibeToast) {
        window.VibeToast.err(String((err && err.message) || err || "Apply failed"));
      }
    } finally {
      applying = false;
      renderModal();
    }
  }

  async function confirmAndRemoveInstalled() {
    const data = previewData || statusData;
    const installed = ((data && data.targets) || []).filter((t) => t.has_protocol);
    if (!installed.length || applying) return;

    const names = installed.map((t) => t.rel_path).join("、");
    const confirmed = window.VibeDialog
      ? await window.VibeDialog.confirm({
          title: txt("移除已导入的 VibeDoc 规范区块？", "Remove Imported VibeDoc Protocol Blocks?"),
          message: txt(
            `将从以下文件中安全剥离 <!-- VIBEDOC:PROTOCOL:START --> 区块：${names}。您原有的自定义规则将完整保留。`,
            `This will cleanly remove the VibeDoc fenced block from: ${names}. Your own custom rules will remain intact.`
          ),
          confirmText: txt("确认移除", "Remove"),
          cancelText: txt("取消", "Cancel"),
          tone: "danger",
        })
      : true;

    if (!confirmed) return;

    applying = true;
    renderModal();
    try {
      const res = await fetch("/api/workspace/protocol/remove", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ targets: installed.map((t) => t.id), lang: langMode, sync_mode: syncMode }),
      });
      const out = await res.json();
      if (out.status) {
        previewData = out.status;
        statusData = out.status;
        renderBanner();
        emitStatusEvent();
      }
      if (window.VibeToast) {
        const c = out.counts || {};
        window.VibeToast.ok(
          txt(
            `已移除 VibeDoc 规范区块（更新 ${c.removed || 0} 个，清理空白文件 ${c.deleted || 0} 个）`,
            `Removed protocol block (${c.removed || 0} cleaned, ${c.deleted || 0} deleted)`
          )
        );
      }
      if (window.VibeDocHost && window.VibeDocHost.refreshWorkspaceFiles) {
        window.VibeDocHost.refreshWorkspaceFiles();
      }
    } catch (err) {
      if (window.VibeToast) {
        window.VibeToast.err(String((err && err.message) || err || "Remove failed"));
      }
    } finally {
      applying = false;
      renderModal();
    }
  }

  function open() {
    modalOpen = true;
    renderModal();
    loadPreview();
  }

  function close() {
    if (!modalOpen) return;
    modalOpen = false;
    const backdrop = document.getElementById("protocol-import-modal");
    if (backdrop) backdrop.classList.add("hidden");
  }

  function init() {
    if (initialized) return;
    initialized = true;

    const backdrop = document.getElementById("protocol-import-modal");
    if (backdrop) {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop && !applying) close();
      });
    }

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modalOpen && !applying) {
        e.stopPropagation();
        close();
      }
    });

    window.addEventListener("vibedoc:workspace-changed", () => {
      refreshStatus();
    });

    window.addEventListener("vibedoc:lang-changed", () => {
      renderBanner();
      if (modalOpen) renderModal();
    });

    refreshStatus();
  }

  return {
    init,
    open,
    close,
    refreshStatus,
    getStatus: () => statusData,
    isOpen: () => modalOpen,
  };
})();
