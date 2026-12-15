/**
 * VibeDoc 软件内自动检查与自动下载更新界面控制器 (ui/updater.js)
 *
 * 对接后端 /api/update/* 接口：
 * - 在顶栏偏好气泡 (#prefs-popover) 与独立软件更新弹窗 (#update-modal) 中同步展示：
 *   1. 自动检查更新开关 (auto_check)
 *   2. 自动下载更新开关 (auto_download)
 *   3. 预发布版本开关 (include_prerelease)
 * - 实时展示后台下载进度条、速率、SHA-256 校验状态，以及一键打开安装包 / 在文件夹中显示
 * - 暴露 window.VibeUpdater 供命令面板、偏好气泡与 macOS 原生菜单栏调用
 */

window.VibeUpdater = (function () {
  let initialized = false;
  let modalOpen = false;
  let pollTimer = null;
  let startupTimer = null;
  let statusData = {
    status: "idle",
    current_version: "0.9.0-preview.20",
    latest_version: "",
    has_update: false,
    is_skipped: false,
    no_releases_yet: false,
    repo: "Qinzi27/VibeDoc",
    releases_url: "https://github.com/Qinzi27/VibeDoc/releases",
    platform: { os: "", arch: "", label: "" },
    settings: {
      auto_check: true,
      auto_download: true,
      include_prerelease: false,
      check_interval_hours: 24,
      skipped_version: "",
      last_checked_at: 0,
    },
    release: null,
    asset: null,
    download: {
      downloaded_bytes: 0,
      total_bytes: 0,
      progress_pct: 0,
      speed_bps: 0,
      path: "",
      filename: "",
      expected_sha256: "",
      sha256_actual: "",
      sha256_verified: false,
    },
    error: "",
  };

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function t(key, params) {
    return window.VibeI18n ? window.VibeI18n.t(key, params) : key;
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
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 14 }) : "";
  }

  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return "0 B";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function formatRelativeTime(ts) {
    if (!ts || ts <= 0) return txt("尚未检查", "Never checked");
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (diff < 60) return txt("刚刚检查", "Checked just now");
    if (diff < 3600) {
      const m = Math.floor(diff / 60);
      return isEn() ? `Checked ${m}m ago` : `${m} 分钟前检查`;
    }
    if (diff < 86400) {
      const h = Math.floor(diff / 3600);
      return isEn() ? `Checked ${h}h ago` : `${h} 小时前检查`;
    }
    const d = Math.floor(diff / 86400);
    return isEn() ? `Checked ${d}d ago` : `${d} 天前检查`;
  }

  function syncPolling() {
    const active = statusData.status === "checking" || statusData.status === "downloading";
    if (active && !pollTimer) {
      pollTimer = window.setInterval(() => {
        fetchStatus();
      }, 650);
    } else if (!active && pollTimer) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  async function apiRequest(url, options) {
    try {
      const resp = await fetch(url, options);
      const data = await resp.json();
      if (data && typeof data === "object" && data.status) {
        statusData = Object.assign({}, statusData, data);
        renderAll();
        syncPolling();
        window.dispatchEvent(new CustomEvent("vibedoc:update-status", { detail: getState() }));
      }
      return data;
    } catch (err) {
      return { ok: false, error: String(err) };
    }
  }

  async function fetchStatus() {
    return apiRequest("/api/update/status", { method: "GET" });
  }

  async function updateSettings(patch, opts) {
    const payload = Object.assign({}, patch || {});
    if (opts && opts.autoStartIfAvailable === false) {
      payload.auto_start_if_available = false;
    }
    return apiRequest("/api/update/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  async function checkNow(opts) {
    const o = opts || {};
    const force = o.force !== false;
    const asyncMode = o.async !== false;
    return apiRequest("/api/update/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        force,
        async: asyncMode,
        trigger_auto_download: o.triggerAutoDownload !== false,
      }),
    });
  }

  async function startDownload() {
    return apiRequest("/api/update/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ async: true }),
    });
  }

  async function cancelDownload() {
    return apiRequest("/api/update/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
  }

  async function openInstaller(revealOnly) {
    const res = await apiRequest("/api/update/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reveal: Boolean(revealOnly) }),
    });
    if (!res || !res.ok) {
      const errBox = document.getElementById("update-action-feedback");
      if (errBox) {
        errBox.textContent = (res && res.error) || txt("无法打开安装包", "Failed to open installer");
        errBox.hidden = false;
      }
    }
    return res;
  }

  async function openExternalReleaseUrl(url) {
    if (!url) return;
    try {
      await fetch("/api/open_external", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
    } catch (_) {
      window.open(url, "_blank", "noopener");
    }
  }

  function syncSwitchEl(el, checked) {
    if (!el) return;
    el.setAttribute("aria-checked", checked ? "true" : "false");
    el.classList.toggle("is-on", Boolean(checked));
  }

  function renderPrefsSection() {
    const s = statusData.settings || {};
    syncSwitchEl(document.getElementById("pref-update-auto-check"), Boolean(s.auto_check));
    syncSwitchEl(document.getElementById("pref-update-auto-download"), Boolean(s.auto_download));

    const verEl = document.getElementById("pref-update-version");
    if (verEl) {
      verEl.textContent = `v${statusData.current_version || "0.9.0-preview.20"}`;
    }

    const hintEl = document.getElementById("pref-update-status-hint");
    if (hintEl) {
      const st = statusData.status;
      const lv = statusData.latest_version || "";
      const pct = Math.round((statusData.download && statusData.download.progress_pct) || 0);
      hintEl.className = "prefs-update-hint";
      if (st === "checking") {
        hintEl.textContent = t("upd_status_checking");
      } else if (st === "downloading") {
        hintEl.classList.add("is-accent");
        hintEl.textContent = `${t("upd_status_downloading", { v: lv })} ${pct}%`;
      } else if (st === "downloaded") {
        hintEl.classList.add("is-ready");
        hintEl.textContent = t("upd_status_downloaded", { v: lv });
      } else if (st === "available") {
        hintEl.classList.add("is-accent");
        hintEl.textContent = t("upd_status_available", { v: lv });
      } else if (st === "up_to_date") {
        hintEl.textContent = `${t("upd_status_up_to_date")} · ${formatRelativeTime(s.last_checked_at)}`;
      } else if (st === "error") {
        hintEl.classList.add("is-error");
        hintEl.textContent = statusData.error || t("upd_status_error");
      } else {
        hintEl.textContent = formatRelativeTime(s.last_checked_at);
      }
    }

    const checkBtn = document.getElementById("btn-pref-check-update");
    if (checkBtn) {
      checkBtn.disabled = statusData.status === "checking" || statusData.status === "downloading";
    }
  }

  function renderTopbarAndStatusbar() {
    const pill = document.getElementById("btn-topbar-update");
    const statusBtn = document.getElementById("status-update-btn");
    const st = statusData.status;
    const lv = statusData.latest_version || "";
    const pct = Math.round((statusData.download && statusData.download.progress_pct) || 0);
    const shouldShowPill =
      (st === "available" && !statusData.is_skipped) || st === "downloading" || st === "downloaded";

    if (pill) {
      pill.classList.toggle("hidden", !shouldShowPill);
      pill.classList.toggle("is-ready", st === "downloaded");
      pill.classList.toggle("is-downloading", st === "downloading");
      if (shouldShowPill) {
        let label = t("upd_pill_available", { v: lv });
        let iconName = "arrow-down-circle";
        if (st === "downloading") {
          label = t("upd_pill_downloading", { p: pct });
          iconName = "download";
        } else if (st === "downloaded") {
          label = t("upd_pill_ready", { v: lv });
          iconName = "check-circle";
        }
        pill.innerHTML = `${ico(iconName, 13)}<span>${esc(label)}</span>`;
        pill.title = label;
      }
    }

    if (statusBtn) {
      statusBtn.classList.remove("is-accent", "is-ready");
      if (st === "downloading") {
        statusBtn.classList.add("is-accent");
        statusBtn.textContent = `↓ v${lv} · ${pct}%`;
        statusBtn.title = t("upd_status_downloading", { v: lv });
      } else if (st === "downloaded") {
        statusBtn.classList.add("is-ready");
        statusBtn.textContent = `↑ v${lv} ${txt("就绪", "Ready")}`;
        statusBtn.title = t("upd_status_downloaded", { v: lv });
      } else if (st === "available" && !statusData.is_skipped) {
        statusBtn.classList.add("is-accent");
        statusBtn.textContent = `↑ v${lv}`;
        statusBtn.title = t("upd_status_available", { v: lv });
      } else {
        statusBtn.textContent = `v${statusData.current_version || "0.9.0-preview.20"}`;
        statusBtn.title = txt("查看软件版本与更新设置", "Software version & update settings");
      }
    }
  }

  function renderModal() {
    const modal = document.getElementById("update-modal");
    if (!modal || modal.classList.contains("hidden")) return;

    const s = statusData.settings || {};
    const d = statusData.download || {};
    const st = statusData.status;
    const lv = statusData.latest_version || statusData.current_version || "0.9.0-preview.20";
    const rel = statusData.release;
    const asset = statusData.asset;

    const platBadge = document.getElementById("update-platform-badge");
    if (platBadge) {
      platBadge.textContent = (statusData.platform && statusData.platform.label) || "Desktop";
    }

    const heroEl = document.getElementById("update-status-hero");
    if (heroEl) {
      let heroIcon = "refresh-cw";
      let heroTone = "neutral";
      let heroTitle = t("upd_status_idle");
      let heroSub = `${t("upd_current_ver")}: v${statusData.current_version} · ${formatRelativeTime(s.last_checked_at)}`;

      if (st === "checking") {
        heroIcon = "refresh-cw";
        heroTone = "accent";
        heroTitle = t("upd_status_checking");
        heroSub = `GitHub Releases · ${statusData.repo}`;
      } else if (st === "up_to_date") {
        heroIcon = "check-circle";
        heroTone = "pass";
        heroTitle = t("upd_status_up_to_date");
        heroSub = statusData.no_releases_yet
          ? `${t("upd_current_ver")} v${statusData.current_version} · ${txt("仓库暂无更高发行版", "No newer release published yet")}`
          : `${t("upd_current_ver")} v${statusData.current_version} · ${formatRelativeTime(s.last_checked_at)}`;
      } else if (st === "available") {
        heroIcon = "arrow-down-circle";
        heroTone = "accent";
        heroTitle = t("upd_status_available", { v: lv });
        heroSub = asset
          ? `${t("upd_current_ver")} v${statusData.current_version} → v${lv} · ${asset.name}${asset.size ? ` (${formatBytes(asset.size)})` : ""}`
          : `${t("upd_current_ver")} v${statusData.current_version} → v${lv} · ${txt("请前往 Release 页面选择安装包", "Download manually from Releases page")}`;
      } else if (st === "downloading") {
        heroIcon = "download";
        heroTone = "accent";
        heroTitle = t("upd_status_downloading", { v: lv });
        const speedTxt = d.speed_bps > 0 ? ` · ${formatBytes(d.speed_bps)}/s` : "";
        const sizeTxt = d.total_bytes > 0 ? `${formatBytes(d.downloaded_bytes)} / ${formatBytes(d.total_bytes)}` : formatBytes(d.downloaded_bytes);
        heroSub = `${d.filename || (asset && asset.name) || ""} · ${sizeTxt}${speedTxt}`;
      } else if (st === "downloaded") {
        heroIcon = "shield-check";
        heroTone = "pass";
        heroTitle = t("upd_status_downloaded", { v: lv });
        heroSub = `${d.filename || ""} (${formatBytes(d.downloaded_bytes || d.total_bytes)})`;
      } else if (st === "error") {
        heroIcon = "alert-triangle";
        heroTone = "fail";
        heroTitle = t("upd_status_error");
        heroSub = statusData.error || txt("请检查网络连接后重试", "Please check your network and retry");
      }

      const showProgress = st === "downloading" || st === "downloaded";
      const pct = Math.max(0, Math.min(100, Number(d.progress_pct) || 0));
      const shaBadge =
        st === "downloaded" && d.sha256_actual
          ? `<div class="update-verify-row">
              <span class="update-verify-chip ${d.sha256_verified ? "is-verified" : ""}">
                ${ico("shield-check", 12)}
                <span>${esc(d.sha256_verified ? t("upd_sha_verified") : t("upd_sha_unverified"))}</span>
              </span>
              <code class="update-sha-code" title="${esc(d.sha256_actual)}">${esc(d.sha256_actual.slice(0, 16))}…</code>
            </div>`
          : "";

      heroEl.className = `update-status-hero tone-${heroTone}`;
      heroEl.innerHTML = `
        <div class="update-hero-top">
          <div class="update-hero-icon ${st === "checking" ? "is-spinning" : ""}">${ico(heroIcon, 18)}</div>
          <div class="update-hero-text">
            <div class="update-hero-title">${esc(heroTitle)}</div>
            <div class="update-hero-sub">${esc(heroSub)}</div>
          </div>
          <span class="update-ver-pill">v${esc(statusData.current_version)}${statusData.has_update ? ` → v${esc(lv)}` : ""}</span>
        </div>
        ${
          showProgress
            ? `<div class="update-progress-wrap">
                <div class="update-progress-track">
                  <div class="update-progress-fill ${st === "downloaded" ? "is-complete" : ""}" style="width:${pct}%"></div>
                </div>
                <span class="update-progress-pct">${pct.toFixed(0)}%</span>
              </div>`
            : ""
        }
        ${shaBadge}
      `;
    }

    // Release Notes
    const notesWrap = document.getElementById("update-notes-section");
    const notesBody = document.getElementById("update-notes-body");
    if (notesWrap && notesBody) {
      const showNotes = Boolean(rel && (statusData.has_update || rel.body));
      notesWrap.hidden = !showNotes;
      if (showNotes) {
        notesBody.textContent = (rel && rel.body) || t("upd_notes_empty");
      }
    }

    // Sync Modal switches
    syncSwitchEl(document.getElementById("modal-update-auto-check"), Boolean(s.auto_check));
    syncSwitchEl(document.getElementById("modal-update-auto-download"), Boolean(s.auto_download));
    syncSwitchEl(document.getElementById("modal-update-prerelease"), Boolean(s.include_prerelease));

    // Action Buttons
    const actionsEl = document.getElementById("update-modal-actions");
    if (actionsEl) {
      const buttons = [];
      if (statusData.releases_url) {
        buttons.push(
          `<button type="button" class="btn btn-subtle" data-upd-action="release-page">${ico("external-link", 13)}<span>${esc(t("upd_btn_release_page"))}</span></button>`
        );
      }

      if (st === "downloading") {
        buttons.push(
          `<button type="button" class="btn" data-upd-action="cancel">${ico("x", 13)}<span>${esc(t("upd_btn_cancel"))}</span></button>`
        );
      } else if (st === "downloaded") {
        buttons.push(
          `<button type="button" class="btn" data-upd-action="reveal">${ico("folder-open", 13)}<span>${esc(t("upd_btn_reveal"))}</span></button>`
        );
        buttons.push(
          `<button type="button" class="btn btn-primary" data-upd-action="install">${ico("download", 13)}<span>${esc(t("upd_btn_install"))}</span></button>`
        );
      } else if (st === "available") {
        if (!statusData.is_skipped) {
          buttons.push(
            `<button type="button" class="btn btn-subtle" data-upd-action="skip">${esc(t("upd_btn_skip"))}</button>`
          );
        }
        if (asset) {
          buttons.push(
            `<button type="button" class="btn btn-primary" data-upd-action="download">${ico("download", 13)}<span>${esc(t("upd_btn_download"))}</span></button>`
          );
        } else {
          buttons.push(
            `<button type="button" class="btn btn-primary" data-upd-action="check">${ico("refresh-cw", 13)}<span>${esc(t("upd_btn_check"))}</span></button>`
          );
        }
      } else {
        const disabledAttr = st === "checking" ? "disabled" : "";
        buttons.push(
          `<button type="button" class="btn btn-primary" data-upd-action="check" ${disabledAttr}>${ico("refresh-cw", 13)}<span>${esc(t("upd_btn_check"))}</span></button>`
        );
      }
      actionsEl.innerHTML = buttons.join("");
    }

    const fb = document.getElementById("update-action-feedback");
    if (fb && st !== "error") {
      fb.hidden = true;
    }
  }

  function renderAll() {
    renderPrefsSection();
    renderTopbarAndStatusbar();
    renderModal();
    try {
      window.dispatchEvent(new CustomEvent("vibedoc:update-status", { detail: statusData }));
    } catch (_) {}
  }

  function openModal(opts) {
    const modal = document.getElementById("update-modal");
    if (!modal) return;
    if (window.VibeLayout && window.VibeLayout.setPrefsOpen) {
      window.VibeLayout.setPrefsOpen(false);
    }
    modalOpen = true;
    modal.classList.remove("hidden");
    renderAll();
    fetchStatus();
    if (opts && opts.check) {
      checkNow({ force: true, async: true });
    }
  }

  function closeModal() {
    const modal = document.getElementById("update-modal");
    if (!modal) return;
    modalOpen = false;
    modal.classList.add("hidden");
  }

  function bindSwitch(id, settingKey) {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("click", () => {
      const next = el.getAttribute("aria-checked") !== "true";
      // Optimistic toggle
      statusData.settings = Object.assign({}, statusData.settings, { [settingKey]: next });
      renderAll();
      updateSettings({ [settingKey]: next });
    });
  }

  function bindEvents() {
    bindSwitch("pref-update-auto-check", "auto_check");
    bindSwitch("pref-update-auto-download", "auto_download");
    bindSwitch("modal-update-auto-check", "auto_check");
    bindSwitch("modal-update-auto-download", "auto_download");
    bindSwitch("modal-update-prerelease", "include_prerelease");

    const prefCheckBtn = document.getElementById("btn-pref-check-update");
    if (prefCheckBtn) {
      prefCheckBtn.addEventListener("click", () => {
        checkNow({ force: true, async: true });
      });
    }

    const prefOpenBtn = document.getElementById("btn-pref-open-update-modal");
    if (prefOpenBtn) {
      prefOpenBtn.addEventListener("click", () => openModal());
    }

    const topbarPill = document.getElementById("btn-topbar-update");
    if (topbarPill) {
      topbarPill.addEventListener("click", () => openModal());
    }

    const statusBtn = document.getElementById("status-update-btn");
    if (statusBtn) {
      statusBtn.addEventListener("click", () => openModal());
    }

    const closeBtn = document.getElementById("btn-close-update-modal");
    if (closeBtn) {
      closeBtn.addEventListener("click", closeModal);
    }

    const modal = document.getElementById("update-modal");
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
      });
    }

    const actionsEl = document.getElementById("update-modal-actions");
    if (actionsEl) {
      actionsEl.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-upd-action]");
        if (!btn) return;
        const action = btn.getAttribute("data-upd-action");
        if (action === "check") checkNow({ force: true, async: true });
        else if (action === "download") startDownload();
        else if (action === "cancel") cancelDownload();
        else if (action === "install") openInstaller(false);
        else if (action === "reveal") openInstaller(true);
        else if (action === "skip" && statusData.latest_version) {
          updateSettings({ skipped_version: statusData.latest_version }, { autoStartIfAvailable: false });
        } else if (action === "release-page") {
          openExternalReleaseUrl(statusData.releases_url);
        }
      });
    }

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modalOpen) {
        e.stopPropagation();
        closeModal();
      }
    });

    window.addEventListener("vibedoc:lang-changed", () => renderAll());
  }

  function init() {
    if (initialized) return;
    initialized = true;
    bindEvents();
    renderAll();

    fetchStatus().then((data) => {
      const s = (data && data.settings) || statusData.settings || {};
      if (s.auto_check && (!data || data.status === "idle")) {
        startupTimer = window.setTimeout(() => {
          checkNow({ force: false, async: true, triggerAutoDownload: true });
        }, 2600);
      }
    });
  }

  function toggleAutoDownload() {
    const cur = Boolean(statusData.settings && statusData.settings.auto_download);
    const next = !cur;
    statusData.settings = Object.assign({}, statusData.settings, { auto_download: next });
    renderAll();
    return updateSettings({ auto_download: next });
  }

  function getState() {
    return Object.assign({}, statusData, { modalOpen });
  }

  return {
    init,
    openModal,
    closeModal,
    refreshStatus: fetchStatus,
    checkNow,
    startDownload,
    cancelDownload,
    openInstaller,
    updateSettings,
    toggleAutoDownload,
    getState,
  };
})();
