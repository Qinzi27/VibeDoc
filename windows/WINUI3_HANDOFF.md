# VibeDoc Windows WinUI 3 桌面壳交接实施手册 (Handoff Spec)

本文档用于在 **Windows 开发机** 上无缝接手并实现 VibeDoc 的 **WinUI 3 原生桌面壳**（与已完成并验证的 macOS SwiftUI 壳 `macos/VibeDocSwiftUI/` 保持 1:1 功能与体验对齐）。

> **前端与后端已就绪**：前端已升级为跨平台统一的 `window.VibeNativeShellBridge`（[ui/desktop-ux.js](../ui/desktop-ux.js)）与零双顶栏样式（[ui/layout.css](../ui/layout.css) 中的 `html[data-vibe-shell="winui3"]`）。在 Windows 上开发 WinUI 3 壳时，**无需再修改任何前端或 Python 后端代码**。

---

## 1. 架构原则与不可违背约束

1. **与 macOS SwiftUI 壳对等（方案 A）**：WinUI 3 负责原生窗口、Mica 材质、自定义标题栏/一体化工具栏、顶部原生菜单（File / Edit / View / Window / Help）、独立原生 WinUI 3 设置窗口（`Ctrl+,`）、原生人工确认通道（`--confirm-secret-stdin` + `ContentDialog`）以及本地 Python 后端生命周期托管；主画布通过内置 `WebView2` 100% 复用现有全部 **6 大视图**（架构渲染 / 流程图 / 纯文本源码 / 变更审查 / 协作 Lab / 项目架构）与后端 API。
2. **保留现有 WinForms 壳作为兼容回退**：保留 `windows/VibeDocLauncher/`（`.NET Framework 4.8`），通过 `packaging/build_windows.ps1 -Shell winui3|winforms` 切换（默认 `winui3`，需要兼容极简包体或老 Windows 10 环境时可回退 `winforms`）。
3. **Unpackaged + Self-Contained 发布模式**：适配现有 **Inno Setup `.exe` 安装版 + 便携 `.zip`** 发行形态，禁止强制要求用户手动安装 MSIX、Windows App Runtime 或 .NET 8 Runtime。
4. **保持现有测试与版本一致性**：`tests/test_cross_platform.py` 会校验 `VERSION` 与 `.csproj` `<Version>` 一致；如需调整测试，须保持两份 `.csproj` 版本同步。

---

## 2. Windows 构建机前置环境

- **操作系统**：Windows 11（推荐，可实机验证 Mica 材质）或 Windows 10 1809+ (x64)
- **SDK**：
  - [.NET 8 SDK (x64)](https://dotnet.microsoft.com/download/dotnet/8.0)
  - Visual Studio 2022（勾选 **Windows 应用开发 / Windows App SDK C# 模板**，或安装 Windows 10/11 SDK `10.0.19041.0`+）
- **安装包工具（可选）**：[Inno Setup 6](https://jrsoftware.org/isinfo.php)（GitHub Actions `windows-latest` 已自带）

---

## 3. 目录结构与 macOS SwiftUI 1:1 模块映射

新建 `windows/VibeDocWinUI3/`，与已验证的 `macos/VibeDocSwiftUI/` 对照实现，并直接复用 `windows/VibeDocLauncher/` 中已有的 `JobObject.cs` 与 `FolderPicker.cs`：

| macOS SwiftUI 参考实现 | Windows WinUI 3 目标文件 | 职责说明 |
|---|---|---|
| `macos/VibeDocSwiftUI/AppState.swift` | `windows/VibeDocWinUI3/AppState.cs` | `INotifyPropertyChanged` 状态中心（当前文件、脏状态、6 视图模式含 `project`、主题列表、语言、更新状态、`/api/update/*` 异步请求与轮询） |
| `macos/VibeDocSwiftUI/BackendManager.swift` | `windows/VibeDocWinUI3/BackendManager.cs` | 空闲环回端口探测（优先 8765）、定位内置 `python\python.exe` 或系统 Python、生成 256-bit 随机确认密钥经 `--confirm-secret-stdin` stdin 管道下发、挂入 `ChildProcessJob`（`JobObject.cs`）防孤儿进程、轮询 `/api/health`、开发模式热监听重载 |
| `macos/VibeDocSwiftUI/VibeDocApp.swift` | `windows/VibeDocWinUI3/App.xaml(.cs)` + `MainWindow.xaml(.cs)` | 应用入口、Mica 背景（Win10 自动降级）、自定义标题栏 + 一体化工具栏、原生 MenuBar（File/Edit/View/Window/Help）、`WebView2` 容器与键盘快捷键 |
| `macos/VibeDocSwiftUI/SettingsView.swift` | `windows/VibeDocWinUI3/SettingsWindow.xaml(.cs)` | 独立 WinUI 3 设置窗口（`NavigationView` 5 页：通用 / 外观与主题 / 编辑与布局 / 软件更新 / 快捷键与关于） |
| `windows/VibeDocLauncher/JobObject.cs` | Link 复用 | Win32 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`，窗口退出或崩溃时内核级回收 Python |
| `windows/VibeDocLauncher/FolderPicker.cs` | Link 复用（或 `Windows.Storage.Pickers.FolderPicker` + `InitializeWithWindow`） | 原生资源管理器文件夹选择对话框 |

---

## 4. `windows/VibeDocWinUI3/VibeDocWinUI3.csproj` 参考模板

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType>
    <TargetFramework>net8.0-windows10.0.19041.0</TargetFramework>
    <TargetPlatformMinVersion>10.0.17763.0</TargetPlatformMinVersion>
    <RootNamespace>VibeDocWinUI3</RootNamespace>
    <AssemblyName>VibeDoc</AssemblyName>
    <ApplicationIcon>..\AppIcon.ico</ApplicationIcon>
    <ApplicationManifest>app.manifest</ApplicationManifest>
    <Platforms>x64</Platforms>
    <RuntimeIdentifiers>win-x64</RuntimeIdentifiers>
    <UseWinUI>true</UseWinUI>

    <!-- 关键：Unpackaged + Self-Contained，兼容现有 Inno Setup 与便携 ZIP -->
    <WindowsPackageType>None</WindowsPackageType>
    <WindowsAppSDKSelfContained>true</WindowsAppSDKSelfContained>
    <SelfContained>true</SelfContained>
    <EnableMsixTooling>false</EnableMsixTooling>

    <Version>0.9.0-preview.20</Version>
    <AssemblyVersion>0.9.0.0</AssemblyVersion>
    <FileVersion>0.9.0.0</FileVersion>
    <Product>VibeDoc</Product>
    <Company>Zhenyu He (@Qinzi27)</Company>
    <Description>VibeDoc Native Windows Desktop App (WinUI 3 + WebView2)</Description>
    <Copyright>Copyright © 2026 Zhenyu He. Licensed under GPL-3.0-only.</Copyright>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>

  <ItemGroup>
    <PackageReference Include="Microsoft.WindowsAppSDK" Version="1.6.241114003" />
    <PackageReference Include="Microsoft.Windows.SDK.BuildTools" Version="10.0.26100.1742" />
    <PackageReference Include="Microsoft.Web.WebView2" Version="1.0.2903.40" />
  </ItemGroup>

  <ItemGroup>
    <!-- 直接复用现有 JobObject 与 FolderPicker -->
    <Compile Include="..\VibeDocLauncher\JobObject.cs" Link="Interop\JobObject.cs" />
    <Compile Include="..\VibeDocLauncher\FolderPicker.cs" Link="Interop\FolderPicker.cs" />
  </ItemGroup>
</Project>
```

> **提示**：在 Windows 上可通过 `dotnet restore` / NuGet 检查最新稳定版 `Microsoft.WindowsAppSDK`（1.6.x 或 1.7.x），确保 `app.manifest` 声明 `PerMonitorV2` DPI 感知与 Windows 10/11 Compatibility GUID（可直接参考 `windows/VibeDocLauncher/app.manifest`）。

---

## 5. Web ↔ WinUI 3 双向桥接契约（前端已完整实现）

前端 `ui/desktop-ux.js` 中的 `window.VibeNativeShellBridge` 已内置 WinUI 3 `WebView2` 通道，按以下 4 步对接即可生效：

### 5.1 首屏前注入脚本（零双顶栏，消除闪烁）

在 `WebView.EnsureCoreWebView2Async()` 完成后、**首次 `Navigate` 之前**，调用 `CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync`：

```csharp
const string bootScript = """
window.__VIBEDOC_NATIVE_APP__ = true;
window.__VIBEDOC_WINUI3_SHELL__ = true;
window.__VIBEDOC_NATIVE_SHELL__ = 'winui3';
window.__VIBEDOC_NATIVE_CONFIRM__ = true;
(function markWinUI3Shell() {
  if (document.documentElement) {
    document.documentElement.setAttribute('data-vibe-shell', 'winui3');
  } else {
    document.addEventListener('DOMContentLoaded', function () {
      if (document.documentElement) {
        document.documentElement.setAttribute('data-vibe-shell', 'winui3');
      }
    }, { once: true });
  }
})();
""";
await webView.CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync(bootScript);
```

注入后，`ui/layout.css` 会自动隐藏 Web `#app-menubar` 与 `.topbar`，并把流程图/蓝图画布高度自动适配为全窗口。

### 5.2 Web → WinUI 3 消息（监听 `CoreWebView2.WebMessageReceived`）

使用 `e.WebMessageAsJson` 解析 JSON：

1. **状态同步快照**（每次切文件、脏状态变化、切视图、切主题、语言变更、待定角标变化、更新状态变更时自动防抖推送）：
```json
{
  "type": "state",
  "shell": "winui3",
  "payload": {
    "currentFile": "examples/agent_workflow.md",
    "isDirty": false,
    "activeMode": "blocks",
    "leftOpen": true,
    "leftView": "files",
    "rightOpen": false,
    "rightTab": "backlog",
    "rightFloating": false,
    "backlogCount": 3,
    "colorMode": "light",
    "themeId": "vibedoc-light",
    "themes": [
      { "id": "vibedoc-light", "name": "VibeDoc 晴空浅色", "mode": "light", "custom": false }
    ],
    "lang": "zh",
    "blockEditMode": "inline",
    "hoverTooltipEnabled": false,
    "workspaceName": "agitated-tesla",
    "workspacePath": "C:\\Users\\...\\agitated-tesla",
    "fileCount": 42,
    "protocolInitialized": false,
    "updateStatus": { "...": "同 /api/update/status 返回体" }
  }
}
```
WinUI 3 收到 `colorMode` 变化时，同步设置主窗口与设置窗口的 `RootGrid.RequestedTheme = colorMode == "dark" ? ElementTheme.Dark : ElementTheme.Light`，并同步更新系统标题栏按钮颜色（`AppWindow.TitleBar.ButtonForegroundColor` 等）。

2. **唤起原生设置窗口**（用户按 `Ctrl+,`、点击底部状态栏版本号或偏好气泡「打开完整设置…」时触发）：
```json
{
  "type": "openSettings",
  "shell": "winui3",
  "tab": "general"
}
```
`tab` 取值：`"general"` | `"appearance"` | `"editor"` | `"updates"` | `"shortcuts"`。

### 5.3 WinUI 3 → Web 指令（推荐 `CoreWebView2.PostWebMessageAsJson`）

前端已监听 `window.chrome.webview.addEventListener("message", ...)`，直接调用 `CoreWebView2.PostWebMessageAsJson(json)` 即可驱动整个工作区（无需拼接 JS 字符串）：

| `type` | 参数示例 | 效果 |
|---|---|---|
| `execAction` | `{"type":"execAction","actionId":"file:import-protocol"}` | 触发任意 `VibeMenuBar` 菜单动作（如 `file:new`、`file:open-folder`、`file:paste-path`、`file:import-protocol`、`file:save`、`file:reload-doc`、`file:reset-workspace`、`edit:find-files`、`view:toggle-focus` 等） |
| `setMode` | `{"type":"setMode","mode":"project"}` | 切换 6 大工作区视图（`blocks` / `flowchart` / `raw` / `review` / `lab` / `project`） |
| `toggleLeft` | `{"type":"toggleLeft"}` | 展开/收起左侧目录栏 |
| `setLeftView` | `{"type":"setLeftView","view":"both"}` | 切换左侧栏视图（`files` / `outline` / `both`） |
| `toggleRight` | `{"type":"toggleRight","tab":"guide"}` | 展开/收起右侧检查器（`tab` 可选：`backlog` / `guide` / `theme`） |
| `setRightFloating` | `{"type":"setRightFloating","floating":true}` | 切换右侧检查器停靠/悬浮 |
| `resetLayout` | `{"type":"resetLayout"}` | 恢复默认分栏布局 |
| `toggleColorMode` | `{"type":"toggleColorMode"}` | 浅色/深色一键切换 |
| `applyTheme` | `{"type":"applyTheme","themeId":"vibedoc-dark"}` | 应用指定主题（含自定义主题） |
| `setLang` | `{"type":"setLang","lang":"en"}` | 切换界面语言（`zh` / `en`） |
| `setBlockEditMode` | `{"type":"setBlockEditMode","mode":"inline"}` | 切换区块编辑方式（`inline` / `modal`） |
| `setHoverTooltip` | `{"type":"setHoverTooltip","enabled":true}` | 开关函数/命令悬浮释义 |
| `toggleCommandPalette` | `{"type":"toggleCommandPalette"}` | 打开/关闭 `Ctrl+K` 命令面板 |
| `refreshUpdater` | `{"type":"refreshUpdater"}` | 原生设置窗操作完 `/api/update/*` 后同步刷新底部状态栏 |
| `requestState` | `{"type":"requestState"}` | 主动拉取一次最新 `state` 快照 |
| `confirmResult` | `{"type":"confirmResult","requestId":"c_1","ok":true,"status":200,"cancelled":false,"data":{...}}` | 回传原生人工确认弹窗与代发请求结果（详见 5.5 节） |

### 5.5 桌面原生人工确认通道（与 macOS SwiftUI 1:1 对齐，安全待办第 4 条方案 3）

后端 `app.py` 与前端 `ui/desktop-ux.js` / `ui/review.js` / `ui/lab.js` 已完整实现防本机进程伪造审批通道，WinUI 3 侧按以下 4 步对接：

1. **启动后端注入一次性密钥**：
   - 使用 `RandomNumberGenerator.GetBytes(32)` 生成 64 位小写 hex 随机密钥 `confirmSecret`，仅存放在 `BackendManager` 私有字段中（禁止写入命令行参数、环境变量、磁盘或任何 WebView 脚本）。
   - 启动 `python.exe` 时附加 `--confirm-secret-stdin` 并开启 `RedirectStandardInput = true`；进程启动后立刻写入 `$"CONFIRM_SECRET={confirmSecret}\n"` 并关闭 `StandardInput`。
2. **监听 Web → Shell `confirmAction` 消息**：
   ```json
   {
     "type": "confirmAction",
     "shell": "winui3",
     "requestId": "c_1_1734800000000",
     "route": "/api/review/proposals/apply",
     "title": "确认写入磁盘文件",
     "detail": "...",
     "confirmLabel": "确认并写入",
     "payload": { "proposal_id": "...", "revision": 1, "idempotency_key": "..." }
   }
   ```
3. **白名单校验 + 原生 `ContentDialog` 弹窗**：
   - 仅放行 6 个固定路由：`/api/review/proposals/decision`、`/api/review/proposals/apply`、`/api/review/authorizations`、`/api/review/authorizations/revoke`、`/api/lab/apply`、`/api/workspace/git/action`；其他路由直接返回 `status: 403`。
   - 弹窗内容直接依据 `route` 与 `payload` 字段生成（避免被网页篡改文案），用户取消时通过 `PostWebMessageAsJson` 返回 `{"type":"confirmResult","requestId":...,"ok":false,"status":0,"cancelled":true,"data":{"ok":false,"error_code":"cancelled","error":"Cancelled"}}`。
4. **原生 `HttpClient` 携密钥直连后端**：
   - 用户确认后由 `BackendManager` 使用 `HttpClient` 向 `http://127.0.0.1:{port}{route}` 发送 `POST`（带 `Content-Type: application/json` 与请求头 `X-VibeDoc-Confirm-Secret: {confirmSecret}`），并将状态码与响应 JSON 通过 `confirmResult` 回传网页。审查操作验签通过后将操作者记录为 `human_ui`，Git 操作单独复核工作区和快照后执行；无密钥的本机 curl/AI 进程将被 `403 human_confirmation_required` 拦截。

### 5.4 原生文件夹选择器与外链安全隔离（必须保留）

1. **文件夹选择**：参照现有 `windows/VibeDocLauncher/MainForm.cs`，拦截 `CoreWebView2.ScriptDialogOpening`，当 `e.Kind == CoreWebView2ScriptDialogKind.Prompt && e.Message == "__VIBEDOC_PICK_FOLDER__"` 时弹出原生 Explorer 文件夹选择器并把选中路径回填到 `e.ResultText`（取消则填 `"__CANCELLED__"`）。
2. **外链隔离**：拦截 `NavigationStarting` 与 `NewWindowRequested`，非 `127.0.0.1` / `localhost` 的 `http://` / `https://` / `mailto:` 链接交给系统默认浏览器打开，拒绝其他危险 Scheme（如 `file://`、`cmd:`）。
3. **本地 API 请求守卫兼容（重要！）**：`app.py` 已启用 `_reject_untrusted_request` 守卫：
   - 所有 WinUI 3 `HttpClient` 对 `/api/update/*` 的 `POST` 请求**必须**带 `Content-Type: application/json`（且 `Host` 为 `127.0.0.1:<port>`，默认 `HttpClient` 访问 `http://127.0.0.1:<port>` 自动满足）。
   - WebView2 导航重载时请像 macOS 端一样清理 WebKit/WebView2 磁盘缓存（`CallDevToolsProtocolMethodAsync("Network.clearBrowserCache", "{}")` 或带时间戳 query `/?t=...`），保留 `localStorage`。

---

## 6. WinUI 3 原生界面布局对照（与 macOS SwiftUI 对齐）

### 主窗口 (`MainWindow.xaml`)
- **背景材质**：Windows 11 使用 `MicaBackdrop`（`SystemBackdrop = new MicaBackdrop()`）；若运行在 Windows 10 不支持 Mica 时自动回退 `DesktopAcrylicBackdrop` 或主题纯色背景。
- **自定义标题栏区域（高度 44px，`ExtendsContentIntoTitleBar = true`）**：
  - **左侧**：应用小图标 + 紧凑菜单按钮或 `MenuBar`（`文件 / 编辑 / 视图 / 窗口 / 帮助`）+ 左侧目录栏开关图标按钮（`Ctrl+B`）+ 当前文件名（含未保存圆点 `•`）与目录副标题。
  - **居中**：**6 视图分段切换器**（`架构渲染` / `流程图` / `纯文本源码` / `变更审查` / `协作 Lab` / `项目架构`，快捷键 `Ctrl+1`–`Ctrl+6`；窄窗自动紧凑或折叠为下拉菜单，对齐 `VibeDocApp.swift` 的 `ViewThatFits`）。
  - **右侧**（留出右上角最小化/最大化/关闭系统按钮的 `RightInset`）：
    - 动态软件更新胶囊（有新版本 / 下载中 / 就绪时显示，点击直达原生设置 → 软件更新）
    - `Ctrl+K` 命令面板搜索按钮
    - 检查器工具下拉菜单（待定事项含角标 / 使用指南 / 主题工作室）
    - 浅色 / 深色切换按钮
    - 设置齿轮按钮（`Ctrl+,`）
    - 右侧检查器开关按钮（`Ctrl+\`）
  - **关键细节**：通过 `AppWindow.TitleBar.SetDragRectangles(...)` 将空白区域设为可拖拽区，确保按钮与分段控件可点击、空白处可拖拽窗口与双击最大化。
- **启动过渡页 & 错误恢复页**：对齐 `VibeDocApp.swift`（显示应用图标 + `ProgressRing` + 「正在启动本地工作区 · Designed for Human & AI」；后端启动失败时展示可复制的 `stderr` 日志与「重试启动 / 退出」按钮）。

### 独立设置窗口 (`SettingsWindow.xaml`)
- 窗口尺寸约 `640 × 520`（单例复用，重复打开时激活置顶），顶部 `NavigationView`（或左侧紧凑导航栏）5 个分区：
  1. **通用**：界面语言（中文 / English）、工作区路径展示、一键恢复默认示例项目、快捷触发「一键导入 `@AI:*` 协作规范…」。
  2. **外观与主题**：浅色/深色快捷切换、内置与自定义主题 `ComboBox` 选择器、打开主题工作室按钮。
  3. **编辑与布局**：区块编辑方式（行内 / 弹窗）、函数/命令悬浮释义 `ToggleSwitch`、左侧栏视图（文件 / 大纲 / 双区）、右侧检查器悬浮 `ToggleSwitch`、重置默认布局按钮。
  4. **软件更新**：直接对接 `GET /api/update/status` 与 `POST /api/update/{settings,check,download,cancel,open}`，提供原生 `ToggleSwitch`（启动时自动检查、发现新版本自动下载、接收预发布版本）、`ProgressBar` 下载进度条、SHA-256 校验徽章、以及「立即检查 / 打开安装包 / 在资源管理器中显示 / 查看 Releases」按钮；操作后向 WebView2 发送 `{"type":"refreshUpdater"}`。
  5. **快捷键与关于**：Windows 风格快捷键一览（`Ctrl+K` / `Ctrl+,` / `Ctrl+B` / `Ctrl+\` / `Ctrl+1..6` / `Ctrl+S` / `Ctrl+N` / `Ctrl+O`）+ 版本号与 GPL-3.0 许可信息。

---

## 7. 打包脚本与 CI 改造清单

1. **`packaging/build_windows.ps1`**：
   - 新增参数 `[ValidateSet("winui3", "winforms")][string]$Shell = "winui3"`。
   - 当 `$Shell -eq "winui3"` 时：
     - 使用 `dotnet publish windows\VibeDocWinUI3\VibeDocWinUI3.csproj -c Release -r win-x64 -p:Platform=x64 -p:Version=$Version ... -o $LauncherOut`。
     - 将 `$LauncherOut` 中的全部发布运行时文件（`VibeDoc.exe`、WinUI 3 / Windows App SDK DLL、`.pri`、WebView2Loader 等）复制到 `$StageDir`（与现有的 `python\` 和 `app\` 同级）。
   - 当 `$Shell -eq "winforms"` 时保持现有 `net48` 构建逻辑不变。
2. **`windows/installer.iss`**：
   - 已有 `Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs`，天然兼容 WinUI 3 自包含多文件发布目录，只需确认 `MinVersion=10.0.17763`（Win10 1809+）。
3. **`.github/workflows/build-release.yml`**：
   - `windows-latest` 已安装 .NET 8 与 Windows SDK，只需确认 `build_windows.ps1` 在 CI 上无须额外手装工作负载即可通过（必要时在 CI 增加 `dotnet build` 预检）。
4. **`tests/test_cross_platform.py`**：
   - 若 `VibeDocWinUI3.csproj` 新增到仓库，将其版本一致性检查与文件存在性检查加入 `test_version_consistency_across_manifests` 和 `test_windows_ico_asset_and_packaging_files_exist`。

---

## 8. Windows 端验收检查清单

- [ ] `dotnet publish windows\VibeDocWinUI3\VibeDocWinUI3.csproj -c Release -r win-x64 -p:Platform=x64` 0 错误编译通过
- [ ] 双击运行 `VibeDoc.exe`：**无双顶栏**（Web `#app-menubar` 与 `.topbar` 已自动隐藏），Win11 显示 Mica 材质，空白标题栏可拖拽/双击最大化
- [ ] 6 视图分段切换（`Ctrl+1..6`，含 Project Map）、切文件标题/未保存圆点同步、浅色/深色主题切换原生窗口边框瞬时跟随
- [ ] 原生人工确认通道生效：变更审查里点「批准」/「应用」弹出 WinUI 3 原生 `ContentDialog` 并记为 `human_ui`，同时本机 `curl` 直接调用 `/api/review/proposals/decision` 返回 `403 human_confirmation_required`
- [ ] `Ctrl+,` / 设置齿轮 / 状态栏版本号打开独立原生 WinUI 3 设置窗口，切换「自动下载更新」开关后底部状态栏同步更新
- [ ] 点击「打开文件夹」正常弹出原生 Explorer 选择框，点击 `文件 → 一键导入 @AI 协作规范…` 正常弹出导入弹窗
- [ ] 关闭 `VibeDoc.exe`（含任务管理器强杀）后，`python.exe` 子进程被 `JobObject` 立即清理无残留
- [ ] 100% / 125% / 150% / 200% DPI 缩放下文字与图标清晰无裁切
- [ ] `.\packaging\build_windows.ps1` 成功产出 `VibeDoc-<ver>-Windows-x64-portable.zip` 与 `VibeDoc-<ver>-Windows-x64-setup.exe` 且冒烟测试通过
- [ ] `python -m unittest discover -s tests -v` 全部通过

---

## 9. 切到 Windows 后可直接粘贴给 AI 的开工提示词

> 把下面这段话直接发给你在 Windows 上的开发助手即可立即开工：
>
> ```text
> 请阅读仓库中的 `windows/WINUI3_HANDOFF.md` 以及 macOS 参考实现 `macos/VibeDocSwiftUI/`（5 个文件）和现有 `windows/VibeDocLauncher/`，在 `windows/VibeDocWinUI3/` 下实现 VibeDoc 的 WinUI 3 原生桌面壳（Unpackaged + Self-Contained，.NET 8，x64），并升级 `packaging/build_windows.ps1` 支持 `-Shell winui3|winforms`（默认 winui3，保留现有 winforms 回退）。
>
> 前端双端桥接 `window.VibeNativeShellBridge` 和 `html[data-vibe-shell="winui3"]` 零双顶栏样式已在 `ui/desktop-ux.js` 和 `ui/layout.css` 中就绪，无需改动前端与核心后端逻辑。完成后请在本机编译、跑通 `packaging/build_windows.ps1` 打包冒烟测试以及 `python -m unittest discover -s tests -v`，并按 `windows/WINUI3_HANDOFF.md` 第 8 节清单逐项验证汇报。
> ```
