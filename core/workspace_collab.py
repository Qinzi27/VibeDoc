# -*- coding: utf-8 -*-
"""
VibeDoc 跨文件多模块协作编排引擎 (Cross-File Multi-Module Collaboration Engine)

职责：
1. 工作区语义索引 (Workspace Governance & Dependency Index)：
   - 扫描工作区全部支持文件，提取每个文件的语言类型、行数、模块分组、1 行摘要、
     @AI:* 五类标签计数与治理等级（edit_target / protected / annotated / plain）。
   - 解析跨文件引用与依赖边（Python import、JS/TS import/require、Shell 脚本调用、
     Markdown 链接与行内路径引用），构建上下游拓扑图。
2. 智能关联推荐 (Related Module Discovery)：
   - 基于当前焦点文件或其所属模块，自动发现上下游依赖与同模块规范文档，并给出建议协作角色。
3. 跨文件多模块上下文编排与交接包编译 (Multi-File Bundle Compiler)：
   - 支持为工作集中的每个文件独立指派协作角色：
     * edit      (AI 协同修改：遵循文件内部 @AI:LOCK / EDIT / SKIP 编译规则)
     * reference (只读接口参考：自动折叠实现体，仅暴露导出/函数签名与摘要，显著省 Token)
     * contract  (全局红线与契约：置顶为跨文件共同约束规范)
     * full      (完整只读背景：全文提供给 AI 参阅)
   - 汇总全局 @AI:CONSTRAINT、跨文件 @AI:LOCK 保护接口清单、缺失上下游依赖提醒、
     逐文件 Token 预算分布，并生成便携 Markdown Prompt 与结构化 JSON 交接包。
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import stat
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from core.collab import (
    _estimate_tokens,
    _format_comment,
    build_protocol_system_prompt,
    compile_collab_packet,
)
from core.languages import LanguageSpec, get_language_by_filename
from core.parser import END_TAG_RE, TAG_LINE_RE, parse_document

VALID_FILE_ROLES = ("edit", "reference", "contract", "full")

FILE_ROLE_META: Dict[str, Dict[str, str]] = {
    "edit": {
        "label_zh": "✏️ AI 协同修改",
        "label_en": "✏️ AI Co-Edit",
        "short_zh": "协同修改",
        "short_en": "Co-Edit",
        "desc_zh": "遵循内部 @AI:LOCK/EDIT/SKIP 边界，授权 AI 聚焦修改",
        "desc_en": "Honors internal @AI:* blocks; authorized AI edit target",
    },
    "reference": {
        "label_zh": "🔒 只读接口参考",
        "label_en": "🔒 Read-Only API",
        "short_zh": "接口参考",
        "short_en": "API Ref",
        "desc_zh": "自动折叠实现细节，仅暴露接口签名与作用注释（只读、省 Token）",
        "desc_en": "Auto-folds bodies to signatures & summaries (read-only, token-saving)",
    },
    "contract": {
        "label_zh": "🛡️ 全局红线契约",
        "label_en": "🛡️ Global Contract",
        "short_zh": "全局契约",
        "short_en": "Contract",
        "desc_zh": "置顶作为跨文件硬性架构规范与共享红线（只读）",
        "desc_en": "Pinned at top as cross-file architectural contract & constraints",
    },
    "full": {
        "label_zh": "📘 完整背景阅读",
        "label_en": "📘 Full Context",
        "short_zh": "完整背景",
        "short_en": "Full Read",
        "desc_zh": "完整保留原文供 AI 参考，但禁止 AI 修改此文件",
        "desc_en": "Full read-only context for AI; modifications prohibited",
    },
}

_MAX_INDEX_FILE_BYTES = 300_000
_MAX_MAP_REFERENCES = 6000
_MAX_REFERENCE_SECONDS = 2.0

_PY_IMPORT_RE = re.compile(r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import|import\s+([A-Za-z0-9_.,\s]+))")
_JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]+\s+from\s+)?|export\s+[^'"]+\s+from\s+|require(?:\.resolve)?\s*\(\s*)['"]([^'"]+)['"]"""
)
_JS_EXTENSIONS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx", ".jsx")
_TS_CONFIG_NAMES = ("tsconfig.json", "jsconfig.json")
_MAX_TS_CONFIG_BYTES = 128 * 1024
# Keep strings and comments intact so examples in them cannot open an import.
_JS_MAP_TOKEN = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"""
    r"""'(?:\\[\s\S]|[^'\\])*(?:'|\Z)|"(?:\\[\s\S]|[^"\\])*(?:"|\Z)|"""
    r"""`(?:\\[\s\S]|[^`\\])*(?:`|\Z)|[\w$]+|\S"""
)
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#?\s]+)")
_INLINE_PATH_RE = re.compile(
    r"(?:`|\b|\./|\../)([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.(?:py|js|mjs|cjs|ts|tsx|jsx|md|txt|sh|go|rs|html|css|json|yaml|yml|sql|rb|lua|r|jl|java|kt|swift|c|cpp|h|hpp))\b"
)
_TOP_HEADING_RE = re.compile(r"^\s*#\s+(.+?)\s*$")
_YAML_TITLE_RE = re.compile(r"^(?:title|name|description)\s*:\s*(.+)$", re.IGNORECASE)


def _normalize_rel_path(base_dir: str, rel_target: str) -> str:
    combined = f"{base_dir}/{rel_target}" if base_dir else rel_target
    parts = combined.replace("\\", "/").split("/")
    stack: List[str] = []
    for p in parts:
        if not p or p == ".":
            continue
        if p == "..":
            if stack:
                stack.pop()
        else:
            stack.append(p)
    return "/".join(stack)


def _skill_folders(rel_files: Iterable[str]) -> Set[str]:
    """Find module boundaries in a single inventory of workspace-relative paths."""
    return {Path(rel).parent.as_posix() for rel in rel_files if Path(rel).name.upper() == "SKILL.MD"}


def _infer_module_key(rel_path: str, skill_folders: Set[str]) -> Tuple[str, str, bool]:
    """
    为每个文件推导清晰的逻辑模块分组 (module_id, module_label, is_skill)。
    优先匹配 SKILL.md 所在子项目（如 skills/my_skill），其次按目录层级归纳，根目录文件归入 Root。
    """
    norm = rel_path.replace("\\", "/")
    for sf in sorted(skill_folders, key=len, reverse=True):
        if sf == ".":
            continue
        if norm == sf or norm.startswith(sf + "/"):
            short_name = sf.split("/")[-1]
            return sf, short_name, True

    parts = norm.split("/")
    if len(parts) == 1:
        return "__root__", "Root", False
    if parts[0] == "examples" and len(parts) >= 3:
        mod_id = f"{parts[0]}/{parts[1]}"
        return mod_id, parts[1], mod_id in skill_folders
    return parts[0], parts[0], parts[0] in skill_folders


def _extract_file_summary(text: str, filename: str, lang_spec: Optional[LanguageSpec]) -> str:
    """快速提取文件的 1 行用途摘要（YAML title / Markdown H1 / 模块 Docstring / 首段有意义注释）。"""
    lines = text.splitlines()[:55]
    if not lines:
        return ""

    # 1. Markdown YAML Frontmatter title/description 或 H1
    if lines[0].strip() == "---":
        title = ""
        desc = ""
        for ln in lines[1:30]:
            if ln.strip() in ("---", "..."):
                break
            m = _YAML_TITLE_RE.match(ln.strip())
            if m:
                k = ln.strip().split(":", 1)[0].strip().lower()
                v = m.group(1).strip().strip("'\"")
                if k in ("title", "name") and v and not title:
                    title = v
                elif k == "description" and v and v not in ("|", ">", "|-", ">-") and not desc:
                    desc = v
        if title:
            return title[:96]
        if desc:
            return desc[:96]

    # 2. TXT ==== 横幅标题
    if filename.lower().endswith(".txt"):
        for idx, ln in enumerate(lines[:12]):
            if re.match(r"^[=-]{4,}$", ln.strip()) and idx + 1 < len(lines):
                cand = lines[idx + 1].strip()
                if cand and not re.match(r"^[=-]{4,}$", cand):
                    return cand[:96]

    # 3. Python / JS / Shell / 通用语言 Docstring 或顶部说明注释
    in_triple = False
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if s.startswith(("#!", "# -*-", "# coding")):
            continue
        if TAG_LINE_RE.match(s) or END_TAG_RE.match(s):
            continue
        if s.startswith(('"""', "'''")):
            quote = s[:3]
            inner = s[3:]
            if inner.endswith(quote) and len(inner) >= 3:
                cleaned = inner[:-3].strip()
                if cleaned:
                    return cleaned[:96]
            else:
                in_triple = True
                if inner.strip():
                    return inner.strip()[:96]
            continue
        if in_triple:
            if s.endswith(('"""', "'''")):
                cleaned = s[:-3].strip()
                if cleaned:
                    return cleaned[:96]
                in_triple = False
                continue
            return s[:96]
        if filename.lower().endswith((".md", ".markdown", ".mdx", ".mdc")):
            hm = _TOP_HEADING_RE.match(s)
            if hm:
                return hm.group(1).strip()[:96]
            if not s.startswith(("```", ">", "|", "---")):
                return re.sub(r"[*_`#]+", "", s).strip()[:96]
        if s.startswith(("#", "//", "--", "/*", "*")):
            cleaned = re.sub(r"^(?:#+|//+|/+|\*+|--+)\s*", "", s).rstrip(" */=-").strip()
            if cleaned and not re.match(r"^[-=*_~]{3,}$", cleaned) and not cleaned.startswith("@AI:"):
                return cleaned[:96]
        # 遇到实际代码语句则停止顶部摘要探测，避免返回 import 噪声
        if s.startswith(("import ", "from ", "const ", "let ", "var ", "export ", "package ", "use ")):
            continue
        break
    return ""


def _resolve_workspace_reference(
    raw_ref: str,
    source_path: str,
    file_set: Set[str],
    all_files: List[str],
    py_module_map: Dict[str, str],
) -> Optional[str]:
    """将 import / 链接 / 路径字符串解析为工作区内的真实相对路径。"""
    ref = (raw_ref or "").strip().strip("'\"`()<>")
    if not ref or ref.startswith(("http://", "https://", "mailto:", "#", "node:", "data:")):
        return None
    ref = ref.split("#", 1)[0].split("?", 1)[0].strip()
    if not ref:
        return None

    # 1. Python 点分模块路径直接查表
    if ref in py_module_map:
        target = py_module_map[ref]
        return target if target != source_path else None

    src_dir = source_path.rsplit("/", 1)[0] if "/" in source_path else ""
    candidates: List[str] = []

    # 2. 相对路径（同目录或 ../）与根相对路径
    rel_norm = _normalize_rel_path(src_dir, ref) if src_dir else _normalize_rel_path("", ref)
    root_norm = _normalize_rel_path("", ref)
    for base in (rel_norm, root_norm):
        if not base:
            continue
        candidates.append(base)
        if "." not in base.rsplit("/", 1)[-1]:
            for ext in (".py", ".cjs", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".md", ".txt", ".sh"):
                candidates.append(base + ext)
            candidates.append(base + "/index.cjs")
            candidates.append(base + "/index.js")
            candidates.append(base + "/index.mjs")
            candidates.append(base + "/index.ts")
            candidates.append(base + "/__init__.py")

    for cand in candidates:
        if cand in file_set and cand != source_path:
            return cand

    # 3. 尾缀精确匹配（例如在 README 中引用 scripts/guardrail_engine.py）
    cleaned = ref.lstrip("./")
    if "/" in cleaned:
        suffix = "/" + cleaned
        for f in all_files:
            if f != source_path and (f == cleaned or f.endswith(suffix)):
                return f
    return None


def _strip_jsonc(text: str) -> str:
    """Strip // and /* */ comments and trailing commas from tsconfig/jsconfig JSONC."""
    out: List[str] = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2 if i + 1 < n else 0
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def _norm_ts_rel(raw: str, base_url: str = "") -> Optional[str]:
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s or "\\" in s or "\x00" in s or s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        return None
    joined = posixpath.join(base_url, s) if base_url else s
    norm = posixpath.normpath(joined)
    if norm == ".":
        return ""
    if norm.startswith("..") or norm.startswith("/"):
        return None
    return norm


def _parse_ts_path_aliases(raw: bytes) -> Optional[Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]]]:
    """Parse compilerOptions.baseUrl and compilerOptions.paths from tsconfig/jsconfig bytes."""
    if not raw or len(raw) > _MAX_TS_CONFIG_BYTES:
        return None
    try:
        text = raw.decode("utf-8-sig")
        doc = json.loads(_strip_jsonc(text))
    except (UnicodeError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict):
        return None
    opts = doc.get("compilerOptions")
    if not isinstance(opts, dict):
        return None

    base_url: Optional[str] = None
    if "baseUrl" in opts:
        raw_base = opts.get("baseUrl")
        if isinstance(raw_base, str):
            norm_base = _norm_ts_rel(raw_base)
            if norm_base is not None:
                base_url = norm_base

    rules: List[Tuple[str, str, Tuple[str, ...]]] = []
    raw_paths = opts.get("paths")
    if isinstance(raw_paths, dict):
        for pattern, targets in list(raw_paths.items())[:64]:
            if not isinstance(pattern, str) or not pattern or "\\" in pattern or pattern.count("*") > 1:
                continue
            if not isinstance(targets, list) or not targets:
                continue
            if "*" in pattern:
                prefix, suffix = pattern.split("*", 1)
            else:
                prefix, suffix = pattern, ""
            norm_targets: List[str] = []
            for t in targets[:8]:
                if not isinstance(t, str) or not t or "\\" in t or t.count("*") > 1:
                    continue
                if ("*" in pattern) != ("*" in t):
                    continue
                # Normalize prefix/suffix relative to baseUrl safely using a placeholder.
                if "*" in t:
                    probe = _norm_ts_rel(t.replace("*", "__VIBEDOC_WILDCARD__"), base_url or "")
                    if probe is None or "__VIBEDOC_WILDCARD__" not in probe:
                        continue
                    norm_targets.append(probe.replace("__VIBEDOC_WILDCARD__", "*"))
                else:
                    norm_t = _norm_ts_rel(t, base_url or "")
                    if norm_t:
                        norm_targets.append(norm_t)
            if norm_targets:
                rules.append((prefix, suffix, tuple(norm_targets)))

    if base_url is None and not rules:
        return None

    # TypeScript specificity order: exact matches (encoded with suffix=None? No: check wildcard flag),
    # then longest prefix, then longest suffix. Store exact patterns cleanly via sentinel or keep pattern string.
    rules.sort(key=lambda item: (
        0 if not any("*" in t for t in item[2]) else 1,
        -len(item[0]),
        -len(item[1]),
        item[0],
        item[1],
    ))
    return base_url, tuple(rules)


def _ts_aliases_from_sources(sources: Dict[str, bytes]) -> Optional[Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]]]:
    for cfg in _TS_CONFIG_NAMES:
        raw = sources.get(cfg)
        if raw is not None:
            return _parse_ts_path_aliases(raw)
    return None


def _ts_aliases_from_disk(ws: Path, file_set: Set[str]) -> Optional[Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]]]:
    for cfg in _TS_CONFIG_NAMES:
        if cfg not in file_set:
            continue
        target = ws / cfg
        try:
            info = target.lstat()
            if (not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                    or info.st_size > _MAX_TS_CONFIG_BYTES
                    or target.resolve(strict=True) != target):
                return None
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(target, flags), "rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    return None
                raw = stream.read(_MAX_TS_CONFIG_BYTES + 1)
            return _parse_ts_path_aliases(raw)
        except (OSError, RuntimeError):
            return None
    return None


def _resolve_js_candidate(base: str, files: Set[str]) -> Optional[str]:
    if not base or base.startswith("..") or base == ".":
        return None
    if base in files:
        return base
    index = posixpath.normpath(posixpath.join(base, "index"))
    candidates = [stem + ext for stem in (base, index)
                  for ext in (*_JS_EXTENSIONS, ".json") if stem + ext in files]
    if len(candidates) != 1:
        return None
    return candidates[0]


def _resolve_ts_alias(
    ref: str,
    files: Set[str],
    path_aliases: Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]],
) -> Optional[str]:
    if not ref or ref.startswith("/") or "\\" in ref or "\x00" in ref:
        return None
    base_url, rules = path_aliases
    for prefix, suffix, targets in rules:
        is_wildcard = any("*" in t for t in targets)
        if not is_wildcard:
            if ref != prefix:
                continue
            matched = ""
        else:
            if not ref.startswith(prefix) or (suffix and not ref.endswith(suffix)):
                continue
            if len(ref) < len(prefix) + len(suffix):
                continue
            matched = ref[len(prefix): len(ref) - len(suffix) if suffix else len(ref)]
        found = []
        for t in targets:
            expanded = t.replace("*", matched, 1) if is_wildcard else t
            norm = posixpath.normpath(expanded)
            if norm.startswith("..") or norm.startswith("/"):
                continue
            cand = _resolve_js_candidate(norm, files)
            if cand and cand not in found:
                found.append(cand)
        if len(found) == 1:
            return found[0]
        if found:
            return None
        # Pattern matched in tsconfig paths but did not resolve to any local file.
        return None

    if base_url is not None:
        norm = posixpath.normpath(posixpath.join(base_url, ref) if base_url else ref)
        if not norm.startswith("..") and not norm.startswith("/"):
            return _resolve_js_candidate(norm, files)
    return None


def _js_map_imports(
    text: str,
    source: str,
    files: Set[str],
    *,
    lines: Optional[Dict[str, int]] = None,
    path_aliases: Optional[Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]]] = None,
) -> Iterable[str]:
    """Resolve static relative (and optional tsconfig/jsconfig alias) JS/TS imports against one captured inventory."""
    if not any(word in text for word in ("import", "export", "require")):
        return
    tokens, literal_lines = [], {}
    cursor, line = 0, 1
    for match in _JS_MAP_TOKEN.finditer(text):
        token = match[0]
        if token.startswith(("//", "/*")):
            continue
        # The module specifier can be several lines below the import keyword.
        if lines is not None and token[0] in ("'", '"'):
            line += text.count("\n", cursor, match.start())
            cursor = match.start()
            literal_lines[len(tokens)] = line
        tokens.append(token)
    declaration = False
    for i, token in enumerate(tokens):
        previous = tokens[i - 1] if i else ""
        if token in ("import", "export"):
            declaration = previous != "."
        elif token in (";", "=", "(", ":", "."):
            declaration = False
        if token[0] not in ("'", '"', "`"):
            continue
        static = declaration and previous in ("import", "from")
        declaration = False
        if token[0] == "`" or token[-1] != token[0] or "\\" in token:
            continue
        if not static:
            # Only a complete literal argument to require or require.resolve.
            if previous != "(" or tokens[i + 1:i + 2] != [")"]:
                continue
            start = i - (4 if tokens[i - 3:i] == [".", "resolve", "("] else 2)
            if start < 0 or tokens[start] != "require" or (start and tokens[start - 1] == "."):
                continue

        # No package, Python stem, workspace-root or suffix fallback. With
        # several possible extensions, choosing one could invent a cycle.
        ref = token[1:-1].split("?", 1)[0].split("#", 1)[0]
        if ref.startswith(("./", "../")) or ref in (".", ".."):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(source), ref))
            target = _resolve_js_candidate(base, files)
        elif path_aliases is not None:
            target = _resolve_ts_alias(ref, files, path_aliases)
        else:
            target = None
        if target and target != source:
            if lines is not None:
                lines.setdefault(target, literal_lines[i])
            yield target


def _extract_file_references(
    text: str,
    source_path: str,
    file_set: Set[str],
    all_files: List[str],
    py_module_map: Dict[str, str],
    *,
    map_mode: bool = False,
    path_aliases: Optional[Tuple[Optional[str], Tuple[Tuple[str, str, Tuple[str, ...]], ...]]] = None,
) -> List[Tuple[str, str]]:
    """从单个文件内容提取指向工作区内其他文件的 (target_path, edge_kind) 列表。"""
    found: Dict[str, str] = {}
    ext = Path(source_path).suffix.lower()

    if ext == ".py":
        for line in text.splitlines():
            m = _PY_IMPORT_RE.match(line)
            if not m:
                continue
            if m.group(1):
                mod = m.group(1).strip()
                if mod.startswith("."):
                    dots = len(mod) - len(mod.lstrip("."))
                    rest = mod.lstrip(".").replace(".", "/")
                    prefix = "../" * max(0, dots - 1) + rest
                    tgt = _resolve_workspace_reference(prefix, source_path, file_set, all_files, py_module_map)
                else:
                    tgt = _resolve_workspace_reference(mod, source_path, file_set, all_files, py_module_map)
                if tgt and tgt not in found:
                    found[tgt] = "import"
            elif m.group(2):
                for part in m.group(2).split(","):
                    mod = part.strip().split(" as ", 1)[0].strip()
                    tgt = _resolve_workspace_reference(mod, source_path, file_set, all_files, py_module_map)
                    if tgt and tgt not in found:
                        found[tgt] = "import"

    if ext in _JS_EXTENSIONS and map_mode:
        for target in _js_map_imports(text, source_path, file_set, path_aliases=path_aliases):
            found[target] = "import"
    elif ext in _JS_EXTENSIONS:
        for m in _JS_IMPORT_RE.finditer(text):
            raw_spec = m.group(1)
            tgt = _resolve_workspace_reference(raw_spec, source_path, file_set, all_files, py_module_map)
            if not tgt and path_aliases is not None:
                tgt = _resolve_ts_alias(raw_spec.split("?", 1)[0].split("#", 1)[0], file_set, path_aliases)
            if tgt and tgt != source_path and tgt not in found:
                found[tgt] = "import"

    if ext in (".md", ".markdown", ".mdx", ".mdc"):
        for m in _MD_LINK_RE.finditer(text):
            tgt = _resolve_workspace_reference(m.group(1), source_path, file_set, all_files, py_module_map)
            if tgt and tgt not in found:
                found[tgt] = "doc_ref"

    # 通用路径引用（Shell 调用脚本、Markdown 反引号路径、注释交叉引用等）
    for m in _INLINE_PATH_RE.finditer(text):
        tgt = _resolve_workspace_reference(m.group(1), source_path, file_set, all_files, py_module_map)
        if tgt and tgt not in found:
            found[tgt] = "script_ref" if ext in (".sh", ".bash", ".zsh") else "path_ref"

    return [(tgt, kind) for tgt, kind in found.items()]


def _python_module_map(rel_files: List[str]) -> Dict[str, str]:
    # 建立 Python 模块名 -> 相对路径映射表（支持 core.parser / scripts.guardrail_engine 等）
    py_module_map: Dict[str, str] = {}
    for rel in rel_files:
        if rel.lower().endswith(".py"):
            no_ext = rel[:-3]
            dotted = no_ext.replace("/", ".")
            py_module_map[dotted] = rel
            if dotted.endswith(".__init__"):
                py_module_map[dotted[: -len(".__init__")]] = rel
            stem = Path(rel).stem
            if stem not in ("__init__", "__main__", "app", "main"):
                py_module_map.setdefault(stem, rel)
    return py_module_map


def snapshot_edges(sources: Dict[str, bytes], imports: List[dict]) -> Optional[List[dict]]:
    """Resolve module-map links from one captured Git side, with no filesystem reads.

    The normal map overlays the Python AST imports on references by file pair.
    A bounded, partial reference list cannot be used to infer link removals.
    """
    deadline = time.monotonic() + _MAX_REFERENCE_SECONDS
    paths = sorted(sources)
    file_set = set(paths)
    modules = _python_module_map(paths)
    path_aliases = _ts_aliases_from_sources(sources)
    links = {}
    for path in paths:
        raw = sources[path]
        if len(raw) > _MAX_INDEX_FILE_BYTES or time.monotonic() >= deadline:
            return None
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        for target, kind in _extract_file_references(
            text, path, file_set, paths, modules, map_mode=True, path_aliases=path_aliases
        ):
            if path.lower().endswith(".py") and kind == "import":
                continue
            if len(links) >= _MAX_MAP_REFERENCES:
                return None
            links[path, target] = kind
    if time.monotonic() >= deadline:
        return None
    for edge in imports:
        links[edge["source"], edge["target"]] = "import"
    return [{"from": source, "to": target, "kind": kind}
            for (source, target), kind in sorted(links.items())]


def scan_workspace_collab_index(
    workspace_dir: Path,
    rel_files: List[str],
    *, map_stats: Optional[dict] = None,
) -> Dict[str, Any]:
    """
    构建整个工作区的语义治理与跨文件依赖索引，同时驱动：
    1. 侧边栏更清晰的多模式文件浏览器（目录树 / 模块分组 / 协作角色 + 微徽章）
    2. Lab 的跨文件多模块协作编排与上下游依赖雷达
    """
    ws = workspace_dir.resolve()
    remaining_bytes = 16 * 1024 * 1024
    file_set = set(rel_files)

    # 识别 Skill 目录作为天然模块分组边界
    skill_folders = _skill_folders(rel_files)

    py_module_map = _python_module_map(rel_files)
    path_aliases = _ts_aliases_from_disk(ws, file_set)

    files_meta: Dict[str, Dict[str, Any]] = {}
    outgoing_map: Dict[str, List[Dict[str, str]]] = {f: [] for f in rel_files}
    incoming_map: Dict[str, List[Dict[str, str]]] = {f: [] for f in rel_files}
    edges: List[Dict[str, str]] = []

    for rel in rel_files:
        lang_spec = get_language_by_filename(rel)
        mod_id, mod_label, is_skill_mod = _infer_module_key(rel, skill_folders)
        target = ws / rel
        text = ""
        try:
            limit = _MAX_INDEX_FILE_BYTES if map_stats is None else min(_MAX_INDEX_FILE_BYTES, remaining_bytes)
            if target.resolve(strict=True) == target and target.is_file() and target.stat().st_size <= limit:
                with target.open("rb") as stream:
                    raw = stream.read(limit + 1)
                remaining_bytes = max(0, remaining_bytes - len(raw))
                if len(raw) <= limit:
                    # Match Path.read_text's universal newlines for the legacy index.
                    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                elif map_stats is not None:
                    map_stats["truncated"] = True
            elif map_stats is not None:
                map_stats["truncated"] = True
        except (OSError, RuntimeError):
            if map_stats is not None:
                map_stats["truncated"] = True

        tag_counts = {"LOCK": 0, "EDIT": 0, "CONSTRAINT": 0, "CONTEXT": 0, "SKIP": 0}
        for ln in text.splitlines():
            tm = TAG_LINE_RE.match(ln)
            if tm:
                tag_key = tm.group(1).upper()
                if tag_key in tag_counts:
                    tag_counts[tag_key] += 1

        total_ai = sum(tag_counts.values())
        if tag_counts["EDIT"] > 0:
            governed_level = "edit_target"
        elif tag_counts["LOCK"] > 0 or tag_counts["CONSTRAINT"] > 0:
            governed_level = "protected"
        elif total_ai > 0:
            governed_level = "annotated"
        else:
            governed_level = "plain"

        refs = _extract_file_references(
            text, rel, file_set, rel_files, py_module_map, map_mode=map_stats is not None, path_aliases=path_aliases
        )
        for tgt, kind in refs:
            if map_stats is not None:
                # The project map uses unambiguous AST resolution for Python imports.
                if rel.lower().endswith(".py") and kind == "import":
                    continue
                if len(edges) >= _MAX_MAP_REFERENCES:
                    map_stats["truncated"] = True
                    break
            edge = {"from": rel, "to": tgt, "kind": kind}
            edges.append(edge)
            outgoing_map[rel].append({"path": tgt, "kind": kind})
            incoming_map[tgt].append({"path": rel, "kind": kind})

        lines_cnt = len(text.splitlines()) if text else 0
        files_meta[rel] = {
            "path": rel,
            "name": Path(rel).name,
            "dir": rel.rsplit("/", 1)[0] if "/" in rel else "",
            "module_id": mod_id,
            "module_label": mod_label,
            "is_skill_module": is_skill_mod,
            "language": lang_spec.to_public_dict() if lang_spec else {
                "id": "txt", "label": "Text", "tag": "TXT", "icon": "📄", "category": "doc"
            },
            "lines": lines_cnt,
            "chars": len(text),
            "tokens_est": _estimate_tokens(text),
            "tag_counts": tag_counts,
            "total_ai_tags": total_ai,
            "has_ai_tags": total_ai > 0,
            "governed_level": governed_level,
            "summary": _extract_file_summary(text, rel, lang_spec),
            "outgoing_refs": outgoing_map[rel],
            "incoming_refs": [],  # 稍后回填
            "outgoing_count": len(outgoing_map[rel]),
            "incoming_count": 0,
        }

    # 回填 incoming_refs 并汇总模块列表
    modules_acc: Dict[str, Dict[str, Any]] = {}
    governed_files_total = 0
    edit_files_total = 0

    for rel in rel_files:
        fm = files_meta[rel]
        fm["incoming_refs"] = incoming_map[rel]
        fm["incoming_count"] = len(incoming_map[rel])
        if fm["has_ai_tags"]:
            governed_files_total += 1
        if fm["tag_counts"]["EDIT"] > 0:
            edit_files_total += 1

        mid = fm["module_id"]
        if mid not in modules_acc:
            modules_acc[mid] = {
                "id": mid,
                "label": fm["module_label"],
                "is_skill": fm["is_skill_module"],
                "icon": "🧩" if fm["is_skill_module"] else ("📚" if mid == "__root__" else "📦"),
                "files": [],
                "file_count": 0,
                "governed_count": 0,
                "total_tokens_est": 0,
                "tag_totals": {"LOCK": 0, "EDIT": 0, "CONSTRAINT": 0, "CONTEXT": 0, "SKIP": 0},
            }
        mod = modules_acc[mid]
        mod["files"].append(rel)
        mod["file_count"] += 1
        mod["total_tokens_est"] += fm["tokens_est"]
        if fm["has_ai_tags"]:
            mod["governed_count"] += 1
        for k, v in fm["tag_counts"].items():
            mod["tag_totals"][k] += v

    modules_list = sorted(
        modules_acc.values(),
        key=lambda m: (
            0 if m["governed_count"] > 0 else 1,
            0 if m["is_skill"] else 1,
            -m["governed_count"],
            -m["file_count"],
            m["label"].lower(),
        ),
    )

    return {
        "ok": True,
        "files_meta": files_meta,
        "modules": modules_list,
        "edges": edges,
        "summary": {
            "total_files": len(rel_files),
            "governed_files": governed_files_total,
            "edit_target_files": edit_files_total,
            "module_count": len(modules_list),
            "edge_count": len(edges),
        },
    }


def _recommended_file_role(meta: Dict[str, Any], is_seed: bool = False) -> str:
    """根据文件类型与 @AI:* 标签分布给出默认跨文件协作角色。"""
    tc = meta.get("tag_counts") or {}
    cat = (meta.get("language") or {}).get("category", "doc")
    name_upper = (meta.get("name") or "").upper()
    if tc.get("EDIT", 0) > 0:
        return "edit"
    if tc.get("CONSTRAINT", 0) > 0 and tc.get("LOCK", 0) == 0 and cat == "doc":
        return "contract"
    if name_upper in ("SKILL.MD", "README.MD") or "policy" in name_upper.lower() or "spec" in name_upper.lower() or "blueprint" in name_upper.lower():
        return "contract"
    if is_seed and cat == "code":
        return "edit"
    if cat == "code":
        return "reference"
    return "contract" if tc.get("CONSTRAINT", 0) > 0 else "full"


def suggest_multifile_working_set(
    index: Dict[str, Any],
    seed_path: str = "",
    module_id: str = "",
    limit: int = 8,
) -> Dict[str, Any]:
    """
    基于当前文件或指定模块自动建议一组跨文件协作工作集（附带每个文件的推荐角色与关联原因）。
    """
    files_meta = index.get("files_meta") or {}
    selected: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def _add(path: str, role: str, reason_zh: str, reason_en: str):
        if path in seen or path not in files_meta or len(selected) >= limit:
            return
        seen.add(path)
        selected.append({
            "path": path,
            "role": role,
            "reason_zh": reason_zh,
            "reason_en": reason_en,
            "meta": files_meta[path],
        })

    if module_id:
        mod = next((m for m in index.get("modules", []) if m["id"] == module_id), None)
        if mod:
            # 优先加入含 EDIT / LOCK / CONSTRAINT 的文件，其次入口文档，再补齐其余核心文件
            ranked = sorted(
                mod["files"],
                key=lambda p: (
                    0 if files_meta[p]["tag_counts"]["EDIT"] > 0 else 1,
                    0 if files_meta[p]["has_ai_tags"] else 1,
                    0 if files_meta[p]["name"].upper() in ("SKILL.MD", "README.MD") else 1,
                    p,
                ),
            )
            for p in ranked[:limit]:
                fm = files_meta[p]
                role = _recommended_file_role(fm)
                _add(
                    p,
                    role,
                    f"同属模块「{mod['label']}」",
                    f"Member of module '{mod['label']}'",
                )
    elif seed_path and seed_path in files_meta:
        seed_meta = files_meta[seed_path]
        _add(
            seed_path,
            _recommended_file_role(seed_meta, is_seed=True),
            "当前焦点文件",
            "Active focus file",
        )
        # 1. 上游直接引用（当前文件依赖的模块）
        for ref in seed_meta.get("outgoing_refs", []):
            tgt = ref["path"]
            if tgt in files_meta:
                role = "contract" if files_meta[tgt]["language"]["category"] == "doc" else "reference"
                _add(tgt, role, f"被当前文件引用 ({ref['kind']})", f"Referenced by focus file ({ref['kind']})")
        # 2. 下游调用者（依赖当前文件的模块）
        for ref in seed_meta.get("incoming_refs", []):
            src = ref["path"]
            if src in files_meta:
                role = _recommended_file_role(files_meta[src])
                _add(src, role, f"引用了当前文件 ({ref['kind']})", f"Depends on focus file ({ref['kind']})")
        # 3. 同模块内其余带 @AI:* 标签的协作伙伴或入口说明文档
        seed_mod = seed_meta["module_id"]
        mod = next((m for m in index.get("modules", []) if m["id"] == seed_mod), None)
        if mod:
            siblings = sorted(
                [p for p in mod["files"] if p not in seen],
                key=lambda p: (
                    0 if files_meta[p]["has_ai_tags"] else 1,
                    0 if files_meta[p]["name"].upper() in ("SKILL.MD", "README.MD") else 1,
                    p,
                ),
            )
            for sib in siblings:
                if len(selected) >= limit:
                    break
                fm = files_meta[sib]
                if fm["has_ai_tags"] or fm["name"].upper() in ("SKILL.MD", "README.MD"):
                    _add(
                        sib,
                        _recommended_file_role(fm),
                        f"同属模块「{mod['label']}」的协作伙伴",
                        f"Sibling module partner in '{mod['label']}'",
                    )

    return {
        "ok": True,
        "seed_path": seed_path,
        "module_id": module_id,
        "items": selected,
    }


def _compile_reference_api_stub(text: str, filename: str, lang_spec: Optional[LanguageSpec]) -> str:
    """
    为 `reference`（只读接口参考）角色文件生成紧凑 API 存根：
    保留所有 @AI:CONSTRAINT 规则、文件头摘要以及每个函数/类/章节的签名与作用注释，
    自动折叠全部实现体，最大化释放跨文件上下文预算。
    """
    parsed = parse_document(text, filename=filename)
    lines: List[str] = [
        _format_comment(f"READ-ONLY API SURFACE ({filename}) — DO NOT MODIFY THIS FILE", lang_spec, filename)
    ]
    kept_any = False

    for seg in parsed["segments"]:
        kind = seg["kind"]
        tag = seg.get("tag")
        sig = (seg.get("signature") or "").strip()
        purpose = (seg.get("purpose_comment") or "").strip()

        if kind == "ai_block" and tag == "SKIP":
            continue
        if kind == "ai_block" and tag == "CONSTRAINT":
            lines.append(seg["raw_text"])
            kept_any = True
            continue
        if kind == "ai_block" and tag == "CONTEXT":
            lines.append(seg["raw_text"])
            kept_any = True
            continue

        if sig and not sig.lower().endswith("header"):
            badge = f"@AI:{tag}" if kind == "ai_block" and tag else "API"
            bhash = f" | hash:{seg['block_hash']}" if seg.get("block_hash") else ""
            lines.append(
                _format_comment(f"[{badge} · L{seg['start_line']}-L{seg['end_line']}{bhash}]", lang_spec, filename)
            )
            lines.append(sig)
            if purpose:
                indent = "    " if sig.endswith((":", "{")) else ""
                lines.append(f"{indent}{_format_comment(purpose, lang_spec, filename)}")
            if sig.endswith(":"):
                lines.append("    ...  # [Read-only reference body folded]")
            elif sig.endswith("{"):
                lines.append(f"    {_format_comment('[Read-only reference body folded]', lang_spec, filename)}")
                lines.append("}")
            kept_any = True

    if not kept_any:
        # 文档类文件若无代码签名，保留前 25 行概要作为只读参考
        excerpt = text.splitlines()[:25]
        lines.extend(excerpt)
        if len(text.splitlines()) > 25:
            lines.append(_format_comment(f"... ({len(text.splitlines()) - 25} more lines omitted in reference mode)", lang_spec, filename))

    return "\n".join(lines)


def compile_multifile_bundle(
    workspace_dir: Path,
    rel_files: List[str],
    file_specs: List[Dict[str, Any]],
    mode: str = "hard",
    task: str = "",
    options: Optional[Dict[str, Any]] = None,
    handoff_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    跨文件多模块人机协作编译器：
    将多个文件按各自指派的协作角色（edit / reference / contract / full）联合编译，
    生成跨文件依赖拓扑、全局红线表、缺失上下游提醒、逐文件 Token 预算与便携交接包。
    """
    ws = workspace_dir.resolve()
    opts = {
        "fold_lock_body": True,
        "strip_skip": True,
        "include_context": True,
        "include_dependency_map": True,
        **(options or {}),
    }
    h_opts = {
        "strict_edit_scope": True,
        "preserve_signatures": True,
        "require_reasoning": True,
        "structured_patch_output": False,
        **(handoff_options or {}),
    }
    norm_mode = "soft" if str(mode).lower() == "soft" else "hard"

    index = scan_workspace_collab_index(ws, rel_files)
    files_meta = index["files_meta"]

    # 去重并规范化输入文件列表
    normalized_specs: List[Dict[str, Any]] = []
    seen_paths: Set[str] = set()
    for item in file_specs or []:
        p = str(item.get("path", "")).strip()
        if not p or p in seen_paths or p not in files_meta:
            continue
        role = str(item.get("role", "edit")).strip().lower()
        if role not in VALID_FILE_ROLES:
            role = "edit"
        seen_paths.add(p)
        normalized_specs.append({
            "path": p,
            "role": role,
            "content_override": item.get("content") if isinstance(item.get("content"), str) else None,
        })

    # 按协作优先级排序：contract -> reference -> full -> edit（让 AI 先读红线和接口，再聚焦修改目标）
    role_order = {"contract": 0, "reference": 1, "full": 2, "edit": 3}
    ordered_specs = sorted(normalized_specs, key=lambda x: (role_order.get(x["role"], 9), x["path"]))

    global_constraints: List[Dict[str, Any]] = []
    global_locks: List[Dict[str, Any]] = []
    global_edits: List[Dict[str, Any]] = []
    per_file_results: List[Dict[str, Any]] = []

    total_orig_chars = 0
    total_comp_chars = 0
    total_orig_tokens = 0
    total_comp_tokens = 0
    revisions: Dict[str, str] = {}

    for spec in ordered_specs:
        rel_path = spec["path"]
        role = spec["role"]
        role_meta = FILE_ROLE_META[role]
        lang_spec = get_language_by_filename(rel_path)
        meta = files_meta[rel_path]

        if spec["content_override"] is not None:
            raw_text = spec["content_override"]
        else:
            target = (ws / rel_path).resolve()
            raw_text = target.read_text(encoding="utf-8", errors="replace") if target.exists() else ""

        full_rev = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        short_rev = full_rev[:16]
        revisions[rel_path] = short_rev

        single_pkt = compile_collab_packet(
            raw_text,
            filename=rel_path,
            mode=norm_mode,
            task="",
            options=opts,
        )
        ac = single_pkt["handoff_json"]["authority_contract"]
        for c in ac["constraints"]:
            global_constraints.append({
                "path": rel_path,
                "start_line": c["start_line"],
                "text": c["text"],
            })
        for lk in ac["locked_interfaces"]:
            global_locks.append({
                "path": rel_path,
                "signature": lk["signature"],
                "purpose_comment": lk.get("purpose_comment", ""),
                "block_hash": lk.get("block_hash", ""),
                "start_line": lk["start_line"],
                "end_line": lk["end_line"],
            })
        if role == "edit":
            for ed in ac["edit_targets"]:
                global_edits.append({
                    "path": rel_path,
                    "signature": ed["signature"],
                    "purpose_comment": ed.get("purpose_comment", ""),
                    "start_line": ed["start_line"],
                    "end_line": ed["end_line"],
                })

        # 按文件级协作角色生成实际发给 AI 的编译文本
        if role == "edit":
            compiled_text = single_pkt["compiled_document"]
            vis_note_zh = f"协同修改目标（{norm_mode.upper()} 编译：折叠 {single_pkt['metrics']['folded_locks']} LOCK，剥离 {single_pkt['metrics']['stripped_skips']} SKIP）"
            vis_note_en = f"Co-edit target ({norm_mode.upper()}: folded {single_pkt['metrics']['folded_locks']} LOCK, stripped {single_pkt['metrics']['stripped_skips']} SKIP)"
        elif role == "reference":
            compiled_text = _compile_reference_api_stub(raw_text, rel_path, lang_spec)
            vis_note_zh = "只读接口存根：自动折叠实现体，仅暴露跨文件签名与契约"
            vis_note_en = "Read-only API stub: implementation bodies folded automatically"
        elif role == "contract":
            compiled_text = single_pkt["compiled_document"] if norm_mode == "hard" else raw_text
            vis_note_zh = "全局红线契约：置顶作为所有模块的共同约束基线（只读）"
            vis_note_en = "Global contract: pinned at top as shared cross-file baseline (read-only)"
        else:
            compiled_text = raw_text
            vis_note_zh = "完整只读背景：全文提供给 AI 参阅，严禁改动"
            vis_note_en = "Full read-only context: full text provided; do not modify"

        orig_c = len(raw_text)
        comp_c = len(compiled_text)
        orig_t = _estimate_tokens(raw_text)
        comp_t = _estimate_tokens(compiled_text)
        saved_r = round(max(0.0, 1.0 - comp_c / max(1, orig_c)), 3) if orig_c > 0 else 0.0

        total_orig_chars += orig_c
        total_comp_chars += comp_c
        total_orig_tokens += orig_t
        total_comp_tokens += comp_t

        per_file_results.append({
            "path": rel_path,
            "name": meta["name"],
            "module_id": meta["module_id"],
            "module_label": meta["module_label"],
            "language": meta["language"],
            "summary": meta["summary"],
            "role": role,
            "role_label_zh": role_meta["label_zh"],
            "role_label_en": role_meta["label_en"],
            "revision": short_rev,
            "full_revision": full_rev,
            "tag_counts": meta["tag_counts"],
            "lines": meta["lines"],
            "original_chars": orig_c,
            "compiled_chars": comp_c,
            "saved_chars": max(0, orig_c - comp_c),
            "original_tokens_est": orig_t,
            "compiled_tokens_est": comp_t,
            "saved_tokens_est": max(0, orig_t - comp_t),
            "saved_ratio": saved_r,
            "visibility_note_zh": vis_note_zh,
            "visibility_note_en": vis_note_en,
            "human_text": raw_text,
            "ai_text": compiled_text,
            "preflight_ready": bool(single_pkt["preflight_status"]["ready"]),
        })

    # 构建工作集内部跨文件依赖边 & 缺失的 1 跳上下游推荐提醒
    selected_set = {r["path"] for r in per_file_results}
    internal_edges = [
        e for e in index["edges"]
        if e["from"] in selected_set and e["to"] in selected_set
    ]

    missing_map: Dict[str, Dict[str, Any]] = {}
    for e in index["edges"]:
        if e["from"] in selected_set and e["to"] not in selected_set:
            tgt = e["to"]
            if tgt not in missing_map and tgt in files_meta:
                fm = files_meta[tgt]
                missing_map[tgt] = {
                    "path": tgt,
                    "direction": "upstream",
                    "linked_with": e["from"],
                    "edge_kind": e["kind"],
                    "recommended_role": "contract" if fm["language"]["category"] == "doc" else "reference",
                    "reason_zh": f"被工作集中的 `{Path(e['from']).name}` 引用 ({e['kind']})",
                    "reason_en": f"Referenced by `{Path(e['from']).name}` in working set ({e['kind']})",
                    "meta": fm,
                }
        elif e["to"] in selected_set and e["from"] not in selected_set:
            src = e["from"]
            if src not in missing_map and src in files_meta:
                fm = files_meta[src]
                missing_map[src] = {
                    "path": src,
                    "direction": "downstream",
                    "linked_with": e["to"],
                    "edge_kind": e["kind"],
                    "recommended_role": _recommended_file_role(fm),
                    "reason_zh": f"依赖工作集中的 `{Path(e['to']).name}` ({e['kind']})",
                    "reason_en": f"Depends on `{Path(e['to']).name}` in working set ({e['kind']})",
                    "meta": fm,
                }
    missing_dependencies = list(missing_map.values())[:10]

    # 生成跨文件协议系统头与完整 Markdown 交接包
    edit_files = [r for r in per_file_results if r["role"] == "edit"]
    readonly_files = [r for r in per_file_results if r["role"] != "edit"]
    task_clean = (task or "").strip()

    sys_lines: List[str] = [
        build_protocol_system_prompt(),
        "",
        "[MULTI-FILE COLLABORATION BOUNDARIES]",
        f"- Authorized Editable Files ({len(edit_files)}): "
        + (", ".join(f"`{r['path']}`" for r in edit_files) if edit_files else "(None — review/analysis only)"),
        f"- Strictly Read-Only Files ({len(readonly_files)}): "
        + (", ".join(f"`{r['path']}` [{r['role']}]" for r in readonly_files) if readonly_files else "(None)"),
    ]
    if global_constraints:
        sys_lines.append("")
        sys_lines.append("[GLOBAL CROSS-FILE @AI:CONSTRAINT RULES]")
        for c in global_constraints:
            sys_lines.append(f"- `{c['path']}` (L{c['start_line']}): {c['text']}")
    if global_locks:
        sys_lines.append("")
        sys_lines.append("[PROTECTED @AI:LOCK INTERFACES ACROSS MODULES]")
        for lk in global_locks:
            sys_lines.append(f"- `{lk['path']}` · `{lk['signature']}` (#{lk['block_hash']})")
    if global_edits:
        sys_lines.append("")
        sys_lines.append("[AUTHORIZED @AI:EDIT TARGET BLOCKS]")
        for ed in global_edits:
            sys_lines.append(f"- `{ed['path']}` (L{ed['start_line']}-L{ed['end_line']}): `{ed['signature']}`")

    if opts.get("include_dependency_map", True) and internal_edges:
        sys_lines.append("")
        sys_lines.append("[CROSS-FILE DEPENDENCY TOPOLOGY]")
        for edge in internal_edges:
            sys_lines.append(f"- `{edge['from']}` --({edge['kind']})--> `{edge['to']}`")

    contract_rules: List[str] = []
    if h_opts.get("strict_edit_scope"):
        contract_rules.append("- NEVER modify files marked as `reference`, `contract`, or `full`.")
    if h_opts.get("preserve_signatures"):
        contract_rules.append("- Preserve cross-file API signatures so upstream/downstream callers remain compatible.")
    if h_opts.get("require_reasoning"):
        contract_rules.append("- First present a cross-file change plan listing impacted modules, constraints verified, and edge risks.")
    if h_opts.get("structured_patch_output"):
        contract_rules.append('- Group proposed changes by file path with exact revision hashes: `{"files": [{"path": "...", "revision": "...", "changes": "..."}]}`.')
    if contract_rules:
        sys_lines.append("")
        sys_lines.append("[CROSS-FILE DELIVERY CONTRACT]")
        sys_lines.extend(contract_rules)

    if task_clean:
        sys_lines.append("")
        sys_lines.append("[HUMAN MULTI-MODULE TASK BRIEF]")
        sys_lines.append(task_clean)

    system_prompt = "\n".join(sys_lines).strip()

    md_sections: List[str] = [
        f"# VibeDoc Cross-File Human-AI Collaboration Handoff ({len(per_file_results)} files)",
        "",
        system_prompt,
        "",
        "---",
        "",
    ]
    for r in per_file_results:
        fence = (r["language"].get("id") if isinstance(r["language"], dict) else "text") or "text"
        if fence == "txt":
            fence = "text"
        md_sections.extend([
            f"## File: `{r['path']}` · Role: `{r['role'].upper()}` · Revision: `{r['revision']}`",
            f"> {r['visibility_note_en']}",
            f"```{fence}",
            r["ai_text"],
            "```",
            "",
        ])
    handoff_prompt = "\n".join(md_sections).strip()

    total_saved_chars = max(0, total_orig_chars - total_comp_chars)
    total_saved_tokens = max(0, total_orig_tokens - total_comp_tokens)
    total_saved_ratio = round(total_saved_chars / max(1, total_orig_chars), 3) if total_orig_chars > 0 else 0.0

    handoff_json = {
        "schema_version": 1,
        "kind": "vibedoc_multifile_handoff",
        "mode": norm_mode,
        "task": task_clean,
        "policy": h_opts,
        "revisions": revisions,
        "dependency_edges": internal_edges,
        "global_contract": {
            "constraints": global_constraints,
            "locked_interfaces": global_locks,
            "edit_targets": global_edits,
            "editable_files": [r["path"] for r in edit_files],
            "readonly_files": [{"path": r["path"], "role": r["role"]} for r in readonly_files],
        },
        "stats": {
            "file_count": len(per_file_results),
            "original_chars": total_orig_chars,
            "compiled_chars": total_comp_chars,
            "saved_chars": total_saved_chars,
            "original_tokens_est": total_orig_tokens,
            "compiled_tokens_est": total_comp_tokens,
            "saved_tokens_est": total_saved_tokens,
            "saved_ratio": total_saved_ratio,
        },
        "files": [
            {
                "path": r["path"],
                "role": r["role"],
                "revision": r["full_revision"],
                "language": r["language"]["id"] if isinstance(r["language"], dict) else "text",
                "compiled_document": r["ai_text"],
            }
            for r in per_file_results
        ],
    }

    return {
        "ok": True,
        "mode": norm_mode,
        "task": task_clean,
        "options": opts,
        "handoff_options": h_opts,
        "files": per_file_results,
        "internal_edges": internal_edges,
        "missing_dependencies": missing_dependencies,
        "global_constraints": global_constraints,
        "global_locks": global_locks,
        "global_edits": global_edits,
        "system_prompt": system_prompt,
        "handoff_prompt": handoff_prompt,
        "handoff_json": handoff_json,
        "metrics": {
            "file_count": len(per_file_results),
            "edit_file_count": len(edit_files),
            "readonly_file_count": len(readonly_files),
            "original_chars": total_orig_chars,
            "compiled_chars": total_comp_chars,
            "saved_chars": total_saved_chars,
            "original_tokens_est": total_orig_tokens,
            "compiled_tokens_est": total_comp_tokens,
            "saved_tokens_est": total_saved_tokens,
            "saved_ratio": total_saved_ratio,
            "constraint_count": len(global_constraints),
            "lock_count": len(global_locks),
            "edit_block_count": len(global_edits),
            "edge_count": len(internal_edges),
        },
    }
