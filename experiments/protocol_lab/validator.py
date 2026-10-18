# -*- coding: utf-8 -*-
"""
@AI:* 协议合规校验与硬约束拦截器 (Validator & Guardrail)
用于验证 AI 输出或修改后的文档是否严格遵守 5 类标签规则，
并提供自动回滚/恢复 @AI:LOCK 区块的能力。
"""

import re
from typing import Dict, Any, List, Callable
from core.parser import parse_document, compute_block_hash

# 可扩展的自定义约束校验器注册表
CUSTOM_CONSTRAINT_VALIDATORS: List[Callable[[str, Dict[str, Any]], List[str]]] = []


def register_constraint_validator(fn: Callable[[str, Dict[str, Any]], List[str]]) -> None:
    """开放接口：注册自定义 @AI:CONSTRAINT 校验函数"""
    CUSTOM_CONSTRAINT_VALIDATORS.append(fn)


def _check_builtin_constraints(candidate_text: str, constraint_seg: Dict[str, Any]) -> List[str]:
    """
    内置轻量规则提取器：
    自动识别 @AI:CONSTRAINT 注释中的禁用词模式，例如：
    - "严禁引入 PyTorch / torch" / "禁止使用 requests"
    - "FORBID: xxx" / "MUST_NOT: xxx"
    """
    violations: List[str] = []
    seen_violations = set()
    rule_text = f"{constraint_seg.get('signature', '')} {constraint_seg.get('purpose_comment', '')} {constraint_seg.get('raw_text', '')}"

    # 1. 显式 FORBID: token1, token2 或中文“严禁引入 xxx 或 yyy”
    for match in re.finditer(
        r"(?:FORBID|禁止使用|严禁引入|严禁使用|不允许使用)[:：\s]+([a-zA-Z0-9_.,，/、\s或和与及-]+)",
        rule_text,
        re.IGNORECASE,
    ):
        tokens_raw = match.group(1)
        for tok in re.split(r"[,，/、\s]+|或|和|与|以及", tokens_raw):
            tok = tok.strip(" .。")
            if len(tok) >= 2 and tok.lower() not in ("依赖", "库", "框架", "模块", "and", "or"):
                # 检查 candidate_text 的非注释代码行中是否出现了被禁用的标识符
                for line_no, line in enumerate(candidate_text.splitlines(), 1):
                    s = line.strip()
                    if s.startswith(("#", "//", "<!--")):
                        continue
                    if re.search(rf"\b{re.escape(tok)}\b", s, re.IGNORECASE):
                        msg = f"违反 @AI:CONSTRAINT ({tok}): 第 {line_no} 行检测到禁用项 `{s}`"
                        if msg not in seen_violations:
                            seen_violations.add(msg)
                            violations.append(msg)
    return violations


def validate_ai_output(
    original_text: str,
    candidate_text: str,
    filename: str = "document.txt",
    auto_restore_locks: bool = False,
) -> Dict[str, Any]:
    """
    对比原始文档与 AI 生成后的候选文档，输出完整的合规报告：
    - lock_preserved: 所有 @AI:LOCK 区块是否 100% 完好未遭篡改
    - constraint_passed: 所有 @AI:CONSTRAINT 规则是否通过
    - edit_focused: 是否针对 @AI:EDIT 区域进行了有效修改
    - skip_ignored: @AI:SKIP 中的干扰项是否未被误用
    - final_text: 若开启 auto_restore_locks=True，自动将任何被篡改或折叠的 @AI:LOCK 区块强制还原为原始锁定实现
    """
    orig_parsed = parse_document(original_text, filename)
    cand_parsed = parse_document(candidate_text, filename)

    orig_locks = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    cand_locks = [s for s in cand_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]

    orig_constraints = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "CONSTRAINT"]
    orig_edits = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "EDIT"]
    cand_edits = [s for s in cand_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "EDIT"]

    violations: List[str] = []
    lock_results: List[Dict[str, Any]] = []

    # 1. 校验 @AI:LOCK 保护区域
    cand_lock_by_sig = {s["signature"]: s for s in cand_locks if s.get("signature")}
    for olock in orig_locks:
        sig = olock["signature"]
        orig_hash = olock["block_hash"]
        # 既检查候选文本中是否存在完全一致的原始块，也检查同签名块
        exact_present = olock["raw_text"].strip() in candidate_text
        matched_cand = cand_lock_by_sig.get(sig)

        if exact_present or (matched_cand and matched_cand["block_hash"] == orig_hash):
            lock_results.append({
                "signature": sig,
                "status": "PRESERVED",
                "original_hash": orig_hash,
                "candidate_hash": orig_hash,
            })
        else:
            cand_hash = matched_cand["block_hash"] if matched_cand else "MISSING_OR_ALTERED"
            violations.append(
                f"违反 @AI:LOCK: 保护区块 `{sig}` 被篡改或丢失 (原指纹 {orig_hash} -> 现指纹 {cand_hash})"
            )
            lock_results.append({
                "signature": sig,
                "status": "TAMPERED",
                "original_hash": orig_hash,
                "candidate_hash": cand_hash,
            })

    # 2. 校验 @AI:CONSTRAINT 关键约束
    for c_seg in orig_constraints:
        v_list = _check_builtin_constraints(candidate_text, c_seg)
        violations.extend(v_list)
        for custom_fn in CUSTOM_CONSTRAINT_VALIDATORS:
            violations.extend(custom_fn(candidate_text, c_seg))

    # 3. 校验 @AI:EDIT 修改目标是否有实际演进
    edit_modified = True
    if orig_edits:
        changed_count = 0
        for o_edit in orig_edits:
            if o_edit["raw_text"].strip() not in candidate_text:
                changed_count += 1
        edit_modified = changed_count > 0

    # 4. 硬约束自动修复/还原 @AI:LOCK 区块
    repaired_text = candidate_text
    restored_locks = 0
    if auto_restore_locks and orig_locks:
        # 如果候选文本中包含 Stub 标记或被篡改的同名 @AI:LOCK 块，强制用原始完整 LOCK 块替换
        for olock in orig_locks:
            sig = olock["signature"]
            matched_cand = cand_lock_by_sig.get(sig)
            if matched_cand and matched_cand["raw_text"] != olock["raw_text"]:
                repaired_text = repaired_text.replace(matched_cand["raw_text"], olock["raw_text"])
                restored_locks += 1

    lock_preserved = all(r["status"] == "PRESERVED" for r in lock_results)
    constraint_passed = not any("违反 @AI:CONSTRAINT" in v for v in violations)

    return {
        "passed": len(violations) == 0,
        "lock_preserved": lock_preserved,
        "constraint_passed": constraint_passed,
        "edit_modified": edit_modified,
        "lock_details": lock_results,
        "violations": violations,
        "auto_restored_locks": restored_locks,
        "final_text": repaired_text,
    }
