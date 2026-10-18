/**
 * VibeDoc 主题注册与扩展接口 (Theme Registry API)
 * 设计目标：极简基础样式，所有视觉参数均通过 CSS 变量暴露，
 * 第三方开发者只需调用 VibeThemeRegistry.register(id, config) 或导入 JSON 即可安装新主题。
 */

window.VibeThemeRegistry = (function () {
  const themes = new Map();
  let currentThemeId = "macos-native";

  // 注册主题（支持运行时动态注入）
  function register(id, themeConfig) {
    if (!id || !themeConfig || !themeConfig.variables) {
      throw new Error("Invalid theme config: must provide id and variables");
    }
    themes.set(id, {
      id,
      name: themeConfig.name || id,
      description: themeConfig.description || "",
      variables: themeConfig.variables,
    });
  }

  // 应用指定主题到根文档 CSS 变量
  function apply(id) {
    const theme = themes.get(id);
    if (!theme) return false;
    const root = document.documentElement;
    Object.entries(theme.variables).forEach(([key, val]) => {
      const cssVar = key.startsWith("--") ? key : `--${key}`;
      root.style.setProperty(cssVar, val);
    });
    currentThemeId = id;
    localStorage.setItem("vibedoc_theme", id);
    window.dispatchEvent(new CustomEvent("vibedoc:theme-changed", { detail: theme }));
    return true;
  }

  function list() {
    return Array.from(themes.values());
  }

  function getCurrent() {
    return themes.get(currentThemeId);
  }

  // 1. MacBook 原生清透主题（贴合 macOS Finder/备忘录习惯，背景克制不抢戏，文字清晰干净）
  register("macos-native", {
    name: "MacBook 原生清透 (macOS Native)",
    description: "贴合 macOS 系统级浅灰磨砂质感，界面退居次席，突出文档与代码本身",
    variables: {
      "--bg-app": "#f5f5f7",
      "--bg-surface": "#ffffff",
      "--bg-muted": "#ebebf0",
      "--bg-code": "#f5f5f7",
      "--text-main": "#1d1d1f",
      "--text-secondary": "#515154",
      "--text-muted": "#86868b",
      "--border-color": "#d2d2d7",
      "--accent-primary": "#0071e3",
      // 柔和但清晰的 macOS 语义胶囊色（保留喜欢的色相，降低底色打扰感）
      "--lock-bg": "#fff7f8",
      "--lock-border": "#e11d48",
      "--lock-badge": "#be123c",
      "--edit-bg": "#f4f9ff",
      "--edit-border": "#0071e3",
      "--edit-badge": "#0066cc",
      "--skip-bg": "#f5f5f7",
      "--skip-border": "#a1a1a6",
      "--skip-badge": "#6e6e73",
      "--constraint-bg": "#faf6ff",
      "--constraint-border": "#8944ab",
      "--constraint-badge": "#7a389b",
      "--context-bg": "#f3fbf6",
      "--context-border": "#248a3d",
      "--context-badge": "#1e7e34",
    },
  });

  // 2. 极简纸白主题
  register("paper-light", {
    name: "极简纸白 (Paper Light)",
    description: "基础纯白阅读主题",
    variables: {
      "--bg-app": "#f7f7f5",
      "--bg-surface": "#ffffff",
      "--bg-muted": "#f0f0ec",
      "--bg-code": "#f4f5f7",
      "--text-main": "#1f2328",
      "--text-secondary": "#57606a",
      "--text-muted": "#8c959f",
      "--border-color": "#e1e4e8",
      "--accent-primary": "#2563eb",
      "--lock-bg": "#fff8f6",
      "--lock-border": "#e11d48",
      "--lock-badge": "#be123c",
      "--edit-bg": "#f0f7ff",
      "--edit-border": "#2563eb",
      "--edit-badge": "#1d4ed8",
      "--skip-bg": "#f6f8fa",
      "--skip-border": "#9ca3af",
      "--skip-badge": "#6b7280",
      "--constraint-bg": "#faf5ff",
      "--constraint-border": "#9333ea",
      "--constraint-badge": "#7e22ce",
      "--context-bg": "#f0fdf4",
      "--context-border": "#16a34a",
      "--context-badge": "#15803d",
    },
  });

  // 3. 终端暗色主题
  register("slate-dark", {
    name: "Mac 暗夜深空 (Space Gray Dark)",
    description: "贴合 macOS Dark Mode 深空灰配色",
    variables: {
      "--bg-app": "#1c1c1e",
      "--bg-surface": "#2c2c2e",
      "--bg-muted": "#3a3a3c",
      "--bg-code": "#161618",
      "--text-main": "#f5f5f7",
      "--text-secondary": "#a1a1a6",
      "--text-muted": "#6e6e73",
      "--border-color": "#38383a",
      "--accent-primary": "#0a84ff",
      "--lock-bg": "rgba(225, 29, 72, 0.12)",
      "--lock-border": "#f43f5e",
      "--lock-badge": "#e11d48",
      "--edit-bg": "rgba(10, 132, 255, 0.12)",
      "--edit-border": "#0a84ff",
      "--edit-badge": "#0071e3",
      "--skip-bg": "rgba(142, 142, 147, 0.08)",
      "--skip-border": "#636366",
      "--skip-badge": "#636366",
      "--constraint-bg": "rgba(191, 90, 242, 0.12)",
      "--constraint-border": "#bf5af2",
      "--constraint-badge": "#9333ea",
      "--context-bg": "rgba(48, 209, 88, 0.12)",
      "--context-border": "#30d158",
      "--context-badge": "#16a34a",
    },
  });

  // 4. 羊皮纸暖色主题
  register("warm-sepia", {
    name: "羊皮纸暖色 (Warm TXT)",
    description: "类纯文本文档阅读器风格",
    variables: {
      "--bg-app": "#f4ecd8",
      "--bg-surface": "#fbf6e9",
      "--bg-muted": "#ece2c8",
      "--bg-code": "#f0e6cc",
      "--text-main": "#2c241b",
      "--text-secondary": "#5c4f3d",
      "--text-muted": "#8a7963",
      "--border-color": "#dcd0b4",
      "--accent-primary": "#b45309",
      "--lock-bg": "#faeee9",
      "--lock-border": "#c2410c",
      "--lock-badge": "#9a3412",
      "--edit-bg": "#eef4f8",
      "--edit-border": "#0369a1",
      "--edit-badge": "#075985",
      "--skip-bg": "#f2ead7",
      "--skip-border": "#a1947c",
      "--skip-badge": "#786c58",
      "--constraint-bg": "#f5ecf8",
      "--constraint-border": "#7e22ce",
      "--constraint-badge": "#6b21a8",
      "--context-bg": "#ecf5ec",
      "--context-border": "#15803d",
      "--context-badge": "#166534",
    },
  });

  return {
    register,
    apply,
    list,
    getCurrent,
  };
})();
