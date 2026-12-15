// VibeDoc Native macOS SwiftUI Shell — Synchronized App State (AppState.swift)
// Maintains live two-way state between the SwiftUI chrome (toolbar, menus, native Settings)
// and the embedded VibeDoc workspace (WKWebView + local Python backend).

import AppKit
import Combine
import Foundation
import SwiftUI
import WebKit

enum WorkspaceMode: String, CaseIterable, Identifiable {
    case blocks
    case flowchart
    case raw
    case review
    case lab
    case project

    var id: String { rawValue }

    func label(isEnglish: Bool) -> String {
        switch self {
        case .blocks: return isEnglish ? "Blocks" : "架构渲染"
        case .flowchart: return isEnglish ? "Flowchart" : "流程图"
        case .raw: return isEnglish ? "Source" : "源码"
        case .review: return isEnglish ? "Review" : "变更审查"
        case .lab: return isEnglish ? "Collab Lab" : "协作 Lab"
        case .project: return isEnglish ? "Project Map" : "项目架构"
        }
    }

    var symbolName: String {
        switch self {
        case .blocks: return "square.grid.2x2"
        case .flowchart: return "point.3.connected.trianglepath.dotted"
        case .raw: return "doc.plaintext"
        case .review: return "checkmark.shield"
        case .lab: return "flask"
        case .project: return "square.3.layers.3d"
        }
    }
}

struct ThemeOption: Identifiable, Equatable {
    let id: String
    let name: String
    let mode: String
    let isCustom: Bool
}

struct UpdateSnapshot: Equatable {
    var status: String = "idle"
    var currentVersion: String = "0.9.0-preview.20"
    var latestVersion: String = ""
    var hasUpdate: Bool = false
    var isSkipped: Bool = false
    var noReleasesYet: Bool = false
    var repo: String = "Qinzi27/VibeDoc"
    var releasesUrl: String = "https://github.com/Qinzi27/VibeDoc/releases"
    var platformLabel: String = "macOS"
    var autoCheck: Bool = true
    var autoDownload: Bool = true
    var includePrerelease: Bool = false
    var assetName: String = ""
    var assetSize: Int64 = 0
    var downloadedBytes: Int64 = 0
    var totalBytes: Int64 = 0
    var progressPct: Double = 0
    var speedBps: Int64 = 0
    var sha256Verified: Bool = false
    var sha256Actual: String = ""
    var releaseBody: String = ""
    var error: String = ""

    var showsToolbarPill: Bool {
        (status == "available" && !isSkipped) || status == "downloading" || status == "downloaded"
    }

    static func parse(from dict: [String: Any]) -> UpdateSnapshot {
        var snap = UpdateSnapshot()
        snap.status = dict["status"] as? String ?? "idle"
        snap.currentVersion = dict["current_version"] as? String ?? "0.9.0-preview.20"
        snap.latestVersion = dict["latest_version"] as? String ?? ""
        snap.hasUpdate = dict["has_update"] as? Bool ?? false
        snap.isSkipped = dict["is_skipped"] as? Bool ?? false
        snap.noReleasesYet = dict["no_releases_yet"] as? Bool ?? false
        snap.repo = dict["repo"] as? String ?? snap.repo
        snap.releasesUrl = dict["releases_url"] as? String ?? snap.releasesUrl
        snap.error = dict["error"] as? String ?? ""

        if let plat = dict["platform"] as? [String: Any] {
            snap.platformLabel = plat["label"] as? String ?? "macOS"
        }
        if let settings = dict["settings"] as? [String: Any] {
            snap.autoCheck = settings["auto_check"] as? Bool ?? true
            snap.autoDownload = settings["auto_download"] as? Bool ?? true
            snap.includePrerelease = settings["include_prerelease"] as? Bool ?? false
        }
        if let rel = dict["release"] as? [String: Any] {
            snap.releaseBody = rel["body"] as? String ?? ""
        }
        if let asset = dict["asset"] as? [String: Any] {
            snap.assetName = asset["name"] as? String ?? ""
            snap.assetSize = (asset["size"] as? NSNumber)?.int64Value ?? 0
        }
        if let dl = dict["download"] as? [String: Any] {
            snap.downloadedBytes = (dl["downloaded_bytes"] as? NSNumber)?.int64Value ?? 0
            snap.totalBytes = (dl["total_bytes"] as? NSNumber)?.int64Value ?? 0
            snap.progressPct = (dl["progress_pct"] as? NSNumber)?.doubleValue ?? 0
            snap.speedBps = (dl["speed_bps"] as? NSNumber)?.int64Value ?? 0
            snap.sha256Verified = dl["sha256_verified"] as? Bool ?? false
            snap.sha256Actual = dl["sha256_actual"] as? String ?? ""
            if snap.assetName.isEmpty {
                snap.assetName = dl["filename"] as? String ?? ""
            }
        }
        return snap
    }
}

enum SettingsTab: String, CaseIterable, Identifiable {
    case general
    case appearance
    case editor
    case updates
    case shortcuts

    var id: String { rawValue }
}

@MainActor
final class VibeDocAppState: ObservableObject {
    @Published var currentFile: String = ""
    @Published var isDirty: Bool = false
    @Published var activeMode: WorkspaceMode = .blocks
    @Published var leftSidebarOpen: Bool = true
    @Published var leftView: String = "files"
    @Published var rightInspectorOpen: Bool = false
    @Published var rightInspectorTab: String = "backlog"
    @Published var rightInspectorFloating: Bool = false
    @Published var backlogCount: Int = 0
    @Published var colorMode: String = "light"
    @Published var themeId: String = "vibedoc-light"
    @Published var themes: [ThemeOption] = [
        ThemeOption(id: "vibedoc-light", name: "VibeDoc 晴空浅色", mode: "light", isCustom: false),
        ThemeOption(id: "vibedoc-dark", name: "VibeDoc 曜石深色", mode: "dark", isCustom: false),
    ]
    @Published var lang: String = "zh"
    @Published var blockEditMode: String = "inline"
    @Published var hoverTooltipEnabled: Bool = false
    @Published var workspaceName: String = "VibeDoc"
    @Published var workspacePath: String = ""
    @Published var fileCount: Int = 0
    @Published var selectedSettingsTab: SettingsTab = .general
    @Published var updateStatus: UpdateSnapshot = UpdateSnapshot()
    @Published var webPageReady: Bool = false

    weak var webView: WKWebView?
    weak var backend: BackendManager?
    var openSettingsHandler: (() -> Void)?

    private var updatePollTimer: Timer?

    var isEnglish: Bool { lang == "en" }

    var preferredColorScheme: ColorScheme {
        colorMode == "dark" ? .dark : .light
    }

    var currentFileName: String {
        if currentFile.isEmpty { return "VibeDoc" }
        return (currentFile as NSString).lastPathComponent
    }

    var currentFolderHint: String {
        let dir = (currentFile as NSString).deletingLastPathComponent
        return dir.isEmpty ? workspaceName : dir
    }

    func txt(_ zh: String, _ en: String) -> String {
        isEnglish ? en : zh
    }

    func applyBridgeSnapshot(_ payload: [String: Any]) {
        if let file = payload["currentFile"] as? String { currentFile = file }
        if let dirty = payload["isDirty"] as? Bool { isDirty = dirty }
        if let modeStr = payload["activeMode"] as? String, let mode = WorkspaceMode(rawValue: modeStr) {
            activeMode = mode
        }
        if let leftOpen = payload["leftOpen"] as? Bool { leftSidebarOpen = leftOpen }
        if let lv = payload["leftView"] as? String { leftView = lv }
        if let rightOpen = payload["rightOpen"] as? Bool { rightInspectorOpen = rightOpen }
        if let rTab = payload["rightTab"] as? String { rightInspectorTab = rTab }
        if let rFloat = payload["rightFloating"] as? Bool { rightInspectorFloating = rFloat }
        if let bCount = payload["backlogCount"] as? Int { backlogCount = bCount }
        if let mode = payload["colorMode"] as? String {
            let changed = (colorMode != mode)
            colorMode = mode
            if changed {
                applySystemAppearance(mode)
            }
        }
        if let tid = payload["themeId"] as? String { themeId = tid }
        if let rawThemes = payload["themes"] as? [[String: Any]] {
            let parsed = rawThemes.compactMap { item -> ThemeOption? in
                guard let id = item["id"] as? String, let name = item["name"] as? String else { return nil }
                return ThemeOption(
                    id: id,
                    name: name,
                    mode: item["mode"] as? String ?? "light",
                    isCustom: item["custom"] as? Bool ?? false
                )
            }
            if !parsed.isEmpty {
                themes = parsed
            }
        }
        if let lg = payload["lang"] as? String { lang = lg }
        if let editM = payload["blockEditMode"] as? String { blockEditMode = editM }
        if let tip = payload["hoverTooltipEnabled"] as? Bool { hoverTooltipEnabled = tip }
        if let wsName = payload["workspaceName"] as? String { workspaceName = wsName }
        if let wsPath = payload["workspacePath"] as? String { workspacePath = wsPath }
        if let fc = payload["fileCount"] as? Int { fileCount = fc }
        if let upd = payload["updateStatus"] as? [String: Any] {
            updateStatus = UpdateSnapshot.parse(from: upd)
            syncUpdatePolling()
        }
        webPageReady = true
    }

    func applySystemAppearance(_ mode: String) {
        let name: NSAppearance.Name = (mode == "dark") ? .darkAqua : .aqua
        NSApp.appearance = NSAppearance(named: name)
    }

    // MARK: - Dispatch Actions to Embedded Web Workspace

    func evalJS(_ script: String) {
        guard let webView = webView else { return }
        webView.evaluateJavaScript(script, completionHandler: nil)
    }

    private func jsEscape(_ value: String) -> String {
        value
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "'", with: "\\'")
            .replacingOccurrences(of: "\n", with: "\\n")
    }

    func execMenuAction(_ actionId: String) {
        if actionId == "file:settings" {
            openNativeSettings(tab: .general)
            return
        }
        if actionId == "file:check-updates" || actionId == "help:updates" {
            openNativeSettings(tab: .updates)
            Task { await checkForUpdates(force: true) }
            return
        }
        if actionId == "view:appearance-settings" {
            openNativeSettings(tab: .appearance)
            return
        }
        if actionId == "help:shortcuts" || actionId == "help:about" {
            openNativeSettings(tab: .shortcuts)
            return
        }
        let esc = jsEscape(actionId)
        evalJS("window.VibeMenuBar && window.VibeMenuBar.execAction('\(esc)');")
    }

    func setWorkspaceMode(_ mode: WorkspaceMode) {
        activeMode = mode
        execMenuAction("view:\(mode.rawValue)")
    }

    func toggleLeftSidebar() {
        evalJS("window.VibeLayout && window.VibeLayout.toggleLeft();")
    }

    func setLeftView(_ view: String) {
        leftView = view
        evalJS("window.VibeLayout && window.VibeLayout.setLeftView('\(jsEscape(view))');")
    }

    func toggleRightInspector(tab: String? = nil) {
        if let tab = tab {
            evalJS("window.VibeLayout && window.VibeLayout.toggleRightPanel('\(jsEscape(tab))');")
        } else {
            evalJS("window.VibeLayout && window.VibeLayout.toggleRightPanel();")
        }
    }

    func setRightFloating(_ floating: Bool) {
        rightInspectorFloating = floating
        evalJS("window.VibeLayout && window.VibeLayout.setRightFloating(\(floating ? "true" : "false"));")
    }

    func resetWorkspaceLayout() {
        evalJS("window.VibeLayout && window.VibeLayout.resetLayout && window.VibeLayout.resetLayout();")
    }

    func toggleColorMode() {
        evalJS("window.VibeThemeRegistry && window.VibeThemeRegistry.toggleMode();")
    }

    func applyTheme(_ id: String) {
        themeId = id
        let esc = jsEscape(id)
        evalJS("if (window.VibeThemeRegistry) { window.VibeThemeRegistry.apply('\(esc)'); var s = document.getElementById('theme-select'); if (s) s.value = '\(esc)'; }")
    }

    func setLanguage(_ newLang: String) {
        lang = newLang
        let esc = jsEscape(newLang)
        evalJS("var s = document.getElementById('lang-select'); if (s && s.value !== '\(esc)') { s.value = '\(esc)'; s.dispatchEvent(new Event('change')); }")
    }

    func setBlockEditMode(_ mode: String) {
        blockEditMode = mode
        let esc = jsEscape(mode)
        evalJS("var s = document.getElementById('block-edit-mode'); if (s && s.value !== '\(esc)') { s.value = '\(esc)'; s.dispatchEvent(new Event('change')); }")
    }

    func setHoverTooltip(_ enabled: Bool) {
        if hoverTooltipEnabled == enabled { return }
        hoverTooltipEnabled = enabled
        evalJS("var b = document.getElementById('btn-toggle-tooltip'); if (b) b.click();")
    }

    func openCommandPalette() {
        evalJS("window.VibeCommandPalette && window.VibeCommandPalette.toggle();")
    }

    func openNativeSettings(tab: SettingsTab? = nil) {
        if let tab = tab {
            selectedSettingsTab = tab
        }
        if selectedSettingsTab == .updates {
            Task { await refreshUpdateStatus() }
        }
        NSApp.activate(ignoringOtherApps: true)
        if let openSettingsHandler = openSettingsHandler {
            openSettingsHandler()
        } else if #available(macOS 14.0, *) {
            NSApp.sendAction(Selector(("showSettingsWindow:")), to: nil, from: nil)
        } else {
            NSApp.sendAction(Selector(("showPreferencesWindow:")), to: nil, from: nil)
        }
    }

    func reloadWebView(clearCache: Bool = true) {
        guard let webView = webView, let backend = backend, backend.serverPort > 0 else { return }
        let ts = Int(Date().timeIntervalSince1970)
        guard let url = URL(string: "http://127.0.0.1:\(backend.serverPort)/?t=\(ts)") else { return }
        let req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15.0)

        if clearCache {
            let cacheTypes: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
            WKWebsiteDataStore.default().removeData(ofTypes: cacheTypes, modifiedSince: .distantPast) {
                Task { @MainActor in
                    webView.load(req)
                }
            }
        } else {
            webView.load(req)
        }
    }

    // MARK: - Native Updater API Bridge

    func refreshUpdateStatus() async {
        guard let backend = backend, let dict = await backend.requestUpdateAPI(path: "/api/update/status", method: "GET") else {
            return
        }
        updateStatus = UpdateSnapshot.parse(from: dict)
        syncUpdatePolling()
    }

    func setUpdaterToggle(key: String, value: Bool) async {
        // Optimistic update for responsive native macOS toggle feel
        if key == "auto_check" { updateStatus.autoCheck = value }
        if key == "auto_download" { updateStatus.autoDownload = value }
        if key == "include_prerelease" { updateStatus.includePrerelease = value }

        guard let backend = backend,
              let dict = await backend.requestUpdateAPI(path: "/api/update/settings", method: "POST", body: [key: value]) else {
            return
        }
        updateStatus = UpdateSnapshot.parse(from: dict)
        syncUpdatePolling()
        // Keep embedded web UI (status bar / prefs popover) in sync
        evalJS("window.VibeUpdater && window.VibeUpdater.refreshStatus && window.VibeUpdater.refreshStatus();")
    }

    func checkForUpdates(force: Bool = true) async {
        guard let backend = backend,
              let dict = await backend.requestUpdateAPI(
                path: "/api/update/check",
                method: "POST",
                body: ["force": force, "async": true, "trigger_auto_download": true]
              ) else {
            return
        }
        updateStatus = UpdateSnapshot.parse(from: dict)
        syncUpdatePolling()
        evalJS("window.VibeUpdater && window.VibeUpdater.refreshStatus && window.VibeUpdater.refreshStatus();")
    }

    func startUpdateDownload() async {
        guard let backend = backend,
              let dict = await backend.requestUpdateAPI(path: "/api/update/download", method: "POST", body: ["async": true]) else {
            return
        }
        updateStatus = UpdateSnapshot.parse(from: dict)
        syncUpdatePolling()
        evalJS("window.VibeUpdater && window.VibeUpdater.refreshStatus && window.VibeUpdater.refreshStatus();")
    }

    func cancelUpdateDownload() async {
        guard let backend = backend,
              let dict = await backend.requestUpdateAPI(path: "/api/update/cancel", method: "POST", body: [:]) else {
            return
        }
        updateStatus = UpdateSnapshot.parse(from: dict)
        syncUpdatePolling()
        evalJS("window.VibeUpdater && window.VibeUpdater.refreshStatus && window.VibeUpdater.refreshStatus();")
    }

    func openDownloadedInstaller(revealOnly: Bool) async {
        guard let backend = backend else { return }
        _ = await backend.requestUpdateAPI(path: "/api/update/open", method: "POST", body: ["reveal": revealOnly])
    }

    func openReleasesPage() {
        guard let url = URL(string: updateStatus.releasesUrl) else { return }
        NSWorkspace.shared.open(url)
    }

    private func syncUpdatePolling() {
        let active = updateStatus.status == "checking" || updateStatus.status == "downloading"
        if active && updatePollTimer == nil {
            updatePollTimer = Timer.scheduledTimer(withTimeInterval: 0.7, repeats: true) { [weak self] _ in
                Task { @MainActor [weak self] in
                    await self?.refreshUpdateStatus()
                }
            }
        } else if !active, let timer = updatePollTimer {
            timer.invalidate()
            updatePollTimer = nil
        }
    }
}
