// VibeDoc Native macOS SwiftUI Shell — Local Python Backend Lifecycle Manager (BackendManager.swift)
// Supports both:
// 1. Standalone packaged .app (Resources/app + bundled Resources/python/bin/python3)
// 2. Repo dev workspace (.app sibling app.py + system Python + file-watch hot reload)

import Darwin
import Foundation
import Security
import SwiftUI

enum BackendPhase: Equatable {
    case starting
    case ready(port: UInt16)
    case failed(title: String, detail: String)
}

@MainActor
final class BackendManager: ObservableObject {
    @Published private(set) var phase: BackendPhase = .starting
    @Published private(set) var serverPort: UInt16 = 0
    @Published private(set) var appVersion: String = "0.9.0-preview.20"
    @Published private(set) var isPackagedMode: Bool = false
    @Published private(set) var usingBundledPython: Bool = false

    var onDevFilesChanged: (() -> Void)?

    private var appDir: String = ""
    private var serverProcess: Process?
    private var stderrPipe: Pipe?
    private var stderrLog: String = ""
    private var confirmSecret: String = ""
    private var watchTimer: Timer?
    private var lastMaxMtime: Double = 0
    private var lastAppPyMtime: Double = 0
    private var isStopping: Bool = false

    private let preferredPort: UInt16 = 8765

    static let confirmableRoutes: Set<String> = [
        "/api/review/proposals/decision",
        "/api/review/proposals/apply",
        "/api/review/authorizations",
        "/api/review/authorizations/revoke",
        "/api/workspace/git/action",
        "/api/lab/apply",
    ]

    private static func generateConfirmSecret() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        if status != errSecSuccess {
            var rng = SystemRandomNumberGenerator()
            for idx in bytes.indices {
                bytes[idx] = UInt8.random(in: 0...255, using: &rng)
            }
        }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }

    private let watchedFiles: [String] = [
        "app.py",
        "core/agent_runner.py",
        "core/arch_engine.py",
        "core/backlog.py",
        "core/candidate_tests.py",
        "core/collab.py",
        "core/content_adapters.py",
        "core/flowchart_blueprint.py",
        "core/languages.py",
        "core/parser.py",
        "core/pbmc_reference.py",
        "core/platform_utils.py",
        "core/project.py",
        "core/git_snapshot.py",
        "core/git_impact.py",
        "core/git_changes.py",
        "core/git_tasks.py",
        "core/git_history_view.py",
        "core/git_operations.py",
        "core/project_map.py",
        "core/map_layout.py",
        "core/map_rules.py",
        "core/mcp_server.py",
        "core/protocol_import.py",
        "core/qc_preview.py",
        "core/remote_ssh.py",
        "core/review_crossfile.py",
        "core/review_impact.py",
        "core/review_architecture.py",
        "core/review_merge.py",
        "core/review_service.py",
        "core/review_store.py",
        "core/updater.py",
        "core/watcher.py",
        "core/workspace_collab.py",
        "ui/index.html",
        "ui/tokens.css",
        "ui/style.css",
        "ui/layout.css",
        "ui/review-compare.css",
        "ui/review-impact.css",
        "ui/review-architecture.css",
        "ui/review.css",
        "ui/module-graph.css",
        "ui/map-canvas.css",
        "ui/map-diff.css",
        "ui/map-heat.css",
        "ui/map-health.css",
        "ui/map-health-trend.css",
        "ui/map-regression.css",
        "ui/map-architecture.css",
        "ui/map-timeline.css",
        "ui/map-git.css",
        "ui/git-history-view.css",
        "ui/git-operations.css",
        "ui/git-content-diff.css",
        "ui/git-workbench.css",
        "ui/project-map.css",
        "ui/map-rules.css",
        "ui/flowchart-studio.css",
        "ui/remote-ssh.css",
        "ui/icons.js",
        "ui/themes.js",
        "ui/theme-studio.js",
        "ui/renderers.js",
        "ui/content-index.js",
        "ui/content-nav.js",
        "ui/content-nav.css",
        "ui/table-explorer.js",
        "ui/table-explorer.css",
        "ui/flowchart-studio.js",
        "ui/review-compare.js",
        "ui/review-impact.js",
        "ui/map-rules.js",
        "ui/map-rules-view.js",
        "ui/review-architecture.js",
        "ui/review.js",
        "ui/module-graph.js",
        "ui/map-canvas.js",
        "ui/map-diff.js",
        "ui/map-layout.js",
        "ui/map-heat.js",
        "ui/map-health.js",
        "ui/map-health-view.js",
        "ui/map-health-trend.js",
        "ui/map-regressions.js",
        "ui/map-regression-view.js",
        "ui/map-regression-monitor.js",
        "ui/map-trend-series.js",
        "ui/map-health-trend-view.js",
        "ui/map-architecture.js",
        "ui/map-timeline.js",
        "ui/map-architecture-view.js",
        "ui/map-git.js",
        "ui/git-history-view.js",
        "ui/git-operations.js",
        "ui/git-content-diff.js",
        "ui/git-workbench.js",
        "ui/project-map.js",
        "ui/backlog.js",
        "ui/guide.js",
        "ui/lab.js",
        "ui/layout.js",
        "ui/updater.js",
        "ui/protocol-import.js",
        "ui/remote-ssh.js",
        "ui/command-palette.js",
        "ui/settings-menu.js",
        "ui/desktop-ux.js",
        "ui/main.js",
        "ui/icon.png",
    ]

    init() {
        resolveAppDirectory()
        loadVersion()
    }

    private func resolveAppDirectory() {
        let fm = FileManager.default
        if let resPath = Bundle.main.resourcePath {
            let bundledApp = (resPath as NSString).appendingPathComponent("app")
            let bundledEntry = (bundledApp as NSString).appendingPathComponent("app.py")
            if fm.fileExists(atPath: bundledEntry) {
                appDir = bundledApp
                isPackagedMode = true
                return
            }
        }
        let bundlePath = Bundle.main.bundlePath
        appDir = (bundlePath as NSString).deletingLastPathComponent
        isPackagedMode = false
    }

    private func loadVersion() {
        let vPath = (appDir as NSString).appendingPathComponent("VERSION")
        if let raw = try? String(contentsOfFile: vPath, encoding: .utf8) {
            let clean = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if !clean.isEmpty {
                appVersion = clean
                return
            }
        }
        for key in ["VibeDocVersion", "CFBundleShortVersionString"] {
            if let infoVer = Bundle.main.object(forInfoDictionaryKey: key) as? String, !infoVer.isEmpty {
                appVersion = infoVer
                return
            }
        }
    }

    private func resolvePythonExecutable() -> String? {
        let fm = FileManager.default
        if let resPath = Bundle.main.resourcePath {
            let bundled = [
                (resPath as NSString).appendingPathComponent("python/bin/python3"),
                (resPath as NSString).appendingPathComponent("python/bin/python3.12"),
            ]
            for cand in bundled where fm.isExecutableFile(atPath: cand) {
                usingBundledPython = true
                return cand
            }
        }
        usingBundledPython = false
        let systemCandidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ]
        for cand in systemCandidates where fm.isExecutableFile(atPath: cand) {
            return cand
        }
        return nil
    }

    private static func bindLoopbackPort(_ port: UInt16) -> UInt16 {
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return 0 }
        defer { Darwin.close(fd) }

        var reuse: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr = in_addr(s_addr: INADDR_LOOPBACK.bigEndian)
        addr.sin_port = port.bigEndian

        let bindRes = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.bind(fd, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindRes == 0 else { return 0 }

        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        var outAddr = sockaddr_in()
        let nameRes = withUnsafeMutablePointer(to: &outAddr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.getsockname(fd, sockPtr, &len)
            }
        }
        guard nameRes == 0 else { return port }
        return UInt16(bigEndian: outAddr.sin_port)
    }

    private func pickAvailablePort() -> UInt16 {
        let preferred = Self.bindLoopbackPort(preferredPort)
        if preferred > 0 { return preferred }
        let ephemeral = Self.bindLoopbackPort(0)
        return ephemeral > 0 ? ephemeral : preferredPort
    }

    func start() {
        isStopping = false
        stopBackendProcess()
        phase = .starting

        let appPy = (appDir as NSString).appendingPathComponent("app.py")
        guard FileManager.default.fileExists(atPath: appPy) else {
            phase = .failed(
                title: "未找到 VibeDoc 后端入口 (app.py)",
                detail: "期望路径：\(appPy)\n\n请重新下载完整的 VibeDoc 应用包。"
            )
            return
        }

        guard let pythonExe = resolvePythonExecutable() else {
            phase = .failed(
                title: "未找到可用的 Python 3 运行时",
                detail: "独立安装包应内置 Python 运行时；若为开发模式，请安装 Python 3.9+（Homebrew 或 Apple Command Line Tools）。"
            )
            return
        }

        let port = pickAvailablePort()
        serverPort = port
        stderrLog = ""
        let secret = Self.generateConfirmSecret()
        confirmSecret = secret

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pythonExe)
        proc.currentDirectoryURL = URL(fileURLWithPath: appDir)
        proc.arguments = [
            appPy,
            "--no-window",
            "--port", String(port),
            "--parent-pid", String(getpid()),
            "--confirm-secret-stdin",
        ]

        var env = ProcessInfo.processInfo.environment
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if usingBundledPython {
            env["PYTHONNOUSERSITE"] = "1"
            env.removeValue(forKey: "PYTHONHOME")
            env.removeValue(forKey: "PYTHONPATH")
        }
        if isPackagedMode {
            env["VIBEDOC_PACKAGED"] = "1"
        }
        proc.environment = env
        let stdinPipe = Pipe()
        proc.standardInput = stdinPipe
        proc.standardOutput = FileHandle.nullDevice

        let pipe = Pipe()
        proc.standardError = pipe
        stderrPipe = pipe

        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            guard let text = String(data: data, encoding: .utf8) else { return }
            Task { @MainActor [weak self] in
                guard let self = self else { return }
                self.stderrLog.append(text)
                if self.stderrLog.count > 4000 {
                    self.stderrLog = String(self.stderrLog.suffix(4000))
                }
            }
        }

        do {
            try proc.run()
            serverProcess = proc
            let secretLine = Data("CONFIRM_SECRET=\(secret)\n".utf8)
            try? stdinPipe.fileHandleForWriting.write(contentsOf: secretLine)
            try? stdinPipe.fileHandleForWriting.close()
        } catch {
            try? stdinPipe.fileHandleForWriting.close()
            confirmSecret = ""
            phase = .failed(
                title: "启动 VibeDoc 本地服务失败",
                detail: error.localizedDescription
            )
            return
        }

        Task { [weak self] in
            await self?.pollUntilHealthy(port: port, process: proc)
        }

        if !isPackagedMode {
            startDevWatcher()
        }
    }

    private func pollUntilHealthy(port: UInt16, process: Process) async {
        guard let healthURL = URL(string: "http://127.0.0.1:\(port)/api/health") else { return }

        let request = URLRequest(url: healthURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 1)
        for _ in 0..<60 {
            guard !isStopping, serverProcess === process else { return }
            if !process.isRunning {
                let tail = stderrLog.isEmpty ? "后台进程提前退出。" : stderrLog
                phase = .failed(title: "VibeDoc 本地服务启动异常", detail: tail)
                return
            }
            do {
                let (data, resp) = try await URLSession.shared.data(for: request)
                guard !isStopping, serverProcess === process else { return }
                // An older launcher may still be shutting down on the preferred port.
                if let http = resp as? HTTPURLResponse, http.statusCode == 200,
                   let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                   obj["ok"] as? Bool == true, obj["pid"] as? Int == Int(process.processIdentifier),
                   let ver = obj["version"] as? String, !ver.isEmpty {
                    appVersion = ver
                    phase = .ready(port: port)
                    return
                }
            } catch {
                // Retry until server binds
            }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }

        guard !isStopping, serverProcess === process else { return }
        let tail = stderrLog.isEmpty ? "等待本地服务就绪超时（http://127.0.0.1:\(port)）。" : stderrLog
        phase = .failed(title: "VibeDoc 本地服务未响应", detail: tail)
    }

    func shutdown() {
        isStopping = true
        watchTimer?.invalidate()
        watchTimer = nil
        stopBackendProcess()
    }

    private func stopBackendProcess() {
        confirmSecret = ""
        stderrPipe?.fileHandleForReading.readabilityHandler = nil
        stderrPipe = nil

        guard let proc = serverProcess else { return }
        serverProcess = nil
        if proc.isRunning {
            let pid = proc.processIdentifier
            proc.terminate()
            let deadline = Date().addingTimeInterval(0.6)
            while proc.isRunning && Date() < deadline {
                usleep(20_000)
            }
            if proc.isRunning && pid > 0 {
                Darwin.kill(pid, SIGKILL)
            }
        }
    }

    // MARK: - Dev Workspace File Watcher

    private func mtime(for relPath: String) -> Double {
        let full = (appDir as NSString).appendingPathComponent(relPath)
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: full),
              let date = attrs[.modificationDate] as? Date else {
            return 0
        }
        return date.timeIntervalSince1970
    }

    private func computeWatchedMtime() -> Double {
        watchedFiles.reduce(0.0) { max($0, mtime(for: $1)) }
    }

    private func computePythonMtime() -> Double {
        watchedFiles
            .filter { $0.hasSuffix(".py") }
            .reduce(0.0) { max($0, mtime(for: $1)) }
    }

    private func startDevWatcher() {
        watchTimer?.invalidate()
        lastMaxMtime = computeWatchedMtime()
        lastAppPyMtime = computePythonMtime()

        watchTimer = Timer.scheduledTimer(withTimeInterval: 1.2, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self = self, !self.isStopping else { return }
                let curMax = self.computeWatchedMtime()
                let curPy = self.computePythonMtime()
                if curPy > self.lastAppPyMtime + 0.001 {
                    self.lastAppPyMtime = curPy
                    self.lastMaxMtime = curMax
                    self.start()
                } else if curMax > self.lastMaxMtime + 0.001 {
                    self.lastMaxMtime = curMax
                    self.onDevFilesChanged?()
                }
            }
        }
    }

    // MARK: - Authenticated Native Human Confirmation POST

    func performConfirmedPost(route: String, body: [String: Any]) async -> (ok: Bool, status: Int, data: [String: Any]) {
        guard Self.confirmableRoutes.contains(route) else {
            return (false, 403, ["ok": false, "error_code": "forbidden_confirm_route", "error": "Unsupported route"])
        }
        guard serverPort > 0, !confirmSecret.isEmpty,
              let url = URL(string: "http://127.0.0.1:\(serverPort)\(route)") else {
            return (false, 0, ["ok": false, "error_code": "backend_unavailable", "error": "Local backend unavailable"])
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: route == "/api/workspace/git/action" ? 120 : 30)
        req.httpMethod = "POST"
        req.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        req.setValue(confirmSecret, forHTTPHeaderField: "X-VibeDoc-Confirm-Secret")
        guard let encoded = try? JSONSerialization.data(withJSONObject: body) else {
            return (false, 400, ["ok": false, "error_code": "invalid_payload", "error": "Invalid JSON payload"])
        }
        req.httpBody = encoded

        do {
            let (raw, resp) = try await URLSession.shared.data(for: req)
            let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
            let parsed = (try? JSONSerialization.jsonObject(with: raw) as? [String: Any]) ?? [:]
            return (status >= 200 && status < 300, status, parsed)
        } catch {
            return (false, 0, ["ok": false, "error_code": "network_error", "error": error.localizedDescription])
        }
    }

    // MARK: - Local REST Helper for Native Settings & Updater

    func requestUpdateAPI(path: String, method: String, body: [String: Any]? = nil) async -> [String: Any]? {
        guard serverPort > 0, let url = URL(string: "http://127.0.0.1:\(serverPort)\(path)") else {
            return nil
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15.0)
        req.httpMethod = method
        if let body = body {
            req.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            return try JSONSerialization.jsonObject(with: data) as? [String: Any]
        } catch {
            return nil
        }
    }
}
