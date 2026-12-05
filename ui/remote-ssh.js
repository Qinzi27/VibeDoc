/**
 * VibeDoc Remote-SSH 连接管理器 & 轻量化实时网页预览面板 (ui/remote-ssh.js)
 *
 * 1. window.VibeRemoteSSH:
 *    - 底部状态栏 VS Code 风格 `SSH` 徽章 + 左侧栏远程状态横幅
 *    - 双栏连接管理弹窗：自动发现 `~/.ssh/config` 主机、保存连接配置、测试环境、主机指纹核验、
 *      交互式远端目录浏览、动态 SSH 端口转发、以及显式触发的 Web 服务重载/校验命令（Nginx/Caddy/Apache/自定义）
 * 2. window.VibeWebPreview:
 *    - 右侧检查器「预览」标签：支持远程在线 URL、SSH 转发的服务器本地开发端口、以及当前 HTML/SVG 文件预览
 *    - 桌面/平板/手机视口切换、保存或审查写回后自动刷新、外部浏览器一键打开
 */

(function () {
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

  function notify(msg, kind) {
    if (window.VibeToast && window.VibeToast.show) {
      window.VibeToast.show(msg, { kind: kind || "info" });
    }
  }

  async function apiGet(url) {
    const res = await fetch(url);
    const data = await res.json();
    return { ok: res.ok && data.ok !== false, status: res.status, data };
  }

  async function apiPost(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
    const data = await res.json();
    return { ok: res.ok && data.ok !== false, status: res.status, data };
  }

  // ===========================================================================
  // 1. Remote-SSH Manager Controller (window.VibeRemoteSSH)
  // ===========================================================================
  window.VibeRemoteSSH = (function () {
    let initialized = false;
    let modalOpen = false;
    let sshAvailable = true;
    let activeSession = null;
    let profiles = [];
    let sshConfigHosts = [];
    let quickCommands = [];
    let selectedKey = ""; // "profile:<id>" | "config:<alias>" | "new"

    let form = {
      id: "",
      name: "",
      host: "",
      user: "",
      port: "",
      identity_file: "",
      remote_path: "/var/www/html",
      preview_url: "",
      reload_cmd: "",
      auto_refresh_preview: true,
    };

    let busyAction = ""; // "" | "testing" | "connecting" | "browsing" | "cmd" | "forward"
    let feedback = null; // { tone: "ok"|"warn"|"err"|"info", message, details }
    let hostKeyPrompt = null; // { host, port, hostname, fingerprints, raw_entries }
    let browserState = null; // { open, path, parent, writable, dirs, common_web_dirs }
    let cmdOutput = null; // { ok, exit_code, command, duration_ms, stdout, stderr }

    function renderStatusIndicators() {
      const statusBtn = document.getElementById("status-remote-btn");
      const statusLabel = document.getElementById("status-remote-label");
      const sidebarBtn = document.getElementById("btn-open-remote-ssh");
      const bannerEl = document.getElementById("remote-workspace-banner");

      const connected = Boolean(activeSession && activeSession.connected);
      const readonly = connected && activeSession.writable === false;

      if (statusBtn) {
        statusBtn.classList.toggle("is-connected", connected);
        statusBtn.classList.toggle("is-readonly", readonly);
        if (connected) {
          const shortTarget = activeSession.display_target || activeSession.host;
          const roTag = readonly ? (isEn() ? " [RO]" : " [只读]") : "";
          if (statusLabel) statusLabel.textContent = `SSH: ${shortTarget}${roTag}`;
          statusBtn.title = `${txt("已连接 Remote-SSH", "Connected via Remote-SSH")}: ${shortTarget} · ${activeSession.remote_path || ""}`;
        } else {
          if (statusLabel) statusLabel.textContent = txt("远程 SSH", "Remote SSH");
          statusBtn.title = txt("连接 Remote-SSH 远程服务器编辑在线网页", "Connect to a Remote-SSH server");
        }
      }

      if (sidebarBtn) {
        sidebarBtn.classList.toggle("is-connected", connected);
        sidebarBtn.title = connected
          ? `${txt("管理 Remote-SSH 会话", "Manage Remote-SSH")}: ${activeSession.display_target}`
          : txt("连接 Remote-SSH 服务器", "Connect Remote-SSH Server");
      }

      if (bannerEl) {
        if (!connected) {
          bannerEl.classList.add("hidden");
          bannerEl.innerHTML = "";
        } else {
          bannerEl.classList.remove("hidden");
          bannerEl.classList.toggle("is-readonly", readonly);
          const fwdsCount = Array.isArray(activeSession.forwards) ? activeSession.forwards.length : 0;
          bannerEl.innerHTML = `
            <div class="rssh-sb-top">
              <span class="rssh-sb-host" title="${esc(activeSession.display_target)}">
                ${ico("server", 12)}
                <span>SSH · ${esc(activeSession.display_target)}</span>
              </span>
              <button type="button" class="btn-link-xs" data-rssh-sb="manage">${esc(txt("管理", "Manage"))}</button>
            </div>
            <div class="rssh-sb-meta">${esc(activeSession.remote_path || "")}</div>
            <div class="rssh-sb-pills">
              <span class="rssh-chip ${readonly ? "tone-warn" : "tone-ok"}">
                ${readonly ? esc(txt("只读目录", "Read-only")) : esc(txt("可写", "Writable"))}
              </span>
              ${activeSession.latency_ms ? `<span class="rssh-chip">${esc(activeSession.latency_ms)}ms</span>` : ""}
              ${fwdsCount > 0 ? `<span class="rssh-chip">${ico("link", 10)} ${fwdsCount} ${esc(txt("转发", "fwd"))}</span>` : ""}
              ${activeSession.remote_python ? `<span class="rssh-chip">Py ${esc(activeSession.remote_python)}</span>` : ""}
            </div>
            <div class="rssh-sb-actions">
              <button type="button" class="btn btn-xs" data-rssh-sb="preview">${ico("globe", 11)} ${esc(txt("网页预览", "Preview"))}</button>
              <button type="button" class="btn btn-xs" data-rssh-sb="browse">${ico("folder-open", 11)} ${esc(txt("切目录", "Folder"))}</button>
              <button type="button" class="btn btn-xs" data-rssh-sb="disconnect">${ico("unplug", 11)} ${esc(txt("断开", "Disconnect"))}</button>
            </div>
          `;
          bannerEl.querySelectorAll("[data-rssh-sb]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const act = btn.getAttribute("data-rssh-sb");
              if (act === "manage") openModal();
              else if (act === "preview") {
                if (window.VibeLayout) window.VibeLayout.openRightPanel("preview");
              } else if (act === "browse") {
                openModal({ openBrowser: true });
              } else if (act === "disconnect") {
                disconnect();
              }
            });
          });
        }
      }
    }

    function syncSession(sessionObj) {
      activeSession = sessionObj && sessionObj.connected ? sessionObj : null;
      renderStatusIndicators();
      if (window.VibeWebPreview && window.VibeWebPreview.onRemoteSessionChanged) {
        window.VibeWebPreview.onRemoteSessionChanged(activeSession);
      }
      if (modalOpen) renderModal();
    }

    async function refreshStatus() {
      try {
        const res = await apiGet("/api/remote/status");
        if (res.ok && res.data) {
          sshAvailable = Boolean(res.data.ssh_available);
          profiles = Array.isArray(res.data.profiles) ? res.data.profiles : [];
          sshConfigHosts = Array.isArray(res.data.ssh_config_hosts) ? res.data.ssh_config_hosts : [];
          quickCommands = Array.isArray(res.data.quick_commands) ? res.data.quick_commands : [];
          syncSession(res.data.session || null);
        }
      } catch (_) {}
    }

    function selectProfile(p) {
      selectedKey = `profile:${p.id}`;
      hostKeyPrompt = null;
      feedback = null;
      browserState = null;
      form = {
        id: p.id || "",
        name: p.name || "",
        host: p.host || "",
        user: p.user || "",
        port: p.port ? String(p.port) : "",
        identity_file: p.identity_file || "",
        remote_path: p.remote_path || "/var/www/html",
        preview_url: p.preview_url || "",
        reload_cmd: p.reload_cmd || "",
        auto_refresh_preview: p.auto_refresh_preview !== false,
      };
      renderModal();
    }

    function selectConfigHost(h) {
      selectedKey = `config:${h.alias}`;
      hostKeyPrompt = null;
      feedback = null;
      browserState = null;
      form = {
        id: "",
        name: h.alias,
        host: h.alias,
        user: h.user || "",
        port: h.port ? String(h.port) : "",
        identity_file: h.identity_file || "",
        remote_path: "/var/www/html",
        preview_url: "",
        reload_cmd: "",
        auto_refresh_preview: true,
      };
      renderModal();
    }

    function startNewForm() {
      selectedKey = "new";
      hostKeyPrompt = null;
      feedback = null;
      browserState = null;
      form = {
        id: "",
        name: "",
        host: "",
        user: "",
        port: "",
        identity_file: "",
        remote_path: "/var/www/html",
        preview_url: "",
        reload_cmd: "",
        auto_refresh_preview: true,
      };
      renderModal();
    }

    function readFormFromDom() {
      const modal = document.getElementById("remote-ssh-modal");
      if (!modal) return;
      const getVal = (id) => {
        const el = modal.querySelector(`#${id}`);
        return el ? el.value.trim() : "";
      };
      form.name = getVal("rssh-in-name");
      form.host = getVal("rssh-in-host");
      form.user = getVal("rssh-in-user");
      form.port = getVal("rssh-in-port");
      form.identity_file = getVal("rssh-in-key");
      form.remote_path = getVal("rssh-in-path") || "~";
      form.preview_url = getVal("rssh-in-preview");
      form.reload_cmd = getVal("rssh-in-reload");
      const autoEl = modal.querySelector("#rssh-in-autorefresh");
      if (autoEl) form.auto_refresh_preview = Boolean(autoEl.checked);
    }

    function buildPayloadFromForm() {
      readFormFromDom();
      return {
        id: form.id,
        profile_id: form.id,
        name: form.name,
        host: form.host,
        user: form.user,
        port: form.port ? parseInt(form.port, 10) || 0 : 0,
        identity_file: form.identity_file,
        remote_path: form.remote_path || "~",
        preview_url: form.preview_url,
        reload_cmd: form.reload_cmd,
        auto_refresh_preview: form.auto_refresh_preview,
      };
    }

    async function handleSaveProfile() {
      const payload = buildPayloadFromForm();
      if (!payload.host) {
        feedback = { tone: "err", message: txt("请先输入服务器 Host 或 ~/.ssh/config 别名", "Please enter a Host or SSH config alias") };
        renderModal();
        return;
      }
      const res = await apiPost("/api/remote/profiles/save", payload);
      if (!res.ok) {
        feedback = { tone: "err", message: res.data.error || "保存失败" };
        renderModal();
        return;
      }
      profiles = res.data.profiles || profiles;
      if (res.data.profile) {
        form.id = res.data.profile.id;
        selectedKey = `profile:${form.id}`;
      }
      feedback = { tone: "ok", message: txt("已保存远程服务器配置（不包含明文密码）", "Saved remote profile (credentials stay in SSH keys/agent)") };
      notify(feedback.message, "ok");
      renderModal();
    }

    async function handleDeleteProfile(profileId) {
      const res = await apiPost("/api/remote/profiles/delete", { id: profileId });
      if (res.ok) {
        profiles = res.data.profiles || [];
        if (form.id === profileId) startNewForm();
        else renderModal();
        notify(txt("已删除远程配置", "Deleted remote profile"), "info");
      }
    }

    async function handleTestConnection() {
      const payload = buildPayloadFromForm();
      if (!payload.host) {
        feedback = { tone: "err", message: txt("请先输入服务器地址或别名", "Please enter host first") };
        renderModal();
        return;
      }
      busyAction = "testing";
      hostKeyPrompt = null;
      feedback = { tone: "info", message: txt("正在通过 OpenSSH 探测远端 Python 环境与目录权限…", "Probing remote Python environment & folder permissions via OpenSSH…") };
      renderModal();
      try {
        const res = await apiPost("/api/remote/test", payload);
        if (!res.ok) {
          if (res.data.error_code === "host_key_unknown" && res.data.details) {
            hostKeyPrompt = res.data.details;
          }
          feedback = { tone: res.data.error_code === "host_key_unknown" ? "warn" : "err", message: res.data.error || "连接测试失败" };
        } else {
          const d = res.data;
          const pyBadge = d.python_ok ? `Python ${d.python} ✓` : `Python ${d.python} (需要 3.9+)`;
          const dirBadge = !d.path_is_dir
            ? txt("目录不存在", "Directory missing")
            : d.writable
            ? txt("目录可写 ✓", "Writable ✓")
            : txt("目录只读（仅可浏览，无法写回）", "Read-only directory");
          const cacheBadge = d.agent_installed
            ? txt("轻代理已就绪（秒连）", "Agent cached (instant)")
            : txt(`首次连接将自动同步 ~${d.agent_size_kb} KB 轻代理`, `Will upload ~${d.agent_size_kb} KB lightweight agent`);
          feedback = {
            tone: d.python_ok && d.path_is_dir ? (d.writable ? "ok" : "warn") : "warn",
            message: `${d.hostname || d.host} (${d.latency_ms}ms) · ${pyBadge} · ${dirBadge} · ${cacheBadge}`,
          };
        }
      } catch (err) {
        feedback = { tone: "err", message: String(err) };
      } finally {
        busyAction = "";
        renderModal();
      }
    }

    async function handleTrustHostKey() {
      if (!hostKeyPrompt) return;
      busyAction = "testing";
      renderModal();
      try {
        const res = await apiPost("/api/remote/trust_host", {
          host: hostKeyPrompt.host || form.host,
          port: hostKeyPrompt.port || (form.port ? parseInt(form.port, 10) || 0 : 0),
          user: form.user,
          raw_entries: hostKeyPrompt.raw_entries || [],
        });
        if (!res.ok) {
          feedback = { tone: "err", message: res.data.error || "写入 known_hosts 失败" };
        } else {
          hostKeyPrompt = null;
          feedback = { tone: "ok", message: txt("已将主机公钥指纹安全写入 ~/.ssh/known_hosts，现在可以连接。", "Host key added to ~/.ssh/known_hosts. Ready to connect.") };
          notify(feedback.message, "ok");
        }
      } finally {
        busyAction = "";
        renderModal();
      }
    }

    async function handleBrowseDir(targetPath) {
      const payload = buildPayloadFromForm();
      const useHost = payload.host || (activeSession && activeSession.host) || "";
      if (!useHost) {
        feedback = { tone: "err", message: txt("请先输入服务器地址再浏览目录", "Enter host before browsing remote directories") };
        renderModal();
        return;
      }
      busyAction = "browsing";
      renderModal();
      try {
        const res = await apiPost("/api/remote/browse", {
          host: useHost,
          user: payload.user,
          port: payload.port,
          identity_file: payload.identity_file,
          path: targetPath || payload.remote_path || "~",
        });
        if (!res.ok) {
          if (res.data.error_code === "host_key_unknown" && res.data.details) {
            hostKeyPrompt = res.data.details;
          }
          feedback = { tone: res.data.error_code === "host_key_unknown" ? "warn" : "err", message: res.data.error || "浏览远端目录失败" };
        } else {
          browserState = Object.assign({ open: true }, res.data);
          feedback = null;
        }
      } catch (err) {
        feedback = { tone: "err", message: String(err) };
      } finally {
        busyAction = "";
        renderModal();
      }
    }

    async function handleConnect() {
      const payload = buildPayloadFromForm();
      if (!payload.host) {
        feedback = { tone: "err", message: txt("请先输入服务器 Host 或选择左侧主机", "Please enter a Host or select one from the list") };
        renderModal();
        return;
      }
      busyAction = "connecting";
      hostKeyPrompt = null;
      feedback = {
        tone: "info",
        message: txt(
          "正在建立 Remote-SSH 连接：探测环境 → 同步轻代理 → 打开加密隧道…",
          "Connecting via Remote-SSH: probing → syncing lightweight agent → opening tunnel…"
        ),
      };
      renderModal();
      try {
        const res = await apiPost("/api/remote/connect", payload);
        if (!res.ok) {
          if (res.data.error_code === "host_key_unknown" && res.data.details) {
            hostKeyPrompt = res.data.details;
          }
          feedback = { tone: res.data.error_code === "host_key_unknown" ? "warn" : "err", message: res.data.error || "连接失败" };
          return;
        }
        syncSession(res.data.session);
        if (window.VibeDocHost && window.VibeDocHost.applyRemoteWorkspacePayload && res.data.workspace_payload) {
          await window.VibeDocHost.applyRemoteWorkspacePayload(res.data.workspace_payload);
        }
        notify(
          txt(`已连接 SSH: ${res.data.session.display_target}`, `Connected to SSH: ${res.data.session.display_target}`),
          "ok"
        );
        closeModal();
      } catch (err) {
        feedback = { tone: "err", message: String(err) };
      } finally {
        busyAction = "";
        if (modalOpen) renderModal();
      }
    }

    async function disconnect() {
      try {
        const res = await apiPost("/api/remote/disconnect", {});
        syncSession(null);
        if (res.ok && res.data.workspace_payload && window.VibeDocHost && window.VibeDocHost.applyRemoteWorkspacePayload) {
          await window.VibeDocHost.applyRemoteWorkspacePayload(res.data.workspace_payload);
        }
        notify(txt("已断开 Remote-SSH，切回本地工作区", "Disconnected Remote-SSH; switched back to local workspace"), "info");
        if (modalOpen) renderModal();
      } catch (err) {
        notify(String(err), "err");
      }
    }

    async function handleSwitchRemoteDir(dirPath) {
      if (!activeSession || !activeSession.connected) {
        form.remote_path = dirPath;
        browserState = null;
        renderModal();
        return;
      }
      busyAction = "connecting";
      renderModal();
      try {
        const res = await apiPost("/api/remote/switch_path", { path: dirPath });
        if (!res.ok) {
          feedback = { tone: "err", message: res.data.error || "切换远端目录失败" };
          return;
        }
        if (res.data.remote) syncSession(res.data.remote);
        form.remote_path = dirPath;
        browserState = null;
        if (window.VibeDocHost && window.VibeDocHost.applyRemoteWorkspacePayload) {
          await window.VibeDocHost.applyRemoteWorkspacePayload(res.data);
        }
        notify(txt(`已切换远端目录：${dirPath}`, `Switched remote folder: ${dirPath}`), "ok");
        closeModal();
      } finally {
        busyAction = "";
        if (modalOpen) renderModal();
      }
    }

    async function handleAddForward(remotePort, label) {
      const rp = parseInt(remotePort, 10);
      if (!rp || rp < 1 || rp > 65535) {
        notify(txt("请输入有效的远端端口号 (1-65535)", "Enter a valid remote port (1-65535)"), "warn");
        return;
      }
      busyAction = "forward";
      renderModal();
      try {
        const res = await apiPost("/api/remote/forwards/add", { remote_port: rp, label: label || "" });
        if (!res.ok) {
          feedback = { tone: "err", message: res.data.error || "端口转发失败" };
        } else {
          syncSession(res.data.session);
          notify(
            txt(`已映射远端 :${rp} → http://127.0.0.1:${res.data.forward.local_port}`, `Forwarded :${rp} → http://127.0.0.1:${res.data.forward.local_port}`),
            "ok"
          );
        }
      } finally {
        busyAction = "";
        renderModal();
      }
    }

    async function handleRemoveForward(forwardId) {
      const res = await apiPost("/api/remote/forwards/remove", { forward_id: forwardId });
      if (res.ok && res.data.session) {
        syncSession(res.data.session);
      }
    }

    async function handleRunRemoteCommand(cmdStr) {
      const clean = String(cmdStr || "").trim();
      if (!clean) return;
      busyAction = "cmd";
      cmdOutput = null;
      renderModal();
      try {
        const res = await apiPost("/api/remote/run_command", { command: clean });
        cmdOutput = res.data;
        if (res.data && res.data.ok && window.VibeWebPreview && window.VibeWebPreview.onDocumentChanged) {
          window.VibeWebPreview.onDocumentChanged("remote_command");
        }
      } catch (err) {
        cmdOutput = { ok: false, exit_code: -1, command: clean, stderr: String(err), stdout: "", duration_ms: 0 };
      } finally {
        busyAction = "";
        renderModal();
      }
    }

    async function handleSaveSessionWebOptions() {
      readFormFromDom();
      const res = await apiPost("/api/remote/session/update", {
        preview_url: form.preview_url,
        reload_cmd: form.reload_cmd,
        auto_refresh_preview: form.auto_refresh_preview,
      });
      if (!res.ok) {
        feedback = { tone: "err", message: res.data.error || "更新失败" };
      } else {
        syncSession(res.data.session);
        notify(txt("已更新预览地址与重载配置", "Updated preview URL & reload command"), "ok");
      }
      renderModal();
    }

    function openExternal(url) {
      apiPost("/api/open_external", { url }).catch(() => {});
    }

    function openModal(opts) {
      modalOpen = true;
      feedback = null;
      hostKeyPrompt = null;
      cmdOutput = null;
      const modal = document.getElementById("remote-ssh-modal");
      if (modal) modal.classList.remove("hidden");
      refreshStatus().then(() => {
        if (activeSession && activeSession.connected) {
          form.host = activeSession.host || form.host;
          form.user = activeSession.user || form.user;
          form.port = activeSession.port ? String(activeSession.port) : "";
          form.identity_file = activeSession.identity_file || "";
          form.remote_path = activeSession.remote_path || form.remote_path;
          form.preview_url = activeSession.preview_url || "";
          form.reload_cmd = activeSession.reload_cmd || "";
          form.auto_refresh_preview = activeSession.auto_refresh_preview !== false;
          form.id = activeSession.profile_id || "";
        } else if (!form.host && profiles.length > 0) {
          selectProfile(profiles[0]);
        } else if (!form.host && sshConfigHosts.length > 0) {
          selectConfigHost(sshConfigHosts[0]);
        }
        renderModal();
        if (opts && opts.openBrowser) {
          handleBrowseDir(form.remote_path || "~");
        }
      });
      renderModal();
    }

    function closeModal() {
      modalOpen = false;
      browserState = null;
      const modal = document.getElementById("remote-ssh-modal");
      if (modal) modal.classList.add("hidden");
    }

    function renderModal() {
      const modal = document.getElementById("remote-ssh-modal");
      if (!modal || !modalOpen) return;

      const connected = Boolean(activeSession && activeSession.connected);
      const isBusy = Boolean(busyAction);

      const profilesHtml = profiles.length
        ? profiles
            .map((p) => {
              const active = selectedKey === `profile:${p.id}`;
              const isLive = connected && activeSession.profile_id && activeSession.profile_id === p.id;
              return `
                <button type="button" class="rssh-host-item ${active ? "active" : ""}" data-rssh-select-profile="${esc(p.id)}">
                  <div class="rssh-host-row">
                    <span class="rssh-host-name">${isLive ? "● " : ""}${esc(p.name || p.host)}</span>
                    <span class="rssh-chip">${esc(p.port ? `:${p.port}` : "SSH")}</span>
                  </div>
                  <div class="rssh-host-sub">${esc((p.user ? p.user + "@" : "") + p.host)} · ${esc(p.remote_path || "~")}</div>
                </button>
              `;
            })
            .join("")
        : `<div class="panel-desc" style="padding:4px 6px;">${esc(txt("暂无已保存服务器", "No saved profiles yet"))}</div>`;

      const configHtml = sshConfigHosts.length
        ? sshConfigHosts
            .map((h) => {
              const active = selectedKey === `config:${h.alias}`;
              const sub = `${h.user ? h.user + "@" : ""}${h.hostname}${h.port && h.port !== 22 ? ":" + h.port : ""}${h.proxy_jump ? " via " + h.proxy_jump : ""}`;
              return `
                <button type="button" class="rssh-host-item ${active ? "active" : ""}" data-rssh-select-config="${esc(h.alias)}">
                  <div class="rssh-host-row">
                    <span class="rssh-host-name">${esc(h.alias)}</span>
                    <span class="rssh-chip">config</span>
                  </div>
                  <div class="rssh-host-sub">${esc(sub)}</div>
                </button>
              `;
            })
            .join("")
        : `<div class="panel-desc" style="padding:4px 6px;">${esc(txt("未在 ~/.ssh/config 发现主机别名", "No hosts found in ~/.ssh/config"))}</div>`;

      const activeSessionHtml = connected
        ? `
          <div class="rssh-active-card">
            <div class="rssh-active-head">
              <div>
                <strong>${ico("server", 13)} ${esc(txt("当前已连接：", "Active Session: "))}${esc(activeSession.display_target)}</strong>
                <div class="rssh-sb-meta">${esc(activeSession.remote_path)} · ${esc(activeSession.remote_hostname || "")} · Python ${esc(activeSession.remote_python || "?")} · ${esc(activeSession.latency_ms || 0)}ms</div>
              </div>
              <div class="rssh-actions-right">
                <button type="button" class="btn btn-xs" id="rssh-btn-open-preview">${ico("globe", 12)} ${esc(txt("打开网页预览", "Web Preview"))}</button>
                <button type="button" class="btn btn-xs" id="rssh-btn-disconnect">${ico("unplug", 12)} ${esc(txt("断开回到本机", "Disconnect"))}</button>
              </div>
            </div>
            ${
              activeSession.writable === false
                ? `<div class="rssh-feedback tone-warn">${esc(txt("当前远端目录对 SSH 用户为只读（如 /var/www/html 属 www-data）。你可以浏览和审查差异；如需直接写回，请确保该用户具备目录写权限。", "This remote directory is read-only for the SSH user. Ensure group/owner write permission to save directly."))}</div>`
                : ""
            }
          </div>
        `
        : "";

      const hostKeyHtml = hostKeyPrompt
        ? `
          <div class="rssh-feedback tone-warn">
            <strong>${ico("shield-alert", 13)} ${esc(txt("首次连接主机指纹核验", "Verify SSH Host Key Fingerprint"))}</strong>
            <div style="margin-top:4px;">${esc(hostKeyPrompt.hostname || hostKeyPrompt.host)}:${esc(hostKeyPrompt.port || 22)}</div>
            <pre class="rssh-fp-pre">${esc((hostKeyPrompt.fingerprints || []).join("\n") || txt("未能读取指纹", "No fingerprint returned"))}</pre>
            <div class="rssh-actions-left">
              <button type="button" class="btn btn-primary btn-xs" id="rssh-btn-trust-host" ${isBusy ? "disabled" : ""}>
                ${ico("shield-check", 12)} ${esc(txt("信任并写入 ~/.ssh/known_hosts", "Trust & Add to ~/.ssh/known_hosts"))}
              </button>
            </div>
          </div>
        `
        : "";

      const browserHtml =
        browserState && browserState.open
          ? `
            <div class="rssh-browser-box">
              <div class="rssh-browser-head">
                <span class="rssh-browser-path">${ico("folder-open", 12)} ${esc(browserState.path)} ${
                  browserState.writable
                    ? `<span class="rssh-chip tone-ok">${esc(txt("可写", "Writable"))}</span>`
                    : `<span class="rssh-chip tone-warn">${esc(txt("只读", "Read-only"))}</span>`
                }</span>
                <div class="rssh-actions-right">
                  ${
                    browserState.parent
                      ? `<button type="button" class="btn btn-xs" data-rssh-browse-dir="${esc(browserState.parent)}">↑ ${esc(txt("上级", "Up"))}</button>`
                      : ""
                  }
                  <button type="button" class="btn btn-primary btn-xs" id="rssh-btn-pick-browsed">
                    ${esc(connected ? txt("切换到此远端目录", "Switch to This Folder") : txt("选中此目录", "Use This Folder"))}
                  </button>
                  <button type="button" class="btn btn-xs" id="rssh-btn-close-browser">${esc(txt("收起", "Close"))}</button>
                </div>
              </div>
              ${
                browserState.common_web_dirs && browserState.common_web_dirs.length
                  ? `<div class="rssh-quick-dirs">${browserState.common_web_dirs
                      .map(
                        (d) =>
                          `<button type="button" class="rssh-dir-pill" data-rssh-browse-dir="${esc(d.path)}">${esc(d.path)}${d.writable ? "" : " (RO)"}</button>`
                      )
                      .join("")}</div>`
                  : ""
              }
              <div class="rssh-dir-list">
                ${
                  (browserState.dirs || []).length
                    ? browserState.dirs
                        .map(
                          (d) => `
                            <button type="button" class="rssh-dir-item" data-rssh-browse-dir="${esc(d.path)}" title="${esc(d.path)}">
                              <span class="rssh-dir-item-name">${ico("folder", 12)}<span>${esc(d.name)}</span></span>
                              ${d.writable ? "" : `<span class="rssh-chip tone-warn">RO</span>`}
                            </button>
                          `
                        )
                        .join("")
                    : `<div class="panel-desc" style="padding:6px;">${esc(txt("无子目录", "No subdirectories"))}</div>`
                }
              </div>
            </div>
          `
          : "";

      const forwardsHtml = connected
        ? `
          <div class="rssh-section-card">
            <div class="rssh-section-head">
              <span>${ico("link", 13)} ${esc(txt("SSH 端口转发（预览远端开发服务器 / 内网页面）", "SSH Port Forwarding (Preview Remote Dev Servers)"))}</span>
              <div class="rssh-quick-dirs">
                ${[80, 3000, 5173, 8000, 8080]
                  .map((p) => `<button type="button" class="rssh-dir-pill" data-rssh-quick-fwd="${p}">+:${p}</button>`)
                  .join("")}
              </div>
            </div>
            <div class="rssh-input-row">
              <input id="rssh-fwd-port" type="number" min="1" max="65535" class="rssh-input mono" style="max-width:130px;" placeholder="${esc(txt("远端端口 如 3000", "Remote port"))}" />
              <input id="rssh-fwd-label" type="text" class="rssh-input" placeholder="${esc(txt("标签（可选，如 Vite / Nginx）", "Label (optional)"))}" />
              <button type="button" class="btn btn-xs" id="rssh-btn-add-fwd" ${isBusy ? "disabled" : ""}>${esc(txt("添加转发", "Forward"))}</button>
            </div>
            <div class="rssh-fwd-list">
              ${
                activeSession.forwards && activeSession.forwards.length
                  ? activeSession.forwards
                      .map(
                        (f) => `
                          <div class="rssh-fwd-item">
                            <span class="rssh-fwd-map"><strong>${esc(f.label)}</strong> · ${esc(f.remote_host)}:${esc(f.remote_port)} → ${esc(f.local_url)}</span>
                            <div class="rssh-actions-right">
                              <button type="button" class="btn btn-xs" data-rssh-fwd-preview="${esc(f.local_url)}">${ico("globe", 11)} ${esc(txt("内嵌预览", "Preview"))}</button>
                              <button type="button" class="btn btn-xs" data-rssh-fwd-ext="${esc(f.local_url)}">${ico("external-link", 11)}</button>
                              <button type="button" class="btn btn-xs" data-rssh-fwd-rm="${esc(f.forward_id)}">${ico("x", 11)}</button>
                            </div>
                          </div>
                        `
                      )
                      .join("")
                  : `<div class="panel-desc">${esc(txt("暂未开启额外端口转发。若编辑的是已上线域名页面，也可直接填写上方「预览 URL」。", "No active port forwards yet."))}</div>`
              }
            </div>
          </div>
        `
        : "";

      const reloadCardHtml = connected
        ? `
          <div class="rssh-section-card">
            <div class="rssh-section-head">
              <span>${ico("terminal", 13)} ${esc(txt("远端网页服务校验 / 重载（显式点击触发）", "Remote Web Service Check / Reload"))}</span>
            </div>
            <div class="rssh-cmd-presets">
              ${quickCommands
                .map(
                  (c) =>
                    `<button type="button" class="rssh-dir-pill" data-rssh-run-preset="${esc(c.command)}" title="${esc(c.command)}">${esc(isEn() ? c.label_en : c.label_zh)}</button>`
                )
                .join("")}
            </div>
            <div class="rssh-input-row">
              <input id="rssh-cmd-input" type="text" class="rssh-input mono" value="${esc(form.reload_cmd || activeSession.reload_cmd || "")}" placeholder="${esc(txt("例如: sudo -n nginx -t && sudo -n systemctl reload nginx", "e.g. sudo -n nginx -t && sudo -n systemctl reload nginx"))}" />
              <button type="button" class="btn btn-xs btn-primary" id="rssh-btn-run-cmd" ${isBusy ? "disabled" : ""}>${ico("play", 11)} ${esc(txt("执行", "Run"))}</button>
            </div>
            ${
              cmdOutput
                ? `
                  <div class="rssh-feedback ${cmdOutput.ok ? "tone-ok" : "tone-err"}">
                    <strong>exit=${esc(cmdOutput.exit_code)} · ${esc(cmdOutput.duration_ms || 0)}ms</strong> — <code>${esc(cmdOutput.command || "")}</code>
                    <pre class="rssh-cmd-output">${esc([cmdOutput.stdout, cmdOutput.stderr].filter(Boolean).join("\n") || "(no output)")}</pre>
                  </div>
                `
                : ""
            }
          </div>
        `
        : "";

      modal.innerHTML = `
        <div class="modal-window rssh-modal-window">
          <div class="rssh-modal-header">
            <div class="rssh-modal-title-group">
              ${ico("server", 16)}
              <strong id="rssh-modal-title">${esc(txt("Remote-SSH 远程工作区", "Remote-SSH Workspaces"))}</strong>
              <span class="file-pill">${esc(txt("方案 A · 轻代理 + SSH 隧道", "Plan A · Agent + SSH Tunnel"))}</span>
            </div>
            <button type="button" id="rssh-btn-close" class="icon-btn icon-btn-xs" title="关闭 (Esc)" aria-label="Close">
              ${ico("x", 15)}
            </button>
          </div>
          <div class="rssh-modal-shell">
            <aside class="rssh-list-col">
              <div class="rssh-list-head">
                <span class="sidebar-section-title">${esc(txt("服务器列表", "Servers"))}</span>
                <button type="button" id="rssh-btn-new" class="btn btn-xs">${ico("plus", 11)} ${esc(txt("新建", "New"))}</button>
              </div>
              <div class="rssh-list-scroll">
                <div>
                  <div class="rssh-group-label">${esc(txt("已保存配置", "Saved Profiles"))}</div>
                  ${profilesHtml}
                </div>
                <div>
                  <div class="rssh-group-label">~/.ssh/config</div>
                  ${configHtml}
                </div>
              </div>
            </aside>
            <section class="rssh-main-col">
              ${
                !sshAvailable
                  ? `<div class="rssh-feedback tone-err">${esc(txt("未在本机检测到 OpenSSH (`ssh`)，请先安装系统 OpenSSH 客户端。", "System OpenSSH (`ssh`) client was not found."))}</div>`
                  : ""
              }
              ${activeSessionHtml}
              <div class="rssh-form-grid">
                <div class="rssh-field">
                  <label for="rssh-in-host">${esc(txt("主机 / IP / ~/.ssh/config 别名 *", "Host / IP / SSH Alias *"))}</label>
                  <input id="rssh-in-host" type="text" class="rssh-input mono" value="${esc(form.host)}" placeholder="ubuntu-web 或 1.2.3.4" spellcheck="false" />
                </div>
                <div class="rssh-field">
                  <label for="rssh-in-name">${esc(txt("显示名称（可选）", "Display Name (Optional)"))}</label>
                  <input id="rssh-in-name" type="text" class="rssh-input" value="${esc(form.name)}" placeholder="${esc(txt("如：生产官网 Ubuntu", "e.g. Production Web Ubuntu"))}" />
                </div>
                <div class="rssh-field">
                  <label for="rssh-in-user">${esc(txt("用户名（~/.ssh/config 已配可留空）", "Username (optional if in ssh config)"))}</label>
                  <input id="rssh-in-user" type="text" class="rssh-input mono" value="${esc(form.user)}" placeholder="ubuntu / root" spellcheck="false" />
                </div>
                <div class="rssh-field">
                  <label for="rssh-in-port">${esc(txt("SSH 端口（默认 22）", "SSH Port (default 22)"))}</label>
                  <input id="rssh-in-port" type="number" min="1" max="65535" class="rssh-input mono" value="${esc(form.port)}" placeholder="22" />
                </div>
                <div class="rssh-field span-2">
                  <label for="rssh-in-path">${esc(txt("远端网站 / 项目目录", "Remote Website / Project Directory"))}</label>
                  <div class="rssh-input-row">
                    <input id="rssh-in-path" type="text" class="rssh-input mono" value="${esc(form.remote_path)}" placeholder="/var/www/html" spellcheck="false" />
                    <button type="button" id="rssh-btn-browse" class="btn btn-xs" ${isBusy ? "disabled" : ""}>${ico("folder-open", 12)} ${esc(txt("浏览目录", "Browse"))}</button>
                  </div>
                </div>
                <div class="rssh-field">
                  <label for="rssh-in-key">${esc(txt("私钥路径（可选，默认走 ssh-agent / config）", "IdentityFile (optional)"))}</label>
                  <input id="rssh-in-key" type="text" class="rssh-input mono" value="${esc(form.identity_file)}" placeholder="~/.ssh/id_ed25519" spellcheck="false" />
                </div>
                <div class="rssh-field">
                  <label for="rssh-in-preview">${esc(txt("关联在线网页预览 URL（可选）", "Live Webpage Preview URL (optional)"))}</label>
                  <input id="rssh-in-preview" type="url" class="rssh-input mono" value="${esc(form.preview_url)}" placeholder="https://your-site.com" spellcheck="false" />
                </div>
                <div class="rssh-field span-2">
                  <label for="rssh-in-reload">${esc(txt("常用重载命令（可选，仅在你手动点击时执行）", "Quick Reload Command (optional, manual trigger only)"))}</label>
                  <input id="rssh-in-reload" type="text" class="rssh-input mono" value="${esc(form.reload_cmd)}" placeholder="sudo -n nginx -t && sudo -n systemctl reload nginx" spellcheck="false" />
                </div>
                <div class="rssh-field span-2">
                  <label class="preview-auto-label">
                    <input id="rssh-in-autorefresh" type="checkbox" ${form.auto_refresh_preview ? "checked" : ""} />
                    <span>${esc(txt("保存文档或通过变更审查写回后，自动刷新右侧网页预览", "Auto-refresh Live Web Preview after saving or applying a Change Review"))}</span>
                  </label>
                </div>
              </div>

              ${browserHtml}
              ${hostKeyHtml}
              ${feedback ? `<div class="rssh-feedback tone-${esc(feedback.tone || "info")}">${esc(feedback.message)}</div>` : ""}

              <div class="rssh-actions-row">
                <div class="rssh-actions-left">
                  <button type="button" id="rssh-btn-test" class="btn btn-xs" ${isBusy || !sshAvailable ? "disabled" : ""}>
                    ${ico("activity", 12)} ${esc(busyAction === "testing" ? txt("探测中…", "Testing…") : txt("测试连接", "Test"))}
                  </button>
                  <button type="button" id="rssh-btn-save" class="btn btn-xs" ${isBusy ? "disabled" : ""}>
                    ${ico("save", 12)} ${esc(txt("保存配置", "Save Profile"))}
                  </button>
                  ${
                    connected
                      ? `<button type="button" id="rssh-btn-update-sess" class="btn btn-xs" ${isBusy ? "disabled" : ""}>${esc(txt("应用预览设置", "Update Session"))}</button>`
                      : ""
                  }
                  ${
                    form.id
                      ? `<button type="button" id="rssh-btn-del" class="btn btn-xs" ${isBusy ? "disabled" : ""}>${ico("trash", 12)} ${esc(txt("删除", "Delete"))}</button>`
                      : ""
                  }
                </div>
                <div class="rssh-actions-right">
                  <button type="button" id="rssh-btn-connect" class="btn btn-primary" ${isBusy || !sshAvailable ? "disabled" : ""}>
                    ${ico("server", 13)}
                    <span>${esc(busyAction === "connecting" ? txt("连接中…", "Connecting…") : connected ? txt("重新连接 / 切换服务器", "Reconnect / Switch") : txt("连接并打开远端工作区", "Connect & Open Workspace"))}</span>
                  </button>
                </div>
              </div>

              ${forwardsHtml}
              ${reloadCardHtml}
            </section>
          </div>
        </div>
      `;

      // Bind Modal Events
      const closeBtn = modal.querySelector("#rssh-btn-close");
      if (closeBtn) closeBtn.addEventListener("click", closeModal);
      const newBtn = modal.querySelector("#rssh-btn-new");
      if (newBtn) newBtn.addEventListener("click", startNewForm);
      const testBtn = modal.querySelector("#rssh-btn-test");
      if (testBtn) testBtn.addEventListener("click", handleTestConnection);
      const saveBtn = modal.querySelector("#rssh-btn-save");
      if (saveBtn) saveBtn.addEventListener("click", handleSaveProfile);
      const delBtn = modal.querySelector("#rssh-btn-del");
      if (delBtn) delBtn.addEventListener("click", () => handleDeleteProfile(form.id));
      const connectBtn = modal.querySelector("#rssh-btn-connect");
      if (connectBtn) connectBtn.addEventListener("click", handleConnect);
      const browseBtn = modal.querySelector("#rssh-btn-browse");
      if (browseBtn) browseBtn.addEventListener("click", () => handleBrowseDir());
      const trustBtn = modal.querySelector("#rssh-btn-trust-host");
      if (trustBtn) trustBtn.addEventListener("click", handleTrustHostKey);
      const discBtn = modal.querySelector("#rssh-btn-disconnect");
      if (discBtn) discBtn.addEventListener("click", disconnect);
      const openPrevBtn = modal.querySelector("#rssh-btn-open-preview");
      if (openPrevBtn) {
        openPrevBtn.addEventListener("click", () => {
          closeModal();
          if (window.VibeLayout) window.VibeLayout.openRightPanel("preview");
        });
      }
      const updateSessBtn = modal.querySelector("#rssh-btn-update-sess");
      if (updateSessBtn) updateSessBtn.addEventListener("click", handleSaveSessionWebOptions);

      modal.querySelectorAll("[data-rssh-select-profile]").forEach((el) => {
        el.addEventListener("click", () => {
          const id = el.getAttribute("data-rssh-select-profile");
          const found = profiles.find((p) => p.id === id);
          if (found) selectProfile(found);
        });
      });
      modal.querySelectorAll("[data-rssh-select-config]").forEach((el) => {
        el.addEventListener("click", () => {
          const alias = el.getAttribute("data-rssh-select-config");
          const found = sshConfigHosts.find((h) => h.alias === alias);
          if (found) selectConfigHost(found);
        });
      });

      const pickBrowsed = modal.querySelector("#rssh-btn-pick-browsed");
      if (pickBrowsed && browserState) {
        pickBrowsed.addEventListener("click", () => handleSwitchRemoteDir(browserState.path));
      }
      const closeBrowser = modal.querySelector("#rssh-btn-close-browser");
      if (closeBrowser) {
        closeBrowser.addEventListener("click", () => {
          browserState = null;
          renderModal();
        });
      }
      modal.querySelectorAll("[data-rssh-browse-dir]").forEach((el) => {
        el.addEventListener("click", () => handleBrowseDir(el.getAttribute("data-rssh-browse-dir")));
      });

      const addFwdBtn = modal.querySelector("#rssh-btn-add-fwd");
      if (addFwdBtn) {
        addFwdBtn.addEventListener("click", () => {
          const pEl = modal.querySelector("#rssh-fwd-port");
          const lEl = modal.querySelector("#rssh-fwd-label");
          handleAddForward(pEl ? pEl.value : "", lEl ? lEl.value : "");
        });
      }
      modal.querySelectorAll("[data-rssh-quick-fwd]").forEach((el) => {
        el.addEventListener("click", () => handleAddForward(el.getAttribute("data-rssh-quick-fwd"), ""));
      });
      modal.querySelectorAll("[data-rssh-fwd-preview]").forEach((el) => {
        el.addEventListener("click", () => {
          const u = el.getAttribute("data-rssh-fwd-preview");
          closeModal();
          if (window.VibeWebPreview) window.VibeWebPreview.openUrl(u);
          if (window.VibeLayout) window.VibeLayout.openRightPanel("preview");
        });
      });
      modal.querySelectorAll("[data-rssh-fwd-ext]").forEach((el) => {
        el.addEventListener("click", () => openExternal(el.getAttribute("data-rssh-fwd-ext")));
      });
      modal.querySelectorAll("[data-rssh-fwd-rm]").forEach((el) => {
        el.addEventListener("click", () => handleRemoveForward(el.getAttribute("data-rssh-fwd-rm")));
      });

      const runCmdBtn = modal.querySelector("#rssh-btn-run-cmd");
      if (runCmdBtn) {
        runCmdBtn.addEventListener("click", () => {
          const inp = modal.querySelector("#rssh-cmd-input");
          handleRunRemoteCommand(inp ? inp.value : "");
        });
      }
      modal.querySelectorAll("[data-rssh-run-preset]").forEach((el) => {
        el.addEventListener("click", () => {
          const cmd = el.getAttribute("data-rssh-run-preset");
          const inp = modal.querySelector("#rssh-cmd-input");
          if (inp) inp.value = cmd;
          handleRunRemoteCommand(cmd);
        });
      });
    }

    function init() {
      if (initialized) return;
      initialized = true;

      const statusBtn = document.getElementById("status-remote-btn");
      if (statusBtn) statusBtn.addEventListener("click", () => openModal());

      const sidebarBtn = document.getElementById("btn-open-remote-ssh");
      if (sidebarBtn) sidebarBtn.addEventListener("click", () => openModal());

      const modal = document.getElementById("remote-ssh-modal");
      if (modal) {
        modal.addEventListener("click", (e) => {
          if (e.target === modal) closeModal();
        });
      }

      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && modalOpen) {
          closeModal();
        }
      });

      window.addEventListener("vibedoc:lang-changed", () => {
        renderStatusIndicators();
        if (modalOpen) renderModal();
      });

      refreshStatus();
    }

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }

    return {
      init,
      openModal,
      closeModal,
      disconnect,
      refreshStatus,
      syncSession,
      getSession: () => activeSession,
      isConnected: () => Boolean(activeSession && activeSession.connected),
    };
  })();

  // ===========================================================================
  // 2. Lightweight Live Web Preview Panel (window.VibeWebPreview)
  // ===========================================================================
  window.VibeWebPreview = (function () {
    const AUTO_REFRESH_KEY = "vibedoc_preview_auto_refresh";
    let currentUrl = "";
    let viewport = "desktop"; // "desktop" | "tablet" | "mobile"
    let autoRefresh = localStorage.getItem(AUTO_REFRESH_KEY) !== "0";
    let cacheStamp = Date.now();
    let initialized = false;

    function buildCandidatePresets() {
      const list = [];
      const sess = window.VibeRemoteSSH && window.VibeRemoteSSH.getSession ? window.VibeRemoteSSH.getSession() : null;
      if (sess && sess.preview_url) {
        list.push({ label: `🌐 ${txt("线上站点", "Live Site")}`, url: sess.preview_url });
      }
      if (sess && Array.isArray(sess.forwards)) {
        sess.forwards.forEach((f) => {
          list.push({ label: `⚡ ${f.label} (:${f.remote_port})`, url: f.local_url });
        });
      }
      const hostState = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : {};
      const curFile = hostState.currentFile || "";
      if (/\.(html|htm|svg)$/i.test(curFile)) {
        list.push({
          label: `📄 ${curFile.split("/").pop()}`,
          url: `/api/asset?path=${encodeURIComponent(curFile)}`,
        });
      } else if (Array.isArray(hostState.workspaceFiles)) {
        const htmlFile = hostState.workspaceFiles.find((f) => /(?:^|\/)index\.html?$/i.test(f)) ||
          hostState.workspaceFiles.find((f) => /\.html?$/i.test(f));
        if (htmlFile) {
          list.push({
            label: `📄 ${htmlFile}`,
            url: `/api/asset?path=${encodeURIComponent(htmlFile)}`,
          });
        }
      }
      return list;
    }

    function withCacheBust(url) {
      if (!url) return "";
      const sep = url.includes("?") ? "&" : "?";
      return `${url}${sep}_vb=${cacheStamp}`;
    }

    function isSafePreviewTarget(url) {
      const u = String(url || "").trim();
      if (!u) return false;
      return u.startsWith("/api/asset?") || /^https?:\/\/.+/i.test(u);
    }

    function resolveDefaultUrl() {
      const presets = buildCandidatePresets();
      return presets.length ? presets[0].url : "";
    }

    function reloadIframe() {
      cacheStamp = Date.now();
      const frame = document.getElementById("vibe-preview-iframe");
      if (frame && isSafePreviewTarget(currentUrl)) {
        frame.src = withCacheBust(currentUrl);
      } else {
        renderEmbedded();
      }
    }

    function openUrl(url) {
      const clean = String(url || "").trim();
      if (clean && isSafePreviewTarget(clean)) {
        currentUrl = clean;
        cacheStamp = Date.now();
      }
      renderEmbedded();
    }

    function renderEmbedded() {
      const root = document.getElementById("preview-panel-root");
      if (!root) return;

      const presets = buildCandidatePresets();
      if (!currentUrl && presets.length > 0) {
        currentUrl = presets[0].url;
      }

      const valid = isSafePreviewTarget(currentUrl);
      const isExternalHttp = /^https?:\/\//i.test(currentUrl);

      root.innerHTML = `
        <div class="preview-toolbar">
          <div class="preview-url-row">
            <input
              id="vibe-preview-url-input"
              type="text"
              class="preview-url-input"
              value="${esc(currentUrl)}"
              placeholder="${esc(txt("输入 https:// 线上地址、转发端口或打开 .html 文件", "Enter https:// URL, forwarded port, or open an .html file"))}"
              spellcheck="false"
            />
            <button type="button" id="btn-preview-go" class="icon-btn icon-btn-xs" title="${esc(txt("刷新预览", "Refresh Preview"))}">
              ${ico("refresh-cw", 13)}
            </button>
            ${
              isExternalHttp
                ? `<button type="button" id="btn-preview-ext" class="icon-btn icon-btn-xs" title="${esc(txt("在外部浏览器打开", "Open in External Browser"))}">${ico("external-link", 13)}</button>`
                : ""
            }
          </div>

          <div class="preview-controls-row">
            <div class="preview-vp-group" role="group" aria-label="Viewport">
              <button type="button" class="preview-vp-btn ${viewport === "desktop" ? "active" : ""}" data-vp="desktop" title="Desktop">${ico("monitor", 12)}</button>
              <button type="button" class="preview-vp-btn ${viewport === "tablet" ? "active" : ""}" data-vp="tablet" title="Tablet (768px)">${ico("tablet", 12)}</button>
              <button type="button" class="preview-vp-btn ${viewport === "mobile" ? "active" : ""}" data-vp="mobile" title="Mobile (375px)">${ico("smartphone", 12)}</button>
            </div>
            <label class="preview-auto-label">
              <input id="vibe-preview-auto" type="checkbox" ${autoRefresh ? "checked" : ""} />
              <span>${esc(txt("保存自动刷新", "Auto-refresh"))}</span>
            </label>
          </div>

          ${
            presets.length
              ? `<div class="preview-presets-row">${presets
                  .map(
                    (p) =>
                      `<button type="button" class="preview-preset-pill ${currentUrl === p.url ? "active" : ""}" data-preview-preset="${esc(p.url)}" title="${esc(p.url)}">${esc(p.label)}</button>`
                  )
                  .join("")}</div>`
              : ""
          }
        </div>

        <div class="preview-stage">
          ${
            valid
              ? `
                <div class="preview-iframe-shell vp-${esc(viewport)}">
                  <iframe
                    id="vibe-preview-iframe"
                    class="preview-iframe"
                    src="${esc(withCacheBust(currentUrl))}"
                    sandbox="allow-scripts allow-forms allow-same-origin allow-popups"
                    referrerpolicy="no-referrer"
                    title="VibeDoc Web Preview"
                  ></iframe>
                </div>
              `
              : `
                <div class="preview-empty">
                  ${ico("globe", 24)}
                  <div><strong>${esc(txt("轻量网页实时预览", "Lightweight Live Web Preview"))}</strong></div>
                  <div>${esc(txt("在上方输入线上网址，或通过 Remote-SSH 转发服务器端口，或打开项目中的 .html 文件即可实时联动预览。", "Enter a live URL above, forward a remote port via Remote-SSH, or open an .html file to preview live."))}</div>
                  <button type="button" id="btn-preview-open-ssh" class="btn btn-xs">${ico("server", 12)} ${esc(txt("配置 Remote-SSH 与端口转发", "Configure Remote-SSH & Ports"))}</button>
                </div>
              `
          }
        </div>
        <div class="preview-hint-bar">
          ${esc(txt("提示：若目标线上网站启用了 X-Frame-Options 禁止内嵌，可点击右上角 ↗ 在外部浏览器打开，或使用 SSH 端口转发预览。", "Tip: If a production site blocks iframe embedding via X-Frame-Options, click ↗ to open externally or use SSH port forwarding."))}
        </div>
      `;

      const urlInput = root.querySelector("#vibe-preview-url-input");
      const goBtn = root.querySelector("#btn-preview-go");
      const applyUrl = () => {
        const next = urlInput ? urlInput.value.trim() : "";
        if (next && !isSafePreviewTarget(next)) {
          notify(txt("仅支持 http(s):// 地址或工作区 HTML 预览", "Only http(s):// URLs or workspace HTML assets are supported"), "warn");
          return;
        }
        currentUrl = next;
        cacheStamp = Date.now();
        renderEmbedded();
      };
      if (goBtn) goBtn.addEventListener("click", applyUrl);
      if (urlInput) {
        urlInput.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            applyUrl();
          }
        });
      }

      const extBtn = root.querySelector("#btn-preview-ext");
      if (extBtn && isExternalHttp) {
        extBtn.addEventListener("click", () => apiPost("/api/open_external", { url: currentUrl }).catch(() => {}));
      }

      const openSshBtn = root.querySelector("#btn-preview-open-ssh");
      if (openSshBtn) {
        openSshBtn.addEventListener("click", () => {
          if (window.VibeRemoteSSH) window.VibeRemoteSSH.openModal();
        });
      }

      root.querySelectorAll("[data-vp]").forEach((btn) => {
        btn.addEventListener("click", () => {
          viewport = btn.getAttribute("data-vp") || "desktop";
          renderEmbedded();
        });
      });

      const autoCb = root.querySelector("#vibe-preview-auto");
      if (autoCb) {
        autoCb.addEventListener("change", () => {
          autoRefresh = Boolean(autoCb.checked);
          localStorage.setItem(AUTO_REFRESH_KEY, autoRefresh ? "1" : "0");
        });
      }

      root.querySelectorAll("[data-preview-preset]").forEach((btn) => {
        btn.addEventListener("click", () => openUrl(btn.getAttribute("data-preview-preset")));
      });
    }

    function isPreviewPanelVisible() {
      if (!window.VibeLayout || !window.VibeLayout.getState) return false;
      const st = window.VibeLayout.getState();
      return Boolean(st.rightOpen && st.rightTab === "preview");
    }

    function onDocumentChanged() {
      if (!autoRefresh) return;
      const sess = window.VibeRemoteSSH && window.VibeRemoteSSH.getSession ? window.VibeRemoteSSH.getSession() : null;
      if (sess && sess.auto_refresh_preview === false) return;
      if (isPreviewPanelVisible() && isSafePreviewTarget(currentUrl)) {
        reloadIframe();
      }
    }

    function onRemoteSessionChanged(sess) {
      if (sess && sess.preview_url) {
        currentUrl = sess.preview_url;
      } else if (!sess && currentUrl && currentUrl.startsWith("http://127.0.0.1:")) {
        currentUrl = "";
      }
      if (isPreviewPanelVisible()) renderEmbedded();
    }

    function init() {
      if (initialized) return;
      initialized = true;

      window.addEventListener("vibedoc:document-saved", () => onDocumentChanged());
      window.addEventListener("vibedoc:review-applied", () => onDocumentChanged());
      window.addEventListener("vibedoc:workspace-changed", () => {
        if (!currentUrl || currentUrl.startsWith("/api/asset?")) {
          currentUrl = resolveDefaultUrl();
        }
        if (isPreviewPanelVisible()) renderEmbedded();
      });
      window.addEventListener("vibedoc:lang-changed", () => {
        if (isPreviewPanelVisible()) renderEmbedded();
      });
    }

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }

    return {
      init,
      renderEmbedded,
      openUrl,
      reload: reloadIframe,
      onDocumentChanged,
      onRemoteSessionChanged,
    };
  })();
})();
