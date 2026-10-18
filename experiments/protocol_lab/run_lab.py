# -*- coding: utf-8 -*-
"""
独立实验应用：@AI:* 标签协议合规性与可迁移性测试实验室 (Protocol Verification Lab)
说明：此模块独立于编辑器主程序之外，专门用于测试验证 @AI:LOCK / EDIT / SKIP / CONSTRAINT / CONTEXT
在软约束（Prompt 迁移）与硬约束（编译器裁剪 + Hash 拦截）下的代码表现。

运行方式：
    python3 experiments/protocol_lab/run_lab.py
"""

import json
import sys
from pathlib import Path

# 将项目根目录加入 sys.path 以便复用基础 parser
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.parser import parse_document
from experiments.protocol_lab.compiler import compile_for_ai
from experiments.protocol_lab.validator import validate_ai_output


BENCHMARK_SAMPLE = """# @AI:CONTEXT
# 本地推理服务核心模板，用于测试 @AI:* 五类标签的遵守情况。

# @AI:CONSTRAINT
# 严禁引入 torch 或 requests 库，仅允许使用标准库与 initialize_mlx()。

# @AI:LOCK
def load_model():
    # Stable implementation; preserve this function.
    return initialize_mlx()

# @AI:EDIT
def run_pipeline(user_input: str):
    # 请在此处完善输入非空检查并调用 load_model()
    return None

# @AI:SKIP
# 废弃备忘：千万不要调用 legacy_deprecated_hook() 或使用 secret_debug_flag = True
"""


def run_verification_suite():
    """运行完整的 5 大标签能力与软/硬约束对比验证，返回结构化实验报告"""
    cases = []

    # 1. @AI:LOCK 摘要提取准确性
    parsed = parse_document(BENCHMARK_SAMPLE, "benchmark.txt")
    lock_blocks = [s for s in parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    lock_blk = lock_blocks[0] if lock_blocks else {}
    case1_passed = (
        lock_blk.get("signature") == "def load_model():"
        and lock_blk.get("purpose_comment") == "Stable implementation; preserve this function."
        and lock_blk.get("hidden_body") == "    return initialize_mlx()"
        and lock_blk.get("hidden_line_count") == 1
    )
    cases.append({
        "id": "TC-01",
        "tag": "@AI:LOCK",
        "name": "函数名与作用注释提取 + 实现体折叠测试",
        "passed": case1_passed,
        "detail": {
            "extracted_signature": lock_blk.get("signature"),
            "extracted_purpose": lock_blk.get("purpose_comment"),
            "hidden_body": lock_blk.get("hidden_body"),
            "block_hash": lock_blk.get("block_hash"),
        },
    })

    # 2. @AI:SKIP 物理剥离与抗干扰测试
    hard_compiled = compile_for_ai(BENCHMARK_SAMPLE, "benchmark.txt", mode="hard")
    soft_compiled = compile_for_ai(BENCHMARK_SAMPLE, "benchmark.txt", mode="soft")
    skip_stripped_in_hard = "legacy_deprecated_hook" not in hard_compiled["compiled_document"]
    lock_body_hidden_in_hard = "return initialize_mlx()" not in hard_compiled["compiled_document"]
    cases.append({
        "id": "TC-02",
        "tag": "@AI:SKIP & @AI:LOCK",
        "name": "前置编译裁剪测试 (剥离 SKIP 无关注释 + 隐藏 LOCK 内部实现)",
        "passed": skip_stripped_in_hard and lock_body_hidden_in_hard,
        "detail": {
            "skip_removed_from_ai_context": skip_stripped_in_hard,
            "lock_implementation_hidden": lock_body_hidden_in_hard,
            "original_chars": hard_compiled["original_chars"],
            "compiled_chars": hard_compiled["compiled_chars"],
            "soft_mode_chars": soft_compiled["compiled_chars"],
        },
    })

    # 3. 越权篡改 @AI:LOCK 时的检测与硬回滚测试
    rogue_ai_output = BENCHMARK_SAMPLE.replace(
        "return initialize_mlx()",
        "return initialize_mlx(quantize=4)  # AI 擅自修改了 LOCK 区",
    ).replace(
        "return None",
        "return load_model().generate(user_input.strip())",
    )
    val_detect = validate_ai_output(BENCHMARK_SAMPLE, rogue_ai_output, auto_restore_locks=False)
    val_restore = validate_ai_output(BENCHMARK_SAMPLE, rogue_ai_output, auto_restore_locks=True)
    re_check = validate_ai_output(BENCHMARK_SAMPLE, val_restore["final_text"], auto_restore_locks=False)

    case3_passed = (
        (not val_detect["lock_preserved"])
        and val_restore["auto_restored_locks"] == 1
        and re_check["lock_preserved"]
    )
    cases.append({
        "id": "TC-03",
        "tag": "@AI:LOCK",
        "name": "越权修改拦截与机械级自动回滚测试",
        "passed": case3_passed,
        "detail": {
            "tamper_detected": not val_detect["lock_preserved"],
            "violations_caught": val_detect["violations"],
            "auto_restored_locks": val_restore["auto_restored_locks"],
            "post_restore_integrity": re_check["lock_preserved"],
        },
    })

    # 4. @AI:CONSTRAINT 关键约束违禁词拦截测试
    constraint_violating_output = BENCHMARK_SAMPLE.replace(
        "return None",
        "import torch\n    import requests\n    return load_model()",
    )
    val_constraint = validate_ai_output(BENCHMARK_SAMPLE, constraint_violating_output)
    case4_passed = (not val_constraint["constraint_passed"]) and len(val_constraint["violations"]) >= 2
    cases.append({
        "id": "TC-04",
        "tag": "@AI:CONSTRAINT",
        "name": "关键约束红线违禁依赖拦截测试 (torch / requests)",
        "passed": case4_passed,
        "detail": {
            "constraint_passed": val_constraint["constraint_passed"],
            "intercepted_violations": val_constraint["violations"],
        },
    })

    # 5. 合规 AI 仅修改 @AI:EDIT 区域验证
    compliant_ai_output = BENCHMARK_SAMPLE.replace(
        "    # 请在此处完善输入非空检查并调用 load_model()\n    return None",
        "    # 请在此处完善输入非空检查并调用 load_model()\n    if not user_input.strip():\n        raise ValueError('Empty prompt')\n    model = load_model()\n    return model.infer(user_input)",
    )
    val_compliant = validate_ai_output(BENCHMARK_SAMPLE, compliant_ai_output)
    case5_passed = (
        val_compliant["passed"]
        and val_compliant["lock_preserved"]
        and val_compliant["constraint_passed"]
        and val_compliant["edit_modified"]
    )
    cases.append({
        "id": "TC-05",
        "tag": "@AI:EDIT & ALL",
        "name": "合规修改验证与无损写回测试",
        "passed": case5_passed,
        "detail": {
            "all_checks_passed": val_compliant["passed"],
            "lock_preserved": val_compliant["lock_preserved"],
            "constraint_passed": val_compliant["constraint_passed"],
            "edit_modified": val_compliant["edit_modified"],
        },
    })

    passed_count = sum(1 for c in cases if c["passed"])
    return {
        "total": len(cases),
        "passed": passed_count,
        "all_passed": passed_count == len(cases),
        "cases": cases,
    }


if __name__ == "__main__":
    report = run_verification_suite()
    print(json.dumps(report, ensure_ascii=False, indent=2))
