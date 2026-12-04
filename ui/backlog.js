/**
 * VibeDoc 文件夹待定事项列表模块 (Per-Folder Pending Backlog Workbench)
 *
 * 面向每个打开的项目文件夹独立记录未来需要添加的「功能 (Feature)」与「应用 (App)」：
 * - 三种侧边布局随时一键切换：
 *   1. 右侧栏 (right，默认)：左=项目目录/流程图 | 中=主画布 | 右=待定事项
 *   2. 左侧栏 (left)：左=待定事项 | 中=主画布 | 右=项目目录/流程图
 *   3. 左右双侧分栏 (split)：左侧=待定功能 (Features) | 中=主画布 | 右侧=待定应用 (Apps)
 * - 按当前文件夹独立持久化 (<workspace>/.vibedoc/backlog.json)，不污染无关项目
 * - 支持快速回车添加、状态流转 (待定/进行中/已完成)、优先级、关联文件跳转、
 *   一键复制 AI Prompt / Markdown 清单、以及直连「🧪 协作 Lab」
 */

window.VibeBacklog = (function () {
  const STORAGE_LAYOUT = "vibedoc_backlog_layout";
  const STORAGE_COLLAPSED = "vibedoc_backlog_collapsed";
  const STORAGE_WIDTH = "vibedoc_backlog_width";
  const STORAGE_LEFT_OPEN = "vibedoc_backlog_left_open";

  const MIN_WIDTH = 252;
  const MAX_WIDTH = 440;
  const DEFAULT_WIDTH = 304;

  const savedLayout = localStorage.getItem(STORAGE_LAYOUT);
  const initialLayout = ["right", "left", "split"].includes(savedLayout) ? savedLayout : "right";
  const savedWidth = parseInt(localStorage.getItem(STORAGE_WIDTH) || String(DEFAULT_WIDTH), 10);

  const state = {
    bound: false,
    loading: false,
    saving: false,
    layoutMode: initialLayout, // "right" | "left" | "split"
    collapsed: localStorage.getItem(STORAGE_COLLAPSED) === "1",
    leftSlotOpen: localStorage.getItem(STORAGE_LEFT_OPEN) !== "0",
    width: Number.isFinite(savedWidth) ? Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, savedWidth)) : DEFAULT_WIDTH,

    workspaceName: "",
    workspacePath: "",
    storageDisplay: ".vibedoc/backlog.json",
    storageMode: "workspace",
    items: [],
    summary: {
      total: 0,
      todo: 0,
      in_progress: 0,
      done: 0,
      active: 0,
      by_category: { feature: 0, app: 0 },
      active_by_category: { feature: 0, app: 0 },
    },

    // 筛选状态（统一视图）
    filterCategory: "all", // "all" | "feature" | "app"
    filterStatus: "active", // "active" | "all" | "todo" | "in_progress" | "done"
    searchQuery: "",

    // 快速添加草稿（主面板 & 双侧模式左侧栏）
    composerExpanded: false,
    draft: {
      title: "",
      category: "feature",
      priority: "medium",
      notes: "",
      tags: "",
      linked_file: "",
    },
    leftDraft: {
      title: "",
      priority: "medium",
    },

    // 行内编辑状态
    editingId: null,
    editDraft: null,

    // 轻量提示
    toast: null, // { kind: "ok"|"err", text: string }
    toastTimer: null,
  };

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
    return window.VibeDocHost ? window.VibeDocHost.getState() : null;
  }

  function getCurrentFile() {
    const host = getHostState();
    return (host && host.currentFile) || "";
  }

  function showToast(text, kind) {
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toast = { kind: kind || "ok", text: String(text || "") };
    renderToastOnly();
    state.toastTimer = setTimeout(() => {
      state.toast = null;
      renderToastOnly();
    }, 2600);
  }

  function renderToastOnly() {
    document.querySelectorAll(".backlog-toast-slot").forEach((slot) => {
      if (!state.toast) {
        slot.innerHTML = "";
        return;
      }
      slot.innerHTML = `<div class="backlog-toast backlog-toast-${esc(state.toast.kind)}">${esc(state.toast.text)}</div>`;
    });
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_e) {
        // Fallback below for restricted webview contexts.
      }
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      ta.style.pointerEvents = "none";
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

  // ---------------------------------------------------------------------------
  // 布局同步：对接统一右侧检查器 (VibeLayout) 与顶栏/边缘计数徽标
  // ---------------------------------------------------------------------------
  function applyLayoutToDom() {
    const activeCnt = state.summary ? state.summary.active : 0;
    const countEl = document.getElementById("backlog-topbar-count");
    const tabCountEl = document.getElementById("backlog-tab-count");
    const edgeDotEl = document.getElementById("right-edge-backlog-dot");

    [countEl, tabCountEl].forEach((el) => {
      if (!el) return;
      el.textContent = String(activeCnt);
      el.classList.toggle("has-items", activeCnt > 0);
    });

    if (edgeDotEl) {
      edgeDotEl.classList.toggle("hidden", activeCnt <= 0);
    }

    if (window.VibeLayout) {
      const layout = window.VibeLayout.getState();
      state.collapsed = !(layout.rightOpen && layout.rightTab === "backlog");
      return;
    }

    // 兼容无 VibeLayout 的降级路径
    const sidebarEl = document.getElementById("backlog-sidebar");
    const topbarBtn = document.getElementById("btn-toggle-backlog");
    document.documentElement.style.setProperty("--backlog-width", `${state.width}px`);
    if (topbarBtn) topbarBtn.classList.toggle("active", !state.collapsed);
    if (sidebarEl) sidebarEl.classList.toggle("collapsed", state.collapsed);
  }

  function setLayoutMode(mode) {
    if (!["right", "left", "split"].includes(mode)) return;
    state.layoutMode = "right";
    state.collapsed = false;
    localStorage.setItem(STORAGE_LAYOUT, "right");
    localStorage.setItem(STORAGE_COLLAPSED, "0");
    if (window.VibeLayout) {
      window.VibeLayout.openRightPanel("backlog");
    } else {
      applyLayoutToDom();
      render();
    }
  }

  function toggleCollapsed(forceValue) {
    if (window.VibeLayout) {
      if (forceValue === true) {
        window.VibeLayout.closeRightPanel();
      } else if (forceValue === false) {
        window.VibeLayout.openRightPanel("backlog");
      } else {
        window.VibeLayout.toggleRightPanel("backlog");
      }
      return;
    }
    state.collapsed = typeof forceValue === "boolean" ? forceValue : !state.collapsed;
    localStorage.setItem(STORAGE_COLLAPSED, state.collapsed ? "1" : "0");
    applyLayoutToDom();
    if (!state.collapsed) render();
  }

  // ---------------------------------------------------------------------------
  // 后端 API 交互
  // ---------------------------------------------------------------------------
  function applyServerPayload(data) {
    if (!data || !data.ok) return;
    state.workspaceName = data.workspace_name || "";
    state.workspacePath = data.workspace_path || "";
    state.storageDisplay = data.storage_display || ".vibedoc/backlog.json";
    state.storageMode = data.storage_mode || "workspace";
    state.items = Array.isArray(data.items) ? data.items : [];
    state.summary = data.summary || {
      total: state.items.length,
      todo: 0,
      in_progress: 0,
      done: 0,
      active: 0,
      by_category: { feature: 0, app: 0 },
      active_by_category: { feature: 0, app: 0 },
    };
    if (state.editingId && !state.items.some((it) => it.id === state.editingId)) {
      state.editingId = null;
      state.editDraft = null;
    }
  }

  async function loadBacklog() {
    state.loading = true;
    try {
      const res = await fetch("/api/backlog");
      const data = await res.json();
      if (res.ok && data.ok) {
        applyServerPayload(data);
      }
    } catch (_e) {
      showToast(txt("读取待定事项失败", "Failed to load backlog"), "err");
    } finally {
      state.loading = false;
      applyLayoutToDom();
      render();
    }
  }

  async function createItem(payload, resetTarget) {
    const title = String((payload && payload.title) || "").trim();
    if (!title || state.saving) return false;
    state.saving = true;
    try {
      const res = await fetch("/api/backlog/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(data.error || txt("添加失败", "Add failed"), "err");
        return false;
      }
      applyServerPayload(data);
      if (resetTarget === "left") {
        state.leftDraft.title = "";
      } else {
        state.draft.title = "";
        state.draft.notes = "";
        state.draft.tags = "";
        state.draft.linked_file = "";
        state.composerExpanded = false;
      }
      applyLayoutToDom();
      render();
      showToast(
        txt(`已添加到「${state.workspaceName || "当前文件夹"}」`, `Added to "${state.workspaceName || "workspace"}"`),
        "ok"
      );
      return true;
    } catch (_e) {
      showToast(txt("保存失败，请检查本地服务", "Save failed"), "err");
      return false;
    } finally {
      state.saving = false;
    }
  }

  async function patchItem(itemId, patch, quiet) {
    if (!itemId || state.saving) return false;
    state.saving = true;
    try {
      const res = await fetch("/api/backlog/update", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign({ id: itemId }, patch)),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(data.error || txt("更新失败", "Update failed"), "err");
        return false;
      }
      applyServerPayload(data);
      if (state.editingId === itemId && patch._closeEdit) {
        state.editingId = null;
        state.editDraft = null;
      }
      applyLayoutToDom();
      render();
      if (!quiet) {
        showToast(txt("已保存更改", "Saved"), "ok");
      }
      return true;
    } catch (_e) {
      showToast(txt("更新失败，请重试", "Update failed"), "err");
      return false;
    } finally {
      state.saving = false;
    }
  }

  async function removeItem(itemId) {
    if (!itemId || state.saving) return;
    state.saving = true;
    try {
      const res = await fetch("/api/backlog/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: itemId }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(data.error || txt("删除失败", "Delete failed"), "err");
        return;
      }
      applyServerPayload(data);
      applyLayoutToDom();
      render();
      showToast(txt("已移除事项", "Item removed"), "ok");
    } catch (_e) {
      showToast(txt("删除失败", "Delete failed"), "err");
    } finally {
      state.saving = false;
    }
  }

  async function moveItem(itemId, direction) {
    if (!itemId || state.saving) return;
    state.saving = true;
    try {
      const res = await fetch("/api/backlog/reorder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: itemId, direction }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        applyServerPayload(data);
        applyLayoutToDom();
        render();
      }
    } finally {
      state.saving = false;
    }
  }

  async function clearDone() {
    if (!state.summary.done || state.saving) return;
    const msg = txt(
      `确定清理当前文件夹下的 ${state.summary.done} 条已完成事项吗？`,
      `Clear ${state.summary.done} completed items for this folder?`
    );
    const confirmed =
      window.VibeDialog && window.VibeDialog.confirm
        ? await window.VibeDialog.confirm({
            title: txt("清理已完成事项", "Clear Completed Items"),
            message: msg,
            confirmLabel: txt("确认清理", "Clear"),
            tone: "danger",
          })
        : window.confirm(msg);
    if (!confirmed) return;
    state.saving = true;
    try {
      const res = await fetch("/api/backlog/clear_done", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        applyServerPayload(data);
        applyLayoutToDom();
        render();
        showToast(txt(`已清理 ${data.removed_count || 0} 条已完成事项`, `Cleared ${data.removed_count || 0} done items`), "ok");
      }
    } finally {
      state.saving = false;
    }
  }

  async function copyExportMarkdown() {
    try {
      const lang = isEn() ? "en" : "zh";
      const res = await fetch(`/api/backlog/export?lang=${encodeURIComponent(lang)}`);
      const data = await res.json();
      if (!res.ok || !data.ok) {
        showToast(txt("导出失败", "Export failed"), "err");
        return;
      }
      const ok = await copyTextToClipboard(data.markdown || "");
      showToast(
        ok ? txt("已复制 Markdown 清单", "Copied Markdown checklist") : txt("复制失败", "Copy failed"),
        ok ? "ok" : "err"
      );
    } catch (_e) {
      showToast(txt("导出失败", "Export failed"), "err");
    }
  }

  function buildItemPrompt(item) {
    const catLabel = item.category === "app" ? txt("新应用 / 扩展模块", "App / Module") : txt("新功能 / 能力增强", "Feature / Enhancement");
    const prioMap = {
      high: txt("高优先级", "High priority"),
      medium: txt("中优先级", "Medium priority"),
      low: txt("低优先级", "Low priority"),
    };
    const parts = [
      txt(`【目标文件夹】${state.workspaceName || "当前工作区"} (${state.workspacePath || ""})`, `[Workspace] ${state.workspaceName || "Current folder"} (${state.workspacePath || ""})`),
      txt(`【待定事项 · ${catLabel} / ${prioMap[item.priority] || ""}】${item.title}`, `[Backlog · ${catLabel} / ${prioMap[item.priority] || ""}] ${item.title}`),
    ];
    if (item.linked_file) {
      parts.push(txt(`【相关文件】${item.linked_file}`, `[Linked File] ${item.linked_file}`));
    }
    if (item.notes) {
      parts.push(txt(`【详细说明】\n${item.notes}`, `[Details]\n${item.notes}`));
    }
    return parts.join("\n");
  }

  function nextStatus(cur) {
    if (cur === "todo") return "in_progress";
    if (cur === "in_progress") return "done";
    return "todo";
  }

  function getFilteredItems(categoryOverride, applyStatusFilter) {
    const q = state.searchQuery.trim().toLowerCase();
    const activeCat = categoryOverride || state.filterCategory;
    const useStatus = applyStatusFilter !== false;
    return state.items.filter((it) => {
      if (activeCat !== "all" && it.category !== activeCat) return false;
      if (useStatus) {
        if (state.filterStatus === "active" && it.status === "done") return false;
        if (["todo", "in_progress", "done"].includes(state.filterStatus) && it.status !== state.filterStatus) {
          return false;
        }
      }
      if (q) {
        const hay = `${it.title} ${it.notes || ""} ${it.linked_file || ""} ${(it.tags || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  // ---------------------------------------------------------------------------
  // 卡片渲染（主侧栏与双侧模式左侧槽位共用）
  // ---------------------------------------------------------------------------
  function renderStatusButton(status) {
    if (status === "done") {
      return {
        symbol: "✓",
        cls: "status-done",
        title: txt("已完成 — 点击重置为待定", "Done — click to reset to pending"),
      };
    }
    if (status === "in_progress") {
      return {
        symbol: "◐",
        cls: "status-progress",
        title: txt("进行中 — 点击标记为已完成", "In Progress — click to mark done"),
      };
    }
    return {
      symbol: "○",
      cls: "status-todo",
      title: txt("待定 — 点击标记为进行中", "Pending — click to mark in progress"),
    };
  }

  function ico(name, size) {
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13 }) : "";
  }

  function renderPriorityBadge(priority) {
    if (priority === "high") return `<span class="backlog-prio prio-high">${txt("高", "High")}</span>`;
    if (priority === "low") return `<span class="backlog-prio prio-low">${txt("低", "Low")}</span>`;
    return `<span class="backlog-prio prio-medium">${txt("中", "Med")}</span>`;
  }

  function renderCategoryBadge(category) {
    if (category === "app") {
      return `<span class="backlog-cat-badge cat-app">${ico("smartphone", 11)} ${txt("应用", "App")}</span>`;
    }
    return `<span class="backlog-cat-badge cat-feature">${ico("settings", 11)} ${txt("功能", "Feature")}</span>`;
  }

  function renderItemEditCard(item) {
    const d = state.editDraft || {
      title: item.title,
      category: item.category,
      priority: item.priority,
      status: item.status,
      notes: item.notes || "",
      linked_file: item.linked_file || "",
      tags: (item.tags || []).join(", "),
    };
    const curFile = getCurrentFile();
    return `
      <div class="backlog-card backlog-card-editing" data-item-id="${esc(item.id)}">
        <input type="text" class="backlog-input backlog-edit-title" value="${esc(d.title)}" placeholder="${txt("事项标题...", "Item title...")}" />
        <div class="backlog-edit-row">
          <select class="backlog-select backlog-edit-category">
            <option value="feature" ${d.category === "feature" ? "selected" : ""}>${txt("功能", "Feature")}</option>
            <option value="app" ${d.category === "app" ? "selected" : ""}>${txt("应用", "App")}</option>
          </select>
          <select class="backlog-select backlog-edit-priority">
            <option value="high" ${d.priority === "high" ? "selected" : ""}>${txt("高优先", "High")}</option>
            <option value="medium" ${d.priority === "medium" ? "selected" : ""}>${txt("中优先", "Medium")}</option>
            <option value="low" ${d.priority === "low" ? "selected" : ""}>${txt("低优先", "Low")}</option>
          </select>
          <select class="backlog-select backlog-edit-status">
            <option value="todo" ${d.status === "todo" ? "selected" : ""}>${txt("待定", "Todo")}</option>
            <option value="in_progress" ${d.status === "in_progress" ? "selected" : ""}>${txt("进行中", "Doing")}</option>
            <option value="done" ${d.status === "done" ? "selected" : ""}>${txt("已完成", "Done")}</option>
          </select>
        </div>
        <textarea class="backlog-textarea backlog-edit-notes" rows="3" placeholder="${txt("补充思路、需求细节或验收要点...", "Notes, scope, or acceptance details...")}">${esc(d.notes)}</textarea>
        <div class="backlog-edit-link-row">
          <input type="text" class="backlog-input backlog-edit-linked" value="${esc(d.linked_file)}" placeholder="${txt("关联文件相对路径（可选）", "Linked relative file (optional)")}" />
          ${curFile ? `<button type="button" class="btn btn-xs backlog-edit-attach-cur" title="${esc(curFile)}">${ico("paperclip", 12)} ${txt("当前", "Current")}</button>` : ""}
        </div>
        <input type="text" class="backlog-input backlog-edit-tags" value="${esc(d.tags)}" placeholder="${txt("标签（逗号分隔，如 cjs, 可读性）", "Tags (comma-separated)")}" />
        <div class="backlog-edit-actions">
          <button type="button" class="btn btn-xs backlog-edit-cancel">${txt("取消", "Cancel")}</button>
          <button type="button" class="btn btn-xs btn-primary backlog-edit-save">${txt("保存", "Save")}</button>
        </div>
      </div>
    `;
  }

  function renderItemCard(item, opts) {
    opts = opts || {};
    if (state.editingId === item.id) {
      return renderItemEditCard(item);
    }
    const st = renderStatusButton(item.status);
    const isCompact = Boolean(opts.compact);
    const showCatBadge = !opts.hideCategoryBadge;
    const notesHtml = item.notes
      ? `<div class="backlog-card-notes" title="${esc(item.notes)}">${esc(item.notes)}</div>`
      : "";
    const linkedHtml = item.linked_file
      ? `<button type="button" class="backlog-file-chip" data-open-file="${esc(item.linked_file)}" title="${txt("点击打开关联文件", "Click to open linked file")}">${ico("file-code", 11)} ${esc(item.linked_file)}</button>`
      : "";
    const tagsHtml =
      item.tags && item.tags.length
        ? `<div class="backlog-tags-row">${item.tags.map((tg) => `<span class="backlog-tag">#${esc(tg)}</span>`).join("")}</div>`
        : "";
    const progressTag =
      item.status === "in_progress"
        ? `<span class="backlog-status-pill">${txt("进行中", "Doing")}</span>`
        : "";

    return `
      <article class="backlog-card prio-stripe-${esc(item.priority)} status-card-${esc(item.status)} ${isCompact ? "backlog-card-compact" : ""}" data-item-id="${esc(item.id)}">
        <div class="backlog-card-top">
          <button type="button" class="backlog-status-btn ${st.cls}" data-action="cycle-status" title="${esc(st.title)}" aria-label="${esc(st.title)}">${st.symbol}</button>
          <div class="backlog-card-main">
            <div class="backlog-card-title" data-action="dbl-edit" title="${txt("双击编辑事项", "Double-click to edit")}">${esc(item.title)}</div>
            <div class="backlog-card-meta">
              ${showCatBadge ? renderCategoryBadge(item.category) : ""}
              ${renderPriorityBadge(item.priority)}
              ${progressTag}
            </div>
          </div>
        </div>
        ${notesHtml}
        ${linkedHtml || tagsHtml ? `<div class="backlog-card-extras">${linkedHtml}${tagsHtml}</div>` : ""}
        <div class="backlog-card-actions">
          <button type="button" class="backlog-icon-btn" data-action="edit" title="${txt("编辑详情", "Edit")}">${ico("edit", 12)} ${isCompact ? "" : `<span>${txt("编辑", "Edit")}</span>`}</button>
          <button type="button" class="backlog-icon-btn" data-action="send-lab" title="${txt("将该事项送入协作 Lab 任务说明", "Send to Collab Lab task brief")}">${ico("flask", 12)} ${isCompact ? "" : "<span>Lab</span>"}</button>
          <button type="button" class="backlog-icon-btn" data-action="copy-prompt" title="${txt("复制为 AI 任务 Prompt", "Copy as AI Prompt")}">${ico("copy", 12)} ${isCompact ? "" : "<span>Prompt</span>"}</button>
          <span class="backlog-actions-spacer"></span>
          <button type="button" class="backlog-icon-btn backlog-icon-only" data-action="move-up" title="${txt("上移", "Move up")}" aria-label="Move up">${ico("arrow-up", 12)}</button>
          <button type="button" class="backlog-icon-btn backlog-icon-only" data-action="move-down" title="${txt("下移", "Move down")}" aria-label="Move down">${ico("arrow-down", 12)}</button>
          <button type="button" class="backlog-icon-btn backlog-icon-only danger" data-action="delete" title="${txt("删除", "Delete")}" aria-label="Delete">${ico("x", 12)}</button>
        </div>
      </article>
    `;
  }

  function renderDockSwitcher() {
    return `
      <div class="backlog-dock-group" role="group" aria-label="${txt("侧栏位置切换", "Panel dock position")}">
        <button type="button" class="backlog-dock-btn ${state.layoutMode === "left" ? "active" : ""}" data-dock="left" title="${txt("停靠左侧（与目录栏左右互换）", "Dock on Left side")}">◧ ${txt("左", "L")}</button>
        <button type="button" class="backlog-dock-btn ${state.layoutMode === "split" ? "active" : ""}" data-dock="split" title="${txt("左右双侧分栏：左侧=待定功能，右侧=待定应用", "Split Left & Right: Features on Left, Apps on Right")}">◫ ${txt("双侧", "Split")}</button>
        <button type="button" class="backlog-dock-btn ${state.layoutMode === "right" ? "active" : ""}" data-dock="right" title="${txt("停靠右侧（默认）", "Dock on Right side (Default)")}">◨ ${txt("右", "R")}</button>
      </div>
    `;
  }

  function renderMainItemsListHtml() {
    const isSplit = state.layoutMode === "split";
    const visible = getFilteredItems(isSplit ? "app" : null, true);
    if (!visible.length) {
      const emptyMsg = state.searchQuery.trim()
        ? txt("没有匹配的待定事项", "No matching items")
        : isSplit
        ? txt("当前文件夹暂无「待定应用」，在上方输入想法回车添加", "No pending apps for this folder yet")
        : state.filterStatus === "active" && state.summary.done > 0
        ? txt("所有待定事项都已完成！可切换状态查看已完成记录", "All pending items completed!")
        : txt("当前文件夹暂无待定事项，记录你想添加的功能或应用吧", "No pending items for this folder yet");
      return `<div class="backlog-empty">${emptyMsg}</div>`;
    }
    return visible.map((it) => renderItemCard(it, { hideCategoryBadge: isSplit })).join("");
  }

  function renderRightPanel() {
    const root = document.getElementById("backlog-panel-root");
    if (!root) return;

    const isSplit = false;
    const curFile = getCurrentFile();
    const s = state.summary;
    const badgeCount = s.active;
    const addPlaceholder = txt("记录本文件夹未来要加的功能或应用（回车添加）...", "Add a future feature or app (press Enter)...");

    const categoryPickerHtml = `
      <div class="backlog-cat-toggle">
        <button type="button" class="backlog-cat-opt ${state.draft.category === "feature" ? "active" : ""}" data-draft-cat="feature">${ico("settings", 11)} ${txt("功能", "Feature")}</button>
        <button type="button" class="backlog-cat-opt ${state.draft.category === "app" ? "active" : ""}" data-draft-cat="app">${ico("smartphone", 11)} ${txt("应用", "App")}</button>
      </div>
    `;

    const filterTabsHtml = `
      <div class="backlog-filter-tabs">
        <button type="button" class="backlog-ftab ${state.filterCategory === "all" ? "active" : ""}" data-filter-cat="all">
          ${txt("全部", "All")} <span class="backlog-ftab-cnt">${s.total}</span>
        </button>
        <button type="button" class="backlog-ftab ${state.filterCategory === "feature" ? "active" : ""}" data-filter-cat="feature">
          ${ico("settings", 11)} ${txt("功能", "Feat")} <span class="backlog-ftab-cnt">${s.by_category.feature}</span>
        </button>
        <button type="button" class="backlog-ftab ${state.filterCategory === "app" ? "active" : ""}" data-filter-cat="app">
          ${ico("smartphone", 11)} ${txt("应用", "App")} <span class="backlog-ftab-cnt">${s.by_category.app}</span>
        </button>
      </div>
    `;

    root.innerHTML = `
      <div class="backlog-header">
        <div class="backlog-folder-bar" title="${esc(state.workspacePath || "")}\n${txt("存储位置：", "Stored at: ")}${esc(state.storageDisplay)}">
          <span class="backlog-folder-pill">${ico("folder", 12)} ${esc(state.workspaceName || txt("当前文件夹", "Workspace"))}</span>
          <span class="sidebar-count-pill">${badgeCount} ${txt("待办", "open")}</span>
          <span class="backlog-storage-pill">${esc(state.storageDisplay)}</span>
        </div>
      </div>

      <div class="backlog-toast-slot"></div>

      <form id="backlog-add-form" class="backlog-composer">
        <input
          id="backlog-add-title"
          type="text"
          class="backlog-input"
          value="${esc(state.draft.title)}"
          placeholder="${esc(addPlaceholder)}"
          autocomplete="off"
        />
        <div class="backlog-composer-row">
          ${categoryPickerHtml}
          <select id="backlog-add-priority" class="backlog-select" title="${txt("优先级", "Priority")}">
            <option value="high" ${state.draft.priority === "high" ? "selected" : ""}>${txt("高", "High")}</option>
            <option value="medium" ${state.draft.priority === "medium" ? "selected" : ""}>${txt("中", "Med")}</option>
            <option value="low" ${state.draft.priority === "low" ? "selected" : ""}>${txt("低", "Low")}</option>
          </select>
          <button type="button" id="backlog-btn-more" class="btn btn-xs ${state.composerExpanded ? "active" : ""}" title="${txt("展开备注、标签与关联文件", "Notes, tags & linked file")}" aria-label="${txt("更多字段", "More fields")}">${ico(state.composerExpanded ? "chevron-up" : "chevron-down", 12)}</button>
          <button type="submit" class="btn btn-xs btn-primary">${ico("plus", 12)} ${txt("添加", "Add")}</button>
        </div>
        <div id="backlog-composer-extra" class="backlog-composer-extra ${state.composerExpanded ? "" : "hidden"}">
          <textarea id="backlog-add-notes" class="backlog-textarea" rows="2" placeholder="${txt("补充备注或实现想法（⌘/Ctrl + Enter 提交）...", "Optional notes or implementation ideas...")}">${esc(state.draft.notes)}</textarea>
          <div class="backlog-edit-link-row">
            <input id="backlog-add-linked" type="text" class="backlog-input" value="${esc(state.draft.linked_file)}" placeholder="${txt("关联文件路径（可选）", "Linked file path (optional)")}" />
            ${curFile ? `<button type="button" id="backlog-attach-current" class="btn btn-xs" title="${esc(curFile)}">${ico("paperclip", 12)} ${txt("当前文件", "Current")}</button>` : ""}
          </div>
          <input id="backlog-add-tags" type="text" class="backlog-input" value="${esc(state.draft.tags)}" placeholder="${txt("标签，逗号分隔（如 cjs, 解析器）", "Tags, comma-separated")}" />
        </div>
      </form>

      <div class="backlog-filters">
        ${filterTabsHtml}
        <div class="backlog-filter-bar">
          <select id="backlog-status-filter" class="backlog-select">
            <option value="active" ${state.filterStatus === "active" ? "selected" : ""}>${txt("未完成", "Open")} (${s.active})</option>
            <option value="all" ${state.filterStatus === "all" ? "selected" : ""}>${txt("全部状态", "All")} (${s.total})</option>
            <option value="todo" ${state.filterStatus === "todo" ? "selected" : ""}>${txt("待定", "Todo")} (${s.todo})</option>
            <option value="in_progress" ${state.filterStatus === "in_progress" ? "selected" : ""}>${txt("进行中", "Doing")} (${s.in_progress})</option>
            <option value="done" ${state.filterStatus === "done" ? "selected" : ""}>${txt("已完成", "Done")} (${s.done})</option>
          </select>
          <div class="search-input-wrap backlog-search-wrap">
            <span class="search-input-ico">${ico("search", 12)}</span>
            <input id="backlog-search-input" type="text" class="backlog-search-input" value="${esc(state.searchQuery)}" placeholder="${txt("搜索事项...", "Filter items...")}" autocomplete="off" />
          </div>
        </div>
      </div>

      <div id="backlog-items-list" class="backlog-items-list">
        ${renderMainItemsListHtml()}
      </div>

      <div class="backlog-footer">
        <button type="button" id="backlog-btn-export" class="btn btn-xs" title="${txt("将当前文件夹的待定事项复制为 Markdown 清单", "Copy folder backlog as Markdown checklist")}">${ico("copy", 12)} ${txt("复制清单", "Copy MD")}</button>
        ${s.done > 0 ? `<button type="button" id="backlog-btn-clear-done" class="btn btn-xs" title="${txt("清理所有已完成事项", "Clear completed items")}">${ico("trash", 12)} ${txt("清已完成", "Clear Done")} (${s.done})</button>` : ""}
      </div>
    `;

    renderToastOnly();
    bindRightPanelEvents(root);
  }

  function renderLeftSplitSlot() {
    const slot = document.getElementById("backlog-left-slot");
    if (!slot) return;
    if (state.collapsed || state.layoutMode !== "split") {
      slot.innerHTML = "";
      return;
    }

    const featureItems = state.items.filter((it) => it.category === "feature");
    const activeCnt = state.summary.active_by_category.feature;
    const listHtml = featureItems.length
      ? featureItems.map((it) => renderItemCard(it, { compact: true, hideCategoryBadge: true })).join("")
      : `<div class="backlog-empty backlog-empty-compact">${txt("暂无待定功能，回车快速记录", "No pending features yet")}</div>`;

    slot.innerHTML = `
      <div class="backlog-left-box">
        <div class="sidebar-header-row" style="margin-bottom:${state.leftSlotOpen ? "6px" : "0"};">
          <button type="button" id="backlog-left-toggle" class="backlog-left-title-btn">
            <span>${state.leftSlotOpen ? "▾" : "▸"} ⚙️ ${txt("待定功能", "Features")}</span>
            <span class="sidebar-count-pill">${activeCnt}/${featureItems.length}</span>
          </button>
          <button type="button" class="btn-link-xs" data-dock="right" title="${txt("合并回单侧栏", "Merge into single sidebar")}">${txt("合并", "Merge")}</button>
        </div>
        ${
          state.leftSlotOpen
            ? `
          <form id="backlog-left-add-form" class="backlog-left-form">
            <input
              id="backlog-left-add-title"
              type="text"
              class="backlog-input"
              value="${esc(state.leftDraft.title)}"
              placeholder="${txt("+ 添加待定功能（回车）...", "+ Add feature (Enter)...")}"
              autocomplete="off"
            />
            <button type="submit" class="btn btn-xs btn-primary">+</button>
          </form>
          <div class="backlog-left-list">${listHtml}</div>
        `
            : ""
        }
      </div>
    `;

    bindLeftSlotEvents(slot);
  }

  function render() {
    applyLayoutToDom();
    if (!state.collapsed) {
      renderRightPanel();
      renderLeftSplitSlot();
    }
  }

  // ---------------------------------------------------------------------------
  // 事件绑定
  // ---------------------------------------------------------------------------
  function bindCardEvents(container) {
    if (!container) return;

    container.querySelectorAll(".backlog-file-chip[data-open-file]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const fp = btn.getAttribute("data-open-file");
        if (fp && window.VibeDocHost && window.VibeDocHost.openFile) {
          window.VibeDocHost.openFile(fp);
        }
      });
    });

    container.querySelectorAll(".backlog-card[data-item-id]").forEach((card) => {
      const itemId = card.getAttribute("data-item-id");
      const item = state.items.find((it) => it.id === itemId);
      if (!item) return;

      if (card.classList.contains("backlog-card-editing")) {
        const titleEl = card.querySelector(".backlog-edit-title");
        const catEl = card.querySelector(".backlog-edit-category");
        const prioEl = card.querySelector(".backlog-edit-priority");
        const statusEl = card.querySelector(".backlog-edit-status");
        const notesEl = card.querySelector(".backlog-edit-notes");
        const linkedEl = card.querySelector(".backlog-edit-linked");
        const tagsEl = card.querySelector(".backlog-edit-tags");
        const attachBtn = card.querySelector(".backlog-edit-attach-cur");
        const saveBtn = card.querySelector(".backlog-edit-save");
        const cancelBtn = card.querySelector(".backlog-edit-cancel");

        const syncEditDraft = () => {
          state.editDraft = {
            title: titleEl ? titleEl.value : item.title,
            category: catEl ? catEl.value : item.category,
            priority: prioEl ? prioEl.value : item.priority,
            status: statusEl ? statusEl.value : item.status,
            notes: notesEl ? notesEl.value : item.notes,
            linked_file: linkedEl ? linkedEl.value : item.linked_file,
            tags: tagsEl ? tagsEl.value : "",
          };
        };

        [titleEl, catEl, prioEl, statusEl, notesEl, linkedEl, tagsEl].forEach((el) => {
          if (el) el.addEventListener("input", syncEditDraft);
          if (el) el.addEventListener("change", syncEditDraft);
        });

        const submitEdit = async () => {
          syncEditDraft();
          const d = state.editDraft;
          if (!d || !d.title.trim()) {
            showToast(txt("标题不能为空", "Title cannot be empty"), "err");
            if (titleEl) titleEl.focus();
            return;
          }
          await patchItem(itemId, {
            title: d.title.trim(),
            category: d.category,
            priority: d.priority,
            status: d.status,
            notes: d.notes,
            linked_file: d.linked_file,
            tags: d.tags,
            _closeEdit: true,
          });
        };

        const cancelEdit = () => {
          state.editingId = null;
          state.editDraft = null;
          render();
        };

        if (attachBtn && linkedEl) {
          attachBtn.addEventListener("click", () => {
            linkedEl.value = getCurrentFile();
            syncEditDraft();
          });
        }
        if (saveBtn) saveBtn.addEventListener("click", submitEdit);
        if (cancelBtn) cancelBtn.addEventListener("click", cancelEdit);

        card.addEventListener("keydown", (e) => {
          if (e.isComposing) return;
          if (e.key === "Escape") {
            e.preventDefault();
            cancelEdit();
          } else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
            e.preventDefault();
            submitEdit();
          }
        });
        return;
      }

      const titleNode = card.querySelector('[data-action="dbl-edit"]');
      if (titleNode) {
        titleNode.addEventListener("dblclick", () => {
          state.editingId = item.id;
          state.editDraft = {
            title: item.title,
            category: item.category,
            priority: item.priority,
            status: item.status,
            notes: item.notes || "",
            linked_file: item.linked_file || "",
            tags: (item.tags || []).join(", "),
          };
          render();
        });
      }

      card.querySelectorAll("[data-action]").forEach((btn) => {
        const action = btn.getAttribute("data-action");
        if (action === "dbl-edit") return;
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          if (action === "cycle-status") {
            await patchItem(item.id, { status: nextStatus(item.status) }, true);
          } else if (action === "edit") {
            state.editingId = item.id;
            state.editDraft = {
              title: item.title,
              category: item.category,
              priority: item.priority,
              status: item.status,
              notes: item.notes || "",
              linked_file: item.linked_file || "",
              tags: (item.tags || []).join(", "),
            };
            render();
          } else if (action === "send-lab") {
            const brief = item.notes ? `${item.title} — ${item.notes}` : item.title;
            if (window.VibeDocHost && window.VibeDocHost.sendTaskToLab) {
              await window.VibeDocHost.sendTaskToLab(brief, item.linked_file || "");
              showToast(txt("已送入「🧪 协作 Lab」任务框", "Sent to Collab Lab"), "ok");
            }
          } else if (action === "copy-prompt") {
            const ok = await copyTextToClipboard(buildItemPrompt(item));
            showToast(ok ? txt("已复制 AI Prompt", "Copied AI Prompt") : txt("复制失败", "Copy failed"), ok ? "ok" : "err");
          } else if (action === "move-up") {
            await moveItem(item.id, "up");
          } else if (action === "move-down") {
            await moveItem(item.id, "down");
          } else if (action === "delete") {
            await removeItem(item.id);
          }
        });
      });
    });
  }

  function bindRightPanelEvents(root) {
    root.querySelectorAll(".backlog-dock-btn[data-dock]").forEach((btn) => {
      btn.addEventListener("click", () => setLayoutMode(btn.getAttribute("data-dock")));
    });

    const closeBtn = root.querySelector("#backlog-btn-close");
    if (closeBtn) closeBtn.addEventListener("click", () => toggleCollapsed(true));

    // 快速添加表单
    const form = root.querySelector("#backlog-add-form");
    const titleInput = root.querySelector("#backlog-add-title");
    const prioSelect = root.querySelector("#backlog-add-priority");
    const moreBtn = root.querySelector("#backlog-btn-more");
    const extraBox = root.querySelector("#backlog-composer-extra");
    const notesInput = root.querySelector("#backlog-add-notes");
    const linkedInput = root.querySelector("#backlog-add-linked");
    const attachCurBtn = root.querySelector("#backlog-attach-current");
    const tagsInput = root.querySelector("#backlog-add-tags");

    if (titleInput) {
      titleInput.addEventListener("input", () => {
        state.draft.title = titleInput.value;
      });
    }
    if (prioSelect) {
      prioSelect.addEventListener("change", () => {
        state.draft.priority = prioSelect.value;
      });
    }
    root.querySelectorAll(".backlog-cat-opt[data-draft-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.draft.category = btn.getAttribute("data-draft-cat");
        root.querySelectorAll(".backlog-cat-opt").forEach((b) =>
          b.classList.toggle("active", b.getAttribute("data-draft-cat") === state.draft.category)
        );
      });
    });
    if (moreBtn && extraBox) {
      moreBtn.addEventListener("click", () => {
        state.composerExpanded = !state.composerExpanded;
        extraBox.classList.toggle("hidden", !state.composerExpanded);
        moreBtn.classList.toggle("active", state.composerExpanded);
        moreBtn.textContent = state.composerExpanded ? "▴" : "▾";
      });
    }
    if (notesInput) {
      notesInput.addEventListener("input", () => {
        state.draft.notes = notesInput.value;
      });
      notesInput.addEventListener("keydown", (e) => {
        if (!e.isComposing && (e.metaKey || e.ctrlKey) && e.key === "Enter" && form) {
          e.preventDefault();
          form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event("submit", { cancelable: true }));
        }
      });
    }
    if (linkedInput) {
      linkedInput.addEventListener("input", () => {
        state.draft.linked_file = linkedInput.value;
      });
    }
    if (attachCurBtn && linkedInput) {
      attachCurBtn.addEventListener("click", () => {
        const cur = getCurrentFile();
        linkedInput.value = cur;
        state.draft.linked_file = cur;
      });
    }
    if (tagsInput) {
      tagsInput.addEventListener("input", () => {
        state.draft.tags = tagsInput.value;
      });
    }

    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const title = (titleInput ? titleInput.value : state.draft.title).trim();
        if (!title) {
          if (titleInput) titleInput.focus();
          return;
        }
        const cat = state.layoutMode === "split" ? "app" : state.draft.category;
        const ok = await createItem(
          {
            title,
            category: cat,
            priority: state.draft.priority,
            notes: state.draft.notes,
            linked_file: state.draft.linked_file,
            tags: state.draft.tags,
          },
          "main"
        );
        if (ok) {
          const nextInput = document.getElementById("backlog-add-title");
          if (nextInput) nextInput.focus();
        }
      });
    }

    // 筛选控件
    root.querySelectorAll(".backlog-ftab[data-filter-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filterCategory = btn.getAttribute("data-filter-cat");
        if (state.filterCategory === "feature" || state.filterCategory === "app") {
          state.draft.category = state.filterCategory;
        }
        renderRightPanel();
      });
    });

    const statusSel = root.querySelector("#backlog-status-filter");
    if (statusSel) {
      statusSel.addEventListener("change", () => {
        state.filterStatus = statusSel.value;
        const listEl = document.getElementById("backlog-items-list");
        if (listEl) {
          listEl.innerHTML = renderMainItemsListHtml();
          bindCardEvents(listEl);
        }
      });
    }

    const searchInput = root.querySelector("#backlog-search-input");
    if (searchInput) {
      searchInput.addEventListener("input", () => {
        state.searchQuery = searchInput.value || "";
        const listEl = document.getElementById("backlog-items-list");
        if (listEl) {
          listEl.innerHTML = renderMainItemsListHtml();
          bindCardEvents(listEl);
        }
      });
    }

    // 列表卡片事件
    bindCardEvents(root.querySelector("#backlog-items-list"));

    // 底部导出与清理
    const exportBtn = root.querySelector("#backlog-btn-export");
    if (exportBtn) exportBtn.addEventListener("click", copyExportMarkdown);
    const clearBtn = root.querySelector("#backlog-btn-clear-done");
    if (clearBtn) clearBtn.addEventListener("click", clearDone);
  }

  function bindLeftSlotEvents(slot) {
    const toggleBtn = slot.querySelector("#backlog-left-toggle");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        state.leftSlotOpen = !state.leftSlotOpen;
        localStorage.setItem(STORAGE_LEFT_OPEN, state.leftSlotOpen ? "1" : "0");
        renderLeftSplitSlot();
      });
    }

    slot.querySelectorAll("[data-dock]").forEach((btn) => {
      btn.addEventListener("click", () => setLayoutMode(btn.getAttribute("data-dock")));
    });

    const leftForm = slot.querySelector("#backlog-left-add-form");
    const leftInput = slot.querySelector("#backlog-left-add-title");
    if (leftInput) {
      leftInput.addEventListener("input", () => {
        state.leftDraft.title = leftInput.value;
      });
    }
    if (leftForm) {
      leftForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const title = (leftInput ? leftInput.value : state.leftDraft.title).trim();
        if (!title) {
          if (leftInput) leftInput.focus();
          return;
        }
        const ok = await createItem(
          {
            title,
            category: "feature",
            priority: state.leftDraft.priority || "medium",
          },
          "left"
        );
        if (ok) {
          const nextLeftInput = document.getElementById("backlog-left-add-title");
          if (nextLeftInput) nextLeftInput.focus();
        }
      });
    }

    bindCardEvents(slot.querySelector(".backlog-left-list"));
  }

  // ---------------------------------------------------------------------------
  // 拖拽调整侧边栏宽度
  // ---------------------------------------------------------------------------
  function initResizeHandle() {
    const handle = document.getElementById("backlog-resize-handle");
    if (!handle) return;

    let dragging = false;
    let startX = 0;
    let startWidth = state.width;

    const onMove = (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      // 停靠右侧时向左拖增宽；停靠左侧时向右拖增宽
      const nextWidth = state.layoutMode === "left" ? startWidth + dx : startWidth - dx;
      state.width = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(nextWidth)));
      document.documentElement.style.setProperty("--backlog-width", `${state.width}px`);
    };

    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove("dragging");
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      localStorage.setItem(STORAGE_WIDTH, String(state.width));
    };

    handle.addEventListener("mousedown", (e) => {
      e.preventDefault();
      dragging = true;
      startX = e.clientX;
      startWidth = state.width;
      handle.classList.add("dragging");
      document.body.style.userSelect = "none";
      document.body.style.cursor = "col-resize";
    });

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  function init() {
    if (state.bound) return;
    state.bound = true;

    if (!window.VibeLayout) {
      const topbarBtn = document.getElementById("btn-toggle-backlog");
      if (topbarBtn) {
        topbarBtn.addEventListener("click", () => toggleCollapsed());
      }
      initResizeHandle();
    }
    applyLayoutToDom();

    window.addEventListener("vibedoc:workspace-changed", () => {
      state.editingId = null;
      state.editDraft = null;
      loadBacklog();
    });

    window.addEventListener("vibedoc:lang-changed", () => {
      render();
    });

    window.addEventListener("vibedoc:document-loaded", () => {
      // 更新“📎 当前文件”按钮的 tooltip
      const attachBtn = document.getElementById("backlog-attach-current");
      if (attachBtn) attachBtn.title = getCurrentFile();
    });

    loadBacklog();
  }

  return {
    init,
    loadBacklog,
    setLayoutMode,
    toggleCollapsed,
    renderEmbedded: () => {
      applyLayoutToDom();
      render();
    },
    getState: () => ({
      layoutMode: "right",
      collapsed: window.VibeLayout ? !(window.VibeLayout.getState().rightOpen && window.VibeLayout.getState().rightTab === "backlog") : state.collapsed,
      workspaceName: state.workspaceName,
      summary: state.summary,
      items: state.items,
    }),
  };
})();
