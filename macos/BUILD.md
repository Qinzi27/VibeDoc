# Build the macOS Desktop App

VibeDoc on macOS is a native Cocoa + `WKWebView` app (`macos/VibeDocLauncher.m`) that manages the local Python backend automatically.

## 1. Standalone Release Build (Zero Python Required)

Builds a self-contained `VibeDoc.app` embedding Python 3.12 (`python-build-standalone`) and all VibeDoc assets, packaged into both `.dmg` and `.zip`:

```bash
# Apple Silicon (M1/M2/M3/M4)
./packaging/build_macos.sh --arch arm64

# Intel Mac
./packaging/build_macos.sh --arch x64
```

Outputs are written to `dist/`:
- `VibeDoc-<version>-macOS-arm64.dmg` / `.zip`
- `VibeDoc-<version>-macOS-x64.dmg` / `.zip`

Users can drag `VibeDoc.app` directly into `/Applications` and launch it with no Python or Command Line Tools installed.

## 2. Local Development Launcher (In-Place Hot Reload)

Rebuilds the repository's `VibeDoc.app` universal (`arm64` + `x86_64`) launcher in place, which loads `app.py`, `core/`, and `ui/` from the repo root with file-watch hot reload:

```bash
./packaging/build_macos.sh --mode dev-launcher
open VibeDoc.app
```

## 3. Optional Signing

By default, builds are ad-hoc signed (`-`). To sign with a Developer ID certificate:

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
  ./packaging/build_macos.sh --arch arm64
```
