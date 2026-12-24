/**
 * VibeDoc 统一变更审查前端工作台 (Unified Change Review Workbench - ui/review.js)
 *
 * 围绕 4 个共享同一提案修订的视图组织：
 * 1. 概览 (Overview)：任务理由、范围与授权、五类独立状态、待处理阻塞项、可展开技术摘要与覆盖表
 * 2. 变化 (Changes)：按内容类型自动切换源码修改组/行级 Diff 或 JSON 结构化字段 Diff 与编辑，及基线冲突对比
 * 3. 证据 (Evidence)：机器检查状态、确定性 QC 精确集合代数与按样本统计、证据有效性、结构化观察 (rule/human/model)
 * 4. 决定与历史 (Decisions & History)：任务级授权、逐修订决定、应用回执与冲突安全回退、全工作区持久化时间线
 */

window.VibeReview = (function () {
  const state = {
    active: false,
    activatingProposal: false,
    initialized: false,
    loading: false,
    busyAction: "",
    activeSubTab: "overview", // "overview" | "changes" | "evidence" | "history"
    proposals: [],
    queueOpen: true,
    queueFilter: "all",
    queueQuery: "",
    requestId: 0,
    workspacePath: "",
    authorizations: [],
    capabilities: null,
    selectedProposalId: "",
    detail: null,
    historyData: null,
    historyFilter: "all", // "all" | "preview" | "decision" | "apply" | "human" | "external"
    qcFilterTransition: "all",
    qcFilterSample: "all",
    qcPage: 0,
    banner: null, // { kind: "ok"|"warn"|"err"|"info", text: string }
    // 面板抽屉
    creatorOpen: false,
    creatorMode: "current", // "current" | "import" | "fixtures"
    creatorTargetPath: "",
    creatorReason: "",
    creatorTitle: "",
    creatorSourceKind: "human",
    creatorTaskAuthId: "",
    creatorText: "",
    creatorJsonForm: null,
    creatorRawJsonMode: false,
    importJsonText: "",
    authDrawerOpen: false,
    // 变化页交互状态（同一提案修订的选择集合，重新渲染时保留）
    checkedGroupIds: new Set(),
    rebaseMerge: null,
    reviseEditorOpen: false,
    reviseDraftText: "",
    reviseJsonForm: null,
    decisionReason: "",
    obsText: "",
    qcCsvPathInput: "",
  };

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function txt(zh, en) {
    return isEn() ? en : zh;
  }

  function esc(str) {
    return window.VibeRendererRegistry
      ? window.VibeRendererRegistry.escapeHtml(str)
      : String(str == null ? "" : str)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
  }

  function ico(name, size) {
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 13 }) : "";
  }

  function getHost() {
    return window.VibeDocHost || null;
  }

  function shortDigest(d) {
    if (!d) return "-";
    return d.length > 14 ? `${d.slice(0, 12)}…` : d;
  }

  function formatActorLabel(actor) {
    if (actor === "local_api") return txt("经本地接口 (local_api)", "Local API (local_api)");
    if (actor === "human_ui") return txt("人工桌面确认 (human_ui)", "Human Confirmed (human_ui)");
    if (actor === "external_unknown") return txt("外部未确认 (external_unknown)", "External Unconfirmed");
    if (actor === "demo_simulator") return txt("服务端演示夹具", "Server Fixture");
    if (actor === "system") return txt("系统检查器", "System");
    return String(actor || "-");
  }

  function formatTs(ts) {
    if (!ts) return "-";
    try {
      const d = new Date(ts * 1000);
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    } catch (_e) {
      return String(ts);
    }
  }

  function pillClassForCheck(status) {
    if (status === "PASS") return "rev-pill-ok";
    if (status === "FAIL" || status === "ERROR" || status === "STALE") return "rev-pill-block";
    if (status === "NOT_RUN" || status === "UNSUPPORTED") return "rev-pill-warn";
    return "rev-pill-neutral";
  }

  function pillClassForGate(outcome) {
    if (outcome === "ALLOWED") return "rev-pill-ok";
    if (outcome === "BLOCKED") return "rev-pill-block";
    return "rev-pill-warn";
  }

  function pillClassForBaseline(st) {
    if (st === "MATCH") return "rev-pill-ok";
    return "rev-pill-block";
  }

  function pillClassForEvidence(st) {
    if (st === "VALID") return "rev-pill-ok";
    if (st === "NOT_REQUIRED") return "rev-pill-neutral";
    if (st === "STALE") return "rev-pill-warn";
    return "rev-pill-block";
  }

  function labelOf(obj, fallback) {
    if (!obj) return fallback || "-";
    return isEn() ? obj.en || obj.zh || fallback : obj.zh || obj.en || fallback;
  }

  async function apiGet(url) {
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.code = data.error_code || "http_error";
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json();
    if (!res.ok && !data.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.code = data.error_code || "http_error";
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function apiConfirmedPost(url, body, meta) {
    const bridge = window.VibeNativeShellBridge;
    if (bridge && typeof bridge.confirmedPost === "function" && bridge.canConfirmNative && bridge.canConfirmNative()) {
      const res = await bridge.confirmedPost(url, body || {}, meta || {});
      if (res && res.cancelled) {
        const err = new Error(txt("已取消桌面原生确认", "Native confirmation cancelled"));
        err.code = "cancelled";
        err.cancelled = true;
        throw err;
      }
      const data = (res && res.data) || {};
      if ((!res || !res.ok) && !data.ok) {
        const err = new Error(data.error || `HTTP ${(res && res.status) || 0}`);
        err.code = data.error_code || "http_error";
        err.status = (res && res.status) || 0;
        err.payload = data;
        throw err;
      }
      return data;
    }
    return apiPost(url, body);
  }

  function syncSelectionFromDetail() {
    state.rebaseMerge = null;
    if (!state.detail || !state.detail.revision) return;
    const groups = state.detail.revision.change_groups || [];
    state.checkedGroupIds = new Set(groups.map((g) => g.group_id));
    state.reviseDraftText = state.detail.candidate_text || "";
    state.reviseJsonForm = state.detail.proposal.content_kind === "json_config" && state.detail.revision.diff_payload?.structured_ok
      ? jsonFieldForm(state.reviseDraftText) : null;
    const pol = (state.detail.policy && state.detail.policy.policy) || {};
    state.qcCsvPathInput = pol.qc_metrics_path || "";
    state.qcPage = 0;
  }

  function loadDetail(detail) {
    if (state.detail?.proposal.proposal_id !== detail.proposal.proposal_id ||
        state.detail?.revision.binding_digest !== detail.revision.binding_digest) {
      state.decisionReason = "";
      state.obsText = "";
      state.reviseEditorOpen = false;
      state.qcFilterTransition = "all";
      state.qcFilterSample = "all";
    }
    state.selectedProposalId = detail.proposal.proposal_id;
    state.detail = detail;
    state.queueOpen = false;
    syncSelectionFromDetail();
  }

  // A late response must never pair an old proposal with the new selection.
  async function loadReviewData(load) {
    const requestId = ++state.requestId;
    state.loading = true;
    render();
    const current = () => requestId === state.requestId;
    try {
      return await load(current);
    } catch (err) {
      if (current()) state.banner = { kind: "err", text: err.message || txt("加载审查数据失败", "Failed to load review data") };
    } finally {
      if (current()) {
        state.loading = false;
        render();
      }
    }
  }

  function refreshAll(preferredProposalId, expectedPath, expectedBinding) {
    return loadReviewData(async (current) => {
      const [listData, capsData, histData] = await Promise.all([
        apiGet("/api/review/proposals"),
        state.capabilities ? Promise.resolve(state.capabilities) : apiGet("/api/review/capabilities"),
        apiGet("/api/review/history?limit=100"),
      ]);
      if (!current() || (expectedPath && !state.active)) return;
      state.proposals = listData.proposals || [];
      state.authorizations = listData.authorizations || [];
      state.capabilities = capsData;
      state.historyData = histData;
      const targetPid = preferredProposalId || (!state.queueOpen && state.selectedProposalId);
      const listed = targetPid && state.proposals.find((p) => p.proposal_id === targetPid);
      const stale = () => new Error(txt("提案已变化或不在当前项目中，请刷新项目架构。",
        "Proposal changed or unavailable in this workspace. Refresh the project map."));
      if (expectedPath && listed?.target_path !== expectedPath) throw stale();
      // A revision can change between selecting a proposal, listing it, and fetching its detail.
      if (expectedBinding !== undefined && listed?.binding_digest !== expectedBinding) throw stale();
      if (listed) {
        const detail = await apiGet(`/api/review/proposal?id=${encodeURIComponent(targetPid)}`);
        if (!current() || (expectedPath && !state.active)) return;
        if (detail.proposal?.proposal_id !== targetPid || detail.proposal.target_path !== listed.target_path) throw stale();
        if (expectedBinding !== undefined && detail.revision?.binding_digest !== expectedBinding) throw stale();
        loadDetail(detail);
        if (expectedPath) state.activeSubTab = "changes";
        return true;
      } else {
        state.selectedProposalId = "";
        state.detail = null;
        state.queueOpen = true;
      }
    });
  }

  function selectProposal(proposalId, tab) {
    if (!proposalId) return;
    return loadReviewData(async (current) => {
      const [detail, history] = await Promise.all([
        apiGet(`/api/review/proposal?id=${encodeURIComponent(proposalId)}`),
        apiGet("/api/review/history?limit=100"),
      ]);
      if (!current()) return;
      loadDetail(detail);
      state.historyData = history;
      if (tab) state.activeSubTab = tab;
      if (!state.busyAction) state.banner = null;
    });
  }

  function prepareCreatorFromCurrentFile() {
    const host = getHost();
    const hs = host && host.getState ? host.getState() : null;
    const curPath = (hs && hs.currentFile) || "";
    const curRaw = (hs && hs.currentRawText) || "";
    state.creatorTargetPath = curPath;
    state.creatorTitle = curPath ? `Review ${curPath.split("/").pop()}` : "";
    state.creatorReason = "";
    state.creatorSourceKind = "human";
    state.creatorTaskAuthId = "";
    state.creatorText = curRaw;
    state.creatorJsonForm = curPath.toLowerCase().endsWith(".json") ? jsonFieldForm(curRaw) : null;
    state.creatorRawJsonMode = !state.creatorJsonForm;
  }

  async function createProposalFromCreator(root) {
    if (!state.creatorTargetPath) {
      state.banner = { kind: "warn", text: txt("请先指定目标文件相对路径", "Please specify a target file path") };
      render();
      return;
    }
    const structured = state.creatorTargetPath.toLowerCase().endsWith(".json") && !state.creatorRawJsonMode && state.creatorJsonForm;
    const candidate = structured ? jsonFormPayload(root, "creator", structured) : { candidate_text: state.creatorText };
    if (!candidate) return;
    state.busyAction = "create";
    render();
    try {
      const body = {
        target_path: state.creatorTargetPath.trim(),
        title: state.creatorTitle.trim(),
        reason: state.creatorReason.trim() || txt("审查候选变更", "Review candidate change"),
        task_auth_id: state.creatorTaskAuthId,
        source_kind: state.creatorSourceKind,
        is_demo: state.creatorSourceKind === "demo_simulator",
        run_checks_now: true,
      };
      Object.assign(body, candidate);
      const created = await apiPost("/api/review/proposals", body);
      state.creatorOpen = false;
      state.activeSubTab = "changes";
      state.banner = {
        kind: "ok",
        text: txt(
          `已创建提案 ${created.proposal.proposal_id} (rev 1) 并完成初始检查`,
          `Created proposal ${created.proposal.proposal_id} (rev 1) and ran checks`
        ),
      };
      await refreshAll(created.proposal.proposal_id);
    } catch (err) {
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function importExternalProposal() {
    state.busyAction = "import";
    render();
    try {
      const obj = JSON.parse(state.importJsonText || "{}");
      const out = await apiPost("/api/review/proposals/import", obj);
      state.creatorOpen = false;
      state.activeSubTab = "changes";
      const stripped = (out.proposal.metadata && out.proposal.metadata.stripped_untrusted_fields) || [];
      state.banner = {
        kind: "warn",
        text:
          txt("已导入外部提案（来源标为未验证，由宿主重新检查）", "Imported external proposal (unverified source; rechecked by host)") +
          (stripped.length ? ` · ${txt("已剥离不可信字段", "Stripped untrusted fields")}: ${stripped.join(", ")}` : ""),
      };
      await refreshAll(out.proposal.proposal_id);
    } catch (err) {
      state.banner = { kind: "err", text: err.message };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function launchFixtureScenario(kind) {
    if (state.busyAction) return;
    state.busyAction = "fixture";
    render();
    try {
      const isPublic = kind === "pbmc3k";
      const created = await apiPost("/api/review/fixtures", { kind });
      if (isPublic || kind === "qc_cand1" || kind === "qc_cand2") {
        const csvPath = created.fixture_csv_path || `examples/review_showcase/${isPublic ? "pbmc3k/qc_metrics.csv" : "qc_metrics_synthetic.csv"}`;
        state.creatorOpen = false;
        state.activeSubTab = "evidence";
        loadDetail(created);
        state.qcFilterTransition = isPublic ? "changed" : "all";
        state.qcFilterSample = "all";
        try {
          const out = await apiPost("/api/review/proposals/preview_qc", {
            proposal_id: created.proposal.proposal_id,
            metrics_csv_path: csvPath,
          });
          state.detail = out.proposal;
          state.banner = { kind: "ok", text: txt("已根据当前配置和候选配置计算 QC 预览。", "QC preview computed for the baseline and candidate configurations.") };
        } catch (err) {
          if (err.payload && err.payload.proposal) state.detail = err.payload.proposal;
          const preview = err.payload && err.payload.preview;
          state.banner = { kind: "err", text: (preview && preview.error) || err.message };
        } finally {
          syncSelectionFromDetail();
          await refreshListAndHistoryOnly();
        }
        return;
      }

      if (kind === "py_compliant" || kind === "py_violation") {
        state.creatorOpen = false;
        state.activeSubTab = "changes";
        state.banner = {
          kind: kind === "py_compliant" ? "ok" : "warn",
          text:
            kind === "py_compliant"
              ? txt("已由服务端创建合规 Python 源码演示提案，可审查后批准并应用", "Created compliant Python fixture proposal on server")
              : txt("已由服务端创建混合越界演示提案：已按策略阻止，可在「变化」页测试恢复保护区或部分接受", "Created mixed violation fixture on server: blocked by policy; try partial accept in Changes"),
        };
        await refreshAll(created.proposal.proposal_id);
        return;
      }

      if (kind === "r_unsupported") {
        state.creatorOpen = false;
        state.activeSubTab = "evidence";
        await refreshAll(created.proposal.proposal_id);
      }
    } catch (err) {
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function runChecksAction(runTests) {
    const proposalId = state.selectedProposalId;
    if (!proposalId || state.busyAction) return;
    state.busyAction = runTests ? "project-tests" : "check";
    render();
    try {
      const detail = await apiPost("/api/review/proposals/check", {
        proposal_id: proposalId,
        run_tests: Boolean(runTests),
      });
      if (state.selectedProposalId !== proposalId) return;
      // Re-running checks must retain unsubmitted edits to this proposal.
      const sameCandidate = state.detail?.revision.candidate_digest === detail.revision.candidate_digest;
      state.detail = detail;
      if (!sameCandidate) syncSelectionFromDetail();
      const tests = runTests && detail.checks.find((check) => check.checker_id === "project_tests");
      state.banner = tests
        ? { kind: tests.status === "PASS" ? "ok" : "warn", text: txt(tests.summary_zh, tests.summary_en) }
        : { kind: "ok", text: txt("已重新执行静态检查", "Static checks completed") };
      await refreshListAndHistoryOnly();
    } catch (err) {
      if (state.selectedProposalId === proposalId) {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function computeQcPreviewAction() {
    if (!state.selectedProposalId) return;
    state.busyAction = "preview";
    render();
    try {
      const out = await apiPost("/api/review/proposals/preview_qc", {
        proposal_id: state.selectedProposalId,
        metrics_csv_path: state.qcCsvPathInput.trim() || undefined,
      });
      const sameCandidate = state.detail?.revision.candidate_digest === out.proposal.revision.candidate_digest;
      state.detail = out.proposal;
      if (!sameCandidate) syncSelectionFromDetail();
      state.activeSubTab = "evidence";
      state.banner = {
        kind: out.ok ? "ok" : "err",
        text: out.ok
          ? txt("已计算精确 QC 影响预览并绑定至当前修订（原 CSV 未改写，配置尚未应用）", "Computed exact QC preview and bound to revision (CSV untouched, config not applied)")
          : (out.preview && out.preview.error) || txt("QC 预览未通过校验", "QC preview failed validation"),
      };
      await refreshListAndHistoryOnly();
    } catch (err) {
      if (err.payload && err.payload.proposal) {
        state.detail = err.payload.proposal;
      }
      const preview = err.payload && err.payload.preview;
      state.banner = { kind: "err", text: (preview && preview.error) || err.message };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function recordDecisionAction(decision, waivedIds) {
    if (!state.selectedProposalId || state.loading || state.busyAction || !state.detail) return;
    state.busyAction = "decision";
    render();
    try {
      const out = await apiConfirmedPost(
        "/api/review/proposals/decision",
        {
          proposal_id: state.selectedProposalId,
          expected_binding_digest: state.detail.revision.binding_digest,
          decision,
          reason: state.decisionReason.trim(),
          waived_check_ids: waivedIds || undefined,
        },
        {
          title: txt("确认记录审查决定", "Confirm Review Decision"),
          detail: txt(
            `目标文件：${state.detail.proposal.target_path}\n决定：${decision}`,
            `Target: ${state.detail.proposal.target_path}\nDecision: ${decision}`
          ),
          confirmLabel: txt("确认决定", "Confirm Decision"),
        }
      );
      state.detail = out.proposal;
      state.decisionReason = "";
      state.banner = {
        kind: "ok",
        text: txt(`已记录人工决定 (${decision}) 并绑定至当前修订摘要`, `Recorded human decision (${decision}) bound to current revision`),
      };
      await refreshListAndHistoryOnly();
    } catch (err) {
      if (err && err.cancelled) {
        state.banner = { kind: "info", text: txt("已取消决定操作", "Decision cancelled") };
      } else {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function applyProposalAction() {
    if (!state.selectedProposalId || !state.detail || state.loading || state.busyAction || !state.detail.gate.can_apply) return;
    const revNum = state.detail.revision.revision;
    const targetPath = state.detail.proposal.target_path;
    const idemKey = `ui_${state.selectedProposalId}_r${revNum}_${Date.now()}`;
    state.busyAction = "apply";
    render();
    try {
      const out = await apiConfirmedPost(
        "/api/review/proposals/apply",
        {
          proposal_id: state.selectedProposalId,
          revision: revNum,
          idempotency_key: idemKey,
        },
        {
          title: txt("确认写入磁盘文件", "Confirm Write to Disk"),
          detail: txt(
            `将提案 ${state.selectedProposalId} (rev ${revNum}) 原子写入：\n${targetPath}`,
            `Atomically apply proposal ${state.selectedProposalId} (rev ${revNum}) to:\n${targetPath}`
          ),
          confirmLabel: txt("确认并写入", "Confirm & Apply"),
        }
      );
      state.detail = out.proposal;
      state.banner = {
        kind: "ok",
        text: txt(
          `已安全应用至 ${targetPath}（回执 ${out.receipt.receipt_id} · 外部分析尚未运行）`,
          `Applied cleanly to ${targetPath} (receipt ${out.receipt.receipt_id} · external analysis not run)`
        ),
      };
      // 同步宿主文档状态，同时严格保护未保存的人工草稿（A13）
      const host = getHost();
      if (host && host.getState && host.getState().currentFile === targetPath) {
        if (host.hasUnsavedDraft && host.hasUnsavedDraft()) {
          if (host.notifyExternalChange) {
            host.notifyExternalChange(targetPath, { source: "review_apply", receiptId: out.receipt.receipt_id });
          }
        } else if (host.reloadCurrentDocument) {
          await host.reloadCurrentDocument();
        }
      } else if (host && host.refreshWorkspaceIndex) {
        host.refreshWorkspaceIndex();
      }
      await refreshListAndHistoryOnly();
      window.dispatchEvent(
        new CustomEvent("vibedoc:review-applied", {
          detail: { path: targetPath, receiptId: out.receipt && out.receipt.receipt_id },
        })
      );
    } catch (err) {
      if (err && err.cancelled) {
        state.banner = { kind: "info", text: txt("已取消应用写入", "Apply cancelled") };
      } else {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
        await selectProposal(state.selectedProposalId);
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function reviseProposalAction(payload) {
    const proposalId = state.selectedProposalId;
    if (!proposalId || state.busyAction) return;
    state.busyAction = "revise";
    render();
    try {
      const updated = await apiPost("/api/review/proposals/revise", Object.assign({ proposal_id: proposalId }, payload));
      if (state.selectedProposalId !== proposalId) return;
      state.detail = updated;
      syncSelectionFromDetail();
      state.reviseEditorOpen = false;
      if (payload.rebase_on_disk) state.activeSubTab = "changes";
      state.banner = {
        kind: "warn",
        text: payload.rebase_on_disk ? txt(
          "已合并到新修订。请核对差异，旧批准已失效，尚未写入磁盘。",
          "Merged into a new revision. Review the changes again. Prior approvals have expired. Disk is unchanged."
        ) : txt(
          `已生成新修订 rev ${updated.revision.revision}（旧检查与旧批准已失效，请重新运行检查）`,
          `Created new revision rev ${updated.revision.revision} (prior checks/approvals invalidated; re-run checks)`
        ),
      };
      await refreshListAndHistoryOnly();
    } catch (err) {
      if (state.selectedProposalId !== proposalId) return;
      if (err.code === "rebase_conflict") {
        const { merge_id, conflicts } = err.payload.details;
        state.rebaseMerge = { merge_id, conflicts, choices: conflicts.map(() => "") };
        state.activeSubTab = "changes";
        state.banner = { kind: "warn", text: txt("请选择每处冲突要保留的版本。", "Choose a version for each overlap.") };
        return;
      }
      if (err.code === "stale_rebase") await selectProposal(proposalId);
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function updatePolicyAction(patch) {
    const proposalId = state.selectedProposalId;
    if (!proposalId || state.busyAction) return;
    state.busyAction = "policy";
    render();
    try {
      const detail = await apiPost("/api/review/proposals/policy", {
        proposal_id: proposalId,
        policy_patch: patch,
      });
      if (state.selectedProposalId !== proposalId) return;
      state.detail = detail;
      state.banner = {
        kind: "warn",
        text: txt("策略已更新，请重新检查候选稿并审查结果。", "Policy updated. Re-run checks and review the results."),
      };
      await refreshListAndHistoryOnly();
    } catch (err) {
      if (state.selectedProposalId === proposalId) {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function createRevertProposalAction(receiptId) {
    state.busyAction = "revert";
    render();
    try {
      const out = await apiPost("/api/review/revert", { receipt_id: receiptId });
      state.activeSubTab = "changes";
      state.banner = {
        kind: out.subsequent_edits_detected ? "warn" : "info",
        text: out.subsequent_edits_detected
          ? txt("已生成回退提案：检测到应用后存在后续人工/外部修改，已保留完整对比，未直接覆盖！", "Created revert proposal: subsequent edits detected! Compare carefully before applying.")
          : txt("已生成回退提案，请核对差异并批准后应用。", "Created revert proposal; review diff and approve to apply."),
      };
      await refreshAll(out.proposal.proposal.proposal_id);
    } catch (err) {
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function createTaskAuthAction(form) {
    state.busyAction = "auth";
    render();
    try {
      await apiConfirmedPost("/api/review/authorizations", form, {
        title: txt("确认创建任务级授权", "Confirm Task Authorization"),
        detail: txt(
          `授权名称：${form.title || "(未命名)"}\n允许路径：${(form.allowed_paths || []).join(", ")}`,
          `Title: ${form.title || "(untitled)"}\nAllowed paths: ${(form.allowed_paths || []).join(", ")}`
        ),
        confirmLabel: txt("确认创建授权", "Create Authorization"),
      });
      state.banner = { kind: "ok", text: txt("已创建任务级授权", "Created task authorization") };
      await refreshAll();
    } catch (err) {
      if (err && err.cancelled) {
        state.banner = { kind: "info", text: txt("已取消创建授权", "Authorization creation cancelled") };
      } else {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function revokeTaskAuthAction(authId) {
    state.busyAction = "auth";
    render();
    try {
      await apiConfirmedPost("/api/review/authorizations/revoke", { auth_id: authId }, {
        title: txt("确认撤销任务级授权", "Confirm Revoke Authorization"),
        detail: txt(`撤销后该授权 (${authId}) 将立即失效。`, `Authorization (${authId}) will be revoked immediately.`),
        confirmLabel: txt("确认撤销", "Revoke"),
      });
      state.banner = { kind: "warn", text: txt("已撤销该任务级授权", "Revoked task authorization") };
      await refreshAll();
    } catch (err) {
      if (err && err.cancelled) {
        state.banner = { kind: "info", text: txt("已取消撤销操作", "Revoke cancelled") };
      } else {
        state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
      }
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function attachTaskAuthAction(authId) {
    if (!state.selectedProposalId) return;
    state.busyAction = "auth";
    render();
    try {
      state.detail = await apiPost("/api/review/proposals/attach_auth", {
        proposal_id: state.selectedProposalId,
        task_auth_id: authId,
      });
      state.banner = { kind: "ok", text: txt("已更新提案绑定的任务级授权", "Updated proposal task authorization") };
      await refreshListAndHistoryOnly();
    } catch (err) {
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function addHumanObservationAction() {
    if (!state.selectedProposalId || !state.obsText.trim()) return;
    state.busyAction = "obs";
    render();
    try {
      const out = await apiPost("/api/review/proposals/observation", {
        proposal_id: state.selectedProposalId,
        source_kind: "human",
        facts: [],
        interpretation: state.obsText.trim(),
        uncertainties: [],
      });
      state.detail = out.proposal;
      state.obsText = "";
      state.banner = { kind: "ok", text: txt("已记录人工观察说明（不影响机器检查状态）", "Recorded human observation (does not override checks)") };
      await refreshListAndHistoryOnly();
    } catch (err) {
      state.banner = { kind: "err", text: `[${err.code || "error"}] ${err.message}` };
    } finally {
      state.busyAction = "";
      render();
    }
  }

  async function refreshListAndHistoryOnly() {
    try {
      const [listData, histData] = await Promise.all([
        apiGet("/api/review/proposals"),
        apiGet("/api/review/history?limit=100"),
      ]);
      state.proposals = listData.proposals || [];
      state.authorizations = listData.authorizations || [];
      state.historyData = histData;
    } catch (_e) {
      // ignore background refresh error
    }
  }

  async function jumpToSourceFile(relPath, mode) {
    const host = getHost();
    if (!host) return;
    if (host.openFile && relPath) {
      await host.openFile(relPath);
    }
    const tab = document.querySelector(`.mode-tab[data-mode="${mode || "blocks"}"]`);
    if (tab) tab.click();
  }

  function copyToClipboard(text) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    state.banner = { kind: "info", text: txt("已复制到剪贴板", "Copied to clipboard") };
    render();
  }

  // ===========================================================================
  // Rendering Helpers
  // ===========================================================================
  function renderCreatorDrawer() {
    if (!state.creatorOpen) return "";
    const isJson = state.creatorTargetPath.toLowerCase().endsWith(".json");
    const activeAuths = state.authorizations.filter((a) => a.status === "active");

    let bodyHtml = "";
    if (state.creatorMode === "fixtures") {
      bodyHtml = `
        <div class="rev-grid-3">
          <div class="rev-card">
            <div class="rev-card-title">${ico("activity", 14)} ${esc(txt("PBMC3K · 公开单细胞数据", "PBMC3K · public single-cell data"))}</div>
            <p class="rev-muted">${esc(txt("在 10x PBMC3K 指标上审查两个阈值的改变，检查每个新保留和新排除的 barcode。", "Review two filtering thresholds on 10x PBMC3K metrics and inspect barcodes gained or lost."))}</p>
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" data-rev-fixture="pbmc3k">${esc(txt("审查 QC 阈值", "Review QC thresholds"))}</button>
          </div>
          <div class="rev-card">
            <div class="rev-card-title">${ico("file-code", 14)} ${esc(txt("Python 合规源码提案", "Python Compliant Fixture"))}</div>
            <p class="rev-muted">${esc(txt("查看 calculate_discount 的直接调用关系，点击函数名跳到并排对照。", "Inspect the callers and callees of calculate_discount. Click a function to locate it in the comparison."))}</p>
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" data-rev-fixture="py_compliant">${esc(txt("创建并检查", "Create & Check"))}</button>
          </div>
          <div class="rev-card">
            <div class="rev-card-title">${ico("shield-alert", 14)} ${esc(txt("Python 混合越界 + LOCK 篡改", "Python Mixed Violation Fixture"))}</div>
            <p class="rev-muted">${esc(txt("同时改动 LOCK、EDIT 与越界函数；体验拦截与「变化」页恢复保护区。", "Touches LOCK + EDIT + out-of-scope; test block & partial accept."))}</p>
            <button type="button" class="rev-btn rev-btn-xs" data-rev-fixture="py_violation">${esc(txt("创建混合提案", "Create Violation"))}</button>
          </div>
          <div class="rev-card">
            <div class="rev-card-title">${ico("alert-triangle", 14)} ${esc(txt("R 脚本非支持语言检查 (A10)", "R Script Unsupported Syntax (A10)"))}</div>
            <p class="rev-muted">${esc(txt("展示真实行级 Diff，同时诚实标出 R 语法检查为 UNSUPPORTED。", "Shows real diff while marking R syntax check UNSUPPORTED."))}</p>
            <button type="button" class="rev-btn rev-btn-xs" data-rev-fixture="r_unsupported">${esc(txt("创建 R 提案", "Create R Proposal"))}</button>
          </div>
          <div class="rev-card">
            <div class="rev-card-title">${ico("filter", 14)} ${esc(txt("QC 合成候选 1 (15 → 10)", "QC Synthetic Candidate 1 (15 → 10)"))}</div>
            <p class="rev-muted">${esc(txt("仅改 max_mito_pct=10：基线保留 4 → 候选 2，新增排除 S1/c3、S2/c2。", "max_mito_pct 15→10: base 4 → cand 2; newly excluded S1/c3, S2/c2."))}</p>
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" data-rev-fixture="qc_cand1">${esc(txt("创建并计算预览", "Create & Preview"))}</button>
          </div>
          <div class="rev-card">
            <div class="rev-card-title">${ico("git-compare", 14)} ${esc(txt("QC 合成候选 2（同数异集）", "QC Synthetic Candidate 2 (Same Count)"))}</div>
            <p class="rev-muted">${esc(txt("min_features=0, max_mito_pct=12：前后均为 4，但 S1/c1 换入、S1/c3 换出。", "Both retain 4 (2 per sample), yet S1/c1 added and S1/c3 excluded."))}</p>
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" data-rev-fixture="qc_cand2">${esc(txt("创建并计算预览", "Create & Preview"))}</button>
          </div>
        </div>
      `;
    } else if (state.creatorMode === "import") {
      bodyHtml = `
        <div class="rev-field">
          <label for="rev-import-json">${esc(txt("粘贴外部提案 JSON（宿主会自动剥离不可信的 approved / passed / 授权字段并重新检查）", "Paste external proposal JSON (host strips untrusted approved/passed/auth fields)"))}</label>
          <textarea id="rev-import-json" class="rev-textarea" placeholder='{"target":"examples/review_showcase/qc_config.json","field_updates":{"max_mito_pct":10},"reason":"External suggestion"}'>${esc(state.importJsonText)}</textarea>
        </div>
        <div class="rev-action-bar" style="margin-top:8px;">
          <button type="button" class="rev-btn rev-btn-primary" id="btn-rev-do-import" ${state.busyAction ? "disabled" : ""}>${esc(txt("导入并由宿主检查", "Import & Host-Check"))}</button>
          <button type="button" class="rev-btn" id="btn-rev-close-creator">${esc(txt("取消", "Cancel"))}</button>
        </div>
      `;
    } else {
      let editorArea = "";
      if (isJson && !state.creatorRawJsonMode && state.creatorJsonForm) {
        const fieldsHtml = renderJsonFields("creator", state.creatorJsonForm);
        editorArea = `
          <div style="display:flex;justify-content:space-between;align-items:center;margin:8px 0 4px;">
            <span class="rev-muted">${esc(txt("结构化 JSON 字段编辑（未修改字段将严格保留原值与格式）", "Structured JSON field editor (untouched fields preserved)"))}</span>
            <button type="button" class="rev-btn rev-btn-xs" id="btn-creator-toggle-raw-json">${esc(txt("切换原始 JSON 文本", "Switch to Raw JSON"))}</button>
          </div>
          <div class="rev-form-grid">${fieldsHtml}</div>
        `;
      } else {
        editorArea = `
          <div class="rev-field" style="margin-top:8px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <label for="rev-creator-text">${esc(txt("候选内容（将与当前磁盘基线比对生成差异与修改组）", "Candidate content (diffed against current disk baseline)"))}</label>
              ${isJson ? `<button type="button" class="rev-btn rev-btn-xs" id="btn-creator-toggle-raw-json">${esc(txt("切换结构化表单", "Switch to Field Form"))}</button>` : ""}
            </div>
            <textarea id="rev-creator-text" class="rev-textarea">${esc(state.creatorText)}</textarea>
          </div>
        `;
      }
      bodyHtml = `
        <div class="rev-form-grid">
          <div class="rev-field">
            <label for="rev-creator-path">${esc(txt("目标文件（工作区相对路径）", "Target File (Workspace Relative)"))}</label>
            <input id="rev-creator-path" class="rev-input rev-mono" value="${esc(state.creatorTargetPath)}" />
          </div>
          <div class="rev-field">
            <label for="rev-creator-reason">${esc(txt("修改理由（为什么修改）", "Reason (Why this change)"))}</label>
            <input id="rev-creator-reason" class="rev-input" value="${esc(state.creatorReason)}" placeholder="${esc(txt("例如：优化 VIP 折扣或比较 QC 阈值影响", "e.g., Refine discount or test QC threshold"))}" />
          </div>
          <div class="rev-field">
            <label for="rev-creator-source">${esc(txt("候选来源", "Candidate Source"))}</label>
            <select id="rev-creator-source" class="rev-input">
              <option value="human" ${state.creatorSourceKind === "human" ? "selected" : ""}>${esc(txt("人工创建 (human)", "Human"))}</option>
              <option value="agent_sandbox" ${state.creatorSourceKind === "agent_sandbox" ? "selected" : ""}>${esc(txt("Agent 沙箱候选 (agent_sandbox)", "Agent Sandbox"))}</option>
              <option value="demo_simulator" ${state.creatorSourceKind === "demo_simulator" ? "selected" : ""}>${esc(txt("演示模拟候选 (demo_simulator)", "Demo Simulator"))}</option>
            </select>
          </div>
          <div class="rev-field">
            <label for="rev-creator-auth">${esc(txt("绑定任务级授权（可选）", "Bind Task Authorization (Optional)"))}</label>
            <select id="rev-creator-auth" class="rev-input">
              <option value="">${esc(txt("不绑定（需要逐修订人工批准）", "None (requires per-revision approval)"))}</option>
              ${activeAuths
                .map((a) => `<option value="${esc(a.auth_id)}" ${state.creatorTaskAuthId === a.auth_id ? "selected" : ""}>${esc(a.title)} [${esc(a.scope.operation)}]</option>`)
                .join("")}
            </select>
          </div>
        </div>
        ${editorArea}
        <div class="rev-action-bar" style="margin-top:10px;">
          <button type="button" class="rev-btn rev-btn-primary" id="btn-rev-do-create" ${state.busyAction ? "disabled" : ""}>${ico("check", 13)} ${esc(txt("创建提案并运行检查", "Create & Run Checks"))}</button>
          <button type="button" class="rev-btn" id="btn-rev-reload-disk-into-creator">${esc(txt("从磁盘载入该文件", "Load File from Disk"))}</button>
          <button type="button" class="rev-btn" id="btn-rev-close-creator">${esc(txt("取消", "Cancel"))}</button>
        </div>
      `;
    }

    return `
      <section class="rev-card" aria-label="Create Proposal">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("file-plus", 15)} ${esc(txt("新建或导入变更提案", "New / Import Change Proposal"))}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="rev-btn rev-btn-xs ${state.creatorMode === "current" ? "rev-btn-primary" : ""}" data-creator-mode="current">${esc(txt("当前文件候选", "From File"))}</button>
            <button type="button" class="rev-btn rev-btn-xs ${state.creatorMode === "fixtures" ? "rev-btn-primary" : ""}" data-creator-mode="fixtures">${esc(txt("公开数据与内置示例", "Public data & examples"))}</button>
            <button type="button" class="rev-btn rev-btn-xs ${state.creatorMode === "import" ? "rev-btn-primary" : ""}" data-creator-mode="import">${esc(txt("导入外部 JSON", "Import JSON"))}</button>
          </div>
        </div>
        ${bodyHtml}
      </section>
    `;
  }

  function renderAuthDrawer() {
    if (!state.authDrawerOpen) return "";
    const curFile = (state.detail && state.detail.proposal.target_path) || (getHost() && getHost().getState().currentFile) || "*";
    const rows = state.authorizations.length
      ? state.authorizations
          .map(
            (a) => `
          <tr>
            <td><strong>${esc(a.title)}</strong><div class="rev-muted rev-mono">${esc(a.auth_id)}</div></td>
            <td><span class="rev-pill ${a.scope.operation === "apply_in_scope" ? "rev-pill-ok" : "rev-pill-warn"}">${esc(a.scope.operation)}</span></td>
            <td class="rev-mono">${esc((a.scope.allowed_paths || []).join(", "))}<div class="rev-muted">objects: ${esc((a.scope.allowed_objects || []).join(", "))}</div></td>
            <td><span class="rev-pill ${a.status === "active" ? "rev-pill-ok" : "rev-pill-neutral"}">${esc(a.status)}</span> (${a.apply_count} ${esc(txt("次应用", "applies"))})</td>
            <td>
              ${a.status === "active" ? `<button type="button" class="rev-btn rev-btn-xs rev-btn-danger" data-revoke-auth="${esc(a.auth_id)}">${esc(txt("撤销", "Revoke"))}</button>` : ""}
              ${a.status === "active" && state.selectedProposalId ? `<button type="button" class="rev-btn rev-btn-xs" data-attach-auth="${esc(a.auth_id)}">${esc(txt("绑定当前提案", "Bind"))}</button>` : ""}
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="rev-muted">${esc(txt("暂无任务级授权记录。未绑定任务授权时，每次提案修订需人工显式批准。", "No task authorizations yet."))}</td></tr>`;

    return `
      <section class="rev-card" aria-label="Task Authorizations">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("shield-check", 15)} ${esc(txt("任务级授权管理 (TaskAuthorization)", "Task Authorizations"))}</div>
          <button type="button" class="rev-btn rev-btn-xs" id="btn-close-auth-drawer">${esc(txt("关闭", "Close"))}</button>
        </div>
        <p class="rev-muted" style="margin:0 0 10px;">${esc(txt("任务级授权定义允许修改的路径、对象与操作；在范围内的迭代无需每次重复批准。只读观察 (observe_only) 永不授予写权限。", "Task authorizations scope paths, objects, and operations across iterations. observe_only never grants write access."))}</p>
        <div class="rev-form-grid" style="margin-bottom:10px;">
          <div class="rev-field">
            <label for="rev-auth-title">${esc(txt("授权标题", "Title"))}</label>
            <input id="rev-auth-title" class="rev-input" value="${esc(txt("范围内受控修改授权", "In-Scope Task Auth"))}" />
          </div>
          <div class="rev-field">
            <label for="rev-auth-op">${esc(txt("允许操作类型", "Operation"))}</label>
            <select id="rev-auth-op" class="rev-input">
              <option value="apply_in_scope">${esc(txt("apply_in_scope（范围内通过检查后可直接应用）", "apply_in_scope (apply when checks pass)")) }</option>
              <option value="observe_only">${esc(txt("observe_only（只读观察，严禁自动写盘）", "observe_only (read-only, never writes)")) }</option>
              <option value="propose_only">${esc(txt("propose_only（仅可提交候选，必须人工逐案批准）", "propose_only (proposals only)")) }</option>
            </select>
          </div>
          <div class="rev-field">
            <label for="rev-auth-paths">${esc(txt("允许文件路径（逗号分隔，或 *）", "Allowed Paths (comma or *)"))}</label>
            <input id="rev-auth-paths" class="rev-input rev-mono" value="${esc(curFile)}" />
          </div>
          <div class="rev-field">
            <label for="rev-auth-objs">${esc(txt("允许对象/字段（逗号分隔，或 *）", "Allowed Objects/Fields (comma or *)"))}</label>
            <input id="rev-auth-objs" class="rev-input rev-mono" value="*" />
          </div>
        </div>
        <div style="margin-bottom:12px;">
          <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" id="btn-create-task-auth">${ico("plus", 12)} ${esc(txt("授予任务授权", "Grant Authorization"))}</button>
        </div>
        <div class="rev-table-wrap">
          <table class="rev-table">
            <thead>
              <tr>
                <th>${esc(txt("授权", "Authorization"))}</th>
                <th>${esc(txt("操作权限", "Operation"))}</th>
                <th>${esc(txt("范围", "Scope"))}</th>
                <th>${esc(txt("状态", "Status"))}</th>
                <th>${esc(txt("动作", "Actions"))}</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </section>
    `;
  }

  function reasonText(reason) {
    return (isEn() ? reason?.message_en : reason?.message_zh) || reason?.message_zh || reason?.message_en || "";
  }

  let preflight;
  function mountPreflight(root) {
    if (!root || !preflight || !state.active) return;
    // The queue can survive tab changes when a creator draft is open.
    // Discard the sample diff together with its previous report.
    const demo = root.querySelector("#rev-example-body");
    if (demo && !demo.hidden) {
      demo.hidden = true;
      demo.innerHTML = "";
      root.querySelector("#rev-preflight-example")?.setAttribute("aria-expanded","false");
    }
    const slot = root.querySelector("#rev-preflight");
    preflight.mount(slot, state.queueOpen || state.loading ? null : state.detail);
  }

  function inspectImport(side,line,origin) {
    const root = document.getElementById("review-stage-root");
    if (!root || !state.active || state.loading) return;
    if (!state.queueOpen && state.activeSubTab !== "changes") {
      state.activeSubTab = "changes";
      render();
      origin = root.querySelector(`[data-preflight="jump"][data-side="${side}"][data-line="${line}"]`);
    }
    if (!window.VibeReviewCompare?.focusLine(root,side,line,origin)) {
      const note = root.querySelector(".pa-jump-note");
      if (note) note.textContent = txt("无法定位此行，请查看完整差异。","Line unavailable. Inspect the full diff.");
    }
  }

  // A read-only tour of the same analyzer, independent of the selected project.
  function bindPreflightExample(root) {
    const button = root.querySelector("#rev-preflight-example");
    if (!button || !preflight) return;
    const slot = root.querySelector("#rev-example-body");
    button.addEventListener("click",async()=>{
      if (!slot.hidden) {
        preflight.clear();
        slot.hidden = true;
        slot.innerHTML = "";
        button.setAttribute("aria-expanded","false");
        return;
      }
      button.disabled = true;
      try {
        const report = await apiGet("/api/review/architecture/example");
        if (!state.active || !slot.isConnected) return;
        if (!report.ok || report.architecture?.status !== "ok") throw new Error();
        slot.innerHTML = `<div class="rev-card pa-demo">
          <div class="rev-card-head"><div class="rev-card-title">${ico("git-compare",16)}
            ${txt("一次导入如何形成循环","How one import closes a cycle")}</div>
            <code>${esc(report.target_path)}</code></div>
          <p>${txt("订单模块已经依赖计价模块。候选稿又从订单模块读取默认数量，形成了反向依赖。点「候选稿 L1」可定位新增导入。",
            "Checkout already imports billing. Using the default quantity from checkout creates a dependency in the opposite direction. Select Candidate L1 to locate the import.")}</p>
          <div class="pa-demo-report"></div><div class="pa-jump-note" role="status"></div>
          </div>${window.VibeReviewCompare.render(report,Boolean(isEn()))}`;
        window.VibeReviewCompare.bind(slot);
        preflight.example(slot.querySelector(".pa-demo-report"),report);
      } catch (_) {
        if (!state.active || !slot.isConnected) return;
        slot.innerHTML = `<div class="rev-muted">${txt("无法加载预检示例。","Could not load the preflight example.")}</div>`;
      } finally { button.disabled = false; }
      button.setAttribute("aria-expanded","true");
      slot.hidden = false;
    });
  }

  function renderProposalHeaderCard() {
    const { proposal: p, revision: rev, gate, checks = [] } = state.detail;
    const closed = p.status === "rejected" || p.status === "applied";
    const isJson = p.content_kind === "json_config";
    const testCommand = state.detail.policy?.policy?.test_command;
    const hasTestCommand = !isJson && Array.isArray(testCommand) && testCommand.length > 0;
    const disabled = state.busyAction ? "disabled" : "";
    const canApprove = gate.baseline_status === "MATCH" && !gate.policy_changed &&
      !gate.project_tests_stale && checks.length;
    const passCount = checks.filter((c) => c.status === "PASS").length;
    const checksTone = checks.some((c) => ["FAIL", "ERROR", "STALE"].includes(c.status))
      ? "rev-pill-block" : !checks.length || passCount !== checks.length ? "rev-pill-warn" : "rev-pill-ok";
    const reasons = closed || gate.can_apply ? [] : gate.all_disabled_reasons || [];
    const blocked = gate.policy_outcome === "BLOCKED";
    const first = reasonText(reasons[0]);
    const remaining = reasons.slice(1).map((r) => `<li>${esc(reasonText(r))}</li>`).join("");
    const outcome = closed ? labelOf(gate.proposal_status_label, p.status) :
      gate.can_apply ? txt("可应用", "Ready to apply") : labelOf(gate.policy_outcome_label, gate.policy_outcome);
    const tone = closed ? (p.status === "applied" ? "rev-pill-ok" : "rev-pill-neutral") : pillClassForGate(gate.policy_outcome);
    const fileLabel = txt("打开架构视图", "Open in Blocks");
    const header = `
      <div class="rev-heading">
        <h2 id="rev-detail-title" tabindex="-1">${esc(p.title || p.target_path)}</h2>
        <span class="rev-version">r${rev.revision}</span>
        <span class="rev-pill ${tone}">${esc(outcome)}</span>
      </div>
      <div class="rev-meta">
        <button type="button" class="rev-path-link" data-jump-file="${esc(p.target_path)}" data-jump-mode="blocks" title="${esc(fileLabel + ' · ' + p.target_path)}">
          ${ico("external-link", 12)} ${esc(p.target_path)}
        </button>
        <button type="button" class="rev-btn rev-btn-xs" data-jump-file="${esc(p.target_path)}" data-jump-mode="raw">${esc(txt("查看原文", "Source"))}</button>
        <span class="${p.verified_by_host ? 'rev-muted' : 'rev-unverified'}">${esc(labelOf(p.source_label, p.source_kind))}</span>
        ${p.is_demo ? `<span class="rev-demo">${esc(txt("示例", "Demo"))}</span>` : ""}
      </div>
      ${p.reason ? `<div class="rev-motivation">${esc(p.reason)}</div>` : ""}
    `;
    if (closed) {
      return `<section class="rev-card rev-summary">${header}
        ${gate.baseline_status !== "MATCH" ? `<div class="rev-muted">${esc(txt("当前磁盘内容已变化，以下记录对应当时的修订。", "The disk file changed. These records refer to the reviewed revision."))}</div>` : ""}
      </section>`;
    }
    return `
      <section class="rev-card rev-summary">
        ${header}
        <div class="rev-status-axes">
          <span>${esc(txt("提案", "Proposal"))} <b>${esc(labelOf(gate.proposal_status_label, gate.proposal_status))}</b></span>
          <span>${esc(txt("基线", "Baseline"))} <b class="${pillClassForBaseline(gate.baseline_status)}">${esc(labelOf(gate.baseline_status_label, gate.baseline_status))}</b></span>
          <span>${esc(txt("检查通过", "Checks passed"))} <b class="${checksTone}">${checks.length ? passCount + "/" + checks.length : esc(txt("未运行", "Not run"))}</b></span>
          <span>${esc(txt("证据", "Evidence"))} <b class="${pillClassForEvidence(gate.evidence_status)}">${esc(labelOf(gate.evidence_status_label, gate.evidence_status))}</b></span>
        </div>
        ${first ? `<div class="rev-reasons-box ${blocked ? "is-blocked" : ""}" role="status">
          <div class="rev-first-reason">${ico(blocked ? "alert-triangle" : "clock", 14)}<span>${esc(first)}</span></div>
          ${remaining ? `<details><summary>${esc(txt(`另有 ${reasons.length - 1} 项待处理`, `Show ${reasons.length - 1} more`))}</summary><ul>${remaining}</ul></details>` : ""}
        </div>` : ""}
        <div id="rev-preflight" aria-live="polite" hidden></div>
        <div class="pa-jump-note" role="status"></div>
        <div class="rev-action-bar">
          <button type="button" class="rev-btn" id="btn-rev-run-checks" ${disabled}>
            ${ico("refresh-cw", 13)} ${esc(state.busyAction === "check" ? txt("检查中…", "Checking…") : txt("静态检查", "Run checks"))}
          </button>
          ${hasTestCommand ? `
            <button type="button" class="rev-btn" id="btn-rev-project-tests" ${disabled} title="${esc(JSON.stringify(testCommand))}">
              ${ico("play", 13)} ${esc(state.busyAction === "project-tests" ? txt("项目测试运行中…", "Running tests…") : txt("项目测试", "Run project tests"))}
            </button>` : ""}
          ${isJson ? `<button type="button" class="rev-btn" id="btn-rev-compute-qc" ${disabled}>${ico("activity", 13)} ${esc(txt("计算 QC 预览", "Compute QC preview"))}</button>` : ""}
          ${gate.baseline_status === "CONFLICT" ? `<button type="button" class="rev-btn rev-btn-primary" id="btn-rev-rebase" ${disabled}>${ico("git-branch", 13)} ${esc(txt("基于磁盘重建", "Rebase on disk"))}</button>` : ""}
          ${!gate.can_apply ? `<button type="button" class="rev-btn ${blocked ? "" : "rev-btn-primary"}" id="btn-rev-quick-approve" ${state.busyAction || !canApprove || blocked ? "disabled" : ""} title="${esc(blocked ? first : txt("仅批准当前修订，文件不会自动写入", "Approve only this revision. The file will not be written."))}">
            ${ico("check-circle", 13)} ${esc(txt(`批准 r${rev.revision}`, `Approve r${rev.revision}`))}
          </button>` : ""}
          <button type="button" class="rev-btn ${gate.can_apply ? "rev-btn-primary" : ""}" id="btn-rev-apply" ${state.busyAction || !gate.can_apply ? "disabled" : ""} title="${esc(gate.can_apply ? txt("重新核验并写入文件", "Verify and write the file") : first)}">
            ${ico("save", 13)} ${esc(state.busyAction === "apply" ? txt("写入中…", "Applying…") : txt("应用变更", "Apply changes"))}
          </button>
        </div>
      </section>
    `;
  }

  function renderSubTabs() {
    const d = state.detail;
    const tabs = [
      { id: "overview", icon: "compass", label: txt("概览", "Overview") },
      { id: "changes", icon: "git-compare", label: `${txt("变化", "Changes")} (${(d.revision.change_groups || []).length})` },
      { id: "evidence", icon: "shield-check", label: `${txt("证据", "Evidence")} (${(d.checks || []).length})` },
      { id: "history", icon: "clock", label: `${txt("决定与历史", "Decisions & History")} (${(d.decisions || []).length + (d.receipts || []).length})` },
    ];
    return `
      <div class="rev-subtabs" role="tablist" aria-label="${esc(txt("提案详情", "Proposal review views"))}">
        ${tabs
          .map(
            (t) => `
          <button type="button" class="rev-subtab ${state.activeSubTab === t.id ? "active" : ""}" role="tab" id="rev-tab-${t.id}" tabindex="${state.activeSubTab === t.id ? 0 : -1}" aria-controls="rev-current-panel" aria-selected="${state.activeSubTab === t.id ? "true" : "false"}" data-rev-subtab="${t.id}">
            ${ico(t.icon, 14)} <span>${esc(t.label)}</span>
          </button>`
          )
          .join("")}
      </div>
    `;
  }

  function renderOverviewView() {
    const d = state.detail;
    const p = d.proposal;
    const rev = d.revision;
    const polRec = d.policy;
    const pol = polRec.policy || {};
    const gate = d.gate;
    const facts = d.result_facts || {};
    const authEval = gate.authorization_eval || {};
    const caps = state.capabilities || {};

    const digestRows = [
      ["proposal_id / revision", `${p.proposal_id} (rev ${rev.revision})`],
      ["base_digest (SHA-256)", rev.base_digest],
      ["candidate_digest (SHA-256)", rev.candidate_digest],
      ...(rev.candidate_canonical_digest ? [["candidate_canonical_digest (JSON)", rev.candidate_canonical_digest]] : []),
      ["policy_digest", polRec.policy_digest],
      ["required_evidence_digest", rev.required_evidence_digest || "(none)"],
      ["binding_digest", rev.binding_digest],
    ];

    return `
      <div class="rev-grid-2">
        <div class="rev-card">
          <div class="rev-card-title" style="margin-bottom:8px;">${ico("target", 14)} ${esc(txt("修改范围与有效策略（与界面折叠/模型上下文分离）", "Change Scope & Effective Policy"))}</div>
          <div style="display:flex;flex-direction:column;gap:6px;font-size:12.5px;">
            <div><strong>${esc(txt("审查模板：", "Template: "))}</strong><code>${esc(polRec.template_kind)}</code> (policy v${polRec.version})</div>
            <div><strong>${esc(txt("严格范围控制：", "Strict Scope: "))}</strong>${pol.strict_scope ? esc(txt("开启（越界即禁止）", "Enabled (out-of-scope blocked)")) : esc(txt("宽松（越界需人工确认）", "Relaxed (needs review)"))}</div>
            <div><strong>${esc(txt("任务级授权：", "Task Auth: "))}</strong>${authEval.present ? `${esc(authEval.title || "")} [${esc(authEval.operation)}] — ${esc(authEval.reason)}` : esc(txt("未绑定（需逐修订人工批准）", "None (requires per-revision approval)"))}</div>
            <div><strong>${esc(txt("策略变更状态：", "Policy Sync: "))}</strong>${gate.policy_changed ? `<span class="rev-pill rev-pill-warn">${esc(txt("已变更，需重新检查", "Changed, re-check required"))}</span>` : `<span class="rev-pill rev-pill-ok">${esc(txt("与当前检查一致", "Synced"))}</span>`}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
              <button type="button" class="rev-btn rev-btn-xs" data-toggle-policy="strict_scope">${esc(pol.strict_scope ? txt("切为宽松范围策略", "Relax Strict Scope") : txt("启用严格范围策略", "Enable Strict Scope"))}</button>
              ${p.content_kind === "python_source" ? `<button type="button" class="rev-btn rev-btn-xs" data-toggle-policy="require_tests">${esc(pol.require_tests ? txt("取消强制测试要求", "Unrequire Tests") : txt("策略要求执行测试", "Require Tests"))}</button>` : ""}
              <button type="button" class="rev-btn rev-btn-xs" id="btn-overview-open-auth">${esc(txt("管理任务授权", "Manage Auth"))}</button>
            </div>
            ${p.content_kind !== "json_config" ? `
              <details>
                <summary>${esc(txt("配置项目测试命令", "Configure project test command"))}</summary>
                <form id="rev-test-command-form" class="rev-field">
                  <label for="rev-test-command">${esc(txt("命令与参数（JSON 字符串数组）", "Command and arguments (JSON string array)"))}</label>
                  <input id="rev-test-command" class="rev-input rev-mono" value="${esc(JSON.stringify(pol.test_command || []))}" placeholder='["python3","-m","unittest"]' spellcheck="false" />
                  <small class="rev-muted">${esc(txt("留空可清除命令。更改命令后需要重新审查。", "Leave empty to clear. Changing the command requires a new review."))}</small>
                  <button type="submit" class="rev-btn rev-btn-xs" ${state.busyAction ? "disabled" : ""}>${esc(txt("保存命令", "Save command"))}</button>
                </form>
              </details>
            ` : ""}
          </div>
        </div>

        <div class="rev-card">
          <div class="rev-card-title" style="margin-bottom:8px;">${ico("info", 14)} ${esc(txt("操作与结果事实状态", "Execution & Result Facts"))}</div>
          <div style="display:flex;flex-direction:column;gap:7px;font-size:12.5px;">
            <div><span class="rev-pill ${facts.config_applied ? "rev-pill-ok" : "rev-pill-neutral"}">${esc(facts.config_applied ? txt("目标文件已应用", "Target File Applied") : txt("目标文件尚未应用", "Target File Not Applied"))}</span></div>
            <div><span class="rev-pill ${facts.preview_computed ? "rev-pill-ok" : "rev-pill-neutral"}">${esc(facts.preview_computed ? txt("结果预览已计算并有效", "Result Preview Computed & Valid") : txt("尚未计算有效结果预览", "No Valid Result Preview Yet"))}</span></div>
            <div><span class="rev-pill rev-pill-warn">${esc(txt("外部分析未运行", "External Analysis Not Run"))}</span></div>
            <div class="rev-muted">${esc(isEn() ? facts.downstream_status_en : facts.downstream_status_zh)}</div>
            ${p.metadata && p.metadata.subsequent_edits_detected ? `<div class="rev-banner rev-banner-warn">${esc(txt("回退提示：原文件在应用后又经历了后续修改，请在「变化」页核对完整差异。", "Revert notice: subsequent edits exist on disk; inspect Changes before applying."))}</div>` : ""}
          </div>
        </div>
      </div>

      <details class="rev-details">
        <summary>${esc(txt("展开技术细节：完整 SHA-256 摘要、绑定指纹、检查器版本与覆盖边界", "Technical details: Full SHA-256 digests, binding hash, checker versions & coverage"))}</summary>
        <div style="margin-top:8px;">
          ${digestRows
            .map(
              ([k, v]) => `
            <div class="rev-digest-row">
              <span class="rev-muted">${esc(k)}</span>
              <span class="rev-mono" style="flex:1;text-align:right;margin:0 8px;">${esc(v)}</span>
              <button type="button" class="rev-btn rev-btn-xs" data-copy-text="${esc(v)}">${ico("copy", 11)} ${esc(txt("复制", "Copy"))}</button>
            </div>`
            )
            .join("")}
        </div>
        ${
          caps.coverage
            ? `<div style="margin-top:12px;">
                <div style="font-size:12px;font-weight:600;margin-bottom:6px;">${esc(txt("内置检查覆盖范围声明", "Built-in Checker Coverage"))}</div>
                <div class="rev-table-wrap">
                  <table class="rev-table">
                    <thead><tr><th>${esc(txt("内容类型", "Content"))}</th><th>${esc(txt("差异视图", "Diff"))}</th><th>${esc(txt("语法检查", "Syntax Check"))}</th><th>${esc(txt("规则与范围", "Scope & Constraints"))}</th></tr></thead>
                    <tbody>
                      ${caps.coverage.map((c) => `<tr><td><strong>${esc(c.language)}</strong></td><td>${esc(c.diff)}</td><td>${esc(c.syntax_check)}</td><td>${esc(c.constraint_check)}</td></tr>`).join("")}
                    </tbody>
                  </table>
                </div>
              </div>`
            : ""
        }
      </details>
    `;
  }

  function renderRebaseConflicts(merge) {
    const show = (text) => text === null ? txt("（无此字段）", "(missing key)") : text || txt("（空）", "(empty)");
    const rows = merge.conflicts.map((conflict, i) => `
      <fieldset class="rev-card">
        <legend class="rev-mono">${esc(conflict.location)}</legend>
        <div class="rev-grid-3">
          <div class="rev-muted">${esc(txt("原始基线", "Original"))}<pre class="rev-error-pre">${esc(show(conflict.base))}</pre></div>
          ${["disk", "candidate"].map(side => `
            <div>
              <label><input type="radio" name="rebase-${i}" data-rebase-choice="${i}" value="${side}"
                ${merge.choices[i] === side ? "checked" : ""} ${state.busyAction ? "disabled" : ""}>
                ${esc(side === "disk" ? txt("保留磁盘内容", "Keep disk") : txt("采用候选内容", "Use candidate"))}
              </label>
              <pre class="rev-error-pre">${esc(show(conflict[side]))}</pre>
            </div>`).join("")}
        </div>
      </fieldset>`).join("");
    return `${rows}<div class="rev-action-bar">
      <button type="button" class="rev-btn rev-btn-primary" id="btn-resolve-rebase" ${state.busyAction || !merge.choices.every(Boolean) ? "disabled" : ""}>
        ${esc(txt("合并为新修订（不写入磁盘）", "Merge into new revision (no disk write)"))}
      </button>
      <button type="button" class="rev-btn" id="btn-cancel-rebase" ${state.busyAction ? "disabled" : ""}>${esc(txt("取消", "Cancel"))}</button>
    </div>`;
  }

  function renderChangesView() {
    if (state.rebaseMerge) return renderRebaseConflicts(state.rebaseMerge);
    const d = state.detail;
    const p = d.proposal;
    const rev = d.revision;
    const gate = d.gate;
    const diffPayload = rev.diff_payload || {};
    const groups = rev.change_groups || [];
    const comparison = window.VibeReviewCompare?.render(d, Boolean(isEn())) || "";
    const impact = p.content_kind === "python_source" && d.impact
      ? window.VibeReviewImpact?.render(d.impact, Boolean(isEn()), d) || "" : "";

    // 1. 基线冲突三方对照面板 (A06)
    let conflictHtml = "";
    if (gate.baseline_status === "CONFLICT") {
      conflictHtml = `
        <div class="rev-card" style="border-color:rgba(239,68,68,0.45);">
          <div class="rev-card-head">
            <div class="rev-card-title" style="color:#b91c1c;">${ico("alert-triangle", 15)} ${esc(txt("基线冲突：磁盘文件已在外部发生变化（不会静默覆盖）", "Baseline Conflict: Disk File Changed Externally"))}</div>
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" id="btn-changes-rebase">${esc(txt("基于当前磁盘重建提案", "Rebase Proposal on Current Disk"))}</button>
          </div>
          <div class="rev-grid-3">
            <div><div class="rev-muted">${esc(txt("旧基线", "Old Baseline"))} (${esc(shortDigest(rev.base_digest))})</div><pre class="rev-error-pre">${esc(d.base_text)}</pre></div>
            <div><div class="rev-muted">${esc(txt("当前磁盘文件", "Current Disk"))} (${esc(shortDigest(gate.current_disk_digest))})</div><pre class="rev-error-pre">${esc(gate.current_disk_text)}</pre></div>
            <div><div class="rev-muted">${esc(txt("提案候选稿", "Proposal Candidate"))} (${esc(shortDigest(rev.candidate_digest))})</div><pre class="rev-error-pre">${esc(d.candidate_text)}</pre></div>
          </div>
        </div>
      `;
    }

    // 2. JSON 参数视图 (Stage C — 字段级 Diff + 结构化编辑 + 原文 Diff)
    if (p.content_kind === "json_config") {
      const fdiffs = diffPayload.field_diffs || [];
      const unmod = diffPayload.unmodified_fields || [];
      const fieldDiffRows = fdiffs.length
        ? fdiffs
            .map(
              (fd) => `
            <tr>
              <td class="rev-mono"><strong>${esc(fd.path)}</strong></td>
              <td><span class="rev-pill ${fd.op === "removed" ? "rev-pill-block" : fd.op === "added" ? "rev-pill-ok" : "rev-pill-info"}">${esc(fd.op)}</span></td>
              <td class="rev-mono">${esc(JSON.stringify(fd.old_value))} <span class="rev-muted">(${esc(fd.old_type)})</span></td>
              <td class="rev-mono"><strong>${esc(JSON.stringify(fd.new_value))}</strong> <span class="rev-muted">(${esc(fd.new_type)})</span></td>
              <td>${esc(fd.unit || "-")} ${fd.operator ? `<code>${esc(fd.operator)}</code>` : ""}</td>
              <td>
                ${fd.analysis_meaning_change ? `<span class="rev-pill rev-pill-warn">${esc(txt("分析含义变更", "Analytical Impact"))}</span>` : ""}
                <div class="rev-muted">${esc(isEn() ? fd.description_en || fd.description_zh : fd.description_zh)}</div>
              </td>
            </tr>`
            )
            .join("")
        : `<tr><td colspan="6" class="rev-muted">${esc(diffPayload.candidate_parse_error || txt("无结构化字段差异（或候选 JSON 存在语法/重复键错误）", "No structured field differences (or candidate JSON is invalid)"))}</td></tr>`;

      const editInputs = renderJsonFields("revise", state.reviseJsonForm);

      return `
        ${conflictHtml}
        <div class="rev-card">
          <div class="rev-card-head">
            <div class="rev-card-title">${ico("braces", 14)} ${esc(txt("JSON 结构化字段差异", "Structured JSON Field Diff"))}</div>
            <span class="rev-muted">${esc(isEn() ? diffPayload.schema_title_en || "" : diffPayload.schema_title_zh || "")}</span>
          </div>
          ${diffPayload.candidate_parse_error ? `<div class="rev-banner rev-banner-err" style="margin-bottom:10px;">${esc(diffPayload.candidate_parse_error)}</div>` : ""}
          <div class="rev-table-wrap">
            <table class="rev-table">
              <thead>
                <tr>
                  <th>${esc(txt("字段路径", "Field Path"))}</th>
                  <th>${esc(txt("变化", "Op"))}</th>
                  <th>${esc(txt("旧值 (类型)", "Old Value (Type)"))}</th>
                  <th>${esc(txt("新值 (类型)", "New Value (Type)"))}</th>
                  <th>${esc(txt("单位 / 规则", "Unit / Rule"))}</th>
                  <th>${esc(txt("说明", "Description"))}</th>
                </tr>
              </thead>
              <tbody>${fieldDiffRows}</tbody>
            </table>
          </div>
          ${
            unmod.length
              ? `<div class="rev-muted" style="margin-top:8px;">${esc(txt("未修改字段（值严格保持不变）：", "Unmodified fields preserved: "))}${unmod.map((u) => `<code>${esc(u.path)}=${esc(JSON.stringify(u.value))}</code>`).join(" · ")}</div>`
              : ""
          }
        </div>

        <div class="rev-card">
          <div class="rev-card-head">
            <div class="rev-card-title">${ico("edit", 14)} ${esc(txt("修改参数生成新修订（提交后自动使旧检查与旧预览过期）", "Edit Parameters to Create New Revision (Invalidates Old Preview)"))}</div>
            <button type="button" class="rev-btn rev-btn-xs" id="btn-toggle-revise-raw">${esc(state.reviseEditorOpen ? txt("切回字段表单", "Field Form") : txt("编辑原始 JSON 文本", "Edit Raw JSON"))}</button>
          </div>
          ${
            !state.reviseEditorOpen && editInputs
              ? `<div class="rev-form-grid">${editInputs}</div>
                 <div class="rev-action-bar" style="margin-top:10px;">
                   <button type="button" class="rev-btn rev-btn-primary" id="btn-submit-json-revise" ${state.busyAction ? "disabled" : ""}>${esc(txt("生成新修订 (rev " + (rev.revision + 1) + ")", "Create Revision " + (rev.revision + 1)))}</button>
                 </div>`
              : `<textarea id="rev-revise-textarea" class="rev-textarea">${esc(state.reviseDraftText)}</textarea>
                 <div class="rev-action-bar" style="margin-top:10px;">
                   <button type="button" class="rev-btn rev-btn-primary" id="btn-submit-raw-revise" ${state.busyAction ? "disabled" : ""}>${esc(txt("提交候选文本生成新修订", "Submit Candidate Revision"))}</button>
                 </div>`
          }
        </div>

        ${comparison}
        <details class="rev-details">
          <summary>${esc(txt("查看 JSON 统一差异", "Unified JSON diff"))}</summary>
          <div style="margin-top:8px;">${renderUnifiedDiffBox(diffPayload.diff_lines || [])}</div>
        </details>
      `;
    }

    // 3. 源码视图 (Stage B — 修改组部分接受 + 行级 Diff + 修订候选)
    const hasProtectedTouch = groups.some((g) => g.touches_protected || g.touches_protocol_marker);
    const groupsHtml = groups.length
      ? groups
          .map((g) => {
            const checked = state.checkedGroupIds.has(g.group_id);
            const badges = [];
            if (g.baseline_tag && g.baseline_tag !== "UNMARKED") {
              badges.push(`<span class="rev-pill ${g.touches_protected ? "rev-pill-block" : "rev-pill-info"}">@AI:${esc(g.baseline_tag)}</span>`);
            }
            if (g.out_of_scope) badges.push(`<span class="rev-pill rev-pill-block">${esc(txt("超出范围", "Out of Scope"))}</span>`);
            if (g.touches_protocol_marker) badges.push(`<span class="rev-pill rev-pill-block">${esc(txt("改动协议标记", "Protocol Tag Edited"))}</span>`);
            if (g.dependencies && g.dependencies.length) badges.push(`<span class="rev-pill rev-pill-warn">${esc(txt("有组内依赖", "Has Dependencies"))}</span>`);
            return `
              <div class="rev-group-item ${g.touches_protected || g.out_of_scope ? "is-protected" : ""}">
                <label class="rev-group-left" style="cursor:pointer;">
                  <input type="checkbox" data-group-checkbox="${esc(g.group_id)}" ${checked ? "checked" : ""} />
                  <div>
                    <div><strong>${esc(g.label)}</strong> <span class="rev-muted rev-mono">L${g.base_line_range[0]}-L${g.base_line_range[1]}</span></div>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;">${badges.join("")}</div>
                  </div>
                </label>
                <button type="button" class="rev-btn rev-btn-xs" data-jump-file="${esc(p.target_path)}" data-jump-mode="blocks">${esc(txt("定位块", "Locate"))}</button>
              </div>
            `;
          })
          .join("")
      : `<div class="rev-muted">${esc(txt("当前候选与基线无源码差异。", "No source changes vs baseline."))}</div>`;

    return `
      ${conflictHtml}
      ${impact}
      ${comparison}
      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("layers", 14)} ${esc(txt("独立修改组（部分接受 / 恢复保护区将生成新修订并重新检查）", "Change Groups (Partial Accept Creates New Revision)"))}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${hasProtectedTouch ? `<button type="button" class="rev-btn rev-btn-xs" id="btn-rev-restore-protected">${ico("shield", 12)} ${esc(txt("一键恢复保护区", "Restore Protected"))}</button>` : ""}
            ${groups.length ? `<button type="button" class="rev-btn rev-btn-primary rev-btn-xs" id="btn-rev-apply-groups">${esc(txt("按勾选生成新修订", "Create Revision from Selection"))}</button>` : ""}
          </div>
        </div>
        ${diffPayload.strict_function_scope_note ? `<div class="rev-muted" style="margin-bottom:8px;">${esc(diffPayload.strict_function_scope_note)}</div>` : ""}
        <div class="rev-group-list">${groupsHtml}</div>
      </div>

      <details class="rev-details" ${comparison ? "" : "open"}>
        <summary>${esc(txt("查看统一差异", "Unified diff"))}</summary>
        ${renderUnifiedDiffBox(diffPayload.diff_lines || [])}
      </details>

      <details class="rev-details" ${state.reviseEditorOpen ? "open" : ""}>
        <summary>${esc(txt("直接修订候选源码并生成新修订", "Edit Candidate Source for New Revision"))}</summary>
        <div style="margin-top:8px;">
          <textarea id="rev-revise-textarea" class="rev-textarea">${esc(state.reviseDraftText)}</textarea>
          <div class="rev-action-bar" style="margin-top:8px;">
            <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" id="btn-submit-raw-revise" ${state.busyAction ? "disabled" : ""}>${esc(txt("提交为新修订", "Submit New Revision"))}</button>
          </div>
        </div>
      </details>
    `;
  }

  function renderUnifiedDiffBox(diffLines) {
    if (!diffLines || !diffLines.length) {
      return `<div class="rev-muted" style="padding:10px;">${esc(txt("无行级差异。", "No line differences."))}</div>`;
    }
    return `
      <div class="rev-diff-box">
        ${diffLines
          .map((dl) => {
            const raw = String(dl.text || "");
            const gutter = dl.type === "add" ? "+" : dl.type === "del" ? "-" : dl.type === "hunk" ? "@" : " ";
            const code = (dl.type === "add" || dl.type === "del" || dl.type === "ctx") && raw.length > 0 ? raw.slice(1) : raw;
            return `<div class="rev-diff-row diff-${esc(dl.type)} ${dl.in_lock ? "diff-in-lock" : ""}">
              <span class="rev-diff-ln">${dl.orig_line != null ? dl.orig_line : ""}</span>
              <span class="rev-diff-ln">${dl.cand_line != null ? dl.cand_line : ""}</span>
              <span>${gutter}</span>
              <span>${esc(code)}</span>
            </div>`;
          })
          .join("")}
      </div>
    `;
  }

  function qcReferenceHtml(check) {
    if (!check) return "";
    const labels = {
      VERIFIED: txt(`与独立 R / Matrix 参考清单一致，逐一核对了 ${check.compared_cells} 个细胞。`,
                    `Matched the precomputed R / Matrix reference for all ${check.compared_cells} cells.`),
      NOT_APPLICABLE: txt("当前阈值或配置不适用随附的 R 参考清单。", "This configuration differs from the preset covered by the R reference."),
      INPUT_CHANGED: txt("指标文件与公开参考版本不同。", "The input metrics differ from the public reference version."),
      REFERENCE_UNAVAILABLE: txt("R 参考文件缺失或未通过完整性检查。", "The R reference is missing or failed its integrity check."),
      MISMATCH: txt(`与独立 R 参考清单上 ${check.mismatch_count} 个细胞的判定不一致。`,
                    `Outcomes differ from the R reference for ${check.mismatch_count} cells.`),
    };
    const severity = check.status === "VERIFIED" ? "ok" : check.status === "NOT_APPLICABLE" ? "info" : "warn";
    return `<div class="rev-banner rev-banner-${severity}" style="margin-bottom:8px;">
      <span>${check.metrics_match ? "<strong>10x Genomics PBMC3K</strong> · " : ""}${esc(labels[check.status] || check.status)}</span></div>`;
  }

  function qcReasonText(reasons, config) {
    const descriptions = {
      n_features_below_min: `n_features < ${config.min_features}`,
      mito_pct_above_max: `mito_pct > ${config.max_mito_pct}%`,
      missing_n_features: txt("缺少 n_features", "Missing n_features"),
      missing_mito_pct: txt("缺少 mito_pct", "Missing mito_pct"),
    };
    return (reasons || []).map((reason) => descriptions[reason] || reason).join(", ");
  }

  function qcMetricText(row, key) {
    const suffix = key === "mito_pct" ? "%" : "";
    const value = (metrics) => metrics[key] == null ? txt("缺失", "Missing") : String(metrics[key]) + suffix;
    if (row.baseline_metrics && row.baseline_metrics[key] !== row[key]) {
      return value(row.baseline_metrics) + " → " + value(row);
    }
    return value(row);
  }

  function qcChangeCsv(evidence, transition) {
    const pv = evidence.artifact;
    const sameInput = pv.input_digest === pv.baseline_input_digest;
    const lines = [["dataset_id", "sample_id", "cell_id", "transition", "baseline_n_features", "baseline_mito_pct",
      "candidate_n_features", "candidate_mito_pct", "baseline_reasons", "candidate_reasons", "baseline_min_features",
      "candidate_min_features", "baseline_max_mito_pct", "candidate_max_mito_pct", "evidence_id", "revision", "evidence_status",
      "input_sha256", "baseline_input_sha256", "reference_status", "reference_sha256"]];
    for (const r of pv.records) {
      if (r.transition !== transition) continue;
      const baseline = r.baseline_metrics || (sameInput ? r : {});
      lines.push([r.identity.dataset_id, r.identity.sample_id, r.identity.cell_id, r.transition,
        baseline.n_features, baseline.mito_pct, r.n_features, r.mito_pct,
        r.baseline_reasons.join("|"), r.candidate_reasons.join("|"), pv.baseline_config.min_features, pv.candidate_config.min_features,
        pv.baseline_config.max_mito_pct, pv.candidate_config.max_mito_pct, evidence.evidence_id, evidence.revision, evidence.validity_status,
        pv.input_digest, pv.baseline_input_digest, pv.reference_check && pv.reference_check.status,
        pv.reference_check && pv.reference_check.reference_digest]);
    }
    const field = (v) => {
      const text = v == null ? "" : String(v);
      return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    };
    return lines.map((row) => row.map(field).join(",")).join("\r\n") + "\r\n";
  }

  function renderEvidenceView() {
    const d = state.detail;
    const p = d.proposal;
    const checks = d.checks || [];
    const evidences = d.evidence || [];
    const observations = d.observations || [];

    // 1. 机器检查表
    const checkRows = checks.length
      ? checks
          .map((c) => {
            const canWaive = c.waivable && (c.handling === "NEEDS_REVIEW" || c.handling === "BLOCKED");
            return `
              <tr>
                <td><strong>${esc(c.checker_id)}</strong><div class="rev-muted rev-mono">v${esc(c.checker_version)}</div></td>
                <td><span class="rev-pill ${pillClassForCheck(c.status)}">${esc(labelOf(c.status_label, c.status))}</span></td>
                <td><span class="rev-pill ${c.handling === "BLOCKED" ? "rev-pill-block" : c.handling === "NEEDS_REVIEW" ? "rev-pill-warn" : "rev-pill-neutral"}">${esc(labelOf(c.handling_label, c.handling))}</span></td>
                <td>
                  <div>${esc(isEn() ? c.summary_en || c.summary_zh : c.summary_zh)}</div>
                  <div class="rev-muted">${esc(c.scope_desc || "")}</div>
                  ${c.output_text ? `<pre class="rev-error-pre">${esc(c.output_text)}</pre>` : ""}
                </td>
                <td>
                  ${canWaive ? `<button type="button" class="rev-btn rev-btn-xs" data-waive-check="${esc(c.checker_id)}">${esc(txt("记录例外", "Waive"))}</button>` : `<span class="rev-muted">${c.waivable ? esc(txt("可豁免", "Waivable")) : esc(txt("不可绕过", "Mandatory"))}</span>`}
                </td>
              </tr>`;
          })
          .join("")
      : `<tr><td colspan="5" class="rev-muted">${esc(txt("当前修订尚未执行机器检查，请点击上方「运行静态检查」。", "No checks run on current revision yet."))}</td></tr>`;

    // 2. QC 结果证据面板（精确集合代数 + 按样本统计 + 完整记录表）
    let qcPanelHtml = "";
    if (p.content_kind === "json_config" || evidences.length > 0) {
      const latestQc = evidences.find((e) => e.evidence_type === "qc_preview");
      const pv = latestQc && latestQc.artifact ? latestQc.artifact : null;

      let pvBody = "";
      if (latestQc && pv && pv.ok) {
        const tot = pv.totals || {};
        const setCards = [
          ["baseline_retained", tot.baseline_retained_count, txt("基线保留 A", "Baseline A")],
          ["candidate_retained", tot.candidate_retained_count, txt("候选保留 B", "Candidate B")],
          ["always_retained", tot.always_retained_count, txt("一直保留 A∩B", "Always Kept A∩B")],
          ["newly_excluded", tot.newly_excluded_count, txt("新增排除 A\\B", "Newly Excluded A\\B")],
          ["newly_retained", tot.newly_retained_count, txt("新增保留 B\\A", "Newly Kept B\\A")],
          ["always_excluded", tot.always_excluded_count, txt("一直排除 U\\(A∪B)", "Always Excluded")],
        ];

        const filteredRecords = (pv.records || []).filter((r) => {
          if (state.qcFilterSample !== "all" && r.identity.sample_id !== state.qcFilterSample) return false;
          if (state.qcFilterTransition === "baseline_retained") return r.baseline_passed;
          if (state.qcFilterTransition === "candidate_retained") return r.candidate_passed;
          if (state.qcFilterTransition === "changed") return r.transition === "newly_retained" || r.transition === "newly_excluded";
          return state.qcFilterTransition === "all" || r.transition === state.qcFilterTransition;
        });

        const pageSize = 50;
        const pageCount = Math.ceil(filteredRecords.length / pageSize);
        const page = Math.min(state.qcPage, Math.max(0, pageCount - 1));
        const pageRecords = filteredRecords.slice(page * pageSize, (page + 1) * pageSize);
        const baseConfig = pv.baseline_config;
        const candidateConfig = pv.candidate_config;
        const transZh = {
          always_retained: txt("一直保留", "Always Kept"),
          newly_excluded: txt("新增排除", "Newly Excluded"),
          newly_retained: txt("新增保留", "Newly Retained"),
          always_excluded: txt("一直排除", "Always Excluded"),
        };

        pvBody = `
          ${pv.is_synthetic_fixture ? `<div class="rev-banner rev-banner-warn" style="margin-bottom:10px;"><span>${ico("alert-triangle", 14)} ${esc(isEn() ? pv.fixture_notice_en : pv.fixture_notice_zh)}</span></div>` : ""}
          ${qcReferenceHtml(pv.reference_check)}
          ${pv.reference_check && pv.reference_check.metrics_match ? `<details class="rev-details" style="margin-bottom:8px;">
            <summary>${esc(txt("数据来源与文件摘要", "Data source & file digests"))}</summary>
            ${/^https:\/\//.test(pv.reference_check.source_url || "") ? `<a href="${esc(pv.reference_check.source_url)}" target="_blank" rel="noopener noreferrer">10x Genomics · PBMC3K</a>` : ""}
            <div>QC CSV · SHA-256 <code>${esc(pv.input_digest)}</code></div>
            ${pv.reference_check.reference_digest ? `<div>R / Matrix CSV · SHA-256 <code>${esc(pv.reference_check.reference_digest)}</code></div>` : ""}
          </details>` : ""}
          ${tot.same_count_different_objects ? `<div class="rev-banner rev-banner-info" style="margin-bottom:10px;"><span>${ico("git-compare", 14)} <strong>${esc(txt("数量相同但对象不同：", "Same count, different objects: "))}</strong>${esc(txt("前后均保留 " + tot.candidate_retained_count + " 条，但精确对象集合发生了替换（新增保留 " + tot.newly_retained_count + "，新增排除 " + tot.newly_excluded_count + "）。", "Both retain " + tot.candidate_retained_count + " objects, yet object sets swapped."))}</span></div>` : ""}
          ${pv.universe && pv.universe.universe_changed ? `<div class="rev-banner rev-banner-warn" style="margin-bottom:10px;">${esc(txt("输入对象全集 (universe) 已变化：新增 " + pv.universe.added_objects.length + "，缺失 " + pv.universe.missing_objects.length, "Input universe changed"))}</div>` : ""}

          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
            <span class="rev-pill ${pillClassForEvidence(latestQc.validity_status)}">${esc(txt("证据状态：", "Validity: "))}${esc(labelOf(latestQc.validity_label, latestQc.validity_status))}</span>
            <span class="rev-pill rev-pill-neutral">${esc(pv.calculator_name)} v${esc(pv.calculator_version)}</span>
            <span class="rev-pill rev-pill-neutral">n_features ≥ ${esc(baseConfig.min_features)} → ${esc(candidateConfig.min_features)}</span>
            <span class="rev-pill rev-pill-neutral">mito_pct ≤ ${esc(baseConfig.max_mito_pct)}% → ${esc(candidateConfig.max_mito_pct)}%</span>
            <span class="rev-pill rev-pill-neutral">${esc(txt("完整全表评估 · 无抽样 · 原 CSV 只读", "Full table · No sampling · Read-only CSV"))}</span>
          </div>
          ${latestQc.validity_reasons && latestQc.validity_reasons.length ? `<div class="rev-banner rev-banner-err" style="margin-bottom:8px;">${esc(latestQc.validity_reasons.join("；"))}</div>` : ""}

          <div class="rev-set-cards">
            ${setCards
              .map(
                ([key, num, lbl]) => `
              <button type="button" class="rev-set-card ${state.qcFilterTransition === key ? "active" : ""}" data-qc-filter-trans="${key}">
                <span class="rev-set-num">${num != null ? num : 0}</span>
                <span class="rev-set-label">${esc(lbl)}</span>
              </button>`
              )
              .join("")}
          </div>

          <div style="margin:10px 0;">
            <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">${esc(txt("按样本统计（选择样本可筛选明细）", "Per-sample counts (select a sample to filter)"))}</div>
            <div class="rev-table-wrap">
              <table class="rev-table">
                <thead>
                  <tr>
                    <th>sample_id</th>
                    <th>${esc(txt("总数", "Total"))}</th>
                    <th>${esc(txt("基线保留", "Base Kept"))}</th>
                    <th>${esc(txt("候选保留", "Cand Kept"))}</th>
                    <th>${esc(txt("新增排除 A\\B", "Newly Excluded"))}</th>
                    <th>${esc(txt("新增保留 B\\A", "Newly Retained"))}</th>
                  </tr>
                </thead>
                <tbody>
                  ${(pv.per_sample || [])
                    .map(
                      (s) => `
                    <tr>
                      <td><button type="button" class="rev-btn rev-btn-xs" data-qc-filter-sample="${esc(s.sample_id)}" aria-pressed="${state.qcFilterSample === s.sample_id}">${esc(s.sample_id)}</button></td>
                      <td>${s.total}</td>
                      <td>${s.baseline_retained_count}</td>
                      <td>${s.candidate_retained_count}</td>
                      <td class="rev-mono">${esc(s.newly_excluded_count)}</td>
                      <td class="rev-mono">${esc(s.newly_retained_count)}</td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div class="rev-muted" style="margin:8px 0;">
            ${esc(isEn() ? pv.exclusion_reason_counts.note_en : pv.exclusion_reason_counts.note_zh)}
            (${esc(txt("候选原因计数：", "Candidate counts: "))}
            ${Object.entries(pv.exclusion_reason_counts.candidate || {}).map(([k, v]) => `<code>${esc(k)}=${v}</code>`).join(" · ")})
          </div>

          <div style="display:flex;justify-content:space-between;align-items:center;margin:10px 0 6px;flex-wrap:wrap;gap:6px;">
            <strong style="font-size:12.5px;">${esc(txt("细胞明细", "Cell decisions"))} · ${filteredRecords.length} / ${pv.records.length}</strong>
            <div style="display:flex;gap:6px;">
              <button type="button" class="rev-btn rev-btn-xs" data-qc-filter-trans="changed" aria-pressed="${state.qcFilterTransition === "changed"}">${esc(txt("只看去留变化", "Changed cells"))}</button>
              ${state.qcFilterSample !== "all" || state.qcFilterTransition !== "all" ? `<button type="button" class="rev-btn rev-btn-xs" id="btn-qc-clear-filters">${esc(txt("清除筛选", "Clear Filters"))}</button>` : ""}
            </div>
          </div>
          ${pv.baseline_input_digest !== pv.input_digest ? `<p class="rev-muted">${esc(txt("表中展示候选指标；有基线测量且数值发生变化时显示“基线 → 候选”。", "Metric columns show candidate values, with baseline → candidate when a different baseline value was recorded."))}</p>` : ""}
          <div class="rev-table-wrap">
            <table class="rev-table">
              <thead>
                <tr>
                  <th>(dataset_id, sample_id, cell_id)</th>
                  <th>n_features</th>
                  <th>mito_pct (%)</th>
                  <th>${esc(txt("基线判定", "Baseline"))}</th>
                  <th>${esc(txt("候选判定", "Candidate"))}</th>
                  <th>${esc(txt("集合变化", "Transition"))}</th>
                </tr>
              </thead>
              <tbody>
                ${pageRecords
                  .map(
                    (r) => `
                  <tr>
                    <td class="rev-mono"><strong>${esc(r.identity.label)}</strong></td>
                    <td class="rev-mono">${esc(qcMetricText(r, "n_features"))}</td>
                    <td class="rev-mono">${esc(qcMetricText(r, "mito_pct"))}</td>
                    <td><span class="rev-pill ${r.baseline_passed ? "rev-pill-ok" : "rev-pill-neutral"}">${r.baseline_passed ? esc(txt("保留", "Keep")) : esc(txt("排除", "Drop"))}</span> ${r.baseline_reasons.length ? `<span class="rev-muted">${esc(qcReasonText(r.baseline_reasons, baseConfig))}</span>` : ""}</td>
                    <td><span class="rev-pill ${r.candidate_passed ? "rev-pill-ok" : "rev-pill-neutral"}">${r.candidate_passed ? esc(txt("保留", "Keep")) : esc(txt("排除", "Drop"))}</span> ${r.candidate_reasons.length ? `<span class="rev-muted">${esc(qcReasonText(r.candidate_reasons, candidateConfig))}</span>` : ""}</td>
                    <td><span class="rev-pill ${r.transition === "newly_excluded" ? "rev-pill-block" : r.transition === "newly_retained" ? "rev-pill-info" : r.transition === "always_retained" ? "rev-pill-ok" : "rev-pill-neutral"}">${esc(transZh[r.transition] || r.transition)}</span></td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
          ${!pageRecords.length ? `<p class="rev-muted">${esc(txt("没有符合当前筛选的细胞。", "No cells match this filter."))}</p>` : ""}
          ${pageCount > 1 ? `<div class="rev-action-bar">
            <button type="button" class="rev-btn rev-btn-xs" data-qc-page="${page - 1}" ${page === 0 ? "disabled" : ""}>${esc(txt("上一页", "Previous"))}</button>
            <span class="rev-muted">${page + 1} / ${pageCount}</span>
            <button type="button" class="rev-btn rev-btn-xs" data-qc-page="${page + 1}" ${page + 1 === pageCount ? "disabled" : ""}>${esc(txt("下一页", "Next"))}</button></div>` : ""}
          <details class="rev-details" id="rev-qc-export" style="margin-top:10px;">
            <summary>${esc(txt("导出完整变化清单（CSV）", "Export full membership changes (CSV)"))}</summary>
            <div class="rev-action-bar" style="margin:8px 0;">
              <select class="rev-input" id="rev-qc-export-kind" aria-label="${esc(txt("完整清单", "Complete list"))}">
                <option value="newly_retained">${esc(txt("新增保留", "Newly retained"))} (${tot.newly_retained_count})</option>
                <option value="newly_excluded">${esc(txt("新增排除", "Newly excluded"))} (${tot.newly_excluded_count})</option>
              </select>
              <button type="button" class="rev-btn rev-btn-xs" id="btn-qc-copy-csv">${esc(txt("复制 CSV", "Copy CSV"))}</button>
              <button type="button" class="rev-btn rev-btn-xs" id="btn-qc-save-csv">${esc(txt("下载 CSV", "Download CSV"))}</button>
              <span class="rev-muted" aria-live="polite" id="rev-qc-export-status"></span>
            </div>
            <textarea class="rev-textarea rev-mono" id="rev-qc-export-content" rows="4" readonly aria-label="${esc(txt("完整 CSV 内容", "Full CSV contents"))}"></textarea>
          </details>
        `;
      } else if (latestQc) {
        pvBody = `
          ${qcReferenceHtml(pv && pv.reference_check)}
          <div class="rev-banner rev-banner-err">
            <div>
              <strong>${esc(txt("最近一次预览未通过或不可用：", "Latest preview failed or unavailable: "))}</strong>
              ${esc((latestQc.summary && latestQc.summary.error) || (latestQc.validity_reasons || []).join("；") || latestQc.artifact_error)}
            </div>
          </div>
        `;
      } else {
        pvBody = `<div class="rev-muted">${esc(txt("尚未计算结果预览。输入只读 CSV 路径后点击「计算预览」。", "No preview computed yet. Specify read-only CSV path and click Compute Preview."))}</div>`;
      }

      const evHistoryList =
        evidences.length > 0
          ? `<details class="rev-details" style="margin-top:10px;">
              <summary>${esc(txt(`证据版本历史 (${evidences.length} 条，旧预览不会被覆盖)`, `Evidence Version History (${evidences.length})`))} </summary>
              <div class="rev-table-wrap" style="margin-top:8px;">
                <table class="rev-table">
                  <thead><tr><th>ID</th><th>Rev</th><th>${esc(txt("状态", "Validity"))}</th><th>${esc(txt("输入文件 & 摘要", "Input & Digest"))}</th><th>${esc(txt("候选配置摘要", "Cand Config Digest"))}</th></tr></thead>
                  <tbody>
                    ${evidences
                      .map(
                        (e) => `
                      <tr>
                        <td class="rev-mono">${esc(e.evidence_id)}</td>
                        <td>r${e.revision}</td>
                        <td><span class="rev-pill ${pillClassForEvidence(e.validity_status)}">${esc(labelOf(e.validity_label, e.validity_status))}</span></td>
                        <td class="rev-mono">${esc(e.input_path)} (${esc(shortDigest(e.input_digest))})</td>
                        <td class="rev-mono">${esc(shortDigest(e.candidate_config_digest))}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>
            </details>`
          : "";

      qcPanelHtml = `
        <div class="rev-card">
          <div class="rev-card-head">
            <div class="rev-card-title">${ico("activity", 14)} ${esc(txt("确定性 QC 结果预览与对象集合证据", "Deterministic QC Result Evidence"))}</div>
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <input id="rev-qc-csv-input" class="rev-input rev-mono" style="width:290px;" value="${esc(state.qcCsvPathInput)}" placeholder="path/to/qc_metrics.csv" />
              <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" id="btn-evidence-compute-qc" ${state.busyAction ? "disabled" : ""}>${esc(txt("计算预览", "Compute Preview"))}</button>
            </div>
          </div>
          ${pvBody}
          ${evHistoryList}
        </div>
      `;
    }

    // 3. 结构化观察记录 (rule / human / model — 严禁无真实模型调用时标为 "AI 已审查")
    const obsHtml = observations.length
      ? observations
          .map(
            (o) => `
          <div class="rev-timeline-item">
            <div class="rev-timeline-top">
              <span class="rev-pill ${o.source_kind === "rule" ? "rev-pill-info" : o.source_kind === "human" ? "rev-pill-ok" : "rev-pill-warn"}">source: ${esc(o.source_kind)}</span>
              <span class="rev-muted">rev ${o.revision} · ${esc(formatTs(o.created_at))}</span>
            </div>
            ${(o.facts || []).map((f) => `<div style="font-size:12.5px;">• <strong>${esc(txt("事实", "Fact"))}:</strong> ${esc(f.text)} ${f.evidence_id ? `<code class="rev-muted">[${esc(f.evidence_id)}]</code>` : ""}</div>`).join("")}
            ${o.interpretation ? `<div style="font-size:12.5px;"><strong>${esc(txt("解释", "Interpretation"))}:</strong> ${esc(o.interpretation)}</div>` : ""}
            ${(o.uncertainties || []).map((u) => `<div class="rev-muted">⚠ ${esc(u)}</div>`).join("")}
          </div>`
          )
          .join("")
      : `<div class="rev-muted">${esc(txt("暂无观察记录。提示：未调用真实大模型时不会显示「AI 已审查」。", "No observations yet. Note: 'AI reviewed' is never shown without a real model call."))}</div>`;

    return `
      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("shield-check", 14)} ${esc(txt("逐项机器检查结果", "Structured Machine Checks"))}</div>
          <button type="button" class="rev-btn rev-btn-xs" id="btn-evidence-recheck" ${state.busyAction ? "disabled" : ""}>${ico("refresh-cw", 12)} ${esc(txt("重新运行静态检查", "Re-run static checks"))}</button>
        </div>
        <div class="rev-table-wrap">
          <table class="rev-table">
            <thead>
              <tr>
                <th>${esc(txt("检查器", "Checker"))}</th>
                <th>${esc(txt("状态", "Status"))}</th>
                <th>${esc(txt("策略处理", "Handling"))}</th>
                <th>${esc(txt("结论与输出", "Summary & Output"))}</th>
                <th>${esc(txt("例外", "Waiver"))}</th>
              </tr>
            </thead>
            <tbody>${checkRows}</tbody>
          </table>
        </div>
      </div>

      ${qcPanelHtml}

      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("eye", 14)} ${esc(txt("结构化观察记录（事实 / 解释 / 不确定性 · 不覆盖机器检查）", "Observations (Facts / Interpretation / Uncertainties)"))}</div>
        </div>
        <div class="rev-timeline" style="margin-bottom:10px;">${obsHtml}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <input id="rev-obs-input" class="rev-input" style="flex:1;min-width:220px;" value="${esc(state.obsText)}" placeholder="${esc(txt("添加人工观察或科研判断记录 (source=human)...", "Add manual human observation (source=human)..."))}" />
          <button type="button" class="rev-btn rev-btn-xs" id="btn-add-human-obs" ${state.busyAction ? "disabled" : ""}>${esc(txt("记录人工观察", "Record Human Note"))}</button>
        </div>
      </div>
    `;
  }

  function renderHistoryView() {
    const d = state.detail;
    const rev = d.revision;
    const closed = ["applied", "rejected"].includes(d.proposal.status);
    const decisions = d.decisions || [];
    const receipts = d.receipts || [];
    const allEvents = (state.historyData && state.historyData.events) || [];
    const allReceipts = (state.historyData && state.historyData.receipts) || [];
    const reconciled = (state.historyData && state.historyData.reconciled_operations) || [];

    const filterMap = {
      all: null,
      preview: ["preview_computed"],
      decision: ["decision_recorded", "authorization_granted", "authorization_revoked"],
      apply: ["apply_succeeded", "apply_blocked", "apply_conflict", "apply_failed", "apply_needs_verification"],
      human: ["human_edit_saved", "revert_proposal_created"],
      external: ["external_change_observed"],
    };
    const allowedTypes = filterMap[state.historyFilter];
    const filteredEvents = allowedTypes ? allEvents.filter((e) => allowedTypes.includes(e.event_type)) : allEvents;

    return `
      ${
        reconciled.length
          ? `<div class="rev-banner rev-banner-err">${ico("alert-triangle", 14)} ${esc(txt(`启动核查发现 ${reconciled.length} 条中断写入记录已标为「待核实 (needs_verification)」，请核对下方回执与实际磁盘文件。`, `${reconciled.length} interrupted write(s) marked needs_verification.`))}</div>`
          : ""
      }

      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("check-circle", 14)} ${esc(closed ? txt("决定记录", "Decision history") : txt(`记录 r${rev.revision} 的决定`, `Record a decision for r${rev.revision}`))}</div>
        </div>
        ${closed ? "" : `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <input id="rev-decision-reason" class="rev-input" style="flex:1;min-width:220px;" value="${esc(state.decisionReason)}" placeholder="${esc(txt("填写决定理由（批准 / 要求修改 / 拒绝）...", "Decision reason (approve / request changes / reject)..."))}" />
          <button type="button" class="rev-btn rev-btn-primary rev-btn-xs" data-record-decision="approved" ${state.busyAction || d.gate.policy_outcome === "BLOCKED" || d.gate.project_tests_stale ? "disabled" : ""}>${esc(txt("批准当前修订", "Approve"))}</button>
          <button type="button" class="rev-btn rev-btn-xs" data-record-decision="changes_requested" ${state.busyAction ? "disabled" : ""}>${esc(txt("要求修改", "Request Changes"))}</button>
          <button type="button" class="rev-btn rev-btn-xs rev-btn-danger" data-record-decision="rejected" ${state.busyAction ? "disabled" : ""}>${esc(txt("拒绝", "Reject"))}</button>
        </div>`}

        <div class="rev-table-wrap" style="margin-top:10px;">
          <table class="rev-table">
            <thead><tr><th>${esc(txt("决定", "Decision"))}</th><th>Rev</th><th>${esc(txt("是否适用当前修订", "Active"))}</th><th>${esc(txt("操作主体", "Actor"))}</th><th>${esc(txt("理由 & 绑定摘要", "Reason & Binding"))}</th></tr></thead>
            <tbody>
              ${
                decisions.length
                  ? decisions
                      .map(
                        (dec) => `
                      <tr>
                        <td><span class="rev-pill ${dec.decision === "approved" ? "rev-pill-ok" : dec.decision === "rejected" ? "rev-pill-block" : "rev-pill-warn"}">${esc(dec.decision)}</span></td>
                        <td>r${dec.revision}</td>
                        <td><span class="rev-pill ${dec.applies_to_current ? "rev-pill-ok" : "rev-pill-neutral"}">${esc(dec.applies_to_current ? txt("适用当前", "Current") : txt("已过期/旧版", "Superseded"))}</span></td>
                        <td class="rev-mono">${esc(formatActorLabel(dec.actor_kind))}</td>
                        <td><div>${esc(dec.reason || "-")}</div><div class="rev-muted rev-mono">${esc(shortDigest(dec.binding_digest))} · ${esc(formatTs(dec.created_at))}</div></td>
                      </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="5" class="rev-muted">${esc(txt("尚无修订决定记录。", "No decisions recorded yet."))}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("save", 14)} ${esc(txt("应用回执与冲突安全回退", "Apply Receipts & Conflict-Safe Revert"))}</div>
        </div>
        <div class="rev-table-wrap">
          <table class="rev-table">
            <thead><tr><th>Receipt</th><th>${esc(txt("文件 / 通道", "Target / Channel"))}</th><th>${esc(txt("状态", "Status"))}</th><th>${esc(txt("前后摘要", "Before → After"))}</th><th>${esc(txt("依据与回退", "Basis & Revert"))}</th></tr></thead>
            <tbody>
              ${
                (allReceipts.length ? allReceipts : receipts).length
                  ? (allReceipts.length ? allReceipts : receipts)
                      .slice(0, 20)
                      .map(
                        (r) => `
                      <tr>
                        <td class="rev-mono">${esc(r.receipt_id)}<div class="rev-muted">${esc(formatTs(r.created_at))}</div></td>
                        <td class="rev-mono">${esc(r.target_path)}<div class="rev-muted">${esc(r.channel)} (${esc(formatActorLabel(r.actor_kind))})</div></td>
                        <td><span class="rev-pill ${r.status === "applied" ? "rev-pill-ok" : r.status === "needs_verification" ? "rev-pill-warn" : "rev-pill-block"}">${esc(r.status)}</span></td>
                        <td class="rev-mono">${esc(shortDigest(r.before_digest))} → ${esc(shortDigest(r.after_digest))}</td>
                        <td>
                          <div class="rev-muted">${r.task_auth_id ? `auth:${esc(r.task_auth_id)} ` : ""}${r.decision_id ? `dec:${esc(r.decision_id)}` : ""}</div>
                          ${r.reconciliation && r.reconciliation.note_zh ? `<div class="rev-muted" style="color:#b91c1c;">${esc(r.reconciliation.note_zh)}</div>` : ""}
                          ${r.before_snapshot_id && r.status === "applied" ? `<button type="button" class="rev-btn rev-btn-xs" data-revert-receipt="${esc(r.receipt_id)}">${ico("undo", 11)} ${esc(txt("创建回退提案", "Create Revert Proposal"))}</button>` : ""}
                        </td>
                      </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="5" class="rev-muted">${esc(txt("尚无应用回执记录。", "No apply receipts yet."))}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="rev-card">
        <div class="rev-card-head">
          <div class="rev-card-title">${ico("clock", 14)} ${esc(txt("工作区持久化历史时间线（重启后可继续查看）", "Persistent Workspace Timeline (Survives Restart)"))}</div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;">
            ${[
              ["all", txt("全部", "All")],
              ["preview", txt("预览", "Previews")],
              ["decision", txt("决定/授权", "Decisions")],
              ["apply", txt("受控应用", "Applies")],
              ["human", txt("人工保存", "Human Edits")],
              ["external", txt("外部观察", "External")],
            ]
              .map(
                ([k, lbl]) =>
                  `<button type="button" class="rev-btn rev-btn-xs ${state.historyFilter === k ? "rev-btn-primary" : ""}" data-hist-filter="${k}">${esc(lbl)}</button>`
              )
              .join("")}
          </div>
        </div>
        <div class="rev-timeline">
          ${
            filteredEvents.length
              ? filteredEvents
                  .slice(0, 40)
                  .map(
                    (ev) => `
                  <div class="rev-timeline-item">
                    <div class="rev-timeline-top">
                      <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                        <span class="rev-pill ${ev.event_type === "apply_succeeded" ? "rev-pill-ok" : ev.event_type === "external_change_observed" ? "rev-pill-warn" : ev.event_type.includes("blocked") || ev.event_type.includes("failed") || ev.event_type.includes("conflict") ? "rev-pill-block" : "rev-pill-neutral"}">${esc(ev.event_type)}</span>
                        <span class="rev-mono rev-muted">${esc(ev.target_path)}</span>
                        ${ev.proposal_id ? `<span class="rev-muted rev-mono">${esc(ev.proposal_id)} r${ev.revision}</span>` : ""}
                      </div>
                      <span class="rev-muted">${esc(formatActorLabel(ev.actor_kind))} · ${esc(ev.time_iso || formatTs(ev.created_at))}</span>
                    </div>
                    <div style="font-size:12.5px;">${esc(isEn() ? ev.summary_en || ev.summary_zh : ev.summary_zh)}</div>
                  </div>`
                  )
                  .join("")
              : `<div class="rev-muted">${esc(txt("当前筛选下暂无历史事件。", "No history events in this filter."))}</div>`
          }
        </div>
      </div>
    `;
  }

  function queueLabels() {
    return {
      all: txt("全部", "All"),
      attention: txt("需处理", "Needs attention"),
      review: txt("待审查", "For review"),
      ready: txt("可应用", "Ready"),
      closed: txt("已结束", "Closed"),
    };
  }

  function queueBucket(p) {
    if (p.status === "applied" || p.status === "rejected") return "closed";
    if (p.can_apply) return "ready";
    return p.queue?.bucket === "attention" || p.policy_outcome === "BLOCKED" ? "attention" : "review";
  }

  function queueDestination(p) {
    const bucket = queueBucket(p);
    if (bucket === "closed") return "history";
    const code = p.queue?.reason?.code || "";
    if (code === "baseline_conflict" || code === "changes_requested") return "changes";
    if (code === "policy_changed" || code === "observation_only_unauthorized" || p.baseline_status === "MISSING") return "overview";
    if (code) return "evidence";
    return "changes";
  }

  function matchingProposals() {
    const query = state.queueQuery.trim().toLowerCase();
    if (!query) return state.proposals;
    return state.proposals.filter((p) =>
      [p.title, p.target_path, p.reason, labelOf(p.source_label, p.source_kind), p.is_demo && txt("示例", "Demo")]
        .some((value) => value && String(value).toLowerCase().includes(query)));
  }

  function filterCount(items, id) {
    return id === "all" ? items.length : items.filter((p) => queueBucket(p) === id).length;
  }

  function renderQueueRows(items) {
    const labels = queueLabels();
    const order = Object.keys(labels);
    const visible = items.filter((p) => state.queueFilter === "all" || queueBucket(p) === state.queueFilter)
      .sort((left, right) => order.indexOf(queueBucket(left)) - order.indexOf(queueBucket(right)));
    if (!visible.length) {
      return `<div class="rq-no-result" role="status">
        ${esc(txt("没有符合条件的提案", "No matching proposals"))}
        <button type="button" class="rev-btn rev-btn-xs" data-queue-reset>${esc(txt("清除筛选", "Clear filters"))}</button></div>`;
    }
    return visible.map((p) => {
      const bucket = queueBucket(p);
      const item = p.queue || {};
      const why = item.reason;
      const label = bucket === "closed" ? labelOf(p.status_label, p.status) : labels[bucket];
      const note = reasonText(why) ||
        (bucket === "ready" ? txt("已获授权，写入前请核对差异", "Authorized. Inspect the diff before applying.") :
          bucket === "closed" ? txt("查看决定与历史", "View decisions and history") :
          bucket === "attention" ? txt("查看阻止应用的原因", "Inspect blockers") :
          txt("核对差异并决定是否批准", "Review changes and decide"));
      const checks = item.total ? txt(`检查通过 ${item.passed}/${item.total}`, `${item.passed}/${item.total} checks passed`)
                                : txt("未运行检查", "No checks run");
      const source = p.is_demo ? txt("示例", "Demo") : labelOf(p.source_label, p.source_kind);
      const action = {changes: txt("对照", "Compare"), history: txt("记录", "History"),
        evidence: txt("检查", "Checks"), overview: txt("概览", "Overview")}[queueDestination(p)];
      return `<button type="button" class="rq-row" data-queue-id="${esc(p.proposal_id)}" ${state.busyAction ? "disabled" : ""}>
        <span class="rq-row-main">
          <span class="rq-row-title"><strong>${esc(p.title || p.target_path)}</strong><small>r${esc(p.current_revision)}</small></span>
          <span class="rq-path" title="${esc(p.target_path)}">${esc(p.target_path)}</span>
          <span class="rq-source">${esc(source)} · ${esc(formatTs(p.updated_at))}</span>
        </span>
        <span class="rq-task">
          <span class="rq-status"><b class="rq-${bucket}">${esc(label)}</b>
            <span>${esc(checks)}</span>${item.blocking_count > 1 ? `<span>${esc(txt(`${item.blocking_count} 项阻塞`, `${item.blocking_count} blockers`))}</span>` : ""}</span>
          <span class="rq-reason" title="${esc(note)}">${esc(note)}</span>
        </span>
        <span class="rq-open">${esc(action)} ${ico("chevron-right", 14)}</span>
      </button>`;
    }).join("");
  }

  function renderQueue() {
    const labels = queueLabels();
    const items = matchingProposals();
    return `<section class="rq-panel" aria-label="${esc(txt("审查队列", "Review queue"))}">
      <div class="rq-filters">
        <div class="rq-toggles" role="group" aria-label="${esc(txt("按状态筛选", "Filter by status"))}">${Object.entries(labels).map(([id, name]) => {
          const count = filterCount(items, id);
          return `<button type="button" class="rq-toggle rq-${id}" data-queue-filter="${id}" aria-pressed="${state.queueFilter === id}">
            ${esc(name)} <b>${count}</b></button>`;
        }).join("")}</div>
        <label class="rq-search">${ico("search", 14)}<input type="search" id="rq-search" value="${esc(state.queueQuery)}"
          aria-label="${esc(txt("搜索提案", "Find proposals"))}" placeholder="${esc(txt("文件、标题或来源", "File, title or source"))}"></label>
      </div>
      <div id="rq-list">${renderQueueRows(items)}</div>
      ${state.proposals.length >= 80 ? `<div class="rq-limit">${esc(txt("队列仅包含最近更新的 80 项", "Showing the 80 most recently updated proposals"))}</div>` : ""}
    </section>`;
  }

  function hasReviewDraft() {
    return Boolean(state.detail && !state.queueOpen && (
      state.reviseDraftText !== state.detail.candidate_text || state.reviseJsonForm?.edits.size ||
      state.decisionReason.trim() || state.obsText.trim() || state.rebaseMerge?.choices.some(Boolean) ||
      state.checkedGroupIds.size !== (state.detail.revision.change_groups || []).length
    ));
  }

  async function canLeaveReview(includeDrawers = false) {
    if (state.busyAction) return false;
    if (!hasReviewDraft() && !(includeDrawers && (state.creatorOpen || state.authDrawerOpen))) return true;
    const message = txt("离开会丢弃未提交的修订、冲突选择或备注。是否继续？",
      "Leave and discard unsent edits, conflict choices or notes?");
    return window.VibeDialog?.confirm
      ? window.VibeDialog.confirm({ message, tone: "warn", confirmLabel: txt("丢弃并继续", "Discard and continue") })
      : window.confirm(message);
  }

  function bindQueue(root) {
    const back = root.querySelector("#rev-back-queue");
    if (back) back.addEventListener("click", async () => {
      if (!(await canLeaveReview())) return;
      const previous = state.selectedProposalId;
      state.queueOpen = true;
      state.selectedProposalId = "";
      state.detail = null;
      state.banner = null;
      state.creatorOpen = false;
      state.authDrawerOpen = false;
      await refreshAll();
      const restored = Array.from(root.querySelectorAll("[data-queue-id]"))
        .find((item) => item.dataset.queueId === previous);
      (restored || root.querySelector("#rq-search"))?.focus?.();
    });
    const list = root.querySelector("#rq-list");
    if (!list) return;
    const search = root.querySelector("#rq-search");
    function filter(id) {
      state.queueFilter = id;
      const items = matchingProposals();
      root.querySelectorAll("[data-queue-filter]").forEach((button) => {
        const count = button.querySelector?.("b");
        if (count) count.textContent = String(filterCount(items, button.dataset.queueFilter));
        button.setAttribute("aria-pressed", String(button.dataset.queueFilter === id));
      });
      list.innerHTML = renderQueueRows(items);
    }
    root.querySelectorAll("[data-queue-filter]").forEach((button) => {
      button.addEventListener("click", () => filter(button.dataset.queueFilter));
    });
    search.addEventListener("input", () => {
      state.queueQuery = search.value;
      filter(state.queueFilter);
    });
    search.addEventListener("keydown", (event) => {
      if (event.isComposing || !["Enter", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const first = list.querySelector("[data-queue-id]");
      if (event.key === "Enter") first?.click();
      else first?.focus();
    });
    list.addEventListener("click", (event) => {
      if (event.target.closest("[data-queue-reset]")) {
        search.value = state.queueQuery = "";
        filter("all");
        search.focus();
        return;
      }
      const row = event.target.closest("[data-queue-id]");
      if (!row || state.busyAction) return;
      const p = state.proposals.find((item) => item.proposal_id === row.dataset.queueId);
      if (p) selectProposal(p.proposal_id, queueDestination(p)).then(() => {
        if (state.selectedProposalId === p.proposal_id) root.querySelector("#rev-detail-title")?.focus();
      });
    });
  }

  function render() {
    const root = document.getElementById("review-stage-root");
    if (!root) return;

    const bannerHtml = state.banner
      ? `<div class="rev-banner rev-banner-${esc(state.banner.kind)}" role="status">
          <span>${esc(state.banner.text)}</span>
          <button type="button" class="rev-btn rev-btn-xs" id="btn-dismiss-rev-banner" aria-label="${esc(txt("关闭提示", "Dismiss"))}">${ico("x", 11)}</button>
        </div>`
      : "";

    const proposalOptions = state.proposals.length
      ? state.proposals
          .map((p) => {
            const prefix =
              queueBucket(p) === "closed"
                ? labelOf(p.status_label, p.status)
                : labelOf(p.policy_outcome_label, p.policy_outcome);
            return `<option value="${esc(p.proposal_id)}" ${p.proposal_id === state.selectedProposalId ? "selected" : ""}>[${esc(prefix)}] ${esc(p.title)} · r${p.current_revision} (${esc(p.target_path.split("/").pop())})</option>`;
          })
          .join("")
      : `<option value="">${esc(txt("暂无变更提案", "No proposals yet"))}</option>`;

    let mainBody = "";
    if (state.loading) {
      mainBody = `<div class="rev-card rev-empty"><div class="rev-muted">${esc(txt("正在加载变更审查工作台...", "Loading change review workspace..."))}</div></div>`;
    } else if (state.queueOpen && state.proposals.length) {
      mainBody = renderQueue();
    } else if (!state.detail && !state.creatorOpen && !state.authDrawerOpen) {
      mainBody = `
        <section class="rev-card rev-empty">
          <div class="rq-empty-icon">${ico("inbox", 25)}</div>
          <h2>${esc(txt("还没有待审查的提案", "No proposals yet"))}</h2>
          <p class="rev-muted">${esc(txt("可从当前文件创建提案，原文件会保持不变。下列示例可在默认示例项目中使用。", "Create a proposal without changing the file. The samples below use the default demo workspace."))}</p>
          <button type="button" class="rev-btn rev-btn-primary" id="btn-empty-create-current">${ico("file-plus", 14)} ${esc(txt("为当前文件创建提案", "Create for current file"))}</button>
          <div class="rev-empty-actions">
            <button type="button" class="rq-example" data-rev-fixture="py_compliant">
              ${ico("git-compare", 17)} <span>${esc(txt("Python 调用图", "Python call graph"))}
              <small>${esc(txt("追踪折扣修改的影响", "Trace a discount change"))}</small></span>${ico("chevron-right", 14)}
            </button>
            <button type="button" class="rq-example" data-rev-fixture="pbmc3k">
              ${ico("activity", 17)} <span>${esc(txt("PBMC3K 质控", "PBMC3K QC"))}
              <small>${esc(txt("对比过滤阈值和细胞去留", "Compare filters and retained cells"))}</small></span>${ico("chevron-right", 14)}
            </button>
          </div>
          <button type="button" class="rev-btn rev-btn-xs" id="btn-queue-examples">${esc(txt("浏览全部示例", "Browse all examples"))}</button>
        </section>
      `;
    } else if (state.detail) {
      let subContent = "";
      if (state.activeSubTab === "overview") subContent = renderOverviewView();
      else if (state.activeSubTab === "changes") subContent = renderChangesView();
      else if (state.activeSubTab === "evidence") subContent = renderEvidenceView();
      else subContent = renderHistoryView();

      mainBody = `
        ${renderProposalHeaderCard()}
        ${renderSubTabs()}
        <div id="rev-current-panel" role="tabpanel" aria-labelledby="rev-tab-${state.activeSubTab}" tabindex="0">${subContent}</div>
      `;
    }

    root.innerHTML = `
      <div class="rev-shell ${state.queueOpen ? "rev-listing" : "rev-inspector"}" aria-busy="${Boolean(state.loading || state.busyAction)}">
        <div class="rev-header-bar">
          ${state.queueOpen ? `<div class="rev-header-title">${ico("shield-check", 17)} ${esc(txt("人工 QC 工作台", "Review queue"))}</div>` :
            `<button type="button" class="rev-btn" id="rev-back-queue" ${state.busyAction ? "disabled" : ""}>${ico("chevron-left", 14)} ${esc(txt("返回队列", "Back to queue"))}</button>`}
          ${!state.queueOpen ? `<select id="rev-proposal-select" class="rev-select" aria-label="${esc(txt("切换提案", "Select proposal"))}" ${state.busyAction ? "disabled" : ""}>${proposalOptions}</select>` : ""}
          <div class="rev-header-controls">
            ${state.queueOpen && !state.loading && preflight ? `<button type="button" class="rev-btn" id="rev-preflight-example"
              aria-expanded="false" aria-controls="rev-example-body">${ico("git-branch",13)} ${txt("预检示例","Preflight demo")}</button>` : ""}
            <button type="button" class="rev-btn rev-btn-primary" id="btn-rev-open-creator">${ico("plus", 13)} ${esc(txt("新建提案", "New Proposal"))}</button>
            <button type="button" class="rev-btn" id="btn-rev-open-auth">${ico("shield", 13)} ${esc(txt("任务授权", "Authorizations"))}</button>
            <button type="button" class="rev-btn" id="btn-rev-refresh" ${state.busyAction ? "disabled" : ""} aria-label="${esc(txt("刷新", "Refresh"))}" title="${esc(txt("刷新基线与历史", "Refresh"))}">${ico("refresh-cw", 13)}</button>
          </div>
        </div>
        ${bannerHtml}
        ${renderCreatorDrawer()}
        ${renderAuthDrawer()}
        ${state.queueOpen ? '<div id="rev-example-body" hidden></div>' : ""}
        ${mainBody}
      </div>
    `;

    bindEvents(root);
  }

  function bindEvents(root) {
    bindQueue(root);
    mountPreflight(root);
    bindPreflightExample(root);
    if (state.activeSubTab === "changes" && !state.queueOpen && state.detail && !state.loading) {
      window.VibeReviewCompare?.bind(root);
      window.VibeReviewImpact?.bind(root, (side, line, origin) =>
        window.VibeReviewCompare?.focusLine(root, side, line, origin));
    }
    const sel = root.querySelector("#rev-proposal-select");
    if (sel) {
      sel.addEventListener("change", async () => {
        const target = sel.value;
        sel.value = state.selectedProposalId;
        const item = state.proposals.find((p) => p.proposal_id === target);
        if (item && await canLeaveReview()) selectProposal(target, queueDestination(item));
      });
    }
    const dismissBanner = root.querySelector("#btn-dismiss-rev-banner");
    if (dismissBanner) {
      dismissBanner.addEventListener("click", () => {
        state.banner = null;
        render();
      });
    }
    const openCreator = root.querySelector("#btn-rev-open-creator");
    if (openCreator) {
      openCreator.addEventListener("click", () => {
        state.creatorOpen = !state.creatorOpen;
        if (state.creatorOpen) {
          state.creatorMode = "current";
          prepareCreatorFromCurrentFile();
        }
        render();
      });
    }
    const browse = root.querySelector("#btn-queue-examples");
    if (browse) browse.addEventListener("click", () => {
      state.creatorOpen = true;
      state.creatorMode = "fixtures";
      prepareCreatorFromCurrentFile();
      render();
      root.querySelector('[data-creator-mode="fixtures"]')?.focus();
    });
    const emptyCreate = root.querySelector("#btn-empty-create-current");
    if (emptyCreate) {
      emptyCreate.addEventListener("click", () => {
        state.creatorOpen = true;
        state.creatorMode = "current";
        prepareCreatorFromCurrentFile();
        render();
      });
    }
    const openAuth = root.querySelector("#btn-rev-open-auth");
    if (openAuth) {
      openAuth.addEventListener("click", () => {
        state.authDrawerOpen = !state.authDrawerOpen;
        render();
      });
    }
    const ovOpenAuth = root.querySelector("#btn-overview-open-auth");
    if (ovOpenAuth) {
      ovOpenAuth.addEventListener("click", () => {
        state.authDrawerOpen = true;
        render();
      });
    }
    const closeAuth = root.querySelector("#btn-close-auth-drawer");
    if (closeAuth) {
      closeAuth.addEventListener("click", () => {
        state.authDrawerOpen = false;
        render();
      });
    }
    const refreshBtn = root.querySelector("#btn-rev-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", async () => {
        if (await canLeaveReview()) {
          state.banner = null;
          window.dispatchEvent(new CustomEvent("vibedoc:review-refresh"));
          refreshAll();
        }
      });
    }

    // Creator drawer controls
    root.querySelectorAll("[data-creator-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.creatorMode = btn.getAttribute("data-creator-mode");
        render();
      });
    });
    const closeCreator = root.querySelector("#btn-rev-close-creator");
    if (closeCreator) {
      closeCreator.addEventListener("click", () => {
        state.creatorOpen = false;
        render();
      });
    }
    const pathInp = root.querySelector("#rev-creator-path");
    if (pathInp) pathInp.addEventListener("input", () => (state.creatorTargetPath = pathInp.value));
    const reasonInp = root.querySelector("#rev-creator-reason");
    if (reasonInp) reasonInp.addEventListener("input", () => (state.creatorReason = reasonInp.value));
    const srcSel = root.querySelector("#rev-creator-source");
    if (srcSel) srcSel.addEventListener("change", () => (state.creatorSourceKind = srcSel.value));
    const authSel = root.querySelector("#rev-creator-auth");
    if (authSel) authSel.addEventListener("change", () => (state.creatorTaskAuthId = authSel.value));
    const txtArea = root.querySelector("#rev-creator-text");
    if (txtArea) txtArea.addEventListener("input", () => (state.creatorText = txtArea.value));
    const impArea = root.querySelector("#rev-import-json");
    if (impArea) impArea.addEventListener("input", () => (state.importJsonText = impArea.value));

    const toggleRawJson = root.querySelector("#btn-creator-toggle-raw-json");
    if (toggleRawJson) {
      toggleRawJson.addEventListener("click", () => {
        toggleJsonEditor(root, "creator", "creatorRawJsonMode", "creatorText");
      });
    }
    bindJsonFields(root, "creator", state.creatorJsonForm);

    const reloadDiskCreator = root.querySelector("#btn-rev-reload-disk-into-creator");
    if (reloadDiskCreator) {
      reloadDiskCreator.addEventListener("click", async () => {
        if (!state.creatorTargetPath) return;
        try {
          const doc = await apiGet(`/api/document?path=${encodeURIComponent(state.creatorTargetPath.trim())}`);
          state.creatorText = doc.raw_text || "";
          state.creatorJsonForm = state.creatorTargetPath.toLowerCase().endsWith(".json") ? jsonFieldForm(state.creatorText) : null;
          state.creatorRawJsonMode = !state.creatorJsonForm;
          render();
        } catch (err) {
          state.banner = { kind: "err", text: err.message };
          render();
        }
      });
    }

    const doCreate = root.querySelector("#btn-rev-do-create");
    if (doCreate) doCreate.addEventListener("click", () => createProposalFromCreator(root));
    const doImport = root.querySelector("#btn-rev-do-import");
    if (doImport) doImport.addEventListener("click", importExternalProposal);

    root.querySelectorAll("[data-rev-fixture]").forEach((btn) => {
      btn.addEventListener("click", () => launchFixtureScenario(btn.getAttribute("data-rev-fixture")));
    });

    // Authorization drawer controls
    const createAuthBtn = root.querySelector("#btn-create-task-auth");
    if (createAuthBtn) {
      createAuthBtn.addEventListener("click", () => {
        const title = (root.querySelector("#rev-auth-title") || {}).value || "Task Auth";
        const operation = (root.querySelector("#rev-auth-op") || {}).value || "apply_in_scope";
        const paths = ((root.querySelector("#rev-auth-paths") || {}).value || "*")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        const objs = ((root.querySelector("#rev-auth-objs") || {}).value || "*")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        createTaskAuthAction({ title, operation, allowed_paths: paths, allowed_objects: objs });
      });
    }
    root.querySelectorAll("[data-revoke-auth]").forEach((btn) => {
      btn.addEventListener("click", () => revokeTaskAuthAction(btn.getAttribute("data-revoke-auth")));
    });
    root.querySelectorAll("[data-attach-auth]").forEach((btn) => {
      btn.addEventListener("click", () => attachTaskAuthAction(btn.getAttribute("data-attach-auth")));
    });

    // Sub-tabs
    const tabs = Array.from(root.querySelectorAll("[data-rev-subtab]"));
    tabs.forEach((btn, index) => {
      btn.addEventListener("click", () => {
        state.activeSubTab = btn.getAttribute("data-rev-subtab");
        render();
        root.querySelector(".rev-subtab.active")?.focus({ preventScroll: true });
      });
      btn.addEventListener("keydown", (event) => {
        if (event.altKey || event.metaKey || event.ctrlKey) return;
        const move = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 };
        if (!Object.hasOwn(move, event.key)) return;
        event.preventDefault();
        tabs[(move[event.key] + tabs.length) % tabs.length].click();
      });
    });

    // Primary proposal actions
    const runChk = root.querySelector("#btn-rev-run-checks");
    if (runChk) runChk.addEventListener("click", () => runChecksAction(false));
    const projectTests = root.querySelector("#btn-rev-project-tests");
    if (projectTests) projectTests.addEventListener("click", () => runChecksAction(true));
    const reChk = root.querySelector("#btn-evidence-recheck");
    if (reChk) reChk.addEventListener("click", () => runChecksAction(false));
    const compQc = root.querySelector("#btn-rev-compute-qc");
    if (compQc) compQc.addEventListener("click", computeQcPreviewAction);
    const evCompQc = root.querySelector("#btn-evidence-compute-qc");
    if (evCompQc) evCompQc.addEventListener("click", computeQcPreviewAction);
    const qcCsvInp = root.querySelector("#rev-qc-csv-input");
    if (qcCsvInp) qcCsvInp.addEventListener("input", () => (state.qcCsvPathInput = qcCsvInp.value));

    const quickApp = root.querySelector("#btn-rev-quick-approve");
    if (quickApp) quickApp.addEventListener("click", () => recordDecisionAction("approved"));
    const applyBtn = root.querySelector("#btn-rev-apply");
    if (applyBtn) applyBtn.addEventListener("click", applyProposalAction);
    root.querySelectorAll("#btn-rev-rebase, #btn-changes-rebase").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.rebaseMerge) return reviseProposalAction({ rebase_on_disk: true, recheck: true });
        state.activeSubTab = "changes";
        render();
      });
    });
    const resolveBtn = root.querySelector("#btn-resolve-rebase");
    if (resolveBtn) {
      const { merge_id, choices } = state.rebaseMerge;
      root.querySelectorAll("[data-rebase-choice]").forEach((input) => {
        input.addEventListener("change", () => {
          choices[Number(input.dataset.rebaseChoice)] = input.value;
          resolveBtn.disabled = !choices.every(Boolean);
        });
      });
      resolveBtn.addEventListener("click", () => reviseProposalAction({
        rebase_on_disk: true, recheck: true, rebase_resolution: { merge_id, choices },
      }));
      root.querySelector("#btn-cancel-rebase").addEventListener("click", () => {
        state.rebaseMerge = null;
        state.banner = null;
        render();
      });
    }

    // Jump to file & copy buttons
    root.querySelectorAll("[data-jump-file]").forEach((btn) => {
      btn.addEventListener("click", () => jumpToSourceFile(btn.getAttribute("data-jump-file"), btn.getAttribute("data-jump-mode")));
    });
    root.querySelectorAll("[data-copy-text]").forEach((btn) => {
      btn.addEventListener("click", () => copyToClipboard(btn.getAttribute("data-copy-text")));
    });

    // Policy toggles
    const testForm = root.querySelector("#rev-test-command-form");
    if (testForm) {
      const input = testForm.querySelector("#rev-test-command");
      input.addEventListener("input", () => input.setCustomValidity(""));
      testForm.addEventListener("submit", (event) => {
        event.preventDefault();
        let command;
        try {
          command = JSON.parse(input.value.trim() || "[]");
        } catch (_e) {
          command = null;
        }
        if (!Array.isArray(command) || command.some((arg) => typeof arg !== "string" || arg.includes("\u0000")) || (command.length && !command[0].trim())) {
          input.setCustomValidity(txt("请输入 JSON 字符串数组，例如 [\"python3\",\"-m\",\"unittest\"]。", 'Enter a JSON string array such as ["python3","-m","unittest"].'));
          input.reportValidity();
          return;
        }
        if (JSON.stringify(command) === JSON.stringify(state.detail.policy.policy.test_command || [])) {
          testForm.closest("details").open = false;
          return;
        }
        updatePolicyAction({ test_command: command });
      });
    }
    root.querySelectorAll("[data-toggle-policy]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-toggle-policy");
        const cur = Boolean(state.detail && state.detail.policy && state.detail.policy.policy && state.detail.policy.policy[key]);
        updatePolicyAction({ [key]: !cur });
      });
    });

    // Changes view: groups & revise
    root.querySelectorAll("[data-group-checkbox]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const gid = cb.getAttribute("data-group-checkbox");
        if (cb.checked) state.checkedGroupIds.add(gid);
        else state.checkedGroupIds.delete(gid);
      });
    });
    const applyGroupsBtn = root.querySelector("#btn-rev-apply-groups");
    if (applyGroupsBtn) {
      applyGroupsBtn.addEventListener("click", () => {
        reviseProposalAction({ selected_group_ids: Array.from(state.checkedGroupIds), recheck: false });
      });
    }
    const restoreProtBtn = root.querySelector("#btn-rev-restore-protected");
    if (restoreProtBtn) {
      restoreProtBtn.addEventListener("click", () => {
        reviseProposalAction({ restore_protected: true, recheck: false });
      });
    }

    const toggleReviseRaw = root.querySelector("#btn-toggle-revise-raw");
    if (toggleReviseRaw) {
      toggleReviseRaw.addEventListener("click", () => {
        toggleJsonEditor(root, "revise", "reviseEditorOpen", "reviseDraftText");
      });
    }
    const revTxt = root.querySelector("#rev-revise-textarea");
    if (revTxt) {
      revTxt.addEventListener("input", () => (state.reviseDraftText = revTxt.value));
      const editor = revTxt.closest?.("details");
      if (editor) editor.addEventListener("toggle", () => {
        if (editor.isConnected) state.reviseEditorOpen = editor.open;
      });
    }
    const submitRawRev = root.querySelector("#btn-submit-raw-revise");
    if (submitRawRev) {
      submitRawRev.addEventListener("click", () => {
        reviseProposalAction({ candidate_text: state.reviseDraftText, recheck: false });
      });
    }
    bindJsonFields(root, "revise", state.reviseJsonForm);
    const submitJsonRev = root.querySelector("#btn-submit-json-revise");
    if (submitJsonRev) {
      submitJsonRev.addEventListener("click", () => {
        const candidate = jsonFormPayload(root, "revise", state.reviseJsonForm);
        if (candidate) reviseProposalAction({ ...candidate, recheck: false });
      });
    }

    // Evidence filters & waivers & observations
    root.querySelectorAll("[data-qc-filter-trans]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.getAttribute("data-qc-filter-trans");
        state.qcFilterTransition = state.qcFilterTransition === next ? "all" : next;
        state.qcPage = 0;
        render();
      });
    });
    root.querySelectorAll("[data-qc-filter-sample]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const s = tr.getAttribute("data-qc-filter-sample");
        state.qcFilterSample = state.qcFilterSample === s ? "all" : s;
        state.qcPage = 0;
        render();
      });
    });
    root.querySelectorAll("[data-qc-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.qcPage = Number(btn.getAttribute("data-qc-page"));
        render();
      });
    });
    const exportPanel = root.querySelector("#rev-qc-export");
    if (exportPanel) {
      const evidence = state.detail.evidence.find((e) => e.evidence_type === "qc_preview");
      const kind = exportPanel.querySelector("#rev-qc-export-kind");
      const content = exportPanel.querySelector("#rev-qc-export-content");
      const status = exportPanel.querySelector("#rev-qc-export-status");
      const fill = () => {
        content.value = qcChangeCsv(evidence, kind.value);
        status.textContent = "";
      };
      exportPanel.addEventListener("toggle", () => { if (exportPanel.open) fill(); });
      kind.addEventListener("change", fill);
      exportPanel.querySelector("#btn-qc-copy-csv").addEventListener("click", async () => {
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(content.value);
          } else {
            content.select();
            if (!document.execCommand("copy")) throw new Error("clipboard");
          }
          status.textContent = txt("已复制完整清单", "Full list copied");
        } catch (_e) {
          content.focus();
          content.select();
          status.textContent = txt("已选中完整清单，请用系统复制快捷键。", "Full list selected. Use your system copy shortcut.");
        }
      });
      exportPanel.querySelector("#btn-qc-save-csv").addEventListener("click", () => {
        const url = URL.createObjectURL(new Blob([content.value], { type: "text/csv;charset=utf-8" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = `qc_${evidence.evidence_id}_${kind.value}.csv`;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 10000);
      });
    }
    const clearQcFilters = root.querySelector("#btn-qc-clear-filters");
    if (clearQcFilters) {
      clearQcFilters.addEventListener("click", () => {
        state.qcFilterSample = "all";
        state.qcFilterTransition = "all";
        state.qcPage = 0;
        render();
      });
    }
    root.querySelectorAll("[data-waive-check]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cid = btn.getAttribute("data-waive-check");
        const promptText = txt(`请输入豁免可豁免检查 ${cid} 的理由：`, `Reason for waiving ${cid}:`);
        const reason =
          window.VibeDialog && window.VibeDialog.prompt
            ? await window.VibeDialog.prompt({
                title: txt("豁免检查项", "Waive Check"),
                message: promptText,
                defaultValue: "",
                placeholder: txt("填写审计豁免原因（选填）…", "Enter audit reason (optional)…"),
                confirmLabel: txt("确认豁免", "Waive"),
              })
            : window.prompt(promptText, "");
        if (reason !== null) {
          state.decisionReason = reason;
          recordDecisionAction("waiver", [cid]);
        }
      });
    });
    const obsInp = root.querySelector("#rev-obs-input");
    if (obsInp) obsInp.addEventListener("input", () => (state.obsText = obsInp.value));
    const addObsBtn = root.querySelector("#btn-add-human-obs");
    if (addObsBtn) addObsBtn.addEventListener("click", addHumanObservationAction);

    // Decisions & History controls
    const decReasonInp = root.querySelector("#rev-decision-reason");
    if (decReasonInp) decReasonInp.addEventListener("input", () => (state.decisionReason = decReasonInp.value));
    root.querySelectorAll("[data-record-decision]").forEach((btn) => {
      btn.addEventListener("click", () => recordDecisionAction(btn.getAttribute("data-record-decision")));
    });
    root.querySelectorAll("[data-revert-receipt]").forEach((btn) => {
      btn.addEventListener("click", () => createRevertProposalAction(btn.getAttribute("data-revert-receipt")));
    });
    root.querySelectorAll("[data-hist-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.historyFilter = btn.getAttribute("data-hist-filter");
        render();
      });
    });
  }

  function jsonFieldForm(text) {
    try {
      const fields = JSON.parse(text);
      if (fields && typeof fields === "object" && !Array.isArray(fields)) {
        return { fields, edits: new Map(), sourceText: text, rawPreview: text };
      }
    } catch (_e) {}
    return null;
  }

  function jsonKind(value) {
    return value === null ? "null" : Array.isArray(value) ? "array" : typeof value;
  }

  function jsonFieldText(value) {
    return typeof value === "string" ? value : JSON.stringify(value);
  }

  // JSON.parse rounds large integer identifiers and JSON.stringify maps
  // infinities to null. Reject such conversions, including in arrays.
  function checkedJsonNumber(_key, value) {
    if (typeof value === "number" && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
      throw new RangeError(txt("数值超出表单的精确范围。请先还原本次输入，再使用原始 JSON 编辑。", "This number exceeds the field editor's precision. Undo the entry and edit the raw JSON instead."));
    }
    return value;
  }

  function renderJsonFields(scope, form) {
    if (!form) return "";
    return Object.entries(form.fields).map(([key, value]) => `
      <div class="rev-field">
        <label>${esc(key)} <span class="rev-muted">(${jsonKind(value)})</span></label>
        <input type="text" class="rev-input" data-${scope}-json-key="${esc(key)}" value="${esc(form.edits.get(key) ?? jsonFieldText(value))}" />
      </div>
    `).join("");
  }

  function bindJsonFields(root, scope, form) {
    if (!form) return;
    root.querySelectorAll(`[data-${scope}-json-key]`).forEach((input) => {
      input.addEventListener("input", () => {
        input.setCustomValidity("");
        const key = input.getAttribute(`data-${scope}-json-key`);
        if (input.value === jsonFieldText(form.fields[key])) form.edits.delete(key);
        else form.edits.set(key, input.value);
      });
    });
  }

  // The structured editor preserves the original type. Explicit type changes
  // belong to the raw JSON editor, where the diff shows both types.
  function jsonFormPayload(root, scope, form, asRaw = false) {
    const updates = Object.create(null);
    const raw = asRaw || form.fromRaw;
    const fields = { ...form.fields };
    for (const input of root.querySelectorAll(`[data-${scope}-json-key]`)) {
      const key = input.getAttribute(`data-${scope}-json-key`);
      if (!form.edits.has(key)) continue;
      const kind = jsonKind(form.fields[key]);
      const text = form.edits.get(key);
      let value;
      try {
        value = kind === "string" ? text : JSON.parse(text, checkedJsonNumber);
        if (jsonKind(value) !== kind) throw new Error();
      } catch (err) {
        input.setCustomValidity(err instanceof RangeError ? err.message :
          txt(`请输入有效的 ${kind} 值。如需更改类型，请先还原输入，再编辑原始 JSON。`, `Enter a valid ${kind} value. To change types, undo this entry and edit the raw JSON.`));
        input.reportValidity();
        return null;
      }
      if (jsonFieldText(value) === jsonFieldText(form.fields[key])) continue;
      // Dots in field names refer to literal keys, not nested paths.
      const path = !key || key.trim() !== key || /[.\[\]\r\n\0]/.test(key) ? `$[${JSON.stringify(key)}]` : key;
      updates[path] = value;
      fields[key] = value;
    }
    const changed = Object.keys(updates).length > 0;
    if (raw) {
      try {
        return { candidate_text: changed ? JSON.stringify(fields, checkedJsonNumber, 2) + "\n" : form.sourceText };
      } catch (err) {
        state.banner = { kind: "err", text: err.message };
        render();
        return null;
      }
    }
    if (!changed) {
      state.banner = { kind: "info", text: txt("请先修改一个字段。", "Change a field first.") };
      render();
      return null;
    }
    return { field_updates: updates };
  }

  function toggleJsonEditor(root, scope, modeKey, textKey) {
    const formKey = scope + "JsonForm";
    const form = state[formKey];
    if (!state[modeKey] && form) {
      const payload = jsonFormPayload(root, scope, form, true);
      if (!payload) return;
      state[textKey] = form.rawPreview = payload.candidate_text;
    } else if (!form || state[textKey] !== form.rawPreview) {
      const parsed = jsonFieldForm(state[textKey]);
      if (!parsed) {
        const input = root.querySelector(scope === "creator" ? "#rev-creator-text" : "#rev-revise-textarea");
        input.setCustomValidity(txt("结构化表单需要 JSON 对象。", "The field editor requires a JSON object."));
        input.reportValidity();
        input.addEventListener("input", () => input.setCustomValidity(""), { once: true });
        return;
      }
      // Raw edits may have added or deleted keys. Keep that entire draft.
      parsed.fromRaw = true;
      state[formKey] = parsed;
    }
    state[modeKey] = !state[modeKey];
    render();
  }

  // Public API
  function init() {
    if (state.initialized) return;
    state.initialized = true;
    preflight = window.VibeReviewArchitecture?.create({
      t:txt,esc,icon:ico,
      workspace:()=>getHost()?.getState()?.workspaceProfile?.path || "",
      remote:()=>Boolean(window.VibeRemoteSSH?.getSession?.()?.session_id),
      options:()=>window.VibeProjectMap.comparisonOptions(),
      jump:inspectImport
    });
    window.addEventListener("vibedoc:lang-changed", () => {
      if (state.active) render();
    });
    state.workspacePath = getHost()?.getState()?.workspaceProfile?.path || "";
    window.addEventListener("vibedoc:workspace-changed", (event) => {
      const path = event.detail?.workspace?.path || "";
      preflight?.clear();
      if (path === state.workspacePath) {
        if (state.active) mountPreflight(document.getElementById("review-stage-root"));
        return;
      }
      Object.assign(state, {
        workspacePath: path, requestId: state.requestId + 1, loading: false, queueOpen: true,
        selectedProposalId: "", detail: null, proposals: [], authorizations: [], capabilities: null,
        historyData: null, queueFilter: "all", queueQuery: "", banner: null,
        creatorOpen: false, authDrawerOpen: false, decisionReason: "", obsText: "",
      });
      if (state.active) refreshAll();
    });
  }

  function onActivate() {
    state.active = true;
    // Opening a source file from the review must not wipe a pending draft.
    if (state.activatingProposal) return;
    if (state.busyAction || hasReviewDraft() || state.creatorOpen || state.authDrawerOpen) {
      mountPreflight(document.getElementById("review-stage-root"));
      return;
    }
    refreshAll();
  }

  function onDeactivate() {
    state.active = false;
    preflight?.clear();
  }

  // Project Map can pin a jump to the exact revision it previewed.
  async function openProposal(proposalId, expectedPath, expectedBinding) {
    if (!proposalId || !expectedPath || state.busyAction) return false;
    const tab = document.querySelector('.mode-tab[data-mode="review"]');
    if (!tab) return false;
    if (hasReviewDraft() || state.creatorOpen || state.authDrawerOpen) {
      const request = state.requestId;
      const origin = document.querySelector(".mode-tab.active");
      if (!(await canLeaveReview(true)) || state.busyAction || state.requestId !== request ||
          document.querySelector(".mode-tab.active") !== origin) return false;
    }
    // The tab may refuse activation during a save or workspace switch. Never discard a draft in that case.
    state.activatingProposal = true;
    try { tab.click(); } finally { state.activatingProposal = false; }
    if (!state.active) return false;
    Object.assign(state, {
      queueOpen: true, selectedProposalId: "", detail: null, banner: null,
      creatorOpen: false, authDrawerOpen: false,
    });
    const loaded = await refreshAll(proposalId, expectedPath, expectedBinding);
    if (!loaded || !state.active || state.selectedProposalId !== proposalId) return false;
    document.getElementById("review-stage-root")?.querySelector("#rev-detail-title")?.focus();
    return true;
  }

  async function openCreateFromCandidate(opts) {
    const o = opts || {};
    const reviewTab = document.querySelector('.mode-tab[data-mode="review"]');
    if (reviewTab) reviewTab.click();
    state.active = true;
    if (!(await canLeaveReview())) return;
    if (o.targetPath && typeof o.candidateText === "string") {
      try {
        const created = await apiPost("/api/review/proposals", {
          target_path: o.targetPath,
          candidate_text: o.candidateText,
          title: o.title || `Candidate: ${o.targetPath.split("/").pop()}`,
          reason: o.reason || txt("来自协作 Lab 的候选修改", "Candidate sent from Collab Lab"),
          is_demo: Boolean(o.isDemo),
          source_kind: o.sourceKind || "external_unknown",
          run_checks_now: true,
        });
        state.activeSubTab = "changes";
        state.banner = { kind: "ok", text: txt("候选已送入统一变更审查并完成检查", "Candidate imported into Change Review and checked") };
        await refreshAll(created.proposal.proposal_id);
        return;
      } catch (err) {
        state.banner = { kind: "err", text: err.message };
      }
    }
    await refreshAll();
  }

  return {
    init,
    onActivate,
    onDeactivate,
    refreshAll,
    openProposal,
    openCreateFromCandidate,
  };
})();
