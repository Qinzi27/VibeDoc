using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace VibeDocLauncher
{
    internal sealed class MainForm : Form
    {
        private const int PreferredPort = 8765;
        private const string WindowTitle = "VibeDoc · 多语言架构渲染编辑器";
        private const string WebView2DownloadUrl = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";

        private static readonly HttpClient HealthClient = new HttpClient
        {
            Timeout = TimeSpan.FromSeconds(2)
        };

        private readonly ChildProcessJob _childJob = new ChildProcessJob();
        private readonly object _stderrLock = new object();
        private readonly StringBuilder _stderrBuffer = new StringBuilder();

        private Panel _loadingPanel;
        private Label _statusLabel;
        private WebView2 _webView;
        private Process _serverProcess;
        private int _serverPort;
        private string _appDir;
        private bool _isPackagedMode;
        private bool _usingBundledPython;
        private bool _isFullScreen;
        private FormBorderStyle _savedBorderStyle;
        private FormWindowState _savedWindowState;

        public MainForm()
        {
            Text = WindowTitle;
            StartPosition = FormStartPosition.CenterScreen;
            Size = new Size(1280, 820);
            MinimumSize = new Size(860, 560);
            BackColor = Color.FromArgb(249, 246, 240);
            AutoScaleMode = AutoScaleMode.Dpi;
            KeyPreview = true;

            try
            {
                Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch
            {
                // Ignore if running in an environment without an associated icon resource.
            }

            BuildLoadingUi();

            Shown += MainForm_Shown;
            FormClosing += MainForm_FormClosing;
        }

        private void BuildLoadingUi()
        {
            _loadingPanel = new Panel
            {
                Dock = DockStyle.Fill,
                BackColor = Color.FromArgb(249, 246, 240)
            };

            _statusLabel = new Label
            {
                Dock = DockStyle.Fill,
                TextAlign = ContentAlignment.MiddleCenter,
                Font = new Font("Microsoft YaHei UI", 11f, FontStyle.Regular),
                ForeColor = Color.FromArgb(74, 65, 58),
                Text = "VibeDoc\r\n正在启动本地服务 · Starting local workspace…"
            };

            _loadingPanel.Controls.Add(_statusLabel);
            Controls.Add(_loadingPanel);
        }

        private async void MainForm_Shown(object sender, EventArgs e)
        {
            try
            {
                ResolveAppDirectory();
                if (!StartBackendServer())
                {
                    Close();
                    return;
                }

                bool ready = await WaitForServerReadyAsync();
                if (!ready)
                {
                    string errText = GetCapturedStderr();
                    if (string.IsNullOrWhiteSpace(errText))
                    {
                        errText = "等待本地服务就绪超时（http://127.0.0.1:" + _serverPort + "）。";
                    }
                    MessageBox.Show(
                        this,
                        "VibeDoc 本地服务启动失败：\r\n\r\n" + errText,
                        "VibeDoc 启动失败",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error);
                    Close();
                    return;
                }

                await InitializeWebViewOrFallbackAsync();
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    this,
                    "启动 VibeDoc 桌面窗口时发生异常：\r\n\r\n" + ex.Message,
                    "VibeDoc",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                Close();
            }
        }

        private void ResolveAppDirectory()
        {
            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            string bundledApp = Path.Combine(exeDir, "app");
            if (File.Exists(Path.Combine(bundledApp, "app.py")))
            {
                _appDir = bundledApp;
                _isPackagedMode = true;
                return;
            }

            if (File.Exists(Path.Combine(exeDir, "app.py")))
            {
                _appDir = exeDir;
                _isPackagedMode = false;
                return;
            }

            DirectoryInfo cursor = new DirectoryInfo(exeDir);
            for (int depth = 0; depth < 5 && cursor != null; depth++)
            {
                if (File.Exists(Path.Combine(cursor.FullName, "app.py")))
                {
                    _appDir = cursor.FullName;
                    _isPackagedMode = false;
                    return;
                }
                cursor = cursor.Parent;
            }

            _appDir = bundledApp;
            _isPackagedMode = true;
        }

        private string ResolvePythonExecutable()
        {
            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            string bundledPython = Path.Combine(exeDir, "python", "python.exe");
            if (File.Exists(bundledPython))
            {
                _usingBundledPython = true;
                return bundledPython;
            }

            _usingBundledPython = false;
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            string[] dirs = pathEnv.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            string[] names = { "python.exe", "python3.exe" };
            foreach (string name in names)
            {
                foreach (string dir in dirs)
                {
                    try
                    {
                        string cand = Path.Combine(dir.Trim(), name);
                        if (File.Exists(cand))
                        {
                            return cand;
                        }
                    }
                    catch
                    {
                        // Skip malformed PATH entries.
                    }
                }
            }
            return null;
        }

        private static int PickAvailablePort(int preferredPort)
        {
            if (TryBindPort(preferredPort) > 0)
            {
                return preferredPort;
            }
            int ephemeral = TryBindPort(0);
            return ephemeral > 0 ? ephemeral : preferredPort;
        }

        private static int TryBindPort(int port)
        {
            TcpListener listener = null;
            try
            {
                listener = new TcpListener(IPAddress.Loopback, port);
                listener.Start();
                return ((IPEndPoint)listener.LocalEndpoint).Port;
            }
            catch (SocketException)
            {
                return 0;
            }
            finally
            {
                if (listener != null)
                {
                    try { listener.Stop(); } catch { }
                }
            }
        }

        private bool StartBackendServer()
        {
            string appPy = Path.Combine(_appDir, "app.py");
            if (!File.Exists(appPy))
            {
                MessageBox.Show(
                    this,
                    "未找到 VibeDoc 后端入口文件：\r\n" + appPy + "\r\n\r\n请重新解压或安装完整的 VibeDoc 程序包。",
                    "VibeDoc 启动失败",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return false;
            }

            string pythonExe = ResolvePythonExecutable();
            if (string.IsNullOrEmpty(pythonExe))
            {
                MessageBox.Show(
                    this,
                    "未找到内置或系统的 Python 3 运行时。\r\n请重新下载完整的 VibeDoc Windows 独立安装包。",
                    "VibeDoc 启动失败",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return false;
            }

            _serverPort = PickAvailablePort(PreferredPort);
            int launcherPid = Process.GetCurrentProcess().Id;

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = string.Format(
                    "\"{0}\" --no-window --port {1} --parent-pid {2}",
                    appPy,
                    _serverPort,
                    launcherPid),
                WorkingDirectory = _appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };

            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            if (_usingBundledPython)
            {
                psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
                psi.EnvironmentVariables.Remove("PYTHONHOME");
                psi.EnvironmentVariables.Remove("PYTHONPATH");
            }
            if (_isPackagedMode)
            {
                psi.EnvironmentVariables["VIBEDOC_PACKAGED"] = "1";
            }

            var proc = new Process
            {
                StartInfo = psi,
                EnableRaisingEvents = true
            };
            proc.OutputDataReceived += (s, ev) => { /* drain stdout pipe to prevent buffer deadlock */ };
            proc.ErrorDataReceived += (s, ev) =>
            {
                if (string.IsNullOrEmpty(ev.Data))
                {
                    return;
                }
                lock (_stderrLock)
                {
                    if (_stderrBuffer.Length > 4000)
                    {
                        _stderrBuffer.Remove(0, _stderrBuffer.Length - 4000);
                    }
                    _stderrBuffer.AppendLine(ev.Data);
                }
            };

            proc.Start();
            _childJob.AddProcess(proc);
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            _serverProcess = proc;
            return true;
        }

        private string GetCapturedStderr()
        {
            lock (_stderrLock)
            {
                return _stderrBuffer.ToString().Trim();
            }
        }

        private async Task<bool> WaitForServerReadyAsync()
        {
            string healthUrl = "http://127.0.0.1:" + _serverPort + "/api/health";
            for (int attempt = 0; attempt < 60; attempt++)
            {
                if (IsDisposed || Disposing)
                {
                    return false;
                }
                if (_serverProcess != null && _serverProcess.HasExited)
                {
                    return false;
                }
                try
                {
                    using (HttpResponseMessage resp = await HealthClient.GetAsync(healthUrl))
                    {
                        if (resp.IsSuccessStatusCode)
                        {
                            return true;
                        }
                    }
                }
                catch
                {
                    // Backend still booting; retry shortly.
                }
                await Task.Delay(120);
            }
            return false;
        }

        private string GetLocalAppUrl()
        {
            long ts = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            return string.Format("http://127.0.0.1:{0}/?t={1}", _serverPort, ts);
        }

        private async Task InitializeWebViewOrFallbackAsync()
        {
            string userDataFolder = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "VibeDoc",
                "WebView2");

            try
            {
                Directory.CreateDirectory(userDataFolder);
                CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(null, userDataFolder);

                _webView = new WebView2
                {
                    Dock = DockStyle.Fill,
                    DefaultBackgroundColor = Color.FromArgb(249, 246, 240)
                };
                Controls.Add(_webView);
                _webView.BringToFront();

                await _webView.EnsureCoreWebView2Async(env);

                CoreWebView2 core = _webView.CoreWebView2;
                core.Settings.AreDefaultScriptDialogsEnabled = false;
                core.Settings.AreStatusBarEnabled = false;

                await core.AddScriptToExecuteOnDocumentCreatedAsync("window.__VIBEDOC_NATIVE_APP__ = true;");

                core.ScriptDialogOpening += CoreWebView2_ScriptDialogOpening;
                core.NewWindowRequested += CoreWebView2_NewWindowRequested;
                core.NavigationStarting += CoreWebView2_NavigationStarting;
                core.NavigationCompleted += (s, ev) =>
                {
                    if (_loadingPanel != null)
                    {
                        _loadingPanel.Visible = false;
                    }
                };

                _webView.Source = new Uri(GetLocalAppUrl());
            }
            catch (WebView2RuntimeNotFoundException)
            {
                ActivateBrowserFallbackMode("未检测到 Microsoft Edge WebView2 运行时，已自动通过独立浏览器窗口打开 VibeDoc。");
            }
            catch (Exception ex)
            {
                ActivateBrowserFallbackMode("内嵌窗口初始化失败（" + ex.Message + "），已自动改用本机浏览器打开 VibeDoc。");
            }
        }

        private void CoreWebView2_ScriptDialogOpening(object sender, CoreWebView2ScriptDialogOpeningEventArgs e)
        {
            CoreWebView2Deferral deferral = e.GetDeferral();
            BeginInvoke((Action)(() =>
            {
                try
                {
                    switch (e.Kind)
                    {
                        case CoreWebView2ScriptDialogKind.Alert:
                            MessageBox.Show(this, e.Message ?? string.Empty, "VibeDoc", MessageBoxButtons.OK, MessageBoxIcon.Information);
                            e.Accept();
                            break;

                        case CoreWebView2ScriptDialogKind.Confirm:
                            if (MessageBox.Show(this, e.Message ?? string.Empty, "VibeDoc", MessageBoxButtons.OKCancel, MessageBoxIcon.Question) == DialogResult.OK)
                            {
                                e.Accept();
                            }
                            break;

                        case CoreWebView2ScriptDialogKind.BeforeUnload:
                            if (MessageBox.Show(this, e.Message ?? "确认离开当前页面？", "VibeDoc", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) == DialogResult.OK)
                            {
                                e.Accept();
                            }
                            break;

                        case CoreWebView2ScriptDialogKind.Prompt:
                            if (string.Equals(e.Message, "__VIBEDOC_PICK_FOLDER__", StringComparison.Ordinal))
                            {
                                string picked = FolderPicker.PickFolder(
                                    this,
                                    e.DefaultText,
                                    "请选择要使用 VibeDoc 阅读的项目或 Skills 文件夹");
                                if (!string.IsNullOrEmpty(picked))
                                {
                                    e.ResultText = picked;
                                    e.Accept();
                                }
                            }
                            else
                            {
                                string answer = PromptDialog.ShowPrompt(this, e.Message, e.DefaultText);
                                if (answer != null)
                                {
                                    e.ResultText = answer;
                                    e.Accept();
                                }
                            }
                            break;
                    }
                }
                finally
                {
                    deferral.Complete();
                }
            }));
        }

        private void CoreWebView2_NewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            if (IsLocalVibeDocUrl(e.Uri))
            {
                if (_webView != null && _webView.CoreWebView2 != null)
                {
                    _webView.CoreWebView2.Navigate(e.Uri);
                }
            }
            else
            {
                OpenExternalUrl(e.Uri);
            }
        }

        private void CoreWebView2_NavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs e)
        {
            if (string.IsNullOrEmpty(e.Uri) || IsLocalVibeDocUrl(e.Uri))
            {
                return;
            }
            Uri parsed;
            if (Uri.TryCreate(e.Uri, UriKind.Absolute, out parsed))
            {
                string scheme = parsed.Scheme.ToLowerInvariant();
                if (scheme == "http" || scheme == "https" || scheme == "mailto")
                {
                    e.Cancel = true;
                    OpenExternalUrl(e.Uri);
                }
            }
        }

        private static bool IsLocalVibeDocUrl(string rawUrl)
        {
            if (string.IsNullOrEmpty(rawUrl))
            {
                return true;
            }
            Uri uri;
            if (!Uri.TryCreate(rawUrl, UriKind.Absolute, out uri))
            {
                return true;
            }
            string scheme = uri.Scheme.ToLowerInvariant();
            if (scheme == "about" || scheme == "blob" || scheme == "data")
            {
                return true;
            }
            string host = uri.Host.ToLowerInvariant();
            return host == "127.0.0.1" || host == "localhost";
        }

        private static void OpenExternalUrl(string url)
        {
            if (string.IsNullOrWhiteSpace(url))
            {
                return;
            }
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch
            {
                // Ignore browser launch errors.
            }
        }

        private void LaunchStandaloneBrowser(string url)
        {
            string[] roots =
            {
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)
            };
            string[] relPaths =
            {
                @"Microsoft\Edge\Application\msedge.exe",
                @"Google\Chrome\Application\chrome.exe",
                @"BraveSoftware\Brave-Browser\Application\brave.exe"
            };

            foreach (string root in roots)
            {
                if (string.IsNullOrEmpty(root))
                {
                    continue;
                }
                foreach (string rel in relPaths)
                {
                    string exe = Path.Combine(root, rel);
                    if (File.Exists(exe))
                    {
                        try
                        {
                            Process.Start(new ProcessStartInfo
                            {
                                FileName = exe,
                                Arguments = string.Format("--app=\"{0}\" --window-size=1280,820", url),
                                UseShellExecute = false
                            });
                            return;
                        }
                        catch
                        {
                            // Try next candidate.
                        }
                    }
                }
            }
            OpenExternalUrl(url);
        }

        private void ActivateBrowserFallbackMode(string reason)
        {
            if (_webView != null)
            {
                Controls.Remove(_webView);
                _webView.Dispose();
                _webView = null;
            }

            string url = "http://127.0.0.1:" + _serverPort;
            LaunchStandaloneBrowser(url);

            Size = new Size(560, 290);
            MinimumSize = new Size(480, 250);
            CenterToScreen();

            _loadingPanel.Controls.Clear();
            _loadingPanel.Visible = true;
            _loadingPanel.Padding = new Padding(28);

            var layout = new FlowLayoutPanel
            {
                Dock = DockStyle.Fill,
                FlowDirection = FlowDirection.TopDown,
                WrapContents = false,
                AutoScroll = true
            };

            var title = new Label
            {
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 13f, FontStyle.Bold),
                ForeColor = Color.FromArgb(44, 37, 32),
                Text = "VibeDoc 本地服务运行中",
                Margin = new Padding(0, 0, 0, 10)
            };

            var desc = new Label
            {
                MaximumSize = new Size(490, 0),
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Regular),
                ForeColor = Color.FromArgb(95, 86, 78),
                Text = reason + "\r\n地址：" + url + "\r\n关闭此窗口将同时停止本地服务。",
                Margin = new Padding(0, 0, 0, 18)
            };

            var btnRow = new FlowLayoutPanel
            {
                AutoSize = true,
                FlowDirection = FlowDirection.LeftToRight
            };

            var reopenBtn = new Button
            {
                Text = "重新打开窗口",
                Width = 120,
                Height = 34,
                Margin = new Padding(0, 0, 10, 0)
            };
            reopenBtn.Click += (s, ev) => LaunchStandaloneBrowser(url);

            var webViewBtn = new Button
            {
                Text = "安装 WebView2",
                Width = 130,
                Height = 34,
                Margin = new Padding(0, 0, 10, 0)
            };
            webViewBtn.Click += (s, ev) => OpenExternalUrl(WebView2DownloadUrl);

            var quitBtn = new Button
            {
                Text = "退出 VibeDoc",
                Width = 110,
                Height = 34
            };
            quitBtn.Click += (s, ev) => Close();

            btnRow.Controls.Add(reopenBtn);
            btnRow.Controls.Add(webViewBtn);
            btnRow.Controls.Add(quitBtn);

            layout.Controls.Add(title);
            layout.Controls.Add(desc);
            layout.Controls.Add(btnRow);
            _loadingPanel.Controls.Add(layout);
        }

        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (_webView != null && _webView.CoreWebView2 != null)
            {
                if (keyData == Keys.F5 || keyData == (Keys.Control | Keys.R))
                {
                    _webView.CoreWebView2.Reload();
                    return true;
                }
            }
            if (keyData == Keys.F11)
            {
                ToggleFullScreen();
                return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }

        private void ToggleFullScreen()
        {
            if (!_isFullScreen)
            {
                _savedBorderStyle = FormBorderStyle;
                _savedWindowState = WindowState;
                FormBorderStyle = FormBorderStyle.None;
                WindowState = FormWindowState.Maximized;
                _isFullScreen = true;
            }
            else
            {
                FormBorderStyle = _savedBorderStyle;
                WindowState = _savedWindowState;
                _isFullScreen = false;
            }
        }

        private void StopBackendServer()
        {
            if (_serverProcess != null)
            {
                try
                {
                    if (!_serverProcess.HasExited)
                    {
                        _serverProcess.Kill();
                        _serverProcess.WaitForExit(1500);
                    }
                }
                catch
                {
                    // JobObject guarantees process cleanup on handle close.
                }
                finally
                {
                    _serverProcess.Dispose();
                    _serverProcess = null;
                }
            }
            _childJob.Dispose();
        }

        private void MainForm_FormClosing(object sender, FormClosingEventArgs e)
        {
            StopBackendServer();
        }
    }
}
