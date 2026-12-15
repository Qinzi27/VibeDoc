// VibeDoc Native macOS SwiftUI Shell — Main Application Entry (VibeDocApp.swift)
// Pure SwiftUI native macOS desktop shell featuring:
// - Unified native macOS window toolbar (sidebar toggle, breadcrumb title, 5-view segmented picker,
//   command palette trigger, inspector tools, appearance toggle, live update badge, settings)
// - Dedicated native macOS Settings window (⌘,)
// - Full native macOS menu bar (VibeDoc / File / Edit / View / Window / Help)
// - Embedded WKWebView sharing 100% of VibeDoc's core workspace & Python backend

import AppKit
import SwiftUI

final class VibeDocAppDelegate: NSObject, NSApplicationDelegate {
    weak var backend: BackendManager?

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let iconPath = Bundle.main.path(forResource: "AppIcon", ofType: "icns"),
           let icon = NSImage(contentsOfFile: iconPath) {
            NSApp.applicationIconImage = icon
        }
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated {
            backend?.shutdown()
        }
    }
}

@main
struct VibeDocSwiftUIApp: App {
    @NSApplicationDelegateAdaptor(VibeDocAppDelegate.self) private var appDelegate
    @StateObject private var backend: BackendManager
    @StateObject private var appState: VibeDocAppState

    init() {
        let bm = BackendManager()
        let st = VibeDocAppState()
        st.backend = bm
        _backend = StateObject(wrappedValue: bm)
        _appState = StateObject(wrappedValue: st)
    }

    var body: some Scene {
        Window("VibeDoc", id: "main") {
            MainWorkspaceShell(backend: backend, appState: appState)
                .frame(minWidth: 860, minHeight: 560)
                .preferredColorScheme(appState.preferredColorScheme)
                .bindNativeSettingsOpener(appState: appState)
                .onAppear {
                    appDelegate.backend = backend
                    let stateRef = appState
                    backend.onDevFilesChanged = { [weak stateRef] in
                        stateRef?.reloadWebView(clearCache: true)
                    }
                    if case .starting = backend.phase, backend.serverPort == 0 {
                        backend.start()
                    }
                }
        }
        .defaultSize(width: 1280, height: 820)
        .windowToolbarStyle(.unified(showsTitle: true))
        .commands {
            VibeDocMenuCommands(appState: appState)
        }

        Settings {
            SettingsView(appState: appState, backend: backend)
        }
    }
}

// MARK: - Main Workspace Window Shell

struct MainWorkspaceShell: View {
    @ObservedObject var backend: BackendManager
    @ObservedObject var appState: VibeDocAppState

    var body: some View {
        ZStack {
            switch backend.phase {
            case .starting:
                startingView
            case .ready(let port):
                WebViewContainer(port: port, appState: appState)
                    .ignoresSafeArea(.container, edges: .bottom)
            case .failed(let title, let detail):
                errorView(title: title, detail: detail)
            }
        }
        .navigationTitle(appState.isDirty ? "\(appState.currentFileName) •" : appState.currentFileName)
        .navigationSubtitle(appState.currentFolderHint)
        .toolbar {
            ToolbarItem(placement: .navigation) {
                Button {
                    appState.toggleLeftSidebar()
                } label: {
                    Image(systemName: "sidebar.leading")
                }
                .help(appState.txt("展开/收起左侧目录栏 (⌘B)", "Toggle Project Navigator (⌘B)"))
            }

            ToolbarItem(placement: .principal) {
                ViewThatFits(in: .horizontal) {
                    workspacePicker.pickerStyle(.segmented).frame(width: 470)
                    workspacePicker.pickerStyle(.segmented).controlSize(.small).frame(width: 384)
                    workspacePicker.pickerStyle(.menu).fixedSize()
                }
                .frame(minWidth: 150, idealWidth: 470, maxWidth: 470)
            }

            ToolbarItemGroup(placement: .primaryAction) {
                if appState.updateStatus.showsToolbarPill {
                    Button {
                        appState.openNativeSettings(tab: .updates)
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: appState.updateStatus.status == "downloaded" ? "checkmark.circle.fill" : "arrow.down.circle.fill")
                                .foregroundStyle(appState.updateStatus.status == "downloaded" ? .green : Color.accentColor)
                            Text(updatePillText)
                                .font(.caption)
                                .fontWeight(.medium)
                        }
                    }
                    .help(appState.txt("查看软件更新", "Software Update"))
                }

                Button {
                    appState.openCommandPalette()
                } label: {
                    Image(systemName: "magnifyingglass")
                }
                .help(appState.txt("命令面板与快速跳转 (⌘K)", "Command Palette (⌘K)"))

                Menu {
                    Button {
                        appState.toggleRightInspector(tab: "backlog")
                    } label: {
                        Label(
                            appState.backlogCount > 0
                                ? "\(appState.txt("待定事项", "Backlog")) (\(appState.backlogCount))"
                                : appState.txt("待定事项", "Backlog"),
                            systemImage: "bookmark"
                        )
                    }
                    Button {
                        appState.toggleRightInspector(tab: "guide")
                    } label: {
                        Label(appState.txt("使用指南与协议速查", "Quick Guide"), systemImage: "book")
                    }
                    Button {
                        appState.toggleRightInspector(tab: "theme")
                    } label: {
                        Label(appState.txt("主题工作室", "Theme Studio"), systemImage: "paintpalette")
                    }
                } label: {
                    Image(systemName: "square.stack.3d.up")
                }
                .help(appState.txt("检查器工具（待定 / 指南 / 主题）", "Inspector Tools"))

                Button {
                    appState.toggleColorMode()
                } label: {
                    Image(systemName: appState.colorMode == "dark" ? "sun.max" : "moon")
                }
                .help(appState.txt("切换浅色 / 深色外观", "Toggle Light / Dark Mode"))

                Button {
                    appState.openNativeSettings(tab: .general)
                } label: {
                    Image(systemName: "gearshape")
                }
                .help(appState.txt("设置… (⌘,)", "Settings… (⌘,)"))

                Button {
                    appState.toggleRightInspector()
                } label: {
                    Image(systemName: "sidebar.trailing")
                }
                .help(appState.txt("展开/收起右侧检查器 (⌘\\)", "Toggle Right Inspector (⌘\\)"))
            }
        }
    }

    private var workspacePicker: some View {
        Picker(
            appState.txt("工作区视图", "Workspace View"),
            selection: Binding(
                get: { appState.activeMode },
                set: { appState.setWorkspaceMode($0) }
            )
        ) {
            ForEach(WorkspaceMode.allCases) { mode in
                Text(mode.label(isEnglish: appState.isEnglish))
                    .tag(mode)
            }
        }
        .labelsHidden()
    }

    private var updatePillText: String {
        let u = appState.updateStatus
        if u.status == "downloading" {
            return "\(Int(u.progressPct.rounded()))%"
        }
        if u.status == "downloaded" {
            return appState.txt("就绪 v\(u.latestVersion)", "Ready v\(u.latestVersion)")
        }
        return "v\(u.latestVersion)"
    }

    private var startingView: some View {
        VStack(spacing: 14) {
            if let icon = NSApp.applicationIconImage {
                Image(nsImage: icon)
                    .resizable()
                    .frame(width: 56, height: 56)
                    .shadow(color: .black.opacity(0.12), radius: 8, y: 4)
            }
            Text("VibeDoc")
                .font(.title2.weight(.semibold))
            HStack(spacing: 8) {
                ProgressView()
                    .controlSize(.small)
                Text("正在启动本地工作区 · Designed for Human & AI")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func errorView(title: String, detail: String) -> some View {
        VStack(spacing: 14) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 36))
                .foregroundStyle(.orange)
            Text(title)
                .font(.headline)
            ScrollView {
                Text(detail)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: 520, alignment: .leading)
                    .padding(10)
            }
            .frame(maxWidth: 540, maxHeight: 180)
            .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))

            HStack(spacing: 10) {
                Button("重试启动") {
                    backend.start()
                }
                .buttonStyle(.borderedProminent)
                Button("退出") {
                    NSApp.terminate(nil)
                }
            }
        }
        .padding(28)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

// MARK: - Native macOS System Menu Bar Commands (File / Edit / View / Window / Help)

struct VibeDocMenuCommands: Commands {
    @ObservedObject var appState: VibeDocAppState

    var body: some Commands {
        CommandGroup(replacing: .appInfo) {
            Button(appState.txt("关于 VibeDoc", "About VibeDoc")) {
                appState.openNativeSettings(tab: .shortcuts)
            }
        }

        CommandGroup(after: .appSettings) {
            Button(appState.txt("检查软件更新…", "Check for Updates…")) {
                appState.openNativeSettings(tab: .updates)
                Task { await appState.checkForUpdates(force: true) }
            }
            Divider()
            Button(appState.txt("重新加载工作区", "Reload Workspace")) {
                appState.reloadWebView(clearCache: true)
            }
            .keyboardShortcut("r", modifiers: .command)
        }

        CommandGroup(replacing: .newItem) {
            Button(appState.txt("新建文档", "New Document")) {
                appState.execMenuAction("file:new")
            }
            .keyboardShortcut("n", modifiers: .command)

            Button(appState.txt("打开项目文件夹…", "Open Folder…")) {
                appState.execMenuAction("file:open-folder")
            }
            .keyboardShortcut("o", modifiers: .command)

            Button(appState.txt("输入 / 粘贴项目路径", "Open Path…")) {
                appState.execMenuAction("file:paste-path")
            }

            Divider()

            Button(appState.txt("一键导入 @AI 协作规范…", "Import @AI:* Protocol Rules…")) {
                appState.execMenuAction("file:import-protocol")
            }

            Divider()

            Button(appState.txt("保存当前修改", "Save")) {
                appState.execMenuAction("file:save")
            }
            .keyboardShortcut("s", modifiers: .command)

            Button(appState.txt("重新加载当前文档", "Reload Document")) {
                appState.execMenuAction("file:reload-doc")
            }

            Divider()

            Button(appState.txt("恢复默认示例项目", "Reset to Sample Workspace")) {
                appState.execMenuAction("file:reset-workspace")
            }
        }

        CommandGroup(after: .pasteboard) {
            Divider()
            Button(appState.txt("搜索项目文件", "Find in Files")) {
                appState.execMenuAction("edit:find-files")
            }
            .keyboardShortcut("f", modifiers: .command)

            Button(appState.txt("命令面板…", "Command Palette…")) {
                appState.openCommandPalette()
            }
            .keyboardShortcut("k", modifiers: .command)
        }

        CommandGroup(after: .sidebar) {
            Divider()
            Button(appState.txt("架构渲染", "Blocks View")) {
                appState.setWorkspaceMode(.blocks)
            }
            .keyboardShortcut("1", modifiers: .command)

            Button(appState.txt("流程图", "Flowchart View")) {
                appState.setWorkspaceMode(.flowchart)
            }
            .keyboardShortcut("2", modifiers: .command)

            Button(appState.txt("纯文本源码", "Source View")) {
                appState.setWorkspaceMode(.raw)
            }
            .keyboardShortcut("3", modifiers: .command)

            Button(appState.txt("变更审查", "Change Review")) {
                appState.setWorkspaceMode(.review)
            }
            .keyboardShortcut("4", modifiers: .command)

            Button(appState.txt("协作 Lab", "Collaboration Lab")) {
                appState.setWorkspaceMode(.lab)
            }
            .keyboardShortcut("5", modifiers: .command)

            Button(appState.txt("项目架构", "Project Map")) {
                appState.setWorkspaceMode(.project)
            }
            .keyboardShortcut("6", modifiers: .command)

            Divider()

            Button(appState.txt("显示 / 隐藏左侧目录栏", "Toggle Project Navigator")) {
                appState.toggleLeftSidebar()
            }
            .keyboardShortcut("b", modifiers: .command)

            Button(appState.txt("显示 / 隐藏右侧检查器", "Toggle Right Inspector")) {
                appState.toggleRightInspector()
            }
            .keyboardShortcut("\\", modifiers: .command)

            Button(appState.txt("专注阅读模式", "Focus Mode")) {
                appState.execMenuAction("view:toggle-focus")
            }
            .keyboardShortcut("f", modifiers: [.command, .shift])

            Divider()

            Button(appState.txt("切换浅色 / 深色外观", "Toggle Light / Dark Mode")) {
                appState.toggleColorMode()
            }
        }

        CommandGroup(after: .windowArrangement) {
            Divider()
            Button(appState.txt("待定事项", "Project Backlog")) {
                appState.toggleRightInspector(tab: "backlog")
            }
            Button(appState.txt("使用指南与协议速查", "Quick Guide")) {
                appState.toggleRightInspector(tab: "guide")
            }
            Button(appState.txt("主题工作室", "Theme Studio")) {
                appState.toggleRightInspector(tab: "theme")
            }
            Divider()
            Button(appState.txt("重置默认分栏布局", "Reset Default Layout")) {
                appState.resetWorkspaceLayout()
            }
        }

        CommandGroup(replacing: .help) {
            Button(appState.txt("VibeDoc 使用指南", "VibeDoc Quick Guide")) {
                appState.toggleRightInspector(tab: "guide")
            }
            Button(appState.txt("键盘快捷键速查", "Keyboard Shortcuts")) {
                appState.openNativeSettings(tab: .shortcuts)
            }
            Divider()
            Button(appState.txt("检查软件更新…", "Check for Updates…")) {
                appState.openNativeSettings(tab: .updates)
                Task { await appState.checkForUpdates(force: true) }
            }
        }
    }
}

// MARK: - macOS 14+ Native Settings Window Environment Bridge

@available(macOS 14.0, *)
private struct NativeSettingsOpenerModifier: ViewModifier {
    @Environment(\.openSettings) private var openSettings
    @ObservedObject var appState: VibeDocAppState

    func body(content: Content) -> some View {
        content.onAppear {
            appState.openSettingsHandler = { [openSettings] in
                openSettings()
            }
        }
    }
}

private extension View {
    @ViewBuilder
    func bindNativeSettingsOpener(appState: VibeDocAppState) -> some View {
        if #available(macOS 14.0, *) {
            modifier(NativeSettingsOpenerModifier(appState: appState))
        } else {
            self
        }
    }
}
