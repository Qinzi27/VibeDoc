// VibeDoc Native macOS SwiftUI Shell — Native Settings Window (SettingsView.swift)
// Dedicated Apple HIG Preferences window (⌘,) with grouped Form sections,
// live appearance sync, workspace controls, and Software Update auto-download toggles.

import AppKit
import SwiftUI

struct SettingsView: View {
    @ObservedObject var appState: VibeDocAppState
    @ObservedObject var backend: BackendManager

    var body: some View {
        TabView(selection: $appState.selectedSettingsTab) {
            generalTab
                .tabItem {
                    Label(appState.txt("通用", "General"), systemImage: "gearshape")
                }
                .tag(SettingsTab.general)

            appearanceTab
                .tabItem {
                    Label(appState.txt("外观", "Appearance"), systemImage: "paintbrush")
                }
                .tag(SettingsTab.appearance)

            editorTab
                .tabItem {
                    Label(appState.txt("编辑与布局", "Editor"), systemImage: "sidebar.left")
                }
                .tag(SettingsTab.editor)

            updatesTab
                .tabItem {
                    Label(appState.txt("软件更新", "Updates"), systemImage: "arrow.down.circle")
                }
                .tag(SettingsTab.updates)

            shortcutsTab
                .tabItem {
                    Label(appState.txt("快捷键与关于", "Shortcuts"), systemImage: "keyboard")
                }
                .tag(SettingsTab.shortcuts)
        }
        .frame(width: 580, height: 470)
        .preferredColorScheme(appState.preferredColorScheme)
        .onAppear {
            Task { await appState.refreshUpdateStatus() }
        }
    }

    // MARK: - 1. General Tab

    private var generalTab: some View {
        Form {
            Section(appState.txt("语言与辅助提示", "Language & Helpers")) {
                Picker(
                    appState.txt("界面语言", "Interface Language"),
                    selection: Binding(
                        get: { appState.lang },
                        set: { appState.setLanguage($0) }
                    )
                ) {
                    Text("简体中文").tag("zh")
                    Text("English").tag("en")
                }
                .pickerStyle(.segmented)

                Toggle(
                    isOn: Binding(
                        get: { appState.hoverTooltipEnabled },
                        set: { appState.setHoverTooltip($0) }
                    )
                ) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(appState.txt("函数 / 命令悬浮释义", "Hover Explanations"))
                        Text(appState.txt("关闭时可按住 Option 键临时悬停查看", "Hold Option to peek when turned off"))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section(appState.txt("当前工作区", "Active Workspace")) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(appState.workspaceName)
                            .fontWeight(.medium)
                        Spacer()
                        Text("\(appState.fileCount) \(appState.txt("个文件", "files"))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    if !appState.workspacePath.isEmpty {
                        Text(appState.workspacePath)
                            .font(.system(size: 11, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .lineLimit(2)
                    }
                    HStack(spacing: 8) {
                        Button(appState.txt("打开本地项目文件夹…", "Open Folder…")) {
                            appState.execMenuAction("file:open-folder")
                        }
                        Button(appState.txt("恢复默认示例项目", "Reset Default")) {
                            appState.execMenuAction("file:reset-workspace")
                        }
                    }
                    .padding(.top, 2)
                }
            }
        }
        .formStyle(.grouped)
    }

    // MARK: - 2. Appearance Tab

    private var appearanceTab: some View {
        Form {
            Section(appState.txt("外观模式", "Color Mode")) {
                Picker(
                    appState.txt("浅色 / 深色模式", "Appearance"),
                    selection: Binding(
                        get: { appState.colorMode },
                        set: { next in
                            if next != appState.colorMode {
                                appState.toggleColorMode()
                            }
                        }
                    )
                ) {
                    Label(appState.txt("浅色", "Light"), systemImage: "sun.max").tag("light")
                    Label(appState.txt("深色", "Dark"), systemImage: "moon").tag("dark")
                }
                .pickerStyle(.segmented)
            }

            Section(appState.txt("配色主题", "Theme")) {
                Picker(
                    appState.txt("当前主题", "Active Theme"),
                    selection: Binding(
                        get: { appState.themeId },
                        set: { appState.applyTheme($0) }
                    )
                ) {
                    ForEach(appState.themes) { th in
                        Text("\(th.name) (\(th.mode == "dark" ? appState.txt("深色", "Dark") : appState.txt("浅色", "Light")))")
                            .tag(th.id)
                    }
                }

                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(appState.txt("主题工作室", "Theme Studio"))
                        Text(appState.txt("自定义全部语义色彩变量，或导入 / 导出 JSON 主题", "Customize design tokens or import/export theme JSON"))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button(appState.txt("打开主题工作室", "Open Studio")) {
                        appState.toggleRightInspector(tab: "theme")
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    // MARK: - 3. Editor & Workspace Layout Tab

    private var editorTab: some View {
        Form {
            Section(appState.txt("编辑方式", "Editing")) {
                Picker(
                    appState.txt("区块编辑方式", "Block Editing Mode"),
                    selection: Binding(
                        get: { appState.blockEditMode },
                        set: { appState.setBlockEditMode($0) }
                    )
                ) {
                    Text(appState.txt("行内编辑", "Inline")).tag("inline")
                    Text(appState.txt("弹窗编辑", "Popup")).tag("modal")
                }
                .pickerStyle(.segmented)
            }

            Section(appState.txt("三栏工作区布局", "Three-Pane Workspace")) {
                Picker(
                    appState.txt("左侧目录栏视图", "Navigator View"),
                    selection: Binding(
                        get: { appState.leftView },
                        set: { appState.setLeftView($0) }
                    )
                ) {
                    Text(appState.txt("文件", "Files")).tag("files")
                    Text(appState.txt("大纲", "Outline")).tag("outline")
                    Text(appState.txt("双区", "Split")).tag("both")
                }
                .pickerStyle(.segmented)

                Picker(
                    appState.txt("右侧检查器形态", "Right Inspector Style"),
                    selection: Binding(
                        get: { appState.rightInspectorFloating },
                        set: { appState.setRightFloating($0) }
                    )
                ) {
                    Text(appState.txt("停靠并排", "Docked")).tag(false)
                    Text(appState.txt("悬浮浮窗", "Floating")).tag(true)
                }
                .pickerStyle(.segmented)

                HStack {
                    Text(appState.txt("恢复默认分栏宽度与展开状态", "Restore default sidebar widths & visibility"))
                        .foregroundStyle(.secondary)
                        .font(.caption)
                    Spacer()
                    Button(appState.txt("重置默认布局", "Reset Layout")) {
                        appState.resetWorkspaceLayout()
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    // MARK: - 4. Software Updates Tab

    private var updatesTab: some View {
        let u = appState.updateStatus
        return Form {
            Section(appState.txt("版本状态", "Update Status")) {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .center, spacing: 10) {
                        statusIcon(for: u.status)
                            .font(.title2)
                            .frame(width: 30)

                        VStack(alignment: .leading, spacing: 2) {
                            Text(statusTitle(for: u))
                                .font(.headline)
                            Text(statusSubtitle(for: u))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        Spacer()
                        Text("v\(u.currentVersion)")
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(Color.secondary.opacity(0.14), in: Capsule())
                    }

                    if u.status == "downloading" || u.status == "downloaded" {
                        HStack(spacing: 8) {
                            ProgressView(value: min(100, max(0, u.progressPct)), total: 100)
                            Text("\(Int(u.progressPct.rounded()))%")
                                .font(.system(size: 11, design: .monospaced))
                                .foregroundStyle(.secondary)
                                .frame(width: 36, alignment: .trailing)
                        }
                    }

                    if u.status == "downloaded" && !u.sha256Actual.isEmpty {
                        HStack(spacing: 6) {
                            Image(systemName: "checkmark.shield.fill")
                                .foregroundStyle(u.sha256Verified ? .green : .secondary)
                            Text(u.sha256Verified ? appState.txt("SHA-256 校验通过", "SHA-256 Verified") : appState.txt("已计算 SHA-256", "SHA-256 Computed"))
                                .font(.caption)
                                .foregroundStyle(u.sha256Verified ? .green : .secondary)
                            Spacer()
                            Text(String(u.sha256Actual.prefix(16)) + "…")
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(.secondary)
                        }
                    }

                    HStack(spacing: 8) {
                        if u.status == "downloading" {
                            Button(appState.txt("取消下载", "Cancel Download")) {
                                Task { await appState.cancelUpdateDownload() }
                            }
                        } else if u.status == "downloaded" {
                            Button(appState.txt("打开安装包", "Open Installer")) {
                                Task { await appState.openDownloadedInstaller(revealOnly: false) }
                            }
                            .buttonStyle(.borderedProminent)
                            Button(appState.txt("在访达中显示", "Show in Finder")) {
                                Task { await appState.openDownloadedInstaller(revealOnly: true) }
                            }
                        } else if u.status == "available" && !u.assetName.isEmpty {
                            Button(appState.txt("立即下载安装包", "Download Installer")) {
                                Task { await appState.startUpdateDownload() }
                            }
                            .buttonStyle(.borderedProminent)
                        } else {
                            Button(appState.txt("立即检查更新", "Check for Updates")) {
                                Task { await appState.checkForUpdates(force: true) }
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(u.status == "checking")
                        }

                        Spacer()

                        Button(appState.txt("查看 GitHub Releases", "Release Notes")) {
                            appState.openReleasesPage()
                        }
                    }
                }
                .padding(.vertical, 2)
            }

            Section(appState.txt("自动更新开关", "Automatic Updates")) {
                Toggle(
                    isOn: Binding(
                        get: { appState.updateStatus.autoCheck },
                        set: { val in Task { await appState.setUpdaterToggle(key: "auto_check", value: val) } }
                    )
                ) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(appState.txt("自动检查更新", "Check automatically"))
                        Text(appState.txt("启动后按周期静默检查 GitHub Releases 新版本", "Silently check GitHub Releases on launch"))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Toggle(
                    isOn: Binding(
                        get: { appState.updateStatus.autoDownload },
                        set: { val in Task { await appState.setUpdaterToggle(key: "auto_download", value: val) } }
                    )
                ) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(appState.txt("自动下载更新", "Auto-download updates"))
                        Text(appState.txt("发现新版本时自动在后台下载安装包并完成 SHA-256 校验", "Download & verify new installers automatically in background"))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Toggle(
                    isOn: Binding(
                        get: { appState.updateStatus.includePrerelease },
                        set: { val in Task { await appState.setUpdaterToggle(key: "include_prerelease", value: val) } }
                    )
                ) {
                    Text(appState.txt("包含预发布版本（Beta / RC）", "Include pre-releases (Beta / RC)"))
                }
            }
        }
        .formStyle(.grouped)
    }

    @ViewBuilder
    private func statusIcon(for status: String) -> some View {
        switch status {
        case "checking":
            ProgressView().controlSize(.small)
        case "up_to_date":
            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
        case "available":
            Image(systemName: "arrow.down.circle.fill").foregroundStyle(Color.accentColor)
        case "downloading":
            Image(systemName: "arrow.down.circle").foregroundStyle(Color.accentColor)
        case "downloaded":
            Image(systemName: "checkmark.seal.fill").foregroundStyle(.green)
        case "error":
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
        default:
            Image(systemName: "arrow.triangle.2.circlepath.circle").foregroundStyle(.secondary)
        }
    }

    private func statusTitle(for u: UpdateSnapshot) -> String {
        switch u.status {
        case "checking": return appState.txt("正在检查更新…", "Checking for updates…")
        case "up_to_date": return appState.txt("当前已是最新版本", "VibeDoc is up to date")
        case "available": return appState.isEnglish ? "Update v\(u.latestVersion) available" : "发现新版本 v\(u.latestVersion)"
        case "downloading": return appState.isEnglish ? "Downloading v\(u.latestVersion)…" : "正在后台下载 v\(u.latestVersion)…"
        case "downloaded": return appState.isEnglish ? "v\(u.latestVersion) ready to install" : "v\(u.latestVersion) 已下载就绪"
        case "error": return appState.txt("更新检查或下载失败", "Update failed")
        default: return appState.txt("点击检查最新发行版本", "Check for latest release")
        }
    }

    private func statusSubtitle(for u: UpdateSnapshot) -> String {
        if u.status == "error" && !u.error.isEmpty {
            return u.error
        }
        if !u.assetName.isEmpty && (u.status == "available" || u.status == "downloading" || u.status == "downloaded") {
            let sizeStr = u.totalBytes > 0 ? ByteCountFormatter.string(fromByteCount: u.totalBytes, countStyle: .file) : ""
            return sizeStr.isEmpty ? u.assetName : "\(u.assetName) (\(sizeStr))"
        }
        return "\(u.platformLabel) · \(u.repo)"
    }

    // MARK: - 5. Shortcuts & About Tab

    private var shortcutsTab: some View {
        let rows: [(String, String)] = [
            (appState.txt("打开原生设置", "Open Settings"), "⌘,"),
            (appState.txt("命令面板 / 快速跳转", "Command Palette"), "⌘K"),
            (appState.txt("新建文档", "New Document"), "⌘N"),
            (appState.txt("打开本地项目文件夹", "Open Folder"), "⌘O"),
            (appState.txt("保存当前修改", "Save Changes"), "⌘S"),
            (appState.txt("展开 / 收起左侧目录栏", "Toggle Navigator"), "⌘B"),
            (appState.txt("展开 / 收起右侧检查器", "Toggle Inspector"), "⌘\\"),
            (appState.txt("专注阅读模式", "Focus Mode"), "⇧⌘F"),
            (appState.txt("切换工作区视图", "Switch Views"), "⌘1 – ⌘6"),
            (appState.txt("项目架构", "Project Map"), "⌘6"),
        ]

        return Form {
            Section(appState.txt("关于 VibeDoc", "About VibeDoc")) {
                HStack(spacing: 14) {
                    if let icon = NSApp.applicationIconImage {
                        Image(nsImage: icon)
                            .resizable()
                            .frame(width: 48, height: 48)
                    }
                    VStack(alignment: .leading, spacing: 3) {
                        Text("VibeDoc v\(backend.appVersion)")
                            .font(.headline)
                        Text("Designed for Human & AI · Native macOS SwiftUI Shell")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Text("Zero-Dependency Local Engine · GPL-3.0-only")
                            .font(.caption)
                            .foregroundStyle(.tertiary)
                    }
                    Spacer()
                }
                .padding(.vertical, 2)
            }

            Section(appState.txt("常用快捷键", "Keyboard Shortcuts")) {
                ForEach(rows, id: \.0) { label, key in
                    HStack {
                        Text(label)
                        Spacer()
                        Text(key)
                            .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 4))
                    }
                }
            }
        }
        .formStyle(.grouped)
    }
}
