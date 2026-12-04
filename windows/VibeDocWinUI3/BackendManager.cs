using System.Diagnostics;
using System.Net;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;
using VibeDocLauncher;

namespace VibeDocWinUI3;

internal sealed class BackendManager : IDisposable
{
    private readonly HttpClient client = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    {
        Timeout = TimeSpan.FromSeconds(12)
    };
    private readonly ChildProcessJob job = new();
    private readonly StringBuilder errors = new();
    private Process? child;
    public Uri? Origin { get; private set; }
    public string? DevRoot { get; private set; }
    public string Log { get { lock (errors) return errors.ToString(); } }

    public async Task StartAsync(CancellationToken token)
    {
        Stop();
        lock (errors) errors.Clear();
        string bin = AppContext.BaseDirectory;
        string root = Path.Combine(bin, "app");
        bool packaged = File.Exists(Path.Combine(root, "app.py"));
        if (!packaged)
        {
            var dir = new DirectoryInfo(bin);
            while (dir != null && !File.Exists(Path.Combine(dir.FullName, "app.py"))) dir = dir.Parent;
            root = dir?.FullName ?? throw new DirectoryNotFoundException("找不到 VibeDoc app.py");
        }
        DevRoot = packaged ? null : root;
        string python = packaged ? Path.Combine(bin, "python", "python.exe") : FindPython();
        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true, StandardErrorEncoding = Encoding.UTF8,
            StandardOutputEncoding = Encoding.UTF8
        };
        int port = 8765;
        using (var probe = new TcpListener(IPAddress.Loopback, port))
        {
            try { probe.Start(); } catch (SocketException) { port = 0; }
        }
        foreach (string arg in new[] { Path.Combine(root, "app.py"), "--no-window", "--port", port.ToString(), "--parent-pid", Environment.ProcessId.ToString() })
            info.ArgumentList.Add(arg);
        info.Environment["PYTHONUTF8"] = "1";
        info.Environment["PYTHONIOENCODING"] = "utf-8";
        if (packaged) info.Environment["VIBEDOC_PACKAGED"] = "1";
        var process = new Process { StartInfo = info };
        var ready = new TaskCompletionSource<Uri>(TaskCreationOptions.RunContinuationsAsynchronously);
        process.OutputDataReceived += (_, e) =>
        {
            // app.py prints the actual bound URL and flushes it before serving requests.
            if (e.Data == null) { ready.TrySetException(new IOException("Python exited before starting the workspace.")); return; }
            if (!e.Data.StartsWith("VibeDoc v", StringComparison.Ordinal)) return;
            int index = e.Data.LastIndexOf("http://127.0.0.1:", StringComparison.Ordinal);
            if (index >= 0 && Uri.TryCreate(e.Data[index..].Trim(), UriKind.Absolute, out var url)
                && url.Host == "127.0.0.1" && url.Port > 0) ready.TrySetResult(url);
        };
        process.ErrorDataReceived += (_, e) =>
        {
            if (e.Data is null) return;
            lock (errors)
            {
                errors.AppendLine(e.Data);
                if (errors.Length > 8000) errors.Remove(0, errors.Length - 8000);
            }
        };
        process.Start();
        child = process;
        job.AddProcess(process);
        process.BeginErrorReadLine();
        process.BeginOutputReadLine();
        Uri origin = await ready.Task.WaitAsync(TimeSpan.FromSeconds(20), token);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(15));
        while (!process.HasExited)
        {
            try
            {
                var health = await client.GetFromJsonAsync<JsonObject>(new Uri(origin, "/api/health"), timeout.Token);
                if (health?["ok"]?.GetValue<bool>() == true) { Origin = origin; return; }
            }
            catch (HttpRequestException) { }
            await Task.Delay(150, timeout.Token);
        }
        throw new IOException("The workspace server exited.");
    }

    private static string FindPython()
    {
        foreach (var directory in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator))
        {
            string path = Path.Combine(directory.Trim('"'), "python.exe");
            if (File.Exists(path) && !path.Contains(@"\Microsoft\WindowsApps\", StringComparison.OrdinalIgnoreCase)) return path;
        }
        // Python install manager also supports the py alias on a normal desktop.
        return "py.exe";
    }

    public bool IsWorkspace(string address) => Origin is not null &&
        Uri.TryCreate(address, UriKind.Absolute, out var uri) &&
        uri.Scheme == Origin.Scheme && uri.Host == Origin.Host && uri.Port == Origin.Port && uri.UserInfo.Length == 0;

    public async Task<JsonObject> UpdateAsync(string action, object? body, CancellationToken token)
    {
        var url = new Uri(Origin ?? throw new InvalidOperationException("Workspace is offline."), "/api/update/" + action);
        using var response = body is null ? await client.GetAsync(url, token) : await client.PostAsJsonAsync(url, body, token);
        var result = await response.Content.ReadFromJsonAsync<JsonObject>(cancellationToken: token);
        if (!response.IsSuccessStatusCode || result is null || result["ok"]?.GetValue<bool>() == false)
            throw new IOException(result?["error"]?.ToString() ?? response.ReasonPhrase);
        return result;
    }

    public void Stop()
    {
        Origin = null;
        if (child is null) return;
        try
        {
            if (!child.HasExited) child.Kill(entireProcessTree: true);
            child.WaitForExit(2000);
        }
        catch (InvalidOperationException) { }
        finally { child.Dispose(); child = null; }
    }

    public void Dispose()
    {
        job.Dispose();
        Stop();
        client.Dispose();
    }
}
