# -*- coding: utf-8 -*-
"""
VibeDoc 项目目录一键导入 @AI:* 协作规范引擎 (One-Click Multi-Agent Protocol Importer)

职责：
1. 自动探测当前项目目录的主要编程语言，并基于 core/languages.py 生成精确对应的注释语法表。
2. 覆盖 7 大主流 AI 编程 Agent 规则体系：
   - AGENTS.md                        (单一真相源 / Codex / OpenCode / Antigravity / 通用标准)
   - CLAUDE.md                        (Claude Code)
   - GEMINI.md                        (Gemini CLI / Antigravity)
   - .cursor/rules/vibedoc.mdc        (Cursor Rules，含 alwaysApply: true Frontmatter)
   - .windsurf/rules/vibedoc.md       (Windsurf Rules，含 trigger: always_on Frontmatter)
   - .github/copilot-instructions.md  (GitHub Copilot)
   - .clinerules/vibedoc.md           (Cline / Roo Code)
3. 两种规范同步模式 (sync_mode)：
   - pointer (推荐默认): AGENTS.md 承载完整规范作为单一真相源，其余 Agent 仅写入 5 行核心摘要 + 指向 AGENTS.md 的指针（零大段重复、无漂移）。
   - inline  (完整内联): 每个勾选的目标文件均写入完整自包含规范。
4. 智能环境探测：
   - 结合当前目录特征（.cursor/、.windsurf/、.github/、.clinerules/、CLAUDE.md、GEMINI.md 等）
     以及本机已安装的 CLI/应用（codex / claude / gemini / Cursor / Windsurf），
     默认只预勾选用户真正在使用的 Agent，避免向新仓库塞无关文件。
5. 幂等区块安全合并（<!-- VIBEDOC:PROTOCOL:START --> ... <!-- VIBEDOC:PROTOCOL:END -->）：
   - 文件不存在：干净新建
   - 文件已存在且无标记：保留原文件一字不改（含原换行符风格），在末尾安全追加
   - 文件已含完整起止标记：仅原地更新标记区间内内容，不触碰用户自定义规则
   - 标记残缺/顺序倒置/父路径冲突/外部符号链接：安全拒绝（fail-closed），原子替换写入
"""

from __future__ import annotations

import difflib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.agent_runner import _build_enriched_env
from core.collab import _format_comment
from core.languages import LANGUAGE_SPECS, LanguageSpec, get_language_by_filename
from core.parser import AI_TAGS
from core.platform_utils import is_path_within
from core.project import scan_workspace_files

PROTOCOL_SCHEMA_VERSION = "1.1"
START_MARKER = "<!-- VIBEDOC:PROTOCOL:START -->"
END_MARKER = "<!-- VIBEDOC:PROTOCOL:END -->"

VALID_LANG_MODES = ("bilingual", "zh", "en")
VALID_SYNC_MODES = ("pointer", "inline")

CURSOR_MDC_FRONTMATTER = "\n".join(
    [
        "---",
        "description: VibeDoc @AI:* Human-AI boundary protocol rules (LOCK / EDIT / CONSTRAINT / CONTEXT / SKIP)",
        "alwaysApply: true",
        "---",
    ]
)

WINDSURF_FRONTMATTER = "\n".join(
    [
        "---",
        "trigger: always_on",
        "description: VibeDoc @AI:* Human-AI boundary protocol rules",
        "---",
    ]
)

PROTOCOL_TARGETS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "agents_md",
        "rel_path": "AGENTS.md",
        "tool_zh": "Codex / OpenCode / 通用主规范",
        "tool_en": "Codex / OpenCode / Canonical Standard",
        "desc_zh": "跨 Agent 单一真相源，Codex / OpenCode / Antigravity / Goose 等均原生读取",
        "desc_en": "Canonical cross-agent source read by Codex, OpenCode, Antigravity & more",
        "is_canonical": True,
        "frontmatter": "",
        "default_heading": "# Project AI Collaboration Rules",
        "workspace_markers": ("AGENTS.md",),
        "cli_bins": ("codex", "opencode"),
        "mac_apps": (),
    },
    {
        "id": "claude_md",
        "rel_path": "CLAUDE.md",
        "tool_zh": "Claude Code",
        "tool_en": "Claude Code",
        "desc_zh": "Claude Code 自动加载的项目规范（精简模式附 @AGENTS.md 引用与核心红线）",
        "desc_en": "Repository instructions for Claude Code (pointer mode links AGENTS.md)",
        "is_canonical": False,
        "frontmatter": "",
        "default_heading": "# CLAUDE.md",
        "workspace_markers": ("CLAUDE.md", ".claude"),
        "cli_bins": ("claude",),
        "mac_apps": (),
    },
    {
        "id": "gemini_md",
        "rel_path": "GEMINI.md",
        "tool_zh": "Gemini CLI / Antigravity",
        "tool_en": "Gemini CLI / Antigravity",
        "desc_zh": "Gemini CLI 与 Google Agent 工具自动加载的项目级规范",
        "desc_en": "Project-level instructions loaded by Gemini CLI and Google agents",
        "is_canonical": False,
        "frontmatter": "",
        "default_heading": "# GEMINI.md",
        "workspace_markers": ("GEMINI.md", ".gemini"),
        "cli_bins": ("gemini",),
        "mac_apps": (),
    },
    {
        "id": "cursor_mdc",
        "rel_path": ".cursor/rules/vibedoc.mdc",
        "tool_zh": "Cursor Rules",
        "tool_en": "Cursor Rules",
        "desc_zh": "Cursor 原生 .mdc 规则文件（自动附加 alwaysApply: true）",
        "desc_en": "Cursor native .mdc rule file with alwaysApply: true",
        "is_canonical": False,
        "frontmatter": CURSOR_MDC_FRONTMATTER,
        "default_heading": "",
        "workspace_markers": (".cursor", ".cursorrules"),
        "cli_bins": ("cursor",),
        "mac_apps": ("/Applications/Cursor.app",),
    },
    {
        "id": "windsurf_md",
        "rel_path": ".windsurf/rules/vibedoc.md",
        "tool_zh": "Windsurf Rules",
        "tool_en": "Windsurf Rules",
        "desc_zh": "Windsurf Cascade 原生规则文件（自动附加 trigger: always_on）",
        "desc_en": "Windsurf Cascade rule file with trigger: always_on",
        "is_canonical": False,
        "frontmatter": WINDSURF_FRONTMATTER,
        "default_heading": "",
        "workspace_markers": (".windsurf", ".windsurfrules"),
        "cli_bins": ("windsurf",),
        "mac_apps": ("/Applications/Windsurf.app",),
    },
    {
        "id": "copilot_md",
        "rel_path": ".github/copilot-instructions.md",
        "tool_zh": "GitHub Copilot",
        "tool_en": "GitHub Copilot",
        "desc_zh": "GitHub Copilot 仓库级自定义指令（目录含 .github/ 时自动推荐）",
        "desc_en": "GitHub Copilot repository instructions (auto-detected when .github/ exists)",
        "is_canonical": False,
        "frontmatter": "",
        "default_heading": "# GitHub Copilot Instructions",
        "workspace_markers": (".github/copilot-instructions.md", ".github"),
        "cli_bins": (),
        "mac_apps": (),
    },
    {
        "id": "cline_md",
        "rel_path": ".clinerules/vibedoc.md",
        "tool_zh": "Cline / Roo Code",
        "tool_en": "Cline / Roo Code",
        "desc_zh": "Cline 与 Roo Code 规则目录（目录含 .clinerules/ 或 .roo/ 时自动推荐）",
        "desc_en": "Cline & Roo Code rules folder (auto-detected via .clinerules/ or .roo/)",
        "is_canonical": False,
        "frontmatter": "",
        "default_heading": "# VibeDoc @AI:* Protocol Rules",
        "workspace_markers": (".clinerules", ".roo"),
        "cli_bins": (),
        "mac_apps": (),
    },
)

TARGET_BY_ID: Dict[str, Dict[str, Any]] = {t["id"]: t for t in PROTOCOL_TARGETS}
TARGET_REL_PATHS_LOWER = frozenset(t["rel_path"].lower() for t in PROTOCOL_TARGETS)


def _normalize_lang_mode(lang_mode: Optional[str]) -> str:
    val = str(lang_mode or "bilingual").strip().lower()
    if val in VALID_LANG_MODES:
        return val
    return "bilingual"


def _normalize_sync_mode(sync_mode: Optional[str]) -> str:
    val = str(sync_mode or "pointer").strip().lower()
    if val in VALID_SYNC_MODES:
        return val
    return "pointer"


def _detect_newline(text: str) -> str:
    if "\r\n" in text:
        return "\r\n"
    return "\n"


def _detect_local_tools() -> Dict[str, Any]:
    """探测本机已安装的常见 Agent CLI 与桌面 IDE（轻量离线，无网络/子进程调用）。"""
    env = _build_enriched_env()
    path_str = env.get("PATH", "")

    found_bins: set = set()
    for candidate in ("codex", "opencode", "claude", "gemini", "cursor", "windsurf"):
        if shutil.which(candidate, path=path_str):
            found_bins.add(candidate)

    found_apps: set = set()
    if sys.platform == "darwin":
        home_apps = Path.home() / "Applications"
        for app_path in ("/Applications/Cursor.app", "/Applications/Windsurf.app"):
            if Path(app_path).exists() or (home_apps / Path(app_path).name).exists():
                found_apps.add(app_path)

    return {"bins": found_bins, "apps": found_apps}


def _detect_target_environment(
    workspace_dir: Path,
    target_meta: Dict[str, Any],
    local_tools: Dict[str, Any],
    has_protocol: bool,
) -> Dict[str, Any]:
    """综合目录特征、本机已安装 CLI/IDE 与已有规范状态，给出智能预勾选建议与原因说明。"""
    ws_root = workspace_dir.resolve()
    reasons_zh: List[str] = []
    reasons_en: List[str] = []
    sources: List[str] = []

    if has_protocol:
        sources.append("installed")
        reasons_zh.append("已接入规范")
        reasons_en.append("Installed")

    if target_meta.get("is_canonical"):
        sources.append("canonical")
        reasons_zh.append("通用主规范")
        reasons_en.append("Canonical source")

    # 1. 目录中已存在对应工具文件或配置目录
    ws_hits: List[str] = []
    for marker in target_meta.get("workspace_markers", ()):
        if (ws_root / marker).exists():
            ws_hits.append(marker)
    if ws_hits:
        sources.append("workspace")
        hit_label = ws_hits[0]
        reasons_zh.append(f"目录含 {hit_label}")
        reasons_en.append(f"Found {hit_label}")

    # 2. 本机已安装对应 CLI
    cli_hits = [b for b in target_meta.get("cli_bins", ()) if b in local_tools.get("bins", set())]
    if cli_hits:
        sources.append("cli")
        reasons_zh.append(f"本机已装 {cli_hits[0]} CLI")
        reasons_en.append(f"{cli_hits[0]} CLI installed")

    # 3. 本机已安装对应桌面 IDE (macOS)
    app_hits = [a for a in target_meta.get("mac_apps", ()) if a in local_tools.get("apps", set())]
    if app_hits:
        sources.append("app")
        app_name = Path(app_hits[0]).stem
        reasons_zh.append(f"本机已装 {app_name}")
        reasons_en.append(f"{app_name} installed")

    detected = len(sources) > 0
    return {
        "detected": detected,
        "recommended_selected": detected,
        "detection_sources": sources,
        "detection_reason_zh": " · ".join(reasons_zh[:2]),
        "detection_reason_en": " · ".join(reasons_en[:2]),
    }


def _validate_target_path(workspace_dir: Path, rel_path: str) -> Tuple[Optional[Path], Optional[str]]:
    """严格校验目标路径在工作区内，防止符号链接逃逸或父路径存在同名普通文件。"""
    ws_root = workspace_dir.resolve()
    parts = Path(rel_path).parts
    raw_target = ws_root / rel_path

    cur = ws_root
    for idx, part in enumerate(parts):
        cur = cur / part
        is_parent = idx < len(parts) - 1
        if cur.is_symlink():
            try:
                resolved_link = cur.resolve()
            except OSError:
                return None, f"目标路径包含无效符号链接：{rel_path}"
            if not is_path_within(resolved_link, ws_root):
                return None, f"安全拦截：符号链接指向工作区外部（{rel_path}）"
            return None, f"安全拦截：拒绝覆盖符号链接目标（{rel_path}）"
        if is_parent and cur.exists() and not cur.is_dir():
            return None, f"目录中已存在同名普通文件 {cur.relative_to(ws_root).as_posix()}，无法创建子路径 {rel_path}"

    try:
        resolved = raw_target.resolve()
    except OSError as err:
        return None, f"无法解析目标路径 {rel_path}: {err}"

    if not is_path_within(resolved, ws_root):
        return None, f"安全拦截：目标路径越出当前工作区（{rel_path}）"

    if resolved.exists() and resolved.is_dir():
        return None, f"目标路径已存在同名目录（{rel_path}）"

    return resolved, None


def _example_filename_for_spec(spec: LanguageSpec) -> str:
    if spec.extensions:
        return f"example{spec.extensions[0]}"
    return "example.txt"


def detect_workspace_languages(
    workspace_dir: Path,
    rel_files: Optional[Sequence[str]] = None,
    max_items: int = 8,
) -> List[Dict[str, Any]]:
    """探测工作区中的主要编程语言及对应 @AI:* 注释写法（自动排除协议目标文件本身）。"""
    ws_root = workspace_dir.resolve()
    files = list(rel_files) if rel_files is not None else scan_workspace_files(ws_root, ws_root)

    counts: Dict[str, int] = {}
    specs_map: Dict[str, LanguageSpec] = {}
    for rel in files:
        if rel.replace("\\", "/").lower() in TARGET_REL_PATHS_LOWER:
            continue
        spec = get_language_by_filename(rel)
        if not spec:
            continue
        if spec.id == "json":
            continue
        counts[spec.id] = counts.get(spec.id, 0) + 1
        specs_map[spec.id] = spec

    def _sort_key(item: Tuple[str, int]) -> Tuple[int, int, str]:
        lang_id, cnt = item
        spec = specs_map[lang_id]
        cat_rank = 0 if spec.category == "code" else (1 if spec.category in ("markup", "style") else 2)
        return (cat_rank, -cnt, lang_id)

    ranked = sorted(counts.items(), key=_sort_key)[:max_items]
    detected: List[Dict[str, Any]] = []

    if ranked:
        for lang_id, cnt in ranked:
            spec = specs_map[lang_id]
            sample_name = _example_filename_for_spec(spec)
            exts = ", ".join(spec.extensions[:4])
            detected.append(
                {
                    "id": spec.id,
                    "name_zh": spec.label,
                    "name_en": spec.label,
                    "extensions": list(spec.extensions),
                    "extensions_label": exts,
                    "count": cnt,
                    "open_example": _format_comment("@AI:LOCK", spec, filename=sample_name),
                    "edit_example": _format_comment("@AI:EDIT", spec, filename=sample_name),
                    "end_example": _format_comment("@AI:END", spec, filename=sample_name),
                }
            )
    else:
        fallback_ids = ("python", "javascript", "markdown", "css")
        spec_by_id = {s.id: s for s in LANGUAGE_SPECS}
        for fid in fallback_ids:
            spec = spec_by_id.get(fid)
            if not spec:
                continue
            sample_name = _example_filename_for_spec(spec)
            detected.append(
                {
                    "id": spec.id,
                    "name_zh": spec.label,
                    "name_en": spec.label,
                    "extensions": list(spec.extensions),
                    "extensions_label": ", ".join(spec.extensions[:4]),
                    "count": 0,
                    "open_example": _format_comment("@AI:LOCK", spec, filename=sample_name),
                    "edit_example": _format_comment("@AI:EDIT", spec, filename=sample_name),
                    "end_example": _format_comment("@AI:END", spec, filename=sample_name),
                }
            )

    return detected


def _build_syntax_rows(languages: Sequence[Dict[str, Any]]) -> List[str]:
    rows: List[str] = []
    seen_pairs: Dict[Tuple[str, str], Dict[str, Any]] = {}
    ordered_keys: List[Tuple[str, str]] = []

    for item in languages:
        key = (item["open_example"], item["end_example"])
        if key not in seen_pairs:
            seen_pairs[key] = {
                "names": [item["name_en"]],
                "exts": list(item["extensions"][:3]),
                "open": item["open_example"],
                "end": item["end_example"],
            }
            ordered_keys.append(key)
        else:
            bucket = seen_pairs[key]
            if item["name_en"] not in bucket["names"]:
                bucket["names"].append(item["name_en"])
            for ext in item["extensions"][:2]:
                if ext not in bucket["exts"] and len(bucket["exts"]) < 6:
                    bucket["exts"].append(ext)

    for key in ordered_keys:
        bucket = seen_pairs[key]
        lang_label = " / ".join(bucket["names"][:3])
        if len(bucket["names"]) > 3:
            lang_label += " …"
        ext_label = ", ".join(f"`{e}`" for e in bucket["exts"])
        rows.append(f"| {lang_label} ({ext_label}) | `{bucket['open']}` | `{bucket['end']}` |")

    return rows


def _pick_snippet_example(languages: Sequence[Dict[str, Any]]) -> Tuple[str, str]:
    primary = languages[0] if languages else None
    pid = primary["id"] if primary else "python"

    if pid in ("javascript", "typescript", "tsx", "jsx", "commonjs", "go", "rust", "java", "csharp", "swift", "kotlin", "c", "cpp"):
        code = "\n".join(
            [
                "// @AI:CONSTRAINT",
                "// FORBID: eval(",
                "// @AI:END",
                "",
                "// @AI:LOCK verify_token",
                "function verifyToken(token) { /* protected — do not modify */ }",
                "// @AI:END",
                "",
                "// @AI:EDIT route_request",
                "function routeRequest(req) { /* authorized AI edit target */ }",
                "// @AI:END",
            ]
        )
        return ("js" if pid in ("javascript", "commonjs", "jsx") else pid, code)

    if pid in ("markdown", "html"):
        code = "\n".join(
            [
                "<!-- @AI:CONSTRAINT -->",
                "Keep all public API headings and section IDs backward-compatible.",
                "<!-- @AI:END -->",
                "",
                "<!-- @AI:EDIT -->",
                "Update this section with the latest workflow steps.",
                "<!-- @AI:END -->",
            ]
        )
        return ("markdown", code)

    code = "\n".join(
        [
            "# @AI:CONSTRAINT",
            "# FORBID_IMPORT: subprocess",
            "# @AI:END",
            "",
            "# @AI:LOCK verify_signature",
            "def verify_signature(payload: bytes) -> bool:",
            "    ...  # protected — do not modify",
            "# @AI:END",
            "",
            "# @AI:EDIT handle_request",
            "def handle_request(req):",
            "    ...  # authorized AI edit target",
            "# @AI:END",
        ]
    )
    return ("python", code)


def render_protocol_block(
    languages: Sequence[Dict[str, Any]],
    lang_mode: str = "bilingual",
) -> str:
    """生成完整版 VibeDoc @AI:* 协作协议区块（用于主规范 AGENTS.md 及完整内联模式）。"""
    mode = _normalize_lang_mode(lang_mode)
    syntax_rows = _build_syntax_rows(languages)
    fence_lang, snippet = _pick_snippet_example(languages)

    if mode == "en":
        lines = [
            START_MARKER,
            f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: full -->",
            "## VibeDoc `@AI:*` Human-AI Boundary Protocol",
            "",
            "This repository uses the **VibeDoc `@AI:*` semantic boundary protocol** to define human-protected regions, AI edit targets, and hard constraints.",
            "",
            "### 1. Semantic Tags",
            "",
            "| Tag | Meaning | Mandatory Agent Behavior |",
            "| --- | --- | --- |",
            "| `@AI:LOCK` | Protected Region | **NEVER** modify, delete, or rewrite. If folded into a hash stub, keep the stub intact. |",
            "| `@AI:EDIT` | Edit Target | Priority scope — focus your inspection and edits here. |",
            "| `@AI:CONSTRAINT` | Hard Constraint | **MUST** read and strictly obey all rules (including `FORBID` / `FORBID_IMPORT`). |",
            "| `@AI:CONTEXT` | Background Context | Read as needed to understand architecture and design intent. |",
            "| `@AI:SKIP` | Ignorable Note | Scratch/deprecated note — safe to ignore. |",
            "| `@AI:END` | Explicit Block End | Explicitly closes a tagged block so boundaries stay unambiguous. |",
            "",
            "### 2. Comment Syntax for This Project",
            "",
            "| Languages / Extensions | Open Tag Example | Close Tag Example |",
            "| --- | --- | --- |",
            *syntax_rows,
            "",
            "### 3. Mandatory Collaboration Rules",
            "",
            "1. **Respect `@AI:LOCK`**: Never alter code or text inside `@AI:LOCK` blocks without explicit human approval.",
            "2. **Stay in scope**: Concentrate edits inside `@AI:EDIT` blocks or files explicitly requested by the user.",
            "3. **Obey `@AI:CONSTRAINT`**: Follow every rule in `@AI:CONSTRAINT` blocks before proposing changes.",
            "4. **Preserve markers**: Never strip existing `@AI:*` or `@AI:END` markers when editing a file.",
            "5. **Annotate cleanly**: When introducing critical invariants or dedicated AI task sections, wrap them with matching comment-style `@AI:*` … `@AI:END` markers.",
            "",
            "### 4. Quick Example",
            "",
            f"```{fence_lang}",
            snippet,
            "```",
            END_MARKER,
        ]
        return "\n".join(lines)

    if mode == "zh":
        lines = [
            START_MARKER,
            f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: full -->",
            "## VibeDoc `@AI:*` 人机协作边界规范",
            "",
            "本仓库采用 **VibeDoc `@AI:*` 语义边界协议**，用于明确人类保护区、AI 修改焦点与硬性架构约束。",
            "",
            "### 1. 五大核心语义标签与闭合标记",
            "",
            "| 标签 | 语义定位 | AI 必须遵守的行为 |",
            "| --- | --- | --- |",
            f"| `{AI_TAGS['LOCK']['tag']}` | {AI_TAGS['LOCK']['meaning']} | **{AI_TAGS['LOCK']['behavior']}**；严禁改写、删除或重排（如被折叠为哈希桩，请原样保留）。 |",
            f"| `{AI_TAGS['EDIT']['tag']}` | {AI_TAGS['EDIT']['meaning']} | {AI_TAGS['EDIT']['behavior']}，将变更集中在标注范围内。 |",
            f"| `{AI_TAGS['CONSTRAINT']['tag']}` | {AI_TAGS['CONSTRAINT']['meaning']} | {AI_TAGS['CONSTRAINT']['behavior']}（含 `FORBID` / `FORBID_IMPORT` 等机械规则）。 |",
            f"| `{AI_TAGS['CONTEXT']['tag']}` | {AI_TAGS['CONTEXT']['meaning']} | {AI_TAGS['CONTEXT']['behavior']}，用于理解模块设计与上下文意图。 |",
            f"| `{AI_TAGS['SKIP']['tag']}` | {AI_TAGS['SKIP']['meaning']} | {AI_TAGS['SKIP']['behavior']}（草稿、备忘或已废弃片段）。 |",
            "| `@AI:END` | 显式区块闭合 | 明确标示语义块结束边界，确保静态审查与上下文编译精准无歧义。 |",
            "",
            "### 2. 本项目语言注释写法（自动适配）",
            "",
            "| 语言 / 扩展名 | 起始标签示例 | 结束标签示例 |",
            "| --- | --- | --- |",
            *syntax_rows,
            "",
            "### 3. 人机交接铁律",
            "",
            "1. **绝不越权修改 `@AI:LOCK`**：未经人工明确授权，不得修改、删除或重构 `@AI:LOCK` 区块。",
            "2. **聚焦 `@AI:EDIT` 范围**：优先检查并仅修改 `@AI:EDIT` 区块或用户显式指定的目标。",
            "3. **严格遵守 `@AI:CONSTRAINT`**：生成或修改代码前，逐条核对所有约束红线。",
            "4. **保留现有协议标记**：编辑文件时严禁擅自删除既有的 `@AI:*` 与 `@AI:END` 注释行。",
            "5. **按语言规范新增标注**：新增核心安全逻辑或待协作模块时，使用对应语言注释符号成对书写 `@AI:*` … `@AI:END`。",
            "",
            "### 4. 标准写法示例",
            "",
            f"```{fence_lang}",
            snippet,
            "```",
            END_MARKER,
        ]
        return "\n".join(lines)

    lines = [
        START_MARKER,
        f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: full -->",
        "## VibeDoc `@AI:*` 人机协作边界规范 / Human-AI Boundary Protocol",
        "",
        "本仓库采用 **VibeDoc `@AI:*` 语义边界协议**（This repository uses the **VibeDoc `@AI:*` semantic boundary protocol**）来定义人类保护区、AI 修改焦点与硬性约束。",
        "",
        "### 1. 五大核心语义标签 · Core Semantic Tags",
        "",
        "| Tag | 语义 / Meaning | 强制行为 / Mandatory Behavior |",
        "| --- | --- | --- |",
        "| `@AI:LOCK` | 保护区域 · Protected | **严禁修改 / NEVER modify, delete, or rewrite**（折叠哈希桩须原样保留 / keep folded hash stubs intact）。 |",
        "| `@AI:EDIT` | 修改目标 · Edit Target | **优先检查并修改 / Priority edit scope** — 聚焦于此区块完成改动。 |",
        "| `@AI:CONSTRAINT` | 关键约束 · Hard Constraint | **必须阅读并遵守 / MUST obey strictly**（含 `FORBID` / `FORBID_IMPORT` 规则）。 |",
        "| `@AI:CONTEXT` | 背景说明 · Background | 按需阅读 / Read as needed for architecture and design intent. |",
        "| `@AI:SKIP` | 无关注释 · Skip | 可忽略 / Safe to ignore (scratch notes or deprecated snippets). |",
        "| `@AI:END` | 显式闭合 · Explicit End | 显式结束当前 `@AI:*` 区块 / Explicitly closes the tagged block boundary. |",
        "",
        "### 2. 本项目注释写法 · Project Comment Syntax",
        "",
        "| 语言 / Languages | 起始标记 / Open | 结束标记 / Close |",
        "| --- | --- | --- |",
        *syntax_rows,
        "",
        "### 3. 协作守则 · Mandatory Handoff Rules",
        "",
        "1. **NEVER modify `@AI:LOCK`** — 未经人工明确解锁授权，绝不改动或删除 `@AI:LOCK` 保护区块。",
        "2. **Focus on `@AI:EDIT`** — 将修改严格控制在 `@AI:EDIT` 或用户明确指定的目标范围内。",
        "3. **Obey `@AI:CONSTRAINT`** — 提交修改前严格满足所有 `@AI:CONSTRAINT` 红线约束。",
        "4. **Preserve `@AI:*` markers** — 严禁在编辑时删除既有的 `@AI:*` / `@AI:END` 标签注释。",
        "5. **Use native comment syntax** — 新增标注时须使用上表对应语言的注释符号并成对使用 `@AI:END`。",
        "",
        "### 4. 快速示例 · Quick Example",
        "",
        f"```{fence_lang}",
        snippet,
        "```",
        END_MARKER,
    ]
    return "\n".join(lines)


def render_pointer_block(
    target_id: str,
    lang_mode: str = "bilingual",
) -> str:
    """
    生成精简指针 + 5 行核心铁律摘要（用于精简指针模式下的非 AGENTS.md 工具规则文件）。
    既避免多份大段规范重复漂移，又保证不自动展开外链的 Agent 仍能直接读到五大铁律。
    """
    mode = _normalize_lang_mode(lang_mode)
    # Claude Code 原生支持 @AGENTS.md 语法引用根目录主规范
    ref_line_en = (
        "Canonical protocol: see `@AGENTS.md` (Single Source of Truth for project comment syntax & examples)."
        if target_id == "claude_md"
        else "Canonical protocol: see `AGENTS.md` (Single Source of Truth for project comment syntax & examples)."
    )
    ref_line_zh = (
        "完整主规范见根目录 `@AGENTS.md`（包含本项目各语言注释语法表与示例，为唯一真相源）。"
        if target_id == "claude_md"
        else "完整主规范见根目录 `AGENTS.md`（包含本项目各语言注释语法表与示例，为唯一真相源）。"
    )
    ref_line_bi = (
        "完整主规范见根目录 `@AGENTS.md` / Full canonical protocol & syntax table: see `@AGENTS.md`."
        if target_id == "claude_md"
        else "完整主规范见根目录 `AGENTS.md` / Full canonical protocol & syntax table: see `AGENTS.md`."
    )

    if mode == "en":
        lines = [
            START_MARKER,
            f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: pointer -->",
            "## VibeDoc `@AI:*` Boundary Protocol (Summary)",
            "",
            ref_line_en,
            "",
            "- `@AI:LOCK`: **NEVER** modify, delete, or rewrite protected blocks (keep hash stubs intact).",
            "- `@AI:EDIT`: Priority edit target — focus requested changes here.",
            "- `@AI:CONSTRAINT`: Hard rules (e.g. `FORBID` / `FORBID_IMPORT`) — **MUST** strictly obey.",
            "- `@AI:CONTEXT` / `@AI:SKIP`: Read context as needed; ignore skip notes.",
            "- `@AI:END`: Preserve all existing `@AI:*` / `@AI:END` markers using native comment syntax.",
            END_MARKER,
        ]
        return "\n".join(lines)

    if mode == "zh":
        lines = [
            START_MARKER,
            f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: pointer -->",
            "## VibeDoc `@AI:*` 协作边界规范（精简摘要）",
            "",
            ref_line_zh,
            "",
            "- `@AI:LOCK`：保护区域 — **严禁**修改、删除或重写（折叠哈希桩须原样保留）。",
            "- `@AI:EDIT`：修改目标 — 优先检查并将改动聚焦于此范围。",
            "- `@AI:CONSTRAINT`：关键约束 — **必须**严格遵守（含 `FORBID` / `FORBID_IMPORT` 规则）。",
            "- `@AI:CONTEXT` / `@AI:SKIP`：按需阅读背景说明；忽略无关注释与废弃草稿。",
            "- `@AI:END`：编辑时严禁删除既有 `@AI:*` 与 `@AI:END` 边界标记。",
            END_MARKER,
        ]
        return "\n".join(lines)

    lines = [
        START_MARKER,
        f"<!-- vibedoc-protocol-version: {PROTOCOL_SCHEMA_VERSION} mode: pointer -->",
        "## VibeDoc `@AI:*` 协作规范摘要 / Protocol Summary",
        "",
        ref_line_bi,
        "",
        "- `@AI:LOCK`: **严禁修改 / NEVER modify or delete**（保留折叠哈希桩 / keep hash stubs intact）。",
        "- `@AI:EDIT`: **优先修改区 / Priority edit target** — focus changes in scope.",
        "- `@AI:CONSTRAINT`: **硬性红线 / MUST obey**（含 `FORBID` / `FORBID_IMPORT`）。",
        "- `@AI:CONTEXT` / `@AI:SKIP`: 按需阅读背景 / 忽略无关草稿（Read as needed / Ignore skip notes）。",
        "- `@AI:END`: 保留所有既有 `@AI:*` 与 `@AI:END` 注释标记 / Preserve existing markers.",
        END_MARKER,
    ]
    return "\n".join(lines)


def render_block_for_target(
    target_id: str,
    languages: Sequence[Dict[str, Any]],
    lang_mode: str = "bilingual",
    sync_mode: str = "pointer",
) -> Tuple[str, str]:
    """
    按目标文件与同步模式返回 (block_text, block_kind)：
      - block_kind 为 "full" 或 "pointer"
      - AGENTS.md 始终为完整规范；其余目标在 pointer 模式下使用精简指针 + 5 行摘要，在 inline 模式下使用完整规范。
    """
    meta = TARGET_BY_ID.get(target_id)
    s_mode = _normalize_sync_mode(sync_mode)
    if s_mode == "pointer" and meta and not meta.get("is_canonical"):
        return render_pointer_block(target_id, lang_mode=lang_mode), "pointer"
    return render_protocol_block(languages, lang_mode=lang_mode), "full"


def _find_marker_span(text: str) -> Tuple[str, int, int]:
    start_count = text.count(START_MARKER)
    end_count = text.count(END_MARKER)
    if start_count == 0 and end_count == 0:
        return ("none", -1, -1)
    if start_count != 1 or end_count != 1:
        return ("conflict", -1, -1)
    start_idx = text.find(START_MARKER)
    end_idx = text.find(END_MARKER)
    if start_idx < 0 or end_idx < start_idx:
        return ("conflict", -1, -1)
    return ("valid", start_idx, end_idx + len(END_MARKER))


def merge_protocol_block(
    existing_text: Optional[str],
    block_text: str,
    target_id: str,
) -> Dict[str, Any]:
    target_meta = TARGET_BY_ID.get(target_id)
    if not target_meta:
        return {"ok": False, "action": "error", "content": "", "error": f"Unknown target: {target_id}"}

    frontmatter = target_meta.get("frontmatter", "")
    default_heading = target_meta.get("default_heading", "")

    if existing_text is None:
        nl = "\n"
        body = block_text.replace("\r\n", "\n")
        if frontmatter:
            out = f"{frontmatter}{nl}{nl}{body}{nl}"
        elif default_heading:
            out = f"{default_heading}{nl}{nl}{body}{nl}"
        else:
            out = f"{body}{nl}"
        return {"ok": True, "action": "create", "content": out, "error": ""}

    nl = _detect_newline(existing_text)
    normalized_block = block_text.replace("\r\n", "\n").replace("\n", nl)

    state, start_idx, end_excl = _find_marker_span(existing_text)
    if state == "conflict":
        return {
            "ok": False,
            "action": "marker_conflict",
            "content": existing_text,
            "error": (
                f"文件 {target_meta['rel_path']} 包含不完整或重复的 "
                f"{START_MARKER} / {END_MARKER} 标记，已中止合并以防破坏原内容。"
            ),
        }

    if state == "valid":
        updated = existing_text[:start_idx] + normalized_block + existing_text[end_excl:]
        if updated == existing_text:
            return {"ok": True, "action": "up_to_date", "content": existing_text, "error": ""}
        return {"ok": True, "action": "update", "content": updated, "error": ""}

    if not existing_text.strip():
        if frontmatter:
            fm_norm = frontmatter.replace("\r\n", "\n").replace("\n", nl)
            out = f"{fm_norm}{nl}{nl}{normalized_block}{nl}"
        elif default_heading:
            out = f"{default_heading}{nl}{nl}{normalized_block}{nl}"
        else:
            out = f"{normalized_block}{nl}"
        return {"ok": True, "action": "append", "content": out, "error": ""}

    if existing_text.endswith(nl + nl):
        sep = ""
    elif existing_text.endswith(nl):
        sep = nl
    else:
        sep = nl + nl

    appended = f"{existing_text}{sep}{normalized_block}{nl}"
    return {"ok": True, "action": "append", "content": appended, "error": ""}


def remove_protocol_block(existing_text: str, target_id: str) -> Dict[str, Any]:
    target_meta = TARGET_BY_ID.get(target_id)
    if not target_meta:
        return {"ok": False, "action": "error", "content": existing_text, "delete_file": False, "error": "Unknown target"}

    state, start_idx, end_excl = _find_marker_span(existing_text)
    if state == "none":
        return {"ok": True, "action": "not_present", "content": existing_text, "delete_file": False, "error": ""}
    if state == "conflict":
        return {
            "ok": False,
            "action": "marker_conflict",
            "content": existing_text,
            "delete_file": False,
            "error": f"文件 {target_meta['rel_path']} 标记不完整或重复，未执行移除。",
        }

    nl = _detect_newline(existing_text)
    before = existing_text[:start_idx].rstrip(" \t\r\n")
    after = existing_text[end_excl:].lstrip(" \t\r\n")

    if before and after:
        remaining = f"{before}{nl}{nl}{after}"
    elif before:
        remaining = f"{before}{nl}"
    elif after:
        remaining = f"{after}"
    else:
        remaining = ""

    stripped = remaining.strip()
    auto_shells = {
        "",
        target_meta.get("default_heading", "").strip(),
        target_meta.get("frontmatter", "").strip(),
    }
    if stripped in auto_shells:
        return {"ok": True, "action": "deleted", "content": "", "delete_file": True, "error": ""}

    if not remaining.endswith(nl):
        remaining += nl
    return {"ok": True, "action": "removed", "content": remaining, "delete_file": False, "error": ""}


def _build_unified_diff(rel_path: str, old_text: Optional[str], new_text: str) -> Tuple[str, int, int]:
    old_lines = (old_text or "").splitlines()
    new_lines = new_text.splitlines()
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel_path}" if old_text is not None else "/dev/null",
            tofile=f"b/{rel_path}",
            lineterm="",
            n=3,
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return ("\n".join(diff_lines), added, removed)


def _atomic_write_text(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".vibedoc-proto-", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _inspect_single_target(
    workspace_dir: Path,
    target_meta: Dict[str, Any],
    languages: Sequence[Dict[str, Any]],
    lang_mode: str,
    sync_mode: str,
    local_tools: Dict[str, Any],
    include_diff: bool = True,
) -> Dict[str, Any]:
    rel_path = target_meta["rel_path"]
    tid = target_meta["id"]
    resolved, path_err = _validate_target_path(workspace_dir, rel_path)
    block_text, block_kind = render_block_for_target(tid, languages, lang_mode=lang_mode, sync_mode=sync_mode)

    base: Dict[str, Any] = {
        "id": tid,
        "rel_path": rel_path,
        "tool_zh": target_meta["tool_zh"],
        "tool_en": target_meta["tool_en"],
        "desc_zh": target_meta["desc_zh"],
        "desc_en": target_meta["desc_en"],
        "is_canonical": bool(target_meta.get("is_canonical")),
        "block_kind": block_kind,
        "block_text": block_text if include_diff else "",
        "exists": False,
        "has_protocol": False,
        "action": "create",
        "can_apply": True,
        "error": "",
        "added_lines": 0,
        "removed_lines": 0,
        "diff": "",
    }

    if path_err or resolved is None:
        env_info = _detect_target_environment(workspace_dir, target_meta, local_tools, has_protocol=False)
        base.update(env_info)
        base["recommended_selected"] = False
        base["action"] = "blocked"
        base["can_apply"] = False
        base["error"] = path_err or "Invalid target path"
        return base

    existing_text: Optional[str] = None
    if resolved.exists():
        base["exists"] = True
        try:
            existing_text = resolved.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            env_info = _detect_target_environment(workspace_dir, target_meta, local_tools, has_protocol=False)
            base.update(env_info)
            base["recommended_selected"] = False
            base["action"] = "blocked"
            base["can_apply"] = False
            base["error"] = f"文件 {rel_path} 不是有效的 UTF-8 编码，已跳过以防损坏。"
            return base
        except OSError as err:
            env_info = _detect_target_environment(workspace_dir, target_meta, local_tools, has_protocol=False)
            base.update(env_info)
            base["recommended_selected"] = False
            base["action"] = "blocked"
            base["can_apply"] = False
            base["error"] = f"无法读取 {rel_path}: {err}"
            return base

        m_state, _, _ = _find_marker_span(existing_text)
        base["has_protocol"] = m_state == "valid"

    env_info = _detect_target_environment(workspace_dir, target_meta, local_tools, has_protocol=base["has_protocol"])
    base.update(env_info)

    merged = merge_protocol_block(existing_text, block_text, tid)
    base["action"] = merged["action"]
    base["can_apply"] = bool(merged["ok"])
    base["error"] = merged["error"]
    if not base["can_apply"]:
        base["recommended_selected"] = False

    if merged["ok"]:
        diff_text, added, removed = _build_unified_diff(rel_path, existing_text, merged["content"])
        base["added_lines"] = added
        base["removed_lines"] = removed
        if include_diff:
            base["diff"] = diff_text

    return base


def inspect_workspace_protocol(
    workspace_dir: Path,
    lang_mode: str = "bilingual",
    sync_mode: str = "pointer",
    target_ids: Optional[Sequence[str]] = None,
    include_diff: bool = False,
) -> Dict[str, Any]:
    """检测工作区 @AI:* 规范接入状态、多 Agent 环境特征，并可选返回逐文件 Diff 预览。"""
    ws_root = workspace_dir.resolve()
    mode = _normalize_lang_mode(lang_mode)
    s_mode = _normalize_sync_mode(sync_mode)
    languages = detect_workspace_languages(ws_root)
    full_block = render_protocol_block(languages, lang_mode=mode)
    local_tools = _detect_local_tools()

    selected_set = set(target_ids) if target_ids is not None else None
    targets_out: List[Dict[str, Any]] = []
    for meta in PROTOCOL_TARGETS:
        if selected_set is not None and meta["id"] not in selected_set:
            continue
        targets_out.append(
            _inspect_single_target(
                ws_root,
                meta,
                languages,
                lang_mode=mode,
                sync_mode=s_mode,
                local_tools=local_tools,
                include_diff=include_diff,
            )
        )

    installed_count = sum(1 for t in targets_out if t["has_protocol"])
    detected_count = sum(1 for t in targets_out if t["detected"])
    up_to_date_count = sum(1 for t in targets_out if t["action"] == "up_to_date")
    outdated_count = sum(1 for t in targets_out if t["has_protocol"] and t["action"] == "update")

    return {
        "ok": True,
        "schema_version": PROTOCOL_SCHEMA_VERSION,
        "lang_mode": mode,
        "sync_mode": s_mode,
        "workspace_path": str(ws_root),
        "workspace_name": ws_root.name,
        "initialized": installed_count > 0,
        "installed_count": installed_count,
        "detected_count": detected_count,
        "up_to_date_count": up_to_date_count,
        "outdated_count": outdated_count,
        "total_targets": len(targets_out),
        "detected_languages": languages,
        "protocol_block": full_block,
        "targets": targets_out,
    }


def apply_workspace_protocol(
    workspace_dir: Path,
    target_ids: Optional[Sequence[str]] = None,
    lang_mode: str = "bilingual",
    sync_mode: str = "pointer",
) -> Dict[str, Any]:
    """按所选目标文件与同步模式（pointer / inline）安全、幂等、原子地写入规范区块。"""
    ws_root = workspace_dir.resolve()
    mode = _normalize_lang_mode(lang_mode)
    s_mode = _normalize_sync_mode(sync_mode)

    if target_ids is None:
        inspected = inspect_workspace_protocol(ws_root, lang_mode=mode, sync_mode=s_mode, include_diff=False)
        requested = [t["id"] for t in inspected["targets"] if t["recommended_selected"] and t["can_apply"]]
        if not requested:
            requested = ["agents_md"]
    else:
        requested = list(target_ids)

    if not requested:
        return {"ok": False, "error": "请至少选择一个要导入的规范文件。"}

    unknown = [tid for tid in requested if tid not in TARGET_BY_ID]
    if unknown:
        return {"ok": False, "error": f"不支持的规范目标：{', '.join(unknown)}"}

    languages = detect_workspace_languages(ws_root)

    results: List[Dict[str, Any]] = []
    counts = {"created": 0, "appended": 0, "updated": 0, "up_to_date": 0, "failed": 0}

    for tid in requested:
        meta = TARGET_BY_ID[tid]
        rel_path = meta["rel_path"]
        resolved, path_err = _validate_target_path(ws_root, rel_path)
        if path_err or resolved is None:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": path_err or "Invalid path"})
            continue

        existing_text: Optional[str] = None
        if resolved.exists():
            try:
                existing_text = resolved.read_bytes().decode("utf-8")
            except Exception as err:
                counts["failed"] += 1
                results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": str(err)})
                continue

        block_text, _ = render_block_for_target(tid, languages, lang_mode=mode, sync_mode=s_mode)
        merged = merge_protocol_block(existing_text, block_text, tid)
        if not merged["ok"]:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": merged["action"], "error": merged["error"]})
            continue

        action = merged["action"]
        if action == "up_to_date":
            counts["up_to_date"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "up_to_date", "error": ""})
            continue

        try:
            _atomic_write_text(resolved, merged["content"])
        except Exception as err:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": str(err)})
            continue

        if action == "create":
            counts["created"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "created", "error": ""})
        elif action == "append":
            counts["appended"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "appended", "error": ""})
        else:
            counts["updated"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "updated", "error": ""})

    refreshed = inspect_workspace_protocol(ws_root, lang_mode=mode, sync_mode=s_mode, include_diff=True)
    return {
        "ok": counts["failed"] == 0,
        "partial_ok": (counts["created"] + counts["appended"] + counts["updated"] + counts["up_to_date"]) > 0,
        "counts": counts,
        "results": results,
        "status": refreshed,
    }


def remove_workspace_protocol(
    workspace_dir: Path,
    target_ids: Optional[Sequence[str]] = None,
    lang_mode: str = "bilingual",
    sync_mode: str = "pointer",
) -> Dict[str, Any]:
    """仅从所选目标文件中安全移除 VibeDoc 协议区块（完整保留用户自定义内容）。"""
    ws_root = workspace_dir.resolve()
    mode = _normalize_lang_mode(lang_mode)
    s_mode = _normalize_sync_mode(sync_mode)
    requested = list(target_ids) if target_ids is not None else [t["id"] for t in PROTOCOL_TARGETS]
    unknown = [tid for tid in requested if tid not in TARGET_BY_ID]
    if unknown:
        return {"ok": False, "error": f"不支持的规范目标：{', '.join(unknown)}"}

    results: List[Dict[str, Any]] = []
    counts = {"removed": 0, "deleted": 0, "not_present": 0, "failed": 0}

    for tid in requested:
        meta = TARGET_BY_ID[tid]
        rel_path = meta["rel_path"]
        resolved, path_err = _validate_target_path(ws_root, rel_path)
        if path_err or resolved is None:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": path_err or "Invalid path"})
            continue

        if not resolved.exists():
            counts["not_present"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "not_present", "error": ""})
            continue

        try:
            existing_text = resolved.read_bytes().decode("utf-8")
        except Exception as err:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": str(err)})
            continue

        out = remove_protocol_block(existing_text, tid)
        if not out["ok"]:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": out["action"], "error": out["error"]})
            continue

        if out["action"] == "not_present":
            counts["not_present"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "not_present", "error": ""})
            continue

        try:
            if out["delete_file"]:
                resolved.unlink()
                counts["deleted"] += 1
                results.append({"id": tid, "rel_path": rel_path, "status": "deleted", "error": ""})
            else:
                _atomic_write_text(resolved, out["content"])
                counts["removed"] += 1
                results.append({"id": tid, "rel_path": rel_path, "status": "removed", "error": ""})
        except Exception as err:
            counts["failed"] += 1
            results.append({"id": tid, "rel_path": rel_path, "status": "failed", "error": str(err)})

    refreshed = inspect_workspace_protocol(ws_root, lang_mode=mode, sync_mode=s_mode, include_diff=True)
    return {
        "ok": counts["failed"] == 0,
        "counts": counts,
        "results": results,
        "status": refreshed,
    }
