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
                default:
                    break
                }
            }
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
