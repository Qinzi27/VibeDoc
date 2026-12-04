using System.Text.Json;
using Microsoft.UI.Composition.SystemBackdrops;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.Web.WebView2.Core;
using Windows.Graphics;
using Windows.Storage.Pickers;
using Windows.System;

namespace VibeDocWinUI3;

public sealed partial class MainWindow : Window
{
    private readonly AppState state = new();
    private readonly BackendManager backend = new();
    private readonly CancellationTokenSource lifetime = new();
    private readonly List<FileSystemWatcher> watchers = new();
    private readonly DispatcherTimer changes = new() { Interval = TimeSpan.FromMilliseconds(650) };
    private bool restartPending, reloadPending, starting, connected, refreshing, webWired;
    private SettingsWindow? settings;
    private string? chromeLanguage;
    private static readonly string[] ModeIds = ["blocks", "flowchart", "raw", "review", "lab"];
    private readonly string[] zhModes = ["架构", "流程图", "源码", "审查", "协作 Lab"];
    private readonly string[] enModes = ["Blocks", "Flowchart", "Source", "Review", "Lab"];
    private Button? right;
    private MenuFlyoutItem? backlog;

    public MainWindow()
    {
        InitializeComponent();
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "AppIcon.ico"));
        if (MicaController.IsSupported()) SystemBackdrop = new MicaBackdrop();
        else Root.Background = (Brush)Application.Current.Resources["ApplicationPageBackgroundThemeBrush"];
        if (AppWindowTitleBar.IsCustomizationSupported()) ExtendsContentIntoTitleBar = true;
        state.PropertyChanged += (_, _) => { Render(); ScheduleReload(); };
        changes.Tick += async (_, _) =>
        {
            changes.Stop();
            if (state.Workspace.IsDirty || starting || !connected) return;
            if (restartPending) await StartAsync();
            else if (reloadPending) { reloadPending = false; Navigate(); }
        };
        Closed += (_, _) =>
        {
            lifetime.Cancel();
            StopWatching();
            settings?.Close();
            Browser.Close();
            backend.Dispose();
        };
        AddShortcuts();
        Render();
    }

    private async void LoadedRoot(object sender, RoutedEventArgs e)
    {
        Root.Loaded -= LoadedRoot;
        Root.XamlRoot.Changed += (_, _) => LayoutChrome();
        AppWindow.Changed += (_, args) =>
        {
            if (args.DidPresenterChange) LayoutChrome();
        };
        LayoutChrome();
        await StartAsync();
    }

    private void Resized(object sender, SizeChangedEventArgs e) => LayoutChrome();

    private void LayoutChrome()
    {
        if (Root?.XamlRoot is null || Tools is null) return;
        double scale = Root.XamlRoot.RasterizationScale;
        bool stacked = Root.ActualWidth < 720;
        Grid.SetRow(Tools, stacked ? 1 : 0);
        Grid.SetColumn(Tools, stacked ? 0 : 1);
        Grid.SetColumnSpan(Tools, stacked ? 2 : 1);
        Grid.SetRow(Buttons, stacked ? 1 : 0);
        Grid.SetColumnSpan(DocumentHeader, stacked ? 3 : 1);
        Tools.Margin = Buttons.Margin = stacked ? new Thickness(0, 0, 0, 6) : new Thickness(0);
        ModeTrack.Visibility = Root.ActualWidth < 920 ? Visibility.Collapsed : Visibility.Visible;
        CompactModes.Visibility = Root.ActualWidth < 920 ? Visibility.Visible : Visibility.Collapsed;
        if (!ExtendsContentIntoTitleBar) return;
        CaptionInset.Width = AppWindow.TitleBar.RightInset / scale;
        Chrome.Padding = new Thickness(12 + AppWindow.TitleBar.LeftInset / scale, 0, 0, 0);
        // Calculate after columns and the caption inset have been arranged.
        DispatcherQueue.TryEnqueue(() =>
        {
            if (lifetime.IsCancellationRequested || DragArea.XamlRoot is null) return;
            var point = DragArea.TransformToVisual(Root).TransformPoint(new Windows.Foundation.Point());
            int width = (int)(DragArea.ActualWidth * scale);
            AppWindow.TitleBar.SetDragRectangles(width > 0
                ? [new RectInt32((int)(point.X * scale), 0, width, (int)(48 * scale))] : []);
        });
    }

    private async Task StartAsync()
    {
        if (starting || lifetime.IsCancellationRequested) return;
        starting = true;
        connected = false;
        StopWatching();
        settings?.Close();
        ChromeHost.IsEnabled = false;
        Splash.Visibility = Visibility.Visible;
        Browser.Visibility = ErrorLog.Visibility = Recovery.Visibility = Visibility.Collapsed;
        Spinner.IsActive = true;
        StartupText.Text = state.Label("正在启动本地工作区", "Starting local workspace");
        try
        {
            await backend.StartAsync(lifetime.Token);
            if (!webWired)
            {
                string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "VibeDoc", "WebView2");
                var env = await CoreWebView2Environment.CreateWithOptionsAsync(null, profile, new CoreWebView2EnvironmentOptions());
                await Browser.EnsureCoreWebView2Async(env);
                lifetime.Token.ThrowIfCancellationRequested();
                var core = Browser.CoreWebView2;
                await core.AddScriptToExecuteOnDocumentCreatedAsync("""
                    if (window.top === window) {
                        window.__VIBEDOC_NATIVE_APP__ = true;
                        window.__VIBEDOC_WINUI3_SHELL__ = true;
                        window.__VIBEDOC_NATIVE_SHELL__ = "winui3";
                        const mark = () => document.documentElement?.setAttribute("data-vibe-shell", "winui3");
                        mark();
                        document.addEventListener("DOMContentLoaded", mark, {once:true});
                    }
                    """);
                core.Settings.AreBrowserAcceleratorKeysEnabled = false;
                core.Settings.AreDefaultScriptDialogsEnabled = false;
                core.NavigationStarting += (_, e) =>
                {
                    if (backend.IsWorkspace(e.Uri)) return;
                    e.Cancel = true;
                    if (e.IsUserInitiated) OpenExternal(e.Uri);
                };
                core.NewWindowRequested += (_, e) =>
                {
                    e.Handled = true;
                    if (!e.IsUserInitiated) return;
                    if (backend.IsWorkspace(e.Uri)) core.Navigate(e.Uri);
                    else OpenExternal(e.Uri);
                };
                core.WebMessageReceived += (_, e) =>
                {
                    if (!backend.IsWorkspace(e.Source)) return;
                    try
                    {
                        using var message = JsonDocument.Parse(e.WebMessageAsJson);
                        var root = message.RootElement;
                        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("shell", out var shell) || shell.ToString() != "winui3") return;
                        if (!root.TryGetProperty("type", out var kind)) return;
                        if (kind.ToString() == "state" && root.TryGetProperty("payload", out var payload) && payload.ValueKind == JsonValueKind.Object)
                            state.Apply(payload);
                        if (kind.ToString() == "openSettings") OpenSettings(root.TryGetProperty("tab", out var tab) ? tab.ToString() : "general");
                    }
                    catch (JsonException) { }
                };
                core.ScriptDialogOpening += ScriptDialog;
                core.NavigationCompleted += (_, e) =>
                {
                    if (lifetime.IsCancellationRequested) return;
                    if (!e.IsSuccess)
                    {
                        if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                            Fail(e.WebErrorStatus.ToString());
                        return;
                    }
                    if (!backend.IsWorkspace(core.Source)) return;
                    connected = ChromeHost.IsEnabled = true;
                    Splash.Visibility = Visibility.Collapsed;
                    Browser.Visibility = Visibility.Visible;
                    Send(new { type = "requestState" });
                };
                webWired = true;
            }
            lifetime.Token.ThrowIfCancellationRequested();
            Navigate();
            if (backend.DevRoot is { } devRoot) Watch(devRoot);
        }
        catch (Exception ex) when (!lifetime.IsCancellationRequested)
        {
            backend.Stop();
            Fail(ex.Message + Environment.NewLine + backend.Log);
        }
        catch (Exception) when (lifetime.IsCancellationRequested) { }
        finally { starting = false; }
    }

    private void Fail(string detail)
    {
        connected = ChromeHost.IsEnabled = Spinner.IsActive = false;
        Browser.Visibility = Visibility.Collapsed;
        Splash.Visibility = Recovery.Visibility = ErrorLog.Visibility = Visibility.Visible;
        StartupText.Text = state.Label("无法打开本地工作区", "Could not open the workspace");
        ErrorLog.Text = detail;
    }
    private void Navigate() => Browser.CoreWebView2.Navigate(new Uri(backend.Origin!, "/?t=" + DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()).AbsoluteUri);
    private async void Retry(object sender, RoutedEventArgs e) => await StartAsync();
    private void ExitApp(object sender, RoutedEventArgs e) => Close();

    private async void ScriptDialog(CoreWebView2 sender, CoreWebView2ScriptDialogOpeningEventArgs e)
    {
        if (!backend.IsWorkspace(e.Uri)) return;
        var deferral = e.GetDeferral();
        try
        {
            if (e.Kind == CoreWebView2ScriptDialogKind.Prompt && e.Message == "__VIBEDOC_PICK_FOLDER__")
            {
                var picker = new FolderPicker();
                picker.FileTypeFilter.Add("*");
                WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
                e.ResultText = (await picker.PickSingleFolderAsync())?.Path ?? "__CANCELLED__";
                e.Accept();
                return;
            }
            bool prompt = e.Kind == CoreWebView2ScriptDialogKind.Prompt;
            var input = new TextBox { Text = e.DefaultText ?? "", Header = e.Message, TextWrapping = TextWrapping.Wrap };
            var dialog = new ContentDialog
            {
                XamlRoot = Root.XamlRoot, Title = "VibeDoc", Content = prompt ? input : e.Message,
                PrimaryButtonText = state.Label("确定", "OK"), RequestedTheme = Root.ActualTheme
            };
            if (e.Kind != CoreWebView2ScriptDialogKind.Alert) dialog.CloseButtonText = state.Label("取消", "Cancel");
            if (await dialog.ShowAsync() == ContentDialogResult.Primary)
            {
                if (prompt) e.ResultText = input.Text;
                e.Accept();
            }
        }
        catch (System.Runtime.InteropServices.COMException) { }
        finally { deferral.Complete(); }
    }

    internal static async void OpenExternal(string raw)
    {
        if (!Uri.TryCreate(raw, UriKind.Absolute, out var url) || url.Scheme is not ("https" or "http" or "mailto")) return;
        try { await Launcher.LaunchUriAsync(url); } catch (System.Runtime.InteropServices.COMException) { }
    }

    private void Send(object message)
    {
        if (connected && backend.IsWorkspace(Browser.CoreWebView2.Source))
            Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(message));
    }

    private void OpenSettings(string tab)
    {
        if (!connected) return;
        if (settings is null)
        {
            settings = new SettingsWindow(state, backend, Send);
            settings.Closed += (_, _) => settings = null;
        }
        settings.SelectTab(tab);
        settings.Activate();
    }

    private void ShowUpdates(object sender, RoutedEventArgs e) => OpenSettings("updates");
    private void Watch(string root)
    {
        void Add(string dir, string pattern, bool recursive, bool restart)
        {
            var watcher = new FileSystemWatcher(dir, pattern) { IncludeSubdirectories = recursive };
            void Changed(object sender, FileSystemEventArgs e) => DispatcherQueue.TryEnqueue(() =>
            {
                if (!watchers.Contains(watcher) || lifetime.IsCancellationRequested) return;
                restartPending |= restart;
                reloadPending = true;
                ScheduleReload();
            });
            watcher.Changed += Changed;
            watcher.Created += Changed;
            watcher.Deleted += Changed;
            watcher.Renamed += Changed;
            watcher.EnableRaisingEvents = true;
            watchers.Add(watcher);
        }
        Add(root, "app.py", false, true);
        Add(Path.Combine(root, "core"), "*.py", true, true);
        Add(Path.Combine(root, "ui"), "*", true, false);
    }
    private void ScheduleReload()
    {
        if (!reloadPending || state.Workspace.IsDirty || !connected) return;
        changes.Stop();
        changes.Start();
    }
    private void StopWatching()
    {
        changes.Stop();
        foreach (var watcher in watchers) watcher.Dispose();
        watchers.Clear();
        restartPending = reloadPending = false;
    }
}
