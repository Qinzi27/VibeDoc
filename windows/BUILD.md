# Build the Windows Desktop App

VibeDoc on Windows ships as a self-contained native desktop app (`VibeDoc.exe`) combining:
- A native .NET Framework 4.8 WinForms + **Microsoft Edge WebView2** launcher (`windows/VibeDocLauncher/`) with native Explorer folder picking (`IFileOpenDialog`), High-DPI PerMonitorV2 support, and automatic child-process cleanup (`JobObject`).
- An embedded official **Python 3.12 Windows Embeddable** runtime (`python\`) so end users do **not** need Python installed.
- Automatic browser `--app` mode fallback if an older Windows 10 machine lacks the WebView2 Runtime.

## Prerequisites (Build Machine)

- Windows 10/11 (x64)
- [.NET SDK 8.0+](https://dotnet.microsoft.com/download)
- Optional: [Inno Setup 6](https://jrsoftware.org/isinfo.php) (for generating the `-setup.exe` installer; included by default on GitHub Actions `windows-latest`)

## Build Portable ZIP & Installer

From the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1
```

Outputs are written to `dist\`:
- `VibeDoc-<version>-Windows-x64-portable.zip` — extract anywhere and double-click `VibeDoc.exe`
- `VibeDoc-<version>-Windows-x64-setup.exe` — Windows installer (per-user by default, no admin required)

To skip the installer and only build the portable ZIP:

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 -SkipInstaller
```

## WinUI 3 Native Shell Handoff

For building the next-generation native Windows 11/10 **WinUI 3 + WebView2** shell (matching `macos/VibeDocSwiftUI/`, using the already-wired `window.VibeNativeShellBridge` & `data-vibe-shell="winui3"` frontend bridge), see [WINUI3_HANDOFF.md](WINUI3_HANDOFF.md).
