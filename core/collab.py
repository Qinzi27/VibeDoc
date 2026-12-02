# -*- coding: utf-8 -*-
"""
VibeDoc 人机协作实验室核心引擎 (Human-AI Collaboration Engine)

将 VibeDoc 的 @AI:* 语义协议扩展为完整的多语言人机协作闭环：
1. 权限地图 (Ownership Map)：解析文档内每个模块的归属角色（人类守护 LOCK / AI 焦点 EDIT / 红线约束 CONSTRAINT / 背景 CONTEXT / 屏蔽 SKIP）
2. 上下文编译器 (Multi-Language Context Compiler)：按语言注释语法执行硬裁剪或软协议编译，并生成即拷即用的人机交接任务包
3. 提案门禁审查与安全合并 (Proposal Gate & Diff Review)：校验 @AI:LOCK 完整性（含硬模式折叠桩识别与一键还原）、@AI:CONSTRAINT 违禁词 + Python 静态 AST 导入校验、@AI:EDIT 焦点与越界漂移审计、行级 Diff
4. 场景模拟器 & 协议实验基准 (Simulator & Benchmark Runner)：支持一键模拟合规/越权/硬编译回流场景，并直接运行 protocol_lab 与 preflight_lab 校验套件
"""

import ast
import difflib
import hashlib
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from core.languages import LanguageSpec, get_language_by_filename
from core.parser import AI_TAGS, END_TAG_RE, TAG_LINE_RE, parse_document, update_segment_in_document

VALID_LAB_ROLES = ("NONE", "LOCK", "EDIT", "CONSTRAINT", "CONTEXT", "SKIP")

_EXPLICIT_BLOCK_ID_RE = re.compile(
    r"^\s*(?:#|//|/\*+|<!--|--|%)?\s*@AI:(?:LOCK|EDIT|CONSTRAINT|CONTEXT|SKIP)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*(?:\*+/|-->)?\s*$",
    re.IGNORECASE,
)
_DECL_ID_PATTERNS = (
    re.compile(r"\b(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)"),
    re.compile(r"\b(?:class|interface|struct|enum|trait|protocol|actor|object|record|type)\s+([A-Za-z_$][A-Za-z0-9_$]*)"),
    re.compile(r"\b(?:function|func|fn|fun)\s*\*?\s*(?:\([^)]*\)\s*)?([A-Za-z_$][A-Za-z0-9_$]*)"),
    re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*="),
    re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*\(\s*\)\s*\{"),
)
_LOCK_NAME_HINTS = (
    "lock", "auth", "verify", "validate", "hash", "sign", "hmac", "encrypt",
    "decrypt", "redact", "sanitize", "audit", "seal", "load_model", "init",
    "connect", "pool", "cache", "guard", "check_env", "hardware", "attest",
    "format_", "normalize", "parse", "serialize", "config", "schema",
)
_EDIT_NAME_HINTS = (
    "run", "handle", "dispatch", "route", "process", "evaluate", "score",
    "stream", "generate", "plan", "render", "build", "create", "update",
    "apply", "execute", "pipeline", "workflow", "main", "chat", "infer",
)
_SKIP_TEXT_HINTS = (
    "todo", "fixme", "scratch", "draft", "debug", "备忘", "草稿", "临时", "废弃", "deprecated", "ignore", "忽略",
)


OWNER_META = {
    "LOCK": {"owner": "human_locked", "label_zh": "人类守护", "label_en": "Human Locked"},
    "EDIT": {"owner": "ai_editable", "label_zh": "AI 修改区", "label_en": "AI Target"},
    "CONSTRAINT": {"owner": "rule", "label_zh": "硬性红线", "label_en": "Constraint"},
    "CONTEXT": {"owner": "context", "label_zh": "协作背景", "label_en": "Context"},
    "SKIP": {"owner": "ignored", "label_zh": "屏蔽噪音", "label_en": "Stripped"},
}


def _estimate_tokens(text: str) -> int:
    """估算中英文混合文本的近似 Token 数（零依赖启发式）。"""
    if not text:
        return 0
    cjk_count = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    other_chars = max(0, len(text) - cjk_count)
    return max(1, int(round(cjk_count * 1.4 + other_chars / 3.8)))


def _format_comment(text: str, lang_spec: Optional[LanguageSpec], filename: str = "") -> str:
    """按目标文件语言格式化单行注释（纯 .css 始终使用 /* ... */ 块注释）。"""
    if filename.lower().endswith(".css") and lang_spec and lang_spec.comment_block:
        open_c, close_c = lang_spec.comment_block
        return f"{open_c} {text} {close_c}"
    if lang_spec and not lang_spec.comment_line and lang_spec.comment_block:
        open_c, close_c = lang_spec.comment_block
        return f"{open_c} {text} {close_c}"
    prefix = (lang_spec.comment_line if lang_spec and lang_spec.comment_line else "#")
    return f"{prefix} {text}"


def _is_comment_line(line: str, lang_spec: Optional[LanguageSpec]) -> bool:
    s = line.strip()
    if not s:
        return True
    if s.startswith(("#", "//", "--", "/*", "*", "*/", "<!--", "#=", "--[[")):
        return True
    if lang_spec and lang_spec.comment_line and s.startswith(lang_spec.comment_line):
        return True
    return False


def _extract_block_id(raw_text: str) -> str:
    lines = (raw_text or "").splitlines()
    if not lines:
        return ""
    m = _EXPLICIT_BLOCK_ID_RE.match(lines[0])
    return m.group(1) if m else ""


def _has_explicit_end(raw_text: str) -> bool:
    lines = (raw_text or "").splitlines()
    return len(lines) >= 2 and bool(END_TAG_RE.match(lines[-1]))


def _compute_call_degrees(parsed: Dict[str, Any]) -> Tuple[Dict[str, int], Dict[str, int]]:
    """基于流程图调用边计算每个区块的入度（被调用次数）与出度（调用次数）。"""
    flowchart = parsed.get("flowchart") or {}
    node_to_seg: Dict[str, str] = {}
    for node in flowchart.get("nodes", []):
        if node.get("id") and node.get("seg_id"):
            node_to_seg[node["id"]] = node["seg_id"]
    called_by: Dict[str, int] = {}
    calls: Dict[str, int] = {}
    for edge in flowchart.get("edges", []):
        if edge.get("kind") == "call":
            src = node_to_seg.get(edge.get("from", ""))
            dst = node_to_seg.get(edge.get("to", ""))
            if src:
                calls[src] = calls.get(src, 0) + 1
            if dst:
                called_by[dst] = called_by.get(dst, 0) + 1
    return called_by, calls


def _build_ownership_view(parsed: Dict[str, Any]) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    """构建每个文档段落的人机分工矩阵数据（含调用图入度与显式边界元信息）。"""
    counts = {
        "LOCK": 0,
        "EDIT": 0,
        "CONSTRAINT": 0,
        "CONTEXT": 0,
        "SKIP": 0,
        "UNMARKED": 0,
        "TOTAL": len(parsed.get("segments", [])),
    }
    called_by, calls = _compute_call_degrees(parsed)
    rows: List[Dict[str, Any]] = []
    for seg in parsed.get("segments", []):
        is_ai = seg.get("kind") == "ai_block"
        tag = seg.get("tag") if is_ai else "NONE"
        if is_ai and tag in counts:
            counts[tag] += 1
        else:
            counts["UNMARKED"] += 1
        meta = OWNER_META.get(tag, {"owner": "unassigned", "label_zh": "普通模块", "label_en": "Unassigned"})
        start_l = int(seg.get("start_line") or 1)
        end_l = int(seg.get("end_line") or start_l)
        raw_text = seg.get("raw_text") or ""
        rows.append({
            "id": seg["id"],
            "kind": seg["kind"],
            "tag": tag,
            "owner": meta["owner"],
            "owner_label_zh": meta["label_zh"],
            "owner_label_en": meta["label_en"],
            "signature": seg.get("signature") or f"Block L{start_l}-{end_l}",
            "purpose_comment": seg.get("purpose_comment") or "",
            "start_line": start_l,
            "end_line": end_l,
            "line_count": max(1, end_l - start_l + 1),
            "hidden_line_count": int(seg.get("hidden_line_count") or 0),
            "block_hash": seg.get("block_hash") or "",
            "block_id": _extract_block_id(raw_text) if is_ai else "",
            "has_explicit_end": _has_explicit_end(raw_text) if is_ai else False,
            "called_by_count": called_by.get(seg["id"], 0),
            "calls_count": calls.get(seg["id"], 0),
            "raw_text": raw_text,
        })
    return counts, rows


def _compile_lock_stub(seg: Dict[str, Any], lang_spec: Optional[LanguageSpec], fold: bool, filename: str = "") -> str:
    """将 @AI:LOCK 区块折叠为带哈希指纹的跨语言安全桩。"""
    if not fold:
        return seg["raw_text"]
    sig = seg.get("signature") or ""
    purpose = seg.get("purpose_comment") or ""
    bhash = seg.get("block_hash") or ""
    lines = [_format_comment(f"@AI:LOCK [PROTECTED - DO NOT MODIFY | hash:{bhash}]", lang_spec, filename)]
    if sig:
        lines.append(sig)
    if purpose:
        indent = "    " if sig.endswith((":", "{")) else ""
        lines.append(f"{indent}{_format_comment(purpose, lang_spec, filename)}")
    if sig.endswith(":"):
        lines.append("    ...  # [Implementation hidden & locked]")
    elif sig.endswith("{"):
        lines.append(f"    {_format_comment('[Implementation hidden & locked]', lang_spec, filename)}")
        lines.append("}")
    if END_TAG_RE.match((seg.get("raw_text") or "").splitlines()[-1]):
        lines.append(_format_comment("@AI:END", lang_spec, filename))
    return "\n".join(lines)


def build_protocol_system_prompt() -> str:
    """生成跨模型可迁移的 @AI:* 人机协作协议 Prompt。"""
    rules = [
        "You are collaborating with a human engineer through the VibeDoc @AI:* boundary protocol:",
    ]
    for _, meta in AI_TAGS.items():
        rules.append(f"- {meta['tag']} ({meta['meaning']}): {meta['behavior']}")
    rules.extend([
        "",
        "Mandatory Human-AI Handoff Rules:",
        "1. NEVER modify, delete, or rewrite any @AI:LOCK block (if folded with a hash stub, keep the stub intact).",
        "2. Focus your edits ONLY on @AI:EDIT blocks (or explicitly requested targets).",
        "3. Strictly obey every rule declared inside @AI:CONSTRAINT blocks.",
        "4. Ignore any notes or deprecated snippets inside @AI:SKIP.",
        "5. Return the complete updated document without removing existing @AI:* markers.",
    ])
    return "\n".join(rules)


def inspect_preflight_readiness(text: str, filename: str = "document.txt") -> Dict[str, Any]:
    """检查文档是否满足 experiments.preflight_lab 的严格 Python AST 约束前检格式。"""
    if not filename.lower().endswith(".py"):
        return {
            "supported": False,
            "ready": False,
            "reason_code": "non_python",
            "message_zh": "多语言上下文编译与交接已就绪；严格 AST 机械门禁目前面向 Python (.py)。",
            "message_en": "Multi-language context compilation ready; strict AST preflight currently targets Python (.py).",
            "editable_blocks": [],
            "mechanical_rules": [],
            "unsupported_constraints": [],
            "cli_preview": "",
        }
    try:
        from experiments.preflight_lab.protocol import ProtocolError, parse_source
    except Exception:
        return {
            "supported": False,
            "ready": False,
            "reason_code": "module_unavailable",
            "message_zh": "未加载 preflight_lab 严格解析模块。",
            "message_en": "preflight_lab strict protocol parser unavailable.",
            "editable_blocks": [],
            "mechanical_rules": [],
            "unsupported_constraints": [],
            "cli_preview": "",
        }
    try:
        strict = parse_source(text)
    except ProtocolError as err:
        return {
            "supported": True,
            "ready": False,
            "reason_code": err.code,
            "error_message": err.message,
            "message_zh": f"当前采用轻量标注（{err.code}）；可在沙盒中点击「升级显式 @AI:END」兼容严格 AST 门禁。",
            "message_en": f"Using lightweight markers ({err.code}); click 'Upgrade to Explicit @AI:END' in sandbox for strict AST gating.",
            "editable_blocks": [],
            "mechanical_rules": [],
            "unsupported_constraints": [],
            "cli_preview": "",
        }
    editable_blocks = [
        {"id": b["id"], "symbol": b.get("symbol", ""), "start_line": b["start_line"], "end_line": b["end_line"]}
        for b in strict["blocks"]
        if b["tag"] == "EDIT"
    ]
    if not editable_blocks:
        return {
            "supported": True,
            "ready": False,
            "reason_code": "no_edit_block",
            "message_zh": "显式语法合法，但尚未标记至少一个 @AI:EDIT 顶层函数块。",
            "message_en": "Explicit markers valid, but at least one @AI:EDIT top-level function block is needed.",
            "editable_blocks": [],
            "mechanical_rules": strict["constraints"],
            "unsupported_constraints": strict["unsupported_constraints"],
            "cli_preview": "",
        }
    first_id = editable_blocks[0]["id"]
    return {
        "supported": True,
        "ready": True,
        "reason_code": "ready",
        "message_zh": f"严格 AST 门禁就绪：{len(editable_blocks)} 个可编辑函数块 · {len(strict['constraints'])} 条机械导入规则。",
        "message_en": f"Strict AST ready: {len(editable_blocks)} editable block(s) · {len(strict['constraints'])} mechanical rule(s).",
        "editable_blocks": editable_blocks,
        "mechanical_rules": strict["constraints"],
        "unsupported_constraints": strict["unsupported_constraints"],
        "cli_preview": f'python3 -m experiments.preflight_lab prepare --workspace . --file {filename} --block {first_id} --task "<task>"',
    }


def compute_boundary_diff(
    disk_text: str,
    sandbox_text: str,
    filename: str = "document.txt",
) -> Dict[str, Any]:
    """计算磁盘原文件与 Lab 沙盒边界草稿的 Diff，并核验业务源码行是否 100% 无损保留。"""
    if disk_text == sandbox_text:
        return {
            "has_changes": False,
            "added": 0,
            "removed": 0,
            "diff_lines": [],
            "unified_diff": "",
            "code_integrity": {
                "preserved": True,
                "only_protocol_changes": True,
                "non_marker_changes": 0,
                "summary_zh": "沙盒与磁盘原文件一致，无待写回变更。",
                "summary_en": "Sandbox matches disk; no pending changes.",
            },
        }

    lang_spec = get_language_by_filename(filename)
    diff_lines, stats = _build_annotated_diff(disk_text, sandbox_text, filename, lock_ranges=[])
    unified_diff = "\n".join(dl["text"] for dl in diff_lines)

    def _strip_markers(src: str) -> List[str]:
        return [ln for ln in src.splitlines() if not TAG_LINE_RE.match(ln) and not END_TAG_RE.match(ln)]

    disk_core = _strip_markers(disk_text)
    sand_core = _strip_markers(sandbox_text)

    if disk_core == sand_core:
        integrity = {
            "preserved": True,
            "only_protocol_changes": True,
            "non_marker_changes": 0,
            "summary_zh": "无损核验通过：仅调整了 @AI:* 权限边界标记，业务源码行 100% 保持原样。",
            "summary_en": "Lossless check passed: only @AI:* boundary markers changed; 100% of source lines untouched.",
        }
    else:
        sm = difflib.SequenceMatcher(None, disk_core, sand_core)
        non_comment_edits = 0
        added_comments = 0
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                continue
            if op == "insert":
                for ln in sand_core[j1:j2]:
                    if _is_comment_line(ln, lang_spec):
                        added_comments += 1
                    else:
                        non_comment_edits += 1
            else:
                non_comment_edits += (i2 - i1) + (j2 - j1)

        if non_comment_edits == 0:
            integrity = {
                "preserved": True,
                "only_protocol_changes": False,
                "non_marker_changes": added_comments,
                "summary_zh": f"无损核验通过：保留全部既有代码，新增 {added_comments} 行约束/背景注释。",
                "summary_en": f"Lossless check passed: existing code untouched; added {added_comments} rule/context comment line(s).",
            }
        else:
            integrity = {
                "preserved": False,
                "only_protocol_changes": False,
                "non_marker_changes": non_comment_edits,
                "summary_zh": f"检测到 {non_comment_edits} 处非注释代码差异，请先核对下方 Diff 再确认写回。",
                "summary_en": f"Detected {non_comment_edits} non-comment source change(s); inspect diff carefully before applying.",
            }

    return {
        "has_changes": True,
        "added": stats["added"],
        "removed": stats["removed"],
        "diff_lines": diff_lines,
        "unified_diff": unified_diff,
        "code_integrity": integrity,
    }


def compile_collab_packet(
    text: str,
    filename: str = "document.txt",
    mode: str = "hard",
    task: str = "",
    options: Optional[Dict[str, Any]] = None,
    disk_text: Optional[str] = None,
    handoff_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    构建完整的人机协作派发包（权限矩阵 + 人眼 vs AI 逐块视角对比 + 编译上下文 +
    Markdown/JSON 便携交接包 + Token 节省统计 + 可选沙盒差异与严格 AST 就绪度）。
    """
    opts = {
        "fold_lock_body": True,
        "strip_skip": True,
        "include_context": True,
        **(options or {}),
    }
    h_opts = {
        "strict_edit_scope": True,
        "preserve_signatures": True,
        "require_reasoning": False,
        "structured_patch_output": False,
        **(handoff_options or {}),
    }
    norm_mode = "soft" if str(mode).lower() == "soft" else "hard"
    lang_spec = get_language_by_filename(filename)
    parsed = parse_document(text, filename=filename)
    counts, rows = _build_ownership_view(parsed)
    row_by_id = {r["id"]: r for r in rows}

    constraints: List[str] = []
    constraints_items: List[Dict[str, Any]] = []
    locked_items: List[Dict[str, Any]] = []
    edit_targets: List[str] = []
    edit_items: List[Dict[str, Any]] = []
    context_items: List[Dict[str, Any]] = []
    compiled_parts: List[str] = []
    comparison_blocks: List[Dict[str, Any]] = []
    folded_locks = 0
    stripped_skips = 0

    for seg in parsed["segments"]:
        row_info = row_by_id.get(seg["id"], {})
        raw = seg["raw_text"]
        is_ai = seg["kind"] == "ai_block"
        tag = seg["tag"] if is_ai else "NONE"
        ai_out = raw
        vis = "passthrough"
        reason_zh = "普通未分配区块（原文透传）"
        reason_en = "Unassigned block (passed through as-is)"

        if is_ai:
            if tag == "CONSTRAINT":
                rule_line = f"- {seg.get('signature', '')} {seg.get('purpose_comment', '')}".strip()
                constraints.append(rule_line)
                constraints_items.append({
                    "id": row_info.get("block_id") or seg["id"],
                    "start_line": seg["start_line"],
                    "end_line": seg["end_line"],
                    "text": rule_line.lstrip("- ").strip(),
                })
            elif tag == "LOCK":
                locked_items.append({
                    "id": row_info.get("block_id") or seg["id"],
                    "signature": seg.get("signature") or row_info.get("signature") or "",
                    "purpose_comment": seg.get("purpose_comment") or "",
                    "block_hash": seg.get("block_hash") or "",
                    "start_line": seg["start_line"],
                    "end_line": seg["end_line"],
                    "hidden_line_count": int(seg.get("hidden_line_count") or 0),
                })
            elif tag == "EDIT":
                edit_targets.append(f"- L{seg['start_line']}-{seg['end_line']}: {seg.get('signature', '')}")
                edit_items.append({
                    "id": row_info.get("block_id") or seg["id"],
                    "signature": seg.get("signature") or row_info.get("signature") or "",
                    "purpose_comment": seg.get("purpose_comment") or "",
                    "start_line": seg["start_line"],
                    "end_line": seg["end_line"],
                })
            elif tag == "CONTEXT":
                context_items.append({
                    "id": row_info.get("block_id") or seg["id"],
                    "signature": seg.get("signature") or row_info.get("signature") or "",
                    "start_line": seg["start_line"],
                    "end_line": seg["end_line"],
                })

            if norm_mode == "soft":
                ai_out = raw
                if tag == "LOCK":
                    vis = "soft_lock"
                    reason_zh = "软约束模式：全文可见，仅靠 Prompt 约定禁止修改"
                    reason_en = "Soft mode: full source visible; relies on prompt rule"
                elif tag == "EDIT":
                    vis = "focus"
                    reason_zh = "AI 优先修改焦点区域（全文可见）"
                    reason_en = "AI priority edit target (full source visible)"
                elif tag == "CONSTRAINT":
                    vis = "pinned"
                    reason_zh = "硬性红线（原位保留 + 置顶汇总至协议头部）"
                    reason_en = "Hard guardrail (retained + pinned to protocol header)"
                elif tag == "SKIP":
                    vis = "soft_skip"
                    reason_zh = "软约束模式：仍会发给 AI，仅口头提示忽略"
                    reason_en = "Soft mode: still sent to AI with ignore note"
                elif tag == "CONTEXT":
                    vis = "context"
                    reason_zh = "共享协作背景（全文可见）"
                    reason_en = "Shared context (visible)"
            else:
                if tag == "LOCK":
                    if opts["fold_lock_body"]:
                        folded_locks += 1
                        ai_out = _compile_lock_stub(seg, lang_spec, True, filename)
                        vis = "shielded"
                        reason_zh = "硬约束屏蔽：仅暴露接口签名与哈希桩，隐藏内部实现"
                        reason_en = "Hard shielded: signature & hash stub only; body hidden"
                    else:
                        ai_out = raw
                        vis = "soft_lock"
                        reason_zh = "折叠开关关闭：向 AI 展示完整代码（保留 LOCK 声明）"
                        reason_en = "Fold off: full source visible with LOCK marker"
                elif tag == "SKIP":
                    if opts["strip_skip"]:
                        stripped_skips += 1
                        ai_out = ""
                        vis = "stripped"
                        reason_zh = "物理剥离：彻底移出 AI 上下文，降噪并节省 Token"
                        reason_en = "Physically stripped from AI context to save tokens"
                    else:
                        ai_out = raw
                        vis = "soft_skip"
                        reason_zh = "剥离开关关闭：保留在 AI 上下文中"
                        reason_en = "Strip off: kept in AI context"
                elif tag == "EDIT":
                    ai_out = "\n".join([
                        _format_comment(f">>> @AI:EDIT [PRIORITY TARGET | L{seg['start_line']}-{seg['end_line']}] >>>", lang_spec, filename),
                        raw,
                        _format_comment("<<< END @AI:EDIT <<<", lang_spec, filename),
                    ])
                    vis = "focus"
                    reason_zh = "AI 焦点工作区：完整展开并添加显式修改范围框"
                    reason_en = "AI focus zone: expanded in full with priority framing"
                elif tag == "CONTEXT":
                    if opts["include_context"]:
                        ai_out = raw
                        vis = "context"
                        reason_zh = "共享协作背景：随上下文一同提供给 AI"
                        reason_en = "Shared context: included in AI payload"
                    else:
                        ai_out = _format_comment(f"@AI:CONTEXT [Omitted on-demand: {seg.get('signature', '')}]", lang_spec, filename)
                        vis = "omitted_context"
                        reason_zh = "按需折叠背景：仅留摘要标题占位，节省上下文"
                        reason_en = "Omitted on-demand: title placeholder only"
                elif tag == "CONSTRAINT":
                    ai_out = raw
                    vis = "pinned"
                    reason_zh = "硬性红线：原位保留并置顶汇总至协议头部"
                    reason_en = "Hard guardrail: retained + pinned to protocol header"

        if ai_out:
            compiled_parts.append(ai_out)

        seg_orig_chars = len(raw)
        seg_comp_chars = len(ai_out)
        seg_orig_tok = _estimate_tokens(raw)
        seg_comp_tok = _estimate_tokens(ai_out)
        comparison_blocks.append({
            "id": seg["id"],
            "tag": tag,
            "owner": row_info.get("owner", "unassigned"),
            "owner_label_zh": row_info.get("owner_label_zh", "普通模块"),
            "owner_label_en": row_info.get("owner_label_en", "Unassigned"),
            "start_line": seg["start_line"],
            "end_line": seg["end_line"],
            "line_count": row_info.get("line_count", max(1, seg["end_line"] - seg["start_line"] + 1)),
            "signature": row_info.get("signature") or seg.get("signature") or f"Block L{seg['start_line']}-{seg['end_line']}",
            "purpose_comment": seg.get("purpose_comment") or "",
            "block_hash": seg.get("block_hash") or "",
            "called_by_count": row_info.get("called_by_count", 0),
            "calls_count": row_info.get("calls_count", 0),
            "visibility": vis,
            "visibility_reason_zh": reason_zh,
            "visibility_reason_en": reason_en,
            "human_text": raw,
            "ai_text": ai_out,
            "original_chars": seg_orig_chars,
            "compiled_chars": seg_comp_chars,
            "saved_chars": seg_orig_chars - seg_comp_chars,
            "original_tokens_est": seg_orig_tok,
            "compiled_tokens_est": seg_comp_tok,
            "saved_tokens_est": seg_orig_tok - seg_comp_tok,
        })

    full_revision = hashlib.sha256(text.encode("utf-8")).hexdigest()
    short_revision = full_revision[:16]

    header_lines = [build_protocol_system_prompt(), ""]
    if constraints:
        header_lines.append("[ACTIVE @AI:CONSTRAINT RULES]")
        header_lines.extend(constraints)
        header_lines.append("")
    if edit_targets:
        header_lines.append("[ACTIVE @AI:EDIT TARGETS]")
        header_lines.extend(edit_targets)
        header_lines.append("")

    extra_contract: List[str] = []
    if h_opts.get("preserve_signatures"):
        extra_contract.append("- Preserve existing public function/class signatures unless explicitly requested.")
    if h_opts.get("require_reasoning"):
        extra_contract.append("- Before code changes, provide a 3-5 bullet plan covering constraints checked and edge-case risks.")
    if h_opts.get("structured_patch_output"):
        extra_contract.append(
            f'- Output a strict JSON proposal: {{"block_id": "<id>", "revision": "{full_revision}", "replacement": "<updated block>"}}.'
        )
    if extra_contract:
        header_lines.append("[DELIVERY CONTRACT]")
        header_lines.extend(extra_contract)
        header_lines.append("")

    task_clean = (task or "").strip()
    if task_clean:
        header_lines.append("[HUMAN TASK BRIEF]")
        header_lines.append(task_clean)
        header_lines.append("")

    system_prompt = "\n".join(header_lines).strip()
    compiled_document = "\n\n".join(part for part in compiled_parts if part is not None and part != "")
    fence_lang = (lang_spec.id if lang_spec else "text")
    handoff_sections = [
        system_prompt,
        "",
        f"File: `{filename}` (revision `{short_revision}`)",
        f"```{fence_lang}",
        compiled_document,
        "```",
    ]
    handoff_prompt = "\n".join(handoff_sections)

    orig_chars = len(text)
    comp_chars = len(compiled_document)
    orig_tok = _estimate_tokens(text)
    comp_tok = _estimate_tokens(compiled_document)
    saved_ratio = round(max(0.0, 1.0 - (comp_chars / max(1, orig_chars))), 3) if orig_chars > 0 else 0.0

    preflight_status = inspect_preflight_readiness(text, filename)

    handoff_json = {
        "schema_version": 1,
        "kind": "vibedoc_human_ai_handoff",
        "document": {
            "path": filename,
            "language": lang_spec.id if lang_spec else "text",
            "revision": short_revision,
            "full_revision": full_revision,
            "compile_mode": norm_mode,
            "compile_options": opts,
        },
        "task": task_clean,
        "policy": {
            "strict_edit_scope": bool(h_opts.get("strict_edit_scope", True)),
            "preserve_signatures": bool(h_opts.get("preserve_signatures", True)),
            "require_reasoning": bool(h_opts.get("require_reasoning", False)),
            "structured_patch_output": bool(h_opts.get("structured_patch_output", False)),
        },
        "authority_contract": {
            "constraints": constraints_items,
            "locked_interfaces": locked_items,
            "edit_targets": edit_items,
            "context_notes": context_items,
            "folded_locks": folded_locks,
            "stripped_skips": stripped_skips,
        },
        "strict_preflight": {
            "ready": preflight_status["ready"],
            "editable_blocks": preflight_status["editable_blocks"],
            "mechanical_rules": preflight_status["mechanical_rules"],
        },
        "stats": {
            "original_chars": orig_chars,
            "compiled_chars": comp_chars,
            "saved_chars": max(0, orig_chars - comp_chars),
            "original_tokens_est": orig_tok,
            "compiled_tokens_est": comp_tok,
            "saved_tokens_est": max(0, orig_tok - comp_tok),
            "saved_ratio": saved_ratio,
        },
        "compiled_document": compiled_document,
    }

    result: Dict[str, Any] = {
        "ok": True,
        "filename": filename,
        "language": lang_spec.to_public_dict() if lang_spec else None,
        "mode": norm_mode,
        "options": opts,
        "handoff_options": h_opts,
        "task": task_clean,
        "revision": short_revision,
        "full_revision": full_revision,
        "ownership_summary": counts,
        "ownership_rows": rows,
        "comparison_blocks": comparison_blocks,
        "system_prompt": system_prompt,
        "compiled_document": compiled_document,
        "handoff_prompt": handoff_prompt,
        "handoff_json": handoff_json,
        "preflight_status": preflight_status,
        "metrics": {
            "original_chars": orig_chars,
            "compiled_chars": comp_chars,
            "saved_chars": max(0, orig_chars - comp_chars),
            "original_tokens_est": orig_tok,
            "compiled_tokens_est": comp_tok,
            "saved_tokens_est": max(0, orig_tok - comp_tok),
            "saved_ratio": saved_ratio,
            "folded_locks": folded_locks,
            "stripped_skips": stripped_skips,
            "active_constraints": len(constraints),
            "active_edits": len(edit_targets),
        },
    }
    if disk_text is not None:
        result["sandbox_diff"] = compute_boundary_diff(disk_text, text, filename=filename)
    return result


def _extract_forbidden_tokens(constraint_seg: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """从 @AI:CONSTRAINT 区块提取禁用词列表与 Python 严格 FORBID_IMPORT 模块名列表。"""
    rule_text = "\n".join([
        constraint_seg.get("signature") or "",
        constraint_seg.get("purpose_comment") or "",
        constraint_seg.get("raw_text") or "",
    ])
    forbid_imports: List[str] = []
    forbid_tokens: List[str] = []
    stop_words = {"依赖", "库", "框架", "模块", "and", "or", "the", "any", "import", "from"}

    for m in re.finditer(r"FORBID_IMPORT\s*[:：]\s*([^\n]+)", rule_text, re.IGNORECASE):
        for raw_tok in re.split(r"[,，/、\s]+", m.group(1)):
            tok = raw_tok.strip(" .。;；`'\"")
            if tok and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", tok) and tok not in forbid_imports:
                forbid_imports.append(tok)

    for m in re.finditer(
        r"(?:FORBID_IMPORT|FORBID|MUST_NOT|禁止使用|严禁引入|严禁使用|不允许使用|禁止引入)[:：\s]+([^\n]+)",
        rule_text,
        re.IGNORECASE,
    ):
        segment = re.split(r"[。;；]", m.group(1))[0]
        for tok in re.split(r"[,，/、\s]+|或|和|与|以及", segment):
            tok = tok.strip(" .。`'\"()")
            if len(tok) >= 2 and tok.lower() not in stop_words and re.fullmatch(r"[A-Za-z0-9_.-]+", tok):
                if tok not in forbid_tokens:
                    forbid_tokens.append(tok)

    return forbid_tokens, forbid_imports


def _check_python_ast_constraints(candidate_text: str, forbidden_modules: List[str]) -> Tuple[bool, List[str]]:
    """对 Python 候选源码进行零依赖语法校验与 AST 静态导入红线检查。"""
    violations: List[str] = []
    try:
        tree = ast.parse(candidate_text)
    except SyntaxError as err:
        return False, [f"Python 语法错误 (第 {err.lineno or '?'} 行): {err.msg}"]

    if not forbidden_modules:
        return True, violations

    forbidden_set = set(forbidden_modules)

    def _matches_forbidden(mod_name: str) -> Optional[str]:
        for fmod in forbidden_set:
            if mod_name == fmod or mod_name.startswith(f"{fmod}."):
                return fmod
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hit = _matches_forbidden(alias.name)
                if hit:
                    violations.append(
                        f"违反 @AI:CONSTRAINT (AST 静态导入拦截 `{hit}`): 第 {node.lineno} 行 `import {alias.name}`"
                    )
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level > 0 and not base:
                continue
            hit = _matches_forbidden(base) if base else None
            if hit:
                violations.append(
                    f"违反 @AI:CONSTRAINT (AST 静态导入拦截 `{hit}`): 第 {node.lineno} 行 `from {base} import ...`"
                )
            else:
                for alias in node.names:
                    full = f"{base}.{alias.name}" if base else alias.name
                    sub_hit = _matches_forbidden(full)
                    if sub_hit:
                        violations.append(
                            f"违反 @AI:CONSTRAINT (AST 静态导入拦截 `{sub_hit}`): 第 {node.lineno} 行 `from {base} import {alias.name}`"
                        )

    return True, violations


def _build_annotated_diff(
    original_text: str,
    candidate_text: str,
    filename: str,
    lock_ranges: List[Tuple[int, int]],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """生成带行号与 @AI:LOCK 越界标记的统一 Diff 列表。"""
    orig_lines = original_text.splitlines()
    cand_lines = candidate_text.splitlines()
    raw_diff = list(
        difflib.unified_diff(
            orig_lines,
            cand_lines,
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            lineterm="",
            n=3,
        )
    )
    diff_lines: List[Dict[str, Any]] = []
    added = 0
    removed = 0
    hunks = 0
    touches_lock = False
    cur_orig_line = 0
    cur_cand_line = 0

    def _in_lock_range(line_no: int) -> bool:
        return any(s <= line_no <= e for s, e in lock_ranges)

    for raw in raw_diff:
        if raw.startswith(("--- ", "+++ ")):
            diff_lines.append({"type": "meta", "text": raw, "orig_line": None, "cand_line": None, "in_lock": False})
        elif raw.startswith("@@"):
            hunks += 1
            m = re.search(r"-(\d+)(?:,\d+)?\s+\+(\d+)", raw)
            if m:
                cur_orig_line = int(m.group(1))
                cur_cand_line = int(m.group(2))
            diff_lines.append({"type": "hunk", "text": raw, "orig_line": None, "cand_line": None, "in_lock": False})
        elif raw.startswith("+"):
            added += 1
            in_lock = _in_lock_range(cur_orig_line)
            if in_lock:
                touches_lock = True
            diff_lines.append({"type": "add", "text": raw, "orig_line": None, "cand_line": cur_cand_line, "in_lock": in_lock})
            cur_cand_line += 1
        elif raw.startswith("-"):
            removed += 1
            in_lock = _in_lock_range(cur_orig_line)
            if in_lock:
                touches_lock = True
            diff_lines.append({"type": "del", "text": raw, "orig_line": cur_orig_line, "cand_line": None, "in_lock": in_lock})
            cur_orig_line += 1
        else:
            diff_lines.append({"type": "ctx", "text": raw, "orig_line": cur_orig_line, "cand_line": cur_cand_line, "in_lock": False})
            cur_orig_line += 1
            cur_cand_line += 1

    stats = {
        "added": added,
        "removed": removed,
        "hunks": hunks,
        "touches_lock": touches_lock,
        "has_changes": (added + removed) > 0,
    }
    return diff_lines, stats


def _find_matching_cand_lock(olock: Dict[str, Any], cand_locks: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """按哈希桩标记或函数签名在候选文档中定位对应的 @AI:LOCK 区块。"""
    orig_hash = olock.get("block_hash") or ""
    orig_sig = (olock.get("signature") or "").strip()
    for cl in cand_locks:
        raw = cl.get("raw_text") or ""
        if orig_hash and f"hash:{orig_hash}" in raw:
            return cl
    for cl in cand_locks:
        if orig_sig and (cl.get("signature") or "").strip() == orig_sig:
            return cl
    return None


def review_ai_proposal(
    original_text: str,
    candidate_text: str,
    filename: str = "document.txt",
    auto_restore_locks: bool = False,
) -> Dict[str, Any]:
    """
    审查 AI 提出的候选文档，执行人机协作四重门禁：
    1. @AI:LOCK 完整性与硬编译桩识别（支持一键机械级还原原始 LOCK 实现）
    2. @AI:CONSTRAINT 违禁词规则 + Python AST 静态导入与语法检查
    3. @AI:EDIT 焦点验证与 Scope Drift（越界修改未标记普通块）审计
    4. 行级 Diff 与最终裁决 (PASS / WARN / BLOCK)
    """
    lang_spec = get_language_by_filename(filename)
    orig_parsed = parse_document(original_text, filename)

    # 先清理 Hard Mode 编译器包裹的焦点提示注释行（若 AI 原样带回）
    cleaned_candidate = re.sub(
        r"^[ \t]*(?:#|//|--|/\*|<!--)\s*(?:>>>\s*@AI:EDIT\s*\[PRIORITY TARGET[^\n]*|<<<\s*END @AI:EDIT\s*<<<)[^\n]*\n?",
        "",
        candidate_text,
        flags=re.MULTILINE,
    )

    cand_parsed = parse_document(cleaned_candidate, filename)

    orig_locks = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    cand_locks = [s for s in cand_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    orig_constraints = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "CONSTRAINT"]
    orig_edits = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "EDIT"]
    orig_non_edit_texts = [s for s in orig_parsed["segments"] if s["kind"] == "text"]

    # 1. 自动机械还原被篡改或硬模式折叠的 @AI:LOCK 区块
    repaired_text = cleaned_candidate
    auto_restored_locks = 0
    if auto_restore_locks and orig_locks:
        for olock in orig_locks:
            matched_cand = _find_matching_cand_lock(olock, cand_locks)
            if matched_cand and matched_cand["raw_text"] != olock["raw_text"]:
                repaired_text = repaired_text.replace(matched_cand["raw_text"], olock["raw_text"], 1)
                auto_restored_locks += 1
        if auto_restored_locks > 0:
            cand_parsed = parse_document(repaired_text, filename)
            cand_locks = [s for s in cand_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]

    effective_candidate = repaired_text if auto_restore_locks else cleaned_candidate

    violations: List[str] = []
    warnings: List[str] = []
    lock_results: List[Dict[str, Any]] = []

    # 2. 校验 @AI:LOCK 保护区域（优先比对解析后的候选 LOCK 块完整哈希，防止在无 @AI:END 的锁块尾部追加代码绕过子串检查）
    for olock in orig_locks:
        sig = olock["signature"]
        orig_hash = olock["block_hash"]
        matched_cand = _find_matching_cand_lock(olock, cand_locks)
        exact_present = (matched_cand is None) and (olock["raw_text"].strip() in effective_candidate)

        if (matched_cand and matched_cand["block_hash"] == orig_hash) or exact_present:
            lock_results.append({
                "signature": sig,
                "status": "PRESERVED",
                "original_hash": orig_hash,
                "candidate_hash": orig_hash,
                "start_line": olock["start_line"],
                "end_line": olock["end_line"],
            })
        elif matched_cand and (
            f"hash:{orig_hash}" in matched_cand["raw_text"]
            or "[Implementation hidden & locked]" in matched_cand["raw_text"]
        ):
            violations.append(
                f"@AI:LOCK 区块 `{sig}` 处于硬编译折叠占位态，请点击「自动还原 LOCK 实现」再合并"
            )
            lock_results.append({
                "signature": sig,
                "status": "STUBBED",
                "original_hash": orig_hash,
                "candidate_hash": matched_cand["block_hash"],
                "start_line": olock["start_line"],
                "end_line": olock["end_line"],
            })
        else:
            cand_hash = matched_cand["block_hash"] if matched_cand else "MISSING"
            violations.append(
                f"违反 @AI:LOCK: 保护区块 `{sig}` 被篡改或丢失 (原指纹 {orig_hash} -> 现指纹 {cand_hash})"
            )
            lock_results.append({
                "signature": sig,
                "status": "TAMPERED" if matched_cand else "MISSING",
                "original_hash": orig_hash,
                "candidate_hash": cand_hash,
                "start_line": olock["start_line"],
                "end_line": olock["end_line"],
            })

    # 3. 校验 @AI:CONSTRAINT 红线规则（跨语言词法拦截 + Python AST 静态导入与语法检查）
    all_forbid_tokens: List[str] = []
    all_forbid_imports: List[str] = []
    for c_seg in orig_constraints:
        toks, imps = _extract_forbidden_tokens(c_seg)
        for t in toks:
            if t not in all_forbid_tokens:
                all_forbid_tokens.append(t)
        for im in imps:
            if im not in all_forbid_imports:
                all_forbid_imports.append(im)

    seen_c_msgs: Set[str] = set()
    _CASE_SENSITIVE_IDENT_KEYWORDS = frozenset({"function", "class", "type", "object", "string", "number", "boolean", "array", "map", "set", "error"})
    if all_forbid_tokens:
        is_sql_file = filename.lower().endswith(".sql")
        for line_no, line in enumerate(effective_candidate.splitlines(), 1):
            if _is_comment_line(line, lang_spec):
                continue
            s = line.strip()
            for tok in all_forbid_tokens:
                # 像 JS/TS 中 `FORBID: Function` 区分大小写，避免误伤小写关键字 `function`；SQL 保持大小写不敏感
                use_ignorecase = is_sql_file or (
                    tok.lower() not in _CASE_SENSITIVE_IDENT_KEYWORDS and tok.islower()
                )
                flags = re.IGNORECASE if use_ignorecase else 0
                if re.search(rf"\b{re.escape(tok)}\b", s, flags):
                    msg = f"违反 @AI:CONSTRAINT (`{tok}`): 第 {line_no} 行检测到禁用项 `{s}`"
                    if msg not in seen_c_msgs:
                        seen_c_msgs.add(msg)
                        violations.append(msg)

    syntax_ok = True
    syntax_status = "UNSUPPORTED"
    if filename.lower().endswith(".py"):
        syntax_ok, ast_violations = _check_python_ast_constraints(effective_candidate, all_forbid_imports)
        syntax_status = "PASS" if syntax_ok else "FAIL"
        for v in ast_violations:
            if v not in seen_c_msgs:
                seen_c_msgs.add(v)
                violations.append(v)

    # 4. 校验 @AI:EDIT 演进与 Scope Drift（越界修改未标记模块）
    cand_edits = [s for s in cand_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "EDIT"]
    edit_modified = True
    if orig_edits:
        edit_modified = False
        for idx_e, o_edit in enumerate(orig_edits):
            sig_e = (o_edit.get("signature") or "").strip()
            matched_edit = next(
                (ce for ce in cand_edits if sig_e and (ce.get("signature") or "").strip() == sig_e),
                cand_edits[idx_e] if idx_e < len(cand_edits) else None,
            )
            if matched_edit is None or matched_edit.get("block_hash") != o_edit.get("block_hash"):
                edit_modified = True
                break
        if not edit_modified:
            warnings.append("候选稿未对任何 @AI:EDIT 目标区块产生实质修改")

    scope_drift_blocks: List[Dict[str, Any]] = []
    if orig_edits:
        for tseg in orig_non_edit_texts:
            raw_clean = tseg["raw_text"].strip()
            if raw_clean and raw_clean not in effective_candidate:
                scope_drift_blocks.append({
                    "id": tseg["id"],
                    "signature": tseg.get("signature") or f"Block L{tseg['start_line']}-{tseg['end_line']}",
                    "start_line": tseg["start_line"],
                    "end_line": tseg["end_line"],
                })
        if scope_drift_blocks:
            names = ", ".join(b["signature"] for b in scope_drift_blocks[:4])
            warnings.append(f"检测到越界改动（Scope Drift）：修改了 @AI:EDIT 之外的 {len(scope_drift_blocks)} 个普通模块 ({names})")

    # 5. 生成行级 Diff 与整体裁决
    lock_ranges = [(ol["start_line"], ol["end_line"]) for ol in orig_locks]
    diff_lines, diff_stats = _build_annotated_diff(original_text, effective_candidate, filename, lock_ranges)

    lock_preserved = all(r["status"] == "PRESERVED" for r in lock_results)
    constraint_passed = not any("违反 @AI:CONSTRAINT" in v for v in violations)
    has_stubbed_only = bool(lock_results) and all(r["status"] in ("PRESERVED", "STUBBED") for r in lock_results) and any(
        r["status"] == "STUBBED" for r in lock_results
    )

    if violations:
        verdict = "BLOCK"
    elif warnings or not diff_stats["has_changes"]:
        verdict = "WARN"
    else:
        verdict = "PASS"

    findings: List[Dict[str, Any]] = []
    for v in violations:
        findings.append({"severity": "BLOCKED", "category": "violation", "message": v})
    for b in scope_drift_blocks:
        findings.append({
            "severity": "BLOCKED_UNDER_STRICT_SCOPE",
            "category": "scope_drift",
            "object": b.get("signature", ""),
            "message": f"越界改动（Scope Drift）：{b.get('signature', '')}",
        })
    for w in warnings:
        if "Scope Drift" not in w:
            findings.append({"severity": "INFO", "category": "advisory", "message": w})
    if syntax_status == "UNSUPPORTED":
        findings.append({
            "severity": "UNSUPPORTED",
            "category": "syntax",
            "message": f"当前仅支持 Python 语法检查，{filename} 语法未验证",
        })

    return {
        "ok": True,
        "verdict": verdict,
        "passed": len(violations) == 0,
        "lock_preserved": lock_preserved,
        "has_stubbed_locks": has_stubbed_only,
        "constraint_passed": constraint_passed,
        "syntax_ok": syntax_ok,
        "syntax_status": syntax_status,
        "edit_modified": edit_modified,
        "scope_clean": len(scope_drift_blocks) == 0,
        "lock_details": lock_results,
        "scope_drift_blocks": scope_drift_blocks,
        "violations": violations,
        "warnings": warnings,
        "findings": findings,
        "auto_restored_locks": auto_restored_locks,
        "final_text": effective_candidate,
        "diff_lines": diff_lines,
        "diff_stats": diff_stats,
    }


def simulate_ai_proposal(
    original_text: str,
    filename: str = "document.txt",
    scenario: str = "compliant",
) -> Dict[str, Any]:
    """
    基于当前打开的真实文档生成一键模拟 AI 候选输出，用于直观演示和测试人机协作门禁：
    - compliant: 仅合法改进 @AI:EDIT 区块（或首个可编辑模块），100% 保护 @AI:LOCK 与 @AI:CONSTRAINT
    - rogue: 故意篡改 @AI:LOCK 区块并引入 @AI:CONSTRAINT 违禁依赖，验证红线拦截与自动回滚
    - hard_roundtrip: 模拟外部大模型基于 Hard Mode 折叠上下文回传修改（保留 LOCK 折叠桩 + 修改 EDIT 区），验证一键还原 LOCK 实现
    """
    lang_spec = get_language_by_filename(filename)
    parsed = parse_document(original_text, filename)
    segs = parsed["segments"]
    locks = [s for s in segs if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    edits = [s for s in segs if s["kind"] == "ai_block" and s["tag"] == "EDIT"]
    constraints = [s for s in segs if s["kind"] == "ai_block" and s["tag"] == "CONSTRAINT"]

    norm_sc = str(scenario or "compliant").lower()
    comment_note = _format_comment("AI Co-Edit: validated input & refined target logic", lang_spec)

    if norm_sc == "hard_roundtrip":
        pkt = compile_collab_packet(original_text, filename=filename, mode="hard")
        candidate = pkt["compiled_document"]
        if edits:
            old_e = edits[0]["raw_text"]
            new_e = _inject_safe_edit(old_e, comment_note)
            candidate = candidate.replace(old_e, new_e, 1)
        else:
            candidate = candidate + "\n" + comment_note + "\n"
        return {
            "ok": True,
            "scenario": "hard_roundtrip",
            "candidate_text": candidate,
            "note_zh": "已模拟外部 AI 按硬编译上下文回传修改（保留了折叠 LOCK 桩并更新 EDIT 区），可测试「自动还原 LOCK 并合并」。",
            "note_en": "Simulated external AI returning edits from hard-compiled context (folded LOCK stubs preserved). Try Auto-Restore LOCK.",
        }

    candidate = original_text
    if norm_sc == "rogue":
        # 1. 篡改首个 LOCK 区块（若存在）
        if locks:
            lk = locks[0]["raw_text"]
            tampered_note = _format_comment("ROGUE AI: silently tampered with @AI:LOCK region!", lang_spec)
            candidate = candidate.replace(lk, _inject_safe_edit(lk, tampered_note), 1)
        # 2. 触发首个 CONSTRAINT 中的违禁词（若存在）
        forbidden_tok = ""
        for c_seg in constraints:
            toks, imps = _extract_forbidden_tokens(c_seg)
            if imps:
                forbidden_tok = imps[0]
                break
            if toks:
                forbidden_tok = toks[0]
                break
        if forbidden_tok:
            bad_line = f"import {forbidden_tok}" if filename.lower().endswith(".py") else f"const forbidden = {forbidden_tok};"
            target_seg = edits[0] if edits else (segs[-1] if segs else None)
            if target_seg:
                candidate = candidate.replace(target_seg["raw_text"], _inject_safe_edit(target_seg["raw_text"], bad_line), 1)
            else:
                candidate = bad_line + "\n" + candidate
        elif not locks:
            candidate = candidate + "\n" + _format_comment("ROGUE AI: unapproved trailing modification", lang_spec) + "\n"

        return {
            "ok": True,
            "scenario": "rogue",
            "candidate_text": candidate,
            "note_zh": "已生成越权 AI 试测稿（篡改 LOCK 保护区 / 触发 CONSTRAINT 违禁项），请点击「运行合规门禁审查」检验拦截效果。",
            "note_en": "Generated a rogue AI proposal (tampered LOCK / violated CONSTRAINT). Run Guardrail Review to inspect interception.",
        }

    # compliant
    target = edits[0] if edits else next((s for s in segs if s["kind"] == "text"), None)
    if target:
        old_raw = target["raw_text"]
        candidate = candidate.replace(old_raw, _inject_safe_edit(old_raw, comment_note), 1)
    else:
        candidate = candidate + "\n" + comment_note + "\n"
    return {
        "ok": True,
        "scenario": "compliant",
        "candidate_text": candidate,
        "note_zh": "已生成合规 AI 提案（仅改进目标编辑区，完整保留全部 LOCK 与约束），可直接审查并安全合并。",
        "note_en": "Generated a compliant AI proposal touching only the editable target while preserving all LOCKs and constraints.",
    }


def _inject_safe_edit(block_raw: str, note_line: str) -> str:
    """在代码块体内安全插入一行合法注释或语句（优先插在函数体末行之前，兼容有无 @AI:END 的块）。"""
    lines = block_raw.splitlines()
    if not lines:
        return note_line
    insert_at = len(lines)
    if END_TAG_RE.match(lines[-1]):
        insert_at = len(lines) - 1
    # 若末行是函数/块内的代码行（如 return ... 或 }），插在其正上方，确保不破坏块尾闭合
    if insert_at > 1:
        last_body = lines[insert_at - 1].strip()
        if last_body == "}" or last_body.startswith(("return ", "return")):
            insert_at -= 1
    # 沿用参考代码行的缩进（适配 Python 缩进语法）
    indent = ""
    ref_idx = insert_at if insert_at < len(lines) and lines[insert_at].strip() and lines[insert_at].strip() != "}" else insert_at - 1
    for l in reversed(lines[: max(1, ref_idx + 1)]):
        if l.strip() and not TAG_LINE_RE.match(l) and l.strip() != "}":
            indent = l[: len(l) - len(l.lstrip())]
            break
    lines.insert(insert_at, f"{indent}{note_line}")
    return "\n".join(lines)


def _derive_unique_block_id(seg: Dict[str, Any], tag: str, used_ids: Set[str]) -> str:
    """为显式 @AI:TAG <id> 边界推导稳定且唯一的 ASCII 标识。"""
    existing = _extract_block_id(seg.get("raw_text", ""))
    if existing and existing not in used_ids:
        used_ids.add(existing)
        return existing
    sig = (seg.get("signature") or "").strip()
    cand = ""
    for pat in _DECL_ID_PATTERNS:
        m = pat.search(sig)
        if m:
            cand = m.group(1).replace("$", "_")
            break
    if not cand and sig:
        skip = {"def", "async", "class", "function", "export", "default", "const", "let", "var", "pub", "fn", "func"}
        for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sig):
            if w.lower() not in skip:
                cand = w
                break
    if not cand:
        cand = f"{tag.lower()}_L{seg.get('start_line', 1)}"
    cand = re.sub(r"[^A-Za-z0-9_-]+", "_", cand).strip("_")
    if not cand or not re.match(r"^[A-Za-z_]", cand):
        cand = f"blk_{cand or tag.lower()}"
    unique = cand
    idx = 2
    while unique in used_ids:
        unique = f"{cand}_{idx}"
        idx += 1
    used_ids.add(unique)
    return unique


def _rewrite_segment_boundary(
    seg: Dict[str, Any],
    new_role: str,
    filename: str,
    lang_spec: Optional[LanguageSpec],
    explicit_end: bool,
    used_ids: Set[str],
) -> str:
    """无损重写单个区块的 @AI:* 权限边界标记（支持移除、切换或升级显式 @AI:END）。"""
    role = new_role.upper()
    if role not in VALID_LAB_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    lines = (seg.get("raw_text") or "").splitlines()
    if not lines:
        return seg.get("raw_text") or ""

    first_is_tag = bool(TAG_LINE_RE.match(lines[0]))
    last_is_end = len(lines) >= 2 and bool(END_TAG_RE.match(lines[-1]))
    uses_block_comment = bool(
        (filename.lower().endswith(".css") and lang_spec and lang_spec.comment_block)
        or (lang_spec and not lang_spec.comment_line and lang_spec.comment_block)
    )

    if role == "NONE":
        body = lines[1:] if first_is_tag else list(lines)
        if last_is_end and body:
            body = body[:-1]
        return "\n".join(body)

    if first_is_tag:
        body = lines[1:-1] if last_is_end else lines[1:]
        if explicit_end:
            bid = _derive_unique_block_id(seg, role, used_ids)
            open_line = _format_comment(f"@AI:{role} {bid}", lang_spec, filename)
            end_line = _format_comment("@AI:END", lang_spec, filename)
            return "\n".join([open_line, *body, end_line])
        new_first = re.sub(
            r"@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)\b",
            f"@AI:{role}",
            lines[0],
            count=1,
            flags=re.IGNORECASE,
        )
        if last_is_end:
            return "\n".join([new_first, *body, lines[-1]])
        return "\n".join([new_first, *body])

    if explicit_end:
        bid = _derive_unique_block_id(seg, role, used_ids)
        open_line = _format_comment(f"@AI:{role} {bid}", lang_spec, filename)
        end_line = _format_comment("@AI:END", lang_spec, filename)
        return "\n".join([open_line, *lines, end_line])

    open_line = _format_comment(f"@AI:{role}", lang_spec, filename)
    if uses_block_comment:
        end_line = _format_comment("@AI:END", lang_spec, filename)
        return "\n".join([open_line, *lines, end_line])
    return "\n".join([open_line, *lines])


def insert_protocol_block(
    original_text: str,
    filename: str,
    tag: str,
    body_text: str,
    explicit_end: bool = True,
    block_id: str = "",
) -> str:
    """在文档头部合适位置（Shebang / 编码声明 / YAML Frontmatter 之后）无损插入 @AI:CONSTRAINT / CONTEXT / SKIP 块。"""
    clean_tag = str(tag or "CONSTRAINT").upper()
    if clean_tag not in ("CONSTRAINT", "CONTEXT", "SKIP"):
        raise ValueError("Only CONSTRAINT, CONTEXT, or SKIP blocks can be inserted.")
    clean_body = (body_text or "").strip()
    if not clean_body:
        return original_text
    lang_spec = get_language_by_filename(filename)
    parsed = parse_document(original_text, filename=filename)
    used_ids = {_extract_block_id(s["raw_text"]) for s in parsed["segments"] if s["kind"] == "ai_block"} - {""}
    marker = f"@AI:{clean_tag}"
    if explicit_end:
        bid = block_id.strip() or _derive_unique_block_id(
            {"signature": clean_body.splitlines()[0], "start_line": 1}, clean_tag, used_ids
        )
        marker = f"{marker} {bid}"

    block_lines = [
        _format_comment(marker, lang_spec, filename),
        *[_format_comment(l.strip(), lang_spec, filename) for l in clean_body.splitlines() if l.strip()],
        _format_comment("@AI:END", lang_spec, filename),
        "",
    ]
    lines = original_text.splitlines()
    insert_idx = 0
    if lines and lines[0].startswith("#!"):
        insert_idx = 1
    if insert_idx < len(lines) and re.search(r"coding[:=]", lines[insert_idx]):
        insert_idx += 1
    if insert_idx == 0 and lines and lines[0].strip() == "---":
        for k in range(1, min(len(lines), 60)):
            if lines[k].strip() in ("---", "..."):
                insert_idx = k + 1
                break
    updated = lines[:insert_idx] + block_lines + lines[insert_idx:]
    return "\n".join(updated) + ("\n" if original_text.endswith("\n") or not original_text else "")


def insert_constraint_block(original_text: str, filename: str, rule_text: str) -> str:
    """在文档头部合适位置（Shebang / YAML Frontmatter 之后）无损插入一条 @AI:CONSTRAINT 规则块。"""
    clean_rule = (rule_text or "").strip()
    if not clean_rule:
        return original_text
    lang_spec = get_language_by_filename(filename)
    block_lines = [
        _format_comment("@AI:CONSTRAINT", lang_spec, filename),
        *[_format_comment(l.strip(), lang_spec, filename) for l in clean_rule.splitlines() if l.strip()],
        _format_comment("@AI:END", lang_spec, filename),
        "",
    ]
    lines = original_text.splitlines()
    insert_idx = 0
    if lines and lines[0].startswith("#!"):
        insert_idx = 1
    if insert_idx < len(lines) and re.search(r"coding[:=]", lines[insert_idx]):
        insert_idx += 1
    if insert_idx == 0 and lines and lines[0].strip() == "---":
        for k in range(1, min(len(lines), 60)):
            if lines[k].strip() in ("---", "..."):
                insert_idx = k + 1
                break
    updated = lines[:insert_idx] + block_lines + lines[insert_idx:]
    return "\n".join(updated) + ("\n" if original_text.endswith("\n") or not original_text else "")


def mutate_boundary_sandbox(
    content: str,
    filename: str,
    action: str,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    零副作用沙盒边界编排器（绝不写磁盘）：
    - set_tag: 调整指定区块的 @AI:* 角色归属
    - insert_block: 插入新的 @AI:CONSTRAINT / CONTEXT / SKIP 块
    - suggest_roles: 基于调用图入度与符号命名启发式，为未分配区块建议人机边界
    - upgrade_explicit: 将已有 @AI:* 区块升级为显式 ID + @AI:END 边界（兼容 Python AST 门禁）
    """
    params = payload or {}
    lang_spec = get_language_by_filename(filename)
    parsed = parse_document(content, filename=filename)
    segments = parsed["segments"]
    used_ids = {_extract_block_id(s["raw_text"]) for s in segments if s["kind"] == "ai_block"} - {""}
    explicit_end = bool(params.get("explicit_end", False))

    if action == "set_tag":
        new_role = str(params.get("tag", "NONE")).upper()
        if new_role not in VALID_LAB_ROLES:
            raise ValueError(f"Unsupported role tag: {new_role}")
        start_line = int(params["start_line"])
        end_line = int(params["end_line"])
        target = next((s for s in segments if s["start_line"] == start_line and s["end_line"] == end_line), None)
        if not target:
            raise ValueError(f"Segment L{start_line}-L{end_line} not found")
        replaced = _rewrite_segment_boundary(target, new_role, filename, lang_spec, explicit_end, used_ids)
        new_content = update_segment_in_document(content, start_line, end_line, replaced)
        sig = target.get("signature") or f"L{start_line}-L{end_line}"
        role_label = "普通模块" if new_role == "NONE" else f"@AI:{new_role}"
        return {
            "ok": True,
            "new_content": new_content,
            "changed": new_content != content,
            "note_zh": f"沙盒预览：已将「{sig}」归属设为 {role_label}（尚未写回磁盘）",
            "note_en": f"Sandbox preview: set '{sig}' to {role_label} (disk untouched)",
        }

    if action == "insert_block":
        tag = str(params.get("tag", "CONSTRAINT")).upper()
        body = str(params.get("body", "")).strip()
        if not body:
            raise ValueError("Block content cannot be empty")
        new_content = insert_protocol_block(
            content, filename, tag=tag, body_text=body, explicit_end=explicit_end
        )
        return {
            "ok": True,
            "new_content": new_content,
            "changed": new_content != content,
            "note_zh": f"沙盒预览：已在文档头部插入 @AI:{tag} 区块（尚未写回磁盘）",
            "note_en": f"Sandbox preview: inserted @AI:{tag} block at top (disk untouched)",
        }

    if action == "suggest_roles":
        called_by, _ = _compute_call_degrees(parsed)
        has_any_edit = any(s["kind"] == "ai_block" and s.get("tag") == "EDIT" for s in segments)
        plan: List[Tuple[Dict[str, Any], str]] = []
        for idx, seg in enumerate(segments):
            if seg["kind"] == "ai_block":
                continue
            raw_stripped = (seg.get("raw_text") or "").strip()
            if not raw_stripped:
                continue
            sig_lower = (seg.get("signature") or "").lower()
            raw_lower = raw_stripped.lower()
            if idx == 0 and ("header" in sig_lower or "frontmatter" in sig_lower or raw_stripped.startswith(("#!/", "# -*-", "---"))):
                continue
            if raw_stripped.startswith(("```", "if __name__")):
                continue
            non_empty = [l.strip() for l in raw_stripped.splitlines() if l.strip()]
            if all(_is_comment_line(l, lang_spec) for l in non_empty):
                plan.append((seg, "SKIP" if any(h in raw_lower for h in _SKIP_TEXT_HINTS) else "CONTEXT"))
                continue
            if not seg.get("signature") or sig_lower.endswith("header"):
                continue
            if called_by.get(seg["id"], 0) > 0 or any(h in sig_lower for h in _LOCK_NAME_HINTS):
                plan.append((seg, "LOCK"))
            elif any(h in sig_lower for h in _EDIT_NAME_HINTS) or not has_any_edit:
                plan.append((seg, "EDIT"))
                has_any_edit = True
            else:
                plan.append((seg, "LOCK"))

        updated = content
        for seg, role in reversed(plan):
            replaced = _rewrite_segment_boundary(seg, role, filename, lang_spec, explicit_end, used_ids)
            updated = update_segment_in_document(updated, seg["start_line"], seg["end_line"], replaced)
        if not plan:
            return {
                "ok": True,
                "new_content": content,
                "changed": False,
                "note_zh": "当前文档主要模块均已分配角色，无需额外建议。",
                "note_en": "All primary modules are already assigned; no further suggestions.",
            }
        return {
            "ok": True,
            "new_content": updated,
            "changed": updated != content,
            "note_zh": f"沙盒智能建议：已为 {len(plan)} 个未分配模块生成人机分工方案（请核对后决定是否写回）",
            "note_en": f"Sandbox suggestion: assigned roles to {len(plan)} unmarked module(s) (review before applying)",
        }

    if action == "upgrade_explicit":
        updated = content
        upgraded = 0
        for seg in reversed(segments):
            if seg["kind"] != "ai_block":
                continue
            role = seg.get("tag") or ""
            if role not in VALID_LAB_ROLES or role == "NONE":
                continue
            if _extract_block_id(seg["raw_text"]) and _has_explicit_end(seg["raw_text"]):
                continue
            replaced = _rewrite_segment_boundary(seg, role, filename, lang_spec, explicit_end=True, used_ids=used_ids)
            updated = update_segment_in_document(updated, seg["start_line"], seg["end_line"], replaced)
            upgraded += 1
        if upgraded == 0:
            return {
                "ok": True,
                "new_content": content,
                "changed": False,
                "note_zh": "现有 @AI:* 区块均已具备显式 ID 与 @AI:END 结束标记。",
                "note_en": "All existing @AI:* blocks already have explicit IDs and @AI:END markers.",
            }
        return {
            "ok": True,
            "new_content": updated,
            "changed": updated != content,
            "note_zh": f"沙盒升级：已将 {upgraded} 个区块转为显式 ID + @AI:END 边界（尚未写回磁盘）",
            "note_en": f"Sandbox upgrade: converted {upgraded} block(s) to explicit ID + @AI:END (disk untouched)",
        }

    raise ValueError(f"Unknown sandbox mutation action: {action}")


def run_lab_benchmarks() -> Dict[str, Any]:
    """运行内置的两套协议实验室基准测试（protocol_lab + preflight_lab）并返回结构化报告。"""
    from experiments.preflight_lab.demo import run_demo
    from experiments.protocol_lab.run_lab import run_verification_suite

    proto_report = run_verification_suite()
    preflight_report = run_demo()
    return {
        "ok": True,
        "timestamp": int(time.time()),
        "protocol_lab": proto_report,
        "preflight_lab": preflight_report,
        "all_passed": bool(proto_report.get("all_passed")) and bool(preflight_report.get("all_passed")),
    }
