using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Graphics;

namespace VibeDocWinUI3;

public sealed partial class SettingsWindow : Window
{
    private readonly AppState state;
    private readonly BackendManager backend;
    private readonly Action<object> send;
    private readonly CancellationTokenSource lifetime = new();
    private readonly DispatcherTimer poll = new() { Interval = TimeSpan.FromSeconds(1) };
    private readonly List<Action> bindings = new();
    private string tab = "", language = "";
    private bool syncing, busy;
    private string error = "";

    private static readonly (string id, string zh, string en)[] Tabs =
    [
        ("general", "通用", "General"), ("appearance", "外观与主题", "Appearance"),
        ("editor", "编辑与布局", "Editor"), ("updates", "软件更新", "Updates"),
        ("shortcuts", "快捷键与关于", "About")
    ];

    internal SettingsWindow(AppState state, BackendManager backend, Action<object> send)
    {
        this.state = state;
        this.backend = backend;
        this.send = send;
        InitializeComponent();
        AppWindow.Resize(new SizeInt32(680, 560));
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "AppIcon.ico"));
        foreach (var entry in Tabs) Nav.MenuItems.Add(new NavigationViewItem { Tag = entry.id });
        poll.Tick += async (_, _) =>
        {
            if (!busy) await Request("status");
        };
        state.PropertyChanged += StateChanged;
        Closed += (_, _) =>
        {
            poll.Stop();
            lifetime.Cancel();
            state.PropertyChanged -= StateChanged;
        };
        Refresh();
    }

    internal void SelectTab(string id)
    {
        Nav.SelectedItem = Nav.MenuItems.OfType<NavigationViewItem>().FirstOrDefault(x => Equals(x.Tag, id)) ?? Nav.MenuItems[0];
    }

    private void Selected(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        if (args.SelectedItem is not NavigationViewItem item || item.Tag is not string id) return;
        tab = id;
        error = "";
        BuildPage();
        Refresh();
        if (id == "updates") _ = Request("status");
    }

    private string T(string zh, string en) => state.Label(zh, en);
    private void StateChanged(object? sender, PropertyChangedEventArgs e) => Refresh();
    private void Refresh()
    {
        syncing = true;
        try
        {
            var ws = state.Workspace;
            Root.RequestedTheme = ws.ColorMode == "dark" ? ElementTheme.Dark : ElementTheme.Light;
            if (language != ws.Lang)
            {
                language = ws.Lang;
                Title = T("VibeDoc 设置", "VibeDoc Settings");
                for (int i = 0; i < Tabs.Length; i++)
                    ((NavigationViewItem)Nav.MenuItems[i]).Content = T(Tabs[i].zh, Tabs[i].en);
                BuildPage();
            }
            foreach (var binding in bindings) binding();
            var status = state.Update["status"]?.ToString();
            if (tab == "updates" && (status is "checking" or "downloading")) poll.Start();
            else poll.Stop();
        }
        finally { syncing = false; }
    }

    private void Text(Func<string> value)
    {
        var label = new TextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
        Form.Children.Add(label);
        bindings.Add(() => label.Text = value());
    }

    private void Button(string label, Action click, Func<bool>? enabled = null)
    {
        var button = new Button { Content = label };
        button.Click += (_, _) => click();
        Form.Children.Add(button);
        if (enabled != null) bindings.Add(() => button.IsEnabled = enabled());
    }

    private void Toggle(string header, Func<bool> current, Action<bool> change, bool isUpdate = false)
    {
        var toggle = new ToggleSwitch { Header = header };
        toggle.Toggled += (_, _) => { if (!syncing && toggle.IsOn != current()) change(toggle.IsOn); };
        Form.Children.Add(toggle);
        bindings.Add(() => { toggle.IsOn = current(); toggle.IsEnabled = !isUpdate || !busy; });
    }

    private void Choice(string header, Func<ThemeOption[]> options, Func<string> current, Action<string> change)
    {
        var combo = new ComboBox { Header = header, MinWidth = 200 };
        ThemeOption[] last = [];
        combo.SelectionChanged += (_, _) =>
        {
            int index = combo.SelectedIndex;
            if (!syncing && index >= 0 && index < last.Length && last[index].Id != current()) change(last[index].Id);
        };
        Form.Children.Add(combo);
        bindings.Add(() =>
        {
            var choices = options();
            if (!last.SequenceEqual(choices))
            {
                last = choices;
                combo.ItemsSource = last.Select(x => x.Name).ToArray();
            }
            combo.SelectedIndex = Array.FindIndex(last, x => x.Id == current());
        });
    }

    private void BuildPage()
    {
        bindings.Clear();
        Form.Children.Clear();
        switch (tab)
        {
            case "general":
                Choice(T("界面语言", "Interface language"), () => [new("zh", "中文"), new("en", "English")],
                    () => state.Workspace.Lang, lang => send(new { type = "setLang", lang }));
                Text(() => T("当前工作区", "Workspace") + Environment.NewLine + state.Workspace.WorkspacePath);
                Button(T("恢复默认示例项目…", "Restore sample project…"), () => WorkspaceAction("file:reset-workspace"));
                Button(T("导入 @AI 协作规范…", "Import @AI protocol…"), () => WorkspaceAction("file:import-protocol"));
                break;
            case "appearance":
                Toggle(T("深色模式", "Dark mode"), () => state.Workspace.ColorMode == "dark", _ => send(new { type = "toggleColorMode" }));
                Choice(T("主题", "Theme"), () => state.Workspace.Themes, () => state.Workspace.ThemeId,
                    themeId => send(new { type = "applyTheme", themeId }));
                Button(T("打开主题工作室", "Open theme studio"), () =>
                {
                    if (!state.Workspace.RightOpen || state.Workspace.RightTab != "theme") send(new { type = "toggleRight", tab = "theme" });
                    Close();
                });
                break;
            case "editor":
                Choice(T("区块编辑方式", "Block editing"), () => [new("inline", T("行内", "Inline")), new("modal", T("弹窗", "Dialog"))],
                    () => state.Workspace.BlockEditMode, mode => send(new { type = "setBlockEditMode", mode }));
                Toggle(T("悬浮显示函数或命令释义", "Show hover explanations"), () => state.Workspace.HoverTooltipEnabled,
                    enabled => send(new { type = "setHoverTooltip", enabled }));
                Choice(T("左侧栏视图", "Sidebar view"), () => [new("files", T("文件", "Files")), new("outline", T("大纲", "Outline")), new("both", T("双区", "Both"))],
                    () => state.Workspace.LeftView, view => send(new { type = "setLeftView", view }));
                Toggle(T("悬浮检查器", "Floating inspector"), () => state.Workspace.RightFloating, floating => send(new { type = "setRightFloating", floating }));
                Button(T("重置布局", "Reset layout"), () => send(new { type = "resetLayout" }));
                break;
            case "updates":
                BuildUpdates();
                break;
            case "shortcuts":
                Text(() => "VibeDoc " + typeof(App).Assembly.GetName().Version?.ToString(3) + "   ·   GPL-3.0-only");
                Text(() => T("Ctrl+K    命令面板\nCtrl+,    设置\nCtrl+B    目录栏\nCtrl+\\    检查器\nCtrl+1–5    切换视图\nCtrl+S    保存\nCtrl+N    新建文档\nCtrl+O    打开文件夹",
                    "Ctrl+K    Command palette\nCtrl+,    Settings\nCtrl+B    Sidebar\nCtrl+\\    Inspector\nCtrl+1–5    Switch view\nCtrl+S    Save\nCtrl+N    New document\nCtrl+O    Open folder"));
                break;
        }
    }

    private void WorkspaceAction(string actionId)
    {
        send(new { type = "execAction", actionId });
        Close();
    }

    private void BuildUpdates()
    {
        string Status() => state.Update["status"]?.ToString() ?? "idle";
        void Setting(string key, string label, bool initial) => Toggle(label,
            () => state.Update["settings"]?[key]?.GetValue<bool>() ?? initial,
            value => _ = Request("settings", new Dictionary<string, bool> { [key] = value }), true);
        Setting("auto_check", T("启动时检查更新", "Check for updates at startup"), true);
        Setting("auto_download", T("自动下载新版本", "Automatically download updates"), true);
        Setting("include_prerelease", T("接收预发布版本", "Include prereleases"), false);
        Text(() => $"{state.Update["current_version"]}   ·   {Status()}   {state.Update["latest_version"]}");
        var progress = new ProgressBar { Minimum = 0, Maximum = 100 };
        Form.Children.Add(progress);
        bindings.Add(() =>
        {
            progress.Visibility = Status() == "downloading" ? Visibility.Visible : Visibility.Collapsed;
            progress.Value = Math.Clamp(state.Update["download"]?["progress_pct"]?.GetValue<double>() ?? 0, 0, 100);
        });
        Text(() => state.Update["download"]?["sha256_verified"]?.GetValue<bool>() == true ? T("✓ SHA-256 已验证", "✓ SHA-256 verified") : "");
        Text(() => error.Length > 0 ? error : state.Update["error"]?.ToString() ?? "");
        Button(T("立即检查", "Check now"), () => _ = Request("check", new { force = true, @async = true }), () => !busy && Status() is not ("checking" or "downloading"));
        Button(T("下载更新", "Download update"), () => _ = Request("download", new { @async = true }), () => !busy && Status() == "available");
        Button(T("取消下载", "Cancel download"), () => _ = Request("cancel", new { }), () => !busy && Status() == "downloading");
        Button(T("打开安装包", "Open installer"), () => _ = Request("open", new { reveal = false }), () => !busy && Status() == "downloaded");
        Button(T("在资源管理器中显示", "Show in Explorer"), () => _ = Request("open", new { reveal = true }), () => !busy && Status() == "downloaded");
        Button(T("查看发行版本", "View releases"), () => MainWindow.OpenExternal("https://github.com/Qinzi27/VibeDoc/releases"));
    }

    private async Task Request(string action, object? body = null)
    {
        if (busy || lifetime.IsCancellationRequested) return;
        busy = true;
        error = "";
        Refresh();
        try
        {
            var response = await backend.UpdateAsync(action, body, lifetime.Token);
            if (lifetime.IsCancellationRequested) return;
            if (response.ContainsKey("status")) state.ApplyUpdate(response);
            if (body != null) send(new { type = "refreshUpdater" });
        }
        catch (Exception ex) when (!lifetime.IsCancellationRequested) { error = ex.Message; }
        catch (Exception) when (lifetime.IsCancellationRequested) { }
        finally
        {
            busy = false;
            if (!lifetime.IsCancellationRequested) Refresh();
        }
    }
}
