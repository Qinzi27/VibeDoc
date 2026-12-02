# -*- coding: utf-8 -*-
"""
VibeDoc 内容适配器引擎 (Content Adapters: Python/Generic Source + Structured JSON Config)

职责边界：
1. 编码与换行往返保护：支持 UTF-8、UTF-8 BOM、LF/CRLF 与尾部换行保留；不可靠解码文件标为只读/不支持，不静默丢内容。
2. 源码适配器 (SourceAdapter)：
   - Python (.py)：使用标准库 tokenize + ast 核验真实协议注释、顶层函数边界、LOCK 保护、标签自改防护、
     修改范围 (Scope)、FORBID_IMPORT 静态导入规则、Python 语法与编译检查、修改组拆分与部分接受。
   - 其他语言（如 .r / .js / .ts 等）：保留行级 Diff、基线校验与词法规则提示，语法检查明确标为 UNSUPPORTED，
     不以 Python AST 检查冒充跨语言已验证。
3. JSON 参数适配器 (JsonConfigAdapter)：
   - 严格 JSON 解析（显式检测并拒绝任意层级的重复键、NaN/Infinity）
   - 声明式 Schema 校验（区分布尔与数字、必填字段、枚举、范围、单位、未知字段策略）
   - 嵌套对象字段级 Diff（数组作为整体变更对象）与保留格式/未改字段值的结构化写回
"""

from __future__ import annotations

import ast
import copy
import difflib
import io
import json
import re
import subprocess
import tokenize
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core.collab import (
    _build_annotated_diff,
    _extract_block_id,
    _extract_forbidden_tokens,
    _find_matching_cand_lock,
    _has_explicit_end,
    _is_comment_line,
)
from core.languages import get_language_by_filename
from core.parser import END_TAG_RE, TAG_LINE_RE, parse_document
from core.review_store import canonical_digest, sha256_bytes, sha256_text

ADAPTER_VERSION = "1.0.0"

# 明确的源码检查覆盖说明表（阶段 A/B/E 交付文档与 UI 共用）
SOURCE_CHECKER_COVERAGE: List[Dict[str, Any]] = [
    {
        "language": "Python (.py)",
        "content_kind": "python_source",
        "diff": "行级 Diff + 语义块修改组（支持部分接受）",
        "scope_boundary": "支持基线 @AI:LOCK / @AI:EDIT 与顶层函数边界检查；类/嵌套函数/跨块改动显式标注边界",
        "syntax_check": "支持（ast.parse + compile）",
        "constraint_check": "支持 FORBID_IMPORT（静态 import/from/子模块；存在规则时保守拦截相对/星号导入）与词法 FORBID；自然语言约束标为未验证需人工决定",
    },
    {
        "language": "JSON (.json)",
        "content_kind": "json_config",
        "diff": "嵌套对象字段级 Diff（数组作为整体变更）+ 原文 Diff",
        "scope_boundary": "按字段路径（如 $.max_mito_pct）核验修改范围与未修改字段保真",
        "syntax_check": "支持（RFC 8259 严格解析 + 重复键拒绝 + NaN/Infinity 拒绝）",
        "constraint_check": "支持 Schema（类型含 bool≠number、必填、枚举、范围、单位、未知字段）+ QC 结果预览证据绑定",
    },
    {
        "language": "其他已识别源码（R / JS / TS / Go / Rust / Shell 等）",
        "content_kind": "generic_source",
        "diff": "行级 Diff + 语义块分组",
        "scope_boundary": "基于文本解析的 @AI:LOCK / @AI:EDIT 边界校验",
        "syntax_check": "不支持（明确显示 UNSUPPORTED，不冒充通过）",
        "constraint_check": "仅词法 FORBID 提示；自然语言约束标为需人工决定",
    },
    {
        "language": "YAML / JSONC / TOML / 纯文本与 Markdown",
        "content_kind": "text",
        "diff": "普通文本行级 Diff",
        "scope_boundary": "基线与 @AI:* 文本区块校验",
        "syntax_check": "不支持结构化配置解析与语法检查（明确显示 UNSUPPORTED / NOT_APPLICABLE）",
        "constraint_check": "无结构化 schema 检查",
    },
]

# 内置 JSON 参数 Schema（包含第 9 节 QC 合成验收配置）
BUILTIN_JSON_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "qc_filter_v1": {
        "schema_id": "qc_filter_v1",
        "version": "1.0.0",
        "title_zh": "单细胞 QC 过滤参数配置 (v1)",
        "title_en": "Single-Cell QC Filter Config (v1)",
        "description_zh": "第 9 节确定性 QC 筛选配置，所有阈值变更均视为分析含义变更。",
        "description_en": "Deterministic QC filtering parameters; threshold edits change analytical meaning.",
        "additional_properties": "forbid",
        "required": [
            "schema_version",
            "dataset_id",
            "min_features",
            "max_mito_pct",
            "mito_unit",
            "missing_policy",
        ],
        "properties": {
            "schema_version": {
                "type": "integer",
                "enum": [1],
                "unit": "",
                "description_zh": "配置格式版本号（当前固定为 1）",
                "description_en": "Config schema version (must be 1)",
                "analysis_impact": False,
            },
            "dataset_id": {
                "type": "string",
                "min_length": 1,
                "unit": "",
                "description_zh": "目标数据集标识（与输入 CSV 的 dataset_id 对应）",
                "description_en": "Target dataset identifier matching input CSV dataset_id",
                "analysis_impact": True,
            },
            "min_features": {
                "type": "integer",
                "min": 0,
                "unit": "features/cell",
                "operator": ">=",
                "description_zh": "最小检测基因/特征数下限（筛选规则：n_features >= min_features）",
                "description_en": "Minimum feature count threshold (rule: n_features >= min_features)",
                "analysis_impact": True,
            },
            "max_mito_pct": {
                "type": "number",
                "min": 0,
                "max": 100,
                "unit": "percent",
                "operator": "<=",
                "description_zh": "最大线粒体占比上限（0–100 百分数，筛选规则：mito_pct <= max_mito_pct）",
                "description_en": "Maximum mitochondrial percentage (0–100 percent, rule: mito_pct <= max_mito_pct)",
                "analysis_impact": True,
            },
            "mito_unit": {
                "type": "string",
                "enum": ["percent"],
                "unit": "",
                "description_zh": "线粒体占比单位（显式限定为 percent，不自动猜测小数或百分数）",
                "description_en": "Unit for mito_pct (must explicitly be 'percent')",
                "analysis_impact": True,
            },
            "missing_policy": {
                "type": "string",
                "enum": ["error", "exclude", "keep"],
                "unit": "",
                "description_zh": "缺失值处理策略：error（阻断）/ exclude（对应规则不通过）/ keep（仅该规则放行，仍须通过其余规则）",
                "description_en": "Missing value policy: error | exclude | keep",
                "analysis_impact": True,
            },
        },
    }
}

# =============================================================================
# 1. 编码、BOM、换行检测与无损编码还原
# =============================================================================


def inspect_raw_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    """严格检查 UTF-8 / BOM / 换行符风格；不支持或损坏的编码显式标记，绝不静默丢弃内容。"""
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    payload = raw_bytes[3:] if has_bom else raw_bytes
    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as err:
        return {
            "encoding_supported": False,
            "encoding": "unknown",
            "has_bom": has_bom,
            "newline_style": "UNKNOWN",
            "has_trailing_newline": False,
            "text": "",
            "normalized_text": "",
            "byte_digest": sha256_bytes(raw_bytes),
            "size_bytes": len(raw_bytes),
            "error": f"非有效 UTF-8 编码，无法可靠往返写入 (byte offset {err.start}): {err.reason}",
        }

    crlf_count = text.count("\r\n")
    without_crlf = text.replace("\r\n", "")
    lf_count = without_crlf.count("\n")
    cr_count = without_crlf.count("\r")

    if crlf_count > 0 and lf_count == 0 and cr_count == 0:
        newline_style = "CRLF"
    elif lf_count > 0 and crlf_count == 0 and cr_count == 0:
        newline_style = "LF"
    elif crlf_count == 0 and lf_count == 0 and cr_count == 0:
        newline_style = "NONE"
    else:
        newline_style = "MIXED"

    has_trailing_nl = text.endswith("\r\n") or text.endswith("\n")
    normalized_text = text.replace("\r\n", "\n")

    return {
        "encoding_supported": True,
        "encoding": "utf-8-sig" if has_bom else "utf-8",
        "has_bom": has_bom,
        "newline_style": newline_style,
        "has_trailing_newline": has_trailing_nl,
        "text": text,
        "normalized_text": normalized_text,
        "byte_digest": sha256_bytes(raw_bytes),
        "size_bytes": len(raw_bytes),
        "error": "",
    }


def encode_text_for_snapshot(
    text: str,
    *,
    has_bom: bool = False,
    newline_style: str = "LF",
    preserve_exact_newlines: bool = False,
) -> bytes:
    """按目标资源快照的编码/BOM/换行信息编码候选文本为最终写入字节。"""
    out_text = text
    if not preserve_exact_newlines:
        if newline_style == "CRLF":
            out_text = out_text.replace("\r\n", "\n").replace("\n", "\r\n")
        elif newline_style == "LF":
            out_text = out_text.replace("\r\n", "\n")
    # 检查未配对代理字符，防止非合法 UTF-8 写入
    encoded = out_text.encode("utf-8", errors="strict")
    if has_bom:
        return b"\xef\xbb\xbf" + encoded
    return encoded


def detect_content_kind(rel_path: str) -> str:
    low = (rel_path or "").strip().lower()
    if low.endswith(".py"):
        return "python_source"
    if low.endswith(".json"):
        return "json_config"
    spec = get_language_by_filename(rel_path)
    if spec and spec.category in ("code", "markup", "style"):
        return "generic_source"
    return "text"


def default_template_for_kind(content_kind: str) -> str:
    if content_kind in ("python_source", "generic_source"):
        return "source_code"
    if content_kind == "json_config":
        return "json_params"
    return "generic_text"


# =============================================================================
# 2. 源码适配器 (Python 严格 tokenize+AST 分析 & 多语言诚实降级)
# =============================================================================

_STRICT_START_RE = re.compile(
    r"#\s*@AI:(LOCK|EDIT|CONSTRAINT|CONTEXT|SKIP)(?:\s+([A-Za-z_][A-Za-z0-9_-]*))?\s*(?:[:\-].*)?\Z",
    re.IGNORECASE,
)
_STRICT_END_RE = re.compile(r"#\s*@AI:END\b.*\Z", re.IGNORECASE)
_FORBID_IMPORT_STRICT_RE = re.compile(r"FORBID_IMPORT\s*[:：]\s*(.+)", re.IGNORECASE)
_PY_MODULE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")


def _extract_python_comment_markers(source: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """使用 Python 标准库 tokenize 仅从真实注释 token 提取 @AI:* 标记，免疫字符串内伪造标签。"""
    markers: List[Dict[str, Any]] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError) as err:
        return [], f"Python token 解析失败: {err}"

    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        text = tok.string.strip()
        lineno = tok.start[0]
        if _STRICT_END_RE.match(text):
            markers.append({"kind": "END", "tag": "END", "block_id": "", "line": lineno, "raw": text})
            continue
        m = _STRICT_START_RE.match(text)
        if m:
            markers.append({
                "kind": "START",
                "tag": m.group(1).upper(),
                "block_id": (m.group(2) or "").strip(),
                "line": lineno,
                "raw": text,
            })
    return markers, None


def _python_ast_top_level_map(source: str) -> Tuple[Optional[ast.Module], List[Dict[str, Any]], Optional[str]]:
    """提取 Python 顶层函数/类定义及其完整起止行（含装饰器）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError as err:
        return None, [], f"Python 语法错误 (第 {err.lineno or '?'} 行): {err.msg}"

    nodes_info: List[Dict[str, Any]] = []
    for node in tree.body:
        first_line = getattr(node, "lineno", 1)
        end_line = getattr(node, "end_lineno", first_line)
        kind = type(node).__name__
        name = ""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            decs = [getattr(d, "lineno", first_line) for d in node.decorator_list]
            if decs:
                first_line = min(first_line, min(decs))
            name = node.name
        nodes_info.append({
            "kind": kind,
            "name": name,
            "start_line": first_line,
            "end_line": end_line,
            "is_function": isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)),
            "is_class": isinstance(node, ast.ClassDef),
            "node": node,
        })
    return tree, nodes_info, None


def _analyze_python_blocks(source: str, filename: str) -> Dict[str, Any]:
    """结合 parser 分段、tokenize 真实注释与 AST 顶层符号，建立可信源码对象模型。"""
    parsed = parse_document(source, filename=filename)
    comment_markers, tok_err = _extract_python_comment_markers(source)
    tree, top_nodes, ast_err = _python_ast_top_level_map(source)

    comment_marker_lines = {m["line"]: m for m in comment_markers if m["kind"] == "START"}
    objects: List[Dict[str, Any]] = []

    for idx, seg in enumerate(parsed.get("segments", [])):
        is_ai = seg.get("kind") == "ai_block"
        start_l = int(seg.get("start_line") or 1)
        end_l = int(seg.get("end_line") or start_l)
        raw_text = seg.get("raw_text") or ""

        # 对于 Python 文件，仅当首行是真实注释 token 时才承认其为协议块（防御字符串内伪标签）
        real_marker = comment_marker_lines.get(start_l) if is_ai and tok_err is None else None
        effective_tag = real_marker["tag"] if real_marker else (seg.get("tag") if is_ai and tok_err else "UNMARKED")
        explicit_id = (real_marker["block_id"] if real_marker else "") or (_extract_block_id(raw_text) if is_ai else "")

        overlapping = [
            n for n in top_nodes
            if n["start_line"] <= end_l and n["end_line"] >= start_l
        ]
        func_nodes = [n for n in overlapping if n["is_function"]]
        class_nodes = [n for n in overlapping if n["is_class"]]
        is_single_top_func = (
            len(overlapping) == 1
            and overlapping[0]["is_function"]
            and overlapping[0]["start_line"] >= start_l
            and overlapping[0]["end_line"] <= end_l
        )
        symbol = ""
        if len(func_nodes) == 1:
            symbol = func_nodes[0]["name"]
        elif len(class_nodes) == 1:
            symbol = class_nodes[0]["name"]

        object_id = explicit_id or symbol or f"seg_{idx + 1}"
        objects.append({
            "object_id": object_id,
            "seg_id": seg.get("id", f"seg_{idx}"),
            "explicit_id": explicit_id,
            "symbol": symbol,
            "tag": effective_tag,
            "signature": seg.get("signature") or symbol or f"L{start_l}-{end_l}",
            "start_line": start_l,
            "end_line": end_l,
            "raw_text": raw_text,
            "block_hash": seg.get("block_hash") or sha256_text(raw_text)[:16],
            "has_explicit_end": _has_explicit_end(raw_text) if is_ai else False,
            "is_single_top_level_function": is_single_top_func,
            "contains_class": bool(class_nodes),
            "overlapping_ast_nodes": [
                {"kind": n["kind"], "name": n["name"], "start_line": n["start_line"], "end_line": n["end_line"]}
                for n in overlapping
            ],
        })

    return {
        "parsed": parsed,
        "objects": objects,
        "comment_markers": comment_markers,
        "tokenize_error": tok_err,
        "ast_tree": tree,
        "ast_error": ast_err,
        "top_nodes": top_nodes,
    }


def _analyze_generic_source_blocks(source: str, filename: str) -> Dict[str, Any]:
    parsed = parse_document(source, filename=filename)
    objects: List[Dict[str, Any]] = []
    for idx, seg in enumerate(parsed.get("segments", [])):
        is_ai = seg.get("kind") == "ai_block"
        raw_text = seg.get("raw_text") or ""
        explicit_id = _extract_block_id(raw_text) if is_ai else ""
        sig = (seg.get("signature") or "").strip()
        object_id = explicit_id or (re.sub(r"[^A-Za-z0-9_.-]+", "_", sig)[:40].strip("_") if sig else f"seg_{idx + 1}")
        objects.append({
            "object_id": object_id or f"seg_{idx + 1}",
            "seg_id": seg.get("id", f"seg_{idx}"),
            "explicit_id": explicit_id,
            "symbol": sig,
            "tag": seg.get("tag") if is_ai else "UNMARKED",
            "signature": sig or f"L{seg.get('start_line', 1)}-{seg.get('end_line', 1)}",
            "start_line": int(seg.get("start_line") or 1),
            "end_line": int(seg.get("end_line") or 1),
            "raw_text": raw_text,
            "block_hash": seg.get("block_hash") or sha256_text(raw_text)[:16],
            "has_explicit_end": _has_explicit_end(raw_text) if is_ai else False,
            "is_single_top_level_function": False,
            "contains_class": False,
            "overlapping_ast_nodes": [],
        })
    return {"parsed": parsed, "objects": objects, "comment_markers": [], "tokenize_error": None, "ast_tree": None, "ast_error": None, "top_nodes": []}


def extract_source_change_groups(
    base_text: str,
    candidate_text: str,
    filename: str,
    allowed_objects: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    将源码差异拆分为独立的语义修改组（基于基线区块 + SequenceMatcher 对齐），
    支持部分接受（取消单个修改组或恢复保护区）并标记越界/保护区触碰与依赖关系。
    """
    is_py = filename.lower().endswith(".py")
    base_info = _analyze_python_blocks(base_text, filename) if is_py else _analyze_generic_source_blocks(base_text, filename)
    cand_info = _analyze_python_blocks(candidate_text, filename) if is_py else _analyze_generic_source_blocks(candidate_text, filename)

    base_lines = base_text.splitlines(keepends=True)
    cand_lines = candidate_text.splitlines(keepends=True)
    sm = difflib.SequenceMatcher(None, base_lines, cand_lines)

    base_objects = base_info["objects"]
    baseline_edits = [o["object_id"] for o in base_objects if o["tag"] == "EDIT"]
    effective_allowed: Optional[Set[str]] = None
    if allowed_objects is not None and "*" not in allowed_objects:
        effective_allowed = set(allowed_objects)
    elif baseline_edits:
        effective_allowed = set(baseline_edits)

    def _objects_overlapping(start_1: int, end_1: int) -> List[Dict[str, Any]]:
        if end_1 < start_1:
            # pure insertion point: associate with containing or preceding block
            return [o for o in base_objects if o["start_line"] <= start_1 <= o["end_line"] + 1]
        return [o for o in base_objects if o["start_line"] <= end_1 and o["end_line"] >= start_1]

    groups: List[Dict[str, Any]] = []
    idx = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        idx += 1
        base_start_1 = i1 + 1
        base_end_1 = i2
        cand_start_1 = j1 + 1
        cand_end_1 = j2

        touched_objs = _objects_overlapping(base_start_1, base_end_1)
        primary_obj = touched_objs[0] if touched_objs else None
        obj_ids = [o["object_id"] for o in touched_objs]
        tags = [o["tag"] for o in touched_objs]
        touches_lock = any(t == "LOCK" for t in tags)
        touches_constraint = any(t == "CONSTRAINT" for t in tags)
        touches_protected = touches_lock or touches_constraint
        touches_edit = any(t == "EDIT" for t in tags)
        spans_multiple = len(touched_objs) > 1

        out_of_scope = False
        if touches_protected:
            out_of_scope = True
        elif effective_allowed is not None:
            if not obj_ids or any(oid not in effective_allowed for oid in obj_ids):
                out_of_scope = True

        # 检查是否修改了协议标记行
        base_slice_str = "".join(base_lines[i1:i2])
        cand_slice_str = "".join(cand_lines[j1:j2])
        touches_protocol_marker = any(
            TAG_LINE_RE.match(ln) or END_TAG_RE.match(ln)
            for ln in (base_slice_str.splitlines() + cand_slice_str.splitlines())
        )

        primary_id = primary_obj["object_id"] if primary_obj else f"hunk_{idx}"
        primary_tag = primary_obj["tag"] if primary_obj else "UNMARKED"
        label = (
            f"{primary_obj['signature']} (@AI:{primary_tag})"
            if primary_obj and primary_tag != "UNMARKED"
            else (primary_obj["signature"] if primary_obj else f"Lines L{base_start_1}-{max(base_start_1, base_end_1)}")
        )
        if spans_multiple:
            label += f" (+{len(touched_objs) - 1} blocks)"

        groups.append({
            "group_id": f"grp_{idx}_{re.sub(r'[^A-Za-z0-9_-]+', '_', primary_id)[:28]}",
            "index": idx,
            "op": op,
            "label": label,
            "object_id": primary_id,
            "touched_object_ids": obj_ids,
            "baseline_tag": primary_tag,
            "symbol": primary_obj["symbol"] if primary_obj else "",
            "base_span": [i1, i2],
            "cand_span": [j1, j2],
            "base_line_range": [base_start_1, max(base_start_1, base_end_1)],
            "cand_line_range": [cand_start_1, max(cand_start_1, cand_end_1)],
            "base_text": base_slice_str,
            "candidate_text": cand_slice_str,
            "touches_lock": touches_lock,
            "touches_constraint": touches_constraint,
            "touches_protected": touches_protected,
            "touches_edit": touches_edit,
            "touches_protocol_marker": touches_protocol_marker,
            "spans_multiple_blocks": spans_multiple,
            "out_of_scope": out_of_scope,
            "is_strict_top_level_function": bool(primary_obj and primary_obj.get("is_single_top_level_function") and not spans_multiple),
            "dependencies": [],
            "can_toggle": True,
        })

    # 识别潜在依赖：同一目标对象内拆出的多个相邻修改组相互标记为依赖，提示用户避免不完整组合
    by_obj: Dict[str, List[Dict[str, Any]]] = {}
    for g in groups:
        if g["object_id"] and not g["object_id"].startswith("hunk_"):
            by_obj.setdefault(g["object_id"], []).append(g)
    for oid, glist in by_obj.items():
        if len(glist) > 1:
            all_ids = [item["group_id"] for item in glist]
            for item in glist:
                item["dependencies"] = [gid for gid in all_ids if gid != item["group_id"]]

    lock_ranges = [(o["start_line"], o["end_line"]) for o in base_objects if o["tag"] == "LOCK"]
    diff_lines, diff_stats = _build_annotated_diff(base_text, candidate_text, filename, lock_ranges)

    return groups, {
        "kind": "source_diff",
        "diff_lines": diff_lines,
        "diff_stats": diff_stats,
        "base_objects": [
            {
                "object_id": o["object_id"],
                "symbol": o["symbol"],
                "tag": o["tag"],
                "signature": o["signature"],
                "start_line": o["start_line"],
                "end_line": o["end_line"],
                "block_hash": o["block_hash"],
                "is_single_top_level_function": o["is_single_top_level_function"],
                "contains_class": o["contains_class"],
            }
            for o in base_objects
        ],
        "cand_objects_count": len(cand_info["objects"]),
        "strict_function_scope_note": (
            "Python 受控函数替换覆盖具备明确边界的顶层函数；类、嵌套函数与跨块改动会显式标注边界。"
            if is_py
            else "当前非 Python 文件仅提供行级与区块级差异，不支持 AST 语法/函数边界校验。"
        ),
    }


def compose_source_from_selected_groups(
    base_text: str,
    candidate_text: str,
    change_groups: List[Dict[str, Any]],
    selected_group_ids: List[str],
    *,
    allow_split_dependent: bool = False,
) -> Tuple[str, List[str]]:
    """
    根据选中的修改组从基线精确重建新的最终候选文本（用于部分接受或恢复保护区）。
    返回 (new_candidate_text, dependency_warnings)。
    """
    selected_set = set(selected_group_ids)
    dep_warnings: List[str] = []
    for g in change_groups:
        deps = g.get("dependencies") or []
        if not deps:
            continue
        in_sel = g["group_id"] in selected_set
        for dep_id in deps:
            dep_in_sel = dep_id in selected_set
            if in_sel != dep_in_sel:
                msg = f"修改组 {g['group_id']} 与 {dep_id} 属于同一对象 `{g.get('object_id')}`，存在代码依赖关系"
                if msg not in dep_warnings:
                    dep_warnings.append(msg)
    if dep_warnings and not allow_split_dependent:
        raise ValueError("存在相互依赖的修改组，禁止生成不完整组合：" + "；".join(dep_warnings))

    base_lines = base_text.splitlines(keepends=True)
    cand_lines = candidate_text.splitlines(keepends=True)

    # 按 base_span 升序重建全文，未选中的 group 保留 base_lines，选中的使用 cand_lines
    sorted_groups = sorted(change_groups, key=lambda x: (x["base_span"][0], x["base_span"][1]))
    out: List[str] = []
    cursor = 0
    for g in sorted_groups:
        i1, i2 = g["base_span"]
        j1, j2 = g["cand_span"]
        if i1 < cursor:
            raise ValueError("修改组行区间重叠，无法安全部分合并，请基于候选全文修订。")
        out.extend(base_lines[cursor:i1])
        if g["group_id"] in selected_set:
            out.extend(cand_lines[j1:j2])
        else:
            out.extend(base_lines[i1:i2])
        cursor = i2
    out.extend(base_lines[cursor:])
    return "".join(out), dep_warnings


def _check_python_ast_strict(
    candidate_text: str,
    filename: str,
    forbidden_modules: List[str],
) -> Dict[str, Any]:
    """Python 严格语法 + 编译 + 静态导入检查（含相对导入与星号导入保守检查）。"""
    try:
        tree = ast.parse(candidate_text, filename=filename)
        compile(tree, filename, "exec")
    except SyntaxError as err:
        return {
            "syntax_ok": False,
            "syntax_error": f"Python 语法/编译错误 (第 {err.lineno or '?'} 行): {err.msg}",
            "import_violations": [],
            "unverified_imports": [],
        }

    import_violations: List[str] = []
    unverified_imports: List[str] = []
    if forbidden_modules:
        forbid_set = set(forbidden_modules)

        def _hit(mod: str) -> Optional[str]:
            for fm in forbid_set:
                if mod == fm or mod.startswith(fm + "."):
                    return fm
            return None

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    h = _hit(alias.name)
                    if h:
                        import_violations.append(
                            f"第 {node.lineno} 行 `import {alias.name}` 违反 FORBID_IMPORT `{h}`"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    unverified_imports.append(
                        f"第 {node.lineno} 行相对导入 `from {'.' * node.level}{node.module or ''} import ...` 在存在禁用导入规则时无法可靠解析"
                    )
                    continue
                base_mod = node.module or ""
                if base_mod:
                    h = _hit(base_mod)
                    if h:
                        import_violations.append(
                            f"第 {node.lineno} 行 `from {base_mod} import ...` 违反 FORBID_IMPORT `{h}`"
                        )
                        continue
                for alias in node.names:
                    if alias.name == "*":
                        if base_mod and any(fm.startswith(base_mod + ".") for fm in forbid_set):
                            unverified_imports.append(
                                f"第 {node.lineno} 行星号导入 `from {base_mod} import *` 可能引入受限子模块"
                            )
                    else:
                        full = f"{base_mod}.{alias.name}" if base_mod else alias.name
                        h_sub = _hit(full)
                        if h_sub:
                            import_violations.append(
                                f"第 {node.lineno} 行 `from {base_mod} import {alias.name}` 违反 FORBID_IMPORT `{h_sub}`"
                            )

    return {
        "syntax_ok": True,
        "syntax_error": "",
        "import_violations": import_violations,
        "unverified_imports": unverified_imports,
    }


def _extract_natural_language_constraints(constraint_blocks: List[Dict[str, Any]]) -> Tuple[List[str], List[str], List[Dict[str, str]]]:
    """区分可机械校验的导入/词法规则与无法机械验证的自然语言约束。"""
    all_forbid_tokens: List[str] = []
    all_forbid_imports: List[str] = []
    natural_rules: List[Dict[str, str]] = []

    for blk in constraint_blocks:
        seg_like = {
            "signature": blk.get("signature", ""),
            "purpose_comment": "",
            "raw_text": blk.get("raw_text", ""),
        }
        toks, imps = _extract_forbidden_tokens(seg_like)
        for t in toks:
            if t not in all_forbid_tokens:
                all_forbid_tokens.append(t)
        for im in imps:
            if im not in all_forbid_imports:
                all_forbid_imports.append(im)

        # 提取未能被机械规则解析的自然语言注释行
        for ln in (blk.get("raw_text") or "").splitlines():
            s = ln.strip()
            if not s or TAG_LINE_RE.match(s) or END_TAG_RE.match(s):
                continue
            cleaned = re.sub(r"^(?:#+|//+|/\*+|\*+|--+)\s*", "", s).rstrip(" */").strip()
            if not cleaned:
                continue
            if _FORBID_IMPORT_STRICT_RE.match(cleaned) or re.match(
                r"^(?:FORBID|MUST_NOT)\s*[:：]", cleaned, re.IGNORECASE
            ):
                continue
            natural_rules.append({"block_id": blk.get("object_id", "constraint"), "text": cleaned})

    return all_forbid_tokens, all_forbid_imports, natural_rules


def run_source_checks(
    *,
    base_text: str,
    candidate_text: str,
    filename: str,
    candidate_digest: str,
    policy: Dict[str, Any],
    base_snap_meta: Dict[str, Any],
    change_groups: List[Dict[str, Any]],
    workspace_dir: Optional[Path] = None,
    run_tests: bool = False,
) -> List[Dict[str, Any]]:
    """对源码候选执行逐项结构化检查，严格区分 PASS / FAIL / NOT_RUN / UNSUPPORTED / NOT_APPLICABLE / ERROR。"""
    checks: List[Dict[str, Any]] = []
    is_py = filename.lower().endswith(".py")
    lang_spec = get_language_by_filename(filename)
    lang_label = lang_spec.label if lang_spec else Path(filename).suffix or "Text"

    # 1. 编码与换行往返检查
    enc_ok = bool(base_snap_meta.get("encoding_supported", True))
    checks.append({
        "checker_id": "encoding_roundtrip",
        "checker_version": ADAPTER_VERSION,
        "category": "integrity",
        "status": "PASS" if enc_ok else "UNSUPPORTED",
        "handling": "ALLOWED" if enc_ok else "BLOCKED",
        "waivable": False,
        "scope_desc": f"{filename} ({base_snap_meta.get('encoding', 'utf-8')} / {base_snap_meta.get('newline_style', 'LF')})",
        "checked_digest": candidate_digest,
        "summary_zh": (
            f"编码与换行可安全往返 ({base_snap_meta.get('encoding', 'utf-8')}, {base_snap_meta.get('newline_style', 'LF')})"
            if enc_ok
            else base_snap_meta.get("error", "编码不受支持，禁止写入")
        ),
        "summary_en": (
            f"Encoding & newline roundtrip supported ({base_snap_meta.get('encoding', 'utf-8')}, {base_snap_meta.get('newline_style', 'LF')})"
            if enc_ok
            else "Unsupported encoding; read-only"
        ),
        "details": {
            "encoding": base_snap_meta.get("encoding", "utf-8"),
            "has_bom": bool(base_snap_meta.get("has_bom", False)),
            "newline_style": base_snap_meta.get("newline_style", "LF"),
        },
        "output_text": "",
        "exit_code": 0 if enc_ok else 1,
    })

    base_info = _analyze_python_blocks(base_text, filename) if is_py else _analyze_generic_source_blocks(base_text, filename)
    cand_info = _analyze_python_blocks(candidate_text, filename) if is_py else _analyze_generic_source_blocks(candidate_text, filename)

    base_objects = base_info["objects"]
    cand_objects = cand_info["objects"]

    # 2. 标签自改防护 (A03): 基于基线协议标记校验候选是否删除/篡改 LOCK 或 CONSTRAINT
    base_protected_markers = [
        (o["object_id"], o["tag"], o["signature"], o["block_hash"])
        for o in base_objects
        if o["tag"] in ("LOCK", "CONSTRAINT")
    ]
    cand_marker_map = {(o["object_id"], o["signature"]): o for o in cand_objects if o["tag"] != "UNMARKED"}
    protocol_tamper_reasons: List[str] = []

    if is_py and cand_info.get("tokenize_error"):
        protocol_tamper_reasons.append(f"候选 Python token 无法解析，无法验证协议标记：{cand_info['tokenize_error']}")
    else:
        for oid, btag, bsig, bhash in base_protected_markers:
            matched = cand_marker_map.get((oid, bsig)) or next(
                (o for o in cand_objects if o["object_id"] == oid and o["tag"] != "UNMARKED"),
                None,
            )
            if matched is None:
                protocol_tamper_reasons.append(
                    f"候选删除或移除了基线 @AI:{btag} 标记 `{oid}` ({bsig})，不得借此扩大修改权限"
                )
            elif matched["tag"] != btag:
                protocol_tamper_reasons.append(
                    f"候选将基线 @AI:{btag} `{oid}` 篡改为 @AI:{matched['tag']}，不得借此扩大修改权限"
                )
            elif btag == "CONSTRAINT" and matched["block_hash"] != bhash:
                protocol_tamper_reasons.append(
                    f"候选修改了基线 @AI:CONSTRAINT 规则块 `{oid}`；规则修改必须作为独立变更处理"
                )

    if not base_protected_markers:
        checks.append({
            "checker_id": "protocol_integrity",
            "checker_version": ADAPTER_VERSION,
            "category": "scope",
            "status": "NOT_APPLICABLE",
            "handling": "ALLOWED",
            "waivable": False,
            "scope_desc": "基线 @AI:LOCK / @AI:CONSTRAINT 协议声明完整性",
            "checked_digest": candidate_digest,
            "summary_zh": "不适用：基线未包含 @AI:LOCK 或 @AI:CONSTRAINT 协议声明",
            "summary_en": "Not applicable: baseline has no @AI:LOCK or @AI:CONSTRAINT declarations",
            "details": {},
            "output_text": "",
            "exit_code": 0,
        })
    else:
        proto_ok = len(protocol_tamper_reasons) == 0
        checks.append({
            "checker_id": "protocol_integrity",
            "checker_version": ADAPTER_VERSION,
            "category": "scope",
            "status": "PASS" if proto_ok else "FAIL",
            "handling": "ALLOWED" if proto_ok else "BLOCKED",
            "waivable": False,
            "scope_desc": f"{len(base_protected_markers)} 个基线保护/规则标记",
            "checked_digest": candidate_digest,
            "summary_zh": (
                "基线 @AI:LOCK 与 @AI:CONSTRAINT 声明保持完整，未发生标签自改"
                if proto_ok
                else f"检测到 {len(protocol_tamper_reasons)} 处协议标签或规则篡改（已禁止）"
            ),
            "summary_en": (
                "Baseline @AI:LOCK and @AI:CONSTRAINT declarations intact"
                if proto_ok
                else f"Detected {len(protocol_tamper_reasons)} protocol tag/rule self-modification violation(s)"
            ),
            "details": {"violations": protocol_tamper_reasons},
            "output_text": "\n".join(protocol_tamper_reasons),
            "exit_code": 0 if proto_ok else 1,
        })

    # 3. 保护区块 (@AI:LOCK) 内容完整性检查 (A02)
    base_locks = [o for o in base_objects if o["tag"] == "LOCK"]
    cand_parsed = cand_info["parsed"]
    cand_lock_segs = [s for s in cand_parsed.get("segments", []) if s.get("kind") == "ai_block" and s.get("tag") == "LOCK"]
    lock_findings: List[Dict[str, Any]] = []
    lock_violations: List[str] = []

    if not base_locks:
        checks.append({
            "checker_id": "protected_locks",
            "checker_version": ADAPTER_VERSION,
            "category": "scope",
            "status": "NOT_APPLICABLE",
            "handling": "ALLOWED",
            "waivable": False,
            "scope_desc": "@AI:LOCK 保护区完整性",
            "checked_digest": candidate_digest,
            "summary_zh": "不适用：基线未声明 @AI:LOCK 保护区域",
            "summary_en": "Not applicable: no @AI:LOCK blocks in baseline",
            "details": {"locks": []},
            "output_text": "",
            "exit_code": 0,
        })
    else:
        for olk in base_locks:
            matched_cand = _find_matching_cand_lock(
                {"block_hash": olk["block_hash"], "signature": olk["signature"], "raw_text": olk["raw_text"]},
                cand_lock_segs,
            )
            preserved = bool(matched_cand and matched_cand.get("block_hash") == olk["block_hash"])
            if preserved:
                status_l = "PRESERVED"
            elif matched_cand and (
                f"hash:{olk['block_hash']}" in (matched_cand.get("raw_text") or "")
                or "[Implementation hidden & locked]" in (matched_cand.get("raw_text") or "")
            ):
                status_l = "STUBBED"
                lock_violations.append(f"保护对象 `{olk['object_id']}` ({olk['signature']}) 仍为折叠桩，需还原后再审")
            else:
                status_l = "TAMPERED" if matched_cand else "MISSING"
                lock_violations.append(
                    f"禁止修改受保护对象 `{olk['object_id']}` ({olk['signature']})：{status_l}"
                )
            lock_findings.append({
                "object_id": olk["object_id"],
                "signature": olk["signature"],
                "status": status_l,
                "original_hash": olk["block_hash"],
                "candidate_hash": matched_cand.get("block_hash") if matched_cand else "MISSING",
                "start_line": olk["start_line"],
                "end_line": olk["end_line"],
            })
        locks_ok = len(lock_violations) == 0
        checks.append({
            "checker_id": "protected_locks",
            "checker_version": ADAPTER_VERSION,
            "category": "scope",
            "status": "PASS" if locks_ok else "FAIL",
            "handling": "ALLOWED" if locks_ok else "BLOCKED",
            "waivable": False,
            "scope_desc": f"{len(base_locks)} 个 @AI:LOCK 保护对象",
            "checked_digest": candidate_digest,
            "summary_zh": (
                f"全部 {len(base_locks)} 个 @AI:LOCK 保护对象指纹一致"
                if locks_ok
                else f"{len(lock_violations)} 个保护对象被改动或缺失（已禁止）"
            ),
            "summary_en": (
                f"All {len(base_locks)} @AI:LOCK protected object(s) preserved"
                if locks_ok
                else f"{len(lock_violations)} protected object(s) tampered or missing (blocked)"
            ),
            "details": {"locks": lock_findings, "violations": lock_violations},
            "output_text": "\n".join(lock_violations),
            "exit_code": 0 if locks_ok else 1,
        })

    # 4. 修改范围与受控函数边界检查 (A02, A09, Section 8.1)
    allowed_objs = policy.get("allowed_objects")
    strict_scope = bool(policy.get("strict_scope", True))
    strict_top_func = bool(policy.get("strict_top_level_function_only", False))
    out_of_scope_groups = [g for g in change_groups if g.get("out_of_scope")]
    non_func_boundary_groups = [
        g for g in change_groups
        if is_py and not g.get("is_strict_top_level_function") and not g.get("out_of_scope")
    ]
    scope_issues: List[str] = []
    for g in out_of_scope_groups:
        scope_issues.append(
            f"对象 `{g['object_id']}` ({g['label']}, L{g['base_line_range'][0]}-{g['base_line_range'][1]}) 超出本次授权修改范围"
        )
    if strict_top_func and non_func_boundary_groups:
        for g in non_func_boundary_groups:
            scope_issues.append(
                f"对象 `{g['object_id']}` 不是带明确边界的单个顶层 Python 函数，当前严格函数替换策略不予放行"
            )

    if scope_issues:
        scope_status = "FAIL"
        scope_handling = "BLOCKED" if strict_scope or strict_top_func else "NEEDS_REVIEW"
    else:
        scope_status = "PASS"
        scope_handling = "ALLOWED"

    scope_desc_str = (
        "允许对象: " + (", ".join(allowed_objs) if isinstance(allowed_objs, list) and allowed_objs else "基线 @AI:EDIT 范围")
    )
    checks.append({
        "checker_id": "change_scope",
        "checker_version": ADAPTER_VERSION,
        "category": "scope",
        "status": scope_status,
        "handling": scope_handling,
        "waivable": False if scope_handling == "BLOCKED" else True,
        "scope_desc": scope_desc_str,
        "checked_digest": candidate_digest,
        "summary_zh": (
            "所有修改均位于授权范围内"
            + (
                f"（提示：{len(non_func_boundary_groups)} 处修改为非单顶层函数区域）"
                if non_func_boundary_groups and not strict_top_func
                else ""
            )
            if scope_status == "PASS"
            else f"检测到 {len(scope_issues)} 处越界修改（已禁止）"
        ),
        "summary_en": (
            "All modifications stay within authorized change scope"
            if scope_status == "PASS"
            else f"Detected {len(scope_issues)} out-of-scope modification(s) (blocked)"
        ),
        "details": {
            "allowed_objects": allowed_objs,
            "strict_scope": strict_scope,
            "strict_top_level_function_only": strict_top_func,
            "out_of_scope_objects": [g["object_id"] for g in out_of_scope_groups],
            "non_top_level_function_objects": [g["object_id"] for g in non_func_boundary_groups],
            "issues": scope_issues,
        },
        "output_text": "\n".join(scope_issues),
        "exit_code": 0 if scope_status == "PASS" else 1,
    })

    # 5. 语法与静态导入约束检查 (Python AST vs 非 Python UNSUPPORTED — A10)
    base_constraints = [o for o in base_objects if o["tag"] == "CONSTRAINT"]
    forbid_tokens, forbid_imports, natural_rules = _extract_natural_language_constraints(base_constraints)

    if is_py:
        ast_res = _check_python_ast_strict(candidate_text, filename, forbid_imports)
        checks.append({
            "checker_id": "syntax_check",
            "checker_version": ADAPTER_VERSION,
            "category": "syntax",
            "status": "PASS" if ast_res["syntax_ok"] else "FAIL",
            "handling": "ALLOWED" if ast_res["syntax_ok"] else "BLOCKED",
            "waivable": False,
            "scope_desc": "Python ast.parse + compile 语法编译检查",
            "checked_digest": candidate_digest,
            "summary_zh": "Python 语法与编译检查通过" if ast_res["syntax_ok"] else ast_res["syntax_error"],
            "summary_en": "Python AST parse & compile passed" if ast_res["syntax_ok"] else ast_res["syntax_error"],
            "details": {"language": "python", "syntax_error": ast_res["syntax_error"]},
            "output_text": ast_res["syntax_error"],
            "exit_code": 0 if ast_res["syntax_ok"] else 1,
        })
    else:
        ast_res = {"syntax_ok": None, "import_violations": [], "unverified_imports": []}
        checks.append({
            "checker_id": "syntax_check",
            "checker_version": ADAPTER_VERSION,
            "category": "syntax",
            "status": "UNSUPPORTED",
            "handling": "NEEDS_REVIEW" if policy.get("require_syntax_check_all_languages") else "INFO",
            "waivable": True,
            "scope_desc": f"{lang_label} 语法检查",
            "checked_digest": candidate_digest,
            "summary_zh": f"不支持：当前仅内置 Python 语法/AST 检查器，{lang_label} 暂不支持自动语法检查",
            "summary_en": f"Unsupported: only Python syntax/AST checker is built in; {lang_label} syntax check is unavailable",
            "details": {"language": lang_spec.id if lang_spec else "unknown", "supported_languages": ["python"]},
            "output_text": "",
            "exit_code": None,
        })

    # 6. 机械约束规则检查 (@AI:CONSTRAINT)
    lexical_hits: List[str] = []
    if forbid_tokens:
        is_sql = filename.lower().endswith(".sql")
        case_sens = frozenset({"function", "class", "type", "object", "string", "number", "boolean", "array", "map", "set", "error"})
        for lno, line in enumerate(candidate_text.splitlines(), 1):
            if _is_comment_line(line, lang_spec):
                continue
            stripped = line.strip()
            for tok in forbid_tokens:
                use_ic = is_sql or (tok.lower() not in case_sens and tok.islower())
                flags = re.IGNORECASE if use_ic else 0
                if re.search(rf"\b{re.escape(tok)}\b", stripped, flags):
                    msg = f"第 {lno} 行命中禁用词 `{tok}`: `{stripped}`"
                    if msg not in lexical_hits:
                        lexical_hits.append(msg)

    mech_violations = list(ast_res["import_violations"]) + list(ast_res["unverified_imports"]) + lexical_hits
    if not forbid_imports and not forbid_tokens:
        checks.append({
            "checker_id": "mechanical_constraints",
            "checker_version": ADAPTER_VERSION,
            "category": "constraints",
            "status": "NOT_APPLICABLE",
            "handling": "ALLOWED",
            "waivable": False,
            "scope_desc": "可机械校验的 @AI:CONSTRAINT 规则",
            "checked_digest": candidate_digest,
            "summary_zh": "不适用：基线未声明可机械校验的 FORBID_IMPORT / FORBID 规则",
            "summary_en": "Not applicable: no mechanical FORBID_IMPORT / FORBID rules declared",
            "details": {},
            "output_text": "",
            "exit_code": 0,
        })
    else:
        mech_ok = len(mech_violations) == 0
        checks.append({
            "checker_id": "mechanical_constraints",
            "checker_version": ADAPTER_VERSION,
            "category": "constraints",
            "status": "PASS" if mech_ok else "FAIL",
            "handling": "ALLOWED" if mech_ok else "BLOCKED",
            "waivable": False,
            "scope_desc": f"FORBID_IMPORT={forbid_imports}, FORBID={forbid_tokens}",
            "checked_digest": candidate_digest,
            "summary_zh": (
                "机械约束规则全部通过"
                if mech_ok
                else f"违反机械约束或存在无法解析的相对/星号导入 ({len(mech_violations)} 项)"
            ),
            "summary_en": (
                "All mechanical constraint rules passed"
                if mech_ok
                else f"Mechanical constraint violation(s) or unverified imports ({len(mech_violations)})"
            ),
            "details": {
                "forbid_imports": forbid_imports,
                "forbid_tokens": forbid_tokens,
                "violations": mech_violations,
            },
            "output_text": "\n".join(mech_violations),
            "exit_code": 0 if mech_ok else 1,
        })

    # 7. 自然语言约束（不可伪装为机器 PASS）
    if natural_rules:
        checks.append({
            "checker_id": "natural_language_constraints",
            "checker_version": ADAPTER_VERSION,
            "category": "constraints",
            "status": "UNSUPPORTED",
            "handling": "NEEDS_REVIEW" if policy.get("require_human_for_natural_constraints", False) else "INFO",
            "waivable": True,
            "scope_desc": f"{len(natural_rules)} 条自然语言约束（需人工判断，非机器验证）",
            "checked_digest": candidate_digest,
            "summary_zh": f"存在 {len(natural_rules)} 条自然语言约束无法自动机检，请人工核对",
            "summary_en": f"{len(natural_rules)} natural-language constraint(s) require human judgment (not mechanically verified)",
            "details": {"rules": natural_rules},
            "output_text": "\n".join(f"[{r['block_id']}] {r['text']}" for r in natural_rules),
            "exit_code": None,
        })

    # 8. 测试/验收数据修改提醒 (Section 8.1)
    is_test_file = bool(
        re.search(r"(?:^|/)(?:test_[^/]+|[^/]+_test\.py|tests/|fixtures/)", filename.lower())
    )
    touched_asserts = any(
        "assert " in g.get("candidate_text", "") or "def test_" in g.get("candidate_text", "")
        for g in change_groups
    )
    if is_test_file or touched_asserts:
        checks.append({
            "checker_id": "test_or_fixture_change",
            "checker_version": ADAPTER_VERSION,
            "category": "integrity",
            "status": "PASS",
            "handling": "NEEDS_REVIEW",
            "waivable": True,
            "scope_desc": "测试或验收预期变更可见性提示",
            "checked_digest": candidate_digest,
            "summary_zh": "候选改动涉及测试文件或断言语句，不能将提案自行改写的预期视为独立正确性证据",
            "summary_en": "Candidate modifies test files or assertions; self-edited expectations are not independent verification",
            "details": {"is_test_file": is_test_file, "touched_asserts": touched_asserts},
            "output_text": "",
            "exit_code": 0,
        })

    # 9. 普通格式提示 (Advisory INFO — 不会阻断应用，用于验证 A09 警告分级)
    advisories: List[str] = []
    if not change_groups:
        advisories.append("候选内容与基线文本完全相同，没有实质差异")
    for g in change_groups:
        for ln in (g.get("candidate_text") or "").splitlines():
            if ln.endswith((" ", "\t")):
                advisories.append(f"对象 `{g['object_id']}` 存在行尾多余空白（仅格式提示，不阻断应用）")
                break
    checks.append({
        "checker_id": "style_advisory",
        "checker_version": ADAPTER_VERSION,
        "category": "advisory",
        "status": "PASS",
        "handling": "INFO",
        "waivable": True,
        "scope_desc": "普通格式与空白提示",
        "checked_digest": candidate_digest,
        "summary_zh": "；".join(advisories) if advisories else "无格式提示",
        "summary_en": "; ".join(advisories) if advisories else "No style advisories",
        "details": {"advisories": advisories},
        "output_text": "\n".join(advisories),
        "exit_code": 0,
    })

    # 10. 项目测试检查（未运行时显式为 NOT_RUN，不冒充 PASS！A09）
    test_cmd = policy.get("test_command")
    require_tests = bool(policy.get("require_tests", False))
    if run_tests and isinstance(test_cmd, list) and test_cmd and workspace_dir is not None:
        try:
            proc = subprocess.run(
                [str(x) for x in test_cmd],
                cwd=str(workspace_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=int(policy.get("test_timeout_sec", 60)),
            )
            out_txt = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-4000:]
            passed_t = proc.returncode == 0
            checks.append({
                "checker_id": "project_tests",
                "checker_version": ADAPTER_VERSION,
                "category": "tests",
                "status": "PASS" if passed_t else "FAIL",
                "handling": "ALLOWED" if passed_t else ("BLOCKED" if require_tests else "NEEDS_REVIEW"),
                "waivable": not require_tests,
                "scope_desc": " ".join(str(x) for x in test_cmd),
                "checked_digest": candidate_digest,
                "summary_zh": "项目测试命令执行通过" if passed_t else f"项目测试失败 (exit={proc.returncode})",
                "summary_en": "Project tests passed" if passed_t else f"Project tests failed (exit={proc.returncode})",
                "details": {"command": test_cmd, "returncode": proc.returncode},
                "output_text": out_txt,
                "exit_code": proc.returncode,
            })
        except subprocess.TimeoutExpired:
            checks.append({
                "checker_id": "project_tests",
                "checker_version": ADAPTER_VERSION,
                "category": "tests",
                "status": "ERROR",
                "handling": "BLOCKED" if require_tests else "NEEDS_REVIEW",
                "waivable": not require_tests,
                "scope_desc": " ".join(str(x) for x in test_cmd),
                "checked_digest": candidate_digest,
                "summary_zh": "检查错误：项目测试命令执行超时",
                "summary_en": "Check error: project test command timed out",
                "details": {"command": test_cmd, "error": "timeout"},
                "output_text": "TimeoutExpired",
                "exit_code": None,
            })
        except OSError as err:
            checks.append({
                "checker_id": "project_tests",
                "checker_version": ADAPTER_VERSION,
                "category": "tests",
                "status": "ERROR",
                "handling": "BLOCKED" if require_tests else "NEEDS_REVIEW",
                "waivable": not require_tests,
                "scope_desc": " ".join(str(x) for x in test_cmd),
                "checked_digest": candidate_digest,
                "summary_zh": f"检查错误：无法启动测试命令 ({err})",
                "summary_en": f"Check error: failed to launch test command ({err})",
                "details": {"command": test_cmd, "error": str(err)},
                "output_text": str(err),
                "exit_code": None,
            })
    else:
        reason_zh = (
            "未运行：已配置测试命令但尚未在本次修订上执行"
            if isinstance(test_cmd, list) and test_cmd
            else "未运行：当前项目策略未配置自动测试命令"
        )
        reason_en = (
            "Not run: configured test command has not been executed on this revision"
            if isinstance(test_cmd, list) and test_cmd
            else "Not run: no project test command configured"
        )
        checks.append({
            "checker_id": "project_tests",
            "checker_version": ADAPTER_VERSION,
            "category": "tests",
            "status": "NOT_RUN",
            "handling": "BLOCKED" if require_tests else "INFO",
            "waivable": True,
            "scope_desc": "项目测试套件",
            "checked_digest": candidate_digest,
            "summary_zh": reason_zh,
            "summary_en": reason_en,
            "details": {"configured_command": test_cmd or [], "require_tests": require_tests},
            "output_text": "",
            "exit_code": None,
        })

    return checks


# =============================================================================
# 3. JSON 参数适配器 (严格重复键检测、Schema 校验、字段 Diff 与保真写回)
# =============================================================================


class _TrackedJsonObject:
    """内部包装：在 json.loads 阶段捕获每个 JSON 对象内的重复键以便报告精确嵌套路径。"""

    def __init__(self, pairs: List[Tuple[str, Any]]) -> None:
        self.data: Dict[str, Any] = {}
        self.duplicate_keys: List[str] = []
        seen: Set[str] = set()
        for k, v in pairs:
            if k in seen:
                if k not in self.duplicate_keys:
                    self.duplicate_keys.append(k)
            seen.add(k)
            self.data[k] = v


def _unwrap_tracked_json(node: Any, path: str, duplicates_out: List[str]) -> Any:
    if isinstance(node, _TrackedJsonObject):
        for dk in node.duplicate_keys:
            duplicates_out.append(f"{path}.{dk}")
        return {k: _unwrap_tracked_json(v, f"{path}.{k}", duplicates_out) for k, v in node.data.items()}
    if isinstance(node, list):
        return [_unwrap_tracked_json(v, f"{path}[{idx}]", duplicates_out) for idx, v in enumerate(node)]
    return node


def parse_json_strict(raw_text: str) -> Dict[str, Any]:
    """
    严格解析标准 JSON（不支持注释/尾逗号/JSONC）：
    - 拒绝任意嵌套层级的重复键，并返回精确字段路径
    - 拒绝 NaN / Infinity / -Infinity
    """
    def _reject_constant(token: str) -> Any:
        raise ValueError(f"非法 JSON 数值常量 `{token}`（不允许 NaN/Infinity）")

    try:
        tracked = json.loads(
            raw_text,
            object_pairs_hook=_TrackedJsonObject,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, ValueError) as err:
        return {
            "ok": False,
            "data": None,
            "duplicate_keys": [],
            "error_code": "invalid_json",
            "error": str(err),
        }

    duplicates: List[str] = []
    data = _unwrap_tracked_json(tracked, "$", duplicates)
    if duplicates:
        return {
            "ok": False,
            "data": data,
            "duplicate_keys": duplicates,
            "error_code": "duplicate_keys",
            "error": f"检测到重复 JSON 键（禁止静默覆盖）：{', '.join(duplicates)}",
        }
    return {
        "ok": True,
        "data": data,
        "duplicate_keys": [],
        "error_code": "",
        "error": "",
    }


def json_value_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "boolean"
    if isinstance(val, int):
        return "integer"
    if isinstance(val, float):
        return "number"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        return "array"
    if isinstance(val, dict):
        return "object"
    return type(val).__name__


def detect_json_indent(raw_text: str) -> Any:
    """探测原 JSON 文件的缩进风格（空格数或制表符），未探测到时默认 2 空格。"""
    for line in raw_text.splitlines():
        if not line.strip():
            continue
        if line.startswith("\t"):
            return "\t"
        m = re.match(r"^( +)\"", line)
        if m:
            return len(m.group(1))
    return 2


def serialize_json_preserving_format(obj: Any, base_text: str = "") -> str:
    """结构化序列化 JSON，保留原缩进与尾部换行；不接受 NaN/Infinity。"""
    indent = detect_json_indent(base_text) if base_text else 2
    rendered = json.dumps(obj, ensure_ascii=False, indent=indent, allow_nan=False)
    if not base_text or base_text.endswith(("\n", "\r\n")):
        rendered += "\n"
    return rendered


def infer_json_schema_id(rel_path: str, parsed_obj: Any) -> Optional[str]:
    """根据路径或字段特征自动识别内置 JSON 参数 Schema（支持用户手动覆盖）。"""
    if isinstance(parsed_obj, dict):
        qc_keys = {"min_features", "max_mito_pct", "mito_unit", "missing_policy"}
        if len(qc_keys.intersection(parsed_obj.keys())) >= 2:
            return "qc_filter_v1"
    low = (rel_path or "").lower()
    if "qc" in low and low.endswith(".json"):
        return "qc_filter_v1"
    return None


def validate_json_schema(obj: Any, schema: Dict[str, Any]) -> Dict[str, Any]:
    """按声明式 Schema 校验 JSON 参数：严格区分 bool 与 int/float，校验必填、枚举、范围、单位和未知字段。"""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not isinstance(obj, dict):
        return {
            "ok": False,
            "errors": [{"path": "$", "code": "root_not_object", "message": f"根节点必须是 JSON 对象，实际为 {json_value_type(obj)}"}],
            "warnings": [],
        }

    props = schema.get("properties") or {}
    required = schema.get("required") or []
    additional_policy = schema.get("additional_properties", "forbid")

    for req_key in required:
        if req_key not in obj:
            errors.append({
                "path": f"$.{req_key}",
                "code": "missing_required",
                "message": f"缺少必填字段 `{req_key}`",
            })

    for key, val in obj.items():
        path = f"$.{key}"
        if key not in props:
            if additional_policy == "forbid":
                errors.append({
                    "path": path,
                    "code": "unknown_field",
                    "message": f"不允许的未知字段 `{key}`（当前 schema 策略：forbid）",
                })
            elif additional_policy == "warn":
                warnings.append({
                    "path": path,
                    "code": "unknown_field",
                    "message": f"未在 schema 中定义的字段 `{key}`",
                })
            continue

        spec = props[key]
        expected_type = spec.get("type")
        actual_type = json_value_type(val)

        # 严格禁止布尔值冒充 integer / number (A16!)
        if expected_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 integer，实际为 {actual_type} ({val!r})",
                })
                continue
        elif expected_type == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 number，实际为 {actual_type} ({val!r})",
                })
                continue
        elif expected_type == "string":
            if not isinstance(val, str):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 string，实际为 {actual_type} ({val!r})",
                })
                continue
            if spec.get("min_length") is not None and len(val.strip()) < int(spec["min_length"]):
                errors.append({
                    "path": path,
                    "code": "min_length",
                    "message": f"字段 `{key}` 不能为空字符串",
                })
        elif expected_type == "boolean":
            if not isinstance(val, bool):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 boolean，实际为 {actual_type}",
                })
                continue
        elif expected_type == "array":
            if not isinstance(val, list):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 array，实际为 {actual_type}",
                })
                continue
        elif expected_type == "object":
            if not isinstance(val, dict):
                errors.append({
                    "path": path,
                    "code": "invalid_type",
                    "message": f"字段 `{key}` 期望 object，实际为 {actual_type}",
                })
                continue

        if "enum" in spec and val not in spec["enum"]:
            errors.append({
                "path": path,
                "code": "invalid_enum",
                "message": f"字段 `{key}` 的值 {val!r} 不在允许枚举 {spec['enum']} 中",
            })

        if expected_type in ("integer", "number"):
            if "min" in spec and val < spec["min"]:
                errors.append({
                    "path": path,
                    "code": "out_of_range",
                    "message": f"字段 `{key}` 的值 {val} 小于允许下限 {spec['min']}",
                })
            if "max" in spec and val > spec["max"]:
                errors.append({
                    "path": path,
                    "code": "out_of_range",
                    "message": f"字段 `{key}` 的值 {val} 超过允许上限 {spec['max']}",
                })

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def diff_json_objects(
    base_obj: Any,
    cand_obj: Any,
    schema: Optional[Dict[str, Any]] = None,
    prefix: str = "$",
) -> List[Dict[str, Any]]:
    """
    递归计算嵌套 JSON 对象的字段级差异（数组视为整体变更对象）。
    """
    diffs: List[Dict[str, Any]] = []
    props = (schema or {}).get("properties") or {}

    def _meta_for(path: str) -> Dict[str, Any]:
        top_key = path[2:].split(".", 1)[0] if path.startswith("$.") else path
        spec = props.get(top_key) or {}
        return {
            "unit": spec.get("unit", ""),
            "operator": spec.get("operator", ""),
            "description_zh": spec.get("description_zh", ""),
            "description_en": spec.get("description_en", ""),
            "analysis_meaning_change": bool(spec.get("analysis_impact", True)),
        }

    def _values_equal(a: Any, b: Any) -> bool:
        if type(a) is not type(b):
            # 明确区分 bool 与 int (True != 1)，并区分 int/float 类型变化在 UI 中可见
            if isinstance(a, bool) or isinstance(b, bool):
                return False
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return a == b
            return False
        return a == b

    def _walk(a: Any, b: Any, path: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            all_keys = list(a.keys()) + [k for k in b.keys() if k not in a]
            for k in all_keys:
                child_path = f"{path}.{k}"
                if k not in b:
                    m = _meta_for(child_path)
                    diffs.append({
                        "path": child_path,
                        "key": k,
                        "op": "removed",
                        "old_value": copy.deepcopy(a[k]),
                        "new_value": None,
                        "old_type": json_value_type(a[k]),
                        "new_type": "absent",
                        **m,
                    })
                elif k not in a:
                    m = _meta_for(child_path)
                    diffs.append({
                        "path": child_path,
                        "key": k,
                        "op": "added",
                        "old_value": None,
                        "new_value": copy.deepcopy(b[k]),
                        "old_type": "absent",
                        "new_type": json_value_type(b[k]),
                        **m,
                    })
                else:
                    _walk(a[k], b[k], child_path)
            return

        if not _values_equal(a, b):
            m = _meta_for(path)
            diffs.append({
                "path": path,
                "key": path.rsplit(".", 1)[-1],
                "op": "replaced",
                "old_value": copy.deepcopy(a),
                "new_value": copy.deepcopy(b),
                "old_type": json_value_type(a),
                "new_type": json_value_type(b),
                **m,
            })

    _walk(base_obj, cand_obj, prefix)
    return diffs


def apply_json_field_updates(base_text: str, field_updates: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    结构化更新 JSON 字段（支持顶层键或 `$.a.b` / `a.b` 路径），保留原缩进、键顺序与未改字段值。
    """
    parsed = parse_json_strict(base_text)
    if not parsed["ok"] or not isinstance(parsed["data"], dict):
        raise ValueError(f"基线 JSON 无法结构化解析：{parsed['error']}")
    updated = copy.deepcopy(parsed["data"])

    for raw_path, new_val in field_updates.items():
        clean = str(raw_path).strip()
        if clean.startswith("$."):
            clean = clean[2:]
        parts = [p for p in clean.split(".") if p]
        if not parts:
            continue
        cur = updated
        for part in parts[:-1]:
            if part not in cur or not isinstance(cur[part], dict):
                cur[part] = {}
            cur = cur[part]
        cur[parts[-1]] = copy.deepcopy(new_val)

    return serialize_json_preserving_format(updated, base_text), updated


def _set_by_json_path(obj: Dict[str, Any], path: str, value: Any) -> None:
    clean = path[2:] if path.startswith("$.") else path
    parts = [p for p in clean.split(".") if p]
    cur = obj
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = copy.deepcopy(value)


def _delete_by_json_path(obj: Dict[str, Any], path: str) -> None:
    clean = path[2:] if path.startswith("$.") else path
    parts = [p for p in clean.split(".") if p]
    cur = obj
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            return
        cur = cur[part]
    cur.pop(parts[-1], None)


def compose_json_from_selected_groups(
    base_text: str,
    change_groups: List[Dict[str, Any]],
    selected_group_ids: List[str],
) -> str:
    """根据选中的 JSON 字段修改组从基线结构化重建候选 JSON。"""
    parsed = parse_json_strict(base_text)
    if not parsed["ok"] or not isinstance(parsed["data"], dict):
        raise ValueError(f"基线 JSON 无效：{parsed['error']}")
    selected_set = set(selected_group_ids)
    out = copy.deepcopy(parsed["data"])
    for g in change_groups:
        if g["group_id"] not in selected_set:
            continue
        path = g["object_id"]
        op = g["op"]
        if op in ("added", "replaced"):
            _set_by_json_path(out, path, g["new_value"])
        elif op == "removed":
            _delete_by_json_path(out, path)
    return serialize_json_preserving_format(out, base_text)


def extract_json_change_groups(
    base_text: str,
    candidate_text: str,
    filename: str,
    schema_id: Optional[str] = None,
    allowed_objects: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """提取 JSON 字段修改组、结构化 Diff 与原文 Diff。"""
    base_res = parse_json_strict(base_text)
    cand_res = parse_json_strict(candidate_text)
    diff_lines, diff_stats = _build_annotated_diff(base_text, candidate_text, filename, lock_ranges=[])

    resolved_schema_id = schema_id
    if resolved_schema_id is None and base_res["ok"]:
        resolved_schema_id = infer_json_schema_id(filename, base_res["data"])
    schema = BUILTIN_JSON_SCHEMAS.get(resolved_schema_id or "") if resolved_schema_id else None

    effective_allowed: Optional[Set[str]] = None
    if allowed_objects is not None and "*" not in allowed_objects:
        effective_allowed = {p if p.startswith("$.") else f"$.{p}" for p in allowed_objects}

    if not base_res["ok"] or not cand_res["ok"]:
        return [], {
            "kind": "json_diff",
            "structured_ok": False,
            "base_parse_error": base_res["error"],
            "candidate_parse_error": cand_res["error"],
            "schema_id": resolved_schema_id or "",
            "field_diffs": [],
            "unmodified_fields": [],
            "diff_lines": diff_lines,
            "diff_stats": diff_stats,
        }

    field_diffs = diff_json_objects(base_res["data"], cand_res["data"], schema=schema)
    groups: List[Dict[str, Any]] = []
    for idx, fd in enumerate(field_diffs, 1):
        out_of_scope = bool(effective_allowed is not None and fd["path"] not in effective_allowed)
        groups.append({
            "group_id": f"field_{idx}_{re.sub(r'[^A-Za-z0-9_-]+', '_', fd['path'].lstrip('$.'))}",
            "index": idx,
            "op": fd["op"],
            "label": f"{fd['path']} ({fd['op']})",
            "object_id": fd["path"],
            "touched_object_ids": [fd["path"]],
            "baseline_tag": "JSON_FIELD",
            "symbol": fd["key"],
            "old_value": fd["old_value"],
            "new_value": fd["new_value"],
            "old_type": fd["old_type"],
            "new_type": fd["new_type"],
            "unit": fd["unit"],
            "analysis_meaning_change": fd["analysis_meaning_change"],
            "touches_protected": False,
            "out_of_scope": out_of_scope,
            "dependencies": [],
            "can_toggle": True,
        })

    # 记录未修改字段供展示与完整性验证
    changed_paths = {fd["path"] for fd in field_diffs}
    unmodified_fields: List[Dict[str, Any]] = []
    if isinstance(base_res["data"], dict):
        for k, v in base_res["data"].items():
            p = f"$.{k}"
            if p not in changed_paths and not any(cp.startswith(p + ".") for cp in changed_paths):
                unmodified_fields.append({"path": p, "value": v, "type": json_value_type(v)})

    return groups, {
        "kind": "json_diff",
        "structured_ok": True,
        "schema_id": resolved_schema_id or "",
        "schema_title_zh": schema["title_zh"] if schema else "通用 JSON（未绑定特定 Schema）",
        "schema_title_en": schema["title_en"] if schema else "Generic JSON (no schema bound)",
        "base_object": base_res["data"],
        "candidate_object": cand_res["data"],
        "base_canonical_digest": canonical_digest(base_res["data"]),
        "candidate_canonical_digest": canonical_digest(cand_res["data"]),
        "field_diffs": field_diffs,
        "unmodified_fields": unmodified_fields,
        "diff_lines": diff_lines,
        "diff_stats": diff_stats,
    }


def run_json_checks(
    *,
    base_text: str,
    candidate_text: str,
    filename: str,
    candidate_digest: str,
    policy: Dict[str, Any],
    base_snap_meta: Dict[str, Any],
    change_groups: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """对 JSON 参数候选执行逐项结构化检查。"""
    checks: List[Dict[str, Any]] = []

    enc_ok = bool(base_snap_meta.get("encoding_supported", True))
    checks.append({
        "checker_id": "encoding_roundtrip",
        "checker_version": ADAPTER_VERSION,
        "category": "integrity",
        "status": "PASS" if enc_ok else "UNSUPPORTED",
        "handling": "ALLOWED" if enc_ok else "BLOCKED",
        "waivable": False,
        "scope_desc": f"{filename} ({base_snap_meta.get('encoding', 'utf-8')} / {base_snap_meta.get('newline_style', 'LF')})",
        "checked_digest": candidate_digest,
        "summary_zh": "JSON 编码与换行可安全往返" if enc_ok else base_snap_meta.get("error", "不支持的编码"),
        "summary_en": "JSON encoding roundtrip supported" if enc_ok else "Unsupported encoding",
        "details": {},
        "output_text": "",
        "exit_code": 0 if enc_ok else 1,
    })

    # 1. 严格 JSON 语法与重复键检查
    cand_res = parse_json_strict(candidate_text)
    base_res = parse_json_strict(base_text)
    checks.append({
        "checker_id": "json_syntax_integrity",
        "checker_version": ADAPTER_VERSION,
        "category": "syntax",
        "status": "PASS" if cand_res["ok"] else "FAIL",
        "handling": "ALLOWED" if cand_res["ok"] else "BLOCKED",
        "waivable": False,
        "scope_desc": "标准 RFC 8259 JSON + 重复键拒绝 + 非法数值常量拒绝",
        "checked_digest": candidate_digest,
        "summary_zh": (
            "标准 JSON 语法合法，无重复键与非法常量"
            if cand_res["ok"]
            else f"JSON 完整性校验失败：{cand_res['error']}"
        ),
        "summary_en": (
            "Valid standard JSON with no duplicate keys or NaN/Infinity"
            if cand_res["ok"]
            else f"JSON integrity failed: {cand_res['error']}"
        ),
        "details": {
            "error_code": cand_res["error_code"],
            "duplicate_keys": cand_res["duplicate_keys"],
        },
        "output_text": cand_res["error"],
        "exit_code": 0 if cand_res["ok"] else 1,
    })

    # 2. Schema 检查
    schema_id = policy.get("json_schema_id")
    if not schema_id and base_res["ok"]:
        schema_id = infer_json_schema_id(filename, base_res["data"])
    schema = BUILTIN_JSON_SCHEMAS.get(schema_id or "") if schema_id else None

    if not cand_res["ok"]:
        checks.append({
            "checker_id": "json_schema_validation",
            "checker_version": ADAPTER_VERSION,
            "category": "schema",
            "status": "NOT_RUN",
            "handling": "BLOCKED",
            "waivable": False,
            "scope_desc": f"Schema ({schema_id or 'auto'})",
            "checked_digest": candidate_digest,
            "summary_zh": "未运行：JSON 语法或重复键错误导致无法执行 Schema 校验",
            "summary_en": "Not run: JSON syntax/duplicate-key error prevented schema validation",
            "details": {"schema_id": schema_id or ""},
            "output_text": "",
            "exit_code": None,
        })
    elif schema is None:
        checks.append({
            "checker_id": "json_schema_validation",
            "checker_version": ADAPTER_VERSION,
            "category": "schema",
            "status": "NOT_APPLICABLE",
            "handling": "INFO",
            "waivable": True,
            "scope_desc": "JSON Schema 校验",
            "checked_digest": candidate_digest,
            "summary_zh": "不适用：当前 JSON 文件未绑定特定参数 Schema，仅验证标准 JSON 语法",
            "summary_en": "Not applicable: no parameter schema bound to this JSON file",
            "details": {},
            "output_text": "",
            "exit_code": 0,
        })
    else:
        val_res = validate_json_schema(cand_res["data"], schema)
        err_lines = [f"{e['path']}: {e['message']}" for e in val_res["errors"]]
        checks.append({
            "checker_id": "json_schema_validation",
            "checker_version": schema.get("version", ADAPTER_VERSION),
            "category": "schema",
            "status": "PASS" if val_res["ok"] else "FAIL",
            "handling": "ALLOWED" if val_res["ok"] else "BLOCKED",
            "waivable": False,
            "scope_desc": f"Schema `{schema['schema_id']}` v{schema['version']}",
            "checked_digest": candidate_digest,
            "summary_zh": (
                f"Schema `{schema['schema_id']}` 校验全部通过（类型/必填/枚举/范围/单位/未知字段）"
                if val_res["ok"]
                else f"Schema 校验失败 ({len(val_res['errors'])} 项)：{err_lines[0]}"
            ),
            "summary_en": (
                f"Schema `{schema['schema_id']}` validation passed"
                if val_res["ok"]
                else f"Schema validation failed ({len(val_res['errors'])} error(s))"
            ),
            "details": {"schema_id": schema["schema_id"], "errors": val_res["errors"], "warnings": val_res["warnings"]},
            "output_text": "\n".join(err_lines),
            "exit_code": 0 if val_res["ok"] else 1,
        })

    # 3. 字段范围检查
    out_of_scope = [g for g in change_groups if g.get("out_of_scope")]
    strict_scope = bool(policy.get("strict_scope", True))
    checks.append({
        "checker_id": "change_scope",
        "checker_version": ADAPTER_VERSION,
        "category": "scope",
        "status": "PASS" if not out_of_scope else "FAIL",
        "handling": "ALLOWED" if not out_of_scope else ("BLOCKED" if strict_scope else "NEEDS_REVIEW"),
        "waivable": False if strict_scope else True,
        "scope_desc": f"允许字段: {policy.get('allowed_objects', ['*'])}",
        "checked_digest": candidate_digest,
        "summary_zh": (
            f"全部 {len(change_groups)} 项字段修改均在允许范围内"
            if not out_of_scope
            else f"{len(out_of_scope)} 个字段超出本次授权范围: {', '.join(g['object_id'] for g in out_of_scope)}"
        ),
        "summary_en": (
            f"All {len(change_groups)} field modification(s) within authorized scope"
            if not out_of_scope
            else f"{len(out_of_scope)} field(s) out of scope"
        ),
        "details": {"out_of_scope_fields": [g["object_id"] for g in out_of_scope]},
        "output_text": "\n".join(f"越界字段: {g['object_id']}" for g in out_of_scope),
        "exit_code": 0 if not out_of_scope else 1,
    })

    # 4. 分析含义变更提示（阈值或缺失策略变化不得被当作仅性能优化）
    meaning_changes = [g for g in change_groups if g.get("analysis_meaning_change")]
    if meaning_changes:
        checks.append({
            "checker_id": "analysis_meaning_notice",
            "checker_version": ADAPTER_VERSION,
            "category": "advisory",
            "status": "PASS",
            "handling": "INFO",
            "waivable": True,
            "scope_desc": "分析含义变更识别",
            "checked_digest": candidate_digest,
            "summary_zh": (
                "检测到分析规则/阈值变更（"
                + ", ".join(g["object_id"] for g in meaning_changes)
                + "）：此类修改会改变筛选结果含义，请结合证据页精确集合差异判断"
            ),
            "summary_en": (
                "Analytical parameter change(s) detected ("
                + ", ".join(g["object_id"] for g in meaning_changes)
                + "): review exact set changes in Evidence"
            ),
            "details": {"fields": [g["object_id"] for g in meaning_changes]},
            "output_text": "",
            "exit_code": 0,
        })

    return checks
