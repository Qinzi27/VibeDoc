/**
 * VibeDoc 主题工作室 (Theme Studio)
 * 右侧抽屉式主题编辑器：基于任一主题微调颜色 / 字体 / 圆角 / 字号 / 附加 CSS，
 * 实时预览，保存为自定义主题（持久化），并支持 JSON 导入导出。
 * 对外：window.VibeThemeStudio.open() / .close()
 */
(function () {
  const R = () => window.VibeThemeRegistry;
  const isEn = () => window.VibeI18n && window.VibeI18n.getLang() === "en";
  const L = (zh, en) => (isEn() ? en : zh);

  const TAGS = ["lock", "edit", "skip", "constraint", "context"];

  const GROUPS = [
    {
      title: ["表面与边框", "Surfaces"],
      open: true,
      tokens: [
        ["--bg-app", "应用背景", "App background"],
        ["--bg-surface", "卡片/画布", "Surface"],
        ["--sidebar-bg", "侧边栏", "Sidebar"],
        ["--topbar-bg", "顶栏", "Top bar"],
        ["--bg-muted", "弱化底色", "Muted"],
        ["--bg-code", "代码底色", "Code background"],
        ["--border-color", "边框", "Border"],
        ["--border-strong", "强调边框", "Strong border"],
      ],
    },
    {
      title: ["文字", "Text"],
      open: true,
      tokens: [
        ["--text-main", "主文字", "Primary"],
        ["--text-secondary", "次要文字", "Secondary"],
        ["--text-muted", "弱化文字", "Muted"],
      ],
    },
    {
      title: ["强调色", "Accent"],
      open: true,
      tokens: [
        ["--accent-primary", "强调色", "Accent"],
        ["--accent-hover", "悬停", "Hover"],
        ["--accent-soft", "柔和底色", "Soft tint"],
        ["--text-on-accent", "强调色上的文字", "Text on accent"],
      ],
    },
    {
      title: ["@AI:* 语义方块", "@AI:* Blocks"],
      open: false,
      tokens: TAGS.flatMap((tag) => [
        [`--${tag}-bg`, `${tag.toUpperCase()} 底色`, `${tag.toUpperCase()} bg`],
        [`--${tag}-border`, `${tag.toUpperCase()} 边线`, `${tag.toUpperCase()} border`],
        [`--${tag}-badge`, `${tag.toUpperCase()} 徽标`, `${tag.toUpperCase()} badge`],
      ]),
    },
  ];

  const FONT_FIELDS = [
    ["--font-sans", "界面字体", "UI font", "sans"],
    ["--font-heading", "标题字体", "Heading font", "any"],
    ["--font-reading", "正文阅读字体", "Reading font", "any"],
    ["--font-mono", "等宽字体", "Monospace font", "mono"],
  ];

  const FONT_PRESETS = {
    sans: [
      ["系统无衬线", "System sans", '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif'],
      ["Inter", "Inter", 'Inter, -apple-system, "PingFang SC", sans-serif'],
    ],
    serif: [
      ["衬线 (Tiempos/Source Serif)", "Serif (Tiempos/Source Serif)", '"Tiempos Text", "Source Serif 4", "Iowan Old Style", Georgia, "Songti SC", "Noto Serif SC", serif'],
      ["宋体优先", "Songti first", '"Songti SC", "Noto Serif SC", Georgia, serif'],
    ],
    mono: [
      ["SF Mono / Menlo", "SF Mono / Menlo", '"SF Mono", SFMono-Regular, Menlo, Consolas, monospace'],
      ["JetBrains Mono", "JetBrains Mono", '"JetBrains Mono", "SF Mono", Menlo, monospace'],
    ],
    link: [
      ["跟随界面字体", "Same as UI font", "var(--font-sans)"],
      ["跟随衬线字体", "Same as serif font", "var(--font-serif)"],
    ],
  };

  let panel = null;
  let backdrop = null;
  let state = null;

  const esc = (str) =>
    String(str == null ? "" : str).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---- 颜色工具：把任意 CSS 颜色转为 #rrggbb 给 <input type=color> 用 ----
  const ctx = document.createElement("canvas").getContext("2d");
  function toHex(value) {
    if (!value || /var\(|color-mix|gradient/.test(value)) return null;
    try {
      ctx.fillStyle = "#000000";
      ctx.fillStyle = value;
      const v = ctx.fillStyle;
      if (v.startsWith("#")) return v;
      const m = v.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
      if (m) return "#" + [m[1], m[2], m[3]].map((n) => (+n).toString(16).padStart(2, "0")).join("");
    } catch (e) { /* ignore */ }
    return null;
  }

  // 拾色器改了颜色时，保留原值里的透明度
  function withAlpha(hex, original) {
    const m = (original || "").match(/rgba\([^)]*,\s*([\d.]+)\s*\)/);
    if (!m) return hex;
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${m[1]})`;
  }

  function computedVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function loadFrom(themeId) {
    const reg = R();
    const th = reg.resolve(themeId);
    const entry = reg.list().find((x) => x.id === themeId);
    const isCustom = !!(th && entry && entry.custom);
    const baseId = isCustom ? th.extends || reg.getDefaultId() : themeId;
    const values = {};
    const allTokens = GROUPS.flatMap((g) => g.tokens.map((t) => t[0]))
      .concat(FONT_FIELDS.map((f) => f[0]))
      .concat(["--font-serif", "--font-size-base", "--radius-xs", "--radius-sm", "--radius-md", "--radius-lg"]);
    allTokens.forEach((k) => {
      values[k] = (th && th.variables[k]) || computedVar(k);
    });
    state = {
      baseId,
      editingId: isCustom ? themeId : null,
      name: isCustom ? th.name : "",
      mode: (th && th.mode) || "light",
      css: isCustom ? entry.css || "" : "",
      values,
    };
  }

  function livePreview() {
    const base = R().resolve(state.baseId);
    const css = (base ? base.css : "") + "\n" + (state.css || "");
    R().preview(state.values, css, state.mode);
  }

  // ---------------------------------------------------------------------------
  // 渲染
  // ---------------------------------------------------------------------------
  function colorField([token, zh, en]) {
    const val = state.values[token] || "";
    const hex = toHex(val);
    return `
      <div class="ts-field" data-token="${token}">
        <label class="ts-label"><span>${esc(L(zh, en))}</span><code>${token}</code></label>
        <div class="ts-color-row">
          <input type="color" class="ts-swatch" value="${hex || "#000000"}" ${hex ? "" : "disabled"} />
          <input type="text" class="ts-text" value="${esc(val)}" spellcheck="false" />
        </div>
      </div>`;
  }

  function fontField([token, zh, en, kind]) {
    const val = state.values[token] || "";
    const presets =
      kind === "sans" ? FONT_PRESETS.sans.concat(FONT_PRESETS.serif)
      : kind === "mono" ? FONT_PRESETS.mono
      : FONT_PRESETS.link.concat(FONT_PRESETS.serif, FONT_PRESETS.sans);
    const opts = presets
      .map((p) => `<option value="${esc(p[2])}" ${p[2] === val ? "selected" : ""}>${esc(L(p[0], p[1]))}</option>`)
      .join("");
    return `
      <div class="ts-field" data-token="${token}">
        <label class="ts-label"><span>${esc(L(zh, en))}</span><code>${token}</code></label>
        <select class="select-control ts-font-preset"><option value="">${L("自定义…", "Custom…")}</option>${opts}</select>
        <input type="text" class="ts-text ts-font-text" value="${esc(val)}" spellcheck="false" style="font-family:${esc(val)}" />
      </div>`;
  }

  function isEmbeddedMode() {
    return Boolean(document.getElementById("theme-studio-panel-root"));
  }

  function render() {
    const reg = R();
    const customs = reg.list().filter((t) => t.custom);
    const radius = parseInt(state.values["--radius-sm"], 10) || 6;
    const fsize = parseFloat(state.values["--font-size-base"]) || 14;
    const embedded = isEmbeddedMode();

    const headerHtml = embedded
      ? ""
      : `
      <div class="ts-header">
        <div>
          <div class="ts-title">${L("主题工作室", "Theme Studio")}</div>
          <div class="ts-sub">${L("所有改动实时预览，保存后写入本地", "Live preview · saved locally")}</div>
        </div>
        <button class="btn ts-close" data-act="close">✕</button>
      </div>`;

    panel.innerHTML = `
      ${headerHtml}

      <div class="ts-body">
        ${embedded ? `<div class="ts-sub" style="margin-bottom:8px;">${L("所有改动实时预览（不遮挡画布），保存后写入本地", "Live preview alongside canvas · saved locally")}</div>` : ""}
        <div class="ts-gallery">
          ${reg.list().map((t) => `
            <button class="ts-theme-chip ${t.id === (state.editingId || state.baseId) ? "active" : ""}" data-pick="${esc(t.id)}" title="${esc(t.displayName)}">
              <span class="ts-chip-swatch" style="background:${esc(t.swatch[0] || "#fff")}">
                <i style="background:${esc(t.swatch[1] || "#fff")}"></i>
                <i style="background:${esc(t.swatch[2] || "#000")}"></i>
              </span>
              <span class="ts-chip-name">${esc(t.displayName)}${t.custom ? " ·" + L("自定义", "custom") : ""}</span>
            </button>`).join("")}
        </div>

        <div class="ts-row2">
          <div class="ts-field">
            <label class="ts-label"><span>${L("主题名称", "Theme name")}</span></label>
            <input type="text" class="ts-text" id="ts-name" value="${esc(state.name)}" placeholder="${L("我的主题", "My theme")}" />
          </div>
          <div class="ts-field">
            <label class="ts-label"><span>${L("明暗", "Mode")}</span></label>
            <div class="ts-seg">
              <button data-mode="light" class="${state.mode === "light" ? "active" : ""}">${L("浅色", "Light")}</button>
              <button data-mode="dark" class="${state.mode === "dark" ? "active" : ""}">${L("深色", "Dark")}</button>
            </div>
          </div>
        </div>
        <div class="ts-hint">${L("基于", "Based on")} <strong>${esc((reg.list().find((t) => t.id === state.baseId) || {}).displayName || state.baseId)}</strong>${state.editingId ? L("，正在编辑自定义主题", " · editing custom theme") : ""}</div>

        <details class="ts-group" open>
          <summary>${L("排版与形状", "Type & Shape")}</summary>
          ${FONT_FIELDS.map(fontField).join("")}
          <div class="ts-field">
            <label class="ts-label"><span>${L("基础字号", "Base font size")}</span><code id="ts-fsize-val">${fsize}px</code></label>
            <input type="range" id="ts-fsize" min="12" max="17" step="0.5" value="${fsize}" />
          </div>
          <div class="ts-field">
            <label class="ts-label"><span>${L("圆角", "Corner radius")}</span><code id="ts-radius-val">${radius}px</code></label>
            <input type="range" id="ts-radius" min="0" max="14" step="1" value="${radius}" />
            <div class="ts-radius-demo">${[0, 1, 2].map(() => "<span></span>").join("")}</div>
          </div>
        </details>

        ${GROUPS.map((g) => `
          <details class="ts-group" ${g.open ? "open" : ""}>
            <summary>${esc(L(g.title[0], g.title[1]))}</summary>
            <div class="ts-grid">${g.tokens.map(colorField).join("")}</div>
          </details>`).join("")}

        <details class="ts-group">
          <summary>${L("附加 CSS（高级）", "Extra CSS (advanced)")}</summary>
          <div class="ts-hint">${L("只在该主题激活时注入，可改任意结构样式，例如：", "Injected only while this theme is active, e.g.:")} <code>.md-h1 { font-size: 32px; }</code></div>
          <textarea id="ts-css" class="ts-code" spellcheck="false" placeholder="#view-blocks { padding: 40px; }">${esc(state.css)}</textarea>
        </details>

        <details class="ts-group">
          <summary>${L("导入 / 导出 JSON", "Import / Export JSON")}</summary>
          <textarea id="ts-json" class="ts-code" spellcheck="false" placeholder='{ "id": "my-theme", "extends": "claude", "variables": { "--accent-primary": "#0d9488" } }'></textarea>
          <div class="ts-actions-inline">
            <button class="btn btn-xs" data-act="export">${L("导出当前", "Export current")}</button>
            <button class="btn btn-xs" data-act="import">${L("导入并应用", "Import & apply")}</button>
          </div>
        </details>
        ${customs.length ? `<div class="ts-hint">${L("已保存的自定义主题：", "Saved custom themes: ")}${customs.length}</div>` : ""}
      </div>

      <div class="ts-footer">
        <div class="ts-footer-left">
          <button class="btn" data-act="reset">${L("还原", "Reset")}</button>
          ${state.editingId ? `<button class="btn ts-danger" data-act="delete">${L("删除", "Delete")}</button>` : ""}
        </div>
        <div class="ts-footer-right">
          ${state.editingId ? `<button class="btn" data-act="saveas">${L("另存为新主题", "Save as new")}</button>` : ""}
          <button class="btn btn-primary" data-act="save">${state.editingId ? L("保存修改", "Save") : L("保存为自定义主题", "Save as custom theme")}</button>
        </div>
      </div>
      <div class="ts-toast" id="ts-toast"></div>`;

    bind();
  }

  function toast(msg) {
    const el = panel.querySelector("#ts-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), 1800);
  }

  function bind() {
    panel.querySelectorAll(".ts-field[data-token]").forEach((field) => {
      const token = field.getAttribute("data-token");
      const text = field.querySelector(".ts-text");
      const swatch = field.querySelector(".ts-swatch");
      const preset = field.querySelector(".ts-font-preset");

      text.addEventListener("input", () => {
        state.values[token] = text.value.trim();
        if (swatch) {
          const hex = toHex(text.value.trim());
          swatch.disabled = !hex;
          if (hex) swatch.value = hex;
        }
        if (text.classList.contains("ts-font-text")) text.style.fontFamily = text.value;
        livePreview();
      });
      if (swatch) {
        swatch.addEventListener("input", () => {
          const v = withAlpha(swatch.value, state.values[token]);
          text.value = v;
          state.values[token] = v;
          livePreview();
        });
      }
      if (preset) {
        preset.addEventListener("change", () => {
          if (!preset.value) return;
          text.value = preset.value;
          text.style.fontFamily = preset.value;
          state.values[token] = preset.value;
          livePreview();
        });
      }
    });

    const fs = panel.querySelector("#ts-fsize");
    fs.addEventListener("input", () => {
      state.values["--font-size-base"] = fs.value + "px";
      panel.querySelector("#ts-fsize-val").textContent = fs.value + "px";
      livePreview();
    });

    const rd = panel.querySelector("#ts-radius");
    rd.addEventListener("input", () => {
      const r = +rd.value;
      state.values["--radius-xs"] = Math.max(0, Math.round(r * 0.66)) + "px";
      state.values["--radius-sm"] = r + "px";
      state.values["--radius-md"] = Math.round(r * 1.4) + "px";
      state.values["--radius-lg"] = Math.round(r * 1.9) + "px";
      panel.querySelector("#ts-radius-val").textContent = r + "px";
      livePreview();
    });

    panel.querySelector("#ts-name").addEventListener("input", (e) => (state.name = e.target.value));
    panel.querySelector("#ts-css").addEventListener("input", (e) => {
      state.css = e.target.value;
      livePreview();
    });

    panel.querySelectorAll(".ts-seg button").forEach((b) =>
      b.addEventListener("click", () => {
        state.mode = b.getAttribute("data-mode");
        panel.querySelectorAll(".ts-seg button").forEach((x) => x.classList.toggle("active", x === b));
        livePreview();
      })
    );

    panel.querySelectorAll("[data-pick]").forEach((b) =>
      b.addEventListener("click", () => {
        const id = b.getAttribute("data-pick");
        R().apply(id);
        loadFrom(id);
        render();
      })
    );

    panel.querySelectorAll("[data-act]").forEach((b) =>
      b.addEventListener("click", () => actions[b.getAttribute("data-act")]())
    );
  }

  function diffAgainstBase() {
    const base = R().resolve(state.baseId);
    const out = {};
    Object.entries(state.values).forEach(([k, v]) => {
      if (v && (!base || v !== base.variables[k])) out[k] = v;
    });
    return out;
  }

  function slug(name) {
    const s = (name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    return "custom-" + (s || Date.now().toString(36));
  }

  function save(asNew) {
    const reg = R();
    const name = state.name.trim() || L("我的主题", "My theme");
    let id = !asNew && state.editingId ? state.editingId : slug(name);
    while (!(!asNew && state.editingId) && reg.list().some((t) => t.id === id)) id += "-" + Math.floor(Math.random() * 90 + 10);
    try {
      reg.saveCustom(id, {
        name,
        mode: state.mode,
        extends: state.baseId,
        variables: diffAgainstBase(),
        css: state.css,
      });
      reg.apply(id);
      state.editingId = id;
      state.name = name;
      render();
      toast(L("已保存：", "Saved: ") + name);
    } catch (e) {
      toast(L("保存失败：", "Save failed: ") + e.message);
    }
  }

  const actions = {
    close: () => close(),
    save: () => save(false),
    saveas: () => save(true),
    reset: () => {
      const id = state.editingId || state.baseId;
      R().apply(id);
      loadFrom(id);
      render();
      toast(L("已还原", "Reset"));
    },
    delete: () => {
      if (!state.editingId) return;
      const base = state.baseId;
      R().remove(state.editingId);
      R().apply(base);
      loadFrom(base);
      render();
      toast(L("已删除", "Deleted"));
    },
    export: () => {
      const reg = R();
      const json = JSON.stringify(
        {
          id: state.editingId || slug(state.name || "export"),
          name: state.name || L("导出主题", "Exported theme"),
          mode: state.mode,
          extends: state.baseId,
          variables: Object.assign({}, (reg.resolve(state.baseId) || {}).variables, state.values),
          css: state.css,
        },
        null,
        2
      );
      const ta = panel.querySelector("#ts-json");
      ta.value = json;
      ta.select();
      try { navigator.clipboard && navigator.clipboard.writeText(json); } catch (e) { /* ignore */ }
      toast(L("已导出到文本框（并尝试复制）", "Exported (copied if allowed)"));
    },
    import: async () => {
      const ta = panel.querySelector("#ts-json");
      try {
        const info = R().inspectThemeImport ? R().inspectThemeImport(ta.value) : null;
        if (info && info.invalidFonts.length > 0) {
          toast(L("远程字体仅支持 https:// 地址：", "Only https:// font URLs are allowed: ") + info.invalidFonts[0]);
          return;
        }
        if (info && (info.hasCss || info.fonts.length > 0)) {
          const parts = [];
          if (info.hasCss) {
            const snippet = info.cssText.length > 260 ? `${info.cssText.slice(0, 260)}…` : info.cssText;
            parts.push(
              L(
                `包含自定义 CSS（共 ${info.cssText.length} 字符，可能修改或隐藏 @AI:LOCK 等界面标识）：\n${snippet}`,
                `Contains custom CSS (${info.cssText.length} chars; can restyle or hide @AI:LOCK badges):\n${snippet}`
              )
            );
          }
          if (info.fonts.length > 0) {
            parts.push(
              L(
                `将加载以下外部 HTTPS 字体样式：\n${info.fonts.join("\n")}`,
                `Will load external HTTPS font stylesheets:\n${info.fonts.join("\n")}`
              )
            );
          }
          const ok = window.VibeDialog
            ? await window.VibeDialog.confirm({
                title: L("确认导入包含自定义 CSS / 外部字体的主题？", "Confirm Theme with Custom CSS / External Fonts?"),
                message: parts.join("\n\n"),
                confirmText: L("确认导入", "Import Theme"),
                cancelText: L("取消", "Cancel"),
                tone: "danger",
              })
            : true;
          if (!ok) {
            toast(L("已取消导入主题", "Theme import cancelled"));
            return;
          }
        }
        const th = R().importTheme(ta.value);
        R().apply(th.id);
        loadFrom(th.id);
        render();
        toast(L("已导入：", "Imported: ") + th.name);
      } catch (e) {
        toast("JSON: " + e.message);
      }
    },
  };

  function ensureDom() {
    const hostRoot = document.getElementById("theme-studio-panel-root");
    if (hostRoot) {
      panel = hostRoot;
      backdrop = null;
      return;
    }
    if (panel) return;
    backdrop = document.createElement("div");
    backdrop.className = "ts-backdrop";
    backdrop.addEventListener("click", () => close());
    panel = document.createElement("aside");
    panel.className = "theme-studio";
    panel.setAttribute("role", "dialog");
    document.body.appendChild(backdrop);
    document.body.appendChild(panel);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && panel.classList.contains("open")) close();
    });
  }

  function mountInline() {
    ensureDom();
    loadFrom(R().getCurrentId() || R().getSavedId());
    render();
  }

  function unmountInline() {
    if (R() && R().clearPreview) {
      R().clearPreview();
    }
  }

  function open() {
    if (isEmbeddedMode() && window.VibeLayout) {
      window.VibeLayout.openRightPanel("theme");
      return;
    }
    ensureDom();
    loadFrom(R().getCurrentId() || R().getSavedId());
    render();
    requestAnimationFrame(() => {
      panel.classList.add("open");
      if (backdrop) backdrop.classList.add("open");
    });
  }

  function close() {
    if (isEmbeddedMode() && window.VibeLayout) {
      window.VibeLayout.closeRightPanel();
      return;
    }
    if (!panel) return;
    R().clearPreview(); // 未保存的预览会被丢弃
    panel.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
  }

  window.addEventListener("vibedoc:lang-changed", () => {
    if (isEmbeddedMode() && window.VibeLayout) {
      const s = window.VibeLayout.getState();
      if (s.rightOpen && s.rightTab === "theme") render();
      return;
    }
    if (panel && panel.classList.contains("open")) render();
  });

  window.addEventListener("vibedoc:theme-changed", () => {
    if (isEmbeddedMode() && window.VibeLayout) {
      const s = window.VibeLayout.getState();
      if (s.rightOpen && s.rightTab === "theme" && state) {
        const cur = R().getCurrentId();
        if (cur && cur !== state.editingId && cur !== state.baseId) {
          loadFrom(cur);
          render();
        }
      }
    }
  });

  window.VibeThemeStudio = { open, close, mountInline, unmountInline };
})();
