# -*- coding: utf-8 -*-
"""
VibeDoc 确定性 QC 指标预览与精确对象集合差异计算器 (Deterministic QC Filter Preview)

实现《VibeDoc 开发计划书》第 9 节：
- 只读读取指标 CSV（绝不改写原文件），计算完整输入 SHA-256 摘要
- 使用三元组 (dataset_id, sample_id, cell_id) 作为稳定对象身份（保留前导零、不跨样本合并、不依赖行号、检测重复三元组）
- 明确区分缺失值（空字符串 / NA / NaN 等）与非法输入（非数字、无穷大、负特征数、小数特征数、越出 0–100 的 mito_pct）
- 使用 Decimal 精确执行 n_features >= min_features 且 mito_pct <= max_mito_pct
- 明确实现 missing_policy: error / exclude / keep
- 输出完整记录判定、精确集合代数（A∩B, A\\B, B\\A, U\\(A∪B)）、按样本统计与非互斥排除原因计数
- 严格标注合成验收夹具边界，不将“保留数减少”自动解释为“生物学质量提升”，不声称外部分析已运行
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core.content_adapters import BUILTIN_JSON_SCHEMAS, inspect_raw_bytes, validate_json_schema
from core.review_store import canonical_digest, sha256_bytes

CALCULATOR_NAME = "vibedoc_qc_filter"
CALCULATOR_VERSION = "1.0.2"

REQUIRED_COLUMNS = ("dataset_id", "sample_id", "cell_id", "n_features", "mito_pct")
DECLARED_MISSING_TOKENS = ("", "NA", "NaN", "N/A", "NULL", "None")
_MISSING_LOWER = frozenset(tok.lower() for tok in DECLARED_MISSING_TOKENS)

IdentityTuple = Tuple[str, str, str]


def _identity_dict(ident: IdentityTuple) -> Dict[str, str]:
    return {
        "dataset_id": ident[0],
        "sample_id": ident[1],
        "cell_id": ident[2],
        "label": f"{ident[0]}/{ident[1]}/{ident[2]}",
    }


def _parse_numeric_field(
    raw_value: str,
    *,
    field_name: str,
    integer_only: bool = False,
    min_val: Decimal = Decimal("0"),
    max_val: Optional[Decimal] = None,
) -> Tuple[str, Optional[Decimal], str]:
    """
    解析单个数值字段，返回 (state, decimal_value, error_reason)：
    - state == "missing": 显式缺失标记
    - state == "ok": 合法数值
    - state == "invalid": 非数字、无穷大、非整数（当 integer_only=True）或越界（绝不悄悄转为 0）
    """
    trimmed = raw_value.strip()
    if trimmed.lower() in _MISSING_LOWER:
        return ("missing", None, "")

    if trimmed.lower() in ("inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        return ("invalid", None, f"{field_name} 为无穷大 `{trimmed}`（非法输入）")

    try:
        dec = Decimal(trimmed)
    except InvalidOperation:
        return ("invalid", None, f"{field_name} 非合法数字 `{trimmed}`（禁止转为 0）")

    if not dec.is_finite():
        return ("invalid", None, f"{field_name} 非有限数值 `{trimmed}`")

    if integer_only and dec != dec.to_integral_value():
        return ("invalid", None, f"{field_name} 必须为非负整数，实际为 `{trimmed}`")

    if dec < min_val:
        return ("invalid", None, f"{field_name}={trimmed} 小于合法下限 {min_val}")

    if max_val is not None and dec > max_val:
        return ("invalid", None, f"{field_name}={trimmed} 超过合法上限 {max_val}")

    return ("ok", dec, "")


def load_qc_metrics_csv(csv_path: Path, rel_path: str = "") -> Dict[str, Any]:
    """
    只读导入 QC 指标 CSV，执行列名、类型、范围、缺失标记和重复三元组检查。
    绝不修改原文件；保留字符串前导零与原始三元组身份。
    """
    if not csv_path.is_file():
        return {
            "ok": False,
            "error_code": "input_not_found",
            "error": f"输入 CSV 文件不存在: {rel_path or csv_path.name}",
            "input_path": rel_path or csv_path.name,
            "input_digest": "",
            "records": [],
            "import_summary": {},
        }

    raw_bytes = csv_path.read_bytes()
    input_digest = sha256_bytes(raw_bytes)
    enc = inspect_raw_bytes(raw_bytes)
    if not enc["encoding_supported"]:
        return {
            "ok": False,
            "error_code": "unsupported_encoding",
            "error": enc["error"],
            "input_path": rel_path or csv_path.name,
            "input_digest": input_digest,
            "records": [],
            "import_summary": {},
        }

    text = enc["normalized_text"]
    reader = csv.DictReader(io.StringIO(text))
    fieldnames = [f.strip() if isinstance(f, str) else "" for f in (reader.fieldnames or [])]
    reader.fieldnames = fieldnames
    duplicate_columns = [name for name, count in Counter(fieldnames).items() if count > 1]
    if duplicate_columns:
        return {
            "ok": False,
            "error_code": "duplicate_columns",
            "error": f"CSV 表头包含重复列: {', '.join(duplicate_columns)}",
            "input_path": rel_path or csv_path.name,
            "input_digest": input_digest,
            "records": [],
            "import_summary": {"columns": fieldnames, "duplicate_columns": duplicate_columns},
        }
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
    if missing_cols:
        return {
            "ok": False,
            "error_code": "missing_columns",
            "error": f"CSV 缺少必需列: {', '.join(missing_cols)}（需要固定列: {', '.join(REQUIRED_COLUMNS)}）",
            "input_path": rel_path or csv_path.name,
            "input_digest": input_digest,
            "records": [],
            "import_summary": {"columns": fieldnames, "missing_columns": missing_cols},
        }

    records: List[Dict[str, Any]] = []
    seen_identities: Dict[IdentityTuple, int] = {}
    duplicate_errors: List[Dict[str, Any]] = []
    invalid_rows: List[Dict[str, Any]] = []
    has_unit_column = "mito_unit" in fieldnames
    missing_counts = {"n_features": 0, "mito_pct": 0}
    total_rows = 0

    for row_idx, row in enumerate(reader, start=2):
        # 跳过完全空白的尾行
        if row is None or all((v is None or str(v).strip() == "") for v in row.values()):
            continue
        total_rows += 1
        if None in row and row[None]:
            invalid_rows.append({
                "row": row_idx,
                "identity": None,
                "field": "_row",
                "raw_value": str(row[None]),
                "reason": "列数超过表头定义",
            })
            continue

        # 严格保留前导零与原始字符串，仅去除首尾空白
        ds = str(row.get("dataset_id", "") if row.get("dataset_id") is not None else "").strip()
        smp = str(row.get("sample_id", "") if row.get("sample_id") is not None else "").strip()
        cid = str(row.get("cell_id", "") if row.get("cell_id") is not None else "").strip()

        if not ds or not smp or not cid:
            invalid_rows.append({
                "row": row_idx,
                "identity": {"dataset_id": ds, "sample_id": smp, "cell_id": cid},
                "field": "identity",
                "raw_value": f"({ds!r}, {smp!r}, {cid!r})",
                "reason": "三元组身份 (dataset_id, sample_id, cell_id) 均不能为空",
            })
            continue

        ident: IdentityTuple = (ds, smp, cid)
        if ident in seen_identities:
            duplicate_errors.append({
                "identity": _identity_dict(ident),
                "first_row": seen_identities[ident],
                "duplicate_row": row_idx,
                "reason": f"检测到重复对象三元组 ({ds}, {smp}, {cid})（第 {seen_identities[ident]} 行与第 {row_idx} 行）",
            })
            continue
        seen_identities[ident] = row_idx

        raw_nf = "" if row.get("n_features") is None else str(row.get("n_features"))
        raw_mp = "" if row.get("mito_pct") is None else str(row.get("mito_pct"))

        nf_state, nf_val, nf_err = _parse_numeric_field(
            raw_nf, field_name="n_features", integer_only=True, min_val=Decimal("0"), max_val=None
        )
        mp_state, mp_val, mp_err = _parse_numeric_field(
            raw_mp, field_name="mito_pct", integer_only=False, min_val=Decimal("0"), max_val=Decimal("100")
        )

        row_invalid = False
        if has_unit_column:
            unit = (row.get("mito_unit") or "").strip()
            if unit != "percent":
                row_invalid = True
                invalid_rows.append({
                    "row": row_idx,
                    "identity": _identity_dict(ident),
                    "field": "mito_unit",
                    "raw_value": unit,
                    "reason": f"第 {row_idx} 行 mito_unit={unit!r}，当前规则要求单位为 'percent' (0–100)",
                })
        if nf_state == "invalid":
            row_invalid = True
            invalid_rows.append({
                "row": row_idx,
                "identity": _identity_dict(ident),
                "field": "n_features",
                "raw_value": raw_nf,
                "reason": nf_err,
            })
        elif nf_state == "missing":
            missing_counts["n_features"] += 1

        if mp_state == "invalid":
            row_invalid = True
            invalid_rows.append({
                "row": row_idx,
                "identity": _identity_dict(ident),
                "field": "mito_pct",
                "raw_value": raw_mp,
                "reason": mp_err,
            })
        elif mp_state == "missing":
            missing_counts["mito_pct"] += 1

        if not row_invalid:
            records.append({
                "identity": ident,
                "dataset_id": ds,
                "sample_id": smp,
                "cell_id": cid,
                "row_number": row_idx,
                "n_features": nf_val,
                "n_features_missing": nf_state == "missing",
                "mito_pct": mp_val,
                "mito_pct_missing": mp_state == "missing",
            })

    import_summary = {
        "input_path": rel_path or csv_path.name,
        "input_digest": input_digest,
        "columns": fieldnames,
        "total_rows": total_rows,
        "valid_records": len(records),
        "unique_datasets": sorted({r["dataset_id"] for r in records}),
        "unique_samples": sorted({r["sample_id"] for r in records}),
        "declared_missing_tokens": list(DECLARED_MISSING_TOKENS),
        "missing_counts": missing_counts,
        "duplicate_count": len(duplicate_errors),
        "duplicates": duplicate_errors,
        "invalid_count": len(invalid_rows),
        "invalid_rows": invalid_rows,
        "mito_unit_expected": "percent (0-100)",
        "mito_unit_source": "declared_column" if has_unit_column else "schema_default",
        "read_only": True,
    }

    if duplicate_errors:
        return {
            "ok": False,
            "error_code": "duplicate_identity",
            "error": duplicate_errors[0]["reason"],
            "input_path": rel_path or csv_path.name,
            "input_digest": input_digest,
            "records": [],
            "import_summary": import_summary,
        }

    if invalid_rows:
        unit_error = next((e for e in invalid_rows if e["field"] == "mito_unit"), None)
        return {
            "ok": False,
            "error_code": "input_unit_mismatch" if unit_error else "invalid_input_values",
            "error": (unit_error or invalid_rows[0])["reason"],
            "input_path": rel_path or csv_path.name,
            "input_digest": input_digest,
            "records": [],
            "import_summary": import_summary,
        }

    return {
        "ok": True,
        "error_code": "",
        "error": "",
        "input_path": rel_path or csv_path.name,
        "input_digest": input_digest,
        "records": records,
        "import_summary": import_summary,
    }


def _decimal_from_config(val: Any) -> Decimal:
    return Decimal(str(val))


def _format_dec(val: Optional[Decimal]) -> Any:
    if val is None:
        return None
    if val == val.to_integral_value():
        return int(val)
    number = float(val)
    # Preserve the exact threshold-side value when a JSON float would round it away.
    return number if Decimal(str(number)) == val else str(val)


def evaluate_single_config(records: List[Dict[str, Any]], config: Dict[str, Any]) -> Dict[str, Any]:
    """
    对单个合法 QC 配置在完整记录集上执行确定性筛选：
    规则固定为 n_features >= min_features 且 mito_pct <= max_mito_pct。
    """
    schema = BUILTIN_JSON_SCHEMAS["qc_filter_v1"]
    val_res = validate_json_schema(config, schema)
    if not val_res["ok"]:
        first_err = val_res["errors"][0]
        return {
            "ok": False,
            "approvable": False,
            "status": "invalid_config",
            "error_code": first_err["code"],
            "error": f"配置不合法 ({first_err['path']}): {first_err['message']}",
            "validation_errors": val_res["errors"],
        }

    target_ds = str(config["dataset_id"])
    min_features = _decimal_from_config(config["min_features"])
    max_mito_pct = _decimal_from_config(config["max_mito_pct"])
    missing_policy = str(config["missing_policy"])

    scoped_records = [r for r in records if r["dataset_id"] == target_ds]
    if not scoped_records:
        dataset_ids = sorted({r["dataset_id"] for r in records})
        return {
            "ok": False,
            "approvable": False,
            "status": "dataset_not_found",
            "error_code": "dataset_not_found",
            "error": f"指标表中找不到数据集 {target_ds!r}。可选数据集：{', '.join(dataset_ids) or '无'}",
            "available_dataset_ids": dataset_ids,
            "scoped_count": 0,
        }
    missing_affected: List[Dict[str, Any]] = []
    for r in scoped_records:
        if r["n_features_missing"] or r["mito_pct_missing"]:
            missing_fields = []
            if r["n_features_missing"]:
                missing_fields.append("n_features")
            if r["mito_pct_missing"]:
                missing_fields.append("mito_pct")
            missing_affected.append({
                "identity": _identity_dict(r["identity"]),
                "missing_fields": missing_fields,
            })

    if missing_policy == "error" and missing_affected:
        return {
            "ok": False,
            "approvable": False,
            "status": "blocked_missing_values",
            "error_code": "missing_values_blocked_by_policy",
            "error": f"missing_policy='error'：检测到 {len(missing_affected)} 条记录含缺失指标，无法生成可批准的最终筛选结果",
            "missing_affected": missing_affected,
            "scoped_count": len(scoped_records),
        }

    decisions: Dict[IdentityTuple, Dict[str, Any]] = {}
    retained: Set[IdentityTuple] = set()
    reason_counts: Dict[str, int] = {
        "n_features_below_min": 0,
        "mito_pct_above_max": 0,
        "missing_n_features": 0,
        "missing_mito_pct": 0,
    }

    for r in scoped_records:
        reasons: List[str] = []

        # 规则 1: n_features >= min_features
        if r["n_features_missing"]:
            if missing_policy == "exclude":
                nf_ok = False
                reasons.append("missing_n_features")
                reason_counts["missing_n_features"] += 1
            else:
                # keep: 仅在 n_features 规则下放行，仍须检查 mito_pct
                nf_ok = True
        else:
            nf_ok = r["n_features"] >= min_features
            if not nf_ok:
                reasons.append("n_features_below_min")
                reason_counts["n_features_below_min"] += 1

        # 规则 2: mito_pct <= max_mito_pct
        if r["mito_pct_missing"]:
            if missing_policy == "exclude":
                mp_ok = False
                reasons.append("missing_mito_pct")
                reason_counts["missing_mito_pct"] += 1
            else:
                # keep: 仅在 mito_pct 规则下放行，仍须检查 n_features
                mp_ok = True
        else:
            mp_ok = r["mito_pct"] <= max_mito_pct
            if not mp_ok:
                reasons.append("mito_pct_above_max")
                reason_counts["mito_pct_above_max"] += 1

        passed = nf_ok and mp_ok
        if passed:
            retained.add(r["identity"])

        decisions[r["identity"]] = {
            "identity": r["identity"],
            "n_features": _format_dec(r["n_features"]),
            "n_features_missing": r["n_features_missing"],
            "mito_pct": _format_dec(r["mito_pct"]),
            "mito_pct_missing": r["mito_pct_missing"],
            "n_features_passed": nf_ok,
            "mito_pct_passed": mp_ok,
            "passed": passed,
            "exclusion_reasons": reasons,
        }

    return {
        "ok": True,
        "approvable": True,
        "status": "computed",
        "dataset_id": target_ds,
        "scoped_count": len(scoped_records),
        "retained_set": retained,
        "decisions": decisions,
        "exclusion_reason_counts": reason_counts,
        "missing_affected": missing_affected,
    }


def compute_qc_preview(
    *,
    csv_path: Path,
    baseline_config: Dict[str, Any],
    candidate_config: Dict[str, Any],
    csv_rel_path: str = "",
    baseline_csv_path: Optional[Path] = None,
    baseline_csv_rel_path: str = "",
    is_synthetic_fixture: bool = False,
) -> Dict[str, Any]:
    """
    计算基线参数与候选参数在完整指标表上的精确筛选集合差异。
    若提供 baseline_csv_path 且与 csv_path 不同，显式报告输入 universe 变化，不将输入变化冒充为纯参数影响。
    """
    cand_load = load_qc_metrics_csv(csv_path, rel_path=csv_rel_path)
    if not cand_load["ok"]:
        return {
            "ok": False,
            "approvable": False,
            "error_code": cand_load["error_code"],
            "error": cand_load["error"],
            "calculator_name": CALCULATOR_NAME,
            "calculator_version": CALCULATOR_VERSION,
            "input_path": cand_load["input_path"],
            "input_digest": cand_load["input_digest"],
            "import_summary": cand_load["import_summary"],
            "is_synthetic_fixture": is_synthetic_fixture,
        }

    if baseline_csv_path is not None and baseline_csv_path.resolve() != csv_path.resolve():
        base_load = load_qc_metrics_csv(baseline_csv_path, rel_path=baseline_csv_rel_path)
        if not base_load["ok"]:
            return {
                "ok": False,
                "approvable": False,
                "error_code": base_load["error_code"],
                "error": f"基线 CSV 加载失败: {base_load['error']}",
                "calculator_name": CALCULATOR_NAME,
                "calculator_version": CALCULATOR_VERSION,
                "input_path": cand_load["input_path"],
                "input_digest": cand_load["input_digest"],
                "import_summary": cand_load["import_summary"],
                "baseline_input_path": base_load["input_path"],
                "baseline_input_digest": base_load["input_digest"],
                "baseline_import_summary": base_load["import_summary"],
                "is_synthetic_fixture": is_synthetic_fixture,
            }
    else:
        base_load = cand_load

    base_eval = evaluate_single_config(base_load["records"], baseline_config)
    if not base_eval["ok"]:
        return {
            "ok": False,
            "approvable": False,
            "error_code": base_eval["error_code"],
            "error": f"基线配置无法计算预览：{base_eval['error']}",
            "calculator_name": CALCULATOR_NAME,
            "calculator_version": CALCULATOR_VERSION,
            "input_path": cand_load["input_path"],
            "input_digest": cand_load["input_digest"],
            "import_summary": cand_load["import_summary"],
            "details": base_eval,
            "is_synthetic_fixture": is_synthetic_fixture,
        }

    cand_eval = evaluate_single_config(cand_load["records"], candidate_config)
    if not cand_eval["ok"]:
        return {
            "ok": False,
            "approvable": False,
            "error_code": cand_eval["error_code"],
            "error": f"候选配置无法计算预览：{cand_eval['error']}",
            "calculator_name": CALCULATOR_NAME,
            "calculator_version": CALCULATOR_VERSION,
            "input_path": cand_load["input_path"],
            "input_digest": cand_load["input_digest"],
            "import_summary": cand_load["import_summary"],
            "details": cand_eval,
            "is_synthetic_fixture": is_synthetic_fixture,
        }

    base_universe: Set[IdentityTuple] = set(base_eval["decisions"].keys())
    cand_universe: Set[IdentityTuple] = set(cand_eval["decisions"].keys())
    common_universe = base_universe & cand_universe
    added_to_universe = sorted(cand_universe - base_universe)
    missing_from_universe = sorted(base_universe - cand_universe)
    universe_changed = bool(added_to_universe or missing_from_universe)

    A: Set[IdentityTuple] = base_eval["retained_set"] & common_universe
    B: Set[IdentityTuple] = cand_eval["retained_set"] & common_universe

    always_retained = sorted(A & B)
    newly_excluded = sorted(A - B)
    newly_retained = sorted(B - A)
    always_excluded = sorted(common_universe - (A | B))

    assert (
        len(always_retained) + len(newly_excluded) + len(newly_retained) + len(always_excluded)
        == len(common_universe)
    )

    # 逐记录详情（按稳定三元组排序，行重排不影响对象身份与结果！）
    per_record: List[Dict[str, Any]] = []
    for ident in sorted(common_universe):
        bd = base_eval["decisions"][ident]
        cd = cand_eval["decisions"][ident]
        if bd["passed"] and cd["passed"]:
            transition = "always_retained"
        elif bd["passed"] and not cd["passed"]:
            transition = "newly_excluded"
        elif not bd["passed"] and cd["passed"]:
            transition = "newly_retained"
        else:
            transition = "always_excluded"
        record = {
            "identity": _identity_dict(ident),
            "n_features": cd["n_features"],
            "n_features_missing": cd["n_features_missing"],
            "mito_pct": cd["mito_pct"],
            "mito_pct_missing": cd["mito_pct_missing"],
            "baseline_passed": bd["passed"],
            "baseline_reasons": bd["exclusion_reasons"],
            "candidate_passed": cd["passed"],
            "candidate_reasons": cd["exclusion_reasons"],
            "transition": transition,
        }
        if bd["n_features"] != cd["n_features"] or bd["mito_pct"] != cd["mito_pct"]:
            record["baseline_metrics"] = {
                key: bd[key] for key in ("n_features", "n_features_missing", "mito_pct", "mito_pct_missing")
            }
        per_record.append(record)

    # 按样本精确统计
    samples = sorted({ident[1] for ident in common_universe})
    per_sample: List[Dict[str, Any]] = []
    for smp in samples:
        u_s = {ident for ident in common_universe if ident[1] == smp}
        a_s = A & u_s
        b_s = B & u_s
        per_sample.append({
            "sample_id": smp,
            "total": len(u_s),
            "baseline_retained_count": len(a_s),
            "candidate_retained_count": len(b_s),
            "delta": len(b_s) - len(a_s),
            "always_retained_count": len(a_s & b_s),
            "newly_excluded_count": len(a_s - b_s),
            "newly_retained_count": len(b_s - a_s),
            "always_excluded_count": len(u_s - (a_s | b_s)),
            "baseline_retained": [_identity_dict(x) for x in sorted(a_s)],
            "candidate_retained": [_identity_dict(x) for x in sorted(b_s)],
            "newly_excluded": [_identity_dict(x) for x in sorted(a_s - b_s)],
            "newly_retained": [_identity_dict(x) for x in sorted(b_s - a_s)],
        })

    same_count_diff_objects = (len(A) == len(B)) and (A != B)

    return {
        "ok": True,
        "approvable": True,
        "calculator_name": CALCULATOR_NAME,
        "calculator_version": CALCULATOR_VERSION,
        "is_synthetic_fixture": is_synthetic_fixture,
        "fixture_notice_zh": (
            "合成验收数据 (Synthetic Fixture)：仅用于验证规则与集合差异，不构成真实科研阈值决定。"
            if is_synthetic_fixture
            else "基于当前只读指标表计算的确定性规则预览，不替代科研领域判断。"
        ),
        "fixture_notice_en": (
            "Synthetic acceptance fixture: verifies deterministic filtering only; not a scientific decision."
            if is_synthetic_fixture
            else "Deterministic rule preview on read-only metrics table; scientific judgment remains with the user."
        ),
        "rules_spec": {
            "expression": "n_features >= min_features AND mito_pct <= max_mito_pct",
            "min_features_operator": ">=",
            "max_mito_pct_operator": "<=",
            "mito_unit": "percent",
            "baseline_missing_policy": baseline_config["missing_policy"],
            "candidate_missing_policy": candidate_config["missing_policy"],
        },
        "input_path": cand_load["input_path"],
        "input_digest": cand_load["input_digest"],
        "baseline_input_path": base_load["input_path"],
        "baseline_input_digest": base_load["input_digest"],
        "baseline_config": baseline_config,
        "candidate_config": candidate_config,
        "baseline_config_digest": canonical_digest(baseline_config),
        "candidate_config_digest": canonical_digest(candidate_config),
        "import_summary": cand_load["import_summary"],
        "universe": {
            "universe_changed": universe_changed,
            "common_count": len(common_universe),
            "baseline_universe_count": len(base_universe),
            "candidate_universe_count": len(cand_universe),
            "added_objects": [_identity_dict(x) for x in added_to_universe],
            "missing_objects": [_identity_dict(x) for x in missing_from_universe],
        },
        "totals": {
            "total_evaluated": len(common_universe),
            "baseline_retained_count": len(A),
            "candidate_retained_count": len(B),
            "delta": len(B) - len(A),
            "always_retained_count": len(always_retained),
            "newly_excluded_count": len(newly_excluded),
            "newly_retained_count": len(newly_retained),
            "always_excluded_count": len(always_excluded),
            "same_count_different_objects": same_count_diff_objects,
        },
        "sets": {
            "baseline_retained": [_identity_dict(x) for x in sorted(A)],
            "candidate_retained": [_identity_dict(x) for x in sorted(B)],
            "always_retained": [_identity_dict(x) for x in always_retained],
            "newly_excluded": [_identity_dict(x) for x in newly_excluded],
            "newly_retained": [_identity_dict(x) for x in newly_retained],
            "always_excluded": [_identity_dict(x) for x in always_excluded],
        },
        "per_sample": per_sample,
        "exclusion_reason_counts": {
            "mutually_exclusive": False,
            "note_zh": "排除原因非互斥：同一对象可同时触发多项排除规则，各原因计数之和可能大于总排除数。",
            "note_en": "Non-mutually-exclusive: one object can fail multiple rules; counts may sum above total excluded.",
            "baseline": base_eval["exclusion_reason_counts"],
            "candidate": cand_eval["exclusion_reason_counts"],
        },
        "records": per_record,
        "facts": {
            "full_table_evaluated": True,
            "sampling_applied": False,
            "input_csv_read_only": True,
            "preview_computed": True,
            "downstream_analysis_run": False,
        },
    }
