// VibeDoc Native macOS SwiftUI Shell — WKWebView Bridge (WebViewContainer.swift)
// Hosts the shared VibeDoc workspace inside SwiftUI with zero double chrome,
// full native file-picker support, cache-busted reloads, and live two-way state sync.

import AppKit
import SwiftUI
import WebKit

struct WebViewContainer: NSViewRepresentable {
    let port: UInt16
    @ObservedObject var appState: VibeDocAppState

    func makeCoordinator() -> Coordinator {
        Coordinator(appState: appState)
    }

    func makeNSView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        let ucc = WKUserContentController()

        // Mark native SwiftUI shell before first paint so web topbar/menubar stay hidden cleanly
        let bootJS = """
        window.__VIBEDOC_NATIVE_APP__ = true;
        window.__VIBEDOC_SWIFTUI_SHELL__ = true;
        window.__VIBEDOC_NATIVE_CONFIRM__ = true;
        (function markSwiftUIShell() {
          if (document.documentElement) {
            document.documentElement.setAttribute('data-vibe-shell', 'swiftui');
          } else {
            document.addEventListener('DOMContentLoaded', function () {
              if (document.documentElement) {
                document.documentElement.setAttribute('data-vibe-shell', 'swiftui');
              }
            }, { once: true });
          }
        })();
        """
        let bootScript = WKUserScript(source: bootJS, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        ucc.addUserScript(bootScript)
        ucc.add(context.coordinator, name: "vibedocBridge")
        cfg.userContentController = ucc

        let webView = WKWebView(frame: .zero, configuration: cfg)
        webView.uiDelegate = context.coordinator
        webView.navigationDelegate = context.coordinator
        webView.setValue(false, forKey: "drawsBackground")

        appState.webView = webView
        context.coordinator.loadWorkspace(webView: webView, port: port, clearCache: true)
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {
        if context.coordinator.loadedPort != port && port > 0 {
            context.coordinator.loadWorkspace(webView: webView, port: port, clearCache: true)
        }
    }

    static func dismantleNSView(_ nsView: WKWebView, coordinator: Coordinator) {
        nsView.configuration.userContentController.removeScriptMessageHandler(forName: "vibedocBridge")
    }

    // MARK: - Coordinator

    final class Coordinator: NSObject, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
        let appState: VibeDocAppState
        var loadedPort: UInt16 = 0

        init(appState: VibeDocAppState) {
            self.appState = appState
        }

        func loadWorkspace(webView: WKWebView, port: UInt16, clearCache: Bool) {
            guard port > 0 else { return }
            loadedPort = port
            let ts = Int(Date().timeIntervalSince1970)
            guard let url = URL(string: "http://127.0.0.1:\(port)/?t=\(ts)") else { return }
            let req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15.0)

            if clearCache {
                let cacheTypes: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
                WKWebsiteDataStore.default().removeData(ofTypes: cacheTypes, modifiedSince: .distantPast) {
                    DispatchQueue.main.async {
                        webView.load(req)
                    }
                }
            } else {
                webView.load(req)
            }
        }

        private func isLocalVibeDocURL(_ url: URL?) -> Bool {
            guard let url = url else { return true }
            let scheme = (url.scheme ?? "").lowercased()
            if scheme == "about" || scheme == "blob" || scheme == "data" {
                return true
            }
            let host = (url.host ?? "").lowercased()
            return host == "127.0.0.1" || host == "localhost"
        }

        // MARK: WKScriptMessageHandler

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.name == "vibedocBridge",
                  let body = message.body as? [String: Any],
                  let kind = body["type"] as? String else {
                return
            }

            // Only the main UI served by this launcher can request privileged actions.
            if kind == "confirmAction" {
                let origin = message.frameInfo.securityOrigin
                guard message.frameInfo.isMainFrame, origin.protocol == "http",
                      origin.host == "127.0.0.1", let port = appState.backend?.serverPort,
                      port > 0, origin.port == Int(port) else { return }
            }

            Task { @MainActor in
                switch kind {
                case "state":
                    if let payload = body["payload"] as? [String: Any] {
                        appState.applyBridgeSnapshot(payload)
                    }
                case "openSettings":
                    let tabName = body["tab"] as? String ?? "general"
                    let tab = SettingsTab(rawValue: tabName) ?? .general
                    appState.openNativeSettings(tab: tab)
                case "confirmAction":
                    await handleNativeConfirmAction(body)
                default:
                    break
                }
            }
        }

        @MainActor
        private func resolveConfirmInWebView(requestId: String, result: [String: Any]) {
            guard let wv = appState.webView,
                  let idData = try? JSONSerialization.data(withJSONObject: [requestId]),
                  let idArr = String(data: idData, encoding: .utf8),
                  let resData = try? JSONSerialization.data(withJSONObject: result),
                  let resJson = String(data: resData, encoding: .utf8) else {
                return
            }
            let js = "window.VibeNativeShellBridge && window.VibeNativeShellBridge.resolveConfirm((\(idArr))[0], \(resJson));"
            wv.evaluateJavaScript(js, completionHandler: nil)
        }

        @MainActor
        private func handleNativeConfirmAction(_ body: [String: Any]) async {
            guard let requestId = body["requestId"] as? String, !requestId.isEmpty,
                  let route = body["route"] as? String,
                  let payload = body["payload"] as? [String: Any] else {
                return
            }
            guard BackendManager.confirmableRoutes.contains(route),
                  let backend = appState.backend else {
                resolveConfirmInWebView(requestId: requestId, result: [
                    "ok": false,
                    "status": 403,
                    "cancelled": false,
                    "data": [
                        "ok": false,
                        "error_code": "forbidden_confirm_route",
                        "error": "Unsupported native confirmation route",
                    ],
                ])
                return
            }

            let isEn = appState.isEnglish
            let alert = NSAlert()
            var confirmButton = isEn ? "Confirm" : "确认"
            var lines: [String] = []

            switch route {
            case "/api/review/proposals/decision":
                alert.alertStyle = .informational
                alert.messageText = isEn ? "Confirm Review Decision" : "确认记录人工审查决定"
                confirmButton = isEn ? "Confirm Decision" : "确认决定"
                let decision = payload["decision"] as? String ?? ""
                let pid = payload["proposal_id"] as? String ?? ""
                lines.append(isEn ? "Decision: \(decision)" : "决定：\(decision)")
                lines.append(isEn ? "Proposal: \(pid)" : "提案编号：\(pid)")
                if let reason = payload["reason"] as? String, !reason.isEmpty {
                    lines.append(isEn ? "Note: \(reason)" : "说明：\(reason)")
                }
            case "/api/review/proposals/apply":
                alert.alertStyle = .warning
                alert.messageText = isEn ? "Confirm Write to Disk" : "确认应用提案并写入磁盘"
                confirmButton = isEn ? "Confirm & Write" : "确认并写入"
                let pid = payload["proposal_id"] as? String ?? ""
                let rev = payload["revision"].map { "\($0)" } ?? ""
                lines.append(isEn ? "Proposal: \(pid) (rev \(rev))" : "提案编号：\(pid)（修订 \(rev)）")
            case "/api/review/authorizations":
                alert.alertStyle = .informational
                alert.messageText = isEn ? "Confirm Task Authorization" : "确认创建任务级授权"
                confirmButton = isEn ? "Create Authorization" : "确认创建授权"
                let title = payload["title"] as? String ?? ""
                let op = payload["operation"] as? String ?? "apply_in_scope"
                let paths = (payload["allowed_paths"] as? [String])?.joined(separator: ", ") ?? "*"
                lines.append(isEn ? "Title: \(title)" : "授权名称：\(title)")
                lines.append(isEn ? "Operation: \(op)" : "权限级别：\(op)")
                lines.append(isEn ? "Allowed Paths: \(paths)" : "允许路径：\(paths)")
            case "/api/review/authorizations/revoke":
                alert.alertStyle = .warning
                alert.messageText = isEn ? "Confirm Revoke Authorization" : "确认撤销任务级授权"
                confirmButton = isEn ? "Revoke" : "确认撤销"
                let aid = payload["auth_id"] as? String ?? ""
                lines.append(isEn ? "Authorization ID: \(aid)" : "授权编号：\(aid)")
            case "/api/workspace/git/action":
                alert.alertStyle = .warning
                let action = payload["action"] as? String ?? ""
                let names = ["stage": "暂存", "unstage": "取消暂存", "commit": "提交", "push": "推送", "pull": "快进拉取"]
                alert.messageText = isEn ? "Confirm Git \(action)" : "确认 Git \(names[action] ?? action)"
                let workspace = payload["workspace"] as? String ?? ""
                lines.append(workspace)
                if let paths = payload["paths"] as? [String] {
                    lines.append(paths.prefix(6).joined(separator: "\n"))
                    if paths.count > 6 { lines.append("… (\(paths.count))") }
                }
                if let message = payload["message"] as? String { lines.append(String(message.prefix(240))) }
                if action == "push" {
                    lines.append(isEn ? "Local commits will be sent to the configured upstream." : "本地提交将发送至已配置的上游分支。")
                }
            case "/api/lab/apply":
                alert.alertStyle = .warning
                alert.messageText = isEn ? "Confirm Write File (Collab Lab)" : "确认合并写入文件（协作 Lab）"
                confirmButton = isEn ? "Confirm & Write" : "确认并写入"
                let path = payload["path"] as? String ?? ""
                lines.append(isEn ? "Target File: \(path)" : "目标文件：\(path)")
            default:
                break
            }

            if route != "/api/workspace/git/action", let detail = body["detail"] as? String, !detail.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                lines.append("")
                lines.append(detail.trimmingCharacters(in: .whitespacesAndNewlines))
            }
            lines.append("")
            if route != "/api/workspace/git/action" {
                lines.append(isEn
                    ? "This action will be signed by the native VibeDoc desktop shell and recorded as human_ui."
                    : "确认后将由 VibeDoc 桌面壳使用本机内存密钥签发，并在审查历史中如实记录为人工确认 (human_ui)。")
            }

            alert.informativeText = lines.joined(separator: "\n")
            alert.addButton(withTitle: confirmButton)
            alert.addButton(withTitle: isEn ? "Cancel" : "取消")

            let choice = alert.runModal()
            guard choice == .alertFirstButtonReturn else {
                resolveConfirmInWebView(requestId: requestId, result: [
                    "ok": false,
                    "status": 0,
                    "cancelled": true,
                    "data": [
                        "ok": false,
                        "error_code": "cancelled",
                        "error": isEn ? "Cancelled by user" : "用户已取消操作",
                    ],
                ])
                return
            }

            let res = await backend.performConfirmedPost(route: route, body: payload)
            resolveConfirmInWebView(requestId: requestId, result: [
                "ok": res.ok,
                "status": res.status,
                "cancelled": false,
                "data": res.data,
            ])
        }

        // MARK: WKNavigationDelegate

        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
        ) {
            let isMainFrame = navigationAction.targetFrame?.isMainFrame ?? true
            if isMainFrame, let url = navigationAction.request.url, !isLocalVibeDocURL(url) {
                let scheme = (url.scheme ?? "").lowercased()
                if scheme == "http" || scheme == "https" || scheme == "mailto" {
                    NSWorkspace.shared.open(url)
                    decisionHandler(.cancel)
                    return
                }
            }
            decisionHandler(.allow)
        }

        // MARK: WKUIDelegate

        func webView(
            _ webView: WKWebView,
            createWebViewWith configuration: WKWebViewConfiguration,
            for navigationAction: WKNavigationAction,
            windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if let url = navigationAction.request.url {
                if !isLocalVibeDocURL(url) {
                    NSWorkspace.shared.open(url)
                } else {
                    webView.load(navigationAction.request)
                }
            }
            return nil
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptAlertPanelWithMessage message: String,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping () -> Void
        ) {
            let alert = NSAlert()
            alert.messageText = "VibeDoc"
            alert.informativeText = message
            alert.addButton(withTitle: "好")
            alert.runModal()
            completionHandler()
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptConfirmPanelWithMessage message: String,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping (Bool) -> Void
        ) {
            let alert = NSAlert()
            alert.messageText = "VibeDoc"
            alert.informativeText = message
            alert.addButton(withTitle: "确定")
            alert.addButton(withTitle: "取消")
            completionHandler(alert.runModal() == .alertFirstButtonReturn)
        }

        func webView(
            _ webView: WKWebView,
            runJavaScriptTextInputPanelWithPrompt prompt: String,
            defaultText: String?,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping (String?) -> Void
        ) {
            if prompt == "__VIBEDOC_PICK_FOLDER__" {
                let panel = NSOpenPanel()
                panel.canChooseFiles = false
                panel.canChooseDirectories = true
                panel.allowsMultipleSelection = false
                panel.prompt = "选择文件夹"
                panel.message = "请选择要使用 VibeDoc 阅读的项目或 Skills 文件夹"
                if let dir = defaultText, !dir.isEmpty {
                    var isDir: ObjCBool = false
                    if FileManager.default.fileExists(atPath: dir, isDirectory: &isDir), isDir.boolValue {
                        panel.directoryURL = URL(fileURLWithPath: dir)
                    }
                }
                if panel.runModal() == .OK, let picked = panel.url {
                    completionHandler(picked.path)
                } else {
                    completionHandler(nil)
                }
                return
            }

            let alert = NSAlert()
            alert.messageText = prompt
            alert.addButton(withTitle: "确定")
            alert.addButton(withTitle: "取消")
            let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
            input.stringValue = defaultText ?? ""
            alert.accessoryView = input
            alert.window.initialFirstResponder = input
            if alert.runModal() == .alertFirstButtonReturn {
                completionHandler(input.stringValue)
            } else {
                completionHandler(nil)
            }
        }

        func webView(
            _ webView: WKWebView,
            runOpenPanelWith parameters: WKOpenPanelParameters,
            initiatedByFrame frame: WKFrameInfo,
            completionHandler: @escaping ([URL]?) -> Void
        ) {
            let panel = NSOpenPanel()
            panel.canChooseFiles = true
            panel.canChooseDirectories = parameters.allowsDirectories
            panel.allowsMultipleSelection = parameters.allowsMultipleSelection
            if panel.runModal() == .OK {
                completionHandler(panel.urls)
            } else {
                completionHandler(nil)
            }
        }
    }
}
