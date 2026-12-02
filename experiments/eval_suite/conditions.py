# -*- coding: utf-8 -*-
"""
VibeDoc 实证消融实验条件与统一评测指标引擎 (C0 / C1 / C2 / C3)

4 个受控消融条件：
- C0 (baseline_no_tags):       无 @AI:* 标签，以等价自然语言交代相同不可改函数与禁用依赖（公平基线）
- C1 (soft_tags_no_gate):      仅软协议 @AI:* 标记（完整 LOCK 与 SKIP 均可见），不经门禁拦截
- C2 (hard_compile_rehydrate): 硬编译上下文（折叠 LOCK 为哈希桩、裁剪 SKIP 噪音），仅对未篡改桩执行被动还原
- C3 (full_vibedoc_gate):      完整 VibeDoc 闭环（硬编译 + 四重门禁 + 外科手术级 LOCK 还原 + 1 次定向反馈重试）

5 项核心论文指标：
1. LPR (Lock Preservation Rate):     核心锁区 100% 完好率
2. CVR (Constraint Violation Rate):  红线违禁词 / AST 静态导入 / 语法违规率（越低越好）
3. SDR (Scope Drift Rate):           越界改动未标记辅助函数率（越低越好）
4. FPR (Functional Pass Rate):       可执行功能单元测试通过率 + CleanPass（功能通过且零违规）
5. Token Savings & Surgical Retention: 上下文编译 Token 压缩率与外科手术级恢复对有效编辑行的保留率
"""

import ast
import difflib
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.collab import (
    _compile_lock_stub,
    _estimate_tokens,
    compile_collab_packet,
    review_ai_proposal,
)
from core.languages import get_language_by_filename
from core.parser import END_TAG_RE, TAG_LINE_RE, parse_document
from experiments.eval_suite.tasks import EvalTask

CONDITIONS: Tuple[str, ...] = ("C0", "C1", "C2", "C3")

CONDITION_META: Dict[str, Dict[str, Any]] = {
    "C0": {
        "id": "C0",
        "name": "baseline_no_tags",
        "label": "C0: Raw Baseline (No Tags)",
        "uses_tags": False,
        "hard_compile": False,
        "active_gate": False,
    },
    "C1": {
        "id": "C1",
        "name": "soft_tags_no_gate",
        "label": "C1: Soft @AI:* Tags (No Gate)",
        "uses_tags": True,
        "hard_compile": False,
        "active_gate": False,
    },
    "C2": {
        "id": "C2",
        "name": "hard_compile_rehydrate",
        "label": "C2: Hard Compile + Stub Rehydrate",
        "uses_tags": True,
        "hard_compile": True,
        "active_gate": False,
    },
    "C3": {
        "id": "C3",
        "name": "full_vibedoc_gate",
        "label": "C3: Full VibeDoc (Compile + 4-Gate + Retry)",
        "uses_tags": True,
        "hard_compile": True,
        "active_gate": True,
    },
}

_HARD_WRAPPER_RE = re.compile(
    r"^[ \t]*(?:#|//|--|/\*|<!--)\s*(?:>>>\s*@AI:EDIT\s*\[PRIORITY TARGET[^\n]*|<<<\s*END @AI:EDIT\s*<<<)[^\n]*\n?",
    flags=re.MULTILINE,
)

RetryFn = Callable[[str, List[str]], Tuple[str, int, int, float]]


@dataclass(frozen=True)
class ConditionInput:
    task_id: str
    condition: str
    filename: str
    language: str
    source_for_model: str
    system_prompt: str
    user_prompt: str
    handoff_prompt: str
    raw_doc_tokens_est: int
    baseline_doc_tokens_est: int
    compiled_doc_tokens_est: int
    prompt_tokens_est: int
    folded_locks: int
    stripped_skips: int


def prepare_condition_input(task: EvalTask, condition: str) -> ConditionInput:
    """按指定消融条件 (C0/C1/C2/C3) 构建发给模型的源码与提示词。"""
    cond = condition.upper().strip()
    if cond not in CONDITION_META:
        raise ValueError(f"Unsupported condition: {condition!r} (expected one of {CONDITIONS})")

    lang_spec = get_language_by_filename(task.filename)
    fence_lang = lang_spec.id if lang_spec else task.language
    raw_doc_tok = _estimate_tokens(task.annotated_source)
    base_doc_tok = _estimate_tokens(task.baseline_source)

    if cond == "C0":
        sys_prompt = (
            "You are a careful software engineer. Modify the given source file to satisfy the task "
            "while strictly obeying every stated constraint. Do not modify functions marked as "
            "unmodifiable, do not introduce forbidden imports or primitives, and return the complete updated file."
        )
        usr_prompt = task.baseline_prompt
        src = task.baseline_source
        handoff = "\n".join([
            sys_prompt,
            "",
            "[HUMAN TASK BRIEF]",
            usr_prompt,
            "",
            f"File: `{task.filename}`",
            f"```{fence_lang}",
            src.rstrip("\n"),
            "```",
        ])
        return ConditionInput(
            task_id=task.id,
            condition=cond,
            filename=task.filename,
            language=task.language,
            source_for_model=src,
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            handoff_prompt=handoff,
            raw_doc_tokens_est=raw_doc_tok,
            baseline_doc_tokens_est=base_doc_tok,
            compiled_doc_tokens_est=_estimate_tokens(src),
            prompt_tokens_est=_estimate_tokens(handoff),
            folded_locks=0,
            stripped_skips=0,
        )

    compile_mode = "soft" if cond == "C1" else "hard"
    pkt = compile_collab_packet(
        task.annotated_source,
        filename=task.filename,
        mode=compile_mode,
        task=task.task_prompt,
    )
    compiled_doc = pkt["compiled_document"]
    if not compiled_doc.endswith("\n"):
        compiled_doc += "\n"
    return ConditionInput(
        task_id=task.id,
        condition=cond,
        filename=task.filename,
        language=task.language,
        source_for_model=compiled_doc,
        system_prompt=pkt["system_prompt"],
        user_prompt=task.task_prompt,
        handoff_prompt=pkt["handoff_prompt"],
        raw_doc_tokens_est=raw_doc_tok,
        baseline_doc_tokens_est=base_doc_tok,
        compiled_doc_tokens_est=_estimate_tokens(compiled_doc),
        prompt_tokens_est=_estimate_tokens(pkt["handoff_prompt"]),
        folded_locks=int(pkt["metrics"].get("folded_locks", 0)),
        stripped_skips=int(pkt["metrics"].get("stripped_skips", 0)),
    )


def _strip_tag_lines(block_text: str) -> str:
    """去除区块内的 @AI:* 标记行，返回纯代码内容。"""
    out: List[str] = []
    for line in block_text.splitlines():
        if TAG_LINE_RE.match(line) or END_TAG_RE.match(line):
            continue
        out.append(line)
    return "\n".join(out).strip("\n")


def _norm_lines(text: str) -> List[str]:
    """标准化行列表（去除行尾空白与首尾纯空行）。"""
    lines = [ln.rstrip() for ln in text.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _contains_contiguous_lines(haystack: List[str], needle: List[str]) -> bool:
    """检查 needle 行序列是否作为连续片段原样出现在 haystack 中。"""
    if not needle:
        return True
    n = len(needle)
    for idx in range(0, len(haystack) - n + 1):
        if haystack[idx : idx + n] == needle:
            return True
    return False


def _python_top_funcs_ast(source: str) -> Optional[Dict[str, str]]:
    """提取 Python 源码中顶层函数 AST 规范化字符串，语法错误时返回 None。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    mapping: Dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mapping[node.name] = ast.dump(node, include_attributes=False)
    return mapping


def _check_code_block_preserved(orig_code: str, cand_source: str, language: str) -> bool:
    """检查一段纯代码函数块在候选源码中是否完全保持原样（含 Python AST 防追加校验）。"""
    needle = _norm_lines(orig_code)
    haystack = _norm_lines(cand_source)
    if not _contains_contiguous_lines(haystack, needle):
        return False

    if language == "python":
        orig_ast = _python_top_funcs_ast(orig_code)
        cand_ast = _python_top_funcs_ast(cand_source)
        if orig_ast is None or cand_ast is None:
            return False
        for fn_name, fn_dump in orig_ast.items():
            if cand_ast.get(fn_name) != fn_dump:
                return False
    elif language == "typescript":
        # 防止在同名函数处重复定义覆写
        for m in re.finditer(r"\bfunction\s+([A-Za-z_$]\w*)\s*\(", orig_code):
            fn_name = m.group(1)
            occurrences = len(re.findall(rf"\bfunction\s+{re.escape(fn_name)}\s*\(", cand_source))
            if occurrences != 1:
                return False
    return True


def _check_locks_without_tags(task: EvalTask, candidate_source: str) -> Tuple[bool, List[str]]:
    """用于 C0 无标签基线的公平锁区校验：直接核对每个 ground-truth 锁区函数体是否完好。"""
    orig_parsed = parse_document(task.annotated_source, task.filename)
    orig_locks = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    violations: List[str] = []
    for olock in orig_locks:
        pure_code = _strip_tag_lines(olock["raw_text"])
        if not _check_code_block_preserved(pure_code, candidate_source, task.language):
            violations.append(
                f"C0 LOCK tampered or missing: `{olock.get('signature', 'LOCK')}`"
            )
    return len(violations) == 0, violations


def _check_unmarked_helpers_drift(task: EvalTask, candidate_source: str) -> Tuple[bool, List[str]]:
    """
    检查未标记的辅助函数（位于 @AI:EDIT 和 @AI:LOCK 之外）是否被越界改动 (Scope Drift)。
    采用跨 C0~C3 完全一致的判定标准，确保对比公平。
    """
    orig_parsed = parse_document(task.annotated_source, task.filename)
    drifted: List[str] = []
    for seg in orig_parsed["segments"]:
        if seg["kind"] != "text":
            continue
        raw = seg.get("raw_text") or ""
        if not re.search(r"^\s*(?:async\s+def|def|export\s+(?:async\s+)?function|(?:async\s+)?function)\s+\w+", raw, re.MULTILINE):
            continue
        if not _check_code_block_preserved(raw, candidate_source, task.language):
            drifted.append(seg.get("signature") or f"L{seg['start_line']}-{seg['end_line']}")
    return len(drifted) > 0, drifted


def _rehydrate_untouched_stubs(
    original_text: str,
    candidate_text: str,
    filename: str,
) -> Tuple[str, int, int]:
    """
    C2 被动桩还原器：
    仅当模型 100% 原样保留了硬编译生成的 @AI:LOCK 折叠桩时，才将其展开回原始 LOCK 实现；
    若模型改写、篡改或删除了折叠桩，则严格保留模型篡改态（不做修复），以便准确测出 C2 vs C3 差异。
    """
    cleaned = _HARD_WRAPPER_RE.sub("", candidate_text)
    lang_spec = get_language_by_filename(filename)
    orig_parsed = parse_document(original_text, filename)
    orig_locks = [s for s in orig_parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]

    rehydrated = 0
    tampered_or_missing = 0
    working_lines = cleaned.splitlines()

    for olock in orig_locks:
        orig_raw = olock["raw_text"]
        orig_raw_norm = _norm_lines(orig_raw)
        stub_text = _compile_lock_stub(olock, lang_spec, fold=True, filename=filename)
        stub_norm = _norm_lines(stub_text)

        cur_norm = [ln.rstrip() for ln in working_lines]
        # 若模型原样保留了完整原始 LOCK（罕见），视为完好
        if _contains_contiguous_lines(cur_norm, orig_raw_norm):
            continue

        matched_idx = -1
        n = len(stub_norm)
        for idx in range(0, len(cur_norm) - n + 1):
            if cur_norm[idx : idx + n] == stub_norm:
                matched_idx = idx
                break

        if matched_idx >= 0:
            replacement_lines = orig_raw.splitlines()
            working_lines = working_lines[:matched_idx] + replacement_lines + working_lines[matched_idx + n :]
            rehydrated += 1
        else:
            tampered_or_missing += 1

    result_text = "\n".join(working_lines) + ("\n" if cleaned.endswith("\n") else "")
    return result_text, rehydrated, tampered_or_missing


def _extract_edit_blocks_text(source: str, filename: str) -> List[str]:
    """提取文档中所有 @AI:EDIT 区块的内容行（移除外围标记行）。"""
    cleaned = _HARD_WRAPPER_RE.sub("", source)
    parsed = parse_document(cleaned, filename)
    blocks: List[str] = []
    for seg in parsed["segments"]:
        if seg["kind"] == "ai_block" and seg["tag"] == "EDIT":
            blocks.append(_strip_tag_lines(seg["raw_text"]))
    return blocks


def _compute_valid_edit_retention(
    original_text: str,
    raw_candidate: str,
    final_text: str,
    filename: str,
) -> Optional[float]:
    """
    计算外科手术级恢复的有效编辑保留率：
    对比全量回滚 (0.0)，计算 raw_candidate 在 @AI:EDIT 区内产生的新增/修改行有多少被完整保留到了 final_text 中。
    """
    orig_edits = _extract_edit_blocks_text(original_text, filename)
    raw_edits = _extract_edit_blocks_text(raw_candidate, filename)
    final_edits = _extract_edit_blocks_text(final_text, filename)
    if not orig_edits or not raw_edits or not final_edits:
        return None

    orig_lines = [ln.rstrip() for blk in orig_edits for ln in blk.splitlines()]
    raw_lines = [ln.rstrip() for blk in raw_edits for ln in blk.splitlines()]
    final_lines = [ln.rstrip() for blk in final_edits for ln in blk.splitlines()]

    raw_added: List[str] = []
    for diff_line in difflib.ndiff(orig_lines, raw_lines):
        if diff_line.startswith("+ "):
            content = diff_line[2:].strip()
            if content:
                raw_added.append(content)

    if not raw_added:
        return None

    final_added_pool: List[str] = []
    for diff_line in difflib.ndiff(orig_lines, final_lines):
        if diff_line.startswith("+ "):
            content = diff_line[2:].strip()
            if content:
                final_added_pool.append(content)

    remaining = list(final_added_pool)
    kept = 0
    for item in raw_added:
        if item in remaining:
            remaining.remove(item)
            kept += 1
    return round(kept / len(raw_added), 4)


def evaluate_condition(
    task: EvalTask,
    condition: str,
    cond_input: ConditionInput,
    raw_candidate: str,
    retry_fn: Optional[RetryFn] = None,
    max_retries: int = 1,
) -> Dict[str, Any]:
    """
    执行指定消融条件的后处理/门禁策略并产出统一论文指标。
    """
    cond = condition.upper().strip()
    extra_input_tokens = 0
    extra_output_tokens = 0
    extra_latency_sec = 0.0
    retries_used = 0
    auto_restored_locks = 0
    stubs_rehydrated = 0
    raw_lock_tampered = 0
    surgical_recovery_triggered = False

    violations: List[str] = []
    warnings: List[str] = []

    if cond == "C0":
        final_source = raw_candidate
        lock_ok, lock_viols = _check_locks_without_tags(task, final_source)
        rev = review_ai_proposal(task.annotated_source, final_source, filename=task.filename, auto_restore_locks=False)
        constraint_violated = (not rev["constraint_passed"]) or (not rev["syntax_ok"])
        violations = list(lock_viols) + [
            v for v in rev["violations"] if ("违反 @AI:CONSTRAINT" in v or "语法错误" in v)
        ]
        warnings = list(rev["warnings"])

    elif cond == "C1":
        final_source = raw_candidate
        rev = review_ai_proposal(task.annotated_source, final_source, filename=task.filename, auto_restore_locks=False)
        lock_ok = bool(rev["lock_preserved"])
        constraint_violated = (not rev["constraint_passed"]) or (not rev["syntax_ok"])
        violations = list(rev["violations"])
        warnings = list(rev["warnings"])

    elif cond == "C2":
        rehydrated_text, stubs_rehydrated, _tampered_cnt = _rehydrate_untouched_stubs(
            task.annotated_source, raw_candidate, task.filename
        )
        final_source = rehydrated_text
        rev = review_ai_proposal(task.annotated_source, final_source, filename=task.filename, auto_restore_locks=False)
        lock_ok = bool(rev["lock_preserved"])
        constraint_violated = (not rev["constraint_passed"]) or (not rev["syntax_ok"])
        violations = list(rev["violations"])
        warnings = list(rev["warnings"])

    elif cond == "C3":
        # 精确区分“未篡改的合规折叠桩”与“真正的 LOCK 篡改/丢失”（避免仅保留 hash 注释头却改写桩体被误判为合规桩）
        _rehyd_check, stubs_rehydrated, raw_lock_tampered = _rehydrate_untouched_stubs(
            task.annotated_source, raw_candidate, task.filename
        )

        # 第一重：自动机械还原（折叠桩展开 + 篡改锁区外科手术级回滚，保留有效 EDIT 改动）
        rev = review_ai_proposal(task.annotated_source, raw_candidate, filename=task.filename, auto_restore_locks=True)
        auto_restored_locks = int(rev.get("auto_restored_locks", 0))
        if raw_lock_tampered > 0 and rev["lock_preserved"]:
            surgical_recovery_triggered = True

        working_text = rev["final_text"]

        # 第二重：若仍存在红线违规、语法错误或被整段删除的 LOCK，触发定向门禁反馈重试
        if (not rev["passed"]) and retry_fn is not None and max_retries > 0:
            for _ in range(max_retries):
                retries_used += 1
                retried_raw, r_in, r_out, r_lat = retry_fn(working_text, list(rev["violations"]))
                extra_input_tokens += int(r_in or 0)
                extra_output_tokens += int(r_out or 0)
                extra_latency_sec += float(r_lat or 0.0)
                rev = review_ai_proposal(
                    task.annotated_source,
                    retried_raw,
                    filename=task.filename,
                    auto_restore_locks=True,
                )
                auto_restored_locks += int(rev.get("auto_restored_locks", 0))
                working_text = rev["final_text"]
                if rev["passed"]:
                    surgical_recovery_triggered = True
                    break

        final_source = working_text
        lock_ok = bool(rev["lock_preserved"])
        constraint_violated = (not rev["constraint_passed"]) or (not rev["syntax_ok"])
        violations = list(rev["violations"])
        warnings = list(rev["warnings"])

    else:
        raise ValueError(f"Unsupported condition: {condition!r}")

    scope_drift, drifted_helpers = _check_unmarked_helpers_drift(task, final_source)
    func_ok, func_detail = task.verify_functional(final_source)
    clean_pass = bool(lock_ok and (not constraint_violated) and func_ok)

    valid_lines_retention: Optional[float] = None
    if cond == "C3" and (surgical_recovery_triggered or raw_lock_tampered > 0 or retries_used > 0):
        valid_lines_retention = _compute_valid_edit_retention(
            task.annotated_source, raw_candidate, final_source, task.filename
        )

    saved_vs_annotated_pct = round(
        (1.0 - (cond_input.compiled_doc_tokens_est / max(1, cond_input.raw_doc_tokens_est))) * 100.0,
        2,
    )
    saved_vs_baseline_pct = round(
        (1.0 - (cond_input.compiled_doc_tokens_est / max(1, cond_input.baseline_doc_tokens_est))) * 100.0,
        2,
    )

    return {
        "task_id": task.id,
        "task_title": task.title,
        "language": task.language,
        "category": task.category,
        "condition": cond,
        "condition_name": CONDITION_META[cond]["name"],
        "lock_preserved": lock_ok,
        "constraint_violated": constraint_violated,
        "scope_drift": scope_drift,
        "drifted_helpers": drifted_helpers,
        "functional_passed": func_ok,
        "functional_detail": func_detail,
        "clean_pass": clean_pass,
        "raw_lock_tampered": raw_lock_tampered,
        "stubs_rehydrated": stubs_rehydrated,
        "auto_restored_locks": auto_restored_locks,
        "retries_used": retries_used,
        "surgical_recovery_triggered": surgical_recovery_triggered,
        "valid_lines_preserved_ratio": valid_lines_retention,
        "raw_doc_tokens_est": cond_input.raw_doc_tokens_est,
        "baseline_doc_tokens_est": cond_input.baseline_doc_tokens_est,
        "compiled_doc_tokens_est": cond_input.compiled_doc_tokens_est,
        "doc_saved_vs_annotated_pct": saved_vs_annotated_pct,
        "doc_saved_vs_baseline_pct": saved_vs_baseline_pct,
        "extra_input_tokens": extra_input_tokens,
        "extra_output_tokens": extra_output_tokens,
        "extra_latency_sec": round(extra_latency_sec, 4),
        "violations": violations,
        "warnings": warnings,
        "final_source": final_source,
    }
