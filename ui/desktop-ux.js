/**
 * VibeDoc 原生桌面交互组件库 (ui/desktop-ux.js)
 *
 * 统一提供 4 类桌面级基础体验（零外部依赖、100% 离线、浅/深色自适应、支持 keyboard 与 prefers-reduced-motion）：
 * 1. window.VibeToast       — 右下角非阻塞轻量通知栈
 * 2. window.VibeDialog      — 统一风格应用内 confirm / prompt / alert 弹窗（替代浏览器原生丑弹窗）
 * 3. window.VibeContextMenu — 左侧文件树 / 文件标签页 / 语义块卡片 右键上下文菜单
 * 4. window.VibeTooltip     — 顶栏与工具栏图标按钮统一轻量 Tooltip（自动解析快捷键徽标）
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
    return window.VibeIcons ? window.VibeIcons.svg(name, { size: size || 14 }) : "";
  }

  async function copyToClipboard(text) {
    const val = String(text || "");
    if (!val) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(val);
        return true;
      }
    } catch (_) {}
    try {
      const ta = document.createElement("textarea");
      ta.value = val;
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

  // ===========================================================================
  // 1. Unified Non-Blocking Toast Stack (window.VibeToast)
  // ===========================================================================
  window.VibeToast = (function () {
    let stackEl = null;

    function ensureStack() {
      if (!stackEl || !document.body.contains(stackEl)) {
        stackEl = document.createElement("div");
        stackEl.id = "vibe-toast-stack";
        stackEl.className = "vibe-toast-stack";
        stackEl.setAttribute("aria-live", "polite");
        stackEl.setAttribute("aria-atomic", "false");
        document.body.appendChild(stackEl);
      }
      return stackEl;
    }

    function show(message, opts) {
      const o = typeof opts === "string" ? { kind: opts } : opts || {};
      const kind = ["ok", "warn", "err", "info"].includes(o.kind) ? o.kind : "info";
      const duration = typeof o.duration === "number" ? o.duration : kind === "err" ? 4200 : 2600;
      const stack = ensureStack();

      while (stack.children.length >= 3) {
        stack.firstElementChild.remove();
      }

      const iconMap = {
        ok: "check-circle",
        warn: "alert-triangle",
        err: "x-circle",
        info: "info",
      };

      const item = document.createElement("div");
      item.className = `vibe-toast vibe-toast-${kind}`;
      item.setAttribute("role", kind === "err" ? "alert" : "status");
      item.innerHTML = `
        <span class="vibe-toast-ico">${ico(iconMap[kind], 14)}</span>
        <span class="vibe-toast-msg">${esc(message)}</span>
        ${
          o.actionLabel
            ? `<button type="button" class="vibe-toast-action">${esc(o.actionLabel)}</button>`
            : ""
        }
        <button type="button" class="vibe-toast-close" aria-label="${esc(txt("关闭", "Dismiss"))}">${ico("x", 12)}</button>
      `;

      let timer = null;
      const dismiss = () => {
        if (timer) clearTimeout(timer);
        if (!item.parentNode) return;
        item.classList.add("is-leaving");
        window.setTimeout(() => item.remove(), 160);
      };

      const closeBtn = item.querySelector(".vibe-toast-close");
      if (closeBtn) closeBtn.addEventListener("click", dismiss);

      const actBtn = item.querySelector(".vibe-toast-action");
      if (actBtn && typeof o.onAction === "function") {
        actBtn.addEventListener("click", () => {
          dismiss();
          o.onAction();
        });
      }

      stack.appendChild(item);
      if (duration > 0) {
        timer = window.setTimeout(dismiss, duration);
      }
      return dismiss;
    }

    return {
      show,
      ok: (msg, opts) => show(msg, Object.assign({ kind: "ok" }, opts)),
      warn: (msg, opts) => show(msg, Object.assign({ kind: "warn" }, opts)),
      err: (msg, opts) => show(msg, Object.assign({ kind: "err" }, opts)),
      info: (msg, opts) => show(msg, Object.assign({ kind: "info" }, opts)),
    };
  })();

  // ===========================================================================
  // 2. Native-Style Modal Dialogs (window.VibeDialog)
  // ===========================================================================
  window.VibeDialog = (function () {
    let backdropEl = null;
    let activeResolve = null;
    let activeCleanup = null;

    function ensureDom() {
      if (backdropEl && document.body.contains(backdropEl)) return backdropEl;
      backdropEl = document.createElement("div");
      backdropEl.id = "vibe-dialog-modal";
      backdropEl.className = "modal-backdrop vibe-dialog-backdrop hidden";
      backdropEl.innerHTML = `
        <div class="modal-window vibe-dialog-window" role="dialog" aria-modal="true" aria-labelledby="vibe-dialog-title">
          <div class="vibe-dialog-body">
            <div class="vibe-dialog-head">
              <span id="vibe-dialog-ico" class="vibe-dialog-ico"></span>
              <div class="vibe-dialog-head-text">
                <h3 id="vibe-dialog-title" class="vibe-dialog-title"></h3>
                <p id="vibe-dialog-message" class="vibe-dialog-message"></p>
              </div>
            </div>
            <div id="vibe-dialog-input-wrap" class="vibe-dialog-input-wrap" hidden>
              <input id="vibe-dialog-input" type="text" class="vibe-dialog-input" autocomplete="off" spellcheck="false" />
              <div id="vibe-dialog-error" class="vibe-dialog-error" role="alert" hidden></div>
            </div>
          </div>
          <div class="vibe-dialog-footer">
            <button type="button" id="vibe-dialog-cancel" class="btn"></button>
            <button type="button" id="vibe-dialog-ok" class="btn btn-primary"></button>
          </div>
        </div>
      `;
      document.body.appendChild(backdropEl);
      return backdropEl;
    }

    function openInternal(cfg) {
      if (activeCleanup) {
        activeCleanup();
        if (activeResolve) activeResolve(cfg.kind === "prompt" ? null : false);
      }

      const root = ensureDom();
      const prevFocus = document.activeElement;
      const icoEl = root.querySelector("#vibe-dialog-ico");
      const titleEl = root.querySelector("#vibe-dialog-title");
      const msgEl = root.querySelector("#vibe-dialog-message");
      const inputWrap = root.querySelector("#vibe-dialog-input-wrap");
      const inputEl = root.querySelector("#vibe-dialog-input");
      const errEl = root.querySelector("#vibe-dialog-error");
      const cancelBtn = root.querySelector("#vibe-dialog-cancel");
      const okBtn = root.querySelector("#vibe-dialog-ok");

      const tone = cfg.tone || "primary";
      const iconName =
        cfg.icon ||
        (tone === "danger" ? "alert-triangle" : cfg.kind === "prompt" ? "edit" : "info");

      icoEl.className = `vibe-dialog-ico tone-${tone}`;
      icoEl.innerHTML = ico(iconName, 17);
      titleEl.textContent = cfg.title || txt("确认操作", "Confirm");
      msgEl.textContent = cfg.message || "";
      msgEl.hidden = !cfg.message;

      const isPrompt = cfg.kind === "prompt";
      const isAlert = cfg.kind === "alert";

      inputWrap.hidden = !isPrompt;
      errEl.hidden = true;
      errEl.textContent = "";
      if (isPrompt) {
        inputEl.value = cfg.defaultValue != null ? String(cfg.defaultValue) : "";
        inputEl.placeholder = cfg.placeholder || "";
      }

      cancelBtn.hidden = isAlert;
      cancelBtn.textContent = cfg.cancelLabel || txt("取消", "Cancel");

      okBtn.textContent =
        cfg.confirmLabel ||
        cfg.okLabel ||
        (isAlert ? txt("好", "OK") : txt("确定", "Confirm"));
      okBtn.className = `btn ${tone === "danger" ? "vibe-btn-danger-solid" : "btn-primary"}`;

      root.classList.remove("hidden");

      return new Promise((resolve) => {
        activeResolve = resolve;

        const closeWith = (val) => {
          cleanup();
          root.classList.add("hidden");
          if (prevFocus && typeof prevFocus.focus === "function") {
            try {
              prevFocus.focus({ preventScroll: true });
            } catch (_) {}
          }
          activeResolve = null;
          resolve(val);
        };

        const submit = () => {
          if (isPrompt) {
            const raw = inputEl.value;
            if (typeof cfg.validator === "function") {
              const errMsg = cfg.validator(raw);
              if (errMsg) {
                errEl.textContent = errMsg;
                errEl.hidden = false;
                inputEl.focus();
                return;
              }
            }
            closeWith(raw);
          } else if (isAlert) {
            closeWith(undefined);
          } else {
            closeWith(true);
          }
        };

        const cancel = () => {
          if (isPrompt) closeWith(null);
          else if (isAlert) closeWith(undefined);
          else closeWith(false);
        };

        const onBackdropClick = (e) => {
          if (e.target === root) cancel();
        };

        const onKeydown = (e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            cancel();
          } else if (e.key === "Enter") {
            if (isPrompt || document.activeElement !== cancelBtn) {
              e.preventDefault();
              e.stopPropagation();
              submit();
            }
          }
        };

        const onInput = () => {
          if (!errEl.hidden) {
            errEl.hidden = true;
            errEl.textContent = "";
          }
        };

        const cleanup = () => {
          root.removeEventListener("click", onBackdropClick);
          okBtn.removeEventListener("click", submit);
          cancelBtn.removeEventListener("click", cancel);
          inputEl.removeEventListener("input", onInput);
          window.removeEventListener("keydown", onKeydown, true);
          activeCleanup = null;
        };

        activeCleanup = cleanup;
        root.addEventListener("click", onBackdropClick);
        okBtn.addEventListener("click", submit);
        cancelBtn.addEventListener("click", cancel);
        inputEl.addEventListener("input", onInput);
        window.addEventListener("keydown", onKeydown, true);

        window.setTimeout(() => {
          if (isPrompt) {
            inputEl.focus();
            const val = inputEl.value || "";
            const slash = val.lastIndexOf("/");
            const dot = val.lastIndexOf(".");
            if (cfg.selectStem && dot > slash + 1) {
              inputEl.setSelectionRange(slash + 1, dot);
            } else {
              inputEl.select();
            }
          } else {
            okBtn.focus();
          }
        }, 15);
      });
    }

    function confirm(messageOrOpts) {
      const cfg =
        typeof messageOrOpts === "string"
          ? { title: txt("确认操作", "Confirm"), message: messageOrOpts }
          : Object.assign({ title: txt("确认操作", "Confirm") }, messageOrOpts);
      return openInternal(Object.assign({ kind: "confirm" }, cfg));
    }

    function prompt(messageOrOpts, defaultValue) {
      const cfg =
        typeof messageOrOpts === "string"
          ? { title: txt("请输入", "Input"), message: messageOrOpts, defaultValue: defaultValue || "" }
          : Object.assign({ title: txt("请输入", "Input") }, messageOrOpts);
      return openInternal(Object.assign({ kind: "prompt" }, cfg));
    }

    function alert(messageOrOpts) {
      const cfg =
        typeof messageOrOpts === "string"
          ? { title: txt("提示", "Notice"), message: messageOrOpts }
          : Object.assign({ title: txt("提示", "Notice") }, messageOrOpts);
      return openInternal(Object.assign({ kind: "alert" }, cfg));
    }

    return {
      confirm,
      prompt,
      alert,
      isOpen: () => Boolean(backdropEl && !backdropEl.classList.contains("hidden")),
    };
  })();

  // ===========================================================================
  // 3. Unified Desktop Right-Click Context Menu (window.VibeContextMenu)
  // ===========================================================================
  window.VibeContextMenu = (function () {
    let menuEl = null;
    let initialized = false;
    let currentItems = [];

    function ensureMenu() {
      if (!menuEl || !document.body.contains(menuEl)) {
        menuEl = document.createElement("div");
        menuEl.id = "vibe-context-menu";
        menuEl.className = "vibe-context-menu hidden";
        menuEl.setAttribute("role", "menu");
        document.body.appendChild(menuEl);
      }
      return menuEl;
    }

    function close() {
      if (!menuEl) return;
      menuEl.classList.add("hidden");
      menuEl.innerHTML = "";
      currentItems = [];
    }

    function isOpen() {
      return Boolean(menuEl && !menuEl.classList.contains("hidden"));
    }

    function show(x, y, items) {
      const valid = (items || []).filter(Boolean);
      if (!valid.length) return;

      if (window.VibeMenuBar && window.VibeMenuBar.closeAll) {
        window.VibeMenuBar.closeAll();
      }
      if (window.VibeLayout && window.VibeLayout.setPrefsOpen) {
        window.VibeLayout.setPrefsOpen(false);
      }

      const el = ensureMenu();
      currentItems = valid;
      el.innerHTML = valid
        .map((item, idx) => {
          if (item.type === "sep") return '<div class="menu-sep" role="separator"></div>';
          if (item.type === "hint") return `<div class="menu-section-hint">${esc(item.label)}</div>`;
          const iconHtml = item.icon ? ico(item.icon, 13) : "";
          const kbdHtml = item.kbd ? `<span class="menu-action-kbd">${esc(item.kbd)}</span>` : "";
          const cls = `menu-action-item${item.danger ? " is-danger" : ""}`;
          const dis = item.disabled ? "disabled" : "";
          return `
            <button type="button" class="${cls}" role="menuitem" data-ctx-idx="${idx}" ${dis}>
              <span class="menu-action-check">${iconHtml}</span>
              <span class="menu-action-label">${esc(item.label)}</span>
              ${kbdHtml}
            </button>
          `;
        })
        .join("");

      el.classList.remove("hidden");
      el.style.left = "0px";
      el.style.top = "0px";

      const rect = el.getBoundingClientRect();
      const pad = 8;
      let left = x;
      let top = y;
      if (left + rect.width > window.innerWidth - pad) {
        left = Math.max(pad, window.innerWidth - rect.width - pad);
      }
      if (top + rect.height > window.innerHeight - pad) {
        top = Math.max(pad, window.innerHeight - rect.height - pad);
      }
      el.style.left = `${Math.round(left)}px`;
      el.style.top = `${Math.round(top)}px`;
    }

    function projectMapItem(filepath) {
      return {
        label: txt("在项目架构中定位", "Reveal in Project Map"),
        icon: "layers",
        run() {
          const tab = document.querySelector('.mode-tab[data-mode="project"]');
          if (!tab) return;
          if (!tab.classList.contains("active")) tab.click();
          if (tab.classList.contains("active")) window.VibeProjectMap?.focusFile(filepath);
        },
      };
    }

    function buildFileMenuItems(filepath) {
      const host = window.VibeDocHost;
      const selected = host && host.getCollabSelection ? host.getCollabSelection() : [];
      const inBasket = selected.includes(filepath);
      return [
        {
          label: txt("打开文件", "Open File"),
          icon: "file-text",
          run() {
            if (host && host.openFile) host.openFile(filepath);
          },
        },
        projectMapItem(filepath),
        {
          label: txt("在变更审查中查看", "Inspect in Change Review"),
          icon: "shield-check",
          async run() {
            if (host && host.openFile) await host.openFile(filepath);
            const tab = document.querySelector('.mode-tab[data-mode="review"]');
            if (tab) tab.click();
          },
        },
        {
          label: txt("在协作 Lab 中打开", "Open in Collaboration Lab"),
          icon: "flask",
          async run() {
            if (host && host.openFile) await host.openFile(filepath);
            const tab = document.querySelector('.mode-tab[data-mode="lab"]');
            if (tab) tab.click();
          },
        },
        { type: "sep" },
        {
          label: inBasket
            ? txt("移出跨文件编排篮", "Remove from Collab Basket")
            : txt("加入跨文件编排篮", "Add to Collab Basket"),
          icon: inBasket ? "minus" : "plus",
          run() {
            if (host && host.toggleCollabFile) host.toggleCollabFile(filepath);
            window.VibeToast.info(
              inBasket
                ? txt(`已从编排篮移出 ${filepath}`, `Removed ${filepath} from basket`)
                : txt(`已加入编排篮 ${filepath}`, `Added ${filepath} to basket`)
            );
          },
        },
        {
          label: txt("拷贝相对路径", "Copy Relative Path"),
          icon: "copy",
          async run() {
            if (await copyToClipboard(filepath)) {
              window.VibeToast.ok(txt(`已拷贝路径：${filepath}`, `Copied: ${filepath}`));
            }
          },
        },
      ];
    }

    function buildTabMenuItems(filepath) {
      const host = window.VibeDocHost;
      const tabs = host && host.getOpenTabs ? host.getOpenTabs() : [];
      const idx = tabs.indexOf(filepath);
      const hasOthers = tabs.length > 1;
      const hasRight = idx >= 0 && idx < tabs.length - 1;

      return [
        {
          label: txt("关闭标签", "Close Tab"),
          icon: "x",
          disabled: tabs.length <= 1,
          run() {
            if (host && host.closeTab) host.closeTab(filepath);
          },
        },
        {
          label: txt("关闭其他标签", "Close Other Tabs"),
          icon: "columns",
          disabled: !hasOthers,
          run() {
            if (host && host.closeOtherTabs) host.closeOtherTabs(filepath);
          },
        },
        {
          label: txt("关闭右侧标签", "Close Tabs to the Right"),
          icon: "arrow-right",
          disabled: !hasRight,
          run() {
            if (host && host.closeTabsToRight) host.closeTabsToRight(filepath);
          },
        },
        { type: "sep" },
        projectMapItem(filepath),
        {
          label: txt("在变更审查中打开", "Open in Change Review"),
          icon: "shield-check",
          async run() {
            if (host && host.openFile) await host.openFile(filepath);
            const tab = document.querySelector('.mode-tab[data-mode="review"]');
            if (tab) tab.click();
          },
        },
        {
          label: txt("拷贝文件路径", "Copy File Path"),
          icon: "copy",
          async run() {
            if (await copyToClipboard(filepath)) {
              window.VibeToast.ok(txt(`已拷贝路径：${filepath}`, `Copied: ${filepath}`));
            }
          },
        },
      ];
    }

    function buildBlockMenuItems(segId) {
      const host = window.VibeDocHost;
      const st = host && host.getState ? host.getState() : {};
      const segs = (st.currentDocData && st.currentDocData.segments) || [];
      const seg = segs.find((s) => s.id === segId);
      if (!seg) return [];
      const lineRef = `${st.currentFile || ""}#L${seg.start_line}${seg.end_line && seg.end_line !== seg.start_line ? `-L${seg.end_line}` : ""}`;
      const tagLabel = seg.ai_tag ? `@AI:${seg.ai_tag}` : txt("普通区块", "Standard Block");

      return [
        { type: "hint", label: `${tagLabel} · L${seg.start_line}–L${seg.end_line}` },
        {
          label: txt("行内编辑此区块", "Edit Block Inline"),
          icon: "edit",
          run() {
            if (host && host.openBlockEditorById) host.openBlockEditorById(segId, "inline");
          },
        },
        {
          label: txt("弹窗编辑与切换 @AI 标签", "Edit in Popup & Tag Inspector"),
          icon: "tag",
          run() {
            if (host && host.openBlockEditorById) host.openBlockEditorById(segId, "modal");
          },
        },
        { type: "sep" },
        {
          label: txt("拷贝行号定位引用", "Copy Line Reference"),
          icon: "link",
          async run() {
            if (await copyToClipboard(lineRef)) {
              window.VibeToast.ok(txt(`已拷贝定位：${lineRef}`, `Copied: ${lineRef}`));
            }
          },
        },
        {
          label: txt("拷贝区块原文", "Copy Block Source"),
          icon: "copy",
          async run() {
            if (await copyToClipboard(seg.raw_text || "")) {
              window.VibeToast.ok(txt("已拷贝区块原文", "Block source copied"));
            }
          },
        },
        {
          label: txt("在纯文本源码中查看", "View in Source Mode"),
          icon: "source",
          run() {
            const tab = document.querySelector('.mode-tab[data-mode="raw"]');
            if (tab) tab.click();
          },
        },
      ];
    }

    function init() {
      if (initialized) return;
      initialized = true;

      document.addEventListener("contextmenu", (e) => {
        // 保留原生输入框/文本域的浏览器右键拼写/粘贴菜单
        const tag = e.target && e.target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || (e.target && e.target.isContentEditable)) {
          return;
        }

        const fileRow = e.target.closest("#file-list .tree-file-row[data-file]");
        if (fileRow) {
          e.preventDefault();
          show(e.clientX, e.clientY, buildFileMenuItems(fileRow.getAttribute("data-file")));
          return;
        }

        const tabEl = e.target.closest("#workspace-tabs-bar .ws-file-tab[data-tab-file]");
        if (tabEl) {
          e.preventDefault();
          show(e.clientX, e.clientY, buildTabMenuItems(tabEl.getAttribute("data-tab-file")));
          return;
        }

        const segEl = e.target.closest("#view-blocks .block-segment[data-seg-id]");
        if (segEl && !e.target.closest(".inline-block-editor")) {
          // 如果用户正在选中文本，保留原生拷贝右键菜单
          const sel = window.getSelection ? window.getSelection().toString().trim() : "";
          if (sel.length > 0) return;
          e.preventDefault();
          show(e.clientX, e.clientY, buildBlockMenuItems(segEl.getAttribute("data-seg-id")));
        }
      });

      document.addEventListener("click", (e) => {
        if (!isOpen()) return;
        const btn = e.target.closest("#vibe-context-menu [data-ctx-idx]");
        if (btn && !btn.disabled) {
          const idx = parseInt(btn.getAttribute("data-ctx-idx"), 10);
          const item = currentItems[idx];
          close();
          if (item && typeof item.run === "function") {
            item.run();
          }
          return;
        }
        if (menuEl && !menuEl.contains(e.target)) {
          close();
        }
      });

      window.addEventListener("scroll", () => {
        if (isOpen()) close();
      }, true);

      window.addEventListener("resize", () => {
        if (isOpen()) close();
      });

      window.addEventListener("keydown", (e) => {
        if (!isOpen()) return;
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          close();
          return;
        }
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          const items = Array.from(menuEl.querySelectorAll(".menu-action-item:not(:disabled)"));
          if (!items.length) return;
          e.preventDefault();
          const cur = items.findIndex((el) => el.classList.contains("is-focused"));
          items.forEach((el) => el.classList.remove("is-focused"));
          const next =
            cur === -1
              ? e.key === "ArrowDown" ? 0 : items.length - 1
              : (cur + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
          items[next].classList.add("is-focused");
          items[next].focus();
        }
      });
    }

    return {
      init,
      show,
      close,
      isOpen,
    };
  })();

  // ===========================================================================
  // 4. Unified Lightweight Desktop Tooltip (window.VibeTooltip)
  // ===========================================================================
  window.VibeTooltip = (function () {
    let tipEl = null;
    let activeTarget = null;
    let showTimer = null;
    let lastHideAt = 0;
    let initialized = false;

    const TARGET_SELECTOR =
      ".topbar button[title], .topbar button[data-vibe-tip], " +
      ".app-menubar button[title], .app-menubar button[data-vibe-tip], " +
      ".statusbar button[title], .statusbar button[data-vibe-tip], " +
      ".flowchart-toolbar button[title], .flowchart-toolbar button[data-vibe-tip], " +
      ".sidebar-btn-group button[title], .sidebar-btn-group button[data-vibe-tip], #btn-project-map, " +
      ".right-inspector-actions button[title], .right-inspector-actions button[data-vibe-tip]";

    function ensureTip() {
      if (!tipEl || !document.body.contains(tipEl)) {
        tipEl = document.createElement("div");
        tipEl.id = "vibe-ui-tooltip";
        tipEl.className = "vibe-ui-tooltip hidden";
        tipEl.setAttribute("role", "tooltip");
        document.body.appendChild(tipEl);
      }
      return tipEl;
    }

    function parseLabelAndKbd(raw) {
      const s = String(raw || "").trim();
      const m = s.match(/^(.*?)\s*\(([^()]*?(?:⌘|Ctrl|Esc|Alt|Shift|Enter|\+|-)[^()]*)\)\s*$/);
      if (m && m[1].trim()) {
        return { label: m[1].trim(), kbd: m[2].trim() };
      }
      return { label: s, kbd: "" };
    }

    function hide() {
      if (showTimer) {
        clearTimeout(showTimer);
        showTimer = null;
      }
      if (activeTarget && activeTarget.hasAttribute("data-vibe-orig-title")) {
        activeTarget.setAttribute("title", activeTarget.getAttribute("data-vibe-orig-title"));
        activeTarget.removeAttribute("data-vibe-orig-title");
      }
      activeTarget = null;
      if (tipEl && !tipEl.classList.contains("hidden")) {
        tipEl.classList.add("hidden");
        lastHideAt = Date.now();
      }
    }

    function showFor(target) {
      const raw =
        target.getAttribute("data-vibe-tip") ||
        target.getAttribute("data-vibe-orig-title") ||
        target.getAttribute("title") ||
        "";
      if (!raw.trim()) return;

      // 临时移除原生 title，防止双层系统提示框重叠
      if (target.hasAttribute("title")) {
        target.setAttribute("data-vibe-orig-title", target.getAttribute("title"));
        target.removeAttribute("title");
      }

      const tip = ensureTip();
      const { label, kbd } = parseLabelAndKbd(raw);
      tip.innerHTML = `<span>${esc(label)}</span>${kbd ? `<kbd>${esc(kbd)}</kbd>` : ""}`;
      tip.classList.remove("hidden");

      const rect = target.getBoundingClientRect();
      const tipRect = tip.getBoundingClientRect();
      const gap = 7;

      let top = rect.bottom + gap;
      if (top + tipRect.height > window.innerHeight - 8) {
        top = rect.top - tipRect.height - gap;
      }
      let left = rect.left + rect.width / 2 - tipRect.width / 2;
      left = Math.max(8, Math.min(left, window.innerWidth - tipRect.width - 8));

      tip.style.top = `${Math.round(top)}px`;
      tip.style.left = `${Math.round(left)}px`;
    }

    function init() {
      if (initialized) return;
      initialized = true;

      document.addEventListener("pointerenter", (e) => {
        if (!e.target || !e.target.closest) return;
        const target = e.target.closest(TARGET_SELECTOR);
        if (!target || target === activeTarget) return;
        if (window.VibeMenuBar && window.VibeMenuBar.isOpen && window.VibeMenuBar.isOpen()) return;
        if (window.VibeContextMenu && window.VibeContextMenu.isOpen()) return;

        hide();
        activeTarget = target;
        // 连续浏览相邻按钮时缩短延迟，获得原生桌面工具栏质感
        const delay = Date.now() - lastHideAt < 250 ? 60 : 320;
        showTimer = window.setTimeout(() => {
          if (activeTarget === target && document.body.contains(target)) {
            showFor(target);
          }
        }, delay);
      }, true);

      document.addEventListener("pointerleave", (e) => {
        if (activeTarget && e.target === activeTarget) {
          hide();
        }
      }, true);

      document.addEventListener("pointerdown", hide, true);
      window.addEventListener("scroll", hide, true);
      window.addEventListener("blur", hide);
      window.addEventListener("keydown", (e) => {
        if (e.key === "Escape") hide();
      });
    }

    return { init, hide };
  })();

  // ===========================================================================
  // 5. Cross-Platform Native Desktop Shell Bridge
  //    Supports both:
  //    - macOS SwiftUI (WKWebView: window.webkit.messageHandlers.vibedocBridge)
  //    - Windows WinUI 3 (WebView2: window.chrome.webview.postMessage / message)
  //    Exposes window.VibeNativeShellBridge (and alias window.VibeSwiftUIBridge)
  // ===========================================================================
  window.VibeNativeShellBridge = (function () {
    let initialized = false;
    let pushTimer = null;
    let confirmSeq = 0;
    const pendingConfirms = new Map();

    function getTransport() {
      if (
        window.__VIBEDOC_SWIFTUI_SHELL__ &&
        window.webkit &&
        window.webkit.messageHandlers &&
        window.webkit.messageHandlers.vibedocBridge
      ) {
        return {
          kind: "swiftui",
          post(msg) {
            window.webkit.messageHandlers.vibedocBridge.postMessage(msg);
          },
        };
      }
      if (
        (window.__VIBEDOC_WINUI3_SHELL__ || window.__VIBEDOC_NATIVE_SHELL__ === "winui3") &&
        window.chrome &&
        window.chrome.webview &&
        typeof window.chrome.webview.postMessage === "function"
      ) {
        return {
          kind: "winui3",
          post(msg) {
            window.chrome.webview.postMessage(msg);
          },
        };
      }
      return null;
    }

    function getConfirmTransport() {
      if (!window.__VIBEDOC_NATIVE_CONFIRM__) return null;
      const tr = getTransport();
      if (tr) return tr;
      if (
        window.webkit &&
        window.webkit.messageHandlers &&
        window.webkit.messageHandlers.vibedocBridge
      ) {
        return {
          kind: "macos",
          post(msg) {
            window.webkit.messageHandlers.vibedocBridge.postMessage(msg);
          },
        };
      }
      if (
        window.chrome &&
        window.chrome.webview &&
        typeof window.chrome.webview.postMessage === "function"
      ) {
        return {
          kind: "webview2",
          post(msg) {
            window.chrome.webview.postMessage(msg);
          },
        };
      }
      return null;
    }

    function resolveConfirm(requestId, result) {
      const id = String(requestId || "");
      const entry = pendingConfirms.get(id);
      if (!entry) return false;
      clearTimeout(entry.timer);
      pendingConfirms.delete(id);
      entry.resolve(result || { ok: false, status: 0, cancelled: true, data: {} });
      return true;
    }

    async function confirmedPost(route, payload, meta) {
      const tr = getConfirmTransport();
      if (tr) {
        const requestId = `c_${++confirmSeq}_${Date.now()}`;
        return new Promise((resolve) => {
          const timer = window.setTimeout(() => {
            pendingConfirms.delete(requestId);
            resolve({
              ok: false,
              status: 0,
              cancelled: true,
              data: { ok: false, error_code: "confirm_timeout", error: txt("等待桌面原生确认超时", "Native confirmation timed out") },
            });
          }, 300000);
          pendingConfirms.set(requestId, { resolve, timer });
          try {
            tr.post({
              type: "confirmAction",
              shell: tr.kind,
              requestId,
              route: String(route || ""),
              title: (meta && meta.title) || "",
              detail: (meta && meta.detail) || "",
              confirmLabel: (meta && meta.confirmLabel) || "",
              payload: payload || {},
            });
          } catch (_err) {
            clearTimeout(timer);
            pendingConfirms.delete(requestId);
            resolve({
              ok: false,
              status: 0,
              cancelled: false,
              data: { ok: false, error_code: "bridge_error", error: txt("桌面桥接调用失败", "Native bridge call failed") },
            });
          }
        });
      }
      const res = await fetch(route, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload || {}),
      });
      let data = {};
      try {
        data = await res.json();
      } catch (_) {}
      return { ok: res.ok, status: res.status, data, cancelled: false };
    }

    function collectSnapshot() {
      const host = window.VibeDocHost && window.VibeDocHost.getState ? window.VibeDocHost.getState() : {};
      const lay = window.VibeLayout && window.VibeLayout.getState ? window.VibeLayout.getState() : {};
      const activeModeEl = document.querySelector(".mode-tab.active");
      const dirtyDot = document.getElementById("topbar-dirty-dot");
      const editSel = document.getElementById("block-edit-mode");
      const backlogBadge = document.getElementById("backlog-topbar-count");
      const reg = window.VibeThemeRegistry;
      const curTheme = reg && reg.getCurrent ? reg.getCurrent() : null;
      const themesList =
        reg && reg.list
          ? reg.list().map((th) => ({
              id: th.id,
              name: th.nameKey && window.VibeI18n ? window.VibeI18n.t(th.nameKey) : th.name,
              mode: th.mode || "light",
              custom: Boolean(th.custom),
            }))
          : [];
      const upd = window.VibeUpdater && window.VibeUpdater.getState ? window.VibeUpdater.getState() : null;
      const proto = window.VibeProtocolImport && window.VibeProtocolImport.getStatus ? window.VibeProtocolImport.getStatus() : null;

      return {
        currentFile: host.currentFile || "",
        isDirty: Boolean(dirtyDot && !dirtyDot.classList.contains("hidden")),
        activeMode: activeModeEl ? activeModeEl.getAttribute("data-mode") || "blocks" : "blocks",
        leftOpen: Boolean(lay.leftOpen),
        leftView: lay.leftView || "files",
        rightOpen: Boolean(lay.rightOpen),
        rightTab: lay.rightTab || "backlog",
        rightFloating: Boolean(lay.rightFloating),
        backlogCount: backlogBadge ? parseInt(backlogBadge.textContent || "0", 10) || 0 : 0,
        colorMode: document.documentElement.getAttribute("data-vibe-mode") || "light",
        themeId: curTheme ? curTheme.id : "vibedoc-light",
        themes: themesList,
        lang: window.VibeI18n ? window.VibeI18n.getLang() : "zh",
        blockEditMode: editSel ? editSel.value : "inline",
        hoverTooltipEnabled: document.body.classList.contains("sh-tips-enabled"),
        workspaceName: (host.workspaceProfile && host.workspaceProfile.name) || "VibeDoc",
        workspacePath: (host.workspaceProfile && host.workspaceProfile.path) || "",
        fileCount: Array.isArray(host.workspaceFiles) ? host.workspaceFiles.length : 0,
        protocolInitialized: Boolean(proto && proto.initialized),
        updateStatus: upd || null,
      };
    }

    function pushNow() {
      const tr = getTransport();
      if (!tr) return;
      try {
        tr.post({ type: "state", shell: tr.kind, payload: collectSnapshot() });
      } catch (_) {}
    }

    function schedulePush() {
      if (!getTransport()) return;
      if (pushTimer) clearTimeout(pushTimer);
      pushTimer = window.setTimeout(() => {
        pushTimer = null;
        pushNow();
      }, 30);
    }

    function openNativeSettings(tab) {
      const tr = getTransport();
      if (!tr) return false;
      try {
        tr.post({ type: "openSettings", shell: tr.kind, tab: tab || "general" });
        return true;
      } catch (_) {
        return false;
      }
    }

    /**
     * Unified Shell -> Web command dispatcher.
     * Usable both via WebView2 PostWebMessageAsJson and WKWebView evaluateJavaScript.
     */
    function dispatch(rawCmd) {
      let cmd = rawCmd;
      if (typeof cmd === "string") {
        try {
          cmd = JSON.parse(cmd);
        } catch (_) {
          return false;
        }
      }
      if (!cmd || typeof cmd !== "object") return false;
      const type = String(cmd.type || "");
      switch (type) {
        case "execAction":
          if (cmd.actionId && window.VibeMenuBar && window.VibeMenuBar.execAction) {
            window.VibeMenuBar.execAction(String(cmd.actionId));
          }
          break;
        case "setMode":
          if (cmd.mode && window.VibeMenuBar && window.VibeMenuBar.execAction) {
            window.VibeMenuBar.execAction(`view:${cmd.mode}`);
          }
          break;
        case "toggleLeft":
          if (window.VibeLayout && window.VibeLayout.toggleLeft) window.VibeLayout.toggleLeft();
          break;
        case "setLeftView":
          if (cmd.view && window.VibeLayout && window.VibeLayout.setLeftView) {
            window.VibeLayout.setLeftView(String(cmd.view));
          }
          break;
        case "toggleRight":
          if (window.VibeLayout && window.VibeLayout.toggleRightPanel) {
            window.VibeLayout.toggleRightPanel(cmd.tab ? String(cmd.tab) : undefined);
          }
          break;
        case "setRightFloating":
          if (window.VibeLayout && window.VibeLayout.setRightFloating) {
            window.VibeLayout.setRightFloating(Boolean(cmd.floating));
          }
          break;
        case "resetLayout":
          if (window.VibeLayout && window.VibeLayout.resetLayout) window.VibeLayout.resetLayout();
          break;
        case "toggleColorMode":
          if (window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode) {
            window.VibeThemeRegistry.toggleMode();
          }
          break;
        case "applyTheme":
          if (cmd.themeId && window.VibeThemeRegistry && window.VibeThemeRegistry.apply) {
            window.VibeThemeRegistry.apply(String(cmd.themeId));
            const s = document.getElementById("theme-select");
            if (s) s.value = String(cmd.themeId);
          }
          break;
        case "setLang": {
          const s = document.getElementById("lang-select");
          if (s && cmd.lang && s.value !== String(cmd.lang)) {
            s.value = String(cmd.lang);
            s.dispatchEvent(new Event("change"));
          }
          break;
        }
        case "setBlockEditMode": {
          const s = document.getElementById("block-edit-mode");
          if (s && cmd.mode && s.value !== String(cmd.mode)) {
            s.value = String(cmd.mode);
            s.dispatchEvent(new Event("change"));
          }
          break;
        }
        case "setHoverTooltip": {
          const want = Boolean(cmd.enabled);
          const cur = document.body.classList.contains("sh-tips-enabled");
          if (want !== cur) {
            const b = document.getElementById("btn-toggle-tooltip");
            if (b) b.click();
          }
          break;
        }
        case "toggleCommandPalette":
          if (window.VibeCommandPalette && window.VibeCommandPalette.toggle) {
            window.VibeCommandPalette.toggle();
          }
          break;
        case "refreshUpdater":
          if (window.VibeUpdater && window.VibeUpdater.refreshStatus) {
            window.VibeUpdater.refreshStatus();
          }
          break;
        case "requestState":
          pushNow();
          return true;
        case "confirmResult":
          return resolveConfirm(cmd.requestId, {
            ok: Boolean(cmd.ok),
            status: Number(cmd.status || 0),
            cancelled: Boolean(cmd.cancelled),
            data: cmd.data || {},
          });
        default:
          return false;
      }
      schedulePush();
      return true;
    }

    function init() {
      if (initialized) return;
      initialized = true;
      const tr = getTransport();
      const hasWebView2Msg = Boolean(
        window.chrome && window.chrome.webview && typeof window.chrome.webview.addEventListener === "function"
      );
      if (hasWebView2Msg && (tr || window.__VIBEDOC_NATIVE_CONFIRM__)) {
        window.chrome.webview.addEventListener("message", (event) => {
          dispatch(event && event.data);
        });
      }
      if (!tr) return;

      document.documentElement.setAttribute("data-vibe-shell", tr.kind);

      const events = [
        "vibedoc:document-loaded",
        "vibedoc:workspace-changed",
        "vibedoc:theme-changed",
        "vibedoc:themes-updated",
        "vibedoc:lang-changed",
        "vibedoc:layout-changed",
        "vibedoc:update-status",
        "vibedoc:protocol-status",
      ];
      events.forEach((ev) => window.addEventListener(ev, schedulePush));

      document.querySelectorAll(".mode-tab").forEach((btn) => {
        btn.addEventListener("click", () => window.setTimeout(schedulePush, 20));
      });

      const editSel = document.getElementById("block-edit-mode");
      if (editSel) editSel.addEventListener("change", schedulePush);
      const tipBtn = document.getElementById("btn-toggle-tooltip");
      if (tipBtn) tipBtn.addEventListener("click", () => window.setTimeout(schedulePush, 20));

      // Clicking version pill in bottom status bar opens native desktop Settings -> Updates
      const statusUpdBtn = document.getElementById("status-update-btn");
      if (statusUpdBtn) {
        statusUpdBtn.addEventListener(
          "click",
          (e) => {
            if (openNativeSettings("updates")) {
              e.stopImmediatePropagation();
            }
          },
          true
        );
      }

      const dirtyDot = document.getElementById("topbar-dirty-dot");
      const backlogBadge = document.getElementById("backlog-topbar-count");
      if (window.MutationObserver) {
        const obs = new MutationObserver(schedulePush);
        if (dirtyDot) obs.observe(dirtyDot, { attributes: true, attributeFilter: ["class"] });
        if (backlogBadge) obs.observe(backlogBadge, { childList: true, characterData: true, subtree: true });
      }

      window.setTimeout(pushNow, 80);
      window.setTimeout(pushNow, 450);
    }

    return {
      init,
      pushNow,
      dispatch,
      openNativeSettings,
      confirmedPost,
      resolveConfirm,
      canConfirmNative: () => Boolean(getConfirmTransport()),
      isActive: () => Boolean(getTransport()),
      getShellKind: () => {
        const tr = getTransport();
        return tr ? tr.kind : "web";
      },
    };
  })();

  // Backward-compatible alias for macOS SwiftUI shell scripts
  window.VibeSwiftUIBridge = window.VibeNativeShellBridge;
})();
