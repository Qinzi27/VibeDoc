# -*- coding: utf-8 -*-
"""
VibeDoc 项目文件夹扫描与项目类型识别器 (Project Folder Scanner & Type Detector)

支持：
1. 任意本地项目文件夹递归扫描（自动过滤 .git / node_modules / __pycache__ 等噪音目录）
2. 自动识别项目类型：
   - 🧩 AI Skill 模块 (根目录含 SKILL.md，识别 scripts/、references/、examples/、resources/)
   - 🧩 AI Skills 集合库 (包含多个子目录 SKILL.md 的 Skills 仓库)
   - 🔌 AI Plugin 插件包 (含 plugin.json / .claude-plugin)
   - 🐍 Python 项目 (含 pyproject.toml / requirements.txt 或以 .py 为主)
   - ⚡ JavaScript / Node 项目 (含 package.json 或以 .js/.mjs/.ts 为主)
   - 📚 架构与文档库 (以 .md / .txt 为主)
3. 提取 SKILL.md 的 YAML Frontmatter (name / description) 与子目录结构摘要
"""

import os
import re
from pathlib import Path
from typing import Dict, List, Any, Optional

from core.languages import (
    LANGUAGE_SPECS,
    get_code_extensions,
    get_doc_extensions,
    get_language_by_filename,
    get_supported_extensions,
)

SUPPORTED_EXTS = get_supported_extensions()

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".gradle",
    ".cache",
    "Pods",
    "DerivedData",
    "coverage",
    ".idea",
    ".vscode",
    ".system_generated",
    ".vibedoc",
    "VibeDoc.app",
    "VibeDoc.exe.WebView2",
    ".pytest_cache",
    ".mypy_cache",
}


def is_map_directory(name: str) -> bool:
    """Use identical directory boundaries for live, proposed and Git maps."""
    return ((not name.startswith(".") or name == ".claude-plugin")
            and name not in IGNORED_DIRS
            and name not in {"site-packages", "vendor", "virtualenv", "target", "venv3"}
            and not name.endswith((".app", ".egg-info")))


def extract_skill_frontmatter(md_path: Path) -> Dict[str, str]:
    """从 SKILL.md 顶部提取 YAML Frontmatter 中的 name 与 description"""
    info = {"name": md_path.parent.name, "description": ""}
    try:
        text = md_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return info

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return info

    fm_lines: List[str] = []
    for line in lines[1:60]:
        if line.strip() in ("---", "..."):
            break
        fm_lines.append(line)

    current_key = ""
    desc_parts: List[str] = []
    for raw_l in fm_lines:
        kv = re.match(r"^([a-zA-Z0-9_-]+)\s*:\s*(.*)$", raw_l)
        if kv:
            current_key = kv.group(1).strip().lower()
            val = kv.group(2).strip().strip("'\"")
            if current_key == "name" and val:
                info["name"] = val
            elif current_key == "description":
                if val and val not in ("|", ">", "|-", ">-"):
                    desc_parts.append(val)
        elif current_key == "description" and (raw_l.startswith("  ") or raw_l.startswith("\t")):
            if raw_l.strip():
                desc_parts.append(raw_l.strip())

    if desc_parts:
        info["description"] = " ".join(desc_parts)
    return info


def scan_workspace_files(workspace_dir: Path, app_root_dir: Path, max_depth: int = 4,
                         *, map_stats: Optional[dict] = None, include_app: bool = False) -> List[str]:
    """扫描目标项目文件夹下的支持文档与代码文件（返回相对路径列表）"""
    workspace_dir = workspace_dir.resolve()
    app_root_dir = app_root_dir.resolve()

    collected: List[str] = []
    # Map requests can look deeper than the navigator. Keep their traversal bounded.
    remaining_entries = 16000
    def partial():
        if map_stats is not None:
            map_stats["truncated"] = True

    HIGH_PRIORITY_DIRS = {
        "skills": 0,
        "skill": 1,
        "docs": 2,
        "doc": 3,
        "src": 4,
        "core": 5,
        "scripts": 6,
        "references": 7,
        "resources": 8,
        "examples": 9,
    }
    LOW_PRIORITY_DIRS = {
        "templates": 80,
        "attempts": 90,
        "outputs": 95,
        "output": 96,
        "logs": 97,
        "tmp": 98,
        "temp": 99,
    }

    def _dir_sort_key(d: Path):
        low = d.name.lower()
        if low in HIGH_PRIORITY_DIRS:
            return (0, HIGH_PRIORITY_DIRS[low], low)
        if low in LOW_PRIORITY_DIRS:
            return (2, LOW_PRIORITY_DIRS[low], low)
        return (1, 50, low)

    doc_exts = get_doc_extensions()
    code_exts = get_code_extensions()

    def _file_sort_key(f: Path):
        low = f.name.lower()
        ext = f.suffix.lower()
        if low == "skill.md":
            return (0, low)
        if low == "readme.md":
            return (1, low)
        if ext in doc_exts:
            return (2, low)
        if ext in code_exts:
            return (3, low)
        return (4, low)

    def _walk(current: Path, depth: int):
        nonlocal remaining_entries
        if depth > max_depth or (map_stats is not None and (remaining_entries <= 0 or len(collected) >= 1600)):
            partial()
            return
        try:
            if map_stats is not None:
                from itertools import islice
                entries = list(islice(current.iterdir(), remaining_entries + 1))
                if len(entries) > remaining_entries:
                    partial()
                entries = entries[:remaining_entries]
                remaining_entries -= len(entries)
            else:
                entries = list(current.iterdir())
        except OSError:
            partial()
            return

        files_in_dir = []
        dirs_in_dir = []
        for entry in entries:
            if map_stats is not None and entry.is_symlink():
                continue
            if entry.name.startswith(".") and entry.name not in (".claude-plugin",):
                continue
            if entry.is_dir():
                visible = (is_map_directory(entry.name) if map_stats is not None else
                           entry.name not in IGNORED_DIRS and not entry.name.endswith(".app"))
                if visible:
                    dirs_in_dir.append(entry)
            elif entry.is_file():
                if entry.suffix.lower() in SUPPORTED_EXTS:
                    files_in_dir.append(entry)

        for f in sorted(files_in_dir, key=_file_sort_key):
            if map_stats is not None and len(collected) >= 1600:
                partial()
                return
            rel = str(f.relative_to(workspace_dir)).replace("\\", "/")
            if rel not in collected:
                collected.append(rel)

        for d in sorted(dirs_in_dir, key=_dir_sort_key):
            _walk(d, depth + 1)

    # 若当前处于默认 VibeDoc 自身根目录，保持精简示例视图（仅展示 examples/ 及其子项目与根目录文档）
    if workspace_dir == app_root_dir and not include_app:
        examples_dir = workspace_dir / "examples"
        if examples_dir.is_dir() and not examples_dir.is_symlink():
            _walk(examples_dir, 1)
        for p in sorted(workspace_dir.iterdir(), key=_file_sort_key):
            if map_stats is not None and len(collected) >= 1600:
                partial()
                break
            if p.is_symlink():
                continue
            if (
                p.is_file()
                and p.suffix.lower() in SUPPORTED_EXTS
                and not p.name.startswith(".")
                and p.name != "app.py"
            ):
                rel = str(p.relative_to(workspace_dir)).replace("\\", "/")
                if rel not in collected:
                    collected.append(rel)
        return collected

    # 外部任意项目文件夹（如 skills 项目、Python/JS 仓库）：递归扫描完整目录结构
    _walk(workspace_dir, 0)
    return collected


def detect_project_profile(workspace_dir: Path, rel_files: List[str], app_root_dir: Path) -> Dict[str, Any]:
    """分析文件夹结构并识别项目类型（专门针对 AI Skills、Plugin、Python、JS/Node 与文档库优化）"""
    workspace_dir = workspace_dir.resolve()
    app_root_dir = app_root_dir.resolve()

    ext_counts: Dict[str, int] = {}
    skill_md_files: List[str] = []
    folder_counts: Dict[str, int] = {}

    for rel in rel_files:
        p = Path(rel)
        ext = p.suffix.lower()
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
        if p.name.upper() == "SKILL.MD":
            skill_md_files.append(rel)
        parts = rel.split("/")
        if len(parts) > 1:
            top = parts[0]
            folder_counts[top] = folder_counts.get(top, 0) + 1

    top_folders = [{"name": k, "count": v} for k, v in folder_counts.items()]

    has_root_skill = "SKILL.md" in rel_files or "skill.md" in rel_files
    has_sub_skills = len(skill_md_files) > (1 if has_root_skill else 0)
    has_plugin_json = any(r.endswith("plugin.json") for r in rel_files)
    has_package_json = "package.json" in rel_files or (workspace_dir / "package.json").exists()
    has_pyproject = (
        "pyproject.toml" in rel_files
        or "requirements.txt" in rel_files
        or (workspace_dir / "pyproject.toml").exists()
        or (workspace_dir / "requirements.txt").exists()
    )

    skills_catalog: List[Dict[str, Any]] = []
    for smd in skill_md_files:
        full_smd = workspace_dir / smd
        meta = extract_skill_frontmatter(full_smd)
        skill_dir_prefix = str(Path(smd).parent).replace("\\", "/")
        prefix_filter = "" if skill_dir_prefix == "." else f"{skill_dir_prefix}/"
        sub_files = [f for f in rel_files if (not prefix_filter or f.startswith(prefix_filter))]
        scripts_cnt = sum(1 for f in sub_files if "/scripts/" in f"/{f}")
        refs_cnt = sum(1 for f in sub_files if "/references/" in f"/{f}" or "/resources/" in f"/{f}")
        examples_cnt = sum(1 for f in sub_files if "/examples/" in f"/{f}")
        skills_catalog.append({
            "name": meta["name"],
            "description": meta["description"],
            "path": smd,
            "folder": skill_dir_prefix,
            "scripts_count": scripts_cnt,
            "refs_count": refs_cnt,
            "examples_count": examples_cnt,
            "total_files": len(sub_files),
        })

    # 判定项目类型
    if workspace_dir == app_root_dir:
        proj_type = "vibedoc_workspace"
        type_icon = "✨"
        badge_zh = "VibeDoc 示例项目"
        badge_en = "VibeDoc Workspace"
        summary_zh = "内置多语言架构渲染示例 (.txt / .md / Web / 系统与脚本语言)"
        summary_en = "Built-in multi-language architecture examples"
    elif has_root_skill and not has_sub_skills:
        proj_type = "ai_skill_single"
        type_icon = "🧩"
        s_info = skills_catalog[0] if skills_catalog else {"name": workspace_dir.name, "description": ""}
        badge_zh = f"AI Skill 模块 · {s_info['name']}"
        badge_en = f"AI Skill · {s_info['name']}"
        summary_zh = s_info["description"] or "标准单体 Skill 结构 (含 SKILL.md 与配套脚本/参考文档)"
        summary_en = s_info["description"] or "Standard AI Skill package"
    elif len(skill_md_files) >= 1:
        proj_type = "ai_skills_collection"
        type_icon = "🧩"
        badge_zh = f"AI Skills 仓库 ({len(skill_md_files)} 个 Skill)"
        badge_en = f"AI Skills Repo ({len(skill_md_files)} Skills)"
        summary_zh = "包含多个子技能模块的 Skills 集合项目，支持按技能目录分组阅读"
        summary_en = "Multi-skill repository with SKILL.md modules, scripts, and references"
    elif has_plugin_json:
        proj_type = "ai_plugin"
        type_icon = "🔌"
        badge_zh = "AI Plugin 插件包"
        badge_en = "AI Plugin Bundle"
        summary_zh = "包含插件清单与扩展组件的项目"
        summary_en = "AI Plugin bundle with skills, hooks, or MCP configs"
    else:
        # 通用多语言项目识别：优先依据项目标记文件（tsconfig / Cargo.toml / go.mod 等），再依据主语言文件占比
        lang_counts: Dict[str, int] = {}
        for rel in rel_files:
            spec = get_language_by_filename(rel)
            if spec and spec.category in ("code", "markup", "style"):
                lang_counts[spec.id] = lang_counts.get(spec.id, 0) + 1

        matched_spec = None
        for spec in LANGUAGE_SPECS:
            if not spec.project_markers or not spec.project_type:
                continue
            if spec.id in ("python", "javascript", "commonjs"):
                continue
            for marker in spec.project_markers:
                if marker.startswith("*."):
                    suffix = marker[1:].lower()
                    if any(r.lower().endswith(suffix) for r in rel_files) or any(
                        p.name.lower().endswith(suffix) for p in workspace_dir.iterdir() if p.is_file()
                    ):
                        matched_spec = spec
                        break
                elif marker in rel_files or (workspace_dir / marker).exists():
                    matched_spec = spec
                    break
            if matched_spec:
                break

        ts_count = lang_counts.get("typescript", 0) + lang_counts.get("tsx", 0)
        js_count = lang_counts.get("javascript", 0) + lang_counts.get("commonjs", 0) + lang_counts.get("jsx", 0)
        py_count = lang_counts.get("python", 0)

        if matched_spec is not None:
            proj_type = matched_spec.project_type
            type_icon = matched_spec.icon
            badge_zh = matched_spec.project_badge_zh
            badge_en = matched_spec.project_badge_en
            summary_zh = matched_spec.project_summary_zh
            summary_en = matched_spec.project_summary_en
        elif ts_count > 0 and ts_count >= py_count and ts_count >= js_count:
            proj_type = "ts_project"
            type_icon = "🔷"
            badge_zh = "TypeScript 项目"
            badge_en = "TypeScript Project"
            summary_zh = "TypeScript 类型化前端或 Node 工程"
            summary_en = "Typed TypeScript application or library"
        elif has_package_json or (js_count + ts_count) > py_count:
            proj_type = "js_node_project"
            type_icon = "⚡"
            badge_zh = "JavaScript / Node 项目"
            badge_en = "JS / Node Project"
            summary_zh = "前端或 Node.js 模块工程"
            summary_en = "JavaScript / ES Module project"
        elif has_pyproject or py_count > 0:
            proj_type = "python_project"
            type_icon = "🐍"
            badge_zh = "Python 项目"
            badge_en = "Python Project"
            summary_zh = "Python 源码与脚本工程"
            summary_en = "Python module and script project"
        elif lang_counts:
            dominant_id = max(lang_counts.items(), key=lambda kv: kv[1])[0]
            dom_spec = next((s for s in LANGUAGE_SPECS if s.id == dominant_id), None)
            if dom_spec and dom_spec.project_type:
                proj_type = dom_spec.project_type
                type_icon = dom_spec.icon
                badge_zh = dom_spec.project_badge_zh
                badge_en = dom_spec.project_badge_en
                summary_zh = dom_spec.project_summary_zh
                summary_en = dom_spec.project_summary_en
            else:
                proj_type = "markdown_docs"
                type_icon = "📚"
                badge_zh = "架构与文档项目"
                badge_en = "Markdown & Docs Repo"
                summary_zh = "纯文本与 Markdown 规范文档集合"
                summary_en = "Plain text and Markdown documentation repository"
        else:
            proj_type = "markdown_docs"
            type_icon = "📚"
            badge_zh = "架构与文档项目"
            badge_en = "Markdown & Docs Repo"
            summary_zh = "纯文本与 Markdown 规范文档集合"
            summary_en = "Plain text and Markdown documentation repository"

    from core.platform_utils import format_display_path

    full_str = str(workspace_dir)
    display_path = format_display_path(workspace_dir)

    return {
        "path": full_str,
        "root_path": full_str,
        "name": workspace_dir.name,
        "root_name": workspace_dir.name,
        "display_path": display_path,
        "is_default": workspace_dir == app_root_dir,
        "is_default_workspace": workspace_dir == app_root_dir,
        "type_id": proj_type,
        "project_type": proj_type,
        "type_icon": type_icon,
        "type_label_zh": badge_zh,
        "type_label_en": badge_en,
        "badge_zh": f"{type_icon} {badge_zh}",
        "badge_en": f"{type_icon} {badge_en}",
        "summary_zh": summary_zh,
        "summary_en": summary_en,
        "total_files": len(rel_files),
        "ext_counts": ext_counts,
        "top_folders": top_folders,
        "skills": skills_catalog,
    }
