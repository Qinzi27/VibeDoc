# Build the macOS Desktop App

VibeDoc on macOS defaults to a native **SwiftUI + AppKit + `WKWebView`** shell (`macos/VibeDocSwiftUI/`, macOS 13.0+) featuring:

- Unified macOS window toolbar (sidebar toggles, live filename/subtitle, 5-view segmented switcher, `⌘K` search, inspector tools, Light/Dark toggle, live update badge)
- Dedicated native macOS `Settings` window (`⌘,`) with Software Updates toggles (`auto_check`, `auto_download`, `include_prerelease`)
- Full native macOS menu bar (`VibeDoc` / `File` / `Edit` / `View` / `Window` / `Help`)
- Automatic local Python backend lifecycle management & hot reload in development mode
- Zero double chrome (`html[data-vibe-shell="swiftui"]` hides the redundant Web top bar while keeping 100% of the Web workspace intact)

A legacy Cocoa Objective-C shell (`macos/VibeDocLauncher.m`, macOS 12.0+) is also preserved via `--shell objc`.

## 1. Standalone Release Build (Zero Python Required)

Builds a self-contained `VibeDoc.app` embedding Python 3.12 (`python-build-standalone`) and all VibeDoc assets, packaged into both `.dmg` and `.zip`:

```bash
# Apple Silicon (M1/M2/M3/M4) — SwiftUI shell (default)
./packaging/build_macos.sh --arch arm64

# Intel Mac — SwiftUI shell (default)
./packaging/build_macos.sh --arch x64

# Legacy macOS 12 Objective-C shell fallback (optional)
./packaging/build_macos.sh --arch arm64 --shell objc
```

Outputs are written to `dist/`:
- `VibeDoc-<version>-macOS-arm64.dmg` / `.zip`
- `VibeDoc-<version>-macOS-x64.dmg` / `.zip`

Users can drag `VibeDoc.app` directly into `/Applications` and launch it with no Python or Command Line Tools installed.

## 2. Local Development Launcher (In-Place Hot Reload)

Rebuilds the repository's `VibeDoc.app` universal (`arm64` + `x86_64`) SwiftUI launcher in place, which loads `app.py`, `core/`, and `ui/` from the repo root with file-watch hot reload:

```bash
./packaging/build_macos.sh --mode dev-launcher
open VibeDoc.app
```

To rebuild with the legacy Objective-C shell instead:

```bash
./packaging/build_macos.sh --mode dev-launcher --shell objc
```

## 3. Optional Signing

By default, builds are ad-hoc signed (`-`). To sign with a Developer ID certificate:

```bash
APPLE_SIGNING_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
  ./packaging/build_macos.sh --arch arm64
```
