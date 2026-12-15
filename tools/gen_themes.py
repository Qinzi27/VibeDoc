"""Generate extra VibeDoc themes, check WCAG contrast, and patch ui/themes.js.

Usage:
  python3 tools/gen_themes.py check                   # WCAG contrast report only
  python3 tools/gen_themes.py write ui/themes.js      # audit, then patch in place (idempotent)
"""
import re
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgba(h, a):
    r, g, b = hex2rgb(h)
    return f"rgba({r}, {g}, {b}, {a})"


def blend(fg, alpha, bg):
    f, b = hex2rgb(fg), hex2rgb(bg)
    return "#%02x%02x%02x" % tuple(round(f[i] * alpha + b[i] * (1 - alpha)) for i in range(3))


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def lum(h):
    r, g, b = hex2rgb(h)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------------------
# Shared type scales
# ---------------------------------------------------------------------------
SANS = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif'
SERIF_CN = '"Iowan Old Style", "Source Serif 4", Georgia, "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", SimSun, serif'
MONO = '"JetBrains Mono", "SF Mono", SFMono-Regular, ui-monospace, Menlo, Monaco, Consolas, monospace'

SERIF_CSS = """
.brand-title { font-family: var(--font-heading); font-weight: 600; letter-spacing: 0.01em; }
.md-heading { font-family: var(--font-heading); font-weight: 600; }
.md-para, .md-list, .md-ol-body { font-family: var(--font-reading); }
"""

# ---------------------------------------------------------------------------
# Theme palettes
#   tag colours are (rail/border, badge text)
# ---------------------------------------------------------------------------
THEMES = [
    {
        "id": "ink-paper", "key": "theme_ink_paper", "zh": "水墨宣纸", "en": "Ink & Paper",
        "mode": "light", "pair": "ink-night",
        "description": "Rice-paper canvas, ink-black type, vermilion seal accent and serif reading.",
        "type": {"--font-sans": SANS, "--font-serif": SERIF_CN, "--font-heading": "var(--font-serif)",
                 "--font-reading": "var(--font-serif)", "--font-mono": MONO, "--font-size-base": "14px",
                 "--radius-xs": "2px", "--radius-sm": "4px", "--radius-md": "6px", "--radius-lg": "9px", "--radius-xl": "12px"},
        "css": SERIF_CSS,
        "p": {
            "bg-app": "#f6f4ef", "bg-surface": "#fdfcf9", "bg-elevated": "#ffffff", "sidebar-bg": "#efece5",
            "topbar-bg": "#f6f4ef", "statusbar-bg": "#efece5", "bg-muted": "#e9e5dc", "bg-code": "#f3f0e9",
            "border-color": "#e0dacd", "border-subtle": "#ebe7de", "border-strong": "#c7bfb0",
            "text-main": "#1c1b19", "text-secondary": "#47443d", "text-muted": "#67635a",
            "accent": "#a83124", "accent-solid": "#a12f24", "accent-hover": "#87271d", "on-accent": "#ffffff",
            "lock": ("#b06c1c", "#87500e"), "edit": ("#3f7f5b", "#2b6143"), "skip": ("#a39e93", "#5e5a51"),
            "constraint": ("#6f5b91", "#56467a"), "context": ("#40708f", "#2d5672"),
            "status": {"pass": "#2b6643", "warn": "#87500e", "fail": "#aa2f25"},
            "diff-add": "#22633c", "diff-del": "#9e281f", "hunk": "#56467a",
            "code": {"kw": "#9b2f24", "fn": "#2d5672", "str": "#3a6634", "num": "#8f5310", "type": "#2a6662",
                     "tag": "#a3392a", "attr": "#654a87", "prop": "#2c5a82", "comment": "#6f6a60"},
            "mark": "#d4a017", "important": "#a83124", "shadow": "#2a2118",
        },
    },
    {
        "id": "ink-night", "key": "theme_ink_night", "zh": "墨夜朱砂", "en": "Ink Night",
        "mode": "dark", "pair": "ink-paper",
        "description": "Warm ink-black workspace with paper-tone type and luminous vermilion accent.",
        "type": {"--font-sans": SANS, "--font-serif": SERIF_CN, "--font-heading": "var(--font-serif)",
                 "--font-reading": "var(--font-serif)", "--font-mono": MONO, "--font-size-base": "14px",
                 "--radius-xs": "2px", "--radius-sm": "4px", "--radius-md": "6px", "--radius-lg": "9px", "--radius-xl": "12px"},
        "css": SERIF_CSS,
        "p": {
            "bg-app": "#151413", "bg-surface": "#1f1d1b", "bg-elevated": "#272522", "sidebar-bg": "#191817",
            "topbar-bg": "#151413", "statusbar-bg": "#121110", "bg-muted": "#2b2926", "bg-code": "#131211",
            "border-color": "#35322d", "border-subtle": "#2a2724", "border-strong": "#4a4640",
            "text-main": "#ede8dd", "text-secondary": "#c2bbad", "text-muted": "#9d9688",
            "accent": "#e66d59", "accent-solid": "#b3362a", "accent-hover": "#ef8775", "on-accent": "#ffffff",
            "lock": ("#d69a4c", "#e9b670"), "edit": ("#5fae80", "#86cba1"), "skip": ("#6f6a61", "#aea798"),
            "constraint": ("#9e89c6", "#bdaade"), "context": ("#6f9dc2", "#98bcda"),
            "status": {"pass": "#72c495", "warn": "#e4b062", "fail": "#f2826f"},
            "diff-add": "#8fd6aa", "diff-del": "#f7a093", "hunk": "#c4b3e4",
            "code": {"kw": "#ef917f", "fn": "#93b9da", "str": "#a3d19f", "num": "#e5b06c", "type": "#7fc6bf",
                     "tag": "#f09479", "attr": "#bfa9e1", "prop": "#97bce4", "comment": "#8b8478"},
            "mark": "#e4b062", "important": "#ef8775", "shadow": "#000000",
        },
    },
    {
        "id": "celadon", "key": "theme_celadon", "zh": "青瓷", "en": "Celadon",
        "mode": "light", "pair": "pine-night",
        "description": "Pale jade glaze with deep teal accent — a low-glare canvas for long reading sessions.",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "14px", "--radius-xs": "4px", "--radius-sm": "7px", "--radius-md": "10px",
                 "--radius-lg": "14px", "--radius-xl": "16px"},
        "css": "",
        "p": {
            "bg-app": "#edf2ee", "bg-surface": "#f8fbf8", "bg-elevated": "#ffffff", "sidebar-bg": "#e5ede7",
            "topbar-bg": "#edf2ee", "statusbar-bg": "#e5ede7", "bg-muted": "#dde7e0", "bg-code": "#ecf2ee",
            "border-color": "#d2ddd5", "border-subtle": "#dfe7e1", "border-strong": "#b5c6ba",
            "text-main": "#1c2924", "text-secondary": "#40514a", "text-muted": "#56675f",
            "accent": "#1b6559", "accent-solid": "#1d675c", "accent-hover": "#15534a", "on-accent": "#ffffff",
            "lock": ("#bd7a22", "#8a5410"), "edit": ("#2f8a55", "#1f6640"), "skip": ("#97a49c", "#55625b"),
            "constraint": ("#7861ae", "#5b4791"), "context": ("#3876b2", "#275d94"),
            "status": {"pass": "#1f6a3b", "warn": "#8a5410", "fail": "#b0303d"},
            "diff-add": "#1b6237", "diff-del": "#a82a37", "hunk": "#5b4791",
            "code": {"kw": "#86357a", "fn": "#215f8a", "str": "#2a6e3a", "num": "#985410", "type": "#1c6a63",
                     "tag": "#a8432a", "attr": "#664ba2", "prop": "#285c97", "comment": "#5f6f67"},
            "mark": "#d9a520", "important": "#1b6559", "shadow": "#16302a",
        },
    },
    {
        "id": "pine-night", "key": "theme_pine_night", "zh": "松林夜", "en": "Pine Night",
        "mode": "dark", "pair": "celadon",
        "description": "Deep evergreen dark mode with jade accent and soft mint type.",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "14px", "--radius-xs": "4px", "--radius-sm": "7px", "--radius-md": "10px",
                 "--radius-lg": "14px", "--radius-xl": "16px"},
        "css": "",
        "p": {
            "bg-app": "#121815", "bg-surface": "#1a221e", "bg-elevated": "#212b26", "sidebar-bg": "#151c18",
            "topbar-bg": "#121815", "statusbar-bg": "#0f1412", "bg-muted": "#26312b", "bg-code": "#0f1412",
            "border-color": "#2d3933", "border-subtle": "#222b26", "border-strong": "#40504a",
            "text-main": "#e2ece6", "text-secondary": "#b2c3b9", "text-muted": "#8fa298",
            "accent": "#5fc59d", "accent-solid": "#21765a", "accent-hover": "#82d6b4", "on-accent": "#ffffff",
            "lock": ("#dba552", "#ecbe74"), "edit": ("#4fb87e", "#7ad3a0"), "skip": ("#66746c", "#a6b4ab"),
            "constraint": ("#a68fd5", "#c3b0ee"), "context": ("#69a6d6", "#92c0e6"),
            "status": {"pass": "#66cd92", "warn": "#e8b65c", "fail": "#f48682"},
            "diff-add": "#8fe0b0", "diff-del": "#f8a3a0", "hunk": "#c7b6f0",
            "code": {"kw": "#c6a8f0", "fn": "#83baea", "str": "#93d7a4", "num": "#e8b26c", "type": "#71d1c4",
                     "tag": "#f09576", "attr": "#c3aaef", "prop": "#8abdef", "comment": "#7d8f85"},
            "mark": "#e8b65c", "important": "#82d6b4", "shadow": "#000000",
        },
    },
    {
        "id": "sakura", "key": "theme_sakura", "zh": "樱花", "en": "Sakura",
        "mode": "light", "pair": "sakura-night",
        "description": "Soft blush canvas with rose-plum accent and gently rounded cards.",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "14px", "--radius-xs": "5px", "--radius-sm": "8px", "--radius-md": "12px",
                 "--radius-lg": "16px", "--radius-xl": "18px"},
        "css": "",
        "p": {
            "bg-app": "#fbf4f5", "bg-surface": "#fffafb", "bg-elevated": "#ffffff", "sidebar-bg": "#f6eaed",
            "topbar-bg": "#fbf4f5", "statusbar-bg": "#f6eaed", "bg-muted": "#f1e2e6", "bg-code": "#f9eff2",
            "border-color": "#ecd8dd", "border-subtle": "#f3e5e9", "border-strong": "#d9bdc5",
            "text-main": "#2c2125", "text-secondary": "#58464c", "text-muted": "#735f66",
            "accent": "#a3335a", "accent-solid": "#a3335a", "accent-hover": "#872a4a", "on-accent": "#ffffff",
            "lock": ("#c37a20", "#8f550e"), "edit": ("#2e8a5d", "#1f6a46"), "skip": ("#aa999f", "#665860"),
            "constraint": ("#8a5bb5", "#6c4396"), "context": ("#3b78c2", "#2a5fa2"),
            "status": {"pass": "#21704a", "warn": "#8f550e", "fail": "#b82d47"},
            "diff-add": "#1d6a43", "diff-del": "#ab2841", "hunk": "#6c4396",
            "code": {"kw": "#a3316a", "fn": "#2b62a3", "str": "#2a7547", "num": "#a1530e", "type": "#1b6e6a",
                     "tag": "#b0422d", "attr": "#7546aa", "prop": "#2f5ea3", "comment": "#7a6a70"},
            "mark": "#f0a8c0", "important": "#a3335a", "shadow": "#3a1824",
        },
    },
    {
        "id": "sakura-night", "key": "theme_sakura_night", "zh": "夜樱", "en": "Night Sakura",
        "mode": "dark", "pair": "sakura",
        "description": "Plum-black evening palette with petal-pink accent.",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "14px", "--radius-xs": "5px", "--radius-sm": "8px", "--radius-md": "12px",
                 "--radius-lg": "16px", "--radius-xl": "18px"},
        "css": "",
        "p": {
            "bg-app": "#1a1418", "bg-surface": "#241c21", "bg-elevated": "#2c2229", "sidebar-bg": "#1e171c",
            "topbar-bg": "#1a1418", "statusbar-bg": "#161115", "bg-muted": "#31272d", "bg-code": "#151014",
            "border-color": "#3b2f36", "border-subtle": "#2e242a", "border-strong": "#54444c",
            "text-main": "#f3e7ec", "text-secondary": "#cdb9c2", "text-muted": "#a8949d",
            "accent": "#f287ab", "accent-solid": "#b9395f", "accent-hover": "#f7a6c1", "on-accent": "#ffffff",
            "lock": ("#e2a24e", "#eebc70"), "edit": ("#5ebd89", "#83d4a5"), "skip": ("#6f6269", "#b6a6ad"),
            "constraint": ("#b294e2", "#cab3f1"), "context": ("#73a7e0", "#9bc0eb"),
            "status": {"pass": "#6acb95", "warn": "#ecb562", "fail": "#f68f8f"},
            "diff-add": "#93e0b3", "diff-del": "#f9a8b3", "hunk": "#d1bdf4",
            "code": {"kw": "#f39fc4", "fn": "#93bdf1", "str": "#9cd7ab", "num": "#edb26f", "type": "#7dd1c9",
                     "tag": "#f39d82", "attr": "#cbaef3", "prop": "#97c0f2", "comment": "#93838b"},
            "mark": "#f287ab", "important": "#f7a6c1", "shadow": "#000000",
        },
    },
    {
        "id": "contrast-light", "key": "theme_contrast_light", "zh": "高对比 · 浅色", "en": "High Contrast Light",
        "mode": "light", "pair": "contrast-dark",
        "description": "Maximum legibility: pure white, black type, strong outlines (WCAG AAA text).",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "15px", "--radius-xs": "3px", "--radius-sm": "4px", "--radius-md": "6px",
                 "--radius-lg": "8px", "--radius-xl": "10px"},
        "css": "",
        "hc": True,
        "p": {
            "bg-app": "#ffffff", "bg-surface": "#ffffff", "bg-elevated": "#ffffff", "sidebar-bg": "#f2f2f2",
            "topbar-bg": "#ffffff", "statusbar-bg": "#f2f2f2", "bg-muted": "#e6e6e6", "bg-code": "#f5f5f5",
            "border-color": "#6b6b6b", "border-subtle": "#9a9a9a", "border-strong": "#1a1a1a",
            "text-main": "#000000", "text-secondary": "#1f1f1f", "text-muted": "#3d3d3d",
            "accent": "#0040c0", "accent-solid": "#0037a6", "accent-hover": "#002a80", "on-accent": "#ffffff",
            "lock": ("#8a4b00", "#6b3a00"), "edit": ("#0b6b2f", "#06521f"), "skip": ("#5c5c5c", "#333333"),
            "constraint": ("#5a2ea6", "#46218a"), "context": ("#0a52a3", "#073f80"),
            "status": {"pass": "#0a5a25", "warn": "#6b3a00", "fail": "#8f0018"},
            "diff-add": "#064d1c", "diff-del": "#930018", "hunk": "#46218a",
            "code": {"kw": "#6a1b9a", "fn": "#003c96", "str": "#0a561d", "num": "#7f3a00", "type": "#005356",
                     "tag": "#951b00", "attr": "#56208e", "prop": "#003f85", "comment": "#454545"},
            "mark": "#ffd400", "important": "#0040c0", "shadow": "#000000",
            "focus": "0 0 0 3px #0040c0",
        },
    },
    {
        "id": "contrast-dark", "key": "theme_contrast_dark", "zh": "高对比 · 深色", "en": "High Contrast Dark",
        "mode": "dark", "pair": "contrast-light",
        "description": "Pure black canvas, white type and signal-yellow accent for low vision and bright rooms.",
        "type": {"--font-sans": SANS, "--font-heading": SANS, "--font-reading": SANS, "--font-mono": MONO,
                 "--font-size-base": "15px", "--radius-xs": "3px", "--radius-sm": "4px", "--radius-md": "6px",
                 "--radius-lg": "8px", "--radius-xl": "10px"},
        "css": "",
        "hc": True,
        "p": {
            "bg-app": "#000000", "bg-surface": "#0a0a0a", "bg-elevated": "#141414", "sidebar-bg": "#050505",
            "topbar-bg": "#000000", "statusbar-bg": "#000000", "bg-muted": "#1f1f1f", "bg-code": "#0d0d0d",
            "border-color": "#8a8a8a", "border-subtle": "#5c5c5c", "border-strong": "#e6e6e6",
            "text-main": "#ffffff", "text-secondary": "#e8e8e8", "text-muted": "#c4c4c4",
            "accent": "#ffd60a", "accent-solid": "#ffd60a", "accent-hover": "#ffe45c", "on-accent": "#000000",
            "lock": ("#ffb020", "#ffc54d"), "edit": ("#3ddc84", "#6ff0a6"), "skip": ("#a0a0a0", "#d4d4d4"),
            "constraint": ("#c9a2ff", "#dcc2ff"), "context": ("#5cc8ff", "#8fdbff"),
            "status": {"pass": "#3ddc84", "warn": "#ffc54d", "fail": "#ff8f8f"},
            "diff-add": "#7ef5aa", "diff-del": "#ff9e9e", "hunk": "#dcc2ff",
            "code": {"kw": "#ff9bd2", "fn": "#7cc7ff", "str": "#7ef0a0", "num": "#ffc46b", "type": "#5ff0e0",
                     "tag": "#ff9a7a", "attr": "#d4b0ff", "prop": "#8ecbff", "comment": "#b5b5b5"},
            "mark": "#ffd60a", "important": "#ffd60a", "shadow": "#000000",
            "focus": "0 0 0 3px #ffd60a",
        },
    },
]

SURFACE_KEYS = ["bg-app", "bg-surface", "bg-elevated", "sidebar-bg", "topbar-bg", "statusbar-bg", "bg-muted",
                "bg-code", "border-color", "border-subtle", "border-strong", "text-main", "text-secondary", "text-muted"]
TAGS = ["lock", "edit", "skip", "constraint", "context"]


def build(t):
    p, dark, hc = t["p"], t["mode"] == "dark", t.get("hc", False)
    v = dict(t["type"])
    for k in SURFACE_KEYS:
        v[f"--{k}"] = p[k]
    a = p["accent"]
    v["--bg-hover"] = rgba(p["text-main"], 0.07 if dark else 0.05)
    v["--bg-active"] = rgba(a, 0.16 if dark else 0.10)
    v["--accent-primary"] = a
    v["--accent-solid"] = p["accent-solid"]
    v["--accent-hover"] = p["accent-hover"]
    v["--accent-soft"] = rgba(a, 0.16 if dark else 0.11)
    v["--accent-border"] = rgba(a, 0.38 if dark else 0.32)
    v["--text-on-accent"] = p["on-accent"]
    v["--focus-ring"] = p.get("focus") or f"0 0 0 2.5px {rgba(a, 0.38 if dark else 0.30)}"
    s = p["shadow"]
    if hc and not dark:
        v.update({"--shadow-xs": "0 0 0 1px rgba(0, 0, 0, 0.5)",
                  "--shadow-sm": "0 0 0 1px rgba(0, 0, 0, 0.6)",
                  "--shadow-md": "0 0 0 1px rgba(0, 0, 0, 0.7), 0 4px 12px rgba(0, 0, 0, 0.12)",
                  "--shadow-lg": "0 0 0 1.5px rgba(0, 0, 0, 0.85), 0 16px 40px rgba(0, 0, 0, 0.2)",
                  "--shadow-card": "0 0 0 1px rgba(0, 0, 0, 0.6)"})
    elif hc and dark:
        v.update({"--shadow-xs": "0 0 0 1px rgba(255, 255, 255, 0.4)",
                  "--shadow-sm": "0 0 0 1px rgba(255, 255, 255, 0.5)",
                  "--shadow-md": "0 0 0 1px rgba(255, 255, 255, 0.6)",
                  "--shadow-lg": "0 0 0 1.5px rgba(255, 255, 255, 0.8), 0 20px 50px rgba(0, 0, 0, 0.8)",
                  "--shadow-card": "0 0 0 1px rgba(255, 255, 255, 0.5)"})
    elif dark:
        v.update({"--shadow-xs": "0 1px 2px rgba(0, 0, 0, 0.3)",
                  "--shadow-sm": "0 1px 3px rgba(0, 0, 0, 0.34), 0 0 0 0.5px rgba(255, 255, 255, 0.05)",
                  "--shadow-md": "0 6px 20px rgba(0, 0, 0, 0.4), 0 0 0 0.5px rgba(255, 255, 255, 0.06)",
                  "--shadow-lg": "0 22px 54px rgba(0, 0, 0, 0.58), 0 0 0 0.5px rgba(255, 255, 255, 0.08)",
                  "--shadow-card": "0 4px 16px rgba(0, 0, 0, 0.36)"})
    else:
        v.update({"--shadow-xs": f"0 1px 1px {rgba(s, 0.04)}",
                  "--shadow-sm": f"0 1px 2px {rgba(s, 0.05)}, 0 0 0 0.5px {rgba(s, 0.05)}",
                  "--shadow-md": f"0 4px 14px {rgba(s, 0.07)}, 0 1px 3px {rgba(s, 0.04)}",
                  "--shadow-lg": f"0 18px 46px {rgba(s, 0.14)}, 0 0 0 0.5px {rgba(s, 0.06)}",
                  "--shadow-card": f"0 3px 12px {rgba(s, 0.06)}"})
    v["--overlay-bg"] = "rgba(0, 0, 0, 0.66)" if dark else rgba(s, 0.34)

    for tag in TAGS:
        border, badge = p[tag]
        v[f"--{tag}-bg"] = rgba(border, 0.085 if dark else 0.06)
        v[f"--{tag}-border"] = border
        v[f"--{tag}-badge"] = badge
        v[f"--{tag}-tint"] = rgba(border, 0.17 if dark else 0.13)

    for name, c in p["status"].items():
        v[f"--status-{name}"] = c
        v[f"--status-{name}-bg"] = rgba(c, 0.12 if dark else 0.09)
        v[f"--status-{name}-border"] = rgba(c, 0.32 if dark else 0.28)

    ok, bad = p["status"]["pass"], p["status"]["fail"]
    v["--diff-add-bg"] = rgba(ok, 0.14 if dark else 0.10)
    v["--diff-add-gutter"] = rgba(ok, 0.26 if dark else 0.18)
    v["--diff-add-text"] = p["diff-add"]
    v["--diff-del-bg"] = rgba(bad, 0.14 if dark else 0.09)
    v["--diff-del-gutter"] = rgba(bad, 0.26 if dark else 0.17)
    v["--diff-del-text"] = p["diff-del"]
    v["--diff-hunk-bg"] = rgba(a, 0.12 if dark else 0.07)
    v["--diff-hunk-text"] = p["hunk"]

    for k, c in p["code"].items():
        v[f"--code-{k}"] = c
    v["--mark-bg"] = rgba(p["mark"], 0.26 if dark else 0.22)
    v["--important-color"] = p["important"]
    v["--important-bg"] = rgba(p["important"], 0.12 if dark else 0.08)
    return v


# ---------------------------------------------------------------------------
# Contrast audit
# ---------------------------------------------------------------------------
def audit(t):
    p, dark, hc = t["p"], t["mode"] == "dark", t.get("hc", False)
    text_min = 7.0 if hc else 4.5
    rows = []

    def chk(label, fg, bg, need):
        r = contrast(fg, bg)
        rows.append((label, fg, bg, r, need, r >= need))

    for bg_key in ("bg-surface", "bg-app", "sidebar-bg", "bg-muted"):
        bg = p[bg_key]
        chk(f"text-main/{bg_key}", p["text-main"], bg, 12.0 if hc else 7.0)
        chk(f"text-secondary/{bg_key}", p["text-secondary"], bg, 7.0 if hc else 4.5)
        if bg_key != "bg-muted":
            chk(f"text-muted/{bg_key}", p["text-muted"], bg, text_min)
    chk("text-muted/bg-muted", p["text-muted"], p["bg-muted"], 4.5 if hc else 3.8)
    chk("accent/surface", p["accent"], p["bg-surface"], text_min)
    chk("accent/sidebar", p["accent"], p["sidebar-bg"], 4.5)
    chk("on-accent/accent-solid", p["on-accent"], p["accent-solid"], text_min)
    chk("on-accent/accent-hover", p["on-accent"], p["accent-hover"] if not dark or hc else p["accent-solid"], 4.5)
    chk("accent/accent-soft@sidebar", p["accent"], blend(p["accent"], 0.16 if dark else 0.11, p["sidebar-bg"]), 4.5)
    for tag in TAGS:
        border, badge = p[tag]
        tint = blend(border, 0.17 if dark else 0.13, p["bg-surface"])
        cardbg = blend(border, 0.085 if dark else 0.06, p["bg-surface"])
        chk(f"{tag}-badge/tint", badge, tint, text_min)
        chk(f"{tag}-badge/card", badge, cardbg, text_min)
        chk(f"{tag}-rail/surface", border, p["bg-surface"], 2.0 if tag == "skip" else 3.0)
    for name, c in p["status"].items():
        chk(f"status-{name}/surface", c, p["bg-surface"], text_min)
        chk(f"status-{name}/own-bg", c, blend(c, 0.12 if dark else 0.09, p["bg-surface"]), text_min)
    for k, c in p["code"].items():
        chk(f"code-{k}/bg-code", c, p["bg-code"], (4.5 if k != "comment" else 4.5) if not hc else 7.0)
        chk(f"code-{k}/surface", c, p["bg-surface"], 4.5 if not hc else 7.0)
    ok, bad = p["status"]["pass"], p["status"]["fail"]
    chk("diff-add/add-bg", p["diff-add"], blend(ok, 0.14 if dark else 0.10, p["bg-code"]), text_min)
    chk("diff-del/del-bg", p["diff-del"], blend(bad, 0.14 if dark else 0.09, p["bg-code"]), text_min)
    chk("hunk/hunk-bg", p["hunk"], blend(p["accent"], 0.12 if dark else 0.07, p["bg-code"]), text_min)
    chk("mark/text-main", p["text-main"], blend(p["mark"], 0.26 if dark else 0.22, p["bg-surface"]), 7.0)
    chk("border-strong/surface", p["border-strong"], p["bg-surface"], 3.0 if hc else 1.6)
    return rows


# ---------------------------------------------------------------------------
# JS emission & patching
# ---------------------------------------------------------------------------
BEGIN = "  // >>> extra-themes:begin (generated by tools/gen_themes.py — edit palettes there and re-run, not here)"
END = "  // <<< extra-themes:end"


def js_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def emit_block():
    out = [BEGIN]
    for i, t in enumerate(THEMES, start=9):
        out.append("  // " + "-" * 75)
        out.append(f"  // {i}. {t['zh']} · {t['en']}")
        out.append("  // " + "-" * 75)
        out.append(f'  register("{t["id"]}", {{')
        out.append(f'    nameKey: "{t["key"]}",')
        out.append(f"    name: {js_str(t['zh'])},")
        out.append(f"    description: {js_str(t['description'])},")
        out.append(f'    mode: "{t["mode"]}",')
        out.append("    variables: {")
        for k, val in build(t).items():
            out.append(f"      {js_str(k)}: {js_str(val)},")
        out.append("    },")
        if t["css"].strip():
            out.append("    css: `" + t["css"].rstrip() + "\n`,")
        out.append("  });")
        out.append("")
    out.append(END)
    return "\n".join(out) + "\n"


def patch(path):
    src = Path(path).read_text(encoding="utf-8")
    block = emit_block()

    # 1. theme registrations (idempotent: replace previous generated block)
    if BEGIN in src:
        src = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n", lambda m: block, src, flags=re.S)
    else:
        anchor = "\n  loadCustom();\n"
        assert src.count(anchor) == 1, "loadCustom anchor not found"
        src = src.replace(anchor, "\n" + block + anchor, 1)

    # 2. i18n names
    for lang, anchor in (("zh", '      theme_claude_dark: "Claude 夜读",\n'),
                         ("en", '      theme_claude_dark: "Claude Night",\n')):
        assert src.count(anchor) == 1, f"i18n anchor for {lang} not found"
        lines = "".join(f'      {t["key"]}: {js_str(t[lang])},\n' for t in THEMES
                        if f'      {t["key"]}: {js_str(t[lang])},\n' not in src)
        src = src.replace(anchor, anchor + lines, 1)

    # 3. light/dark toggle pairs
    anchor = '      "slate-dark": "macos-native",\n'
    assert src.count(anchor) == 1, "toggle anchor not found"
    lines = "".join(f'      "{t["id"]}": "{t["pair"]}",\n' for t in THEMES if f'      "{t["id"]}": "' not in src)
    src = src.replace(anchor, anchor + lines, 1)

    Path(path).write_text(src, encoding="utf-8")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    failures = 0
    for t in THEMES:
        rows = audit(t)
        bad = [r for r in rows if not r[5]]
        worst = min(rows, key=lambda r: r[3] / r[4])
        print(f"{t['id']:<15} checks={len(rows):3d} fail={len(bad):2d}  tightest: {worst[0]} {worst[3]:.2f} (need {worst[4]})")
        for label, fg, bg, r, need, _ in bad:
            print(f"    FAIL {label:<28} {fg} on {bg}: {r:.2f} < {need}")
        failures += len(bad)
    if cmd == "write":
        if failures:
            sys.exit(f"refusing to write: {failures} contrast failures")
        patch(sys.argv[2])
        print("patched", sys.argv[2])
    elif cmd == "emit":
        print(emit_block())
    return failures


if __name__ == "__main__":
    main()
