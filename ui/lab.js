/**
 * VibeDoc 人机协作实验室前端模块 (Human-AI Collaboration Lab Workbench)
 *
 * 四阶段人机协作闭环：
 * 1. 权限分工地图 (Ownership Matrix)：可视化分配 @AI:LOCK / EDIT / CONSTRAINT / CONTEXT / SKIP，支持一键新增红线约束
 * 2. 上下文编译器与交接包 (Context Compiler)：硬裁剪 / 软协议双模式、Token 节省统计与一键复制跨模型交接 Prompt
 * 3. AI 提案门禁与安全合并 (Proposal Gate & Diff)：四重门禁校验、LOCK 折叠桩一键还原、行级 Diff、安全写回与撤销
 * 4. 协作审计时间线 & 协议实验基准 (Audit Log & Protocol/Preflight Benchmarks)
 */

window.VibeCollabLab = (function () {
  const state = {
    active: false,
    compileMode: "hard",
    options: {
      fold_lock_body: true,
      strip_skip: true,
      include_context: true,
    },
    handoffOptions: {
      strict_edit_scope: true,
      preserve_signatures: true,
      require_reasoning: false,
      structured_patch_output: false,
    },
    taskBrief: "",
    previewTab: "compare", // "compare" | "handoff" | "json" | "compiled" | "system"
    ownFilter: "all", // "all" | "tagged" | "untagged"
    insertBlockTag: "CONSTRAINT", // "CONSTRAINT" | "CONTEXT" | "SKIP"
    explicitEndMode: false,
    sandboxPath: "",
    sandboxText: null, // null = synced with disk; string = in-memory sandbox boundary draft
    sandboxConfirmed: false,
    sandboxDiffOpen: true,
    sandboxMutating: false,
    sandboxApplying: false,
    packet: null,
    loadingCompile: false,
    candidateText: "",
    simNotice: "",
    review: null,
    loadingReview: false,
    applying: false,
    lastUndoSnapshot: null, // { path, rawText, afterHash }
    auditLog: [],
    benchmarks: null,
    loadingBenchmarks: false,
    statusBanner: null, // { kind: "ok"|"warn"|"err", text: string }
    // 方案 A：外部 AI 实时盯盘与编辑轨迹回放状态
    watch: null,
    watchPollingTimer: null,
    watchSelectedFile: "",
    watchSelectedStep: 0, // 0 = 累计对比 (v0 -> 最新), >0 = 指定步进 vK
    watchBusy: false,
    lastSyncedFileHashes: {},
    // 方案 B：外部 CLI Agent 直连运行器与流式过程状态
    agentPresets: [],
    agentPresetId: "builtin_demo",
    agentMode: "sandbox", // "sandbox" | "workspace"
    agentCustomCmd: "",
    agentRun: null,
    agentPollTimer: null,
    agentStarting: false,
    agentError: "",
    bound: false,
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
      : String(str || "")
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
  }

  function getHostState() {
    return window.VibeDocHost ? window.VibeDocHost.getState() : null;
  }

  function pushAudit(entry) {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const ss = String(now.getSeconds()).padStart(2, "0");
    state.auditLog.unshift(Object.assign({ time: `${hh}:${mm}:${ss}` }, entry));
    if (state.auditLog.length > 20) state.auditLog.pop();
  }

  function getEffectiveText(host) {
    if (!host) return "";
    if (state.sandboxText !== null && state.sandboxPath === host.currentFile) {
      return state.sandboxText;
    }
    return host.currentRawText || "";
  }

  function hasPendingSandboxChanges() {
    const host = getHostState();
    return Boolean(
      host &&
        host.currentFile &&
        state.sandboxText !== null &&
        state.sandboxPath === host.currentFile &&
        state.sandboxText !== host.currentRawText
    );
  }

  async function refreshCompilePacket(clearProposalIfFileChanged) {
    const host = getHostState();
    if (!host || !host.currentFile) return;
    const fileChanged = state.sandboxPath && state.sandboxPath !== host.currentFile;
    if (fileChanged) {
      state.sandboxPath = host.currentFile;
      state.sandboxText = null;
      state.sandboxConfirmed = false;
    } else if (!state.sandboxPath) {
      state.sandboxPath = host.currentFile;
    }
    if (clearProposalIfFileChanged && state.packet && state.packet.filename !== host.currentFile) {
      state.candidateText = "";
      state.review = null;
      state.simNotice = "";
      state.statusBanner = null;
    }
    state.loadingCompile = true;
    render();
    try {
      const res = await fetch("/api/lab/compile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          content: getEffectiveText(host),
          mode: state.compileMode,
          task: state.taskBrief,
          options: state.options,
          handoff_options: state.handoffOptions,
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.packet = data;
      }
    } catch (_e) {
      state.statusBanner = {
        kind: "err",
        text: txt("上下文编译请求失败，请检查本地服务状态。", "Failed to compile collaboration context."),
      };
    } finally {
      state.loadingCompile = false;
      render();
    }
  }

  async function runSandboxMutation(action, payload) {
    const host = getHostState();
    if (!host || !host.currentFile || state.sandboxMutating || state.sandboxApplying) return;
    state.sandboxMutating = true;
    render();
    try {
      const res = await fetch("/api/lab/sandbox/mutate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          content: getEffectiveText(host),
          action,
          payload: Object.assign({ explicit_end: state.explicitEndMode }, payload || {}),
          mode: state.compileMode,
          task: state.taskBrief,
          options: state.options,
          handoff_options: state.handoffOptions,
        }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) {
        state.statusBanner = {
          kind: "err",
          text: out.error || txt("沙盒边界编排操作失败。", "Sandbox boundary update failed."),
        };
        return;
      }
      state.sandboxPath = host.currentFile;
      state.sandboxText = out.new_content === host.currentRawText ? null : out.new_content;
      state.sandboxConfirmed = false;
      if (out.changed) state.sandboxDiffOpen = true;
      if (out.packet) state.packet = out.packet;
      const note = isEn() ? out.note_en : out.note_zh;
      if (out.changed) {
        pushAudit({
          kind: action === "insert_block" ? "constraint" : "tag",
          file: host.currentFile,
          summary: note,
        });
      }
      state.statusBanner = { kind: out.changed ? "ok" : "warn", text: note };
    } catch (_e) {
      state.statusBanner = {
        kind: "err",
        text: txt("沙盒编排请求失败，请检查本地服务。", "Sandbox mutation request failed."),
      };
    } finally {
      state.sandboxMutating = false;
      render();
    }
  }

  async function assignBlockTag(row, newTag) {
    if (!row || row.tag === newTag) return;
    await runSandboxMutation("set_tag", {
      start_line: row.start_line,
      end_line: row.end_line,
      tag: newTag,
    });
  }

  async function addConstraintRule(ruleText, blockTag) {
    const cleaned = String(ruleText || "").trim();
    if (!cleaned) return;
    await runSandboxMutation("insert_block", {
      tag: blockTag || state.insertBlockTag || "CONSTRAINT",
      body: cleaned,
    });
  }

  async function resetSandboxChanges() {
    const host = getHostState();
    if (!host || !host.currentFile) return;
    state.sandboxText = null;
    state.sandboxConfirmed = false;
    pushAudit({
      kind: "undo",
      file: host.currentFile,
      summary: txt("已放弃沙盒边界草稿，恢复与磁盘原文件同步", "Discarded sandbox boundary draft; synced with disk"),
    });
    state.statusBanner = {
      kind: "ok",
      text: txt("已重置沙盒，恢复为磁盘当前版本。", "Sandbox reset to current disk contents."),
    };
    await refreshCompilePacket(false);
  }

  async function applySandboxChangesToDisk() {
    const host = getHostState();
    if (!host || !host.currentFile || !hasPendingSandboxChanges() || !state.sandboxConfirmed || state.sandboxApplying) {
      return;
    }
    const prevRaw = host.currentRawText;
    state.sandboxApplying = true;
    render();
    try {
      const res = await fetch("/api/lab/sandbox/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          new_content: state.sandboxText,
          expected_content: prevRaw,
          expected_workspace: host.workspaceProfile && host.workspaceProfile.path,
          confirmed: true,
          mode: state.compileMode,
          task: state.taskBrief,
          options: state.options,
          handoff_options: state.handoffOptions,
        }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) {
        state.statusBanner = {
          kind: "err",
          text:
            out.error === "document_conflict"
              ? txt("磁盘原文件已被外部修改，已保留你的沙盒草稿；请核对后重试。", "Disk file changed externally; sandbox draft kept.")
              : out.error || txt("写回边界标注失败。", "Failed to apply boundary edits."),
        };
        return;
      }
      state.lastUndoSnapshot = {
        path: host.currentFile,
        rawText: prevRaw,
        afterHash: out.receipt && out.receipt.after_hash,
      };
      state.sandboxText = null;
      state.sandboxConfirmed = false;
      if (out.packet) state.packet = out.packet;
      if (window.VibeDocHost && out.parsed && typeof out.raw_text === "string") {
        window.VibeDocHost.applyExternalDocumentUpdate(out.parsed, out.raw_text);
      }
      pushAudit({
        kind: "merge",
        file: host.currentFile,
        summary: txt(
          `人工确认写回权限边界 (+${out.receipt.added}/-${out.receipt.removed} 行 · #${out.receipt.before_hash} → #${out.receipt.after_hash})`,
          `Human confirmed boundary writeback (+${out.receipt.added}/-${out.receipt.removed} · #${out.receipt.before_hash} → #${out.receipt.after_hash})`
        ),
      });
      state.statusBanner = {
        kind: "ok",
        text: txt(
          `已安全写回 ${host.currentFile}（指纹 #${out.receipt.after_hash}），渲染器与流程图已同步更新。`,
          `Applied boundary changes to ${host.currentFile} (#${out.receipt.after_hash}).`
        ),
      };
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("写回原文档时发生网络或服务错误。", "Error applying sandbox changes.") };
    } finally {
      state.sandboxApplying = false;
      render();
    }
  }

  function downloadTextFile(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType || "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function runSimulation(scenario) {
    const host = getHostState();
    if (!host || !host.currentFile) return;
    state.loadingReview = true;
    state.statusBanner = null;
    render();
    try {
      const res = await fetch("/api/lab/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          original_text: host.currentRawText,
          scenario,
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.candidateText = data.candidate_text || "";
        state.simNotice = isEn() ? data.note_en : data.note_zh;
        await runReview(false);
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("生成模拟提案失败。", "Simulation failed.") };
      state.loadingReview = false;
      render();
    }
  }

  async function runReview(autoRestoreLocks) {
    const host = getHostState();
    if (!host || !host.currentFile) return;
    if (!state.candidateText || !state.candidateText.trim()) {
      state.statusBanner = {
        kind: "warn",
        text: txt("请先粘贴 AI 候选输出，或点击上方「模拟 AI」按钮生成测试提案。", "Paste an AI proposal first, or use a Simulate button."),
      };
      render();
      return;
    }
    state.loadingReview = true;
    render();
    try {
      const res = await fetch("/api/lab/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          original_text: host.currentRawText,
          candidate_text: state.candidateText,
          auto_restore_locks: Boolean(autoRestoreLocks),
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.review = data;
        if (autoRestoreLocks && data.auto_restored_locks > 0) {
          state.candidateText = data.final_text;
          state.statusBanner = {
            kind: "ok",
            text: txt(
              `已自动机械还原 ${data.auto_restored_locks} 个 @AI:LOCK 保护区块并重新完成门禁复审。`,
              `Restored ${data.auto_restored_locks} @AI:LOCK block(s) and re-verified guardrails.`
            ),
          };
        }
        pushAudit({
          kind: data.verdict === "PASS" ? "pass" : data.verdict === "WARN" ? "warn" : "block",
          file: host.currentFile,
          summary: txt(
            `门禁审查 ${data.verdict} (+${data.diff_stats.added}/-${data.diff_stats.removed} 行${
              data.violations.length ? ` · 拦截 ${data.violations.length} 项违规` : ""
            })`,
            `Gate review ${data.verdict} (+${data.diff_stats.added}/-${data.diff_stats.removed}${
              data.violations.length ? ` · ${data.violations.length} violation(s)` : ""
            })`
          ),
        });
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("门禁审查请求失败。", "Review request failed.") };
    } finally {
      state.loadingReview = false;
      render();
    }
  }

  async function applyApprovedProposal() {
    const host = getHostState();
    if (!host || !host.currentFile || !state.review || !state.review.passed || state.applying) return;
    const prevRaw = host.currentRawText;
    state.applying = true;
    render();
    try {
      const res = await fetch("/api/lab/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          candidate_text: state.candidateText,
          expected_content: prevRaw,
          expected_workspace: host.workspaceProfile && host.workspaceProfile.path,
          auto_restore_locks: false,
        }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) {
        state.statusBanner = {
          kind: "err",
          text:
            out.error === "document_conflict"
              ? txt("原文件已发生变化，请刷新后再审查合并。", "File changed externally; refresh before merging.")
              : txt("服务端门禁拒绝写入，请检查违规项。", "Server guardrail blocked write."),
        };
        if (out.review) state.review = out.review;
        return;
      }
      state.lastUndoSnapshot = {
        path: host.currentFile,
        rawText: prevRaw,
        afterHash: out.receipt && out.receipt.after_hash,
      };
      if (window.VibeDocHost) {
        window.VibeDocHost.applyExternalDocumentUpdate(out.parsed, out.raw_text);
      }
      pushAudit({
        kind: "merge",
        file: host.currentFile,
        summary: txt(
          `人工批准合并写回 (${out.receipt.before_hash} → ${out.receipt.after_hash}, +${out.receipt.diff_stats.added}/-${out.receipt.diff_stats.removed})`,
          `Human approved merge (${out.receipt.before_hash} → ${out.receipt.after_hash}, +${out.receipt.diff_stats.added}/-${out.receipt.diff_stats.removed})`
        ),
      });
      state.statusBanner = {
        kind: "ok",
        text: txt(
          `合并成功！已安全写回 ${host.currentFile}（指纹 #${out.receipt.after_hash}），可随时点击「撤销上次合并」回滚。`,
          `Merged cleanly into ${host.currentFile} (#${out.receipt.after_hash}). Undo is available.`
        ),
      };
      state.candidateText = "";
      state.review = null;
      state.simNotice = "";
      await refreshCompilePacket(false);
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("合并写入失败。", "Failed to apply proposal.") };
    } finally {
      state.applying = false;
      render();
    }
  }

  async function undoLastMerge() {
    const snap = state.lastUndoSnapshot;
    if (!snap) return;
    try {
      const res = await fetch("/api/document/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: snap.path, content: snap.rawText }),
      });
      const out = await res.json();
      if (res.ok && out.ok) {
        state.lastUndoSnapshot = null;
        if (window.VibeDocHost) {
          await window.VibeDocHost.reloadCurrentDocument();
        }
        pushAudit({
          kind: "undo",
          file: snap.path,
          summary: txt("已撤销上次人机协作合并，恢复合并前原文件快照", "Reverted last human-AI merge to pre-merge snapshot"),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(`已无损撤销上次合并并恢复 ${snap.path}。`, `Reverted ${snap.path} to pre-merge snapshot.`),
        };
        await refreshCompilePacket(false);
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("撤销合并失败。", "Failed to undo merge.") };
      render();
    }
  }

  async function runBenchmarks() {
    state.loadingBenchmarks = true;
    render();
    try {
      const res = await fetch("/api/lab/benchmarks", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.benchmarks = data;
        pushAudit({
          kind: data.all_passed ? "pass" : "block",
          file: "benchmarks",
          summary: txt(
            `运行内置协议实验：protocol_lab ${data.protocol_lab.passed}/${data.protocol_lab.total} · preflight_lab ${data.preflight_lab.passed}/${data.preflight_lab.total}`,
            `Benchmarks: protocol_lab ${data.protocol_lab.passed}/${data.protocol_lab.total} · preflight_lab ${data.preflight_lab.passed}/${data.preflight_lab.total}`
          ),
        });
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("运行内置协议验证基准失败。", "Failed to run benchmarks.") };
    } finally {
      state.loadingBenchmarks = false;
      render();
    }
  }

  function copyToClipboard(text, btnEl) {
    if (!text) return;
    const done = () => {
      if (!btnEl) return;
      const orig = btnEl.textContent;
      btnEl.textContent = txt("✓ 已复制到剪贴板", "✓ Copied");
      btnEl.classList.add("lab-copied");
      setTimeout(() => {
        btnEl.textContent = orig;
        btnEl.classList.remove("lab-copied");
      }, 1600);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, onDone) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      onDone();
    } catch (_e) {
      // ignore
    }
    document.body.removeChild(ta);
  }

  // ---------------------------------------------------------------------------
  // 方案 A：外部 AI 实时盯盘（Codex / Claude Code / Cursor / Antigravity）
  // ---------------------------------------------------------------------------
  function syncLabTabLiveIndicator() {
    const tabBtn = document.querySelector('.mode-tab[data-mode="lab"]');
    if (!tabBtn) return;
    tabBtn.classList.toggle("lab-watch-live-tab", Boolean(state.watch && state.watch.active));
  }

  function startWatchPollTimer() {
    stopWatchPollTimer();
    state.watchPollingTimer = setInterval(() => {
      if (state.watch && state.watch.active) {
        pollWatchStatus(true);
      }
    }, 1200);
  }

  function stopWatchPollTimer() {
    if (state.watchPollingTimer) {
      clearInterval(state.watchPollingTimer);
      state.watchPollingTimer = null;
    }
  }

  async function startLiveWatch() {
    const host = getHostState();
    const focusFile = (host && host.currentFile) || "";
    state.watchBusy = true;
    renderWatchSlotOnly();
    try {
      const res = await fetch("/api/lab/watch/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          focus_file: focusFile,
          label: "External AI (Codex / Agent)",
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.watch = data;
        state.watchSelectedFile = focusFile;
        state.watchSelectedStep = 0;
        state.lastSyncedFileHashes = {};
        if (data.focus_detail && data.focus_detail.path) {
          state.lastSyncedFileHashes[data.focus_detail.path] = data.focus_detail.current_hash;
        }
        startWatchPollTimer();
        syncLabTabLiveIndicator();
        pushAudit({
          kind: "handoff",
          file: focusFile || "workspace",
          summary: txt(
            `已锁定基线 v0 并开启外部 AI 实时盯盘（追踪 ${data.tracked_files_count} 个文件）`,
            `Locked baseline v0 and started Live Watch (${data.tracked_files_count} files tracked)`
          ),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(
            `实时盯盘已启动！现在可以直接让 Codex / Claude Code / Cursor 编辑项目文件，VibeDoc 将实时捕获每一步改动与红线状态。`,
            `Live Watch active! Let Codex / Claude Code / Cursor edit files — VibeDoc will capture every step and guardrail check live.`
          ),
        };
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("启动实时监听失败。", "Failed to start Live Watch.") };
    } finally {
      state.watchBusy = false;
      render();
    }
  }

  async function stopLiveWatch() {
    stopWatchPollTimer();
    try {
      const res = await fetch("/api/lab/watch/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ focus_file: state.watchSelectedFile || (getHostState() && getHostState().currentFile) || "" }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        state.watch = data;
      }
    } catch (_e) {
      if (state.watch) state.watch.active = false;
    }
    syncLabTabLiveIndicator();
    pushAudit({
      kind: "warn",
      file: "watch",
      summary: txt("已暂停外部 AI 实时监听（历史编辑轨迹与基线快照已保留）", "Paused Live Watch (captured timeline & baselines preserved)"),
    });
    render();
  }

  async function pollWatchStatus(isBackgroundTick) {
    const host = getHostState();
    const targetFile = state.watchSelectedFile || (host && host.currentFile) || "";
    try {
      const url = `/api/lab/watch/status${targetFile ? `?file=${encodeURIComponent(targetFile)}` : ""}`;
      const res = await fetch(url);
      if (!res.ok) return;
      const data = await res.json();
      if (!data.ok) return;

      const prevSteps = (state.watch && state.watch.total_steps) || 0;
      const prevChanged = (state.watch && state.watch.changed_files_count) || 0;
      state.watch = data;
      syncLabTabLiveIndicator();

      if (data.active && !state.watchPollingTimer) {
        startWatchPollTimer();
      } else if (!data.active && state.watchPollingTimer) {
        stopWatchPollTimer();
      }

      // 若当前在 VibeDoc 中打开的文件刚被外部 AI 修改，自动热刷新主文档与权限图
      const openFile = host && host.currentFile;
      if (openFile) {
        const changedMatch = (data.changed_files || []).find((cf) => cf.path === openFile);
        const focusHash =
          (data.focus_detail && data.focus_detail.path === openFile && data.focus_detail.current_hash) ||
          (changedMatch && changedMatch.current_hash) ||
          "";
        if (focusHash && state.lastSyncedFileHashes[openFile] && state.lastSyncedFileHashes[openFile] !== focusHash) {
          state.lastSyncedFileHashes[openFile] = focusHash;
          if (window.VibeDocHost && !window.VibeDocHost.hasUnsavedDraft()) {
            await window.VibeDocHost.reloadCurrentDocument();
          }
          if (state.active) {
            await refreshCompilePacket(false);
          }
        } else if (focusHash && !state.lastSyncedFileHashes[openFile]) {
          state.lastSyncedFileHashes[openFile] = focusHash;
        }
      }

      // 新外部编辑到达时记录入审计时间线
      if (isBackgroundTick && data.total_steps > prevSteps && data.event_feed && data.event_feed[0]) {
        const ev = data.event_feed[0];
        if (ev.source === "external_ai") {
          pushAudit({
            kind: ev.verdict === "PASS" ? "pass" : ev.verdict === "WARN" ? "warn" : "block",
            file: ev.path,
            summary: txt(
              `捕获外部 AI 编辑 v${ev.step_num} (${ev.verdict} · +${ev.step_added}/-${ev.step_removed})`,
              `Captured external AI edit v${ev.step_num} (${ev.verdict} · +${ev.step_added}/-${ev.step_removed})`
            ),
          });
        }
      }

      if (state.active) {
        if (isBackgroundTick && data.total_steps === prevSteps && data.changed_files_count === prevChanged) {
          // 无新变更时不做 DOM 重绘，保持零抖动
          return;
        }
        renderWatchSlotOnly();
        if (data.total_steps !== prevSteps) {
          renderAuditListOnly();
        }
      }
    } catch (_e) {
      // ignore transient poll error
    }
  }

  async function watchRestoreLocks(relPath) {
    if (!relPath) return;
    state.watchBusy = true;
    renderWatchSlotOnly();
    try {
      const res = await fetch("/api/lab/watch/restore_locks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: relPath }),
      });
      const out = await res.json();
      if (res.ok && out.ok) {
        state.watch = out.watch;
        state.watchSelectedStep = 0;
        if (out.watch && out.watch.focus_detail) {
          state.lastSyncedFileHashes[relPath] = out.watch.focus_detail.current_hash;
        }
        const host = getHostState();
        if (window.VibeDocHost && host && host.currentFile === relPath && out.parsed) {
          window.VibeDocHost.applyExternalDocumentUpdate(out.parsed, out.raw_text);
        }
        pushAudit({
          kind: "pass",
          file: relPath,
          summary: txt(
            `手术式还原 ${out.auto_restored_locks} 个被外部 AI 改动的 @AI:LOCK 区块（保留其余合法改动）`,
            `Surgically restored ${out.auto_restored_locks} @AI:LOCK block(s) while keeping valid edits`
          ),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(
            `已仅还原 ${relPath} 中被改动的 ${out.auto_restored_locks} 个 @AI:LOCK 保护块，外部 AI 的其余合法修改已保留。`,
            `Restored ${out.auto_restored_locks} locked block(s) in ${relPath}; other valid edits preserved.`
          ),
        };
        await refreshCompilePacket(false);
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("局部还原 LOCK 失败。", "Failed to restore LOCK blocks.") };
    } finally {
      state.watchBusy = false;
      render();
    }
  }

  async function watchRevertToStep(relPath, stepNum) {
    if (!relPath) return;
    state.watchBusy = true;
    renderWatchSlotOnly();
    try {
      const res = await fetch("/api/lab/watch/revert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: relPath, step_num: stepNum }),
      });
      const out = await res.json();
      if (res.ok && out.ok) {
        state.watch = out.watch;
        state.watchSelectedStep = 0;
        if (out.watch && out.watch.focus_detail) {
          state.lastSyncedFileHashes[relPath] = out.watch.focus_detail.current_hash;
        }
        const host = getHostState();
        if (window.VibeDocHost && host && host.currentFile === relPath && out.parsed) {
          window.VibeDocHost.applyExternalDocumentUpdate(out.parsed, out.raw_text);
        }
        const label = stepNum <= 0 ? txt("基线 v0", "baseline v0") : `v${stepNum}`;
        pushAudit({
          kind: "undo",
          file: relPath,
          summary: txt(`已将文件回退至 ${label}`, `Reverted file to ${label}`),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(`已将 ${relPath} 无损回退至 ${label}。`, `Reverted ${relPath} to ${label}.`),
        };
        await refreshCompilePacket(false);
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("回退文件失败。", "Failed to revert file.") };
    } finally {
      state.watchBusy = false;
      render();
    }
  }

  async function watchRebaseline(relPath) {
    if (!relPath) return;
    state.watchBusy = true;
    renderWatchSlotOnly();
    try {
      const res = await fetch("/api/lab/watch/rebaseline", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: relPath }),
      });
      const out = await res.json();
      if (res.ok && out.ok) {
        state.watch = out.watch;
        state.watchSelectedStep = 0;
        pushAudit({
          kind: "merge",
          file: relPath,
          summary: txt("已认可外部 AI 当前改动并提升为新基线 v0", "Accepted external AI edits as new baseline v0"),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(`已认可 ${relPath} 的当前状态并设为新的协作基线 v0。`, `Promoted ${relPath} to new baseline v0.`),
        };
      }
    } catch (_e) {
      state.statusBanner = { kind: "err", text: txt("更新基线失败。", "Failed to rebaseline file.") };
    } finally {
      state.watchBusy = false;
      render();
    }
  }

  async function copyCodexPrompt(btnEl) {
    const host = getHostState();
    if (!host || !host.currentFile) return;
    try {
      const res = await fetch("/api/lab/watch/codex_prompt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          content: host.currentRawText,
          task: state.taskBrief,
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok && data.prompt) {
        copyToClipboard(data.prompt, btnEl);
        pushAudit({
          kind: "handoff",
          file: host.currentFile,
          summary: txt("已复制 Codex / 外部 Agent 本地直改协作指令", "Copied Codex / external agent direct-edit prompt"),
        });
      }
    } catch (_e) {
      // ignore
    }
  }

  function renderWatchSection() {
    const w = state.watch;
    const isActive = Boolean(w && w.active);
    const changedFiles = (w && w.changed_files) || [];
    const feed = (w && w.event_feed) || [];
    const detail = w && w.focus_detail;

    const radarHtml = changedFiles.length
      ? changedFiles
          .map((cf) => {
            const isSel = detail && detail.path === cf.path;
            const vCls = cf.verdict === "PASS" ? "st-pass" : cf.verdict === "WARN" ? "st-warn" : "st-fail";
            const statusTag = cf.status === "created" ? "NEW" : cf.status === "deleted" ? "DEL" : `${cf.step_count}${txt("步", "s")}`;
            const blocksPreview = (cf.touched_blocks || [])
              .slice(0, 2)
              .map((tb) => {
                const tCls = tb.tag === "LOCK" ? "st-fail" : tb.tag === "EDIT" ? "st-pass" : "lab-bench-tag";
                return `<span class="lab-radar-blk ${tCls}">${tb.tag !== "NONE" ? `@AI:${tb.tag} ` : ""}${esc(tb.signature.slice(0, 26))}</span>`;
              })
              .join("");
            return `
              <div class="lab-radar-card ${isSel ? "selected" : ""} ${!cf.lock_preserved ? "radar-danger" : ""}" data-watch-file="${esc(cf.path)}">
                <div class="lab-radar-top">
                  <span class="lab-radar-name">${esc(cf.icon)} ${esc(cf.path)}</span>
                  <span class="lab-st-pill ${vCls}">${esc(cf.verdict)}</span>
                </div>
                <div class="lab-radar-meta">
                  <span>${esc(statusTag)}</span>
                  <span>+${cf.diff_stats.added} / -${cf.diff_stats.removed}</span>
                  <span>${esc(cf.last_edited_str)}</span>
                  ${!cf.lock_preserved ? `<span class="lab-radar-lock-warn">🚨 LOCK</span>` : ""}
                </div>
                ${blocksPreview ? `<div class="lab-radar-blocks">${blocksPreview}</div>` : ""}
              </div>
            `;
          })
          .join("")
      : `<div class="lab-empty">${
          isActive
            ? txt("🟢 正在监听整个工作区… 用 Codex / Claude Code / Cursor 修改任意文件后，将在此实时显示改动卡片与门禁状态。", "🟢 Watching workspace… Edit any file in Codex / Claude Code / Cursor to see live cards and guardrail status here.")
            : txt("点击右上角「📡 锁定基线并开启监听」后，即可实时旁观 Codex 等外部应用如何一步步编辑你的文件。", "Click 'Lock Baseline & Start Watch' to observe Codex or any external AI editing your files step-by-step.")
        }</div>`;

    let inspectorHtml = "";
    if (detail && (detail.steps.length > 0 || detail.has_changes)) {
      const steps = detail.steps || [];
      const activeStepObj = state.watchSelectedStep > 0 ? steps.find((s) => s.step_num === state.watchSelectedStep) : null;
      const rev = detail.baseline_review;
      const canRestoreLocks = Boolean(rev && !rev.lock_preserved && rev.lock_details && rev.lock_details.length > 0);

      const stepPills = [
        `<button class="lab-step-btn ${!activeStepObj ? "active" : ""}" data-watch-step="0">${txt("📊 累计对比 (v0 → 最新)", "📊 Cumulative (v0 → Latest)")}</button>`,
        ...steps.map((st) => {
          const srcIcon = st.source === "human_restore_lock" ? "🔧" : st.source === "human_revert" ? "↩️" : "🤖";
          const vDot = st.verdict === "BLOCK" ? "🚫" : st.verdict === "WARN" ? "⚠️" : "✅";
          return `<button class="lab-step-btn ${activeStepObj && activeStepObj.step_num === st.step_num ? "active" : ""}" data-watch-step="${st.step_num}">${srcIcon} v${st.step_num} · ${esc(st.time_str)} (+${st.step_diff_stats.added}/-${st.step_diff_stats.removed}) ${vDot}</button>`;
        }),
      ].join("");

      let bodyViewHtml = "";
      if (activeStepObj) {
        const tbHtml = (activeStepObj.touched_blocks || [])
          .map((tb) => {
            const cls = tb.tag === "LOCK" ? "st-fail" : tb.tag === "EDIT" ? "st-pass" : "st-warn";
            return `<span class="lab-gate-chip ${cls}">${tb.tag !== "NONE" ? `@AI:${tb.tag} · ` : ""}${esc(tb.signature)} (${tb.change})</span>`;
          })
          .join("");
        const diffHtml = (activeStepObj.step_diff_lines || [])
          .slice(0, 220)
          .map((dl) => {
            const lockFlag = dl.in_lock ? `<span class="lab-diff-lock-flag">🔒 LOCK</span>` : "";
            return `<div class="lab-diff-line diff-${dl.type} ${dl.in_lock ? "diff-in-lock" : ""}">${lockFlag}<span>${esc(dl.text)}</span></div>`;
          })
          .join("");
        bodyViewHtml = `
          <div class="lab-step-detail-meta">
            <span>${txt(`正在回放第 ${activeStepObj.step_num} 步编辑 (${activeStepObj.time_str})`, `Replaying Step v${activeStepObj.step_num} (${activeStepObj.time_str})`)}</span>
            <button class="btn btn-xs" data-watch-revert="${esc(detail.path)}" data-revert-step="${activeStepObj.step_num}">${txt(`↩️ 回退文件到 v${activeStepObj.step_num}`, `↩️ Revert to v${activeStepObj.step_num}`)}</button>
          </div>
          ${tbHtml ? `<div class="lab-gate-chips">${tbHtml}</div>` : ""}
          <div class="lab-diff-box">
            <div class="lab-diff-head">
              <span>${txt(`📋 本步增量 Diff (v${activeStepObj.step_num - 1} → v${activeStepObj.step_num})`, `📋 Step Delta Diff (v${activeStepObj.step_num - 1} → v${activeStepObj.step_num})`)}</span>
              <span>+${activeStepObj.step_diff_stats.added} / -${activeStepObj.step_diff_stats.removed}</span>
            </div>
            <div class="lab-diff-body">${diffHtml || `<div class="lab-empty">${txt("本步无文本变化", "No text diff in this step")}</div>`}</div>
          </div>
        `;
      } else {
        bodyViewHtml = renderReviewReport(rev);
      }

      inspectorHtml = `
        <div class="lab-watch-inspector">
          <div class="lab-watch-insp-head">
            <div class="lab-watch-insp-title">
              <strong>🔍 ${esc(detail.path)}</strong>
              <span class="lab-hash-cmp">#${esc(detail.baseline_hash)} → #${esc(detail.current_hash)}</span>
            </div>
            <div class="lab-sim-group">
              <button class="btn btn-xs ${canRestoreLocks ? "lab-btn-highlight" : ""}" data-watch-restore="${esc(detail.path)}" ${canRestoreLocks && !state.watchBusy ? "" : "disabled"}>${txt("🔧 仅还原被改 LOCK", "🔧 Restore LOCK Only")}</button>
              <button class="btn btn-xs" data-watch-revert="${esc(detail.path)}" data-revert-step="0" ${detail.has_changes && !state.watchBusy ? "" : "disabled"}>${txt("↩️ 整文件回退基线 v0", "↩️ Revert to Baseline v0")}</button>
              <button class="btn btn-xs btn-primary" data-watch-rebaseline="${esc(detail.path)}" ${detail.has_changes && !state.watchBusy ? "" : "disabled"}>${txt("✅ 认可并设为新基线", "✅ Accept as New Baseline")}</button>
            </div>
          </div>
          <div class="lab-step-strip">${stepPills}</div>
          ${bodyViewHtml}
        </div>
      `;
    }

    const feedHtml = feed.length
      ? `<div class="lab-watch-feed">
          <div class="lab-subblock-title">${txt("⚡ 实时外部编辑事件流（点击跳转回放该步）", "⚡ Live External Edit Stream (Click to replay step)")}</div>
          <div class="lab-audit-list">
            ${feed
              .slice(0, 10)
              .map((ev) => {
                const vCls = ev.verdict === "PASS" ? "audit-pass" : ev.verdict === "WARN" ? "audit-warn" : "audit-block";
                const srcLbl = ev.source === "human_restore_lock" ? "🔧" : ev.source === "human_revert" ? "↩️" : "🤖";
                const blks = (ev.touched_blocks || []).map((b) => b.signature).slice(0, 2).join(", ");
                return `
                  <div class="lab-audit-row lab-feed-clickable" data-feed-file="${esc(ev.path)}" data-feed-step="${ev.step_num}">
                    <span class="lab-audit-time">${esc(ev.time_str)}</span>
                    <span class="lab-audit-tag ${vCls}">${srcLbl} v${ev.step_num} ${esc(ev.verdict)}</span>
                    <span class="lab-audit-file">${esc(ev.path)}</span>
                    <span class="lab-audit-msg">+${ev.step_added}/-${ev.step_removed}${blks ? ` · ${esc(blks)}` : ""}${ev.touches_lock ? " · 🚨 LOCK" : ""}</span>
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>`
      : "";

    return `
      <section class="lab-card lab-watch-card ${isActive ? "watch-active" : ""}" id="lab-sec-watch">
        <div class="lab-card-head">
          <div>
            <h3 class="lab-card-title">
              <span class="lab-live-dot ${isActive ? "is-live" : ""}"></span>
              ${txt("📡 外部 AI 实时盯盘 & 编辑轨迹回放 (Codex / Claude Code / Cursor / Antigravity)", "📡 Live External-AI Watch & Edit Replay (Codex / Claude Code / Cursor)")}
            </h3>
            <p class="lab-card-desc">${
              isActive
                ? txt(
                    `监听中 (基线锁定于 ${w.started_str}) · 追踪 ${w.tracked_files_count} 个文件 · 改动 ${w.changed_files_count} 个 · 捕获 ${w.total_steps} 步编辑`,
                    `Watching (since ${w.started_str}) · ${w.tracked_files_count} tracked · ${w.changed_files_count} changed · ${w.total_steps} edit step(s)`
                  )
                : txt(
                    "锁定全工作区基线 v0 后开启监听，把协作指令发给 Codex 等外部应用，即可实时看它动了哪些文件与语义块，并支持手术式仅还原 LOCK 或按步回退。",
                    "Lock workspace baseline v0, send the handoff prompt to Codex or any external AI, and watch every file/block edit live with surgical LOCK restore & step revert."
                  )
            }</p>
          </div>
          <div class="lab-sim-group">
            ${
              isActive
                ? `<button id="lab-btn-watch-stop" class="btn btn-xs">${txt("⏸ 暂停监听", "⏸ Pause Watch")}</button>
                   <button id="lab-btn-watch-start" class="btn btn-xs">${txt("📸 重设全区基线", "📸 Reset Baseline")}</button>`
                : `<button id="lab-btn-watch-start" class="btn btn-xs btn-primary">${txt("📡 锁定基线并开启监听", "📡 Lock Baseline & Start Watch")}</button>`
            }
            <button id="lab-btn-copy-codex" class="btn btn-xs">${txt("📋 复制 Codex 协作指令", "📋 Copy Codex Prompt")}</button>
          </div>
        </div>

        <div class="lab-radar-grid">${radarHtml}</div>
        ${inspectorHtml}
        ${feedHtml}
      </section>
    `;
  }

  function renderWatchSlotOnly() {
    const slot = document.getElementById("lab-watch-slot");
    if (!slot) return;
    slot.innerHTML = renderWatchSection();
    bindWatchEvents(slot);
  }

  function renderAuditListOnly() {
    const listEl = document.querySelector("#lab-sec-audit .lab-audit-list");
    if (!listEl) return;
    listEl.innerHTML = state.auditLog.length
      ? state.auditLog
          .map(
            (a) => `
              <div class="lab-audit-row">
                <span class="lab-audit-time">${esc(a.time)}</span>
                <span class="lab-audit-tag audit-${esc(a.kind)}">${esc(a.kind.toUpperCase())}</span>
                <span class="lab-audit-file">${esc(a.file)}</span>
                <span class="lab-audit-msg">${esc(a.summary)}</span>
              </div>
            `
          )
          .join("")
      : `<div class="lab-empty">${txt("尚无协作审计记录。", "No audit entries yet.")}</div>`;
  }

  function bindWatchEvents(container) {
    const startBtn = container.querySelector("#lab-btn-watch-start");
    if (startBtn) startBtn.addEventListener("click", startLiveWatch);

    const stopBtn = container.querySelector("#lab-btn-watch-stop");
    if (stopBtn) stopBtn.addEventListener("click", stopLiveWatch);

    const codexBtn = container.querySelector("#lab-btn-copy-codex");
    if (codexBtn) codexBtn.addEventListener("click", () => copyCodexPrompt(codexBtn));

    container.querySelectorAll("[data-watch-file]").forEach((card) => {
      card.addEventListener("click", async () => {
        const f = card.getAttribute("data-watch-file");
        if (!f) return;
        state.watchSelectedFile = f;
        state.watchSelectedStep = 0;
        if (window.VibeDocHost) {
          await window.VibeDocHost.openFile(f);
        }
        await pollWatchStatus(false);
        renderWatchSlotOnly();
      });
    });

    container.querySelectorAll("[data-watch-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.watchSelectedStep = Number(btn.getAttribute("data-watch-step") || "0");
        renderWatchSlotOnly();
      });
    });

    container.querySelectorAll("[data-feed-file]").forEach((row) => {
      row.addEventListener("click", async () => {
        const f = row.getAttribute("data-feed-file");
        const stNum = Number(row.getAttribute("data-feed-step") || "0");
        if (!f) return;
        state.watchSelectedFile = f;
        state.watchSelectedStep = stNum;
        await pollWatchStatus(false);
        renderWatchSlotOnly();
      });
    });

    container.querySelectorAll("[data-watch-restore]").forEach((btn) => {
      btn.addEventListener("click", () => watchRestoreLocks(btn.getAttribute("data-watch-restore")));
    });

    container.querySelectorAll("[data-watch-revert]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const f = btn.getAttribute("data-watch-revert");
        const stNum = Number(btn.getAttribute("data-revert-step") || "0");
        watchRevertToStep(f, stNum);
      });
    });

    container.querySelectorAll("[data-watch-rebaseline]").forEach((btn) => {
      btn.addEventListener("click", () => watchRebaseline(btn.getAttribute("data-watch-rebaseline")));
    });
  }

  // ---------------------------------------------------------------------------
  // 方案 B：外部 CLI Agent 直连运行器与实时流式事件面板
  // ---------------------------------------------------------------------------
  async function loadAgentPresets() {
    try {
      const res = await fetch("/api/lab/agent/presets");
      const data = await res.json();
      if (res.ok && data.ok && Array.isArray(data.presets)) {
        state.agentPresets = data.presets;
        renderAgentSlotOnly();
      }
    } catch (_e) {
      // ignore
    }
  }

  function stopAgentPollTimer() {
    if (state.agentPollTimer) {
      clearInterval(state.agentPollTimer);
      state.agentPollTimer = null;
    }
  }

  function startAgentPollTimer() {
    stopAgentPollTimer();
    state.agentPollTimer = setInterval(() => {
      pollAgentStatus();
    }, 450);
  }

  async function startAgentRun() {
    const host = getHostState();
    if (!host || !host.currentFile || state.agentStarting) return;
    state.agentStarting = true;
    state.agentError = "";
    renderAgentSlotOnly();
    try {
      const res = await fetch("/api/lab/agent/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: host.currentFile,
          preset_id: state.agentPresetId,
          mode: state.agentMode,
          task: state.taskBrief,
          custom_cmd: state.agentCustomCmd,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        state.agentError = data.error || txt("启动 CLI Agent 失败。", "Failed to start CLI agent.");
        renderAgentSlotOnly();
        return;
      }
      state.agentRun = data.run;
      pushAudit({
        kind: "handoff",
        file: host.currentFile,
        summary: txt(
          `启动 CLI Agent [${state.agentPresetId}] (${state.agentMode.toUpperCase()} 模式)`,
          `Started CLI Agent [${state.agentPresetId}] (${state.agentMode.toUpperCase()})`
        ),
      });
      if (state.agentMode === "workspace") {
        await pollWatchStatus(false);
      }
      startAgentPollTimer();
      renderAgentSlotOnly();
      renderAuditListOnly();
    } catch (_e) {
      state.agentError = txt("无法连接到本地 Agent 运行接口。", "Cannot connect to local agent runner API.");
      renderAgentSlotOnly();
    } finally {
      state.agentStarting = false;
    }
  }

  async function cancelAgentRun() {
    if (!state.agentRun) return;
    try {
      const res = await fetch("/api/lab/agent/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: state.agentRun.run_id }),
      });
      const data = await res.json();
      if (res.ok && data.ok && data.run) {
        state.agentRun = data.run;
        renderAgentSlotOnly();
      }
    } catch (_e) {
      // ignore
    }
  }

  async function pollAgentStatus() {
    if (!state.agentRun) {
      stopAgentPollTimer();
      return;
    }
    try {
      const res = await fetch(`/api/lab/agent/status?run_id=${encodeURIComponent(state.agentRun.run_id)}`);
      const data = await res.json();
      if (!res.ok || !data.ok || !data.run) return;
      const prevStatus = state.agentRun.status;
      state.agentRun = data.run;
      renderAgentSlotOnly();

      if (data.run.status !== "running") {
        stopAgentPollTimer();
        if (prevStatus === "running") {
          pushAudit({
            kind: data.run.status === "completed" ? "pass" : data.run.status === "cancelled" ? "warn" : "block",
            file: data.run.path,
            summary: txt(
              `CLI Agent [${data.run.preset_id}] 结束: ${data.run.status} (${data.run.elapsed_sec}s${
                data.run.proposal_changed ? " · 产出候选修改" : ""
              })`,
              `CLI Agent [${data.run.preset_id}] finished: ${data.run.status} (${data.run.elapsed_sec}s)`
            ),
          });
          renderAuditListOnly();
          if (data.run.mode === "workspace") {
            await pollWatchStatus(false);
          }
        }
      }
    } catch (_e) {
      // ignore transient error
    }
  }

  function loadAgentProposalIntoReview() {
    const run = state.agentRun;
    if (!run || !run.proposal_changed || !run.proposal_text) return;
    state.candidateText = run.proposal_text;
    state.review = run.proposal_review || null;
    state.simNotice = txt(
      `已从 CLI Agent [${run.preset_id}] 隔离沙箱载入候选修改，请在下方审阅 Diff 并决定是否批准写回。`,
      `Loaded candidate edit from CLI Agent [${run.preset_id}] sandbox. Review the diff below before merging.`
    );
    state.statusBanner = {
      kind: "ok",
      text: txt("已将 CLI Agent 沙箱产出送入「③ 门禁审查与安全合并」区。", "Loaded CLI Agent sandbox output into Gate Review."),
    };
    render();
    const revSec = document.getElementById("lab-sec-review");
    if (revSec) revSec.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderAgentSection() {
    const presets = state.agentPresets.length
      ? state.agentPresets
      : [{ id: "builtin_demo", name_zh: "🧪 内置演示 Agent (离线)", name_en: "🧪 Builtin Demo Agent", desc_zh: "", desc_en: "", available: true }];
    const activePreset = presets.find((p) => p.id === state.agentPresetId) || presets[0];
    const run = state.agentRun;
    const isRunning = Boolean(run && run.status === "running");

    const presetPillsHtml = presets
      .map((p) => {
        const isSel = p.id === state.agentPresetId;
        const name = isEn() ? p.name_en : p.name_zh;
        const availDot = p.available
          ? `<span class="lab-avail-dot is-ok" title="${esc(p.binary || "ready")}"></span>`
          : `<span class="lab-avail-dot is-miss" title="${txt("未在本机 PATH 检测到", "Not found in PATH")}"></span>`;
        return `<button class="lab-preset-pill ${isSel ? "active" : ""} ${p.available ? "" : "not-installed"}" data-agent-preset="${esc(p.id)}" ${isRunning ? "disabled" : ""}>${availDot}${esc(name)}</button>`;
      })
      .join("");

    const presetDesc = activePreset ? (isEn() ? activePreset.desc_en : activePreset.desc_zh) : "";
    const missingWarn =
      activePreset && !activePreset.available
        ? `<div class="lab-alert-item alert-warn">⚠️ ${txt(
            `当前未在本机 PATH 检测到 ${activePreset.name_zh}（安装并登录后刷新即可自动识别；现在可先选用「🧪 内置演示 Agent」体验完整流式链路）。`,
            `${activePreset.name_en} not detected in PATH. Install it or try the Builtin Demo Agent.`
          )}</div>`
        : "";

    const customInputHtml =
      state.agentPresetId === "custom"
        ? `<div class="lab-task-row">
            <label class="lab-field-label" for="lab-agent-custom-cmd">${txt("命令模板：", "Command:")}</label>
            <input id="lab-agent-custom-cmd" type="text" class="path-input-control" value="${esc(state.agentCustomCmd)}" placeholder="python3 adapter.py {file} {prompt_file}" ${isRunning ? "disabled" : ""} />
          </div>`
        : "";

    let consoleHtml = "";
    if (run) {
      const stCls =
        run.status === "completed"
          ? "st-pass"
          : run.status === "running"
          ? "st-warn"
          : "st-fail";
      const stLabel =
        run.status === "running"
          ? txt(`⏳ 运行中 · ${run.elapsed_sec}s`, `⏳ Running · ${run.elapsed_sec}s`)
          : run.status === "completed"
          ? txt(`✅ 已完成 · ${run.elapsed_sec}s`, `✅ Completed · ${run.elapsed_sec}s`)
          : run.status === "cancelled"
          ? txt(`🚫 已停止 · ${run.elapsed_sec}s`, `🚫 Cancelled · ${run.elapsed_sec}s`)
          : txt(`❌ ${run.status} · ${run.elapsed_sec}s`, `❌ ${run.status} · ${run.elapsed_sec}s`);

      const eventsHtml = (run.events || [])
        .map(
          (ev) => `
            <div class="lab-stream-row kind-${esc(ev.kind)}">
              <span class="lab-stream-time">${esc(ev.time_str)}</span>
              <span class="lab-stream-badge badge-${esc(ev.kind)}">${esc(ev.badge)}</span>
              <span class="lab-stream-text">${esc(ev.text)}</span>
            </div>
          `
        )
        .join("");

      let resultBarHtml = "";
      if (run.status !== "running" && run.proposal_changed && run.proposal_review) {
        const rev = run.proposal_review;
        const vCls = rev.verdict === "PASS" ? "st-pass" : rev.verdict === "WARN" ? "st-warn" : "st-fail";
        resultBarHtml = `
          <div class="lab-agent-result-bar">
            <div class="lab-agent-result-info">
              <span class="lab-st-pill ${vCls}">${esc(rev.verdict)}</span>
              <span>${txt(
                `沙箱产出候选修改 (+${rev.diff_stats.added} / -${rev.diff_stats.removed} 行 · LOCK ${rev.lock_preserved ? "完好" : "异常"})`,
                `Sandbox candidate ready (+${rev.diff_stats.added} / -${rev.diff_stats.removed} · LOCK ${rev.lock_preserved ? "OK" : "FAIL"})`
              )}</span>
            </div>
            ${
              run.mode === "sandbox"
                ? `<button id="lab-btn-agent-load-proposal" class="btn btn-xs btn-primary">${txt("📥 载入到 ③ 门禁审查与合并", "📥 Send to Gate Review")}</button>`
                : `<span class="lab-bench-tag">${txt("已同步至上方实时盯盘雷达", "Synced to Live Watch Radar above")}</span>`
            }
          </div>
        `;
      } else if (run.error) {
        resultBarHtml = `<div class="lab-alert-item alert-fail">❌ ${esc(run.error)}</div>`;
      }

      consoleHtml = `
        <div class="lab-stream-box">
          <div class="lab-stream-head">
            <span class="lab-st-pill ${stCls}">${stLabel}</span>
            <code class="lab-stream-cmd">${esc(run.command_preview)}</code>
          </div>
          <div class="lab-stream-body" id="lab-agent-stream-body">${eventsHtml}</div>
        </div>
        ${resultBarHtml}
      `;
    }

    return `
      <section class="lab-card lab-agent-card ${isRunning ? "agent-running" : ""}" id="lab-sec-agent">
        <div class="lab-card-head">
          <div>
            <h3 class="lab-card-title">${txt("🤖 CLI Agent 直连运行器与过程流（方案 B · 可选）", "🤖 Direct CLI Agent Runner & Live Stream (Plan B · Optional)")}</h3>
            <p class="lab-card-desc">${txt("直接从 Lab 召唤本机 Codex / Claude Code / Gemini / 自定义 CLI 或内置离线演示 Agent，实时查看推理与编辑步骤，默认在隔离沙箱产出候选稿再过门禁。", "Invoke local Codex / Claude Code / Gemini / custom CLI (or offline demo agent) directly with live event streaming and sandboxed proposal review.")}</p>
          </div>
          <div class="lab-mode-switch">
            <button class="btn btn-xs ${state.agentMode === "sandbox" ? "btn-primary" : ""}" data-agent-mode="sandbox" ${isRunning ? "disabled" : ""}>${txt("🛡️ 沙箱提案模式 (默认)", "🛡️ Sandbox Proposal")}</button>
            <button class="btn btn-xs ${state.agentMode === "workspace" ? "btn-primary" : ""}" data-agent-mode="workspace" ${isRunning ? "disabled" : ""}>${txt("📡 工作区直改 (联动盯盘)", "📡 Live Workspace")}</button>
          </div>
        </div>

        <div class="lab-preset-row">${presetPillsHtml}</div>
        ${presetDesc ? `<div class="lab-preset-desc">ℹ️ ${esc(presetDesc)}</div>` : ""}
        ${missingWarn}
        ${customInputHtml}
        ${state.agentError ? `<div class="lab-alert-item alert-fail">🚫 ${esc(state.agentError)}</div>` : ""}

        <div class="lab-review-actions">
          <button id="lab-btn-agent-start" class="btn btn-primary btn-xs" ${isRunning || state.agentStarting || (activePreset && !activePreset.available) ? "disabled" : ""}>${
            isRunning ? txt("⏳ Agent 运行中…", "⏳ Running…") : txt("🚀 启动 Agent 并观看实时流", "🚀 Run Agent & Watch Stream")
          }</button>
          <button id="lab-btn-agent-cancel" class="btn btn-xs" ${isRunning ? "" : "disabled"}>${txt("⏹ 停止运行", "⏹ Stop")}</button>
        </div>

        ${consoleHtml}
      </section>
    `;
  }

  function renderAgentSlotOnly() {
    const slot = document.getElementById("lab-agent-slot");
    if (!slot) return;
    slot.innerHTML = renderAgentSection();
    bindAgentEvents(slot);
    const body = slot.querySelector("#lab-agent-stream-body");
    if (body) body.scrollTop = body.scrollHeight;
  }

  function bindAgentEvents(container) {
    container.querySelectorAll("[data-agent-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.agentPresetId = btn.getAttribute("data-agent-preset") || "builtin_demo";
        state.agentError = "";
        renderAgentSlotOnly();
      });
    });

    container.querySelectorAll("[data-agent-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.agentMode = btn.getAttribute("data-agent-mode") || "sandbox";
        renderAgentSlotOnly();
      });
    });

    const customInp = container.querySelector("#lab-agent-custom-cmd");
    if (customInp) {
      customInp.addEventListener("input", () => {
        state.agentCustomCmd = customInp.value;
      });
    }

    const startBtn = container.querySelector("#lab-btn-agent-start");
    if (startBtn) startBtn.addEventListener("click", startAgentRun);

    const cancelBtn = container.querySelector("#lab-btn-agent-cancel");
    if (cancelBtn) cancelBtn.addEventListener("click", cancelAgentRun);

    const loadBtn = container.querySelector("#lab-btn-agent-load-proposal");
    if (loadBtn) loadBtn.addEventListener("click", loadAgentProposalIntoReview);
  }

  function renderOwnershipSection(pkt) {
    const c = pkt.ownership_summary;
    const total = Math.max(1, c.TOTAL || 1);
    const pct = (n) => ((n / total) * 100).toFixed(1);
    const taggedCount = total - (c.UNMARKED || 0);
    const pendingSandbox = hasPendingSandboxChanges();
    const sdiff = pkt.sandbox_diff || null;
    const preflight = pkt.preflight_status || null;

    const allRows = pkt.ownership_rows || [];
    const filteredRows = allRows.filter((row) => {
      if (state.ownFilter === "tagged") return row.tag !== "NONE";
      if (state.ownFilter === "untagged") return row.tag === "NONE";
      return true;
    });

    const rolePills = [
      { id: "NONE", zh: "普通", en: "Plain" },
      { id: "LOCK", zh: "🔒 LOCK", en: "🔒 LOCK" },
      { id: "EDIT", zh: "✏️ EDIT", en: "✏️ EDIT" },
      { id: "CONSTRAINT", zh: "🛡️ RULE", en: "🛡️ RULE" },
      { id: "CONTEXT", zh: "📘 CTX", en: "📘 CTX" },
      { id: "SKIP", zh: "⏭️ SKIP", en: "⏭️ SKIP" },
    ];

    const rowsHtml = filteredRows
      .map((row) => {
        const badgeCls = row.tag === "NONE" ? "lab-role-none" : `ai-badge-${row.tag.toLowerCase()}`;
        const roleLabel = isEn() ? row.owner_label_en : row.owner_label_zh;
        const callBadge =
          row.called_by_count > 0
            ? `<span class="lab-call-chip" title="${txt("被其他模块调用的次数（高频依赖建议设为 LOCK）", "Times called by other blocks (consider LOCK)")}">⇄ ${txt(`被调用 ${row.called_by_count} 次`, `called ×${row.called_by_count}`)}</span>`
            : "";
        const pillsHtml = rolePills
          .map((rp) => {
            const active = row.tag === rp.id ? "active" : "";
            return `<button type="button" class="lab-role-pill role-${rp.id.toLowerCase()} ${active}" data-seg-id="${esc(row.id)}" data-role="${rp.id}" ${state.sandboxMutating ? "disabled" : ""}>${esc(isEn() ? rp.en : rp.zh)}</button>`;
          })
          .join("");
        return `
          <div class="lab-own-row ${row.tag !== "NONE" ? `own-tag-${row.tag.toLowerCase()}` : ""}" data-row-id="${esc(row.id)}">
            <div class="lab-own-row-main">
              <span class="lab-line-pill">L${row.start_line}-${row.end_line}</span>
              <span class="lab-role-dot ${badgeCls}">${esc(roleLabel)}</span>
              <div class="lab-own-info">
                <div class="lab-own-sig-line">
                  <code class="lab-own-sig">${esc(row.signature)}</code>
                  ${callBadge}
                </div>
                ${row.purpose_comment ? `<span class="lab-own-sub">${esc(row.purpose_comment.slice(0, 86))}</span>` : ""}
              </div>
              <button class="btn btn-xs lab-jump-btn" data-jump-seg="${esc(row.id)}" title="${txt("跳转到架构渲染器查看", "Locate in Renderer")}">↗</button>
            </div>
            <div class="lab-role-pills" role="group" aria-label="${txt("切换模块角色", "Switch block role")}">${pillsHtml}</div>
          </div>
        `;
      })
      .join("");

    let preflightChipHtml = "";
    if (preflight && preflight.supported) {
      const pfCls = preflight.ready ? "st-pass" : "st-warn";
      const pfLabel = preflight.ready
        ? txt("✅ AST 严格门禁就绪", "✅ Strict AST Ready")
        : txt("ℹ️ 轻量标注态", "ℹ️ Lightweight Tags");
      const pfMsg = isEn() ? preflight.message_en : preflight.message_zh;
      preflightChipHtml = `<span class="lab-st-pill ${pfCls}" title="${esc(pfMsg)}">${esc(pfLabel)}</span>`;
    }

    const sandboxBadgeHtml = pendingSandbox
      ? `<span class="lab-st-pill st-warn">${txt("🧪 沙盒预览中（未写磁盘）", "🧪 Sandbox Preview (Unsaved)")}</span>`
      : `<span class="lab-st-pill st-pass">${txt("💾 已与磁盘同步", "💾 Synced with Disk")}</span>`;

    let sandboxDrawerHtml = "";
    if (pendingSandbox && sdiff && sdiff.has_changes) {
      const integrity = sdiff.code_integrity || {};
      const intOk = Boolean(integrity.preserved);
      const intMsg = isEn() ? integrity.summary_en : integrity.summary_zh;
      const diffHtml = (sdiff.diff_lines || [])
        .slice(0, 220)
        .map((dl) => `<div class="lab-diff-line diff-${dl.type}"><span>${esc(dl.text)}</span></div>`)
        .join("");

      sandboxDrawerHtml = `
        <div class="lab-sandbox-drawer" id="lab-sandbox-drawer">
          <div class="lab-sandbox-head">
            <div class="lab-sandbox-head-left">
              <strong>🛡️ ${txt("沙盒边界变更待确认（默认不改动磁盘）", "Pending Sandbox Boundary Changes (Disk Untouched)")}</strong>
              <span class="lab-diff-summary-pill">+${sdiff.added} / -${sdiff.removed}</span>
              <span class="lab-st-pill ${intOk ? "st-pass" : "st-warn"}">${intOk ? txt("✅ 业务源码无损", "✅ Source Intact") : txt("⚠️ 请核对代码变更", "⚠️ Check Source Diff")}</span>
            </div>
            <div class="lab-sandbox-head-actions">
              <button type="button" id="lab-btn-toggle-sdiff" class="btn btn-xs">${state.sandboxDiffOpen ? txt("收起 Diff", "Hide Diff") : txt("展开 Diff", "Show Diff")}</button>
              <button type="button" id="lab-btn-sandbox-reset" class="btn btn-xs" ${state.sandboxApplying ? "disabled" : ""}>${txt("↺ 放弃沙盒变更", "↺ Discard Draft")}</button>
            </div>
          </div>
          <div class="lab-sandbox-integrity">${esc(intMsg)}</div>
          ${
            state.sandboxDiffOpen
              ? `<div class="lab-diff-box">
                  <div class="lab-diff-head">
                    <span>${txt("磁盘原文 → Lab 沙盒差异预览", "Disk Original → Lab Sandbox Diff")}</span>
                    <span>+${sdiff.added} / -${sdiff.removed}</span>
                  </div>
                  <div class="lab-diff-body">${diffHtml}</div>
                </div>`
              : ""
          }
          <div class="lab-sandbox-confirm-bar">
            <label class="lab-check-item">
              <input type="checkbox" id="lab-sandbox-confirm-cb" ${state.sandboxConfirmed ? "checked" : ""} ${state.sandboxApplying ? "disabled" : ""} />
              <span>${txt("我已核对上方差异，确认将这些 @AI:* 人机边界写回原文档", "I have reviewed the diff above and confirm writing these @AI:* boundaries to disk")}</span>
            </label>
            <button type="button" id="lab-btn-sandbox-apply" class="btn btn-primary btn-xs lab-btn-approve" ${!state.sandboxConfirmed || state.sandboxApplying ? "disabled" : ""}>${
              state.sandboxApplying ? txt("写回中…", "Writing…") : txt("💾 确认写回原文档", "💾 Confirm & Write to Disk")
            }</button>
          </div>
        </div>
      `;
    }

    return `
      <section class="lab-card" id="lab-sec-ownership">
        <div class="lab-card-head">
          <div>
            <div class="lab-title-row">
              <h3 class="lab-card-title">${txt("① 人机权限编排工作台（沙盒优先）", "1. Human ↔ AI Boundary Studio (Sandbox-First)")}</h3>
              ${sandboxBadgeHtml}
              ${preflightChipHtml}
            </div>
            <p class="lab-card-desc">${txt("所有角色切换与规则插入默认在内存沙盒中实时预览，联动下方「人眼 vs AI 视角」与交接包；核对 Diff 并人工勾选确认后才写回原文档。", "All role edits preview live in an isolated sandbox—updating Human vs. AI comparison & handoff packets immediately. Disk is modified only after explicit human diff confirmation.")}</p>
          </div>
          <div class="lab-own-pills">
            <span class="lab-stat-chip chip-lock">🔒 LOCK ${c.LOCK}</span>
            <span class="lab-stat-chip chip-edit">✏️ EDIT ${c.EDIT}</span>
            <span class="lab-stat-chip chip-constraint">🛡️ RULE ${c.CONSTRAINT}</span>
            <span class="lab-stat-chip chip-context">📘 CTX ${c.CONTEXT}</span>
            <span class="lab-stat-chip chip-skip">⏭️ SKIP ${c.SKIP}</span>
            <span class="lab-stat-chip chip-none">📄 ${txt("未标记", "Plain")} ${c.UNMARKED}</span>
          </div>
        </div>

        <div class="lab-coverage-bar" title="${txt("人机权限覆盖分布", "Ownership coverage breakdown")}">
          <span class="cov-seg cov-lock" style="width:${pct(c.LOCK)}%"></span>
          <span class="cov-seg cov-edit" style="width:${pct(c.EDIT)}%"></span>
          <span class="cov-seg cov-constraint" style="width:${pct(c.CONSTRAINT)}%"></span>
          <span class="cov-seg cov-context" style="width:${pct(c.CONTEXT)}%"></span>
          <span class="cov-seg cov-skip" style="width:${pct(c.SKIP)}%"></span>
          <span class="cov-seg cov-none" style="width:${pct(c.UNMARKED)}%"></span>
        </div>

        <div class="lab-own-toolbar">
          <div class="lab-subtabs">
            <button type="button" class="lab-subtab ${state.ownFilter === "all" ? "active" : ""}" data-own-filter="all">${txt(`全部 (${c.TOTAL})`, `All (${c.TOTAL})`)}</button>
            <button type="button" class="lab-subtab ${state.ownFilter === "tagged" ? "active" : ""}" data-own-filter="tagged">${txt(`已分配 (${taggedCount})`, `Governed (${taggedCount})`)}</button>
            <button type="button" class="lab-subtab ${state.ownFilter === "untagged" ? "active" : ""}" data-own-filter="untagged">${txt(`未分配 (${c.UNMARKED})`, `Unmarked (${c.UNMARKED})`)}</button>
          </div>
          <div class="lab-own-actions">
            <button type="button" id="lab-btn-suggest-roles" class="btn btn-xs" ${state.sandboxMutating ? "disabled" : ""} title="${txt("根据调用图被调用次数与函数语义，在沙盒中为未分配模块建议人机边界", "Suggest human-AI roles for unmarked modules using call-graph & signatures in sandbox")}">${txt("✨ 智能建议分工", "✨ Suggest Roles")}</button>
            <button type="button" id="lab-btn-upgrade-explicit" class="btn btn-xs" ${state.sandboxMutating ? "disabled" : ""} title="${txt("在沙盒中为现有 @AI:* 区块补齐显式 ID 与 @AI:END，兼容 Python AST 门禁", "Upgrade existing @AI:* blocks to explicit ID + @AI:END boundaries in sandbox")}">${txt("🔧 升级显式 @AI:END", "🔧 Upgrade @AI:END")}</button>
            <label class="lab-check-item" title="${txt("开启后，切换角色或插入区块时自动生成显式 ID 与 @AI:END 闭合标记", "Wrap new tags with explicit block IDs and @AI:END markers")}">
              <input type="checkbox" id="lab-opt-explicit-end" ${state.explicitEndMode ? "checked" : ""} />
              <span>${txt("显式 @AI:END", "Explicit @AI:END")}</span>
            </label>
          </div>
        </div>

        <div class="lab-own-list">${rowsHtml || `<div class="lab-empty">${txt("当前筛选条件下暂无模块", "No blocks match current filter")}</div>`}</div>

        <div class="lab-add-rule-row">
          <select id="lab-insert-tag-select" class="select-control lab-insert-tag-select" title="${txt("选择要插入到沙盒的协作块类型", "Select protocol block type to insert into sandbox")}">
            <option value="CONSTRAINT" ${state.insertBlockTag === "CONSTRAINT" ? "selected" : ""}>🛡️ @AI:CONSTRAINT</option>
            <option value="CONTEXT" ${state.insertBlockTag === "CONTEXT" ? "selected" : ""}>📘 @AI:CONTEXT</option>
            <option value="SKIP" ${state.insertBlockTag === "SKIP" ? "selected" : ""}>⏭️ @AI:SKIP</option>
          </select>
          <input id="lab-new-rule-input" type="text" class="path-input-control" placeholder="${txt("输入红线约束或协作背景，例如：FORBID_IMPORT: requests, torch", "Enter guardrail or context note, e.g. FORBID_IMPORT: requests, torch")}" />
          <button type="button" id="lab-btn-add-rule" class="btn btn-xs" ${state.sandboxMutating ? "disabled" : ""}>${txt("+ 插入到沙盒", "+ Insert to Sandbox")}</button>
        </div>

        ${sandboxDrawerHtml}
      </section>
    `;
  }

  function renderHumanVsAiCompare(pkt) {
    const blocks = pkt.comparison_blocks || [];
    if (!blocks.length) {
      return `<div class="lab-empty">${txt("当前文档暂无可对比的区块。", "No segments available for comparison.")}</div>`;
    }

    const visMeta = {
      shielded: { cls: "vis-shielded", zh: "🛡️ 折叠为签名桩", en: "🛡️ Folded to Stub" },
      stripped: { cls: "vis-stripped", zh: "✂️ 物理剥离", en: "✂️ Stripped" },
      focus: { cls: "vis-focus", zh: "🎯 AI 焦点工作区", en: "🎯 AI Focus Target" },
      pinned: { cls: "vis-pinned", zh: "📌 红线置顶强调", en: "📌 Pinned Rule" },
      context: { cls: "vis-context", zh: "📘 共享背景", en: "📘 Shared Context" },
      omitted_context: { cls: "vis-stripped", zh: "💤 背景已省略", en: "💤 Context Omitted" },
      soft_lock: { cls: "vis-soft", zh: "💬 软锁（全文可见）", en: "💬 Soft Lock (Visible)" },
      soft_skip: { cls: "vis-soft", zh: "💬 软忽略（全文可见）", en: "💬 Soft Skip (Visible)" },
      passthrough: { cls: "vis-plain", zh: "📄 原文透传", en: "📄 Passthrough" },
    };

    const cardsHtml = blocks
      .map((blk) => {
        const vm = visMeta[blk.visibility] || visMeta.passthrough;
        const badgeCls = blk.tag === "NONE" ? "lab-role-none" : `ai-badge-${blk.tag.toLowerCase()}`;
        const roleLabel = isEn() ? blk.owner_label_en : blk.owner_label_zh;
        const deltaTok = blk.saved_tokens_est || 0;
        const deltaHtml =
          deltaTok > 0
            ? `<span class="lab-delta-pill delta-save">-${deltaTok} tok</span>`
            : deltaTok < 0
            ? `<span class="lab-delta-pill delta-add">+${Math.abs(deltaTok)} tok</span>`
            : `<span class="lab-delta-pill delta-same">±0 tok</span>`;
        const reason = isEn() ? blk.visibility_reason_en : blk.visibility_reason_zh;
        const aiPaneHtml = blk.ai_text
          ? `<pre class="lab-cmp-code"><code>${esc(blk.ai_text)}</code></pre>`
          : `<div class="lab-cmp-stripped">✂️ ${txt("此区块已从 AI 上下文中物理移除（0 Token 占用），彻底避免噪音干扰。", "Physically stripped from AI context (0 tokens) to eliminate distraction.")}</div>`;

        return `
          <div class="lab-cmp-card cmp-${esc(blk.visibility)}">
            <div class="lab-cmp-card-head">
              <div class="lab-cmp-head-left">
                <span class="lab-line-pill">L${blk.start_line}-${blk.end_line}</span>
                <span class="lab-role-dot ${badgeCls}">${esc(roleLabel)}</span>
                <code class="lab-own-sig">${esc(blk.signature)}</code>
              </div>
              <div class="lab-cmp-head-right">
                <span class="lab-vis-badge ${vm.cls}">${esc(isEn() ? vm.en : vm.zh)}</span>
                ${deltaHtml}
              </div>
            </div>
            <div class="lab-cmp-split">
              <div class="lab-cmp-pane pane-human">
                <div class="lab-cmp-pane-label">
                  <span>👤 ${txt("人眼完整视图", "Human Full View")}</span>
                  <span class="lab-cmp-mini-stat">${blk.original_chars} ${txt("字", "ch")} · ~${blk.original_tokens_est} tok</span>
                </div>
                <pre class="lab-cmp-code"><code>${esc(blk.human_text)}</code></pre>
              </div>
              <div class="lab-cmp-pane pane-ai">
                <div class="lab-cmp-pane-label">
                  <span>🤖 ${txt("AI 实际收到上下文", "Compiled AI Context")}</span>
                  <span class="lab-cmp-mini-stat">${blk.compiled_chars} ${txt("字", "ch")} · ~${blk.compiled_tokens_est} tok</span>
                </div>
                ${aiPaneHtml}
              </div>
            </div>
            <div class="lab-cmp-reason">↳ ${esc(reason)}</div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="lab-compare-wrap">
        <div class="lab-compare-banner">
          <span>👤 <strong>${txt("左侧：人类完整代码事实", "Left: Human Ground Truth")}</strong></span>
          <span class="lab-step-arrow">⇄</span>
          <span>🤖 <strong>${txt("右侧：按当前协议编译后发给 AI 的上下文", "Right: Compiled AI Context Payload")}</strong></span>
        </div>
        <div class="lab-compare-list">${cardsHtml}</div>
      </div>
    `;
  }

  function renderCompilerSection(pkt) {
    const m = pkt.metrics;
    const savedPct = Math.round((m.saved_ratio || 0) * 100);
    const savedTok = Math.max(0, m.saved_tokens_est || 0);
    const handoffJsonStr = JSON.stringify(pkt.handoff_json || {}, null, 2);

    let previewBodyHtml = "";
    if (state.previewTab === "compare") {
      previewBodyHtml = renderHumanVsAiCompare(pkt);
    } else {
      const activePreviewText =
        state.previewTab === "compiled"
          ? pkt.compiled_document
          : state.previewTab === "system"
          ? pkt.system_prompt
          : state.previewTab === "json"
          ? handoffJsonStr
          : pkt.handoff_prompt;
      previewBodyHtml = `<pre class="md-code-block lab-preview-code"><code>${esc(activePreviewText)}</code></pre>`;
    }

    const preflightCliHtml =
      pkt.preflight_status && pkt.preflight_status.ready && pkt.preflight_status.cli_preview
        ? `<div class="lab-preflight-cli">
            <span class="lab-field-label">🔒 ${txt("Preflight AST 门禁命令：", "Preflight AST CLI:")}</span>
            <code>${esc(pkt.preflight_status.cli_preview)}</code>
          </div>`
        : "";

    return `
      <section class="lab-card" id="lab-sec-compiler">
        <div class="lab-card-head">
          <div>
            <h3 class="lab-card-title">${txt("② 人眼 vs AI 上下文视角 & 便携任务交接包", "2. Human vs. AI Context View & Portable Handoff Packager")}</h3>
            <p class="lab-card-desc">${txt("逐块对比人类源码与 AI 实际可见上下文、量化 Token 节省率，并一键复制或导出 Markdown / JSON 交接包交付给任意外部 AI。", "Compare Human Ground Truth vs. Compiled AI Context block by block, track token savings, and copy or export Markdown/JSON handoff bundles for any AI agent.")}</p>
          </div>
          <div class="lab-mode-switch">
            <button class="btn btn-xs ${state.compileMode === "hard" ? "btn-primary" : ""}" data-lab-cmode="hard">${txt("🛡️ 硬约束裁剪 (Hard)", "🛡️ Hard Prune")}</button>
            <button class="btn btn-xs ${state.compileMode === "soft" ? "btn-primary" : ""}" data-lab-cmode="soft">${txt("💬 软约束协议 (Soft)", "💬 Soft Prompt")}</button>
          </div>
        </div>

        <div class="lab-compiler-controls">
          <div class="lab-task-row">
            <label class="lab-field-label" for="lab-task-brief">${txt("🎯 本次交接任务指令：", "🎯 Human Task Brief:")}</label>
            <input id="lab-task-brief" type="text" class="path-input-control" value="${esc(state.taskBrief)}" placeholder="${txt("例如：补全输入非空校验并优化边界处理，不要改动任何 LOCK 签名", "e.g. Add input validation in EDIT block without changing locked signatures")}" />
          </div>
          <div class="lab-check-row">
            <label class="lab-check-item ${state.compileMode === "soft" ? "disabled" : ""}">
              <input type="checkbox" id="lab-opt-fold" ${state.options.fold_lock_body ? "checked" : ""} ${state.compileMode === "soft" ? "disabled" : ""} />
              <span>${txt("折叠 @AI:LOCK 实现体（仅留签名+指纹桩）", "Fold @AI:LOCK body to hash stub")}</span>
            </label>
            <label class="lab-check-item ${state.compileMode === "soft" ? "disabled" : ""}">
              <input type="checkbox" id="lab-opt-skip" ${state.options.strip_skip ? "checked" : ""} ${state.compileMode === "soft" ? "disabled" : ""} />
              <span>${txt("物理剥离 @AI:SKIP 噪音", "Strip @AI:SKIP noise")}</span>
            </label>
            <label class="lab-check-item ${state.compileMode === "soft" ? "disabled" : ""}">
              <input type="checkbox" id="lab-opt-ctx" ${state.options.include_context ? "checked" : ""} ${state.compileMode === "soft" ? "disabled" : ""} />
              <span>${txt("包含 @AI:CONTEXT 背景", "Include @AI:CONTEXT")}</span>
            </label>
          </div>
          <div class="lab-check-row lab-contract-row">
            <span class="lab-field-label">${txt("📋 交付契约：", "📋 Contract:")}</span>
            <label class="lab-check-item">
              <input type="checkbox" id="lab-hopt-sig" ${state.handoffOptions.preserve_signatures ? "checked" : ""} />
              <span>${txt("保持公开函数签名", "Preserve public signatures")}</span>
            </label>
            <label class="lab-check-item">
              <input type="checkbox" id="lab-hopt-reason" ${state.handoffOptions.require_reasoning ? "checked" : ""} />
              <span>${txt("先输出思路与风险摘要", "Require plan & risk summary")}</span>
            </label>
            <label class="lab-check-item">
              <input type="checkbox" id="lab-hopt-patch" ${state.handoffOptions.structured_patch_output ? "checked" : ""} />
              <span>${txt("要求结构化 JSON 补丁返回", "Request structured JSON patch")}</span>
            </label>
          </div>
        </div>

        <div class="lab-metrics-grid">
          <div class="lab-metric-box">
            <span class="lab-metric-k">${txt("人眼原文 (Ground Truth)", "Human Original")}</span>
            <strong class="lab-metric-v">${m.original_chars} ${txt("字", "ch")} · ~${m.original_tokens_est} tok</strong>
          </div>
          <div class="lab-metric-box">
            <span class="lab-metric-k">${txt("AI 编译上下文", "Compiled for AI")}</span>
            <strong class="lab-metric-v">${m.compiled_chars} ${txt("字", "ch")} · ~${m.compiled_tokens_est} tok</strong>
          </div>
          <div class="lab-metric-box lab-metric-accent">
            <span class="lab-metric-k">${txt("上下文降噪 / 节省", "Context Saved")}</span>
            <strong class="lab-metric-v">${savedPct}% (~${savedTok} tok · ${m.folded_locks} LOCK · ${m.stripped_skips} SKIP)</strong>
          </div>
          <div class="lab-metric-box">
            <span class="lab-metric-k">${txt("激活协作契约", "Active Contract")}</span>
            <strong class="lab-metric-v">${m.active_constraints} ${txt("条红线", "rules")} · ${m.active_edits} ${txt("处焦点", "edits")}</strong>
          </div>
        </div>

        <div class="lab-preview-toolbar">
          <div class="lab-subtabs">
            <button type="button" class="lab-subtab ${state.previewTab === "compare" ? "active" : ""}" data-lab-ptab="compare">${txt("👁️ 人眼 vs AI 视角", "👁️ Human vs. AI")}</button>
            <button type="button" class="lab-subtab ${state.previewTab === "handoff" ? "active" : ""}" data-lab-ptab="handoff">${txt("📦 完整交接包", "📦 Handoff MD")}</button>
            <button type="button" class="lab-subtab ${state.previewTab === "json" ? "active" : ""}" data-lab-ptab="json">${txt("🧾 结构化 JSON", "🧾 Handoff JSON")}</button>
            <button type="button" class="lab-subtab ${state.previewTab === "compiled" ? "active" : ""}" data-lab-ptab="compiled">${txt("📄 编译后源码", "📄 Compiled Doc")}</button>
            <button type="button" class="lab-subtab ${state.previewTab === "system" ? "active" : ""}" data-lab-ptab="system">${txt("📜 协议 Prompt", "📜 System Prompt")}</button>
          </div>
          <div class="lab-preview-actions">
            <button type="button" id="lab-btn-export-packet" class="btn btn-xs">${txt("⬇️ 导出交接包", "⬇️ Export")}</button>
            <button type="button" id="lab-btn-copy-packet" class="btn btn-primary btn-xs">${txt("📋 复制交接包", "📋 Copy Packet")}</button>
          </div>
        </div>

        ${previewBodyHtml}
        ${preflightCliHtml}
      </section>
    `;
  }

  function renderReviewReport(rev) {
    if (!rev) return "";
    const verdictCls = rev.verdict === "PASS" ? "verdict-pass" : rev.verdict === "WARN" ? "verdict-warn" : "verdict-block";
    const verdictTitle =
      rev.verdict === "PASS"
        ? txt("✅ 门禁通过 (PASS) — 全部约束与保护区完好，可安全批准合并", "✅ PASS — All guardrails satisfied, ready to merge")
        : rev.verdict === "WARN"
        ? txt("⚠️ 提醒确认 (WARN) — 无红线违规，但存在范围或改动提醒", "⚠️ WARN — No hard violations, review warnings before merge")
        : txt("🚫 门禁拦截 (BLOCK) — 检测到保护区被改、折叠未还原或红线违规", "🚫 BLOCKED — Tampered/stubbed LOCK or constraint violation detected");

    const lockRows = (rev.lock_details || [])
      .map((ld) => {
        const stCls = ld.status === "PRESERVED" ? "st-pass" : ld.status === "STUBBED" ? "st-warn" : "st-fail";
        const stText =
          ld.status === "PRESERVED"
            ? txt("✅ 完好", "✅ PRESERVED")
            : ld.status === "STUBBED"
            ? txt("🧩 硬折叠桩 (可还原)", "🧩 STUBBED")
            : ld.status === "TAMPERED"
            ? txt("🚨 已篡改", "🚨 TAMPERED")
            : txt("🚨 已丢失", "🚨 MISSING");
        return `
          <div class="lab-lock-check-row">
            <span class="lab-st-pill ${stCls}">${stText}</span>
            <code class="lab-own-sig">${esc(ld.signature)}</code>
            <span class="lab-hash-cmp">#${esc(ld.original_hash)} → #${esc(ld.candidate_hash)}</span>
          </div>
        `;
      })
      .join("");

    const violationsHtml = (rev.violations || [])
      .map((v) => `<div class="lab-alert-item alert-fail">🚫 ${esc(v)}</div>`)
      .join("");
    const warningsHtml = (rev.warnings || [])
      .map((w) => `<div class="lab-alert-item alert-warn">⚠️ ${esc(w)}</div>`)
      .join("");

    const diffLinesHtml = (rev.diff_lines || [])
      .slice(0, 260)
      .map((dl) => {
        const lockFlag = dl.in_lock ? `<span class="lab-diff-lock-flag">🔒 LOCK</span>` : "";
        return `<div class="lab-diff-line diff-${dl.type} ${dl.in_lock ? "diff-in-lock" : ""}">${lockFlag}<span>${esc(dl.text)}</span></div>`;
      })
      .join("");

    return `
      <div class="lab-review-report">
        <div class="lab-verdict-bar ${verdictCls}">
          <strong>${verdictTitle}</strong>
          <span class="lab-diff-summary-pill">+${rev.diff_stats.added} / -${rev.diff_stats.removed}</span>
        </div>

        <div class="lab-gate-chips">
          <span class="lab-gate-chip ${rev.lock_preserved ? "st-pass" : "st-fail"}">🔒 LOCK: ${rev.lock_preserved ? "OK" : txt("未通过", "FAIL")}</span>
          <span class="lab-gate-chip ${rev.constraint_passed ? "st-pass" : "st-fail"}">🛡️ CONSTRAINT: ${rev.constraint_passed ? "OK" : txt("违规", "FAIL")}</span>
          <span class="lab-gate-chip ${rev.syntax_ok ? "st-pass" : "st-fail"}">⚙️ ${txt("语法", "Syntax")}: ${rev.syntax_ok ? "OK" : "ERR"}</span>
          <span class="lab-gate-chip ${rev.edit_modified ? "st-pass" : "st-warn"}">✏️ EDIT: ${rev.edit_modified ? txt("已演进", "Edited") : txt("无改动", "Unchanged")}</span>
          <span class="lab-gate-chip ${rev.scope_clean ? "st-pass" : "st-warn"}">🧭 Scope: ${rev.scope_clean ? txt("无越界", "Clean") : txt("有漂移", "Drift")}</span>
        </div>

        ${lockRows ? `<div class="lab-lock-checks">${lockRows}</div>` : ""}
        ${violationsHtml}
        ${warningsHtml}

        <div class="lab-diff-box">
          <div class="lab-diff-head">
            <span>${txt("📋 行级差异审阅 (Unified Diff)", "📋 Line-Level Unified Diff")}</span>
            <span>${rev.diff_stats.touches_lock ? txt("🚨 变更触及 LOCK 保护区", "🚨 Touches LOCK region") : txt("未触及 LOCK 行范围", "LOCK ranges untouched")}</span>
          </div>
          <div class="lab-diff-body">
            ${diffLinesHtml || `<div class="lab-empty">${txt("候选稿与原文档无文本差异", "No textual differences from original file")}</div>`}
          </div>
        </div>
      </div>
    `;
  }

  function renderProposalSection() {
    const rev = state.review;
    const canRestore = Boolean(rev && !rev.lock_preserved && rev.lock_details && rev.lock_details.length > 0);
    const canApply = Boolean(rev && rev.passed && rev.diff_stats && rev.diff_stats.has_changes && !state.applying);
    const canUndo = Boolean(state.lastUndoSnapshot);

    return `
      <section class="lab-card" id="lab-sec-review">
        <div class="lab-card-head">
          <div>
            <h3 class="lab-card-title">${txt("③ AI 提案门禁审查与安全合并", "3. AI Proposal Gate, Diff & Safe Merge")}</h3>
            <p class="lab-card-desc">${txt("粘贴 AI 返回的代码/文档，或用一键模拟器体验：自动核对 LOCK 指纹、红线规则与范围漂移，还原被折叠/篡改的锁区后再由人类最终批准落盘。", "Paste AI output (or run a simulator) to verify LOCK integrity, hard constraints, and scope drift before human-approved merge.")}</p>
          </div>
          <div class="lab-sim-group">
            <button class="btn btn-xs" data-lab-sim="compliant">${txt("✅ 模拟合规 AI", "✅ Sim Compliant")}</button>
            <button class="btn btn-xs" data-lab-sim="rogue">${txt("🚨 模拟越权 AI", "🚨 Sim Rogue")}</button>
            <button class="btn btn-xs" data-lab-sim="hard_roundtrip">${txt("🔄 模拟硬编译回流", "🔄 Sim Hard Roundtrip")}</button>
            <button id="lab-btn-clear-cand" class="btn btn-xs">${txt("清空", "Clear")}</button>
          </div>
        </div>

        ${state.simNotice ? `<div class="lab-sim-note">💡 ${esc(state.simNotice)}</div>` : ""}

        <textarea id="lab-candidate-input" class="lab-candidate-textarea" spellcheck="false" placeholder="${txt("在此粘贴 AI 生成的候选完整文档（或点击右上角「模拟 AI」按钮立即体验门禁拦截与一键还原）...", "Paste AI candidate document here, or click a Simulate button above...")}">${esc(state.candidateText)}</textarea>

        <div class="lab-review-actions">
          <button id="lab-btn-review" class="btn btn-primary">${state.loadingReview ? txt("审查中…", "Reviewing…") : txt("🛡️ 运行合规门禁审查", "🛡️ Run Guardrail Review")}</button>
          <button id="lab-btn-restore-lock" class="btn ${canRestore ? "lab-btn-highlight" : ""}" ${canRestore ? "" : "disabled"}>${txt("🔧 自动还原 LOCK 并复审", "🔧 Auto-Restore LOCK & Re-check")}</button>
          <button id="lab-btn-apply" class="btn btn-primary lab-btn-approve" ${canApply ? "" : "disabled"}>${state.applying ? txt("合并中…", "Merging…") : txt("✅ 批准并安全写回原文件", "✅ Approve & Safe Merge")}</button>
          <button id="lab-btn-undo" class="btn" ${canUndo ? "" : "disabled"}>${txt("↩️ 撤销上次合并", "↩️ Undo Last Merge")}</button>
        </div>

        ${renderReviewReport(rev)}
      </section>
    `;
  }

  function renderAuditAndBenchmarksSection() {
    const auditHtml = state.auditLog.length
      ? state.auditLog
          .map(
            (a) => `
              <div class="lab-audit-row">
                <span class="lab-audit-time">${esc(a.time)}</span>
                <span class="lab-audit-tag audit-${esc(a.kind)}">${esc(a.kind.toUpperCase())}</span>
                <span class="lab-audit-file">${esc(a.file)}</span>
                <span class="lab-audit-msg">${esc(a.summary)}</span>
              </div>
            `
          )
          .join("")
      : `<div class="lab-empty">${txt("尚无协作审计记录 — 修改权限、运行门禁或合并提案后将自动记入此时间线。", "No audit entries yet. Ownership edits, reviews, and merges appear here.")}</div>`;

    let benchHtml = `<div class="lab-empty">${txt("点击右上角按钮，一键运行内置的 protocol_lab（软/硬约束对抗）与 preflight_lab（AST 单块门禁）全部 10 项基准场景。", "Click the button above to run all 10 built-in protocol_lab & preflight_lab verification cases.")}</div>`;
    if (state.benchmarks) {
      const pl = state.benchmarks.protocol_lab;
      const pf = state.benchmarks.preflight_lab;
      const plRows = (pl.cases || [])
        .map(
          (c) => `
            <div class="lab-bench-row">
              <span class="lab-st-pill ${c.passed ? "st-pass" : "st-fail"}">${c.passed ? "PASS" : "FAIL"}</span>
              <code>${esc(c.id)}</code>
              <span class="lab-bench-tag">${esc(c.tag)}</span>
              <span>${esc(c.name)}</span>
            </div>
          `
        )
        .join("");
      const pfRows = (pf.cases || [])
        .map(
          (c) => `
            <div class="lab-bench-row">
              <span class="lab-st-pill ${c.passed ? "st-pass" : "st-fail"}">${c.passed ? "PASS" : "FAIL"}</span>
              <code>${esc(c.case)}</code>
              <span class="lab-bench-tag">${esc(c.expected)}</span>
              <span>disk_ok=${String(c.disk_check_passed)} · adapter_calls=${c.adapter_calls}</span>
            </div>
          `
        )
        .join("");
      benchHtml = `
        <div class="lab-bench-grid">
          <div class="lab-bench-panel">
            <div class="lab-bench-title">
              <strong>protocol_lab</strong>
              <span class="lab-st-pill ${pl.all_passed ? "st-pass" : "st-fail"}">${pl.passed}/${pl.total}</span>
            </div>
            ${plRows}
          </div>
          <div class="lab-bench-panel">
            <div class="lab-bench-title">
              <strong>preflight_lab (AST Gate)</strong>
              <span class="lab-st-pill ${pf.all_passed ? "st-pass" : "st-fail"}">${pf.passed}/${pf.total}</span>
            </div>
            ${pfRows}
          </div>
        </div>
      `;
    }

    return `
      <section class="lab-card" id="lab-sec-audit">
        <div class="lab-card-head">
          <div>
            <h3 class="lab-card-title">${txt("④ 协作审计时间线 & 协议验证基准", "4. Collab Audit Timeline & Protocol Benchmarks")}</h3>
            <p class="lab-card-desc">${txt("追踪本次会话中的人机交接与门禁裁决，并可随时复验 VibeDoc 底层协议与 AST 约束前检引擎。", "Track human-AI decisions in this session and run VibeDoc's built-in protocol & AST gate benchmark suites.")}</p>
          </div>
          <button id="lab-btn-benchmarks" class="btn btn-xs">${state.loadingBenchmarks ? txt("运行中…", "Running…") : txt("🧪 运行全部 10 项协议基准", "🧪 Run All 10 Benchmarks")}</button>
        </div>

        <div class="lab-subblock-title">${txt("🕒 本次会话协作审计", "🕒 Session Audit Log")}</div>
        <div class="lab-audit-list">${auditHtml}</div>

        <div class="lab-subblock-title" style="margin-top:12px;">${txt("🔬 内置协议与 AST 门禁基准 (protocol_lab + preflight_lab)", "🔬 Built-in Verification Suites (protocol_lab + preflight_lab)")}</div>
        ${benchHtml}
      </section>
    `;
  }

  function render() {
    const root = document.getElementById("lab-stage-root");
    if (!root) return;
    const activeEl = document.activeElement;
    const savedFocus =
      activeEl && root.contains(activeEl) && activeEl.id
        ? { id: activeEl.id, start: activeEl.selectionStart, end: activeEl.selectionEnd }
        : null;
    const host = getHostState();
    const pkt = state.packet;

    if (!host || !host.currentFile) {
      root.innerHTML = `<div class="lab-empty">${txt("请先在左侧选择任意代码或文档文件以进入人机协作 Lab。", "Select any file from the sidebar to start collaborating.")}</div>`;
      return;
    }

    const langBadge = pkt && pkt.language ? `${pkt.language.icon} ${pkt.language.label}` : "📄 Document";
    const bannerHtml = state.statusBanner
      ? `<div class="lab-status-banner banner-${state.statusBanner.kind}">${esc(state.statusBanner.text)}</div>`
      : "";

    root.innerHTML = `
      <div class="lab-workbench">
        <div class="lab-hero">
          <div class="lab-hero-top">
            <div>
              <h2 class="lab-hero-title">🧪 ${txt("人机协作实验室", "Human-AI Collaboration Lab")}</h2>
              <p class="lab-hero-sub">${txt("划分人类守护与 AI 修改边界 → 编译低噪音交接包 → 门禁审查 AI 提案、一键还原 LOCK 并安全写回", "Assign Human vs. AI boundaries → Compile clean handoff packet → Gate-review AI proposals & safely merge")}</p>
            </div>
            <div class="lab-hero-meta">
              <span class="file-pill">${esc(langBadge)}</span>
              <span class="file-pill">${esc(host.currentFile)}</span>
              ${pkt ? `<span class="file-pill">#${esc(pkt.revision)}</span>` : ""}
            </div>
          </div>
          <div class="lab-pipeline-steps">
            <a href="#lab-sec-watch" class="lab-step-pill">${txt("📡 实时盯盘", "📡 Live Watch")}</a>
            <span class="lab-step-arrow">·</span>
            <a href="#lab-sec-agent" class="lab-step-pill">${txt("🤖 CLI 直连", "🤖 CLI Runner")}</a>
            <span class="lab-step-arrow">→</span>
            <a href="#lab-sec-ownership" class="lab-step-pill">${txt("① 权限分工", "1. Ownership")}</a>
            <span class="lab-step-arrow">→</span>
            <a href="#lab-sec-compiler" class="lab-step-pill">${txt("② 编译派发", "2. Compile")}</a>
            <span class="lab-step-arrow">→</span>
            <a href="#lab-sec-review" class="lab-step-pill">${txt("③ 门禁合并", "3. Gate & Merge")}</a>
            <span class="lab-step-arrow">→</span>
            <a href="#lab-sec-audit" class="lab-step-pill">${txt("④ 审计与基准", "4. Audit & Lab")}</a>
          </div>
        </div>

        ${bannerHtml}
        <div id="lab-watch-slot">${renderWatchSection()}</div>
        <div id="lab-agent-slot">${renderAgentSection()}</div>
        ${pkt ? renderOwnershipSection(pkt) : `<div class="lab-empty">${txt("正在编译文档协作视图…", "Compiling collaboration view…")}</div>`}
        ${pkt ? renderCompilerSection(pkt) : ""}
        ${renderProposalSection()}
        ${renderAuditAndBenchmarksSection()}
      </div>
    `;

    bindEvents(root);
    if (savedFocus) {
      const nextEl = root.querySelector(`#${savedFocus.id}`);
      if (nextEl && typeof nextEl.focus === "function") {
        nextEl.focus({ preventScroll: true });
        if (typeof savedFocus.start === "number" && typeof nextEl.setSelectionRange === "function") {
          try {
            nextEl.setSelectionRange(savedFocus.start, savedFocus.end);
          } catch (_e) {
            // ignore non-text inputs
          }
        }
      }
    }
  }

  function bindEvents(root) {
    const watchSlot = root.querySelector("#lab-watch-slot");
    if (watchSlot) bindWatchEvents(watchSlot);

    const agentSlot = root.querySelector("#lab-agent-slot");
    if (agentSlot) bindAgentEvents(agentSlot);

    // 1. 权限筛选、沙盒一键切换、智能建议、升级显式边界与沙盒确认写回
    root.querySelectorAll("[data-own-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.ownFilter = btn.getAttribute("data-own-filter") || "all";
        render();
      });
    });

    root.querySelectorAll(".lab-role-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const segId = btn.getAttribute("data-seg-id");
        const nextRole = btn.getAttribute("data-role");
        const row = state.packet && (state.packet.ownership_rows || []).find((r) => r.id === segId);
        if (row && nextRole) assignBlockTag(row, nextRole);
      });
    });

    const suggestBtn = root.querySelector("#lab-btn-suggest-roles");
    if (suggestBtn) suggestBtn.addEventListener("click", () => runSandboxMutation("suggest_roles", {}));

    const upgradeBtn = root.querySelector("#lab-btn-upgrade-explicit");
    if (upgradeBtn) upgradeBtn.addEventListener("click", () => runSandboxMutation("upgrade_explicit", {}));

    const explicitCb = root.querySelector("#lab-opt-explicit-end");
    if (explicitCb) {
      explicitCb.addEventListener("change", () => {
        state.explicitEndMode = explicitCb.checked;
      });
    }

    const insertTagSel = root.querySelector("#lab-insert-tag-select");
    if (insertTagSel) {
      insertTagSel.addEventListener("change", () => {
        state.insertBlockTag = insertTagSel.value || "CONSTRAINT";
      });
    }

    // 跳转到架构渲染器对应区块
    root.querySelectorAll(".lab-jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const segId = btn.getAttribute("data-jump-seg");
        if (segId && window.VibeDocHost) {
          window.VibeDocHost.jumpToSegment(segId);
        }
      });
    });

    // 新增红线约束 / 背景 / 私记（写入沙盒）
    const addRuleBtn = root.querySelector("#lab-btn-add-rule");
    const addRuleInput = root.querySelector("#lab-new-rule-input");
    if (addRuleBtn && addRuleInput) {
      const submitRule = () => {
        const val = addRuleInput.value.trim();
        if (val) addConstraintRule(val, state.insertBlockTag);
      };
      addRuleBtn.addEventListener("click", submitRule);
      addRuleInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") submitRule();
      });
    }

    // 沙盒差异预览与显式确认写回
    const toggleSdiffBtn = root.querySelector("#lab-btn-toggle-sdiff");
    if (toggleSdiffBtn) {
      toggleSdiffBtn.addEventListener("click", () => {
        state.sandboxDiffOpen = !state.sandboxDiffOpen;
        render();
      });
    }

    const resetSandboxBtn = root.querySelector("#lab-btn-sandbox-reset");
    if (resetSandboxBtn) resetSandboxBtn.addEventListener("click", resetSandboxChanges);

    const confirmCb = root.querySelector("#lab-sandbox-confirm-cb");
    const applySandboxBtn = root.querySelector("#lab-btn-sandbox-apply");
    if (confirmCb) {
      confirmCb.addEventListener("change", () => {
        state.sandboxConfirmed = confirmCb.checked;
        if (applySandboxBtn) applySandboxBtn.disabled = !state.sandboxConfirmed || state.sandboxApplying;
      });
    }
    if (applySandboxBtn) applySandboxBtn.addEventListener("click", applySandboxChangesToDisk);

    // 2. 编译模式与选项
    root.querySelectorAll("[data-lab-cmode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = btn.getAttribute("data-lab-cmode");
        if (m && m !== state.compileMode) {
          state.compileMode = m;
          refreshCompilePacket(false);
        }
      });
    });

    const optFold = root.querySelector("#lab-opt-fold");
    const optSkip = root.querySelector("#lab-opt-skip");
    const optCtx = root.querySelector("#lab-opt-ctx");
    if (optFold) {
      optFold.addEventListener("change", () => {
        state.options.fold_lock_body = optFold.checked;
        refreshCompilePacket(false);
      });
    }
    if (optSkip) {
      optSkip.addEventListener("change", () => {
        state.options.strip_skip = optSkip.checked;
        refreshCompilePacket(false);
      });
    }
    if (optCtx) {
      optCtx.addEventListener("change", () => {
        state.options.include_context = optCtx.checked;
        refreshCompilePacket(false);
      });
    }

    const hoptSig = root.querySelector("#lab-hopt-sig");
    const hoptReason = root.querySelector("#lab-hopt-reason");
    const hoptPatch = root.querySelector("#lab-hopt-patch");
    if (hoptSig) {
      hoptSig.addEventListener("change", () => {
        state.handoffOptions.preserve_signatures = hoptSig.checked;
        refreshCompilePacket(false);
      });
    }
    if (hoptReason) {
      hoptReason.addEventListener("change", () => {
        state.handoffOptions.require_reasoning = hoptReason.checked;
        refreshCompilePacket(false);
      });
    }
    if (hoptPatch) {
      hoptPatch.addEventListener("change", () => {
        state.handoffOptions.structured_patch_output = hoptPatch.checked;
        refreshCompilePacket(false);
      });
    }

    const taskInput = root.querySelector("#lab-task-brief");
    if (taskInput) {
      let timer = null;
      taskInput.addEventListener("input", () => {
        state.taskBrief = taskInput.value;
        clearTimeout(timer);
        timer = setTimeout(() => refreshCompilePacket(false), 320);
      });
    }

    root.querySelectorAll("[data-lab-ptab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.previewTab = btn.getAttribute("data-lab-ptab") || "compare";
        render();
      });
    });

    const getActivePacketPayload = () => {
      if (!state.packet) return { text: "", ext: "md", mime: "text/markdown;charset=utf-8" };
      if (state.previewTab === "json") {
        return {
          text: JSON.stringify(state.packet.handoff_json || {}, null, 2),
          ext: "json",
          mime: "application/json;charset=utf-8",
        };
      }
      if (state.previewTab === "compiled") {
        return { text: state.packet.compiled_document, ext: "txt", mime: "text/plain;charset=utf-8" };
      }
      if (state.previewTab === "system") {
        return { text: state.packet.system_prompt, ext: "md", mime: "text/markdown;charset=utf-8" };
      }
      return { text: state.packet.handoff_prompt, ext: "md", mime: "text/markdown;charset=utf-8" };
    };

    const copyBtn = root.querySelector("#lab-btn-copy-packet");
    if (copyBtn && state.packet) {
      copyBtn.addEventListener("click", () => {
        const out = getActivePacketPayload();
        copyToClipboard(out.text, copyBtn);
        pushAudit({
          kind: "handoff",
          file: state.packet.filename,
          summary: txt(
            `已复制人机交接包 (${state.previewTab === "json" ? "JSON" : state.compileMode.toUpperCase()} · ~${state.packet.metrics.compiled_tokens_est} tok)`,
            `Copied handoff packet (${state.previewTab === "json" ? "JSON" : state.compileMode.toUpperCase()} · ~${state.packet.metrics.compiled_tokens_est} tok)`
          ),
        });
      });
    }

    const exportBtn = root.querySelector("#lab-btn-export-packet");
    if (exportBtn && state.packet) {
      exportBtn.addEventListener("click", () => {
        const out = getActivePacketPayload();
        const base = String(state.packet.filename || "document").split("/").pop().replace(/[^a-zA-Z0-9._-]+/g, "_");
        const downloadName = `${base}.vibedoc-handoff.${out.ext}`;
        downloadTextFile(downloadName, out.text, out.mime);
        pushAudit({
          kind: "handoff",
          file: state.packet.filename,
          summary: txt(`已导出便携交接包文件：${downloadName}`, `Exported handoff bundle: ${downloadName}`),
        });
        state.statusBanner = {
          kind: "ok",
          text: txt(`已导出交接包：${downloadName}`, `Exported handoff file: ${downloadName}`),
        };
        render();
      });
    }

    // 3. AI 提案输入、模拟、审查、还原、合并、撤销
    const candTa = root.querySelector("#lab-candidate-input");
    if (candTa) {
      candTa.addEventListener("input", () => {
        state.candidateText = candTa.value;
      });
    }

    root.querySelectorAll("[data-lab-sim]").forEach((btn) => {
      btn.addEventListener("click", () => runSimulation(btn.getAttribute("data-lab-sim")));
    });

    const clearBtn = root.querySelector("#lab-btn-clear-cand");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        state.candidateText = "";
        state.review = null;
        state.simNotice = "";
        render();
      });
    }

    const revBtn = root.querySelector("#lab-btn-review");
    if (revBtn) revBtn.addEventListener("click", () => runReview(false));

    const restoreBtn = root.querySelector("#lab-btn-restore-lock");
    if (restoreBtn) restoreBtn.addEventListener("click", () => runReview(true));

    const applyBtn = root.querySelector("#lab-btn-apply");
    if (applyBtn) applyBtn.addEventListener("click", applyApprovedProposal);

    const undoBtn = root.querySelector("#lab-btn-undo");
    if (undoBtn) undoBtn.addEventListener("click", undoLastMerge);

    // 4. 内置基准跑分
    const benchBtn = root.querySelector("#lab-btn-benchmarks");
    if (benchBtn) benchBtn.addEventListener("click", runBenchmarks);
  }

  function init() {
    if (state.bound) return;
    state.bound = true;
    window.addEventListener("vibedoc:document-loaded", () => {
      if (state.active) {
        refreshCompilePacket(true);
      } else {
        state.packet = null;
      }
    });
    window.addEventListener("vibedoc:lang-changed", () => {
      if (state.active) render();
    });
  }

  function onActivate() {
    init();
    state.active = true;
    refreshCompilePacket(true);
    pollWatchStatus(false);
    if (!state.agentPresets.length) loadAgentPresets();
  }

  function onDeactivate() {
    state.active = false;
  }

  function setTaskBrief(brief) {
    state.taskBrief = String(brief || "").trim();
    if (state.active) {
      render();
      refreshCompilePacket(false);
    }
  }

  return {
    init,
    onActivate,
    onDeactivate,
    render,
    refreshCompilePacket,
    setTaskBrief,
    hasPendingSandboxChanges,
  };
})();
