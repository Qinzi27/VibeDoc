# Build the Windows Desktop App

VibeDoc on Windows ships as a self-contained native desktop app (`VibeDoc.exe`) combining:
- The default WinUI 3 shell in `windows/VibeDocWinUI3/` hosts the workspace in Edge WebView2. Its self-contained x64 publish includes .NET 8 and the Windows App SDK. Install the Evergreen WebView2 Runtime on machines that lack it.
- The package includes Python 3.12 and the application sources. The native window owns the backend process.
- To build the classic .NET Framework 4.8 WinForms launcher with browser fallback, use `-Shell winforms`.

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

For the implementation contract and Windows acceptance checklist for the **WinUI 3 + WebView2** shell (matching `macos/VibeDocSwiftUI/`, using the already-wired `window.VibeNativeShellBridge` & `data-vibe-shell="winui3"` frontend bridge), see [WINUI3_HANDOFF.md](WINUI3_HANDOFF.md).
