/**
 * VibeDoc 多视角流程图规划与双向骨架工作台 (ui/flowchart-studio.js)
 *
 * 在「流程图」标签页内提供双模式：
 * 1. 规划蓝图 (blueprint)：
 *    - 同一工作区支持多套命名蓝图（系统架构 / 数据流 / 迭代路线 / 治理 / 自定义），持久化至 .vibedoc/flowcharts.json
 *    - 同一蓝图支持三种视角即时投影：泳道分层 (lanes) / 依赖拓扑 (flow) / 开发与治理 (status)
 *    - 画布轻编辑（增删泳道与模块、连线模式、上下文属性面板）与极简骨架文本 DSL 实时双向同步
 *    - 模块节点可绑定工作区真实文件与 @AI:* 区块/函数符号，实时显示锁定/编辑状态并一键跳转源码
 * 2. 当前文件流 (document)：
 *    - 完整保留原有单文件自动提取流程图与调用弧线视图
 */

window.VibeFlowchartStudio = (function () {
  const STORAGE_MODE = "vibedoc_flowchart_mode";
  const STORAGE_DSL_OPEN = "vibedoc_bp_dsl_open";

  const savedMode = localStorage.getItem(STORAGE_MODE);
  const savedDslPref = localStorage.getItem(STORAGE_DSL_OPEN);

  const state = {
    initialized: false,
    visible: false,
    mode: savedMode === "document" ? "document" : "blueprint", // "blueprint" | "document"
    projection: "lanes", // "lanes" | "flow" | "status"
    dslOpen: savedDslPref === null ? window.innerWidth >= 1120 : savedDslPref === "1",

    loading: false,
    saving: false,
    workspacePath: "",
    storageDisplay: ".vibedoc/flowcharts.json",
    plans: [],
    activePlanId: "",
    active: null, // { plan, dsl, bindings, topology, stats }
    warnings: [],

    dslDirty: false,
    dslSyncState: "synced", // "synced" | "editing" | "saving" | "warn"
    dslDebounceTimer: null,
    dslRequestSeq: 0,

    selected: null, // { kind: "node" | "lane" | "edge", id: string }
    connectMode: false,
    connectSourceId: null,
    connectKind: "flow", // "flow" | "data" | "async" | "contract"

    zoom: 1,
    fileSymbolsCache: new Map(),
    toastTimer: null,
  };

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function esc(str) {
    if (window.VibeRendererRegistry && window.VibeRendererRegistry.escapeHtml) {
      return window.VibeRendererRegistry.escapeHtml(str);
    }
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ico(name, size, cls) {
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13, className: cls || "" }) : "";
  }

  function clonePlan(plan) {
    return JSON.parse(JSON.stringify(plan));
  }

  function slugify(text, fallback) {
    const clean = String(text || "")
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "_")
      .replace(/^[_-]+|[_-]+$/g, "");
    if (clean) return clean.slice(0, 36);
    return `${fallback || "item"}_${Math.random().toString(36).slice(2, 6)}`;
  }

  function uniqueId(base, existingSet, fallback) {
    const seed = slugify(base, fallback);
    if (!existingSet.has(seed)) return seed;
    let i = 2;
    while (existingSet.has(`${seed}_${i}`)) i += 1;
    return `${seed}_${i}`;
  }

  function getWorkspaceFiles() {
    const meta = window.VibeDocHost && window.VibeDocHost.getWorkspaceMeta ? window.VibeDocHost.getWorkspaceMeta() : null;
    return meta && Array.isArray(meta.files) ? meta.files : [];
  }

  function getCurrentDocPath() {
    const host = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : null;
    return host && host.currentFile ? host.currentFile : "";
  }

  function showToast(msg) {
    const el = document.getElementById("bp-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("is-visible");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      el.classList.remove("is-visible");
    }, 2400);
  }

  const STATUS_META = {
    planned: { zh: "规划中", en: "Planned", color: "context" },
    active: { zh: "开发中", en: "Active", color: "edit" },
    done: { zh: "已完成", en: "Done", color: "accent" },
    locked: { zh: "已锁定", en: "Locked", color: "lock" },
  };

  const PERSPECTIVE_META = {
    architecture: { zh: "系统架构", en: "Architecture" },
    dataflow: { zh: "数据流", en: "Dataflow" },
    roadmap: { zh: "迭代路线", en: "Roadmap" },
    governance: { zh: "治理边界", en: "Governance" },
    custom: { zh: "自定义", en: "Custom" },
  };

  const EDGE_KIND_META = {
    flow: { zh: "依赖流 ->", en: "Depends ->", arrow: "->" },
    data: { zh: "数据流 ==>", en: "Data ==>", arrow: "==>" },
    async: { zh: "异步/引用 -->", en: "Ref/Async -->", arrow: "-->" },
    contract: { zh: "契约约束 -!>", en: "Contract -!>", arrow: "-!>" },
  };

  const LANE_COLORS = [
    { id: "accent", zh: "品牌紫", en: "Accent" },
    { id: "edit", zh: "翡翠绿", en: "Emerald" },
    { id: "lock", zh: "琥珀金", en: "Amber" },
    { id: "constraint", zh: "规则紫", en: "Violet" },
    { id: "context", zh: "清澈蓝", en: "Blue" },
    { id: "neutral", zh: "中性灰", en: "Slate" },
  ];

  // ---------------------------------------------------------------------------
  // API Helpers
  // ---------------------------------------------------------------------------
  async function apiGet(url) {
    const res = await fetch(url, { cache: "no-store" });
    return res.json();
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    return res.json();
  }

  function applyStorePayload(data, opts) {
    const options = opts || {};
    if (!data || !data.ok) return;
    state.workspacePath = data.workspace_path || "";
    state.storageDisplay = data.storage_display || ".vibedoc/flowcharts.json";
    state.plans = Array.isArray(data.plans) ? data.plans : [];
    state.activePlanId = data.active_plan_id || "";
    state.active = data.active || null;
    state.warnings = Array.isArray(data.warnings) ? data.warnings : [];

    if (options.syncProjectionFromPlan && state.active && state.active.plan) {
      const defView = state.active.plan.default_view;
      if (["lanes", "flow", "status"].includes(defView)) {
        state.projection = defView;
      }
    }

    // 校验选中项是否仍然有效
    if (state.selected && state.active && state.active.plan) {
      const p = state.active.plan;
      if (state.selected.kind === "node" && !p.nodes.some((n) => n.id === state.selected.id)) {
        state.selected = null;
      } else if (state.selected.kind === "lane" && !p.lanes.some((l) => l.id === state.selected.id)) {
        state.selected = null;
      } else if (state.selected.kind === "edge" && !p.edges.some((e) => e.id === state.selected.id)) {
        state.selected = null;
      }
    } else if (!state.active) {
      state.selected = null;
    }

    if (!options.preserveDslInput) {
      state.dslDirty = false;
      const dslArea = document.getElementById("bp-dsl-textarea");
      if (dslArea && state.active) {
        dslArea.value = state.active.dsl || "";
      }
    }
    state.dslSyncState = state.warnings.length > 0 ? "warn" : "synced";
    renderAll({ preserveDslInput: Boolean(options.preserveDslInput) });
  }

  async function loadBlueprints(planId, opts) {
    state.loading = true;
    try {
      const q = planId ? `?plan_id=${encodeURIComponent(planId)}` : "";
      const data = await apiGet(`/api/flowchart/blueprints${q}`);
      applyStorePayload(data, opts || { syncProjectionFromPlan: true });
    } catch (err) {
      console.error("[VibeFlowchartStudio] Failed to load blueprints:", err);
    } finally {
      state.loading = false;
    }
  }

  async function createBlueprint(template, customTitle) {
    closeNewMenu();
    state.saving = true;
    try {
      const lang = isEn() ? "en" : "zh";
      const data = await apiPost("/api/flowchart/blueprints/create", {
        template: template || "architecture",
        title: customTitle || "",
        lang,
      });
      if (data && data.ok) {
        state.selected = null;
        state.connectMode = false;
        state.connectSourceId = null;
        applyStorePayload(data, { syncProjectionFromPlan: true });
        showToast(txt("已创建规划蓝图", "Blueprint created"));
      } else {
        showToast((data && data.error) || txt("创建失败", "Failed to create"));
      }
    } catch (err) {
      console.error(err);
      showToast(txt("创建蓝图失败", "Failed to create blueprint"));
    } finally {
      state.saving = false;
    }
  }

  async function selectBlueprint(planId) {
    if (!planId || planId === state.activePlanId) return;
    clearTimeout(state.dslDebounceTimer);
    try {
      const data = await apiPost("/api/flowchart/blueprints/select", { plan_id: planId });
      if (data && data.ok) {
        state.selected = null;
        state.connectMode = false;
        state.connectSourceId = null;
        applyStorePayload(data, { syncProjectionFromPlan: true });
      }
    } catch (err) {
      console.error(err);
    }
  }

  async function deleteActiveBlueprint() {
    if (!state.active || !state.active.plan) return;
    const title = state.active.plan.title;
    const msg = txt(
      `确认删除规划蓝图「${title}」吗？此操作不影响工作区源码文件。`,
      `Delete blueprint "${title}"? Workspace source files will not be affected.`
    );
    const confirmed =
      window.VibeDialog && window.VibeDialog.confirm
        ? await window.VibeDialog.confirm({
            title: txt("删除规划蓝图", "Delete Blueprint"),
            message: msg,
            confirmLabel: txt("删除蓝图", "Delete"),
            tone: "danger",
          })
        : window.confirm(msg);
    if (!confirmed) return;
    try {
      const data = await apiPost("/api/flowchart/blueprints/delete", { plan_id: state.active.plan.id });
      if (data && data.ok) {
        state.selected = null;
        state.connectMode = false;
        state.connectSourceId = null;
        applyStorePayload(data, { syncProjectionFromPlan: true });
        showToast(txt("已删除蓝图", "Blueprint deleted"));
      }
    } catch (err) {
      console.error(err);
    }
  }

  async function savePlanObject(nextPlan, toastText) {
    if (!nextPlan) return;
    clearTimeout(state.dslDebounceTimer);
    state.saving = true;
    state.dslSyncState = "saving";
    updateDslSyncIndicator();
    try {
      const data = await apiPost("/api/flowchart/blueprints/save", {
        plan_id: nextPlan.id,
        plan: nextPlan,
      });
      if (data && data.ok) {
        applyStorePayload(data, { preserveDslInput: false });
        if (toastText) showToast(toastText);
      } else {
        showToast((data && data.error) || txt("保存失败", "Save failed"));
      }
    } catch (err) {
      console.error(err);
      showToast(txt("保存蓝图失败", "Failed to save blueprint"));
    } finally {
      state.saving = false;
    }
  }

  async function saveDslText(dslText, formatAfter) {
    if (!state.active || !state.active.plan) return;
    const seq = ++state.dslRequestSeq;
    state.dslSyncState = "saving";
    updateDslSyncIndicator();
    try {
      const data = await apiPost("/api/flowchart/blueprints/save", {
        plan_id: state.active.plan.id,
        dsl: dslText,
      });
      if (seq !== state.dslRequestSeq) return;
      if (data && data.ok) {
        applyStorePayload(data, { preserveDslInput: !formatAfter });
        if (formatAfter) {
          showToast(txt("已按规范格式化并同步", "Formatted & synced"));
        }
      }
    } catch (err) {
      console.error(err);
      state.dslSyncState = "warn";
      updateDslSyncIndicator();
    }
  }

  async function fetchFileSymbols(relPath) {
    if (!relPath) return null;
    if (state.fileSymbolsCache.has(relPath)) {
      return state.fileSymbolsCache.get(relPath);
    }
    try {
      const data = await apiGet(`/api/flowchart/file_symbols?path=${encodeURIComponent(relPath)}`);
      if (data && data.ok) {
        state.fileSymbolsCache.set(relPath, data);
        return data;
      }
    } catch (err) {
      console.error(err);
    }
    return null;
  }

  async function copyExportMarkdown() {
    if (!state.active || !state.active.plan) return;
    try {
      const lang = isEn() ? "en" : "zh";
      const data = await apiGet(
        `/api/flowchart/export?plan_id=${encodeURIComponent(state.active.plan.id)}&lang=${lang}`
      );
      if (data && data.ok && data.markdown) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(data.markdown);
          showToast(txt("已复制蓝图 Markdown（含骨架与绑定清单）", "Copied blueprint Markdown + DSL"));
        } else {
          showToast(txt("当前环境不支持剪贴板写入", "Clipboard unavailable"));
        }
      }
    } catch (err) {
      console.error(err);
    }
  }

  // ---------------------------------------------------------------------------
  // Mode Switching & Zoom
  // ---------------------------------------------------------------------------
  function setMode(nextMode) {
    const resolved = nextMode === "document" ? "document" : "blueprint";
    state.mode = resolved;
    localStorage.setItem(STORAGE_MODE, resolved);
    renderModeVisibility();
    if (resolved === "blueprint") {
      if (!state.active && !state.loading) {
        loadBlueprints(state.activePlanId || undefined, { syncProjectionFromPlan: true });
      } else {
        requestAnimationFrame(() => drawBlueprintEdges());
      }
    } else if (window.VibeDocHost && window.VibeDocHost.redrawDocumentFlowchart) {
      requestAnimationFrame(() => window.VibeDocHost.redrawDocumentFlowchart());
    }
  }

  function renderModeVisibility() {
    const isBp = state.mode === "blueprint";
    document.querySelectorAll("[data-flow-mode]").forEach((btn) => {
      const active = btn.getAttribute("data-flow-mode") === state.mode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const bpPicker = document.getElementById("bp-plan-picker-wrap");
    const docTitleWrap = document.getElementById("doc-flow-title-wrap");
    const bpControls = document.getElementById("bp-controls-bar");
    const docControls = document.getElementById("doc-flow-controls");
    const bpWorkspace = document.getElementById("flowchart-blueprint-stage");
    const docViewport = document.getElementById("flowchart-viewport");
    const descEl = document.getElementById("flowchart-stage-desc");

    if (bpPicker) bpPicker.style.display = isBp ? "inline-flex" : "none";
    if (docTitleWrap) docTitleWrap.style.display = isBp ? "none" : "inline-flex";
    if (bpControls) bpControls.classList.toggle("hidden", !isBp);
    if (docControls) docControls.classList.toggle("hidden", isBp);
    if (bpWorkspace) bpWorkspace.classList.toggle("hidden", !isBp);
    if (docViewport) docViewport.classList.toggle("hidden", isBp);

    if (descEl) {
      if (isBp) {
        const desc = state.active && state.active.plan && state.active.plan.description;
        descEl.textContent =
          desc ||
          txt(
            "多视角规划模块化框架：画布轻编辑与骨架文本实时双向同步，节点可直连真实源码与 @AI:* 区块",
            "Plan modular architecture across perspectives: canvas + outline DSL two-way sync, live-bound to source files & @AI:* blocks"
          );
      } else {
        descEl.textContent = window.VibeI18n
          ? window.VibeI18n.t("flowchart_stage_desc")
          : "自动提取章节、@AI:* 语义块与函数调用链路，点击节点即可定位或编辑";
      }
    }
  }

  function setBpZoom(next) {
    state.zoom = Math.max(0.6, Math.min(1.5, Math.round(next * 100) / 100));
    const inner = document.getElementById("bp-canvas-inner");
    const readout = document.getElementById("bp-zoom-readout");
    if (inner) inner.style.transform = `scale(${state.zoom})`;
    if (readout) readout.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function closeNewMenu() {
    const dd = document.getElementById("bp-new-dropdown");
    if (dd) dd.classList.add("hidden");
  }

  // ---------------------------------------------------------------------------
  // Plan Mutations (Canvas Direct Editing)
  // ---------------------------------------------------------------------------
  function addLane() {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    const used = new Set(p.lanes.map((l) => l.id));
    const num = p.lanes.length + 1;
    const laneTitle = txt(`新泳道 ${num}`, `Lane ${num}`);
    const lid = uniqueId(`lane_${num}`, used, "lane");
    const palette = ["accent", "edit", "lock", "constraint", "context", "neutral"];
    p.lanes.push({ id: lid, title: laneTitle, color: palette[p.lanes.length % palette.length] });
    state.selected = { kind: "lane", id: lid };
    savePlanObject(p, txt(`已添加泳道「${laneTitle}」`, `Added lane "${laneTitle}"`));
  }

  function addNode(targetLaneId, initialStatus) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    if (!p.lanes.length) {
      p.lanes.push({ id: "general", title: txt("核心模块", "Core Layer"), color: "accent" });
    }
    const laneId = targetLaneId && p.lanes.some((l) => l.id === targetLaneId) ? targetLaneId : p.lanes[0].id;
    const used = new Set(p.nodes.map((n) => n.id));
    const num = p.nodes.length + 1;
    const nid = uniqueId(`mod_${num}`, used, "mod");
    const nodeTitle = txt(`新模块 ${num}`, `Module ${num}`);
    p.nodes.push({
      id: nid,
      title: nodeTitle,
      lane_id: laneId,
      status: initialStatus || "planned",
      tag: "",
      summary: "",
      io: "",
      linked_file: "",
      linked_block: "",
    });
    state.selected = { kind: "node", id: nid };
    savePlanObject(p, txt(`已添加模块「${nodeTitle}」`, `Added module "${nodeTitle}"`));
  }

  function createEdgeBetween(srcId, dstId, kind, label) {
    if (!state.active || !state.active.plan || !srcId || !dstId || srcId === dstId) return;
    const p = clonePlan(state.active.plan);
    const resolvedKind = kind || state.connectKind || "flow";
    const dup = p.edges.find((e) => e.from === srcId && e.to === dstId && e.kind === resolvedKind);
    if (dup) {
      state.selected = { kind: "edge", id: dup.id };
      renderInspector();
      showToast(txt("该连线已存在，已为你选中", "Edge already exists"));
      return;
    }
    const used = new Set(p.edges.map((e) => e.id));
    const eid = uniqueId(`e_${srcId}_${dstId}`, used, "edge");
    p.edges.push({
      id: eid,
      from: srcId,
      to: dstId,
      kind: resolvedKind,
      label: String(label || "").trim(),
    });
    state.selected = { kind: "edge", id: eid };
    savePlanObject(p, txt(`已连接 ${srcId} → ${dstId}`, `Linked ${srcId} → ${dstId}`));
  }

  function moveNodeInLane(nodeId, delta) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    const target = p.nodes.find((n) => n.id === nodeId);
    if (!target) return;
    const sameLaneIndices = [];
    p.nodes.forEach((n, idx) => {
      if (n.lane_id === target.lane_id) sameLaneIndices.push(idx);
    });
    const pos = sameLaneIndices.indexOf(p.nodes.indexOf(target));
    const nextPos = pos + delta;
    if (pos < 0 || nextPos < 0 || nextPos >= sameLaneIndices.length) return;
    const idxA = sameLaneIndices[pos];
    const idxB = sameLaneIndices[nextPos];
    const tmp = p.nodes[idxA];
    p.nodes[idxA] = p.nodes[idxB];
    p.nodes[idxB] = tmp;
    savePlanObject(p);
  }

  function moveLane(laneId, delta) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    const idx = p.lanes.findIndex((l) => l.id === laneId);
    const nextIdx = idx + delta;
    if (idx < 0 || nextIdx < 0 || nextIdx >= p.lanes.length) return;
    const tmp = p.lanes[idx];
    p.lanes[idx] = p.lanes[nextIdx];
    p.lanes[nextIdx] = tmp;
    savePlanObject(p);
  }

  function deleteSelectedNode(nodeId) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    p.nodes = p.nodes.filter((n) => n.id !== nodeId);
    p.edges = p.edges.filter((e) => e.from !== nodeId && e.to !== nodeId);
    state.selected = null;
    if (state.connectSourceId === nodeId) state.connectSourceId = null;
    savePlanObject(p, txt("已删除模块", "Module removed"));
  }

  function deleteSelectedLane(laneId) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    if (p.lanes.length <= 1) {
      showToast(txt("至少需要保留一个泳道", "At least one lane is required"));
      return;
    }
    const remaining = p.lanes.filter((l) => l.id !== laneId);
    const fallbackLaneId = remaining[0].id;
    p.lanes = remaining;
    p.nodes.forEach((n) => {
      if (n.lane_id === laneId) n.lane_id = fallbackLaneId;
    });
    state.selected = null;
    savePlanObject(p, txt("已删除泳道（原模块已移入首列）", "Lane removed; nodes moved to first lane"));
  }

  function deleteEdgeById(edgeId) {
    if (!state.active || !state.active.plan) return;
    const p = clonePlan(state.active.plan);
    p.edges = p.edges.filter((e) => e.id !== edgeId);
    if (state.selected && state.selected.kind === "edge" && state.selected.id === edgeId) {
      state.selected = null;
    }
    savePlanObject(p, txt("已移除连线", "Edge removed"));
  }

  async function jumpToBoundSource(relFile, segId) {
    if (!relFile || !window.VibeDocHost) return;
    try {
      await window.VibeDocHost.openFile(relFile);
      if (segId && window.VibeDocHost.jumpToSegment) {
        window.VibeDocHost.jumpToSegment(segId);
      } else {
        const blocksTab = document.querySelector('.mode-tab[data-mode="blocks"]');
        if (blocksTab) blocksTab.click();
      }
    } catch (err) {
      console.error(err);
    }
  }

  // ---------------------------------------------------------------------------
  // Render Pipeline
  // ---------------------------------------------------------------------------
  function renderAll(opts) {
    renderModeVisibility();
    renderToolbarState();
    renderDslPane(opts);
    renderCanvas();
    renderInspector();
    if (window.VibeIcons) {
      const stage = document.getElementById("view-flowchart");
      if (stage) window.VibeIcons.hydrate(stage);
    }
  }

  function renderToolbarState() {
    const selectEl = document.getElementById("bp-plan-select");
    const statsPill = document.getElementById("bp-stats-pill");
    const hasActive = Boolean(state.active && state.active.plan);

    if (selectEl) {
      if (state.plans.length === 0) {
        selectEl.innerHTML = `<option value="">${esc(txt("暂无蓝图 — 点击新建", "No blueprints yet"))}</option>`;
        selectEl.disabled = true;
      } else {
        selectEl.disabled = false;
        selectEl.innerHTML = state.plans
          .map((p) => {
            const pMeta = PERSPECTIVE_META[p.perspective] || PERSPECTIVE_META.custom;
            const pLabel = txt(pMeta.zh, pMeta.en);
            const sel = p.id === state.activePlanId ? " selected" : "";
            return `<option value="${esc(p.id)}"${sel}>${esc(p.title)} · ${esc(pLabel)}</option>`;
          })
          .join("");
      }
    }

    if (statsPill) {
      if (hasActive && state.active.stats) {
        const s = state.active.stats;
        statsPill.textContent = isEn()
          ? `${s.lane_count} lanes · ${s.node_count} modules · ${s.edge_count} links · ${s.bound_count} bound`
          : `${s.lane_count} 泳道 · ${s.node_count} 模块 · ${s.edge_count} 连线 · ${s.bound_count} 已绑定`;
        statsPill.style.display = "inline-flex";
      } else {
        statsPill.style.display = "none";
      }
    }

    document.querySelectorAll("[data-bp-projection]").forEach((btn) => {
      const active = btn.getAttribute("data-bp-projection") === state.projection;
      btn.classList.toggle("active", active);
      btn.disabled = !hasActive;
    });

    const dslToggle = document.getElementById("btn-bp-toggle-dsl");
    if (dslToggle) {
      dslToggle.classList.toggle("active", state.dslOpen && hasActive);
      dslToggle.disabled = !hasActive;
    }

    const connectBtn = document.getElementById("btn-bp-connect-mode");
    if (connectBtn) {
      connectBtn.classList.toggle("active", state.connectMode);
      connectBtn.disabled = !hasActive;
    }

    ["btn-bp-add-lane", "btn-bp-add-node", "btn-bp-export", "btn-bp-refresh", "btn-bp-delete-plan"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.disabled = !hasActive;
    });

    // Update bilingual labels inside toolbar controls
    const modeBp = document.querySelector('[data-flow-mode="blueprint"] .flow-mode-label');
    const modeDoc = document.querySelector('[data-flow-mode="document"] .flow-mode-label');
    if (modeBp) modeBp.textContent = txt("规划蓝图", "Blueprint");
    if (modeDoc) modeDoc.textContent = txt("当前文件流", "File Flow");

    const projLanes = document.querySelector('[data-bp-projection="lanes"]');
    const projFlow = document.querySelector('[data-bp-projection="flow"]');
    const projStatus = document.querySelector('[data-bp-projection="status"]');
    if (projLanes) projLanes.textContent = txt("泳道分层", "Lanes");
    if (projFlow) projFlow.textContent = txt("依赖拓扑", "Topology");
    if (projStatus) projStatus.textContent = txt("开发治理", "Status");

    const setLabel = (id, zh, en) => {
      const el = document.getElementById(id);
      if (el) el.textContent = txt(zh, en);
    };
    setLabel("lbl-bp-new", "新建", "New");
    setLabel("lbl-bp-dsl", "骨架文本", "Outline DSL");
    setLabel("lbl-bp-add-lane", "泳道", "Lane");
    setLabel("lbl-bp-add-node", "模块", "Module");
    setLabel("lbl-bp-connect", "连线", "Link");
    setLabel("lbl-bp-export", "复制规格", "Copy MD");

    renderNewMenuItems();
  }

  function renderNewMenuItems() {
    const dd = document.getElementById("bp-new-dropdown");
    if (!dd) return;
    dd.innerHTML = `
      <button type="button" class="bp-dropdown-item" data-create-tpl="workspace">
        <span class="bp-dropdown-item-ico">${ico("sparkles", 14)}</span>
        <span class="bp-dropdown-item-text">
          <span class="bp-dropdown-item-title">${esc(txt("从当前项目自动导入", "Seed from Workspace"))}</span>
          <span class="bp-dropdown-item-desc">${esc(txt("自动提取模块目录、@AI 状态与跨文件依赖并绑定源码", "Extract real modules, @AI tags, and imports with live bindings"))}</span>
        </span>
      </button>
      <div class="bp-dropdown-sep"></div>
      <button type="button" class="bp-dropdown-item" data-create-tpl="architecture">
        <span class="bp-dropdown-item-ico">${ico("layers", 14)}</span>
        <span class="bp-dropdown-item-text">
          <span class="bp-dropdown-item-title">${esc(txt("系统分层架构模板", "Layered Architecture"))}</span>
          <span class="bp-dropdown-item-desc">${esc(txt("入口层 → 核心逻辑层 → 存储与适配层", "Entry UI → Core Engine → Storage Adapters"))}</span>
        </span>
      </button>
      <button type="button" class="bp-dropdown-item" data-create-tpl="dataflow">
        <span class="bp-dropdown-item-ico">${ico("git-branch", 14)}</span>
        <span class="bp-dropdown-item-text">
          <span class="bp-dropdown-item-title">${esc(txt("数据处理管线模板", "Data Pipeline"))}</span>
          <span class="bp-dropdown-item-desc">${esc(txt("数据接入 → 清洗转换 → 确定性质量门禁", "Ingestion → Transform → Quality Gate"))}</span>
        </span>
      </button>
      <button type="button" class="bp-dropdown-item" data-create-tpl="roadmap">
        <span class="bp-dropdown-item-ico">${ico("target", 14)}</span>
        <span class="bp-dropdown-item-text">
          <span class="bp-dropdown-item-title">${esc(txt("模块化迭代路线模板", "Iteration Roadmap"))}</span>
          <span class="bp-dropdown-item-desc">${esc(txt("冻结契约 → 并行开发模块 → 验收测试", "Freeze Contract → Build Modules → Verify"))}</span>
        </span>
      </button>
      <button type="button" class="bp-dropdown-item" data-create-tpl="blank">
        <span class="bp-dropdown-item-ico">${ico("plus", 14)}</span>
        <span class="bp-dropdown-item-text">
          <span class="bp-dropdown-item-title">${esc(txt("空白规划蓝图", "Blank Blueprint"))}</span>
          <span class="bp-dropdown-item-desc">${esc(txt("从单个泳道与起步模块开始自由构建", "Start clean with one lane and starter node"))}</span>
        </span>
      </button>
    `;
    dd.querySelectorAll("[data-create-tpl]").forEach((btn) => {
      btn.addEventListener("click", () => {
        createBlueprint(btn.getAttribute("data-create-tpl"));
      });
    });
  }

  function updateDslSyncIndicator() {
    const pill = document.getElementById("bp-dsl-sync-pill");
    if (!pill) return;
    pill.classList.remove("is-dirty", "is-warn");
    if (state.dslSyncState === "saving") {
      pill.textContent = txt("同步中…", "Syncing…");
      pill.classList.add("is-dirty");
    } else if (state.dslSyncState === "editing") {
      pill.textContent = txt("编辑中", "Editing");
      pill.classList.add("is-dirty");
    } else if (state.warnings.length > 0) {
      pill.textContent = txt(`${state.warnings.length} 条提示`, `${state.warnings.length} warning(s)`);
      pill.classList.add("is-warn");
    } else {
      pill.textContent = txt("已双向同步", "Synced");
    }
  }

  function renderDslPane(opts) {
    const pane = document.getElementById("bp-dsl-pane");
    const textarea = document.getElementById("bp-dsl-textarea");
    const warnBox = document.getElementById("bp-dsl-warnings");
    const titleEl = document.getElementById("bp-dsl-pane-title");
    const fmtBtn = document.getElementById("btn-bp-dsl-format");
    const cheatEl = document.getElementById("bp-dsl-cheatsheet");
    const hasActive = Boolean(state.active && state.active.plan);

    if (pane) pane.classList.toggle("hidden", !hasActive || !state.dslOpen);
    if (titleEl) titleEl.textContent = txt("骨架大纲（双向同步）", "Outline DSL (2-Way Sync)");
    if (fmtBtn) fmtBtn.textContent = txt("格式化", "Format");
    if (cheatEl) {
      cheatEl.innerHTML = isEn()
        ? `<code>## Lane</code> · <code>- id | Title | status:active | file:a.py | block:fn</code> · <code>a -&gt; b : label</code> (<code>==&gt;</code> data, <code>--&gt;</code> async, <code>-!&gt;</code> contract)`
        : `<code>## 泳道</code> · <code>- id | 标题 | status:active | file:a.py | block:fn</code> · <code>a -&gt; b : 说明</code>（<code>==&gt;</code> 数据 <code>--&gt;</code> 引用 <code>-!&gt;</code> 契约）`;
    }

    if (textarea && hasActive && !(opts && opts.preserveDslInput)) {
      textarea.value = state.active.dsl || "";
    }

    updateDslSyncIndicator();

    if (warnBox) {
      if (state.warnings.length > 0) {
        warnBox.classList.remove("hidden");
        warnBox.innerHTML = state.warnings
          .map(
            (w) =>
              `<div class="bp-dsl-warn-row"><span class="bp-dsl-warn-line">L${w.line}</span><span>${esc(w.message)}</span></div>`
          )
          .join("");
      } else {
        warnBox.classList.add("hidden");
        warnBox.innerHTML = "";
      }
    }
  }

  // ---------------------------------------------------------------------------
  // Visual Board Rendering (Lanes / Topology / Status Projections)
  // ---------------------------------------------------------------------------
  function renderConnectBanner() {
    const banner = document.getElementById("bp-connect-banner");
    if (!banner) return;
    if (!state.connectMode || !state.active) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    const plan = state.active.plan;
    const srcNode = state.connectSourceId ? plan.nodes.find((n) => n.id === state.connectSourceId) : null;
    const promptText = srcNode
      ? txt(
          `已选起点「${srcNode.title}」(#${srcNode.id}) → 点击目标模块卡片建立连线`,
          `Source "${srcNode.title}" (#${srcNode.id}) selected → click target module to link`
        )
      : txt(
          "连线模式：先点击起点模块，再点击目标模块建立依赖连线（Esc 退出）",
          "Link mode: click a source module, then click a target module (Esc to exit)"
        );

    const kindBtns = Object.keys(EDGE_KIND_META)
      .map((k) => {
        const meta = EDGE_KIND_META[k];
        const act = state.connectKind === k ? " active" : "";
        return `<button type="button" class="bp-choice-pill${act}" data-connect-kind="${k}">${esc(txt(meta.zh, meta.en))}</button>`;
      })
      .join("");

    banner.innerHTML = `
      <div class="bp-connect-banner-left">
        ${ico("link", 13)}
        <span>${esc(promptText)}</span>
      </div>
      <div class="bp-connect-kind-group">
        ${kindBtns}
        <button type="button" class="bp-toolbar-btn" id="btn-bp-exit-connect">${esc(txt("退出连线", "Done"))}</button>
      </div>
    `;
    banner.querySelectorAll("[data-connect-kind]").forEach((b) => {
      b.addEventListener("click", () => {
        state.connectKind = b.getAttribute("data-connect-kind") || "flow";
        renderConnectBanner();
      });
    });
    const exitBtn = banner.querySelector("#btn-bp-exit-connect");
    if (exitBtn) {
      exitBtn.addEventListener("click", () => {
        state.connectMode = false;
        state.connectSourceId = null;
        renderAll({ preserveDslInput: state.dslDirty });
      });
    }
  }

  function renderCycleBanner() {
    const banner = document.getElementById("bp-cycle-banner");
    if (!banner) return;
    const topo = state.active && state.active.topology;
    if (state.projection === "flow" && topo && topo.has_cycle && topo.cycle_nodes.length > 0) {
      banner.classList.remove("hidden");
      banner.innerHTML = `${ico("alert-triangle", 13)} <span>${esc(
        txt(
          `检测到循环依赖节点：${topo.cycle_nodes.join("、")}（已在拓扑视图中保留并标示）`,
          `Circular dependency detected involving: ${topo.cycle_nodes.join(", ")}`
        )
      )}</span>`;
    } else {
      banner.classList.add("hidden");
      banner.innerHTML = "";
    }
  }

  function buildBindingChipHtml(node, binding) {
    if (!binding || binding.state === "unbound") return "";
    const file = binding.file || node.linked_file || "";
    const shortName = file.split("/").pop() || file;

    if (binding.state === "uncreated") {
      return `
        <div class="bp-binding-strip is-uncreated" title="${esc(txt("规划文件尚未创建：", "Planned file not yet created: ") + file)}">
          <span class="bp-binding-path">${ico("file-plus", 11)} ${esc(file)}</span>
          <span class="bp-binding-meta">${esc(txt("待创建", "Planned"))}</span>
        </div>
      `;
    }

    if (binding.state === "block_missing") {
      return `
        <div class="bp-binding-strip is-missing is-clickable" data-jump-file="${esc(file)}" data-jump-seg="" title="${esc(txt("文件存在但未找到绑定区块，点击打开文件", "File exists but bound block not found. Click to open file."))}">
          <span class="bp-binding-path">${ico("alert-triangle", 11)} ${esc(shortName)} · ${esc(binding.requested_block || node.linked_block)}</span>
          <span class="bp-binding-meta">${esc(txt("区块缺失", "Missing"))}</span>
        </div>
      `;
    }

    if (binding.state === "bound_block" && binding.matched_block) {
      const mb = binding.matched_block;
      const blkTag = (mb.tag || "").toUpperCase();
      const blkLabel = mb.symbol || mb.title || node.linked_block;
      const lineRange = `L${mb.start_line}${mb.end_line && mb.end_line > mb.start_line ? "-" + mb.end_line : ""}`;
      const tagClass =
        blkTag === "LOCK"
          ? "bp-mini-lock"
          : blkTag === "EDIT"
          ? "bp-mini-edit"
          : blkTag === "CONSTRAINT"
          ? "bp-mini-constraint"
          : "";
      return `
        <div class="bp-binding-strip is-clickable" data-jump-file="${esc(file)}" data-jump-seg="${esc(mb.seg_id || "")}" title="${esc(file + " · " + blkLabel + " (" + lineRange + ") — " + txt("点击直达源码区块", "Click to jump to block"))}">
          <span class="bp-binding-path">${ico("file-code", 11)} ${esc(shortName)} · ${esc(blkLabel)}</span>
          <span class="bp-binding-meta">
            ${blkTag ? `<span class="bp-mini-counter ${tagClass}">${esc(blkTag)}</span>` : ""}
            <span>${esc(lineRange)}</span>
          </span>
        </div>
      `;
    }

    // bound_file
    const tc = binding.tag_counts || {};
    const counters = [];
    if (tc.LOCK) counters.push(`<span class="bp-mini-counter bp-mini-lock">L${tc.LOCK}</span>`);
    if (tc.EDIT) counters.push(`<span class="bp-mini-counter bp-mini-edit">E${tc.EDIT}</span>`);
    if (tc.CONSTRAINT) counters.push(`<span class="bp-mini-counter bp-mini-constraint">C${tc.CONSTRAINT}</span>`);
    const fallbackLines = !counters.length && binding.line_count ? `<span>${binding.line_count}L</span>` : "";

    return `
      <div class="bp-binding-strip is-clickable" data-jump-file="${esc(file)}" data-jump-seg="" title="${esc(file + " — " + txt("点击打开文件", "Click to open file"))}">
        <span class="bp-binding-path">${ico("file-code", 11)} ${esc(file)}</span>
        <span class="bp-binding-meta">${counters.join("")}${fallbackLines}</span>
      </div>
    `;
  }

  function renderNodeCardHtml(node, plan, bindings, topology, showLaneBadge) {
    const binding = (bindings && bindings[node.id]) || { state: "unbound" };
    const statusInfo = STATUS_META[node.status] || STATUS_META.planned;
    const isSel = state.selected && state.selected.kind === "node" && state.selected.id === node.id;
    const isSrc = state.connectMode && state.connectSourceId === node.id;
    const isCycle = state.projection === "flow" && topology && Array.isArray(topology.cycle_nodes) && topology.cycle_nodes.includes(node.id);
    const railCls = node.tag ? `bp-rail-tag-${node.tag}` : `bp-rail-${node.status}`;

    const tagChip = node.tag
      ? `<span class="bp-tag-chip ai-badge-${node.tag.toLowerCase()}">${esc(node.tag)}</span>`
      : "";

    let laneRefHtml = "";
    if (showLaneBadge) {
      const lane = plan.lanes.find((l) => l.id === node.lane_id);
      if (lane) {
        laneRefHtml = `<div class="bp-node-lane-ref">${ico("layers", 10)} <span>${esc(lane.title)}</span></div>`;
      }
    }

    return `
      <div class="bp-node-card ${railCls}${isSel ? " is-selected" : ""}${isSrc ? " is-connect-source" : ""}${isCycle ? " is-cycle" : ""}"
           data-bp-node-id="${esc(node.id)}" tabindex="0">
        <div class="bp-node-top">
          <div class="bp-node-badges">
            <span class="bp-status-pill bp-status-${esc(node.status)}">
              <span class="bp-status-dot"></span>
              ${esc(txt(statusInfo.zh, statusInfo.en))}
            </span>
            ${tagChip}
          </div>
          <div style="display:inline-flex;align-items:center;gap:3px;min-width:0;">
            <span class="bp-node-id" title="#${esc(node.id)}">#${esc(node.id)}</span>
            <button type="button" class="bp-node-quick-link" data-quick-link-from="${esc(node.id)}" title="${esc(txt("从此模块发起连线", "Start link from this module"))}">
              ${ico("link", 11)}
            </button>
          </div>
        </div>
        <div class="bp-node-title">${esc(node.title)}</div>
        ${node.summary ? `<div class="bp-node-summary">${esc(node.summary)}</div>` : ""}
        ${node.io ? `<div class="bp-node-io" title="${esc(node.io)}">I/O: ${esc(node.io)}</div>` : ""}
        ${laneRefHtml}
        ${buildBindingChipHtml(node, binding)}
      </div>
    `;
  }

  function renderStarterHtml() {
    return `
      <div class="bp-starter">
        <div class="bp-starter-head">
          <h3>${ico("flowchart", 17)} ${esc(txt("多视角模块化规划蓝图", "Multi-Perspective Modular Blueprints"))}</h3>
          <p>${esc(
            txt(
              "先画架构与模块边界，再落地开发；或一键把现有项目导入成可编辑蓝图。支持画布轻编辑与骨架文本双向同步，每个模块都可直接绑定项目文件和 @AI:* 区块。",
              "Sketch architecture and module boundaries before coding, or seed a live blueprint directly from this workspace. Canvas actions and Outline DSL stay in two-way sync, with live links to source files and @AI:* blocks."
            )
          )}</p>
        </div>
        <div class="bp-starter-grid">
          <button type="button" class="bp-starter-card is-featured" data-starter-tpl="workspace">
            <span class="bp-starter-card-title">${ico("sparkles", 15)} ${esc(txt("从当前项目导入初始蓝图", "Seed from Current Workspace"))}</span>
            <span class="bp-starter-card-desc">${esc(txt("自动扫描工作区模块、@AI:LOCK/EDIT 状态与跨文件 import 关系，生成已绑定源码的可编辑蓝图。", "Scan workspace modules, @AI tags, and cross-file imports into an editable live-bound blueprint."))}</span>
          </button>
          <button type="button" class="bp-starter-card" data-starter-tpl="architecture">
            <span class="bp-starter-card-title">${ico("layers", 15)} ${esc(txt("系统分层架构模板", "Layered System Architecture"))}</span>
            <span class="bp-starter-card-desc">${esc(txt("按「交互入口层 / 核心逻辑层 / 存储与适配层」规划模块职责与契约边界。", "Organize modules across Entry UI, Core Engine, and Storage Adapters."))}</span>
          </button>
          <button type="button" class="bp-starter-card" data-starter-tpl="dataflow">
            <span class="bp-starter-card-title">${ico("git-branch", 15)} ${esc(txt("数据处理管线模板", "Data Processing Pipeline"))}</span>
            <span class="bp-starter-card-desc">${esc(txt("按「数据接入 → 过滤转换 → 确定性质量门禁」规划数据流与验证节点。", "Model ingestion, transformation, and deterministic QC gates end-to-end."))}</span>
          </button>
          <button type="button" class="bp-starter-card" data-starter-tpl="roadmap">
            <span class="bp-starter-card-title">${ico("target", 15)} ${esc(txt("模块化迭代路线模板", "Modular Iteration Roadmap"))}</span>
            <span class="bp-starter-card-desc">${esc(txt("按阶段拆分冻结契约、并行开发模块与回归门禁，直观跟踪开发进度。", "Break work into frozen contracts, parallel modules, and acceptance checks."))}</span>
          </button>
        </div>
        <div class="bp-starter-footer">
          <button type="button" class="bp-toolbar-btn" data-starter-tpl="blank">${ico("plus", 12)} ${esc(txt("创建空白蓝图", "Create Blank Blueprint"))}</button>
          <button type="button" class="bp-toolbar-btn" id="btn-starter-switch-doc">${ico("file-code", 12)} ${esc(txt("查看当前文件执行流", "Switch to Current File Flow"))}</button>
        </div>
      </div>
    `;
  }

  function renderCanvas() {
    const inner = document.getElementById("bp-canvas-inner");
    const viewport = document.getElementById("bp-canvas-viewport");
    if (!inner) return;

    renderConnectBanner();
    renderCycleBanner();
    if (viewport) viewport.classList.toggle("is-connecting", state.connectMode);

    if (!state.active || !state.active.plan) {
      inner.innerHTML = renderStarterHtml();
      inner.querySelectorAll("[data-starter-tpl]").forEach((btn) => {
        btn.addEventListener("click", () => createBlueprint(btn.getAttribute("data-starter-tpl")));
      });
      const sw = inner.querySelector("#btn-starter-switch-doc");
      if (sw) sw.addEventListener("click", () => setMode("document"));
      return;
    }

    const plan = state.active.plan;
    const bindings = state.active.bindings || {};
    const topology = state.active.topology || { tiers: [], cycle_nodes: [] };
    const nodeById = new Map(plan.nodes.map((n) => [n.id, n]));

    let columns = [];
    if (state.projection === "lanes") {
      columns = plan.lanes.map((lane) => ({
        key: lane.id,
        kind: "lane",
        title: lane.title,
        color: lane.color || "accent",
        nodes: plan.nodes.filter((n) => n.lane_id === lane.id),
        addLaneId: lane.id,
        addStatus: "planned",
      }));
    } else if (state.projection === "flow") {
      const tiers = Array.isArray(topology.tiers) ? topology.tiers : [];
      if (tiers.length === 0) {
        columns = [{
          key: "tier_0",
          kind: "tier",
          title: txt("第 0 层 · 入口模块", "Tier 0 · Entry"),
          color: "accent",
          nodes: [],
          addLaneId: plan.lanes[0] ? plan.lanes[0].id : "",
          addStatus: "planned",
        }];
      } else {
        const tierPalette = ["accent", "edit", "context", "constraint", "lock", "neutral"];
        columns = tiers.map((t, idx) => ({
          key: `tier_${t.tier}`,
          kind: "tier",
          title:
            idx === 0
              ? txt(`L${t.tier} · 上游入口`, `L${t.tier} · Entry / Roots`)
              : idx === tiers.length - 1
              ? txt(`L${t.tier} · 下游终端`, `L${t.tier} · Downstream`)
              : txt(`L${t.tier} · 第 ${t.tier} 层依赖`, `L${t.tier} · Tier ${t.tier}`),
          color: tierPalette[idx % tierPalette.length],
          nodes: (t.node_ids || []).map((id) => nodeById.get(id)).filter(Boolean),
          addLaneId: plan.lanes[0] ? plan.lanes[0].id : "",
          addStatus: "planned",
        }));
      }
    } else {
      // status projection
      columns = ["planned", "active", "done", "locked"].map((st) => ({
        key: `status_${st}`,
        kind: "status",
        title: txt(STATUS_META[st].zh, STATUS_META[st].en),
        color: STATUS_META[st].color,
        nodes: plan.nodes.filter((n) => n.status === st),
        addLaneId: plan.lanes[0] ? plan.lanes[0].id : "",
        addStatus: st,
      }));
    }

    const showLaneBadge = state.projection !== "lanes";

    const colsHtml = columns
      .map((col) => {
        const isColSel = col.kind === "lane" && state.selected && state.selected.kind === "lane" && state.selected.id === col.key;
        const bodyHtml = col.nodes.length
          ? col.nodes.map((n) => renderNodeCardHtml(n, plan, bindings, topology, showLaneBadge)).join("")
          : `<div class="bp-col-empty">${esc(txt("暂无模块，点击右上角 + 添加", "Empty — click + above to add"))}</div>`;

        return `
          <section class="bp-column bp-col-accent-${esc(col.color)}${isColSel ? " is-selected" : ""}" data-bp-col-kind="${esc(col.kind)}" data-bp-col-key="${esc(col.key)}">
            <header class="bp-col-head" data-bp-col-head="${esc(col.key)}" data-bp-col-kind="${esc(col.kind)}" title="${esc(col.kind === "lane" ? txt("点击编辑此泳道", "Click to edit lane") : col.title)}">
              <div class="bp-col-title-group">
                <span class="bp-col-title">${esc(col.title)}</span>
                <span class="bp-col-count">${col.nodes.length}</span>
              </div>
              <button type="button" class="bp-col-add-btn" data-col-add-lane="${esc(col.addLaneId)}" data-col-add-status="${esc(col.addStatus)}" title="${esc(txt("添加模块到此列", "Add module here"))}">
                ${ico("plus", 13)}
              </button>
            </header>
            <div class="bp-col-body">${bodyHtml}</div>
          </section>
        `;
      })
      .join("");

    inner.innerHTML = `<div class="bp-board" id="bp-board">${colsHtml}</div>`;
    inner.style.transform = `scale(${state.zoom})`;

    bindBoardInteractions(inner);
    requestAnimationFrame(() => drawBlueprintEdges());
  }

  function bindBoardInteractions(inner) {
    // Column add buttons
    inner.querySelectorAll("[data-col-add-lane]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        addNode(btn.getAttribute("data-col-add-lane"), btn.getAttribute("data-col-add-status"));
      });
    });

    // Lane header selection
    inner.querySelectorAll('.bp-col-head[data-bp-col-kind="lane"]').forEach((hdr) => {
      hdr.addEventListener("click", () => {
        const lid = hdr.getAttribute("data-bp-col-head");
        if (!lid) return;
        state.selected = { kind: "lane", id: lid };
        renderCanvas();
        renderInspector();
      });
    });

    // Quick link button inside node card
    inner.querySelectorAll("[data-quick-link-from]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const nid = btn.getAttribute("data-quick-link-from");
        state.connectMode = true;
        state.connectSourceId = nid;
        renderAll({ preserveDslInput: state.dslDirty });
      });
    });

    // Bound source code jump chips
    inner.querySelectorAll("[data-jump-file]").forEach((chip) => {
      chip.addEventListener("click", (e) => {
        e.stopPropagation();
        const file = chip.getAttribute("data-jump-file") || "";
        const segId = chip.getAttribute("data-jump-seg") || "";
        jumpToBoundSource(file, segId);
      });
    });

    // Node card selection / connect mode
    inner.querySelectorAll(".bp-node-card[data-bp-node-id]").forEach((card) => {
      const nid = card.getAttribute("data-bp-node-id");
      card.addEventListener("click", (e) => {
        e.stopPropagation();
        if (state.connectMode) {
          if (!state.connectSourceId) {
            state.connectSourceId = nid;
            renderConnectBanner();
            card.classList.add("is-connect-source");
          } else if (state.connectSourceId === nid) {
            state.connectSourceId = null;
            renderConnectBanner();
            card.classList.remove("is-connect-source");
          } else {
            const src = state.connectSourceId;
            state.connectSourceId = null;
            createEdgeBetween(src, nid, state.connectKind, "");
          }
          return;
        }
        state.selected = { kind: "node", id: nid };
        renderCanvas();
        renderInspector();
      });

      card.addEventListener("mouseenter", () => highlightNodeNeighborhood(nid, true));
      card.addEventListener("mouseleave", () => highlightNodeNeighborhood(nid, false));
    });
  }

  function highlightNodeNeighborhood(nid, active) {
    const board = document.getElementById("bp-board");
    if (!board) return;
    const svg = board.querySelector(".bp-edges-svg");
    if (!active) {
      board.querySelectorAll(".bp-node-card").forEach((c) => c.classList.remove("is-linked", "is-dimmed"));
      if (svg) svg.querySelectorAll(".bp-edge-path").forEach((p) => p.classList.remove("is-active", "is-dim"));
      board.querySelectorAll(".bp-edge-label-pill").forEach((p) => p.classList.remove("is-active", "is-dim"));
      return;
    }
    if (!svg) return;
    const linkedIds = new Set([nid]);
    let hasAnyEdge = false;
    svg.querySelectorAll(".bp-edge-path").forEach((path) => {
      const match = path.dataset.from === nid || path.dataset.to === nid;
      path.classList.toggle("is-active", match);
      path.classList.toggle("is-dim", !match);
      if (match) {
        hasAnyEdge = true;
        linkedIds.add(path.dataset.from);
        linkedIds.add(path.dataset.to);
      }
    });
    board.querySelectorAll(".bp-edge-label-pill").forEach((pill) => {
      const match = pill.dataset.from === nid || pill.dataset.to === nid;
      pill.classList.toggle("is-active", match);
      pill.classList.toggle("is-dim", hasAnyEdge && !match);
    });
    if (hasAnyEdge) {
      board.querySelectorAll(".bp-node-card[data-bp-node-id]").forEach((c) => {
        const id = c.getAttribute("data-bp-node-id");
        c.classList.toggle("is-linked", linkedIds.has(id));
        c.classList.toggle("is-dimmed", !linkedIds.has(id));
      });
    }
  }

  function cubicPoint(p0, p1, p2, p3, t) {
    const u = 1 - t;
    return {
      x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
      y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
    };
  }

  function drawBlueprintEdges() {
    const board = document.getElementById("bp-board");
    if (!board || !state.active || !state.active.plan) return;

    board.querySelectorAll(".bp-edges-svg, .bp-edge-label-pill").forEach((el) => el.remove());

    const edges = state.active.plan.edges || [];
    if (!edges.length) return;

    const bRect = board.getBoundingClientRect();
    if (!bRect.width || !bRect.height) return;
    const scale = state.zoom || 1;

    const nodePos = new Map();
    board.querySelectorAll(".bp-node-card[data-bp-node-id]").forEach((el) => {
      const r = el.getBoundingClientRect();
      nodePos.set(el.getAttribute("data-bp-node-id"), {
        left: (r.left - bRect.left) / scale,
        right: (r.right - bRect.left) / scale,
        top: (r.top - bRect.top) / scale,
        bottom: (r.bottom - bRect.top) / scale,
        midX: (r.left + r.width / 2 - bRect.left) / scale,
        midY: (r.top + r.height / 2 - bRect.top) / scale,
      });
    });

    const validEdges = edges.filter((e) => nodePos.has(e.from) && nodePos.has(e.to));
    if (!validEdges.length) return;

    const svgNS = "http://www.w3.org/2000/svg";
    const svgW = Math.ceil(board.scrollWidth) + 60;
    const svgH = Math.ceil(board.scrollHeight) + 60;
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "bp-edges-svg");
    svg.setAttribute("width", String(svgW));
    svg.setAttribute("height", String(svgH));
    svg.setAttribute("viewBox", `0 0 ${svgW} ${svgH}`);

    const defs = document.createElementNS(svgNS, "defs");
    defs.innerHTML = `
      <marker id="bp-arrow-flow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
        <path d="M 1 1.8 L 8.5 5 L 1 8.2 z" fill="var(--accent-primary)"/>
      </marker>
      <marker id="bp-arrow-data" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
        <path d="M 1 1.8 L 8.5 5 L 1 8.2 z" fill="var(--edit-border)"/>
      </marker>
      <marker id="bp-arrow-async" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
        <path d="M 1 1.8 L 8.5 5 L 1 8.2 z" fill="var(--text-muted)"/>
      </marker>
      <marker id="bp-arrow-contract" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
        <path d="M 1 1.8 L 8.5 5 L 1 8.2 z" fill="var(--constraint-border)"/>
      </marker>
    `;
    svg.appendChild(defs);

    let sameColCounter = 0;

    validEdges.forEach((edge, idx) => {
      const a = nodePos.get(edge.from);
      const b = nodePos.get(edge.to);
      const kind = edge.kind || "flow";
      const isSelected = state.selected && state.selected.kind === "edge" && state.selected.id === edge.id;

      let p0, p1, p2, p3;
      const dx = b.left - a.right;
      const sameColumn = Math.abs(a.midX - b.midX) < 60;

      if (sameColumn) {
        const laneOff = 18 + (sameColCounter % 3) * 11;
        sameColCounter += 1;
        p0 = { x: a.right + 2, y: a.midY };
        p3 = { x: b.right + 4, y: b.midY };
        const cx = Math.max(a.right, b.right) + laneOff;
        p1 = { x: cx, y: a.midY };
        p2 = { x: cx, y: b.midY };
      } else if (dx >= -12) {
        // Left-to-right forward edge
        p0 = { x: a.right + 2, y: a.midY };
        p3 = { x: b.left - 3, y: b.midY };
        const span = Math.max(32, Math.abs(p3.x - p0.x) * 0.45);
        const yJitter = ((idx % 3) - 1) * 4;
        p1 = { x: p0.x + span, y: p0.y + yJitter };
        p2 = { x: p3.x - span, y: p3.y + yJitter };
      } else {
        // Back-edge (right to left)
        p0 = { x: a.left - 2, y: a.midY + 6 };
        p3 = { x: b.right + 3, y: b.midY + 6 };
        const span = Math.max(38, Math.abs(p0.x - p3.x) * 0.42);
        const arch = a.midY <= b.midY ? -26 : 26;
        p1 = { x: p0.x - span, y: p0.y + arch };
        p2 = { x: p3.x + span, y: p3.y + arch };
      }

      const d = `M ${p0.x.toFixed(1)} ${p0.y.toFixed(1)} C ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}, ${p3.x.toFixed(1)} ${p3.y.toFixed(1)}`;

      const path = document.createElementNS(svgNS, "path");
      path.setAttribute("class", `bp-edge-path kind-${kind}${isSelected ? " is-selected" : ""}`);
      path.setAttribute("data-edge-id", edge.id);
      path.setAttribute("data-from", edge.from);
      path.setAttribute("data-to", edge.to);
      path.setAttribute("d", d);
      path.setAttribute("marker-end", `url(#bp-arrow-${kind})`);
      svg.appendChild(path);

      const hit = document.createElementNS(svgNS, "path");
      hit.setAttribute("class", "bp-edge-hit");
      hit.setAttribute("d", d);
      hit.addEventListener("click", (e) => {
        e.stopPropagation();
        state.selected = { kind: "edge", id: edge.id };
        renderCanvas();
        renderInspector();
      });
      svg.appendChild(hit);

      if (edge.label) {
        const mid = cubicPoint(p0, p1, p2, p3, 0.5);
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = `bp-edge-label-pill${isSelected ? " is-selected" : ""}`;
        pill.dataset.edgeId = edge.id;
        pill.dataset.from = edge.from;
        pill.dataset.to = edge.to;
        pill.style.left = `${mid.x.toFixed(1)}px`;
        pill.style.top = `${mid.y.toFixed(1)}px`;
        pill.textContent = edge.label;
        pill.title = `${edge.from} ${EDGE_KIND_META[kind] ? EDGE_KIND_META[kind].arrow : "->"} ${edge.to} : ${edge.label}`;
        pill.addEventListener("click", (e) => {
          e.stopPropagation();
          state.selected = { kind: "edge", id: edge.id };
          renderCanvas();
          renderInspector();
        });
        board.appendChild(pill);
      }
    });

    board.appendChild(svg);
  }

  // ---------------------------------------------------------------------------
  // Contextual Inspector Drawer (Node / Lane / Edge)
  // ---------------------------------------------------------------------------
  function renderInspector() {
    const pane = document.getElementById("bp-inspector-pane");
    const headTitle = document.getElementById("bp-inspector-title");
    const body = document.getElementById("bp-inspector-body");
    if (!pane || !body) return;

    if (!state.active || !state.active.plan || !state.selected) {
      pane.classList.add("hidden");
      return;
    }

    const plan = state.active.plan;
    const sel = state.selected;

    if (sel.kind === "node") {
      const node = plan.nodes.find((n) => n.id === sel.id);
      if (!node) {
        pane.classList.add("hidden");
        return;
      }
      pane.classList.remove("hidden");
      if (headTitle) headTitle.innerHTML = `${ico("blocks", 13)} ${esc(txt("模块属性", "Module Inspector"))}`;
      renderNodeInspector(body, plan, node);
    } else if (sel.kind === "lane") {
      const lane = plan.lanes.find((l) => l.id === sel.id);
      if (!lane) {
        pane.classList.add("hidden");
        return;
      }
      pane.classList.remove("hidden");
      if (headTitle) headTitle.innerHTML = `${ico("columns", 13)} ${esc(txt("泳道设置", "Lane Inspector"))}`;
      renderLaneInspector(body, plan, lane);
    } else if (sel.kind === "edge") {
      const edge = plan.edges.find((e) => e.id === sel.id);
      if (!edge) {
        pane.classList.add("hidden");
        return;
      }
      pane.classList.remove("hidden");
      if (headTitle) headTitle.innerHTML = `${ico("link", 13)} ${esc(txt("连线属性", "Edge Inspector"))}`;
      renderEdgeInspector(body, plan, edge);
    }
  }

  function renderNodeInspector(body, plan, node) {
    const bindings = state.active.bindings || {};
    const binding = bindings[node.id] || { state: "unbound" };
    const wsFiles = getWorkspaceFiles();
    const curFile = getCurrentDocPath();

    const laneOptions = plan.lanes
      .map((l) => `<option value="${esc(l.id)}"${l.id === node.lane_id ? " selected" : ""}>${esc(l.title)}</option>`)
      .join("");

    const statusPills = Object.keys(STATUS_META)
      .map((st) => {
        const active = node.status === st ? " active" : "";
        return `<button type="button" class="bp-choice-pill${active}" data-set-status="${st}">${esc(txt(STATUS_META[st].zh, STATUS_META[st].en))}</button>`;
      })
      .join("");

    const tagPills = ["", "EDIT", "LOCK", "CONSTRAINT", "CONTEXT", "SKIP"]
      .map((tg) => {
        const active = (node.tag || "") === tg ? " active" : "";
        const label = tg || txt("无", "None");
        return `<button type="button" class="bp-choice-pill${active}" data-set-tag="${tg}">${esc(label)}</button>`;
      })
      .join("");

    const wsDatalist = wsFiles.map((f) => `<option value="${esc(f)}"></option>`).join("");

    const outgoing = plan.edges.filter((e) => e.from === node.id);
    const incoming = plan.edges.filter((e) => e.to === node.id);
    const nodeTitleById = new Map(plan.nodes.map((n) => [n.id, n.title]));
    const otherNodes = plan.nodes.filter((n) => n.id !== node.id);

    const edgeRowsHtml = [
      ...outgoing.map((e) => ({ dir: "out", edge: e, peer: e.to })),
      ...incoming.map((e) => ({ dir: "in", edge: e, peer: e.from })),
    ]
      .map(({ dir, edge, peer }) => {
        const dirLabel = dir === "out" ? "→" : "←";
        const peerName = nodeTitleById.get(peer) || peer;
        const kMeta = EDGE_KIND_META[edge.kind] || EDGE_KIND_META.flow;
        return `
          <div class="bp-edge-item">
            <div class="bp-edge-item-main">
              <span class="bp-edge-item-target">${dirLabel} ${esc(peerName)} <span style="font-weight:400;color:var(--text-muted);">#${esc(peer)}</span></span>
              <span class="bp-edge-item-meta">${esc(txt(kMeta.zh, kMeta.en))}${edge.label ? " · " + esc(edge.label) : ""}</span>
            </div>
            <button type="button" class="icon-btn icon-btn-xs" data-del-edge="${esc(edge.id)}" title="${esc(txt("删除连线", "Remove edge"))}">${ico("x", 12)}</button>
          </div>
        `;
      })
      .join("");

    const canJump = binding.state === "bound_file" || binding.state === "bound_block" || binding.state === "block_missing";
    const jumpSeg = binding.state === "bound_block" && binding.matched_block ? binding.matched_block.seg_id : "";

    let bindingHint = txt("未绑定文件", "Not bound to a file");
    if (binding.state === "bound_block" && binding.matched_block) {
      const mb = binding.matched_block;
      bindingHint = txt(
        `已实时绑定：${mb.tag || mb.node_type} · L${mb.start_line}-${mb.end_line}`,
        `Live block: ${mb.tag || mb.node_type} · L${mb.start_line}-${mb.end_line}`
      );
    } else if (binding.state === "bound_file") {
      bindingHint = txt(
        `已绑定文件（${binding.line_count || 0} 行 · ${binding.block_count || 0} 个结构块）`,
        `File bound (${binding.line_count || 0} lines · ${binding.block_count || 0} blocks)`
      );
    } else if (binding.state === "uncreated") {
      bindingHint = txt("规划路径（文件尚未创建）", "Planned path (not yet created)");
    } else if (binding.state === "block_missing") {
      bindingHint = txt("文件存在，但未匹配到指定区块", "File exists, block not found");
    }

    body.innerHTML = `
      <div class="bp-inspector-actions">
        ${
          canJump
            ? `<button type="button" class="bp-toolbar-btn bp-btn-primary" id="btn-insp-open-src">${ico("external-link", 12)} ${esc(txt("打开绑定源码", "Open Source"))}</button>`
            : ""
        }
        <button type="button" class="bp-toolbar-btn" id="btn-insp-start-link">${ico("link", 12)} ${esc(txt("连线", "Link"))}</button>
        <button type="button" class="bp-toolbar-btn" id="btn-insp-move-up" title="${esc(txt("在泳道内上移", "Move up"))}">${ico("arrow-up", 12)}</button>
        <button type="button" class="bp-toolbar-btn" id="btn-insp-move-down" title="${esc(txt("在泳道内下移", "Move down"))}">${ico("arrow-down", 12)}</button>
        <button type="button" class="bp-toolbar-btn bp-btn-danger" id="btn-insp-del-node" title="${esc(txt("删除模块", "Delete module"))}">${ico("trash", 12)}</button>
      </div>

      <div class="bp-field-group">
        <label class="bp-field-label" for="insp-node-title">${esc(txt("模块名称", "Module Title"))}</label>
        <input id="insp-node-title" type="text" class="bp-input" value="${esc(node.title)}" />
      </div>

      <div class="bp-field-row-2">
        <div class="bp-field-group">
          <label class="bp-field-label" for="insp-node-id">${esc(txt("模块 ID", "Node ID"))}</label>
          <input id="insp-node-id" type="text" class="bp-input is-mono" value="${esc(node.id)}" />
        </div>
        <div class="bp-field-group">
          <label class="bp-field-label" for="insp-node-lane">${esc(txt("所属泳道", "Lane"))}</label>
          <select id="insp-node-lane" class="bp-select">${laneOptions}</select>
        </div>
      </div>

      <div class="bp-field-group">
        <span class="bp-field-label">${esc(txt("开发状态", "Development Status"))}</span>
        <div class="bp-pill-row">${statusPills}</div>
      </div>

      <div class="bp-field-group">
        <span class="bp-field-label">${esc(txt("治理标记 (@AI 意图)", "Governance Tag (@AI)"))}</span>
        <div class="bp-pill-row">${tagPills}</div>
      </div>

      <div class="bp-field-group">
        <label class="bp-field-label" for="insp-node-io">${esc(txt("输入 / 输出契约 (I/O)", "I/O Contract"))}</label>
        <input id="insp-node-io" type="text" class="bp-input is-mono" placeholder="${esc(txt("例如：Request -> VerifiedResult", "e.g. Request -> VerifiedResult"))}" value="${esc(node.io || "")}" />
      </div>

      <div class="bp-field-group">
        <label class="bp-field-label" for="insp-node-summary">${esc(txt("模块职责与边界说明", "Responsibility & Notes"))}</label>
        <textarea id="insp-node-summary" class="bp-textarea" placeholder="${esc(txt("描述该模块负责做什么、不做什么…", "Describe module scope and invariants…"))}">${esc(node.summary || "")}</textarea>
      </div>

      <div class="bp-section-divider"></div>

      <div class="bp-binding-box">
        <div class="bp-field-label">
          <span>${ico("file-code", 12)} ${esc(txt("源码文件与 @AI 区块绑定", "Source File & @AI Block Binding"))}</span>
          ${
            curFile && curFile !== node.linked_file
              ? `<button type="button" class="bp-mini-link-btn" id="btn-insp-bind-current">${esc(txt("绑定当前文件", "Use Current"))}</button>`
              : ""
          }
        </div>
        <input id="insp-node-file" type="text" class="bp-input is-mono" list="bp-ws-files-datalist" placeholder="${esc(txt("相对路径，如 core/parser.py", "Relative path, e.g. core/parser.py"))}" value="${esc(node.linked_file || "")}" />
        <datalist id="bp-ws-files-datalist">${wsDatalist}</datalist>

        <div class="bp-field-group">
          <label class="bp-field-label" for="insp-node-block">${esc(txt("绑定区块 / 函数符号（可选）", "Bind @AI Block / Symbol (optional)"))}</label>
          <select id="insp-node-block-select" class="bp-select">
            <option value="">${esc(txt("整文件绑定（不限定具体区块）", "Whole file (no specific block)"))}</option>
            ${node.linked_block ? `<option value="${esc(node.linked_block)}" selected>${esc(node.linked_block)}</option>` : ""}
          </select>
        </div>

        <div class="bp-binding-status-line">
          <span>${esc(bindingHint)}</span>
          ${node.linked_file ? `<button type="button" class="bp-mini-link-btn" id="btn-insp-clear-bind">${esc(txt("解绑", "Unbind"))}</button>` : ""}
        </div>
      </div>

      <div class="bp-section-divider"></div>

      <div class="bp-field-group">
        <span class="bp-field-label">${ico("git-branch", 12)} ${esc(txt("上下游依赖连线", "Dependencies"))} (${outgoing.length + incoming.length})</span>
        <div class="bp-edge-list">
          ${edgeRowsHtml || `<div style="font-size:11px;color:var(--text-muted);">${esc(txt("暂无连线", "No links yet"))}</div>`}
        </div>
        ${
          otherNodes.length > 0
            ? `
          <div class="bp-add-edge-row">
            <select id="insp-add-edge-target" class="bp-select">
              <option value="">${esc(txt("选择下游目标模块…", "Select downstream target…"))}</option>
              ${otherNodes.map((o) => `<option value="${esc(o.id)}">${esc(o.title)} (#${esc(o.id)})</option>`).join("")}
            </select>
            <div class="bp-field-row-2">
              <select id="insp-add-edge-kind" class="bp-select">
                ${Object.keys(EDGE_KIND_META)
                  .map((k) => `<option value="${k}">${esc(txt(EDGE_KIND_META[k].zh, EDGE_KIND_META[k].en))}</option>`)
                  .join("")}
              </select>
              <input id="insp-add-edge-label" type="text" class="bp-input" placeholder="${esc(txt("连线说明（可选）", "Label (optional)"))}" />
            </div>
            <button type="button" class="bp-toolbar-btn" id="btn-insp-add-edge">${ico("plus", 12)} ${esc(txt("添加依赖连线", "Add Link"))}</button>
          </div>
        `
            : ""
        }
      </div>
    `;

    // Helper to commit node edits cleanly
    const commitNodePatch = (patch, toastMsg) => {
      const next = clonePlan(state.active.plan);
      const target = next.nodes.find((n) => n.id === node.id);
      if (!target) return;
      const oldId = target.id;
      Object.assign(target, patch);

      if (patch.id !== undefined) {
        const cleanNewId = slugify(patch.id, "mod");
        const existsOther = next.nodes.some((n) => n !== target && n.id === cleanNewId);
        if (!cleanNewId || existsOther) {
          showToast(txt("节点 ID 已存在或非法", "Node ID already exists or invalid"));
          renderInspector();
          return;
        }
        target.id = cleanNewId;
        next.edges.forEach((e) => {
          if (e.from === oldId) e.from = cleanNewId;
          if (e.to === oldId) e.to = cleanNewId;
        });
        state.selected = { kind: "node", id: cleanNewId };
      }
      savePlanObject(next, toastMsg);
    };

    const openSrcBtn = body.querySelector("#btn-insp-open-src");
    if (openSrcBtn) {
      openSrcBtn.addEventListener("click", () => jumpToBoundSource(binding.file || node.linked_file, jumpSeg));
    }

    const linkBtn = body.querySelector("#btn-insp-start-link");
    if (linkBtn) {
      linkBtn.addEventListener("click", () => {
        state.connectMode = true;
        state.connectSourceId = node.id;
        renderAll({ preserveDslInput: state.dslDirty });
      });
    }

    const upBtn = body.querySelector("#btn-insp-move-up");
    if (upBtn) upBtn.addEventListener("click", () => moveNodeInLane(node.id, -1));
    const downBtn = body.querySelector("#btn-insp-move-down");
    if (downBtn) downBtn.addEventListener("click", () => moveNodeInLane(node.id, 1));
    const delBtn = body.querySelector("#btn-insp-del-node");
    if (delBtn) delBtn.addEventListener("click", () => deleteSelectedNode(node.id));

    const titleIn = body.querySelector("#insp-node-title");
    if (titleIn) {
      titleIn.addEventListener("change", () => {
        const val = titleIn.value.trim();
        if (val && val !== node.title) commitNodePatch({ title: val });
      });
    }

    const idIn = body.querySelector("#insp-node-id");
    if (idIn) {
      idIn.addEventListener("change", () => {
        const val = idIn.value.trim();
        if (val && val !== node.id) commitNodePatch({ id: val });
      });
    }

    const laneSel = body.querySelector("#insp-node-lane");
    if (laneSel) {
      laneSel.addEventListener("change", () => {
        if (laneSel.value !== node.lane_id) commitNodePatch({ lane_id: laneSel.value });
      });
    }

    body.querySelectorAll("[data-set-status]").forEach((b) => {
      b.addEventListener("click", () => {
        const st = b.getAttribute("data-set-status");
        if (st && st !== node.status) commitNodePatch({ status: st });
      });
    });

    body.querySelectorAll("[data-set-tag]").forEach((b) => {
      b.addEventListener("click", () => {
        const tg = b.getAttribute("data-set-tag") || "";
        if (tg !== (node.tag || "")) commitNodePatch({ tag: tg });
      });
    });

    const ioIn = body.querySelector("#insp-node-io");
    if (ioIn) {
      ioIn.addEventListener("change", () => {
        const val = ioIn.value.trim();
        if (val !== (node.io || "")) commitNodePatch({ io: val });
      });
    }

    const sumIn = body.querySelector("#insp-node-summary");
    if (sumIn) {
      sumIn.addEventListener("change", () => {
        const val = sumIn.value.trim();
        if (val !== (node.summary || "")) commitNodePatch({ summary: val });
      });
    }

    const fileIn = body.querySelector("#insp-node-file");
    const blockSel = body.querySelector("#insp-node-block-select");
    const hydrateBlockSelect = async (relFile, selectedBlock) => {
      if (!blockSel) return;
      if (!relFile) {
        blockSel.innerHTML = `<option value="">${esc(txt("请先输入或选择工作区文件", "Select a file first"))}</option>`;
        return;
      }
      const info = await fetchFileSymbols(relFile);
      if (!blockSel.isConnected) return;
      const blocks = info && info.exists && Array.isArray(info.blocks) ? info.blocks : [];
      const opts = [`<option value="">${esc(txt("整文件绑定（不限定具体区块）", "Whole file (no specific block)"))}</option>`];
      let matchedAny = !selectedBlock;
      blocks.forEach((blk) => {
        const val = blk.symbol || blk.title || blk.seg_id;
        const isSel = selectedBlock && (selectedBlock === val || selectedBlock === blk.seg_id || selectedBlock === blk.title);
        if (isSel) matchedAny = true;
        const prefix = blk.tag ? `[${blk.tag}] ` : "";
        const label = `${prefix}${blk.title} · L${blk.start_line}`;
        opts.push(`<option value="${esc(val)}"${isSel ? " selected" : ""}>${esc(label)}</option>`);
      });
      if (selectedBlock && !matchedAny) {
        opts.push(`<option value="${esc(selectedBlock)}" selected>${esc(selectedBlock)} (${esc(txt("未匹配", "missing"))})</option>`);
      }
      blockSel.innerHTML = opts.join("");
    };

    hydrateBlockSelect(node.linked_file, node.linked_block);

    if (fileIn) {
      fileIn.addEventListener("change", () => {
        const val = fileIn.value.trim();
        if (val !== (node.linked_file || "")) {
          commitNodePatch({ linked_file: val, linked_block: "" }, val ? txt("已更新文件绑定", "File binding updated") : "");
        }
      });
    }

    if (blockSel) {
      blockSel.addEventListener("change", () => {
        const val = blockSel.value.trim();
        if (val !== (node.linked_block || "")) {
          commitNodePatch({ linked_block: val }, txt("已更新区块绑定", "Block binding updated"));
        }
      });
    }

    const bindCurBtn = body.querySelector("#btn-insp-bind-current");
    if (bindCurBtn) {
      bindCurBtn.addEventListener("click", () => {
        if (curFile) commitNodePatch({ linked_file: curFile, linked_block: "" }, txt(`已绑定 ${curFile}`, `Bound ${curFile}`));
      });
    }

    const clearBindBtn = body.querySelector("#btn-insp-clear-bind");
    if (clearBindBtn) {
      clearBindBtn.addEventListener("click", () => {
        commitNodePatch({ linked_file: "", linked_block: "" }, txt("已解除绑定", "Unbound"));
      });
    }

    body.querySelectorAll("[data-del-edge]").forEach((b) => {
      b.addEventListener("click", () => deleteEdgeById(b.getAttribute("data-del-edge")));
    });

    const addEdgeBtn = body.querySelector("#btn-insp-add-edge");
    if (addEdgeBtn) {
      addEdgeBtn.addEventListener("click", () => {
        const tgt = body.querySelector("#insp-add-edge-target");
        const knd = body.querySelector("#insp-add-edge-kind");
        const lbl = body.querySelector("#insp-add-edge-label");
        if (!tgt || !tgt.value) {
          showToast(txt("请先选择目标模块", "Select a target module"));
          return;
        }
        createEdgeBetween(node.id, tgt.value, knd ? knd.value : "flow", lbl ? lbl.value : "");
      });
    }
  }

  function renderLaneInspector(body, plan, lane) {
    const colorPills = LANE_COLORS.map((c) => {
      const active = (lane.color || "accent") === c.id ? " active" : "";
      return `<button type="button" class="bp-choice-pill${active}" data-lane-color="${c.id}">${esc(txt(c.zh, c.en))}</button>`;
    }).join("");

    const count = plan.nodes.filter((n) => n.lane_id === lane.id).length;

    body.innerHTML = `
      <div class="bp-inspector-actions">
        <button type="button" class="bp-toolbar-btn bp-btn-primary" id="btn-lane-add-node">${ico("plus", 12)} ${esc(txt("在此泳道新增模块", "Add Module Here"))}</button>
        <button type="button" class="bp-toolbar-btn" id="btn-lane-left" title="${esc(txt("向左移", "Move left"))}">${ico("chevron-left", 12)}</button>
        <button type="button" class="bp-toolbar-btn" id="btn-lane-right" title="${esc(txt("向右移", "Move right"))}">${ico("chevron-right", 12)}</button>
        <button type="button" class="bp-toolbar-btn bp-btn-danger" id="btn-lane-del" title="${esc(txt("删除泳道", "Delete lane"))}">${ico("trash", 12)}</button>
      </div>

      <div class="bp-field-group">
        <label class="bp-field-label" for="insp-lane-title">${esc(txt("泳道名称", "Lane Title"))}</label>
        <input id="insp-lane-title" type="text" class="bp-input" value="${esc(lane.title)}" />
      </div>

      <div class="bp-field-group">
        <span class="bp-field-label">${esc(txt("泳道标识色", "Lane Accent Color"))}</span>
        <div class="bp-pill-row">${colorPills}</div>
      </div>

      <div class="bp-section-divider"></div>

      <div class="bp-field-group">
        <span class="bp-field-label">${esc(txt("蓝图整体元数据", "Blueprint Settings"))}</span>
        <label class="bp-field-label" for="insp-plan-title" style="font-weight:500;">${esc(txt("蓝图标题", "Plan Title"))}</label>
        <input id="insp-plan-title" type="text" class="bp-input" value="${esc(plan.title)}" />
        <label class="bp-field-label" for="insp-plan-persp" style="font-weight:500;margin-top:4px;">${esc(txt("规划视角类型", "Perspective Type"))}</label>
        <select id="insp-plan-persp" class="bp-select">
          ${Object.keys(PERSPECTIVE_META)
            .map((k) => `<option value="${k}"${plan.perspective === k ? " selected" : ""}>${esc(txt(PERSPECTIVE_META[k].zh, PERSPECTIVE_META[k].en))}</option>`)
            .join("")}
        </select>
        <label class="bp-field-label" for="insp-plan-desc" style="font-weight:500;margin-top:4px;">${esc(txt("蓝图简介", "Description"))}</label>
        <textarea id="insp-plan-desc" class="bp-textarea">${esc(plan.description || "")}</textarea>
      </div>

      <div style="font-size:11px;color:var(--text-muted);">
        ${esc(txt(`当前泳道 ID：${lane.id} · 包含 ${count} 个模块`, `Lane ID: ${lane.id} · ${count} module(s)`))}
      </div>
    `;

    const commitLane = (patch) => {
      const next = clonePlan(state.active.plan);
      const t = next.lanes.find((l) => l.id === lane.id);
      if (!t) return;
      Object.assign(t, patch);
      savePlanObject(next);
    };

    const commitPlanMeta = (patch) => {
      const next = clonePlan(state.active.plan);
      Object.assign(next, patch);
      savePlanObject(next);
    };

    body.querySelector("#btn-lane-add-node")?.addEventListener("click", () => addNode(lane.id, "planned"));
    body.querySelector("#btn-lane-left")?.addEventListener("click", () => moveLane(lane.id, -1));
    body.querySelector("#btn-lane-right")?.addEventListener("click", () => moveLane(lane.id, 1));
    body.querySelector("#btn-lane-del")?.addEventListener("click", () => deleteSelectedLane(lane.id));

    const lTitle = body.querySelector("#insp-lane-title");
    lTitle?.addEventListener("change", () => {
      const v = lTitle.value.trim();
      if (v && v !== lane.title) commitLane({ title: v });
    });

    body.querySelectorAll("[data-lane-color]").forEach((b) => {
      b.addEventListener("click", () => {
        const c = b.getAttribute("data-lane-color");
        if (c && c !== lane.color) commitLane({ color: c });
      });
    });

    const pTitle = body.querySelector("#insp-plan-title");
    pTitle?.addEventListener("change", () => {
      const v = pTitle.value.trim();
      if (v && v !== plan.title) commitPlanMeta({ title: v });
    });

    const pPersp = body.querySelector("#insp-plan-persp");
    pPersp?.addEventListener("change", () => {
      if (pPersp.value !== plan.perspective) commitPlanMeta({ perspective: pPersp.value });
    });

    const pDesc = body.querySelector("#insp-plan-desc");
    pDesc?.addEventListener("change", () => {
      const v = pDesc.value.trim();
      if (v !== (plan.description || "")) commitPlanMeta({ description: v });
    });
  }

  function renderEdgeInspector(body, plan, edge) {
    const src = plan.nodes.find((n) => n.id === edge.from);
    const dst = plan.nodes.find((n) => n.id === edge.to);

    const kindPills = Object.keys(EDGE_KIND_META)
      .map((k) => {
        const act = (edge.kind || "flow") === k ? " active" : "";
        return `<button type="button" class="bp-choice-pill${act}" data-edge-kind="${k}">${esc(txt(EDGE_KIND_META[k].zh, EDGE_KIND_META[k].en))}</button>`;
      })
      .join("");

    body.innerHTML = `
      <div class="bp-inspector-actions">
        <button type="button" class="bp-toolbar-btn" id="btn-edge-flip">${ico("refresh-cw", 12)} ${esc(txt("反转方向", "Reverse"))}</button>
        <button type="button" class="bp-toolbar-btn bp-btn-danger" id="btn-edge-del">${ico("trash", 12)} ${esc(txt("删除连线", "Delete"))}</button>
      </div>

      <div class="bp-binding-box">
        <div class="bp-field-label">${esc(txt("连接端点", "Endpoints"))}</div>
        <div style="font-size:12px;font-weight:600;color:var(--text-main);">
          ${esc(src ? src.title : edge.from)}
          <span style="color:var(--accent-primary);margin:0 5px;">→</span>
          ${esc(dst ? dst.title : edge.to)}
        </div>
        <div style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted);">
          #${esc(edge.from)} ${(EDGE_KIND_META[edge.kind] || EDGE_KIND_META.flow).arrow} #${esc(edge.to)}
        </div>
      </div>

      <div class="bp-field-group">
        <span class="bp-field-label">${esc(txt("连线语义类型", "Link Type"))}</span>
        <div class="bp-pill-row">${kindPills}</div>
      </div>

      <div class="bp-field-group">
        <label class="bp-field-label" for="insp-edge-label">${esc(txt("连线说明标签", "Label"))}</label>
        <input id="insp-edge-label" type="text" class="bp-input" placeholder="${esc(txt("例如：传递校验后的上下文", "e.g. sends validated payload"))}" value="${esc(edge.label || "")}" />
      </div>
    `;

    const commitEdge = (patch) => {
      const next = clonePlan(state.active.plan);
      const t = next.edges.find((e) => e.id === edge.id);
      if (!t) return;
      Object.assign(t, patch);
      savePlanObject(next);
    };

    body.querySelector("#btn-edge-flip")?.addEventListener("click", () => {
      commitEdge({ from: edge.to, to: edge.from });
    });
    body.querySelector("#btn-edge-del")?.addEventListener("click", () => deleteEdgeById(edge.id));

    body.querySelectorAll("[data-edge-kind]").forEach((b) => {
      b.addEventListener("click", () => {
        const k = b.getAttribute("data-edge-kind");
        if (k && k !== edge.kind) commitEdge({ kind: k });
      });
    });

    const lblIn = body.querySelector("#insp-edge-label");
    lblIn?.addEventListener("change", () => {
      const v = lblIn.value.trim();
      if (v !== (edge.label || "")) commitEdge({ label: v });
    });
  }

  // ---------------------------------------------------------------------------
  // Event Binding & Lifecycle
  // ---------------------------------------------------------------------------
  function bindStaticEvents() {
    // Mode switcher (Blueprint vs Document File Flow)
    document.querySelectorAll("[data-flow-mode]").forEach((btn) => {
      btn.addEventListener("click", () => setMode(btn.getAttribute("data-flow-mode")));
    });

    // Plan dropdown
    const planSelect = document.getElementById("bp-plan-select");
    if (planSelect) {
      planSelect.addEventListener("change", () => {
        if (planSelect.value) selectBlueprint(planSelect.value);
      });
    }

    // "+ New" popover menu
    const newBtn = document.getElementById("btn-bp-new-plan");
    const newDd = document.getElementById("bp-new-dropdown");
    if (newBtn && newDd) {
      newBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        newDd.classList.toggle("hidden");
      });
      document.addEventListener("click", (e) => {
        if (!newDd.classList.contains("hidden") && !e.target.closest("#bp-new-menu-wrap")) {
          newDd.classList.add("hidden");
        }
      });
    }

    // Projection switcher (Lanes / Topology / Status)
    document.querySelectorAll("[data-bp-projection]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextProj = btn.getAttribute("data-bp-projection") || "lanes";
        if (nextProj === state.projection) return;
        state.projection = nextProj;
        renderToolbarState();
        renderCanvas();
      });
    });

    // Toggle Outline DSL pane
    document.getElementById("btn-bp-toggle-dsl")?.addEventListener("click", () => {
      state.dslOpen = !state.dslOpen;
      localStorage.setItem(STORAGE_DSL_OPEN, state.dslOpen ? "1" : "0");
      renderToolbarState();
      renderDslPane({ preserveDslInput: state.dslDirty });
      requestAnimationFrame(() => drawBlueprintEdges());
    });

    document.getElementById("btn-bp-close-dsl")?.addEventListener("click", () => {
      state.dslOpen = false;
      localStorage.setItem(STORAGE_DSL_OPEN, "0");
      renderToolbarState();
      renderDslPane({ preserveDslInput: state.dslDirty });
      requestAnimationFrame(() => drawBlueprintEdges());
    });

    // Format DSL button
    document.getElementById("btn-bp-dsl-format")?.addEventListener("click", () => {
      const textarea = document.getElementById("bp-dsl-textarea");
      if (textarea) {
        clearTimeout(state.dslDebounceTimer);
        saveDslText(textarea.value, true);
      }
    });

    // Live bidirectional typing in DSL textarea
    const dslArea = document.getElementById("bp-dsl-textarea");
    if (dslArea) {
      dslArea.addEventListener("input", () => {
        state.dslDirty = true;
        state.dslSyncState = "editing";
        updateDslSyncIndicator();
        clearTimeout(state.dslDebounceTimer);
        state.dslDebounceTimer = setTimeout(() => {
          saveDslText(dslArea.value, false);
        }, 420);
      });

      dslArea.addEventListener("keydown", (e) => {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
          e.preventDefault();
          clearTimeout(state.dslDebounceTimer);
          saveDslText(dslArea.value, false);
          showToast(txt("骨架已保存同步", "Outline synced"));
          return;
        }
        if (e.key === "Tab") {
          e.preventDefault();
          const start = dslArea.selectionStart;
          const end = dslArea.selectionEnd;
          dslArea.value = dslArea.value.slice(0, start) + "  " + dslArea.value.slice(end);
          dslArea.selectionStart = dslArea.selectionEnd = start + 2;
          dslArea.dispatchEvent(new Event("input"));
        }
      });
    }

    // Quick toolbar actions
    document.getElementById("btn-bp-add-lane")?.addEventListener("click", addLane);
    document.getElementById("btn-bp-add-node")?.addEventListener("click", () => {
      const laneId =
        state.selected && state.selected.kind === "lane"
          ? state.selected.id
          : state.selected && state.selected.kind === "node" && state.active
          ? (state.active.plan.nodes.find((n) => n.id === state.selected.id) || {}).lane_id
          : "";
      addNode(laneId, "planned");
    });

    document.getElementById("btn-bp-connect-mode")?.addEventListener("click", () => {
      state.connectMode = !state.connectMode;
      state.connectSourceId = null;
      renderAll({ preserveDslInput: state.dslDirty });
    });

    document.getElementById("btn-bp-export")?.addEventListener("click", copyExportMarkdown);
    document.getElementById("btn-bp-refresh")?.addEventListener("click", () => {
      state.fileSymbolsCache.clear();
      loadBlueprints(state.activePlanId || undefined, { syncProjectionFromPlan: false });
      showToast(txt("已刷新源码绑定状态", "Refreshed live bindings"));
    });
    document.getElementById("btn-bp-delete-plan")?.addEventListener("click", deleteActiveBlueprint);

    // Close inspector
    document.getElementById("btn-bp-close-inspector")?.addEventListener("click", () => {
      state.selected = null;
      renderCanvas();
      renderInspector();
    });

    // Blueprint zoom & pan controls
    document.getElementById("btn-bp-zoom-in")?.addEventListener("click", () => setBpZoom(state.zoom + 0.1));
    document.getElementById("btn-bp-zoom-out")?.addEventListener("click", () => setBpZoom(state.zoom - 0.1));
    document.getElementById("btn-bp-zoom-reset")?.addEventListener("click", () => {
      setBpZoom(1);
      const vp = document.getElementById("bp-canvas-viewport");
      if (vp) vp.scrollTo({ top: 0, left: 0, behavior: "smooth" });
    });

    const viewport = document.getElementById("bp-canvas-viewport");
    if (viewport) {
      viewport.addEventListener("click", (e) => {
        if (e.target.closest(".bp-node-card, .bp-column, .bp-edge-label-pill, button, input, select")) return;
        if (state.connectMode && state.connectSourceId) {
          state.connectSourceId = null;
          renderConnectBanner();
          renderCanvas();
          return;
        }
        if (state.selected) {
          state.selected = null;
          renderCanvas();
          renderInspector();
        }
      });

      viewport.addEventListener(
        "wheel",
        (e) => {
          if (e.ctrlKey || e.metaKey) {
            e.preventDefault();
            setBpZoom(state.zoom + (e.deltaY < 0 ? 0.08 : -0.08));
          }
        },
        { passive: false }
      );

      let panning = false;
      let startX = 0;
      let startY = 0;
      let startL = 0;
      let startT = 0;
      viewport.addEventListener("mousedown", (e) => {
        if (e.button !== 0 || e.target.closest(".bp-node-card, .bp-col-head, .bp-edge-label-pill, button, a, input, select")) return;
        panning = true;
        startX = e.clientX;
        startY = e.clientY;
        startL = viewport.scrollLeft;
        startT = viewport.scrollTop;
        viewport.classList.add("is-panning");
      });
      window.addEventListener("mousemove", (e) => {
        if (!panning) return;
        viewport.scrollLeft = startL - (e.clientX - startX);
        viewport.scrollTop = startT - (e.clientY - startY);
      });
      window.addEventListener("mouseup", () => {
        if (!panning) return;
        panning = false;
        viewport.classList.remove("is-panning");
      });
    }

    // Esc exits connect mode or closes inspector
    document.addEventListener("keydown", (e) => {
      if (!state.visible || state.mode !== "blueprint") return;
      if (e.key === "Escape") {
        if (state.connectMode) {
          state.connectMode = false;
          state.connectSourceId = null;
          renderAll({ preserveDslInput: state.dslDirty });
        } else if (state.selected && document.activeElement && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
          state.selected = null;
          renderCanvas();
          renderInspector();
        }
      }
    });

    // Resize redraw
    window.addEventListener("resize", () => {
      if (state.visible && state.mode === "blueprint") {
        requestAnimationFrame(() => drawBlueprintEdges());
      }
    });

    // Host lifecycle events
    window.addEventListener("vibedoc:workspace-changed", () => {
      state.fileSymbolsCache.clear();
      state.selected = null;
      state.connectMode = false;
      state.connectSourceId = null;
      state.activePlanId = "";
      state.active = null;
      state.plans = [];
      loadBlueprints(undefined, { syncProjectionFromPlan: true });
    });

    window.addEventListener("vibedoc:document-loaded", () => {
      state.fileSymbolsCache.clear();
      if (state.visible && state.mode === "blueprint" && state.activePlanId && !state.dslDirty) {
        loadBlueprints(state.activePlanId, { syncProjectionFromPlan: false });
      }
    });

    window.addEventListener("vibedoc:lang-changed", () => {
      renderAll({ preserveDslInput: state.dslDirty });
    });

    window.addEventListener("vibedoc:layout-changed", () => {
      if (state.visible && state.mode === "blueprint") {
        requestAnimationFrame(() => drawBlueprintEdges());
      }
    });
  }

  function init() {
    if (state.initialized) return;
    state.initialized = true;
    bindStaticEvents();
    renderModeVisibility();
    renderToolbarState();
    loadBlueprints(undefined, { syncProjectionFromPlan: true });
  }

  function onActivate() {
    state.visible = true;
    renderModeVisibility();
    if (state.mode === "blueprint") {
      state.fileSymbolsCache.clear();
      loadBlueprints(state.activePlanId || undefined, { syncProjectionFromPlan: !state.active });
      requestAnimationFrame(() => drawBlueprintEdges());
    }
  }

  function onDeactivate() {
    state.visible = false;
    closeNewMenu();
  }

  return {
    init,
    onActivate,
    onDeactivate,
    setMode,
    reload: () => loadBlueprints(state.activePlanId || undefined, { syncProjectionFromPlan: false }),
    redrawEdges: drawBlueprintEdges,
    getState: () => ({
      mode: state.mode,
      projection: state.projection,
      activePlanId: state.activePlanId,
      planCount: state.plans.length,
    }),
  };
})();
