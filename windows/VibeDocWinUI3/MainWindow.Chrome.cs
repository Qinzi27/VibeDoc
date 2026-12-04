using System.IO;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.System;

namespace VibeDocWinUI3;

public sealed partial class MainWindow
{
    private void Render()
    {
        var ws = state.Workspace;
        refreshing = true;
        try
        {
            if (chromeLanguage != ws.Lang)
            {
                chromeLanguage = ws.Lang;
                BuildMenus();
                BuildButtons();
                Modes.ItemsSource = CompactModes.ItemsSource = ws.Lang == "en" ? enModes : zhModes;
            }
            Modes.SelectedIndex = CompactModes.SelectedIndex = Array.IndexOf(ModeIds, ws.ActiveMode);
            var name = Path.GetFileName(ws.CurrentFile);
            Filename.Text = (ws.IsDirty ? "• " : "") + (string.IsNullOrEmpty(name) ? "VibeDoc" : name);
            Folder.Text = Path.GetDirectoryName(ws.CurrentFile) is { Length: > 0 } dir ? dir : ws.WorkspaceName;
            Title = Filename.Text == "VibeDoc" ? "VibeDoc" : Filename.Text + " — VibeDoc";
            Root.RequestedTheme = ws.ColorMode == "dark" ? ElementTheme.Dark : ElementTheme.Light;
            if (ExtendsContentIntoTitleBar)
            {
                AppWindow.TitleBar.ButtonForegroundColor = ws.ColorMode == "dark" ? Colors.White : Colors.Black;
                AppWindow.TitleBar.ButtonBackgroundColor = Colors.Transparent;
                AppWindow.TitleBar.ButtonInactiveBackgroundColor = Colors.Transparent;
            }
            if (backlog != null) backlog.Text = state.Label("待定事项", "Backlog") + " · " + ws.BacklogCount;
            SidebarButton.Opacity = ws.LeftOpen ? 1 : .65;
            if (right != null) right.Opacity = ws.RightOpen ? 1 : .65;
            var update = state.Update;
            string? status = update["status"]?.ToString();
            bool show = status is "downloading" or "downloaded" || (status == "available" && update["is_skipped"]?.GetValue<bool>() != true);
            UpdatePill.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
            UpdatePill.Content = status switch
            {
                "downloading" => state.Label("下载中", "Downloading") + $" {update["download"]?["progress_pct"]}%",
                "downloaded" => state.Label("更新就绪", "Update ready"),
                _ => state.Label("新版本", "Update") + " " + update["latest_version"]
            };
        }
        finally { refreshing = false; }
    }

    private void ModeSelected(object sender, SelectionChangedEventArgs e)
    {
        int index = ((Microsoft.UI.Xaml.Controls.Primitives.Selector)sender).SelectedIndex;
        if (!refreshing && index >= 0 && index < ModeIds.Length) Send(new { type = "setMode", mode = ModeIds[index] });
    }

    private void Action(string id) => Send(new { type = "execAction", actionId = id });
    private void BuildMenus()
    {
        Menus.Items.Clear();
        string label = state.Label("应用菜单", "Application menu");
        AutomationProperties.SetName(MenuButton, label);
        ToolTipService.SetToolTip(MenuButton, label);
        string sidebar = state.Label("目录栏 (Ctrl+B)", "Sidebar (Ctrl+B)");
        AutomationProperties.SetName(SidebarButton, sidebar);
        ToolTipService.SetToolTip(SidebarButton, sidebar);
        MenuFlyoutSubItem Group(string zh, string en)
        {
            var g = new MenuFlyoutSubItem { Text = state.Label(zh, en) };
            Menus.Items.Add(g);
            return g;
        }
        void Item(MenuFlyoutSubItem g, string zh, string en, Action run)
        {
            var item = new MenuFlyoutItem { Text = state.Label(zh, en) };
            item.Click += (_, _) => run();
            g.Items.Add(item);
        }
        void Items(MenuFlyoutSubItem group, params (string zh, string en, string id)[] entries)
        {
            foreach (var entry in entries) Item(group, entry.zh, entry.en, () => Action(entry.id));
        }
        var file = Group("文件", "File");
        Items(file, ("新建文档", "New document", "file:new"), ("打开文件夹…", "Open folder…", "file:open-folder"),
            ("输入路径…", "Enter path…", "file:paste-path"), ("导入 @AI 协作规范…", "Import @AI protocol…", "file:import-protocol"),
            ("保存", "Save", "file:save"), ("重新载入文档", "Reload document", "file:reload-doc"),
            ("恢复示例工作区", "Restore sample workspace", "file:reset-workspace"));
        Item(file, "设置…", "Settings…", () => OpenSettings("general"));
        var edit = Group("编辑", "Edit");
        Items(edit, ("撤销", "Undo", "edit:undo"), ("重做", "Redo", "edit:redo"), ("剪切", "Cut", "edit:cut"),
            ("复制", "Copy", "edit:copy"), ("粘贴", "Paste", "edit:paste"), ("全选", "Select all", "edit:select-all"),
            ("查找文件", "Find files", "edit:find-files"), ("命令面板", "Command palette", "edit:command-palette"));
        var view = Group("视图", "View");
        for (int i = 0; i < ModeIds.Length; i++)
        {
            var mode = ModeIds[i];
            Item(view, zhModes[i], enModes[i], () => Send(new { type = "setMode", mode }));
        }
        Items(view, ("专注模式", "Focus mode", "view:toggle-focus"), ("切换目录栏", "Toggle sidebar", "view:toggle-left"),
            ("切换检查器", "Toggle inspector", "view:toggle-right"));
        Item(view, "外观与主题…", "Appearance…", () => OpenSettings("appearance"));
        var window = Group("窗口", "Window");
        Items(window, ("停靠检查器", "Dock inspector", "window:dock-right"), ("悬浮检查器", "Float inspector", "window:float-right"),
            ("重置布局", "Reset layout", "window:reset-layout"), ("关闭文件标签", "Close file tab", "window:close-tab"));
        var help = Group("帮助", "Help");
        Items(help, ("使用指南", "Guide", "help:guide"));
        Item(help, "软件更新…", "Software updates…", () => OpenSettings("updates"));
        Item(help, "快捷键与关于…", "Shortcuts & about…", () => OpenSettings("shortcuts"));
    }

    private void BuildButtons()
    {
        while (Buttons.Children.Count > 1) Buttons.Children.RemoveAt(Buttons.Children.Count - 1);
        Button Add(string glyph, string zh, string en, Action? action)
        {
            string label = state.Label(zh, en);
            var button = new Button
            {
                Style = (Style)Application.Current.Resources["SubtleButtonStyle"],
                Content = new FontIcon { Glyph = glyph, FontSize = 16 },
                Padding = new Thickness(6), MinWidth = 32, Height = 32, CornerRadius = new CornerRadius(6)
            };
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, label);
            if (action != null) button.Click += (_, _) => action();
            Buttons.Children.Add(button);
            return button;
        }
        Add("\uE721", "命令面板 (Ctrl+K)", "Command palette (Ctrl+K)", () => Send(new { type = "toggleCommandPalette" }));
        var inspector = Add("\uE712", "检查器工具", "Inspector tools", null);
        var flyout = new MenuFlyout();
        foreach (var entry in new[] { ("backlog", "待定事项", "Backlog"), ("guide", "使用指南", "Guide"), ("theme", "主题工作室", "Theme studio") })
        {
            var item = new MenuFlyoutItem { Text = state.Label(entry.Item2, entry.Item3) };
            item.Click += (_, _) => Send(new { type = "toggleRight", tab = entry.Item1 });
            flyout.Items.Add(item);
            if (entry.Item1 == "backlog") backlog = item;
        }
        inspector.Flyout = flyout;
        Add("\uE793", "切换明暗主题", "Toggle color mode", () => Send(new { type = "toggleColorMode" }));
        Add("\uE713", "设置 (Ctrl+,)", "Settings (Ctrl+,)", () => OpenSettings("general"));
        right = Add("\uE8A1", "切换检查器", "Toggle inspector", () => Send(new { type = "toggleRight" }));
    }

    private void ToggleSidebar(object sender, RoutedEventArgs e) => Send(new { type = "toggleLeft" });

    private void AddShortcuts()
    {
        void Bind(VirtualKey key, Action run)
        {
            var shortcut = new KeyboardAccelerator { Key = key, Modifiers = VirtualKeyModifiers.Control };
            shortcut.Invoked += (_, args) => { if (connected) { args.Handled = true; run(); } };
            Root.KeyboardAccelerators.Add(shortcut);
        }
        for (int i = 0; i < ModeIds.Length; i++)
        {
            string mode = ModeIds[i];
            Bind((VirtualKey)((int)VirtualKey.Number1 + i), () => Send(new { type = "setMode", mode }));
        }
        Bind((VirtualKey)0xBC, () => OpenSettings("general"));
        Bind((VirtualKey)0xDC, () => Send(new { type = "toggleRight" }));
        Bind(VirtualKey.K, () => Send(new { type = "toggleCommandPalette" }));
        Bind(VirtualKey.B, () => Send(new { type = "toggleLeft" }));
        Bind(VirtualKey.S, () => Action("file:save"));
        Bind(VirtualKey.N, () => Action("file:new"));
        Bind(VirtualKey.O, () => Action("file:open-folder"));
    }
}
