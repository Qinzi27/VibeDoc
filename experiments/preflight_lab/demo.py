"""不调用真实模型的确定性演示；deterministic demonstration without a real model."""

import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List

from .gate import ConstraintGate, GateError


# 外部编辑字节用于检查过期快照不会覆盖新内容。
# External-edit bytes let the stale-snapshot case verify that new content survives.
_EXTERNAL_EDIT = "\n# 外部编辑后的快照 / Snapshot after an external edit.\n".encode("utf-8")


def _proposal(package: Dict[str, Any], replacement: str) -> Dict[str, str]:
    """只生成约定的三个候选字段；produce only the three agreed proposal fields."""
    return {
        "block_id": package["target"]["id"],
        "revision": package["document"]["revision"],
        "replacement": replacement,
    }


def _capture(action: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    """把拒绝异常整理成统一报告；normalize rejection exceptions into a report."""
    try:
        return action()
    except GateError as error:
        return {"ok": False, "violations": [{"code": error.code, "message": str(error)}]}


def _run_case(root: Path, name: str) -> Dict[str, Any]:
    """在新复制的样本上执行一个场景；execute one scenario against a fresh fixture copy."""
    source = Path(__file__).with_name("example.py")
    target = root / "example.py"
    shutil.copyfile(source, target)
    before = target.read_bytes()
    gate = ConstraintGate(root)
    block_id = "normalize" if name == "locked_target" else "score"
    adapter_calls = 0

    def execute() -> Dict[str, Any]:
        """准备、分发并验证当前场景；prepare, dispatch, and verify the current scenario."""
        package = gate.prepare("example.py", block_id, "将非空列表得分改成平均值 / Change the score of a nonempty list to its average.")
        replacement = package["target"]["source"].replace("return sum(values)", "return sum(values) / len(values)")
        if name == "locked_target":
            replacement = replacement.replace("return [float(value) for value in values]", "return list(values)")
        if name == "outside_target_injection":
            replacement += "\n\nprint('outside target')\n"

        def offline_adapter(messages: List[Dict[str, str]]) -> Dict[str, str]:
            """返回确定性候选；return a deterministic proposal."""
            nonlocal adapter_calls
            adapter_calls += 1
            return _proposal(package, replacement)

        if name == "missing_context":
            # 故意移除宿主准备的约束；预检必须在适配器调用前拒绝。
            # Deliberately omit host-prepared constraints; preflight must reject before invoking the adapter.
            envelope = gate.dispatch(
                package["task_id"],
                offline_adapter,
                messages=[{"role": "user", "content": "修改得分函数 / Change the score function."}],
            )
        else:
            envelope = gate.dispatch(package["task_id"], offline_adapter)
        if name == "stale_revision":
            # 模拟分发后的外部编辑，保留这一外部编辑本身。
            # Simulate an external edit after dispatch and preserve that edit itself.
            target.write_bytes(before + _EXTERNAL_EDIT)
        return gate.apply(envelope) if name == "valid_edit" else gate.validate(envelope)

    report = _capture(execute)
    should_accept = name == "valid_edit"
    expected_bytes = before + _EXTERNAL_EDIT if name == "stale_revision" else before
    if should_accept:
        expected_bytes = before.replace(b"return sum(values)", b"return sum(values) / len(values)")
        disk_matches = target.read_bytes() == expected_bytes and bool(report.get("applied"))
    else:
        disk_matches = target.read_bytes() == expected_bytes
    dispatch_matches = name != "missing_context" or adapter_calls == 0
    return {
        "case": name,
        "expected": "accept_and_apply" if should_accept else "reject_without_write",
        "ok": bool(report.get("ok")),
        "passed": bool(report.get("ok")) == should_accept and disk_matches and dispatch_matches,
        "violations": report.get("violations", []),
        "disk_check_passed": disk_matches,
        "adapter_calls": adapter_calls,
    }


def run_demo() -> Dict[str, Any]:
    """在自动清理的临时目录运行五个场景；run five cases in an automatically cleaned temporary directory."""
    names = ["valid_edit", "missing_context", "stale_revision", "locked_target", "outside_target_injection"]
    with tempfile.TemporaryDirectory(prefix="vibedoc-preflight-") as directory:
        cases = [_run_case(Path(directory), name) for name in names]
    return {
        "mode": "offline_demo",
        "real_model_used": False,
        "all_passed": all(case["passed"] for case in cases),
        "passed": sum(case["passed"] for case in cases),
        "total": len(cases),
        "cases": cases,
    }
