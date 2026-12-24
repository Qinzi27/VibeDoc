/**
 * VibeDoc 快速跳转与命令面板 (ui/command-palette.js)
 *
 * 快捷键：⌘K (macOS) / Ctrl+K (Windows & Linux)
 * 支持毫秒级模糊搜索与键盘导航：
 * - 项目文件跳转
 * - 当前文档章节 / @AI:* 语义块直达
 * - 工作区视图切换（架构渲染 / 流程图 / 源码 / 变更审查 / 协作 Lab / 项目架构）
 * - 常用工作区命令（浅/深色切换、侧栏、专注模式、软件更新、自动下载开关等）
 * - 一键切换外观主题
 */

window.VibeCommandPalette = (function () {
  let initialized = false;
  let isOpen = false;
  let query = "";
  let activeIndex = 0;
  let renderedItems = [];
  let lastFocusedEl = null;

  function isEn() {
    return window.VibeI18n && window.VibeI18n.getLang() === "en";
  }

  function t(key) {
    return window.VibeI18n ? window.VibeI18n.t(key) : key;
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

  function isMacPlatform() {
    return /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent || "");
  }

  function modGlyph() {
    return isMacPlatform() ? "⌘" : "Ctrl+";
  }

  function scoreMatch(haystack, needle) {
    if (!needle) return 1;
    const h = String(haystack || "").toLowerCase();
    const n = String(needle || "").toLowerCase().trim();
    if (!n) return 1;
    if (h === n) return 120;
    if (h.startsWith(n)) return 95;
    const idx = h.indexOf(n);
    if (idx !== -1) return 75 - Math.min(35, idx);

    // Multi-term match
    const terms = n.split(/\s+/).filter(Boolean);
    if (terms.length > 1 && terms.every((tm) => h.includes(tm))) {
      return 60;
    }

    // Subsequence fuzzy match
    let hi = 0;
    let consecutive = 0;
    let bestConsec = 0;
    for (let ni = 0; ni < n.length; ni++) {
      const ch = n[ni];
      const found = h.indexOf(ch, hi);
      if (found === -1) return 0;
      if (found === hi) {
        consecutive += 1;
        if (consecutive > bestConsec) bestConsec = consecutive;
      } else {
        consecutive = 1;
      }
      hi = found + 1;
    }
    return 25 + bestConsec * 4;
  }

  function collectAllItems() {
    const items = [];
    const hostState = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : {};
    const currentFile = hostState.currentFile || "";
    const files = Array.isArray(hostState.workspaceFiles) ? hostState.workspaceFiles : [];
    const fileMeta = hostState.workspaceFileMeta || {};
    const docData = hostState.currentDocData || null;
    const m = modGlyph();

    // 1. Workspace Views
    const views = [
      { mode: "blocks", label: t("tab_blocks"), icon: "blocks", kbd: `${m}1`, keywords: "blocks render 架构 渲染" },
      { mode: "flowchart", label: t("tab_flowchart"), icon: "flowchart", kbd: `${m}2`, keywords: "flowchart graph 流程 图" },
      { mode: "raw", label: t("tab_raw"), icon: "source", kbd: `${m}3`, keywords: "source raw text 源码 纯文本" },
      { mode: "review", label: t("tab_review"), icon: "shield-check", kbd: `${m}4`, keywords: "review diff proposal 变更 审查" },
      { mode: "lab", label: t("tab_lab"), icon: "flask", kbd: `${m}5`, keywords: "collab lab ai sandbox 协作 实验室" },
      { mode: "project", label: t("tab_project"), icon: "layers", kbd: `${m}6`, keywords: "project map architecture modules dependencies call graph impact 全项目 架构 依赖 模块 调用 影响" },
    ];
    views.forEach((v) => {
      items.push({
        id: `view:${v.mode}`,
        group: t("cmd_group_views"),
        groupOrder: 1,
        iconHtml: ico(v.icon, 14),
        title: v.label,
        subtitle: txt("切换主工作区视图", "Switch main workspace view"),
        kbd: v.kbd,
        searchText: `${v.label} ${v.mode} ${v.keywords}`,
        run() {
          const btn = document.querySelector(`.mode-tab[data-mode="${v.mode}"]`);
          if (btn) btn.click();
        },
      });
    });

    for (const [mode, label, keywords] of [
      ["graph", txt("分支图", "Branch graph"), "branches merge 分支 合并"],
      ["blame", txt("逐行追溯", "Blame"), "author line blame 作者 追溯"],
      ["ops", txt("版本控制", "Source control"), "stage commit push pull 暂存 提交 推送 拉取"],
      ["tasks", txt("AI 修改记录", "AI change history"), "agent AI 追踪 任务"],
      ["diff", txt("文档和表格对比", "Compare documents and tables"), "diff markdown csv 表格 差异"],
    ]) {
      items.push({id: "git:" + mode, group: t("cmd_group_views"), groupOrder: 1,
        iconHtml: ico("git-branch", 14), title: "Git · " + label, searchText: "git " + label + " " + keywords,
        run: () => window.VibeGitWorkbench.open(mode)});
    }

    // 2. Quick Actions
    const updState = window.VibeUpdater && window.VibeUpdater.getState ? window.VibeUpdater.getState() : null;
    const autoDlOn = Boolean(updState && updState.settings && updState.settings.auto_download);
    const protoStatus =
      window.VibeProtocolImport && window.VibeProtocolImport.getStatus
        ? window.VibeProtocolImport.getStatus()
        : null;
    const isDark = document.documentElement.getAttribute("data-vibe-mode") === "dark";

    const actions = [
      {
        id: "act:save",
        icon: "save",
        title: txt("保存当前文件", "Save Current File"),
        subtitle: currentFile,
        kbd: `${m}S`,
        searchText: "save file document 保存 文件 修改 写回",
        run() { window.VibeDocHost?.saveCurrentDocument(); },
      },
      {
        id: "act:contents",
        icon: "compass",
        title: txt("打开内容导航", "Open Contents"),
        subtitle: txt("搜索章节、任务、表格与代码，按行定位", "Find headings, tasks, tables and code by title or line"),
        searchText: "contents outline document navigate headings tasks tables code symbol 内容导航 大纲 章节 任务 表格 代码 符号",
        run() { window.VibeDocHost?.openContents(); },
      },
      {
        id: "act:import-protocol",
        icon: "shield-check",
        title: txt("一键导入 @AI:* 协作规范到当前目录…", "Import @AI:* Protocol Rules to Workspace…"),
        subtitle:
          protoStatus && protoStatus.initialized
            ? txt(
                `已接入 ${protoStatus.installed_count}/${protoStatus.total_targets} 个 AI 工具规则 · 查看 Diff 或同步更新`,
                `${protoStatus.installed_count}/${protoStatus.total_targets} AI rule files active · Review diff or sync`
              )
            : txt(
                "按环境智能探测 Claude / Codex / Gemini / Cursor / Windsurf / Copilot / Cline 并安全写入",
                "Auto-detect Claude, Codex, Gemini, Cursor, Windsurf, Copilot & Cline and import safely"
              ),
        searchText: "protocol import rules init agents claude codex gemini cursor windsurf copilot cline roo @ai 规范 导入 初始化 规则 标签",
        run() {
          if (window.VibeProtocolImport && window.VibeProtocolImport.open) {
            window.VibeProtocolImport.open();
          }
        },
      },
      {
        id: "act:open-settings",
        icon: "settings",
        title: txt("打开设置中心…", "Open Settings…"),
        subtitle: txt("通用、外观与主题、编辑布局、软件更新与快捷键", "General, Appearance, Editor, Updates & Shortcuts"),
        kbd: `${m},`,
        searchText: "settings preferences config 设置 偏好 配置 选项",
        run() {
          if (window.VibeSettings && window.VibeSettings.open) {
            window.VibeSettings.open("general");
          }
        },
      },
      {
        id: "act:color-mode",
        icon: isDark ? "sun" : "moon",
        title: isDark ? txt("切换为浅色主题", "Switch to Light Appearance") : txt("切换为深色主题", "Switch to Dark Appearance"),
        subtitle: txt("在当前配色的浅色与深色模式间切换", "Toggle between Light and Dark mode"),
        searchText: "theme dark light mode 浅色 深色 外观 切换",
        run() {
          if (window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode) {
            window.VibeThemeRegistry.toggleMode();
          }
        },
      },
      {
        id: "act:check-updates",
        icon: "refresh-cw",
        title: txt("检查软件更新…", "Check for Software Updates…"),
        subtitle: updState ? `v${updState.current_version} · ${txt("查看更新状态与发行说明", "View release status & notes")}` : "",
        searchText: "update upgrade version release 检查 更新 升级 版本",
        run() {
          if (window.VibeUpdater && window.VibeUpdater.openModal) {
            window.VibeUpdater.openModal({ check: true });
          }
        },
      },
      {
        id: "act:toggle-auto-download",
        icon: "download",
        title: autoDlOn
          ? txt("关闭自动下载更新", "Turn Off Auto-Download Updates")
          : txt("开启自动下载更新", "Turn On Auto-Download Updates"),
        subtitle: autoDlOn
          ? txt("当前：已开启（发现新版本后自动在后台下载）", "Currently ON (downloads new installers automatically)")
          : txt("当前：已关闭（仅提示新版本，需手动下载）", "Currently OFF (notify only, manual download)"),
        searchText: "auto download update toggle 自动 下载 更新 开关",
        run() {
          if (window.VibeUpdater && window.VibeUpdater.toggleAutoDownload) {
            window.VibeUpdater.toggleAutoDownload();
          }
        },
      },
      {
        id: "act:toggle-left",
        icon: "panel-left",
        title: txt("展开 / 收起左侧目录栏", "Toggle Left Project Navigator"),
        subtitle: txt("项目文件树与文档大纲", "Project file tree & outline"),
        kbd: `${m}B`,
        searchText: "sidebar left navigator explorer 左侧 目录 侧边栏",
        run() {
          if (window.VibeLayout) window.VibeLayout.toggleLeft();
        },
      },
      {
        id: "act:toggle-right",
        icon: "panel-right",
        title: txt("展开 / 收起右侧检查器", "Toggle Right Inspector"),
        subtitle: txt("待定事项、使用指南与主题工作室", "Backlog, Quick Guide & Theme Studio"),
        kbd: `${m}\\`,
        searchText: "inspector right panel 右侧 检查器 面板",
        run() {
          if (window.VibeLayout) window.VibeLayout.toggleRightPanel();
        },
      },
      {
        id: "act:focus-mode",
        icon: "maximize",
        title: txt("切换专注阅读模式", "Toggle Focus Mode"),
        subtitle: txt("一键隐藏或恢复左右侧栏", "Hide or restore both sidebars"),
        kbd: `${m}⇧F`,
        searchText: "focus zen mode 专注 阅读 隐藏 侧栏",
        run() {
          if (window.VibeLayout) window.VibeLayout.toggleFocusMode();
        },
      },
      {
        id: "act:open-backlog",
        icon: "bookmark",
        title: txt("打开待定事项", "Open Project Backlog"),
        subtitle: txt("在右侧检查器管理项目待办与任务", "Manage folder backlog & notes"),
        searchText: "backlog todo task 待定 待办 事项",
        run() {
          if (window.VibeLayout) window.VibeLayout.openRightPanel("backlog");
        },
      },
      {
        id: "act:open-guide",
        icon: "book-open",
        title: txt("打开使用指南与协议速查", "Open Quick Guide & Protocol Reference"),
        subtitle: txt("@AI:* 语义标签与多语言规范", "@AI:* semantic protocol guide"),
        searchText: "guide help docs protocol 指南 帮助 协议",
        run() {
          if (window.VibeLayout) window.VibeLayout.openRightPanel("guide");
        },
      },
      {
        id: "act:open-theme-studio",
        icon: "palette",
        title: txt("打开主题工作室", "Open Theme Studio"),
        subtitle: txt("自定义配色、导入/导出主题 JSON", "Customize colors and import/export theme JSON"),
        searchText: "theme studio color customize 主题 工作室 配色",
        run() {
          if (window.VibeLayout) window.VibeLayout.openRightPanel("theme");
        },
      },
      {
        id: "act:toggle-lang",
        icon: "globe",
        title: isEn() ? "切换界面语言为中文" : "Switch Interface Language to English",
        subtitle: isEn() ? "Switch UI to Chinese (中文)" : "切换中英文显示",
        searchText: "language chinese english i18n 语言 中文 英文",
        run() {
          const sel = document.getElementById("lang-select");
          if (sel) {
            sel.value = isEn() ? "zh" : "en";
            sel.dispatchEvent(new Event("change"));
          }
        },
      },
      {
        id: "act:remote-ssh",
        icon: "server",
        title: txt("连接 Remote-SSH 远程服务器…", "Connect to Remote-SSH Server…"),
        subtitle:
          window.VibeRemoteSSH && window.VibeRemoteSSH.isConnected && window.VibeRemoteSSH.isConnected()
            ? txt("管理当前 SSH 远端会话、端口转发与服务重载", "Manage active SSH session, port forwards & reload commands")
            : txt("通过 ~/.ssh/config 与轻量远端代理直接编辑在线网页", "Edit online webpages directly via ~/.ssh/config & lightweight agent"),
        searchText: "ssh remote server ubuntu host tunnel port forward 远程 服务器 网页 隧道 端口转发",
        run() {
          if (window.VibeRemoteSSH && window.VibeRemoteSSH.openModal) {
            window.VibeRemoteSSH.openModal();
          }
        },
      },
      {
        id: "act:web-preview",
        icon: "globe",
        title: txt("打开轻量网页实时预览", "Open Live Web Preview"),
        subtitle: txt("在右侧检查器预览线上站点、SSH 转发端口或本地 HTML", "Preview live URL, forwarded port, or HTML file in right inspector"),
        searchText: "preview web live html browser iframe 网页 预览 实时",
        run() {
          if (window.VibeLayout) window.VibeLayout.openRightPanel("preview");
        },
      },
      {
        id: "act:open-folder",
        icon: "folder-open",
        title: txt("打开本地项目文件夹…", "Open Local Project Folder…"),
        subtitle: txt("切换当前工作区目录", "Switch active workspace folder"),
        searchText: "open folder workspace project 打开 文件夹 工作区 项目",
        run() {
          const btn = document.getElementById("btn-pick-folder");
          if (btn) btn.click();
        },
      },
      {
        id: "act:new-file",
        icon: "file-plus",
        title: txt("新建文档", "Create New Document"),
        subtitle: txt("在当前项目创建新文档文件", "Create a new document in workspace"),
        searchText: "new file create document 新建 文档 文件",
        run() {
          const btn = document.getElementById("btn-new-file");
          if (btn) btn.click();
        },
      },
    ];

    actions.forEach((a) => {
      items.push({
        id: a.id,
        group: t("cmd_group_actions"),
        groupOrder: 2,
        iconHtml: ico(a.icon, 14),
        title: a.title,
        subtitle: a.subtitle,
        kbd: a.kbd || "",
        searchText: `${a.title} ${a.subtitle} ${a.searchText}`,
        run: a.run,
      });
    });

    // 3. Current Document Blocks / Outline
    if (docData && Array.isArray(docData.segments)) {
      docData.segments.forEach((seg) => {
        const tag = seg.ai_tag || "";
        const title =
          seg.title ||
          seg.signature ||
          seg.purpose_comment ||
          (tag ? `@AI:${tag}` : "");
        if (!title && !tag) return;
        const lineRange = `L${seg.start_line}${seg.end_line && seg.end_line !== seg.start_line ? `-L${seg.end_line}` : ""}`;
        const iconHtml =
          tag && window.VibeIcons
            ? window.VibeIcons.tagIcon(tag, { size: 13 })
            : ico("code", 13);
        items.push({
          id: `seg:${seg.id}`,
          group: t("cmd_group_outline"),
          groupOrder: 3,
          iconHtml,
          title: title || lineRange,
          subtitle: `${currentFile} · ${lineRange}${tag ? ` · @AI:${tag}` : ""}`,
          badge: tag ? `@AI:${tag}` : "",
          badgeTag: tag,
          searchText: `${title} ${tag} ${lineRange} ${seg.signature || ""} ${seg.purpose_comment || ""}`,
          run() {
            if (window.VibeDocHost && window.VibeDocHost.jumpToSegment) {
              window.VibeDocHost.jumpToSegment(seg.id);
            }
          },
        });
      });
    }

    // 4. Workspace Files
    files.forEach((filepath) => {
      const name = filepath.split("/").pop() || filepath;
      const meta = fileMeta[filepath] || {};
      const subParts = [];
      if (filepath.includes("/")) subParts.push(filepath.slice(0, filepath.lastIndexOf("/")));
      if (meta.role_label) subParts.push(meta.role_label);
      const isCurrent = filepath === currentFile;
      items.push({
        id: `file:${filepath}`,
        group: t("cmd_group_files"),
        groupOrder: 0,
        iconHtml: window.VibeIcons ? window.VibeIcons.fileIcon(filepath, { size: 14 }) : ico("file-text", 14),
        title: name,
        subtitle: subParts.join(" · ") || filepath,
        badge: isCurrent ? txt("当前", "Open") : "",
        searchText: `${name} ${filepath} ${meta.module || ""} ${meta.role_label || ""}`,
        run() {
          if (window.VibeDocHost && window.VibeDocHost.openFile) {
            window.VibeDocHost.openFile(filepath);
          }
        },
      });
    });

    // 5. Themes
    if (window.VibeThemeRegistry && window.VibeThemeRegistry.list) {
      const curTheme = window.VibeThemeRegistry.getCurrent();
      const curId = curTheme ? curTheme.id : "";
      window.VibeThemeRegistry.list().forEach((th) => {
        const label = th.nameKey && window.VibeI18n ? window.VibeI18n.t(th.nameKey) : th.name;
        items.push({
          id: `theme:${th.id}`,
          group: t("cmd_group_themes"),
          groupOrder: 4,
          iconHtml: ico(th.mode === "dark" ? "moon" : "sun", 14),
          title: label,
          subtitle: th.mode === "dark" ? txt("深色主题", "Dark theme") : txt("浅色主题", "Light theme"),
          badge: th.id === curId ? txt("使用中", "Active") : "",
          searchText: `theme 主题 ${label} ${th.id} ${th.mode}`,
          run() {
            window.VibeThemeRegistry.apply(th.id);
            const sel = document.getElementById("theme-select");
            if (sel) sel.value = th.id;
          },
        });
      });
    }

    return items;
  }

  function filterItems(q) {
    const all = collectAllItems();
    const trimmed = String(q || "").trim();
    if (!trimmed) {
      // Default curated view: current & top files + views + key actions
      const out = [];
      const files = all.filter((x) => x.groupOrder === 0).slice(0, 6);
      const views = all.filter((x) => x.groupOrder === 1);
      const actions = all.filter((x) => x.groupOrder === 2).slice(0, 7);
      const outline = all.filter((x) => x.groupOrder === 3).slice(0, 5);
      out.push(...files, ...views, ...actions, ...outline);
      return out;
    }

    const scored = [];
    for (const item of all) {
      const sTitle = scoreMatch(item.title, trimmed) * 1.3;
      const sAll = scoreMatch(item.searchText, trimmed);
      const best = Math.max(sTitle, sAll);
      if (best > 0) {
        scored.push({ item, score: best });
      }
    }
    scored.sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      return a.item.groupOrder - b.item.groupOrder;
    });
    return scored.slice(0, 40).map((x) => x.item);
  }

  function renderList() {
    const listEl = document.getElementById("cmd-palette-list");
    if (!listEl) return;

    renderedItems = filterItems(query);
    if (activeIndex >= renderedItems.length) activeIndex = 0;
    if (activeIndex < 0) activeIndex = 0;

    if (!renderedItems.length) {
      listEl.innerHTML = `<div class="cmd-empty">${ico("search", 16)}<span>${esc(t("cmd_empty"))}</span></div>`;
      return;
    }

    // Group preserving first appearance order
    const groups = [];
    const byGroup = new Map();
    renderedItems.forEach((item, idx) => {
      if (!byGroup.has(item.group)) {
        const arr = [];
        byGroup.set(item.group, arr);
        groups.push({ name: item.group, items: arr });
      }
      byGroup.get(item.group).push({ item, idx });
    });

    const html = groups
      .map((g) => {
        const rows = g.items
          .map(({ item, idx }) => {
            const activeCls = idx === activeIndex ? "is-active" : "";
            const badgeCls = item.badgeTag ? ` cmd-badge-${item.badgeTag.toLowerCase()}` : "";
            const badgeHtml = item.badge
              ? `<span class="cmd-item-badge${badgeCls}">${esc(item.badge)}</span>`
              : "";
            const kbdHtml = item.kbd ? `<kbd class="cmd-item-kbd">${esc(item.kbd)}</kbd>` : "";
            return `
              <button type="button" class="cmd-item ${activeCls}" role="option" aria-selected="${idx === activeIndex ? "true" : "false"}" data-cmd-idx="${idx}">
                <span class="cmd-item-ico">${item.iconHtml}</span>
                <span class="cmd-item-body">
                  <span class="cmd-item-title">${esc(item.title)}</span>
                  ${item.subtitle ? `<span class="cmd-item-sub">${esc(item.subtitle)}</span>` : ""}
                </span>
                ${badgeHtml}
                ${kbdHtml}
              </button>
            `;
          })
          .join("");
        return `<div class="cmd-group"><div class="cmd-group-label">${esc(g.name)}</div>${rows}</div>`;
      })
      .join("");

    listEl.innerHTML = html;
  }

  function updateActiveClass() {
    const listEl = document.getElementById("cmd-palette-list");
    if (!listEl) return;
    listEl.querySelectorAll(".cmd-item").forEach((el) => {
      const idx = parseInt(el.getAttribute("data-cmd-idx"), 10);
      const isAct = idx === activeIndex;
      el.classList.toggle("is-active", isAct);
      el.setAttribute("aria-selected", isAct ? "true" : "false");
      if (isAct) {
        el.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function executeItem(idx) {
    const item = renderedItems[idx];
    if (!item) return;
    close();
    try {
      item.run();
    } catch (err) {
      console.error("[VibeCommandPalette] command failed:", err);
    }
  }

  function open() {
    const backdrop = document.getElementById("command-palette-modal");
    const input = document.getElementById("cmd-palette-input");
    if (!backdrop || !input) return;

    if (window.VibeLayout && window.VibeLayout.setPrefsOpen) {
      window.VibeLayout.setPrefsOpen(false);
    }
    lastFocusedEl = document.activeElement;
    isOpen = true;
    query = "";
    activeIndex = 0;
    input.value = "";
    input.placeholder = t("cmd_placeholder");
    backdrop.classList.remove("hidden");
    renderList();
    window.setTimeout(() => {
      input.focus();
    }, 10);
  }

  function close() {
    const backdrop = document.getElementById("command-palette-modal");
    if (!backdrop) return;
    isOpen = false;
    backdrop.classList.add("hidden");
    if (lastFocusedEl && typeof lastFocusedEl.focus === "function") {
      try {
        lastFocusedEl.focus({ preventScroll: true });
      } catch (_) {}
    }
    lastFocusedEl = null;
  }

  function toggle() {
    if (isOpen) close();
    else open();
  }

  function syncTriggerHint() {
    const kbdEl = document.getElementById("cmd-trigger-kbd");
    if (kbdEl) {
      kbdEl.textContent = isMacPlatform() ? "⌘K" : "Ctrl K";
    }
    const input = document.getElementById("cmd-palette-input");
    if (input) input.placeholder = t("cmd_placeholder");
  }

  function init() {
    if (initialized) return;
    initialized = true;

    const triggerBtn = document.getElementById("btn-open-command-palette");
    const backdrop = document.getElementById("command-palette-modal");
    const input = document.getElementById("cmd-palette-input");
    const listEl = document.getElementById("cmd-palette-list");

    syncTriggerHint();

    if (triggerBtn) {
      triggerBtn.addEventListener("click", () => toggle());
    }

    if (backdrop) {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) close();
      });
    }

    if (input) {
      input.addEventListener("input", () => {
        query = input.value;
        activeIndex = 0;
        renderList();
      });

      input.addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (renderedItems.length) {
            activeIndex = (activeIndex + 1) % renderedItems.length;
            updateActiveClass();
          }
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          if (renderedItems.length) {
            activeIndex = (activeIndex - 1 + renderedItems.length) % renderedItems.length;
            updateActiveClass();
          }
        } else if (e.key === "Enter") {
          e.preventDefault();
          executeItem(activeIndex);
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          close();
        }
      });
    }

    if (listEl) {
      listEl.addEventListener("mousemove", (e) => {
        const btn = e.target.closest(".cmd-item");
        if (!btn) return;
        const idx = parseInt(btn.getAttribute("data-cmd-idx"), 10);
        if (Number.isFinite(idx) && idx !== activeIndex) {
          activeIndex = idx;
          updateActiveClass();
        }
      });
      listEl.addEventListener("click", (e) => {
        const btn = e.target.closest(".cmd-item");
        if (!btn) return;
        const idx = parseInt(btn.getAttribute("data-cmd-idx"), 10);
        if (Number.isFinite(idx)) executeItem(idx);
      });
    }

    window.addEventListener("keydown", (e) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && !e.altKey && !e.shiftKey && (e.key || "").toLowerCase() === "k") {
        e.preventDefault();
        toggle();
        return;
      }
      if (e.key === "Escape" && isOpen) {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
    });

    window.addEventListener("vibedoc:lang-changed", () => {
      syncTriggerHint();
      if (isOpen) renderList();
    });
  }

  return {
    init,
    open,
    close,
    toggle,
    isOpen: () => isOpen,
  };
})();
