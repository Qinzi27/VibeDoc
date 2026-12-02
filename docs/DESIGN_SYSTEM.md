# VibeDoc Design System (`v0.6.0` UI/UX Upgrade)

**Core Design Philosophy:** *Designed for Human & AI.*

VibeDoc's design system establishes an independent, calm, high-precision commercial desktop aesthetic inspired by the design principles of Craft, Linear, Bear, Cursor, and Apple SwiftUI—implemented with zero external runtime dependencies across macOS (`WKWebView`) and Windows (`WebView2`).

---

## 1. Architecture & File Map

| File | Responsibility |
| :--- | :--- |
| `ui/tokens.css` | Single source of truth for spacing, radii, typography, z-index scale, motion curves, reduced-motion overrides, focus rings, and Light/Dark fallback tokens (prevents FOUC). |
| `ui/icons.js` | Offline Lucide-style 24×24 SVG icon registry (`window.VibeIcons`) with consistent `1.75px` stroke weight, semantic protocol icons, file-type icons, and automatic `[data-icon]` hydration. |
| `ui/themes.js` | `VibeThemeRegistry` v2 + `VibeI18n`. Registers flagship **`vibedoc-light`** (default) and **`vibedoc-dark`** themes alongside full backward compatibility for `claude`, `claude-dark`, `macos-native`, `paper-light`, `slate-dark`, `warm-sepia`, and saved custom JSON themes. |
| `ui/style.css` | Core document, semantic block, syntax highlighting, Collaboration Lab, Backlog, Guide, and modal component styles driven by CSS variables. |
| `ui/layout.css` | Three-pane desktop shell (`Project Navigator` / `Main Workspace` / `Right Inspector`), pinned Open File Tabs bar, bottom Status Bar, Flowchart canvas viewport, and micro-polish rules. |

---

## 2. Color System

### Default Brand Themes

| Token | VibeDoc Light (`vibedoc-light`) | VibeDoc Dark (`vibedoc-dark`) | Purpose |
| :--- | :--- | :--- | :--- |
| `--bg-app` | `#F7F7F5` | `#17181C` | Primary window & canvas backdrop |
| `--sidebar-bg` | `#F1F2F0` | `#1C1E23` | Project Navigator & Inspector rail |
| `--bg-surface` | `#FFFFFF` | `#25262C` | Content surfaces, cards, active controls |
| `--bg-code` | `#F4F4F2` | `#1A1B20` | Code blocks & unified diff viewport |
| `--border-color` | `#E2E3E6` | `#34363D` | Standard hairline dividers |
| `--text-main` | `#292A30` | `#E8E9ED` | Primary text |
| `--text-secondary` | `#565A64` | `#B4B9C4` | Secondary descriptions & labels |
| `--text-muted` | `#737780` | `#9299A4` | Metadata, line numbers, hints |
| `--accent-primary` | `#7868BD` | `#9385D5` | Brand accent (icons, active borders, links) |
| `--accent-solid` | `#6C5CB3` | `#7564C0` | High-contrast filled primary CTA buttons (WCAG AA with `#FFFFFF`) |

### Semantic Protocol Language (`@AI:*`)

Color is **never** the sole cue—every semantic block combines a `3px` left rail, tinted translucent badge, uppercase protocol label, and dedicated Lucide SVG icon:

| Tag | Meaning (Preserved Protocol) | Hue | Icon (`VibeIcons`) | Light Border / Badge | Dark Border / Badge |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `@AI:LOCK` | Protected region (do not modify) | Amber | `lock` | `#D97706` / `#B45309` | `#E5A032` / `#F0B44C` |
| `@AI:EDIT` | Priority AI edit target | Low-sat Emerald | `edit` | `#1E9260` / `#16794F` | `#3DB67E` / `#5CD099` |
| `@AI:SKIP` | Scratch / skippable note | Neutral Slate | `skip` | `#989DA6` / `#5F646E` | `#6E7480` / `#A8AFB9` |
| `@AI:CONSTRAINT` | Hard guardrail rule | Violet Purple | `shield` | `#7868BD` / `#604FA8` | `#9385D5` / `#B3A6EA` |
| `@AI:CONTEXT` | Architectural context | Clear Blue | `book-open` | `#3B7BE0` / `#2563C7` | `#5E9BF0` / `#82B6F7` |

---

## 3. Typography, Spacing, Radii & Motion

- **UI Sans**: `-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif`
- **Code Mono**: `"JetBrains Mono", "SF Mono", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace`
- **Spacing Scale**: `4 / 8 / 12 / 16 / 24 / 32 px` (`--space-1` through `--space-8`)
- **Corner Radii**:
  - Small controls & badges: `4px` (`--radius-xs`)
  - Buttons & inputs: `6px` (`--radius-sm`)
  - Cards & panels: `8px` (`--radius-md`)
  - Containers & popovers: `12px` (`--radius-lg`)
  - Floating modals: `14px` (`--radius-xl`)
- **Motion Timings**:
  - Hover / micro-feedback: `120ms` (`--dur-fast`)
  - Pane collapse / tab transitions: `175ms` (`--dur-base`, `cubic-bezier(0.2, 0.8, 0.2, 1)`)
  - Popover / modal reveal: `210ms` (`--dur-modal`)
  - System reduced motion: `@media (prefers-reduced-motion: reduce)` collapses all transitions, animations, and smooth scrolling to instant.

---

## 4. Workspace Anatomy

1. **Topbar (`44px`)**: Left sidebar toggle · Brand mark · Breadcrumb file path & dirty dot · Centered segmented view switcher (`Blocks` / `Flowchart` / `Source` / `Collab Lab`, `⌘/Ctrl+1–4`) · Inspector triggers (`Backlog`, `Guide`, `Theme`) · One-click Light/Dark mode toggle · Preferences popover · Right sidebar toggle.
2. **Left Sidebar — Project Navigator (`268px`, resizable `220–440px`, `⌘/Ctrl+B`)**: Project actions, Files/Outline/Split switcher, understated `Modules / Tree / Roles` mode tabs, search input, single-row filter chips, border-free grouped file list with compact `L/E/C` semantic counters.
3. **Center — Main Workspace**: Pinned Open File Tabs bar (`33px`) + stable scrollable stage hosting Blocks Renderer, Interactive Flowchart Canvas (dot grid, zoom/pan, density toggle, SVG curved call arcs with linked hover highlighting), Lossless Source Editor, and Collaboration Lab (3-column aligned Unified Diff, verdict bar, gate chips, and clear primary/recovery/disabled merge controls).
4. **Right Sidebar — Unified Inspector (`344px`, resizable `280–540px`, dockable/floating, `⌘/Ctrl+\`)**: Hosts Backlog, Quick Guide, and live-preview Theme Studio without occluding the canvas.
5. **Bottom Status Bar (`26px`)**: Language tag · line & block count · clickable `@AI:*` semantic counters · live Saved/Unsaved indicator · UTF-8 encoding · clickable Inline/Popup edit mode toggle · active theme shortcut · clickable software version & live update status button.

## 7. Interactive Overlays & Controls (`ui/layout.css`, `ui/command-palette.js`, `ui/updater.js`)
- **Command Palette (`⌘K` / `Ctrl+K`)**: Centered floating launcher (`--radius-xl`, `--shadow-lg`) with fuzzy search across project files, document `@AI:*` blocks, workspace views (`⌘1–5`), quick actions, and themes.
- **Native-Style Toggle Switch (`.vibe-switch`)**: `34×20px` pill switch (`role="switch"`, `aria-checked`) with smooth `120ms` thumb translation and `--focus-ring`, respecting `@media (prefers-reduced-motion: reduce)`.
- **In-App Software Updater (`#update-modal`, `#prefs-popover`)**: Unified version hero card, live background download progress bar, SHA-256 verification badge, and persistent toggles for **Auto-Check**, **Auto-Download**, and **Pre-releases**.

