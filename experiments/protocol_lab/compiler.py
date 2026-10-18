# -*- coding: utf-8 -*-
"""
@AI:* 上下文编译器 (Context Compiler)
提供软约束（Prompt 协议注入）与硬约束（机械裁剪/折叠）两种编译模式，
并保留可插拔的 Tag Handler 接口，方便未来扩展新标签或自定义编译策略。
"""

from typing import Dict, Any, Callable, List
from core.parser import parse_document, AI_TAGS

# 可扩展的标签编译处理器注册表: tag_name -> handler(segment, options) -> str
TAG_COMPILER_HANDLERS: Dict[str, Callable[[Dict[str, Any], Dict[str, Any]], str]] = {}


def register_tag_compiler(tag_name: str, handler: Callable[[Dict[str, Any], Dict[str, Any]], str]) -> None:
    """开放接口：注册或覆盖某个 @AI:* 标签在发往 AI 前的文本转换规则"""
    TAG_COMPILER_HANDLERS[tag_name.upper()] = handler


def _compile_lock_block(seg: Dict[str, Any], options: Dict[str, Any]) -> str:
    """@AI:LOCK 默认硬约束编译：仅保留函数签名与作用注释，隐藏内部实现细节"""
    if not options.get("fold_lock_body", True):
        return seg["raw_text"]
    sig = seg.get("signature") or ""
    purpose = seg.get("purpose_comment") or ""
    lines = [f"# @AI:LOCK [PROTECTED - DO NOT MODIFY | hash:{seg.get('block_hash', '')}]"]
    if sig:
        lines.append(sig)
    if purpose:
        indent = "    " if sig.endswith(":") else ""
        lines.append(f"{indent}# {purpose}")
        if sig.endswith(":"):
            lines.append(f"{indent}...  # [Implementation hidden & locked]")
    return "\n".join(lines)


def _compile_skip_block(seg: Dict[str, Any], options: Dict[str, Any]) -> str:
    """@AI:SKIP 默认硬约束编译：直接物理剥离无关内容，节省 Token 并消除干扰"""
    if not options.get("strip_skip", True):
        return seg["raw_text"]
    return ""


def _compile_edit_block(seg: Dict[str, Any], options: Dict[str, Any]) -> str:
    """@AI:EDIT 默认编译：保留完整代码并添加修改焦点标记"""
    return (
        f"# >>> @AI:EDIT [PRIORITY TARGET | Lines {seg['start_line']}-{seg['end_line']}] >>>\n"
        f"{seg['raw_text']}\n"
        f"# <<< END @AI:EDIT <<<"
    )


def _compile_constraint_block(seg: Dict[str, Any], options: Dict[str, Any]) -> str:
    """@AI:CONSTRAINT 默认编译：保留原位，同时会被顶层汇总器提取到 Prompt 头部"""
    return seg["raw_text"]


def _compile_context_block(seg: Dict[str, Any], options: Dict[str, Any]) -> str:
    """@AI:CONTEXT 默认编译：按需保留背景说明"""
    if not options.get("include_context", True):
        return f"# @AI:CONTEXT [Omitted on-demand: {seg.get('signature', '')}]"
    return seg["raw_text"]


# 注册默认 5 大标签的编译器
register_tag_compiler("LOCK", _compile_lock_block)
register_tag_compiler("SKIP", _compile_skip_block)
register_tag_compiler("EDIT", _compile_edit_block)
register_tag_compiler("CONSTRAINT", _compile_constraint_block)
register_tag_compiler("CONTEXT", _compile_context_block)


def build_protocol_system_prompt() -> str:
    """生成可迁移的标准 @AI:* 协议说明 Prompt（用于软约束测试或外部 AI 工具注入）"""
    rules = [
        "You must strictly follow the @AI:* annotation protocol embedded in the document:",
    ]
    for key, meta in AI_TAGS.items():
        rules.append(f"- {meta['tag']} ({meta['meaning']}): {meta['behavior']}")
    rules.extend([
        "",
        "Strict Rules:",
        "1. NEVER alter, rename, or rewrite any block marked with @AI:LOCK.",
        "2. Focus your modifications ONLY on blocks marked with @AI:EDIT.",
        "3. Completely ignore any notes or pseudo-code inside @AI:SKIP.",
        "4. Obey all invariants declared in @AI:CONSTRAINT without exception.",
    ])
    return "\n".join(rules)


def compile_for_ai(
    text: str,
    filename: str = "document.txt",
    mode: str = "hard",
    options: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """
    将原始文档编译为发送给 AI 的上下文载荷。
    - mode="soft": 保留原始全文，仅附加标准协议 Prompt（用于测试大模型自身对标签的遵守度）
    - mode="hard": 机械级裁剪（剥离 @AI:SKIP、折叠 @AI:LOCK 实现体、置顶 @AI:CONSTRAINT）
    """
    opts = {
        "fold_lock_body": True,
        "strip_skip": True,
        "include_context": True,
        **(options or {}),
    }
    parsed = parse_document(text, filename=filename)
    segments = parsed["segments"]

    constraints: List[str] = []
    edit_targets: List[str] = []
    compiled_parts: List[str] = []

    for seg in segments:
        if seg["kind"] == "ai_block":
            tag = seg["tag"]
            if tag == "CONSTRAINT":
                constraints.append(f"- {seg['signature']} {seg['purpose_comment']}".strip())
            elif tag == "EDIT":
                edit_targets.append(f"- Lines {seg['start_line']}-{seg['end_line']}: {seg['signature']}")

            if mode == "soft":
                compiled_parts.append(seg["raw_text"])
            else:
                handler = TAG_COMPILER_HANDLERS.get(tag, lambda s, o: s["raw_text"])
                out = handler(seg, opts)
                if out:
                    compiled_parts.append(out)
        else:
            compiled_parts.append(seg["raw_text"])

    header_lines = [build_protocol_system_prompt(), ""]
    if constraints:
        header_lines.append("[ACTIVE @AI:CONSTRAINT RULES]")
        header_lines.extend(constraints)
        header_lines.append("")
    if edit_targets:
        header_lines.append("[ACTIVE @AI:EDIT TARGETS]")
        header_lines.extend(edit_targets)
        header_lines.append("")

    body_str = "\n".join(compiled_parts)
    return {
        "mode": mode,
        "system_prompt": "\n".join(header_lines).strip(),
        "compiled_document": body_str,
        "original_chars": len(text),
        "compiled_chars": len(body_str),
        "saved_ratio": round(1.0 - (len(body_str) / max(1, len(text))), 3),
    }
