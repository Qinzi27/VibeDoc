# -*- coding: utf-8 -*-
"""
VibeDoc 统一变更审查与应用服务 (Unified Change Review & Managed Apply Service)

核心职责：
1. 分离四个维度：界面呈现 (Presentation)、模型上下文 (Context)、修改范围 (Change Scope)、审查要求 (Review Requirements)
2. 独立管理五类状态：提案状态、基线状态、逐项检查状态、证据状态、策略处理结果；动态计算 can_apply
3. 区分任务级授权 (TaskAuthorization) 与提案修订级批准 (DecisionRecord)，并绑定完整内容摘要
4. 统一单文件受管理写入：每资源锁、应用前重验基线/策略/证据/绑定摘要、同目录临时文件原子替换、幂等键与崩溃恢复核实
5. 保留人工编辑自由度（带基线核验与历史记录）、冲突安全回退提案，以及诚实的事后外部变化记录
"""

from __future__ import annotations

import copy
import os
import re
import stat
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.candidate_tests import PROJECT_TEST_VERSION, project_inputs_match
from core.content_adapters import (
    ADAPTER_VERSION,
    BUILTIN_JSON_SCHEMAS,
    SOURCE_CHECKER_COVERAGE,
    apply_json_field_updates,
    compose_json_from_selected_groups,
    compose_source_from_selected_groups,
    default_template_for_kind,
    detect_content_kind,
    encode_text_for_snapshot,
    extract_json_change_groups,
    extract_source_change_groups,
    infer_json_schema_id,
    inspect_raw_bytes,
    parse_json_strict,
    restore_mixed_newlines,
    run_json_checks,
    run_source_checks,
)
from core.platform_utils import is_path_within
from core.pbmc_reference import compare_reference, reference_is_current
from core.qc_preview import CALCULATOR_NAME, CALCULATOR_VERSION, compute_qc_preview
from core.review_crossfile import build_crossfile_impact
from core.review_impact import build_review_impact
from core.review_merge import merge_revision
from core.review_store import (
    ReviewStateChanged,
    ReviewStore,
    canonical_digest,
    canonical_json,
    now_ts,
    sha256_bytes,
)

# 规范化中文/英文状态文案（计划书第 7.1 节）
CHECK_STATUS_LABELS = {
    "PASS": {"zh": "通过", "en": "PASS"},
    "FAIL": {"zh": "失败", "en": "FAIL"},
    "NOT_RUN": {"zh": "未运行", "en": "NOT_RUN"},
    "UNSUPPORTED": {"zh": "不支持", "en": "UNSUPPORTED"},
    "NOT_APPLICABLE": {"zh": "不适用", "en": "NOT_APPLICABLE"},
    "ERROR": {"zh": "检查错误", "en": "ERROR"},
    "STALE": {"zh": "测试记录已过期", "en": "STALE"},
}

POLICY_OUTCOME_LABELS = {
    "ALLOWED": {"zh": "允许", "en": "ALLOWED"},
    "NEEDS_REVIEW": {"zh": "需要决定", "en": "NEEDS_REVIEW"},
    "BLOCKED": {"zh": "禁止", "en": "BLOCKED"},
}

BASELINE_STATUS_LABELS = {
    "MATCH": {"zh": "匹配", "en": "MATCH"},
    "CONFLICT": {"zh": "冲突", "en": "CONFLICT"},
    "MISSING": {"zh": "缺失", "en": "MISSING"},
}

EVIDENCE_STATUS_LABELS = {
    "VALID": {"zh": "有效", "en": "VALID"},
    "STALE": {"zh": "过期", "en": "STALE"},
    "MISSING": {"zh": "缺失", "en": "MISSING"},
    "INVALID": {"zh": "不可批准", "en": "INVALID"},
    "NOT_REQUIRED": {"zh": "无必需证据", "en": "NOT_REQUIRED"},
}

PROPOSAL_STATUS_LABELS = {
    "draft": {"zh": "草稿", "en": "Draft"},
    "reviewed": {"zh": "已审查", "en": "Reviewed"},
    "applied": {"zh": "已应用", "en": "Applied"},
    "rejected": {"zh": "已拒绝", "en": "Rejected"},
}

SOURCE_KIND_LABELS = {
    "human": {"zh": "人工创建", "en": "Human"},
    "agent_sandbox": {"zh": "Agent 沙箱候选", "en": "Agent Sandbox"},
    "agent_workspace": {"zh": "Agent 工作区直写（事后观察）", "en": "Agent Direct Write (Post-Hoc)"},
    "demo_simulator": {"zh": "演示模拟候选", "en": "Demo Simulator"},
    "imported": {"zh": "外部导入（未验证来源）", "en": "Imported (Unverified)"},
    "rule": {"zh": "确定性规则提示", "en": "Deterministic Rule"},
    "model": {"zh": "外部模型调用", "en": "Model Call"},
    "local_api": {"zh": "经本地接口", "en": "Local API"},
    "external_unknown": {"zh": "外部修改，来源未确认", "en": "External (Unconfirmed Actor)"},
}

ALLOWED_UNTRUSTED_SOURCES = frozenset({"agent_sandbox", "demo_simulator", "imported", "external_unknown"})

# 全局按真实文件路径隔离的资源锁，保证同进程内并发写入串行化
_RESOURCE_LOCKS_GUARD = threading.Lock()
_RESOURCE_LOCKS: Dict[str, threading.RLock] = {}


def _get_resource_lock(resolved_path: Path) -> threading.RLock:
    key = os.path.normcase(str(resolved_path.resolve()))
    with _RESOURCE_LOCKS_GUARD:
        lock = _RESOURCE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _RESOURCE_LOCKS[key] = lock
        return lock


class ReviewError(ValueError):
    """带稳定结构化错误码和 HTTP 状态码的审查服务错误。"""

    def __init__(self, code: str, message: str, http_status: int = 400, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}

    def to_payload(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.code,
            "error": self.message,
            "details": self.details,
        }


def compute_binding_digest(
    *,
    proposal_id: str,
    revision: int,
    target_path: str,
    base_digest: str,
    candidate_digest: str,
    candidate_canonical_digest: str,
    policy_id: str,
    policy_digest: str,
    checker_versions: Dict[str, str],
    required_evidence_digest: str,
    project_test_digest: str = "",
) -> str:
    fields = {
        "schema": 1,
        "proposal_id": proposal_id,
        "revision": revision,
        "target_path": target_path,
        "base_digest": base_digest,
        "candidate_digest": candidate_digest,
        "candidate_canonical_digest": candidate_canonical_digest,
        "policy_id": policy_id,
        "policy_digest": policy_digest,
        "checker_versions": checker_versions,
        "required_evidence_digest": required_evidence_digest,
    }
    if project_test_digest:
        fields["project_test_digest"] = project_test_digest
    return canonical_digest(fields)


def _project_test_digest(check: Optional[Dict[str, Any]]) -> str:
    if not check or check["status"] == "NOT_RUN":
        return ""
    return canonical_digest({
        key: check[key] for key in (
            "check_id", "checker_version", "checked_digest", "status", "handling",
            "waivable", "details", "output_text", "exit_code",
        )
    })


def _checked_binding(
    target_path: str, rev: Dict[str, Any], policy: Dict[str, Any],
    checks: List[Dict[str, Any]], evidence_digest: str,
) -> str:
    project_test = next((c for c in checks if c["checker_id"] == "project_tests"), None)
    return compute_binding_digest(
        proposal_id=rev["proposal_id"], revision=rev["revision"], target_path=target_path,
        base_digest=rev["base_digest"], candidate_digest=rev["candidate_digest"],
        candidate_canonical_digest=rev["candidate_canonical_digest"],
        policy_id=policy["policy_id"], policy_digest=policy["policy_digest"],
        checker_versions={c["checker_id"]: c["checker_version"] for c in checks},
        required_evidence_digest=evidence_digest, project_test_digest=_project_test_digest(project_test),
    )


def _project_tests_stale(
    prop: Dict[str, Any], rev: Dict[str, Any], checks: List[Dict[str, Any]],
) -> bool:
    if prop["content_kind"] == "json_config" or not checks:
        return False
    check = next((c for c in checks if c["checker_id"] == "project_tests"), None)
    if not check or check["checked_digest"] != rev["candidate_digest"]:
        return True
    if check["status"] != "NOT_RUN" and check["checker_version"] != PROJECT_TEST_VERSION:
        return True
    if check["status"] == "PASS":
        details = check["details"]
        if details.get("tested_candidate_digest") != rev["candidate_digest"] or not details.get("input_tree_digest"):
            return True
    return rev["binding_digest"] != _checked_binding(
        prop["target_path"], rev, rev, checks, rev["required_evidence_digest"],
    )


def _evidence_binding_digest(evidence_list: List[Dict[str, Any]]) -> str:
    if not evidence_list:
        return ""
    items = sorted(
        [
            {
                "evidence_id": e["evidence_id"],
                "content_digest": e["content_digest"],
                "input_digest": e["input_digest"],
                "baseline_config_digest": e["baseline_config_digest"],
                "candidate_config_digest": e["candidate_config_digest"],
            }
            for e in evidence_list
        ],
        key=lambda x: x["evidence_id"],
    )
    return canonical_digest(items)


def _review_queue_item(gate: Dict[str, Any], checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Describe the evaluated revision without inferring permission from check counts."""
    blocked = gate["blocking_reasons"]
    requests = gate["review_items"]
    follow_up = next((r for r in requests if r["code"] == "changes_requested"), None)
    reason = None
    if gate["proposal_status"] in ("applied", "rejected"):
        bucket = "closed"
    elif gate["can_apply"]:
        bucket = "ready"
    elif blocked or follow_up:
        bucket = "attention"
        reason = blocked[0] if blocked else follow_up
    else:
        bucket = "review"
        reason = next((r for r in requests if r["code"] != "approval_required"), None)
    return {
        "bucket": bucket,
        "reason": reason,
        "blocking_count": len(blocked) if bucket == "attention" else 0,
        "passed": sum(c["status"] == "PASS" and not (
            c["checker_id"] == "project_tests" and gate["project_tests_stale"]
        ) for c in checks),
        "total": len(checks),
    }


class ReviewService:
    """工作区级变更审查服务，封装提案、检查、证据、授权、决定、应用与历史。"""

    def __init__(
        self, workspace_dir: Path, data_dir: Optional[Path] = None, *, reconcile_on_init: bool = True,
    ) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.store = ReviewStore(self.workspace_dir, data_dir=data_dir)
        # 启动或重新加载时自动核查是否存在中断的写入操作（A15/A25）
        self.reconciled_on_init = self.store.reconcile_pending_operations() if reconcile_on_init else []

    # -------------------------------------------------------------------------
    # 路径安全与磁盘快照
    # -------------------------------------------------------------------------
    def _normalize_rel_path(self, rel_path: str) -> str:
        raw = str(rel_path or "").strip().replace("\\", "/")
        if not raw or raw.startswith("/") or ":" in raw.split("/")[0]:
            raise ReviewError("invalid_path", "只接受工作区内的相对路径 / Only workspace-relative paths are allowed", 400)
        parts = [p for p in raw.split("/") if p and p != "."]
        if not parts or any(p == ".." for p in parts):
            raise ReviewError("invalid_path", "禁止路径穿越 (..) / Path traversal is forbidden", 403)
        return "/".join(parts)

    def _resolve_workspace_file(self, rel_path: str, must_exist: bool = True) -> Tuple[str, Path]:
        norm = self._normalize_rel_path(rel_path)
        cur = self.workspace_dir
        for part in norm.split("/"):
            cur = cur / part
            if cur.is_symlink():
                raise ReviewError("symlink_rejected", "受控审查写入禁止穿过符号链接 / Symlinks are rejected", 403)
        target = (self.workspace_dir / norm).resolve()
        if not is_path_within(target, self.workspace_dir):
            raise ReviewError("outside_workspace", "目标路径超出当前工作区 / Path outside workspace", 403)
        if must_exist and (not target.exists() or not target.is_file()):
            raise ReviewError("file_not_found", f"目标文件不存在: {norm}", 404)
        return norm, target

    def _read_disk_snapshot(self, rel_path: str) -> Tuple[str, Path, bytes, Dict[str, Any]]:
        norm, target = self._resolve_workspace_file(rel_path, must_exist=True)
        raw_bytes = target.read_bytes()
        meta = inspect_raw_bytes(raw_bytes)
        return norm, target, raw_bytes, meta

    def _build_default_policy(
        self,
        *,
        target_path: str,
        content_kind: str,
        template_kind: str,
        base_text: str,
        overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        base_policy: Dict[str, Any] = {
            "template_kind": template_kind,
            "content_kind": content_kind,
            "strict_scope": True,
            "strict_top_level_function_only": False,
            "allowed_objects": None,  # None => follow baseline @AI:EDIT if present, else "*"
            "allow_task_authorization_apply": True,
            "require_per_revision_approval": False,
            "require_tests": False,
            "test_command": [],
            "test_timeout_sec": 60,
            "require_syntax_check_all_languages": False,
            "require_human_for_natural_constraints": False,
            "json_schema_id": "",
            "require_qc_preview": False,
            "qc_metrics_path": "",
            "is_synthetic_fixture": False,
        }
        if content_kind == "json_config":
            parsed = parse_json_strict(base_text)
            inferred_schema = infer_json_schema_id(target_path, parsed["data"]) if parsed["ok"] else None
            if inferred_schema:
                base_policy["json_schema_id"] = inferred_schema
            if inferred_schema == "qc_filter_v1":
                base_policy["require_qc_preview"] = True
                # 自动定位同目录下默认合成 QC CSV（若存在）
                parent = Path(target_path).parent
                for cand_csv in ("qc_metrics_synthetic.csv", "qc_metrics.csv", "metrics.csv"):
                    rel_csv = (parent / cand_csv).as_posix() if str(parent) != "." else cand_csv
                    if (self.workspace_dir / rel_csv).is_file():
                        base_policy["qc_metrics_path"] = rel_csv
                        if "synthetic" in cand_csv.lower():
                            base_policy["is_synthetic_fixture"] = True
                        break
        if overrides:
            for k, v in overrides.items():
                if k in base_policy:
                    base_policy[k] = v
        return base_policy

    # -------------------------------------------------------------------------
    # TaskAuthorization（任务级授权，与逐修订批准分开）
    # -------------------------------------------------------------------------
    def create_task_authorization(
        self,
        *,
        title: str,
        allowed_paths: List[str],
        allowed_objects: Optional[List[str]] = None,
        operation: str = "apply_in_scope",
        policy_id: str = "",
        policy_digest: str = "",
        expires_at: Optional[float] = None,
        max_applies: Optional[int] = None,
        reason: str = "",
        host_actor: str = "human_ui",
    ) -> Dict[str, Any]:
        if operation not in ("observe_only", "propose_only", "apply_in_scope"):
            raise ReviewError("invalid_operation", f"不支持的授权操作类型: {operation}", 400)
        norm_paths = [p if p == "*" else self._normalize_rel_path(p) for p in (allowed_paths or ["*"])]
        if policy_id and not policy_digest:
            pol = self.store.get_policy(policy_id)
            if pol:
                policy_digest = pol["policy_digest"]
        scope = {
            "allowed_paths": norm_paths,
            "allowed_objects": allowed_objects if allowed_objects is not None else ["*"],
            "operation": operation,
        }
        auth = self.store.save_task_authorization(
            title=(title or f"Task Authorization ({operation})").strip(),
            scope=scope,
            policy_id=policy_id,
            policy_digest=policy_digest,
            granted_by=host_actor,
            verified_by_host=True,
            expires_at=expires_at,
            max_applies=max_applies,
            reason=reason,
        )
        self.store.append_history_event(
            target_path=norm_paths[0] if len(norm_paths) == 1 else "*",
            event_type="authorization_granted",
            actor_kind=host_actor,
            source_kind="human" if host_actor == "human_ui" else host_actor,
            verified_by_host=(host_actor == "human_ui"),
            summary_zh=f"已授予任务级授权「{auth['title']}」({operation})",
            summary_en=f"Granted task authorization '{auth['title']}' ({operation})",
            payload={"auth_id": auth["auth_id"], "scope": scope, "policy_id": policy_id},
        )
        return auth

    def revoke_task_authorization(self, auth_id: str, host_actor: str = "human_ui") -> Dict[str, Any]:
        auth = self.store.get_task_authorization(auth_id)
        if not auth:
            raise ReviewError("auth_not_found", f"未找到任务授权: {auth_id}", 404)
        updated = self.store.update_task_authorization_status(auth_id, "revoked")
        self.store.append_history_event(
            target_path="*",
            event_type="authorization_revoked",
            actor_kind=host_actor,
            source_kind="human" if host_actor == "human_ui" else host_actor,
            verified_by_host=(host_actor == "human_ui"),
            summary_zh=f"已撤销任务级授权「{auth['title']}」",
            summary_en=f"Revoked task authorization '{auth['title']}'",
            payload={"auth_id": auth_id},
        )
        return updated  # type: ignore[return-value]

    def list_task_authorizations(self, active_only: bool = False) -> List[Dict[str, Any]]:
        return self.store.list_task_authorizations(active_only=active_only)

    def _evaluate_task_authorization(
        self,
        auth: Optional[Dict[str, Any]],
        *,
        target_path: str,
        modified_objects: List[str],
        policy_digest: str,
    ) -> Dict[str, Any]:
        if not auth:
            return {"present": False, "applicable": False, "operation": "", "reason": "未绑定任务级授权"}
        scope = auth.get("scope") or {}
        op = str(scope.get("operation") or "")
        if not auth.get("verified_by_host"):
            return {"present": True, "applicable": False, "operation": op, "reason": "授权未经宿主验证"}
        if auth.get("status") != "active":
            return {"present": True, "applicable": False, "operation": op, "reason": f"授权状态为 {auth.get('status')}"}
        if auth.get("expires_at") is not None and now_ts() > float(auth["expires_at"]):
            return {"present": True, "applicable": False, "operation": op, "reason": "任务授权已过期"}
        if auth.get("max_applies") is not None and int(auth.get("apply_count", 0)) >= int(auth["max_applies"]):
            return {"present": True, "applicable": False, "operation": op, "reason": "任务授权已达到最大应用次数"}
        if auth.get("policy_digest") and auth["policy_digest"] != policy_digest:
            return {"present": True, "applicable": False, "operation": op, "reason": "有效策略已变更，原任务授权不再适用"}
        allowed_paths = scope.get("allowed_paths") or []
        if "*" not in allowed_paths and target_path not in allowed_paths:
            return {"present": True, "applicable": False, "operation": op, "reason": f"文件 `{target_path}` 不在任务授权路径范围内"}
        allowed_objs = scope.get("allowed_objects") or ["*"]
        if "*" not in allowed_objs:
            allowed_set = set(allowed_objs) | {f"$.{x}" for x in allowed_objs if not str(x).startswith("$.")}
            uncovered = [o for o in modified_objects if o not in allowed_set]
            if uncovered:
                return {
                    "present": True,
                    "applicable": False,
                    "operation": op,
                    "reason": f"修改对象 {', '.join(uncovered)} 超出任务授权范围",
                }
        return {
            "present": True,
            "applicable": True,
            "operation": op,
            "auth_id": auth["auth_id"],
            "title": auth["title"],
            "reason": "任务级授权覆盖当前路径、对象与策略" if op == "apply_in_scope" else f"当前任务授权仅为 {op}",
        }

    # -------------------------------------------------------------------------
    # 创建、导入与修订提案
    # -------------------------------------------------------------------------
    def _build_revision_artifacts(
        self,
        *,
        target_path: str,
        content_kind: str,
        base_text: str,
        base_bytes: bytes,
        base_meta: Dict[str, Any],
        candidate_text: str,
        policy_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        disk_text = candidate_text
        if base_meta.get("newline_style") == "MIXED":
            disk_text = restore_mixed_newlines(base_meta["text"], candidate_text)
        cand_bytes = encode_text_for_snapshot(
            disk_text,
            has_bom=base_meta.get("has_bom", False),
            newline_style=base_meta.get("newline_style", "LF"),
            preserve_exact_newlines=(base_meta.get("newline_style") in ("MIXED", "NONE")),
        )
        base_canonical = ""
        cand_canonical = ""
        if content_kind == "json_config":
            groups, diff_payload = extract_json_change_groups(
                base_text,
                candidate_text,
                target_path,
                schema_id=policy_data.get("json_schema_id") or None,
                allowed_objects=policy_data.get("allowed_objects"),
            )
            base_canonical = diff_payload.get("base_canonical_digest", "")
            cand_canonical = diff_payload.get("candidate_canonical_digest", "")
        else:
            groups, diff_payload = extract_source_change_groups(
                base_text,
                candidate_text,
                target_path,
                allowed_objects=policy_data.get("allowed_objects"),
            )
        return {
            "candidate_bytes": cand_bytes,
            "base_canonical_digest": base_canonical,
            "candidate_canonical_digest": cand_canonical,
            "change_groups": groups,
            "diff_payload": diff_payload,
        }

    def create_proposal(
        self,
        *,
        target_path: str,
        candidate_text: Optional[str] = None,
        field_updates: Optional[Dict[str, Any]] = None,
        title: str = "",
        reason: str = "",
        source_kind: str = "human",
        verified_by_host: bool = True,
        is_demo: bool = False,
        task_auth_id: str = "",
        policy_overrides: Optional[Dict[str, Any]] = None,
        template_kind: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        run_checks_now: bool = True,
        expected_base_digest: Optional[str] = None,
    ) -> Dict[str, Any]:
        """创建新变更提案（支持源码全文候选或 JSON 结构化字段更新）。"""
        norm_path, _target, base_bytes, base_meta = self._read_disk_snapshot(target_path)
        if expected_base_digest is not None:
            actual_base_digest = sha256_bytes(base_bytes)
            if actual_base_digest != expected_base_digest:
                raise ReviewError(
                    "base_digest_mismatch", "工作区基线与提交记录不符 / Workspace baseline digest changed",
                    409, {"expected_base_digest": expected_base_digest, "actual_base_digest": actual_base_digest},
                )
        content_kind = detect_content_kind(norm_path)
        tpl = template_kind or default_template_for_kind(content_kind)
        base_text = base_meta["normalized_text"] if base_meta["encoding_supported"] else ""

        if candidate_text is None:
            if content_kind == "json_config" and isinstance(field_updates, dict) and base_meta["encoding_supported"]:
                try:
                    candidate_text, _ = apply_json_field_updates(base_text, field_updates)
                except ValueError as err:
                    raise ReviewError("invalid_json_update", str(err), 400) from err
            else:
                raise ReviewError("missing_candidate", "必须提供 candidate_text 或 JSON field_updates", 400)

        if not isinstance(candidate_text, str):
            raise ReviewError("invalid_candidate", "candidate_text 必须是字符串", 400)

        # 验证任务授权 ID（若提供）
        if task_auth_id:
            if self.store.get_task_authorization(task_auth_id) is None:
                raise ReviewError("auth_not_found", f"指定的任务授权不存在: {task_auth_id}", 404)

        policy_data = self._build_default_policy(
            target_path=norm_path,
            content_kind=content_kind,
            template_kind=tpl,
            base_text=base_text,
            overrides=policy_overrides,
        )
        policy_rec = self.store.save_policy(
            target_path=norm_path,
            template_kind=tpl,
            policy_data=policy_data,
            version=1,
        )

        rev_art = self._build_revision_artifacts(
            target_path=norm_path,
            content_kind=content_kind,
            base_text=base_text,
            base_bytes=base_bytes,
            base_meta=base_meta,
            candidate_text=candidate_text,
            policy_data=policy_data,
        )

        base_snap = self.store.save_snapshot(
            norm_path,
            content_kind,
            base_bytes,
            canonical_digest_val=rev_art["base_canonical_digest"],
            encoding=base_meta["encoding"],
            has_bom=base_meta["has_bom"],
            newline_style=base_meta["newline_style"],
            has_trailing_newline=base_meta["has_trailing_newline"],
        )
        cand_snap = self.store.save_snapshot(
            norm_path,
            content_kind,
            rev_art["candidate_bytes"],
            canonical_digest_val=rev_art["candidate_canonical_digest"],
            encoding=base_meta["encoding"],
            has_bom=base_meta["has_bom"],
            newline_style=base_meta["newline_style"],
            has_trailing_newline=base_meta["has_trailing_newline"],
        )

        proposal_id = f"prop_{uuid.uuid4().hex[:12]}"
        selected_groups = [g["group_id"] for g in rev_art["change_groups"]]
        binding = compute_binding_digest(
            proposal_id=proposal_id,
            revision=1,
            target_path=norm_path,
            base_digest=base_snap["byte_digest"],
            candidate_digest=cand_snap["byte_digest"],
            candidate_canonical_digest=cand_snap["canonical_digest"],
            policy_id=policy_rec["policy_id"],
            policy_digest=policy_rec["policy_digest"],
            checker_versions={},
            required_evidence_digest="",
        )

        self.store.create_proposal_record(
            proposal_id=proposal_id,
            target_path=norm_path,
            content_kind=content_kind,
            template_kind=tpl,
            title=(title or f"Review {Path(norm_path).name}").strip(),
            reason=(reason or "").strip(),
            source_kind=source_kind,
            verified_by_host=verified_by_host,
            is_demo=is_demo or (source_kind == "demo_simulator"),
            task_auth_id=task_auth_id,
            policy_id=policy_rec["policy_id"],
            metadata=metadata or {},
        )
        self.store.save_proposal_revision(
            proposal_id=proposal_id,
            revision=1,
            base_snapshot_id=base_snap["snapshot_id"],
            base_digest=base_snap["byte_digest"],
            base_canonical_digest=base_snap["canonical_digest"],
            candidate_snapshot_id=cand_snap["snapshot_id"],
            candidate_digest=cand_snap["byte_digest"],
            candidate_canonical_digest=cand_snap["canonical_digest"],
            policy_id=policy_rec["policy_id"],
            policy_digest=policy_rec["policy_digest"],
            selected_groups=selected_groups,
            change_groups=rev_art["change_groups"],
            diff_payload=rev_art["diff_payload"],
            required_evidence_ids=[],
            required_evidence_digest="",
            checker_versions={},
            binding_digest=binding,
            parent_revision=None,
            mutation_note="Initial proposal",
        )
        self.store.append_history_event(
            target_path=norm_path,
            proposal_id=proposal_id,
            revision=1,
            event_type="proposal_created",
            actor_kind=source_kind,
            source_kind=source_kind,
            verified_by_host=verified_by_host,
            summary_zh=f"创建变更提案 `{proposal_id}` (rev 1)：{norm_path}",
            summary_en=f"Created proposal `{proposal_id}` (rev 1) for {norm_path}",
            payload={
                "source_kind": source_kind,
                "base_digest": base_snap["byte_digest"],
                "candidate_digest": cand_snap["byte_digest"],
            },
        )

        if run_checks_now:
            return self.run_checks(proposal_id)
        return self.get_proposal_detail(proposal_id)

    @staticmethod
    def _validate_versioned_import(payload: Dict[str, Any]) -> None:
        required = {"protocol_version", "target_path", "base_digest", "candidate_text"}
        optional = {"source", "title", "reason"}
        missing = sorted(required - payload.keys())
        unknown = sorted(payload.keys() - required - optional)
        if missing or unknown:
            raise ReviewError("invalid_fields", "Invalid proposal fields / 提案字段无效",
                              details={"missing": missing, "unknown": unknown})
        if type(payload["protocol_version"]) is not int or payload["protocol_version"] != 1:
            raise ReviewError("unsupported_protocol", "Expected protocol_version 1 / 需要协议版本 1")
        for key, value in payload.items():
            if key == "protocol_version":
                continue
            if not isinstance(value, str):
                raise ReviewError("invalid_field_type", f"{key} must be a string / 需要字符串")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as err:
                raise ReviewError("invalid_input", f"{key} contains invalid Unicode / 包含无效字符") from err
        if not payload["target_path"].strip() or "\x00" in payload["target_path"]:
            raise ReviewError("invalid_path", "Invalid target path / 目标路径无效")
        if not re.fullmatch(r"[0-9a-f]{64}", payload["base_digest"]):
            raise ReviewError("invalid_base_digest", "Expected a lowercase SHA-256 digest / 需要小写 SHA-256 摘要")

    def import_untrusted_proposal(
        self, payload: Dict[str, Any], *, require_versioned: bool = False, via_mcp: bool = False,
    ) -> Dict[str, Any]:
        """
        导入外部提案 JSON（计划书第 6.3 节）：
        - 忽略外部 JSON 声称的 approved / passed / verified_by_host / task_authorization / check_results
        - 来源一律标记为 imported 或 external_unknown 且 verified_by_host=False
        - 由宿主重新基于磁盘真实基线执行检查
        """
        if not isinstance(payload, dict):
            raise ReviewError("invalid_import", "Expected a JSON object / 需要 JSON 对象")
        expected_base_digest = None
        if require_versioned or "protocol_version" in payload:
            self._validate_versioned_import(payload)
            expected_base_digest = payload["base_digest"]
        target_path = str(payload.get("target") or payload.get("target_path") or "").strip()
        if not target_path:
            raise ReviewError("invalid_import", "导入提案缺少 target / target_path", 400)
        cand_text = payload.get("candidate_text")
        field_updates = payload.get("field_updates") if isinstance(payload.get("field_updates"), dict) else None
        claimed_source = payload.get("source")
        ext_meta = {
            "imported_payload": True,
            "claimed_source_unverified": claimed_source,
            "stripped_untrusted_fields": [
                k for k in ("approved", "passed", "task_authorization", "task_auth_id", "check_results", "verified_by_host", "actor")
                if k in payload
            ],
        }
        # The transport is independent of (and never promotes) the claimed author.
        if via_mcp:
            ext_meta["transport"] = "mcp"
        return self.create_proposal(
            target_path=target_path,
            candidate_text=cand_text if isinstance(cand_text, str) else None,
            field_updates=field_updates,
            title=str(payload.get("title") or f"Imported: {Path(target_path).name}"),
            reason=str(payload.get("reason") or ""),
            source_kind="imported" if claimed_source else "external_unknown",
            verified_by_host=False,
            is_demo=False,
            task_auth_id="",  # 绝不导入外部授权！
            metadata=ext_meta,
            run_checks_now=True,
            expected_base_digest=expected_base_digest,
        )

    def revise_proposal(
        self,
        proposal_id: str,
        *,
        candidate_text: Optional[str] = None,
        field_updates: Optional[Dict[str, Any]] = None,
        selected_group_ids: Optional[List[str]] = None,
        restore_protected: bool = False,
        rebase_on_disk: bool = False,
        rebase_resolution: Optional[Dict[str, Any]] = None,
        mutation_note: str = "",
        recheck: bool = False,
        allow_split_dependent: bool = False,
    ) -> Dict[str, Any]:
        """
        对提案生成新修订 (revision + 1)：
        - 支持修改候选全文、JSON 字段更新、部分接受修改组、恢复保护区、以及基于当前磁盘重建基线
        - 任何候选变更都会产生新的 candidate_digest 和 binding_digest，旧批准与旧检查结果自动失效（A05）
        """
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        cur_rev = self.store.get_proposal_revision(proposal_id, prop["current_revision"])
        if not cur_rev:
            raise ReviewError("revision_not_found", "未找到当前提案修订", 404)
        policy_rec = self.store.get_policy(prop["policy_id"])
        if not policy_rec:
            raise ReviewError("policy_not_found", "未找到有效策略", 404)
        policy_data = policy_rec["policy"]

        norm_path = prop["target_path"]
        content_kind = prop["content_kind"]

        if rebase_resolution is not None and not rebase_on_disk:
            raise ReviewError("invalid_rebase", "冲突选择仅适用于重建提案 / Resolution requires rebase")
        if rebase_on_disk and (restore_protected or selected_group_ids is not None
                               or field_updates is not None or candidate_text is not None):
            raise ReviewError("invalid_rebase", "请单独重建提案 / Rebase separately from editing the proposal")
        base_bytes = self.store.read_snapshot_bytes(cur_rev["base_snapshot_id"])
        if base_bytes is None:
            raise ReviewError("snapshot_missing", "基线快照文件丢失，无法修订", 500)
        base_meta = inspect_raw_bytes(base_bytes)
        base_text = base_meta["normalized_text"] if base_meta["encoding_supported"] else ""

        prev_cand_bytes = self.store.read_snapshot_bytes(cur_rev["candidate_snapshot_id"])
        if prev_cand_bytes is None:
            raise ReviewError("snapshot_missing", "候选快照文件丢失", 500)
        prev_cand_meta = inspect_raw_bytes(prev_cand_bytes)
        prev_cand_text = prev_cand_meta["normalized_text"] if prev_cand_meta["encoding_supported"] else ""

        note = mutation_note
        if restore_protected:
            keep_ids = [
                g["group_id"] for g in cur_rev["change_groups"]
                if not g.get("touches_protected") and not g.get("touches_protocol_marker")
            ]
            selected_group_ids = keep_ids
            note = note or "恢复受保护区块 (@AI:LOCK / @AI:CONSTRAINT)"

        if selected_group_ids is not None:
            if content_kind == "json_config":
                new_cand_text = compose_json_from_selected_groups(
                    base_text, cur_rev["change_groups"], selected_group_ids
                )
            else:
                try:
                    new_cand_text, _ = compose_source_from_selected_groups(
                        base_text,
                        prev_cand_text,
                        cur_rev["change_groups"],
                        selected_group_ids,
                        allow_split_dependent=allow_split_dependent,
                    )
                except ValueError as err:
                    raise ReviewError("dependent_groups_conflict", str(err), 400) from err
            note = note or f"部分接受修改组 ({len(selected_group_ids)}/{len(cur_rev['change_groups'])})"
        elif candidate_text is not None:
            new_cand_text = candidate_text
            note = note or "更新候选内容"
        elif field_updates is not None and content_kind == "json_config":
            try:
                # 在当前候选 JSON 基础上应用字段更新（若候选非法则回退基线）
                source_json_text = prev_cand_text if parse_json_strict(prev_cand_text)["ok"] else base_text
                new_cand_text, _ = apply_json_field_updates(source_json_text, field_updates)
            except ValueError as err:
                raise ReviewError("invalid_json_update", str(err), 400) from err
            note = note or f"结构化更新 JSON 字段: {', '.join(field_updates.keys())}"
        elif rebase_on_disk:
            old_meta = base_meta
            _, _, base_bytes, base_meta = self._read_disk_snapshot(norm_path)
            if not all(m["encoding_supported"] for m in (old_meta, base_meta, prev_cand_meta)):
                raise ReviewError("unsupported_encoding", "无法合并无效 UTF-8 文档 / Cannot merge invalid UTF-8", 422)
            # Bind per-conflict selections to both the revision and the exact disk bytes.
            merge_id = canonical_digest([proposal_id, cur_rev["binding_digest"], base_meta["byte_digest"]])
            choices = []
            if rebase_resolution is not None:
                if not isinstance(rebase_resolution, dict) or rebase_resolution.get("merge_id") != merge_id:
                    raise ReviewError("stale_rebase", "磁盘或提案已更新，请重新合并 / Disk or proposal changed. Merge again.", 409)
                choices = rebase_resolution.get("choices")
                if not isinstance(choices, list) or any(side not in ("disk", "candidate") for side in choices):
                    raise ReviewError("invalid_rebase", "冲突选项无效 / Invalid conflict choices")
            base_text = base_meta["normalized_text"]
            try:
                new_cand_text, conflicts = merge_revision(
                    old_meta["normalized_text"], base_text, prev_cand_meta["normalized_text"],
                    json_config=content_kind == "json_config", choices=choices,
                )
            except ValueError as err:
                raise ReviewError("invalid_rebase", str(err), 422) from err
            if new_cand_text is None:
                raise ReviewError(
                    "rebase_conflict", "请选择每处冲突要保留的版本 / Resolve each overlap before rebasing", 409,
                    {"merge_id": merge_id, "conflicts": conflicts},
                )
            note = note or f"基于最新磁盘合并提案（手动解决 {len(conflicts)} 处冲突）"
        else:
            raise ReviewError("missing_revision_input", "请提供 candidate_text、field_updates 或 selected_group_ids", 400)

        rev_art = self._build_revision_artifacts(
            target_path=norm_path,
            content_kind=content_kind,
            base_text=base_text,
            base_bytes=base_bytes,
            base_meta=base_meta,
            candidate_text=new_cand_text,
            policy_data=policy_data,
        )

        if rebase_on_disk:
            base_snap = self.store.save_snapshot(
                norm_path,
                content_kind,
                base_bytes,
                canonical_digest_val=rev_art["base_canonical_digest"],
                encoding=base_meta["encoding"],
                has_bom=base_meta["has_bom"],
                newline_style=base_meta["newline_style"],
                has_trailing_newline=base_meta["has_trailing_newline"],
            )
            base_snap_id = base_snap["snapshot_id"]
            base_digest = base_snap["byte_digest"]
            base_canon = base_snap["canonical_digest"]
        else:
            base_snap_id = cur_rev["base_snapshot_id"]
            base_digest = cur_rev["base_digest"]
            base_canon = cur_rev["base_canonical_digest"]

        cand_snap = self.store.save_snapshot(
            norm_path,
            content_kind,
            rev_art["candidate_bytes"],
            canonical_digest_val=rev_art["candidate_canonical_digest"],
            encoding=base_meta["encoding"],
            has_bom=base_meta["has_bom"],
            newline_style=base_meta["newline_style"],
            has_trailing_newline=base_meta["has_trailing_newline"],
        )

        next_rev = int(prop["current_revision"]) + 1
        new_selected = [g["group_id"] for g in rev_art["change_groups"]]
        binding = compute_binding_digest(
            proposal_id=proposal_id,
            revision=next_rev,
            target_path=norm_path,
            base_digest=base_digest,
            candidate_digest=cand_snap["byte_digest"],
            candidate_canonical_digest=cand_snap["canonical_digest"],
            policy_id=policy_rec["policy_id"],
            policy_digest=policy_rec["policy_digest"],
            checker_versions={},
            required_evidence_digest="",
        )

        self.store.save_proposal_revision(
            proposal_id=proposal_id,
            revision=next_rev,
            base_snapshot_id=base_snap_id,
            base_digest=base_digest,
            base_canonical_digest=base_canon,
            candidate_snapshot_id=cand_snap["snapshot_id"],
            candidate_digest=cand_snap["byte_digest"],
            candidate_canonical_digest=cand_snap["canonical_digest"],
            policy_id=policy_rec["policy_id"],
            policy_digest=policy_rec["policy_digest"],
            selected_groups=new_selected,
            change_groups=rev_art["change_groups"],
            diff_payload=rev_art["diff_payload"],
            required_evidence_ids=[],
            required_evidence_digest="",
            checker_versions={},
            binding_digest=binding,
            parent_revision=cur_rev["revision"],
            mutation_note=note,
        )
        # 任何新修订回到 draft 状态，等待重新检查（不沿用旧绿色状态！）
        self.store.update_proposal_fields(proposal_id, status="draft")
        self.store.append_history_event(
            target_path=norm_path,
            proposal_id=proposal_id,
            revision=next_rev,
            event_type="proposal_revised",
            actor_kind="human_ui",
            source_kind="human",
            verified_by_host=True,
            summary_zh=f"提案 `{proposal_id}` 生成新修订 rev {next_rev}：{note}（旧检查与批准已失效）",
            summary_en=f"Proposal `{proposal_id}` revised to rev {next_rev}: {note} (prior checks/approvals invalidated)",
            payload={
                "parent_revision": cur_rev["revision"],
                "candidate_digest": cand_snap["byte_digest"],
                "note": note,
            },
        )
        if recheck:
            return self.run_checks(proposal_id)
        return self.get_proposal_detail(proposal_id)

    def update_proposal_policy(
        self,
        proposal_id: str,
        policy_patch: Dict[str, Any],
        *,
        template_kind: Optional[str] = None,
    ) -> Dict[str, Any]:
        """更新提案有效策略（A07）：产生新 policy_digest，使旧策略下的审查与批准自动失效。"""
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        old_pol = self.store.get_policy(prop["policy_id"])
        if not old_pol:
            raise ReviewError("policy_not_found", "未找到原策略", 404)
        merged = copy.deepcopy(old_pol["policy"])
        for k, v in (policy_patch or {}).items():
            merged[k] = v
        tpl = template_kind or merged.get("template_kind") or prop["template_kind"]
        merged["template_kind"] = tpl
        new_pol = self.store.save_policy(
            target_path=prop["target_path"],
            template_kind=tpl,
            policy_data=merged,
            version=int(old_pol["version"]) + 1,
        )
        self.store.update_proposal_fields(proposal_id, policy_id=new_pol["policy_id"], template_kind=tpl)
        self.store.append_history_event(
            target_path=prop["target_path"],
            proposal_id=proposal_id,
            revision=prop["current_revision"],
            event_type="policy_updated",
            actor_kind="human_ui",
            source_kind="human",
            verified_by_host=True,
            summary_zh=f"策略已更新至 v{new_pol['version']}，需重新执行检查并核验授权",
            summary_en=f"Policy updated to v{new_pol['version']}; re-check required",
            payload={
                "old_policy_id": old_pol["policy_id"],
                "new_policy_id": new_pol["policy_id"],
                "new_policy_digest": new_pol["policy_digest"],
                "patch": policy_patch,
            },
        )
        return self.get_proposal_detail(proposal_id)

    def attach_task_authorization(self, proposal_id: str, task_auth_id: str) -> Dict[str, Any]:
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        if task_auth_id and self.store.get_task_authorization(task_auth_id) is None:
            raise ReviewError("auth_not_found", f"未找到任务授权: {task_auth_id}", 404)
        self.store.update_proposal_fields(proposal_id, task_auth_id=task_auth_id)
        return self.get_proposal_detail(proposal_id)

    # -------------------------------------------------------------------------
    # 运行检查与计算 QC 结果证据
    # -------------------------------------------------------------------------
    def run_checks(self, proposal_id: str, *, run_tests: bool = False) -> Dict[str, Any]:
        """对持久化候选执行适用检查，重新绑定策略/检查器版本与当前有效证据。"""
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        rev = self.store.get_proposal_revision(proposal_id, prop["current_revision"])
        if not rev:
            raise ReviewError("revision_not_found", "未找到当前修订", 404)
        policy_rec = self.store.get_policy(prop["policy_id"])
        if not policy_rec:
            raise ReviewError("policy_not_found", "未找到策略", 404)
        policy_data = policy_rec["policy"]

        base_bytes = self.store.read_snapshot_bytes(rev["base_snapshot_id"])
        cand_bytes = self.store.read_snapshot_bytes(rev["candidate_snapshot_id"])
        if base_bytes is None or cand_bytes is None:
            raise ReviewError("snapshot_missing", "提案快照文件缺失，无法执行检查", 500)

        base_meta = inspect_raw_bytes(base_bytes)
        cand_meta = inspect_raw_bytes(cand_bytes)
        base_text = base_meta["normalized_text"] if base_meta["encoding_supported"] else ""
        cand_text = cand_meta["normalized_text"] if cand_meta["encoding_supported"] else ""

        previous_checks = self.store.list_check_results(proposal_id, rev["revision"])
        previous_test = next((c for c in previous_checks if c["checker_id"] == "project_tests"), None)
        # 重新基于当前有效策略计算修改组范围标记（例如策略允许范围刚被修改）
        if prop["content_kind"] == "json_config":
            groups, diff_payload = extract_json_change_groups(
                base_text,
                cand_text,
                prop["target_path"],
                schema_id=policy_data.get("json_schema_id") or None,
                allowed_objects=policy_data.get("allowed_objects"),
            )
            checks = run_json_checks(
                base_text=base_text,
                candidate_text=cand_text,
                filename=prop["target_path"],
                candidate_digest=rev["candidate_digest"],
                policy=policy_data,
                base_snap_meta=base_meta,
                change_groups=groups,
            )
        else:
            groups, diff_payload = extract_source_change_groups(
                base_text,
                cand_text,
                prop["target_path"],
                allowed_objects=policy_data.get("allowed_objects"),
            )
            checks = run_source_checks(
                base_text=base_text,
                candidate_text=cand_text,
                filename=prop["target_path"],
                candidate_digest=rev["candidate_digest"],
                policy=policy_data,
                base_snap_meta=base_meta,
                change_groups=groups,
                workspace_dir=self.workspace_dir,
                run_tests=run_tests,
                candidate_bytes=cand_bytes,
                omit_paths=(self.store.root_dir,),
            )
            project_test = next(c for c in checks if c["checker_id"] == "project_tests")
            if project_test["status"] == "NOT_RUN":
                if _project_tests_stale(prop, rev, previous_checks):
                    raise ReviewError(
                        "project_tests_stale",
                        "请配置并运行候选版本的项目测试 / Configure and run project tests on the candidate",
                        409,
                    )
                if previous_test and previous_test["status"] != "NOT_RUN" and rev["policy_id"] == policy_rec["policy_id"]:
                    # A static refresh did not produce new project-test evidence.
                    checks[checks.index(project_test)] = previous_test
            else:
                project_test["check_id"] = f"chk_{uuid.uuid4().hex}"

        valid_ev = self._get_matching_valid_evidence(prop, rev, policy_data)
        req_ev_ids = [e["evidence_id"] for e in valid_ev]
        req_ev_digest = _evidence_binding_digest(valid_ev)
        new_binding = _checked_binding(
            prop["target_path"], rev, policy_rec, checks, req_ev_digest,
        )
        pass_cnt = sum(1 for c in checks if c["status"] == "PASS")
        fail_cnt = sum(1 for c in checks if c["status"] in ("FAIL", "ERROR"))
        history_payload = {
            "policy_digest": policy_rec["policy_digest"], "binding_digest": new_binding,
            "statuses": {c["checker_id"]: c["status"] for c in checks},
        }
        if previous_test and previous_test["status"] != "NOT_RUN" and previous_test not in checks:
            history_payload["superseded_project_test"] = previous_test
        history_event = dict(
            target_path=prop["target_path"], proposal_id=proposal_id, revision=rev["revision"],
            event_type="checks_run", actor_kind="system", source_kind="host_checker", verified_by_host=True,
            summary_zh=f"已执行 {len(checks)} 项检查（通过 {pass_cnt}，失败/错误 {fail_cnt}）",
            summary_en=f"Executed {len(checks)} check(s) (pass={pass_cnt}, fail/error={fail_cnt})",
            payload=history_payload,
        )
        try:
            with _get_resource_lock(self.workspace_dir / prop["target_path"]):
                self.store.replace_check_results(proposal_id, rev["revision"], checks, checked_revision={
                    "previous_binding": rev["binding_digest"],
                    "policy_id": policy_rec["policy_id"], "policy_digest": policy_rec["policy_digest"],
                    "selected_groups": [g["group_id"] for g in groups], "change_groups": groups,
                    "diff_payload": diff_payload, "required_evidence_ids": req_ev_ids,
                    "required_evidence_digest": req_ev_digest,
                    "checker_versions": {c["checker_id"]: c["checker_version"] for c in checks},
                    "binding_digest": new_binding, "history_event": history_event,
                })
        except ReviewStateChanged as err:
            raise ReviewError("review_changed", "审查内容已变化，请重试 / Review changed while checks ran", 409) from err

        return self.get_proposal_detail(proposal_id)

    def compute_proposal_qc_preview(
        self,
        proposal_id: str,
        *,
        metrics_csv_path: Optional[str] = None,
        baseline_csv_path: Optional[str] = None,
        is_synthetic_fixture: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """为 JSON 参数提案计算只读确定性 QC 预览并将不可变结果证据绑定到当前修订。"""
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        if prop["content_kind"] != "json_config":
            raise ReviewError("unsupported_preview", "QC 参数预览仅适用于 JSON 参数提案", 400)
        rev = self.store.get_proposal_revision(proposal_id, prop["current_revision"])
        if not rev:
            raise ReviewError("revision_not_found", "未找到当前修订", 404)
        policy_rec = self.store.get_policy(prop["policy_id"])
        policy_data = policy_rec["policy"] if policy_rec else {}

        csv_rel_raw = (metrics_csv_path or policy_data.get("qc_metrics_path") or "").strip()
        if not csv_rel_raw:
            raise ReviewError("missing_metrics_csv", "请指定只读 QC 指标 CSV 路径 (metrics_csv_path)", 400)
        csv_rel, csv_full = self._resolve_workspace_file(csv_rel_raw, must_exist=True)

        base_csv_full: Optional[Path] = None
        base_csv_rel = ""
        if baseline_csv_path:
            base_csv_rel, base_csv_full = self._resolve_workspace_file(baseline_csv_path, must_exist=True)

        base_bytes = self.store.read_snapshot_bytes(rev["base_snapshot_id"])
        cand_bytes = self.store.read_snapshot_bytes(rev["candidate_snapshot_id"])
        if base_bytes is None or cand_bytes is None:
            raise ReviewError("snapshot_missing", "提案快照缺失", 500)

        base_parsed = parse_json_strict(inspect_raw_bytes(base_bytes)["normalized_text"])
        cand_parsed = parse_json_strict(inspect_raw_bytes(cand_bytes)["normalized_text"])
        if not base_parsed["ok"]:
            raise ReviewError("invalid_baseline_json", f"基线 JSON 无法解析：{base_parsed['error']}", 400)
        if not cand_parsed["ok"]:
            raise ReviewError("invalid_candidate_json", f"候选 JSON 无法解析：{cand_parsed['error']}", 400)

        synth_flag = (
            bool(is_synthetic_fixture)
            if is_synthetic_fixture is not None
            else bool(policy_data.get("is_synthetic_fixture") or "synthetic" in csv_rel.lower())
        )

        preview = compute_qc_preview(
            csv_path=csv_full,
            baseline_config=base_parsed["data"],
            candidate_config=cand_parsed["data"],
            csv_rel_path=csv_rel,
            baseline_csv_path=base_csv_full,
            baseline_csv_rel_path=base_csv_rel,
            is_synthetic_fixture=synth_flag,
        )
        reference = compare_reference(preview)
        if reference:
            preview["reference_check"] = reference
            if reference["metrics_match"] and synth_flag:
                synth_flag = False
                preview.update(is_synthetic_fixture=False, fixture_notice_zh="10x Genomics 公开 PBMC3K 指标。",
                               fixture_notice_en="Public 10x Genomics PBMC3K metrics.")
            if reference["status"] == "REFERENCE_UNAVAILABLE":
                preview.update(ok=False, approvable=False, error_code="pbmc_reference_unavailable",
                               error="PBMC3K 的 R 参考清单缺失或文件摘要不符 / R reference missing or changed")
            elif reference["status"] == "MISMATCH":
                preview.update(ok=False, approvable=False, error_code="pbmc_reference_mismatch",
                               error="细胞清单与独立 R 结果不符 / Cell membership differs from the R reference")

        # 即便预览被缺失值或输入错误阻断，也持久化证据记录，但不标记为 approvable
        summary = {
            "ok": preview["ok"],
            "approvable": preview.get("approvable", False),
            "error_code": preview.get("error_code", ""),
            "error": preview.get("error", ""),
            "baseline_input_path": preview.get("baseline_input_path", ""),
            "baseline_input_digest": preview.get("baseline_input_digest", ""),
            "totals": preview.get("totals", {}),
            "universe": preview.get("universe", {}),
            "rules_spec": preview.get("rules_spec", {}),
            "facts": preview.get("facts", {}),
        }
        if reference:
            summary["reference_check"] = reference

        ev = self.store.save_evidence(
            proposal_id=proposal_id,
            revision=rev["revision"],
            evidence_type="qc_preview",
            source_kind="deterministic_calculator",
            verified_by_host=True,
            is_synthetic=synth_flag,
            input_path=csv_rel,
            input_digest=preview.get("input_digest", ""),
            baseline_config_digest=rev["base_canonical_digest"] or canonical_digest(base_parsed["data"]),
            candidate_config_digest=rev["candidate_canonical_digest"] or canonical_digest(cand_parsed["data"]),
            calculator_name=CALCULATOR_NAME,
            calculator_version=CALCULATOR_VERSION,
            artifact_payload=preview,
            summary=summary,
        )

        # 若政策尚未绑定此 CSV，记住路径但不破坏原 policy_digest（仅当要求预览时把证据绑定进当前修订）
        if preview.get("ok") and preview.get("approvable"):
            req_ids = [ev["evidence_id"]]
            req_ev_digest = _evidence_binding_digest([ev])
            new_binding = compute_binding_digest(
                proposal_id=proposal_id,
                revision=rev["revision"],
                target_path=prop["target_path"],
                base_digest=rev["base_digest"],
                candidate_digest=rev["candidate_digest"],
                candidate_canonical_digest=rev["candidate_canonical_digest"],
                policy_id=rev["policy_id"],
                policy_digest=rev["policy_digest"],
                checker_versions=rev["checker_versions"],
                required_evidence_digest=req_ev_digest,
            )
            self.store.update_revision_bindings(
                proposal_id,
                rev["revision"],
                required_evidence_ids=req_ids,
                required_evidence_digest=req_ev_digest,
                binding_digest=new_binding,
            )

        totals = preview.get("totals") or {}
        if preview["ok"]:
            sum_zh = (
                f"已计算 QC 预览 ({csv_rel})：基线保留 {totals.get('baseline_retained_count', 0)}，"
                f"候选保留 {totals.get('candidate_retained_count', 0)}，"
                f"新增排除 {totals.get('newly_excluded_count', 0)}，新增保留 {totals.get('newly_retained_count', 0)}"
                f"（仅预览计算，尚未应用配置且未运行外部分析）"
            )
            sum_en = (
                f"Computed QC preview ({csv_rel}): base={totals.get('baseline_retained_count', 0)}, "
                f"cand={totals.get('candidate_retained_count', 0)}, "
                f"newly_excluded={totals.get('newly_excluded_count', 0)}, "
                f"newly_retained={totals.get('newly_retained_count', 0)} (preview only; config not applied)"
            )
        else:
            sum_zh = f"QC 预览未通过 ({csv_rel})：{preview.get('error', '')}"
            sum_en = f"QC preview failed ({csv_rel}): {preview.get('error', '')}"

        self.store.append_history_event(
            target_path=prop["target_path"],
            proposal_id=proposal_id,
            revision=rev["revision"],
            event_type="preview_computed",
            actor_kind="system",
            source_kind="deterministic_calculator",
            verified_by_host=True,
            summary_zh=sum_zh,
            summary_en=sum_en,
            payload={
                "evidence_id": ev["evidence_id"],
                "input_path": csv_rel,
                "input_digest": ev["input_digest"],
                "ok": preview["ok"],
                "approvable": preview.get("approvable", False),
                "totals": totals,
            },
        )

        # 生成确定性规则观察提示（明确标为 source_kind="rule"，绝不冒充模型调用）
        if preview["ok"]:
            facts = [
                {
                    "text": f"输入表 {csv_rel} 共评估 {totals.get('total_evaluated', 0)} 条完整记录（无抽样，原表只读）",
                    "evidence_id": ev["evidence_id"],
                },
                {
                    "text": f"精确集合变化：基线 A={totals.get('baseline_retained_count', 0)}，候选 B={totals.get('candidate_retained_count', 0)}，新增排除 A\\B={totals.get('newly_excluded_count', 0)}，新增保留 B\\A={totals.get('newly_retained_count', 0)}",
                    "evidence_id": ev["evidence_id"],
                },
            ]
            if totals.get("same_count_different_objects"):
                facts.append({
                    "text": "注意：前后保留总数相同，但保留对象集合发生了替换（仅看总数会漏掉此次变化）",
                    "evidence_id": ev["evidence_id"],
                })
            self.store.save_observation(
                proposal_id=proposal_id,
                revision=rev["revision"],
                target_path=prop["target_path"],
                source_kind="rule",
                verified_by_host=True,
                facts=facts,
                interpretation="确定性规则预览仅说明在当前显式阈值与缺失策略下的精确对象筛选结果；保留数增减不等价于生物学质量高低。",
                uncertainties=[
                    "当前未运行真实下游单细胞分析，实际生物学影响需由研究者结合领域知识判断。",
                    "此记录来自确定性规则计算 (source=rule)，未调用外部大模型。",
                ],
                suggestions=[],
            )

        return {
            "ok": preview["ok"],
            "evidence": ev,
            "preview": preview,
            "proposal": self.get_proposal_detail(proposal_id),
        }

    # -------------------------------------------------------------------------
    # 证据有效性动态核验 (A08 / A22 / A25)
    # -------------------------------------------------------------------------
    def _evaluate_single_evidence(
        self,
        ev: Dict[str, Any],
        *,
        rev: Dict[str, Any],
        policy_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        reasons: List[str] = []
        status = "VALID"

        if not ev.get("artifact_available"):
            status = "MISSING"
            reasons.append(f"证据产物文件不可用 ({ev.get('artifact_error') or 'missing'})")
        else:
            # 1. 校验关联的输入文件是否仍在磁盘且摘要匹配
            summary = ev.get("summary") or {}
            inputs = {ev.get("input_path"): ev.get("input_digest")}
            if summary.get("baseline_input_path"):
                inputs[summary["baseline_input_path"]] = summary["baseline_input_digest"]
            for input_path, expected_digest in inputs.items():
                if not input_path:
                    continue
                try:
                    _, inp_full = self._resolve_workspace_file(input_path, must_exist=True)
                    actual_inp_digest = sha256_bytes(inp_full.read_bytes())
                    if expected_digest and actual_inp_digest != expected_digest:
                        if status != "MISSING":
                            status = "STALE"
                        reasons.append(f"输入指标文件 `{input_path}` 已变化，此预览对应旧输入快照")
                except (ReviewError, OSError):
                    status = "MISSING"
                    reasons.append(f"无法读取输入文件 `{input_path}`")

            # 2. 校验基线与候选配置摘要是否匹配当前修订
            cur_base_cmp = rev["base_canonical_digest"] or rev["base_digest"]
            cur_cand_cmp = rev["candidate_canonical_digest"] or rev["candidate_digest"]
            if ev.get("baseline_config_digest") and ev["baseline_config_digest"] != cur_base_cmp:
                status = "STALE"
                reasons.append("此证据对应旧基线配置")
            if ev.get("candidate_config_digest") and ev["candidate_config_digest"] != cur_cand_cmp:
                status = "STALE"
                reasons.append("所需预览对应旧参数版本（候选配置已变化）")

            # 3. 校验预览本身是否可批准（例如 missing_policy=error 遇到缺失值）
            if status == "VALID" and ev.get("evidence_type") == "qc_preview":
                if not summary.get("ok") or not summary.get("approvable"):
                    status = "INVALID"
                    reasons.append(summary.get("error") or "预览未通过校验，不可用于批准")
                elif ev.get("calculator_version") != CALCULATOR_VERSION:
                    status = "STALE"
                    reasons.append("QC 计算规则已更新，请重新计算预览")
                elif (summary.get("reference_check", {}).get("status") == "VERIFIED"
                      and not reference_is_current(summary["reference_check"])):
                    status = "STALE"
                    reasons.append("独立 R 参考清单已变化或无法读取 / Independent R reference changed or missing")

            # 4. 如果策略指定了不同的 qc_metrics_path
            pol_csv = (policy_data.get("qc_metrics_path") or "").strip()
            if status == "VALID" and ev.get("evidence_type") == "qc_preview" and pol_csv and ev.get("input_path") != pol_csv:
                status = "STALE"
                reasons.append(f"当前策略指向指标文件 `{pol_csv}`，而此预览基于 `{ev.get('input_path')}`")

        out = dict(ev)
        out["validity_status"] = status
        out["validity_label"] = EVIDENCE_STATUS_LABELS.get(status, {"zh": status, "en": status})
        out["validity_reasons"] = reasons
        return out

    def _get_matching_valid_evidence(
        self,
        prop: Dict[str, Any],
        rev: Dict[str, Any],
        policy_data: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        all_ev = self.store.list_evidence(proposal_id=prop["proposal_id"], include_artifact=False)
        valid = []
        for ev in all_ev:
            ev_eval = self._evaluate_single_evidence(ev, rev=rev, policy_data=policy_data)
            if ev_eval["validity_status"] == "VALID":
                valid.append(ev_eval)
        return valid

    # -------------------------------------------------------------------------
    # 用户决定记录 (DecisionRecord) 与观察记录 (Observation)
    # -------------------------------------------------------------------------
    def record_decision(
        self,
        proposal_id: str,
        *,
        decision: str,
        reason: str = "",
        waived_check_ids: Optional[List[str]] = None,
        expected_binding_digest: Optional[str] = None,
        host_actor: str = "human_ui",
    ) -> Dict[str, Any]:
        """由真实宿主 UI 操作记录用户决定，精确绑定当前修订与 binding_digest。"""
        if decision not in ("approved", "changes_requested", "rejected", "waiver"):
            raise ReviewError("invalid_decision", f"不支持的决定类型: {decision}", 400)
        detail = self.get_proposal_detail(proposal_id)
        prop = detail["proposal"]
        rev = detail["revision"]
        if expected_binding_digest is not None and expected_binding_digest != rev["binding_digest"]:
            raise ReviewError(
                "stale_decision", "提案版本或检查结果已变化，请刷新后重新审查 / Review changed. Refresh before deciding.", 409,
            )
        gate = detail["gate"]
        if gate["project_tests_stale"] and decision in ("approved", "waiver"):
            raise ReviewError(
                "project_test_inputs_changed" if gate["project_test_inputs_changed"] else "project_tests_stale",
                "请先重新运行候选版本的项目测试 / Run project tests on the candidate before approval",
                409,
            )

        # 豁免检查仅限 waivable=True 的检查项，禁止豁免完整性/基线/越界/语法等硬性阻塞！
        valid_waivers: List[str] = []
        if waived_check_ids:
            chk_by_id = {c["checker_id"]: c for c in detail["checks"]}
            for cid in waived_check_ids:
                chk = chk_by_id.get(cid)
                if not chk:
                    raise ReviewError("unknown_check", f"未知检查项: {cid}", 400)
                if not chk.get("waivable"):
                    raise ReviewError(
                        "check_not_waivable",
                        f"完整性或范围检查 `{cid}` 不可通过豁免绕过，请修正候选后重新审查",
                        422,
                    )
                valid_waivers.append(cid)

        # 不允许对基线冲突或策略未同步的过期修订直接签发有效批准
        if decision == "approved":
            if gate["baseline_status"] != "MATCH":
                raise ReviewError("baseline_conflict", "当前磁盘基线已变化，请先重新生成提案后再批准", 409)
            if gate["policy_changed"]:
                raise ReviewError("policy_changed", "策略已变化，请先重新运行检查后再批准", 409)
            if not detail["checks"]:
                raise ReviewError("checks_not_run", "尚未对当前修订执行检查，不能直接批准", 422)

        dec = self.store.save_decision(
            proposal_id=proposal_id,
            revision=rev["revision"],
            decision=decision,
            actor_kind=host_actor,
            verified_by_host=True,
            reason=(reason or "").strip(),
            binding_digest=rev["binding_digest"],
            base_digest=rev["base_digest"],
            candidate_digest=rev["candidate_digest"],
            policy_digest=rev["policy_digest"],
            required_evidence_digest=rev["required_evidence_digest"],
            waived_check_ids=valid_waivers,
        )

        if decision == "rejected":
            self.store.update_proposal_fields(proposal_id, status="rejected")
        elif decision == "changes_requested":
            self.store.update_proposal_fields(proposal_id, status="draft")
        elif decision == "approved" and prop["status"] == "draft":
            self.store.update_proposal_fields(proposal_id, status="reviewed")

        dec_zh = {
            "approved": "已批准当前修订",
            "changes_requested": "已要求修改",
            "rejected": "已拒绝提案",
            "waiver": f"已记录可豁免检查例外 ({', '.join(valid_waivers)})",
        }[decision]
        self.store.append_history_event(
            target_path=prop["target_path"],
            proposal_id=proposal_id,
            revision=rev["revision"],
            event_type="decision_recorded",
            actor_kind=host_actor,
            source_kind="human" if host_actor == "human_ui" else host_actor,
            verified_by_host=(host_actor == "human_ui"),
            summary_zh=f"{dec_zh}" + (f"：{reason}" if reason else ""),
            summary_en=f"Recorded decision `{decision}`" + (f": {reason}" if reason else ""),
            payload={
                "decision_id": dec["decision_id"],
                "decision": decision,
                "binding_digest": dec["binding_digest"],
                "waived_check_ids": valid_waivers,
            },
        )
        return {
            "ok": True,
            "decision": dec,
            "proposal": self.get_proposal_detail(proposal_id),
        }

    def record_observation(
        self,
        proposal_id: str,
        *,
        source_kind: str = "human",
        facts: Optional[List[Dict[str, Any]]] = None,
        interpretation: str = "",
        uncertainties: Optional[List[str]] = None,
        suggestions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """记录结构化观察（事实 / 解释 / 不确定性 / 建议），绝不覆盖机器检查状态（A23）。"""
        if source_kind not in ("rule", "human", "model"):
            raise ReviewError("invalid_observation_source", f"观察来源只能为 rule / human / model，收到: {source_kind}", 400)
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        obs = self.store.save_observation(
            proposal_id=proposal_id,
            revision=prop["current_revision"],
            target_path=prop["target_path"],
            source_kind=source_kind,
            verified_by_host=(source_kind in ("rule", "human")),
            facts=facts or [],
            interpretation=(interpretation or "").strip(),
            uncertainties=uncertainties or [],
            suggestions=suggestions or [],
        )
        self.store.append_history_event(
            target_path=prop["target_path"],
            proposal_id=proposal_id,
            revision=prop["current_revision"],
            event_type="observation_recorded",
            actor_kind=source_kind,
            source_kind=source_kind,
            verified_by_host=(source_kind in ("rule", "human")),
            summary_zh=f"记录观察 ({SOURCE_KIND_LABELS.get(source_kind, {}).get('zh', source_kind)})：{interpretation[:80]}",
            summary_en=f"Recorded {source_kind} observation: {interpretation[:80]}",
            payload={"observation_id": obs["observation_id"], "source_kind": source_kind},
        )
        return {"ok": True, "observation": obs, "proposal": self.get_proposal_detail(proposal_id)}

    # -------------------------------------------------------------------------
    # 核心 Gate 动态计算 (五类状态分开 + 动态 can_apply)
    # -------------------------------------------------------------------------
    def evaluate_proposal_gate(
        self,
        prop: Dict[str, Any],
        rev: Dict[str, Any],
        policy_rec: Dict[str, Any],
        checks: List[Dict[str, Any]],
        evaluated_evidence: List[Dict[str, Any]],
        decisions: List[Dict[str, Any]],
        task_auth: Optional[Dict[str, Any]],
        *, manifest_cache: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        policy_data = policy_rec["policy"]
        blocking_reasons: List[Dict[str, str]] = []
        review_items: List[Dict[str, str]] = []

        # 1. 基线状态核验
        baseline_status = "MATCH"
        current_disk_digest = ""
        current_disk_text = ""
        try:
            _, target_full = self._resolve_workspace_file(prop["target_path"], must_exist=True)
            disk_bytes = target_full.read_bytes()
            current_disk_digest = sha256_bytes(disk_bytes)
            disk_meta = inspect_raw_bytes(disk_bytes)
            current_disk_text = disk_meta["normalized_text"] if disk_meta["encoding_supported"] else ""
            if current_disk_digest != rev["base_digest"]:
                if prop["status"] == "applied" and current_disk_digest == rev["candidate_digest"]:
                    # 该修订已成功落盘且当前磁盘即为本次应用的产物，不误报为外部冲突
                    baseline_status = "MATCH"
                else:
                    baseline_status = "CONFLICT"
                    blocking_reasons.append({
                        "code": "baseline_conflict",
                        "message_zh": "磁盘文件已变化，与提案基线冲突（不会静默覆盖外部修改）",
                        "message_en": "Disk file has changed since baseline (conflict; will not silently overwrite)",
                    })
        except ReviewError as err:
            baseline_status = "MISSING"
            blocking_reasons.append({
                "code": err.code,
                "message_zh": f"目标文件不可用：{err.message}",
                "message_en": f"Target file unavailable: {err.message}",
            })

        # 2. 策略是否变更（A07）
        policy_changed = policy_rec["policy_digest"] != rev["policy_digest"]
        if policy_changed:
            blocking_reasons.append({
                "code": "policy_changed",
                "message_zh": "审查策略已变更，旧检查与批准已失效，请重新运行检查",
                "message_en": "Review policy changed since last check; re-run checks before applying",
            })

        # 3. 检查是否已对当前修订执行
        if not checks:
            blocking_reasons.append({
                "code": "checks_not_run",
                "message_zh": "当前修订尚未执行机器检查（禁止沿用旧修订状态）",
                "message_en": "Checks have not been executed on this revision",
            })
        stale_tests = _project_tests_stale(prop, rev, checks)
        changed_test_inputs = False
        if stale_tests:
            blocking_reasons.append({
                "code": "project_tests_stale",
                "message_zh": "项目测试记录未绑定到当前候选版本。请重新运行项目测试并审查结果。",
                "message_en": "Project-test evidence is unbound. Re-run the tests on the candidate and review the results.",
            })
        else:
            project_test = next((c for c in checks if c["checker_id"] == "project_tests"), None)
            if project_test and project_test["status"] in ("PASS", "FAIL"):
                changed_test_inputs = not project_inputs_match(
                    workspace_dir=self.workspace_dir, filename=prop["target_path"], candidate_digest=rev["candidate_digest"],
                    expected_input_digest=project_test["details"].get("input_tree_digest", ""),
                    omit_paths=(self.store.root_dir,),
                    manifest_cache=manifest_cache,
                )
            if changed_test_inputs:
                stale_tests = True
                blocking_reasons.append({
                    "code": "project_test_inputs_changed",
                    "message_zh": "项目输入自测试后已变化，请重新运行候选测试并审查结果。",
                    "message_en": "Project inputs changed after testing. Re-run candidate tests and review the results.",
                })

        # 4. 收集绑定到当前 binding_digest 的有效决定与可豁免检查集合
        valid_decisions = [
            d for d in decisions
            if not stale_tests and d["revision"] == rev["revision"]
            and d["binding_digest"] == rev["binding_digest"]
            and d.get("verified_by_host")
        ]
        waived_ids: set = set()
        for d in valid_decisions:
            if d["decision"] in ("waiver", "approved"):
                for wid in d.get("waived_check_ids") or []:
                    waived_ids.add(wid)

        latest_decision = valid_decisions[0] if valid_decisions else None
        approved_decision = next((d for d in valid_decisions if d["decision"] == "approved"), None)
        if prop["status"] == "rejected" or (latest_decision and latest_decision["decision"] == "rejected"):
            blocking_reasons.append({
                "code": "proposal_rejected",
                "message_zh": "该提案已被拒绝，不可应用",
                "message_en": "Proposal has been rejected",
            })
        elif latest_decision and latest_decision["decision"] == "changes_requested":
            review_items.append({
                "code": "changes_requested",
                "message_zh": f"评审已要求修改：{latest_decision.get('reason') or '请修订候选'}",
                "message_en": f"Changes requested: {latest_decision.get('reason') or 'revise candidate'}",
            })

        # 5. 逐项评估机器检查结果（绝不把 NOT_RUN/UNSUPPORTED/ERROR 降级为 PASS）
        for chk in checks:
            cid = chk["checker_id"]
            st = chk["status"]
            hd = chk["handling"]
            is_waived = chk.get("waivable") and cid in waived_ids
            if cid == "project_tests" and policy_data.get("require_tests"):
                is_waived = False
            if hd == "BLOCKED" and not is_waived:
                blocking_reasons.append({
                    "code": f"check_blocked:{cid}",
                    "message_zh": f"检查阻止 [{cid} / {CHECK_STATUS_LABELS.get(st, {}).get('zh', st)}]：{chk['summary_zh']}",
                    "message_en": f"Check blocked [{cid} / {st}]: {chk['summary_en']}",
                })
            elif hd == "NEEDS_REVIEW" and not is_waived:
                review_items.append({
                    "code": f"check_review:{cid}",
                    "message_zh": f"需人工确认 [{cid} / {CHECK_STATUS_LABELS.get(st, {}).get('zh', st)}]：{chk['summary_zh']}",
                    "message_en": f"Needs review [{cid} / {st}]: {chk['summary_en']}",
                })

        # 6. 评估必需证据有效性（A08 / A22）
        require_qc = bool(policy_data.get("require_qc_preview", False))
        qc_evidences = [e for e in evaluated_evidence if e["evidence_type"] == "qc_preview"]
        valid_qc = [e for e in qc_evidences if e["validity_status"] == "VALID"]
        # A new disagreement on the same input supersedes an earlier successful comparison.
        metrics_path = policy_data.get("qc_metrics_path")
        latest_matching = next((e for e in qc_evidences if e["revision"] == rev["revision"]
                                and (not metrics_path or e["input_path"] == metrics_path)), None)
        if latest_matching and latest_matching["summary"].get("error_code") in (
            "pbmc_reference_mismatch", "pbmc_reference_unavailable",
        ):
            valid_qc = []

        if require_qc:
            if valid_qc:
                evidence_status = "VALID"
                # 确认修订已把有效证据编入 binding_digest
                if valid_qc[0]["evidence_id"] not in (rev.get("required_evidence_ids") or []):
                    evidence_status = "STALE"
                    blocking_reasons.append({
                        "code": "evidence_not_bound",
                        "message_zh": "最新预览证据尚未绑定至当前修订，请重新运行检查或刷新预览",
                        "message_en": "Latest preview evidence is not bound to current revision",
                    })
            elif any(e["validity_status"] == "INVALID" for e in qc_evidences):
                evidence_status = "INVALID"
                inv = next(e for e in qc_evidences if e["validity_status"] == "INVALID")
                blocking_reasons.append({
                    "code": "evidence_invalid",
                    "message_zh": f"必需结果预览不可批准：{'; '.join(inv['validity_reasons'])}",
                    "message_en": f"Required preview is not approvable: {'; '.join(inv['validity_reasons'])}",
                })
            elif any(e["validity_status"] == "STALE" for e in qc_evidences):
                evidence_status = "STALE"
                st_ev = next(e for e in qc_evidences if e["validity_status"] == "STALE")
                blocking_reasons.append({
                    "code": "evidence_stale",
                    "message_zh": f"所需预览已过期：{'; '.join(st_ev['validity_reasons'])}",
                    "message_en": f"Required preview is stale: {'; '.join(st_ev['validity_reasons'])}",
                })
            elif any(e["validity_status"] == "MISSING" for e in qc_evidences):
                evidence_status = "MISSING"
                blocking_reasons.append({
                    "code": "evidence_missing",
                    "message_zh": "必需证据产物文件已丢失或移动，请重新计算预览",
                    "message_en": "Required evidence artifact is missing; recompute preview",
                })
            else:
                evidence_status = "MISSING"
                blocking_reasons.append({
                    "code": "evidence_missing",
                    "message_zh": "策略要求计算并绑定当前参数版本的 QC 影响预览",
                    "message_en": "Policy requires a valid QC impact preview for this parameter revision",
                })
        else:
            if evaluated_evidence:
                if any(e["validity_status"] == "MISSING" for e in evaluated_evidence):
                    evidence_status = "MISSING"
                elif any(e["validity_status"] == "STALE" for e in evaluated_evidence):
                    evidence_status = "STALE"
                elif any(e["validity_status"] == "VALID" for e in evaluated_evidence):
                    evidence_status = "VALID"
                else:
                    evidence_status = "INVALID"
            else:
                evidence_status = "NOT_REQUIRED"

        # 7. 任务授权 vs 逐修订人工批准（A01 / A04）
        modified_objects = [g["object_id"] for g in (rev.get("change_groups") or [])]
        auth_eval = self._evaluate_task_authorization(
            task_auth,
            target_path=prop["target_path"],
            modified_objects=modified_objects,
            policy_digest=policy_rec["policy_digest"],
        )

        # 若绑定了只读观察任务授权，严禁自动应用（A04）
        if auth_eval["present"] and auth_eval["operation"] in ("observe_only", "propose_only"):
            blocking_reasons.append({
                "code": "observation_only_unauthorized",
                "message_zh": f"当前任务授权仅为 `{auth_eval['operation']}`（只读观察/仅提案），禁止执行写入",
                "message_en": f"Task authorization is `{auth_eval['operation']}` only; writing is forbidden",
            })

        authorized_by_task = (
            auth_eval["applicable"]
            and auth_eval["operation"] == "apply_in_scope"
            and bool(policy_data.get("allow_task_authorization_apply", True))
            and not bool(policy_data.get("require_per_revision_approval", False))
        )
        authorized_by_decision = approved_decision is not None

        if not authorized_by_task and not authorized_by_decision:
            review_items.append({
                "code": "approval_required",
                "message_zh": "尚待人工批准当前修订，或授予覆盖此范围的任务级授权",
                "message_en": "Requires human approval for this revision or a covering task authorization",
            })

        # 8. 综合计算 policy_outcome 与 can_apply
        if blocking_reasons:
            policy_outcome = "BLOCKED"
            can_apply = False
        elif review_items and not (authorized_by_decision and not any(r["code"] == "changes_requested" for r in review_items)):
            # 若有人工需确认项（非 approval_required）但用户已明确 approved，则以人工决定放行
            non_approval_reviews = [r for r in review_items if r["code"] != "approval_required"]
            if authorized_by_decision and not any(r["code"] == "changes_requested" for r in non_approval_reviews):
                policy_outcome = "ALLOWED"
                can_apply = True
            else:
                policy_outcome = "NEEDS_REVIEW"
                can_apply = False
        else:
            policy_outcome = "ALLOWED"
            can_apply = True

        # 已应用的相同修订不可盲目重复应用（除非生成新修订）
        already_applied_ops = [
            op for op in self.store.list_apply_operations(proposal_id=prop["proposal_id"])
            if op["revision"] == rev["revision"] and op["status"] == "applied"
        ]
        if already_applied_ops and baseline_status == "MATCH":
            can_apply = False
            policy_outcome = "BLOCKED"
            blocking_reasons.append({
                "code": "revision_already_applied",
                "message_zh": "当前修订已经应用，请勿重复写入",
                "message_en": "This revision has already been applied",
            })

        return {
            "proposal_status": prop["status"],
            "proposal_status_label": PROPOSAL_STATUS_LABELS.get(prop["status"], {"zh": prop["status"], "en": prop["status"]}),
            "baseline_status": baseline_status,
            "baseline_status_label": BASELINE_STATUS_LABELS.get(baseline_status, {"zh": baseline_status, "en": baseline_status}),
            "current_disk_digest": current_disk_digest,
            "current_disk_text": current_disk_text if baseline_status == "CONFLICT" else "",
            "policy_changed": policy_changed,
            "project_tests_stale": stale_tests,
            "project_test_inputs_changed": changed_test_inputs,
            "evidence_status": evidence_status,
            "evidence_status_label": EVIDENCE_STATUS_LABELS.get(evidence_status, {"zh": evidence_status, "en": evidence_status}),
            "policy_outcome": policy_outcome,
            "policy_outcome_label": POLICY_OUTCOME_LABELS.get(policy_outcome, {"zh": policy_outcome, "en": policy_outcome}),
            "can_apply": can_apply,
            "authorization_eval": auth_eval,
            "authorized_by_task": authorized_by_task,
            "authorized_by_decision": authorized_by_decision,
            "active_decision_id": approved_decision["decision_id"] if approved_decision else "",
            "active_task_auth_id": auth_eval.get("auth_id", "") if authorized_by_task else "",
            "blocking_reasons": blocking_reasons,
            "review_items": review_items,
            "all_disabled_reasons": blocking_reasons + review_items,
        }

    # -------------------------------------------------------------------------
    # 读取提案完整视图 (概览 / 变化 / 证据 / 决定与历史 共享单一修订)
    # -------------------------------------------------------------------------
    def get_proposal_detail(self, proposal_id: str, include_evidence_artifacts: bool = True) -> Dict[str, Any]:
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)
        rev = self.store.get_proposal_revision(proposal_id, prop["current_revision"])
        if not rev:
            raise ReviewError("revision_not_found", "未找到提案修订", 404)
        policy_rec = self.store.get_policy(prop["policy_id"])
        if not policy_rec:
            raise ReviewError("policy_not_found", "未找到策略", 404)
        checks = self.store.list_check_results(proposal_id, rev["revision"])
        raw_evidence = self.store.list_evidence(proposal_id=proposal_id, include_artifact=include_evidence_artifacts)
        evaluated_evidence = [
            self._evaluate_single_evidence(e, rev=rev, policy_data=policy_rec["policy"]) for e in raw_evidence
        ]
        decisions = self.store.list_decisions(proposal_id)
        task_auth = self.store.get_task_authorization(prop["task_auth_id"]) if prop.get("task_auth_id") else None
        gate = self.evaluate_proposal_gate(prop, rev, policy_rec, checks, evaluated_evidence, decisions, task_auth)
        for c in checks:
            if c["checker_id"] == "project_tests":
                if policy_rec["policy"].get("require_tests"):
                    c["waivable"] = False
                if gate["project_tests_stale"]:
                    c["recorded_status"] = c["status"]
                    c.update(status="STALE", handling="BLOCKED", waivable=False,
                             summary_zh="请重新运行当前候选版本的项目测试",
                             summary_en="Re-run project tests on the current candidate")
            c["status_label"] = CHECK_STATUS_LABELS.get(c["status"], {"zh": c["status"], "en": c["status"]})
            c["handling_label"] = POLICY_OUTCOME_LABELS.get(c["handling"], {"zh": c["handling"], "en": c["handling"]})
        for d in decisions:
            d["applies_to_current"] = (
                not gate["project_tests_stale"] and d["revision"] == rev["revision"]
                and d["binding_digest"] == rev["binding_digest"]
            )
        receipts = self.store.list_apply_operations(proposal_id=proposal_id)
        observations = self.store.list_observations(proposal_id=proposal_id)
        history = self.store.list_history_events(proposal_id=proposal_id, limit=80)
        revisions_summary = [
            {
                "revision": r["revision"],
                "candidate_digest": r["candidate_digest"],
                "binding_digest": r["binding_digest"],
                "mutation_note": r["mutation_note"],
                "created_at": r["created_at"],
            }
            for r in self.store.list_proposal_revisions(proposal_id)
        ]

        base_bytes = self.store.read_snapshot_bytes(rev["base_snapshot_id"])
        cand_bytes = self.store.read_snapshot_bytes(rev["candidate_snapshot_id"])
        base_text = inspect_raw_bytes(base_bytes)["normalized_text"] if base_bytes is not None else ""
        cand_text = inspect_raw_bytes(cand_bytes)["normalized_text"] if cand_bytes is not None else ""

        # 明确结果状态事实（A23）：配置是否已应用、预览是否已计算、外部分析未运行
        config_applied = any(op["status"] == "applied" and op["revision"] == rev["revision"] for op in receipts)
        preview_computed = any(e["evidence_type"] == "qc_preview" and e["validity_status"] == "VALID" for e in evaluated_evidence)

        return {
            "ok": True,
            "proposal": {
                **prop,
                "source_label": SOURCE_KIND_LABELS.get(prop["source_kind"], {"zh": prop["source_kind"], "en": prop["source_kind"]}),
            },
            "revision": rev,
            "revisions": revisions_summary,
            "impact": (build_review_impact(base_text, cand_text)
                       if prop["content_kind"] == "python_source" and base_bytes is not None and cand_bytes is not None
                       else None),
            "base_text": base_text,
            "candidate_text": cand_text,
            "policy": policy_rec,
            "task_authorization": task_auth,
            "checks": checks,
            "evidence": evaluated_evidence,
            "decisions": decisions,
            "receipts": receipts,
            "observations": observations,
            "history": history,
            "gate": gate,
            "result_facts": {
                "config_applied": config_applied,
                "preview_computed": preview_computed,
                "external_analysis_run": False,
                "downstream_status_zh": "外部分析尚未运行（参数保存或预览均不代表下游流程已重跑）",
                "downstream_status_en": "External analysis has not been run (saving config or previewing does not rerun downstream pipelines)",
            },
        }

    def _impact_revision(self, proposal_id: str, binding_digest: str, *,
                         python_only: bool = True, require_open: bool = False):
        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", "未找到提案 / Proposal not found", 404)
        rev = self.store.get_proposal_revision(proposal_id, prop["current_revision"])
        if not rev or rev["binding_digest"] != binding_digest:
            raise ReviewError("stale_impact", "提案已更新，请刷新后重试 / Refresh this proposal", 409)
        if python_only and prop["content_kind"] != "python_source":
            raise ReviewError("unsupported_impact", "仅支持 Python 源码 / Python only", 422)
        if require_open and prop["status"] in ("applied", "rejected"):
            raise ReviewError("closed_proposal", "提案已结束 / Proposal closed", 409)
        return prop, rev

    def _impact_texts(self, rev):
        texts = []
        for side in ("base", "candidate"):
            raw = self.store.read_snapshot_bytes(rev[side + "_snapshot_id"])
            if raw is None or sha256_bytes(raw) != rev[side + "_digest"]:
                raise ReviewError("snapshot_missing", "快照缺失或已变化 / Snapshot unavailable", 409)
            texts.append(inspect_raw_bytes(raw)["normalized_text"])
        return texts

    def get_crossfile_impact(self, proposal_id: str, binding_digest: str) -> Dict[str, Any]:
        """Scan on request only. A graph is advisory and never alters a check or decision."""
        prop, rev = self._impact_revision(proposal_id, binding_digest)
        texts = self._impact_texts(rev)
        impact = build_review_impact(*texts)
        result = build_crossfile_impact(self.workspace_dir, prop["target_path"], *texts, impact)
        self._impact_revision(proposal_id, binding_digest)
        return {"ok": True, "proposal_id": proposal_id, "binding_digest": binding_digest, **result}

    def get_project_map_diff(self, proposal_id: str, binding_digest: str,
                             files: List[str], *, truncated: bool) -> Dict[str, Any]:
        """Compare one verified revision against one inventory without applying the proposal."""
        from core.project_map import build_project_map_diff

        prop, rev = self._impact_revision(proposal_id, binding_digest, require_open=True)
        if truncated or prop["target_path"] not in files:
            result = {"ok": False, "status": "incomplete", "truncated": True, "scanned": 0,
                      "functions": [], "imports": [], "calls": []}
        else:
            result = build_project_map_diff(
                self.workspace_dir, files, prop["target_path"], *self._impact_texts(rev),
                base_digest=rev["base_digest"])
        self._impact_revision(proposal_id, binding_digest, require_open=True)
        return {"ok": True, "workspace_path": str(self.workspace_dir), "proposal_id": proposal_id,
                "binding_digest": binding_digest, "target_path": prop["target_path"], "diff": result}

    def get_review_architecture(self, proposal_id: str, binding_digest: str,
                                files: List[str], *, truncated: bool) -> Dict[str, Any]:
        """Preview one stored candidate against saved files without changing its review gate."""
        from core.review_architecture import preview

        prop, rev = self._impact_revision(proposal_id, binding_digest, python_only=False, require_open=True)
        target = prop["target_path"]
        if truncated or target not in files:
            result = {"status": "incomplete"}
        else:
            result = preview(self.workspace_dir, files, target, *self._impact_texts(rev),
                             base_digest=rev["base_digest"])
        # Closing or revising a proposal during the scan invalidates both sides.
        self._impact_revision(proposal_id, binding_digest, python_only=False, require_open=True)
        return {"ok": True, "workspace_path": str(self.workspace_dir), "proposal_id": proposal_id,
                "binding_digest": binding_digest, "target_path": target,
                "revision": rev["revision"], "architecture": result}

    def list_proposals(self, target_path: Optional[str] = None) -> List[Dict[str, Any]]:
        props = self.store.list_proposals(target_path=target_path, limit=80)
        items: List[Dict[str, Any]] = []
        manifest_cache = {}
        for p in props:
            rev = self.store.get_proposal_revision(p["proposal_id"], p["current_revision"])
            pol = self.store.get_policy(p["policy_id"])
            if not rev or not pol:
                continue
            checks = self.store.list_check_results(p["proposal_id"], rev["revision"])
            raw_ev = self.store.list_evidence(proposal_id=p["proposal_id"], include_artifact=False)
            eval_ev = [self._evaluate_single_evidence(e, rev=rev, policy_data=pol["policy"]) for e in raw_ev]
            decs = self.store.list_decisions(p["proposal_id"])
            auth = self.store.get_task_authorization(p["task_auth_id"]) if p.get("task_auth_id") else None
            gate = self.evaluate_proposal_gate(p, rev, pol, checks, eval_ev, decs, auth, manifest_cache=manifest_cache)
            items.append({
                "proposal_id": p["proposal_id"],
                "target_path": p["target_path"],
                "content_kind": p["content_kind"],
                "template_kind": p["template_kind"],
                "title": p["title"],
                "reason": p["reason"],
                "current_revision": p["current_revision"],
                "binding_digest": rev["binding_digest"],
                "status": p["status"],
                "status_label": PROPOSAL_STATUS_LABELS.get(p["status"], {"zh": p["status"], "en": p["status"]}),
                "source_kind": p["source_kind"],
                "source_label": SOURCE_KIND_LABELS.get(p["source_kind"], {"zh": p["source_kind"], "en": p["source_kind"]}),
                "verified_by_host": p["verified_by_host"],
                "is_demo": p["is_demo"],
                "policy_outcome": gate["policy_outcome"],
                "policy_outcome_label": gate["policy_outcome_label"],
                "baseline_status": gate["baseline_status"],
                "evidence_status": gate["evidence_status"],
                "queue": _review_queue_item(gate, checks),
                "can_apply": gate["can_apply"],
                "updated_at": p["updated_at"],
            })
        return items

    # -------------------------------------------------------------------------
    # 统一受管理应用服务 (单文件锁 + 重验 + 原子替换 + 幂等 + 失败恢复)
    # -------------------------------------------------------------------------
    def apply_proposal(
        self,
        proposal_id: str,
        *,
        expected_revision: Optional[int] = None,
        idempotency_key: str = "",
        host_actor: str = "human_ui",
        _failure_hook: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """
        共同单文件受控应用入口：
        - 严禁依赖客户端提交的 passed / approved / actor 字段
        - 持有每资源锁，重新读取磁盘并重新计算全部 Gate 条件
        - 支持 idempotency_key 幂等重放，不重复写入
        - 记录 preparing -> 原子替换 -> applied；若替换后记账失败，明确返回 needs_verification 而绝不伪造成功
        """
        idem = (idempotency_key or "").strip()
        if idem:
            prev = self.store.find_operation_by_idempotency_key(idem)
            if prev and prev["status"] == "applied":
                return {
                    "ok": True,
                    "applied": True,
                    "idempotent_replay": True,
                    "receipt": prev,
                    "proposal": self.get_proposal_detail(proposal_id),
                }

        prop = self.store.get_proposal_record(proposal_id)
        if not prop:
            raise ReviewError("proposal_not_found", f"未找到提案: {proposal_id}", 404)

        norm_path, target_full = self._resolve_workspace_file(prop["target_path"], must_exist=True)
        res_lock = _get_resource_lock(target_full)

        with res_lock:
            # 锁内二次检查幂等键（防止并发同键请求重复执行）
            if idem:
                prev = self.store.find_operation_by_idempotency_key(idem)
                if prev and prev["status"] == "applied":
                    return {
                        "ok": True,
                        "applied": True,
                        "idempotent_replay": True,
                        "receipt": prev,
                        "proposal": self.get_proposal_detail(proposal_id),
                    }

            detail = self.get_proposal_detail(proposal_id, include_evidence_artifacts=False)
            prop = detail["proposal"]
            rev = detail["revision"]
            gate = detail["gate"]

            if expected_revision is not None and int(expected_revision) != int(rev["revision"]):
                raise ReviewError(
                    "revision_mismatch",
                    f"请求修订 rev {expected_revision} 已过期，当前最新修订为 rev {rev['revision']}",
                    409,
                    {"current_revision": rev["revision"]},
                )

            if gate["baseline_status"] == "CONFLICT":
                self.store.append_history_event(
                    target_path=norm_path,
                    proposal_id=proposal_id,
                    revision=rev["revision"],
                    event_type="apply_conflict",
                    actor_kind=host_actor,
                    source_kind="host_apply",
                    verified_by_host=True,
                    summary_zh="应用阻止：目标文件磁盘内容已变化（基线冲突）",
                    summary_en="Apply conflict: disk file changed since baseline",
                    payload={"base_digest": rev["base_digest"], "disk_digest": gate["current_disk_digest"]},
                )
                raise ReviewError(
                    "baseline_conflict",
                    "磁盘文件已变化，无法应用旧提案，请先比较差异并重新生成提案",
                    409,
                    {"base_digest": rev["base_digest"], "disk_digest": gate["current_disk_digest"]},
                )

            if not gate["can_apply"]:
                first_reason = (gate["all_disabled_reasons"] or [{"code": "gate_blocked", "message_zh": "未满足应用条件"}])[0]
                self.store.append_history_event(
                    target_path=norm_path,
                    proposal_id=proposal_id,
                    revision=rev["revision"],
                    event_type="apply_blocked",
                    actor_kind=host_actor,
                    source_kind="host_apply",
                    verified_by_host=True,
                    summary_zh=f"应用已阻止：{first_reason['message_zh']}",
                    summary_en=f"Apply blocked: {first_reason.get('message_en', first_reason['code'])}",
                    payload={"reasons": gate["all_disabled_reasons"]},
                )
                http_code = 409 if first_reason["code"] in ("policy_changed", "baseline_conflict") else 422
                raise ReviewError(
                    first_reason["code"],
                    first_reason["message_zh"],
                    http_code,
                    {"gate": gate},
                )

            cand_bytes = self.store.read_snapshot_bytes(rev["candidate_snapshot_id"])
            if cand_bytes is None or sha256_bytes(cand_bytes) != rev["candidate_digest"]:
                raise ReviewError("candidate_integrity_failed", "持久化候选快照摘要不一致，禁止写入", 500)

            checks_summary = [
                {"checker_id": c["checker_id"], "status": c["status"], "version": c["checker_version"]}
                for c in detail["checks"]
            ]
            valid_ev_ids = [
                e["evidence_id"] for e in detail["evidence"] if e["validity_status"] == "VALID"
            ]

            op_rec = self.store.create_apply_operation(
                idempotency_key=idem or f"auto_{proposal_id}_r{rev['revision']}_{uuid.uuid4().hex[:8]}",
                proposal_id=proposal_id,
                revision=rev["revision"],
                target_path=norm_path,
                channel="managed_review_apply",
                actor_kind=host_actor,
                verified_by_host=True,
                before_snapshot_id=rev["base_snapshot_id"],
                after_snapshot_id=rev["candidate_snapshot_id"],
                before_digest=rev["base_digest"],
                expected_after_digest=rev["candidate_digest"],
                binding_digest=rev["binding_digest"],
                task_auth_id=gate.get("active_task_auth_id", ""),
                decision_id=gate.get("active_decision_id", ""),
                checks_summary=checks_summary,
                evidence_ids=valid_ev_ids,
            )

            file_mode = stat.S_IMODE(target_full.stat().st_mode)
            tmp_path: Optional[Path] = None
            cleanup_warnings: List[Dict[str, str]] = []
            replaced = False

            try:
                if _failure_hook:
                    _failure_hook("before_temp_write")

                fd, tmp_name = tempfile.mkstemp(
                    prefix=".vibedoc-apply-", suffix=".tmp", dir=str(target_full.parent)
                )
                tmp_path = Path(tmp_name)
                with os.fdopen(fd, "wb") as stream:
                    try:
                        os.chmod(tmp_path, file_mode)
                    except OSError:
                        pass
                    if _failure_hook:
                        _failure_hook("temp_write")
                    stream.write(cand_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())

                # 替换前最后一次重验当前磁盘字节（单机同目录原子替换，不宣称跨任意外部进程 CAS）
                latest_disk_digest = sha256_bytes(target_full.read_bytes())
                if latest_disk_digest != rev["base_digest"]:
                    raise ReviewError(
                        "baseline_conflict",
                        "替换前瞬间检测到外部文件修改，已中止写入并保留外部内容",
                        409,
                        {"base_digest": rev["base_digest"], "disk_digest": latest_disk_digest},
                    )

                if _failure_hook:
                    _failure_hook("replace")

                os.replace(tmp_path, target_full)
                tmp_path = None
                replaced = True

                # 文件已替换，接下来提交回执记录
                if _failure_hook:
                    _failure_hook("after_replace_before_record")

                final_receipt = self.store.finalize_apply_operation(
                    op_rec["receipt_id"],
                    status="applied",
                    after_digest=rev["candidate_digest"],
                    cleanup_warnings=cleanup_warnings,
                )
                self.store.update_proposal_fields(proposal_id, status="applied")
                if gate.get("active_task_auth_id"):
                    self.store.increment_task_authorization_apply(gate["active_task_auth_id"])

                self.store.append_history_event(
                    target_path=norm_path,
                    proposal_id=proposal_id,
                    revision=rev["revision"],
                    event_type="apply_succeeded",
                    actor_kind=host_actor,
                    source_kind="managed_review_apply",
                    verified_by_host=True,
                    summary_zh=f"已应用提案 `{proposal_id}` (rev {rev['revision']}) 到 {norm_path}（外部分析未运行）",
                    summary_en=f"Applied proposal `{proposal_id}` (rev {rev['revision']}) to {norm_path}",
                    payload={
                        "receipt_id": op_rec["receipt_id"],
                        "before_digest": rev["base_digest"],
                        "after_digest": rev["candidate_digest"],
                        "task_auth_id": gate.get("active_task_auth_id", ""),
                        "decision_id": gate.get("active_decision_id", ""),
                    },
                )
                return {
                    "ok": True,
                    "applied": True,
                    "idempotent_replay": False,
                    "receipt": final_receipt,
                    "proposal": self.get_proposal_detail(proposal_id),
                }
            except ReviewError as err:
                self.store.finalize_apply_operation(
                    op_rec["receipt_id"],
                    status="conflict" if err.code == "baseline_conflict" else "failed",
                    error_code=err.code,
                    error_message=err.message,
                )
                raise
            except Exception as err:
                if replaced:
                    # 关键安全语义（A15）：文件已替换但记账失败，绝不汇报成功！保留 preparing/needs_verification 状态供重启核实
                    raise ReviewError(
                        "record_commit_failed_needs_verification",
                        f"文件替换后回执写入中断，当前操作处于待核实状态 (receipt={op_rec['receipt_id']}): {err}",
                        500,
                        {"receipt_id": op_rec["receipt_id"], "status": "needs_verification", "replaced": True},
                    ) from err
                self.store.finalize_apply_operation(
                    op_rec["receipt_id"],
                    status="failed",
                    error_code="write_failed",
                    error_message=str(err),
                )
                self.store.append_history_event(
                    target_path=norm_path,
                    proposal_id=proposal_id,
                    revision=rev["revision"],
                    event_type="apply_failed",
                    actor_kind=host_actor,
                    source_kind="managed_review_apply",
                    verified_by_host=True,
                    summary_zh=f"应用写入失败（原文件未修改）：{err}",
                    summary_en=f"Apply write failed (original file unchanged): {err}",
                    payload={"receipt_id": op_rec["receipt_id"], "error": str(err)},
                )
                raise ReviewError("write_failed", f"文件写入失败（原文件保持不变）：{err}", 500) from err
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError as cerr:
                        cleanup_warnings.append({"code": "temp_cleanup_failed", "message": str(cerr)})

    # -------------------------------------------------------------------------
    # 人工编辑受管理保存 (A11 / A12) 与冲突安全回退提案 (A24)
    # -------------------------------------------------------------------------
    def save_human_edit(
        self,
        *,
        rel_path: str,
        new_text: str,
        channel: str = "human_raw_save",
        expected_content: Optional[str] = None,
        expected_base_digest: Optional[str] = None,
        allow_create: bool = False,
        note: str = "",
        restore_snapshot: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        """
        人工主动保存入口（原文保存、区块保存、边界沙盒确认保存、新建文件）：
        - 不受只读 AI 任务锁住（A12）
        - 校验基线防静默覆盖，保留编码/BOM/CRLF，使用同目录临时文件原子替换
        - 写入持久化回执与历史事件，准确标注 actor=human_ui
        """
        norm_path, target_full = self._resolve_workspace_file(rel_path, must_exist=not allow_create)
        res_lock = _get_resource_lock(target_full)
        with res_lock:
            existed = target_full.exists() and target_full.is_file()
            if existed:
                orig_bytes = target_full.read_bytes()
                orig_meta = inspect_raw_bytes(orig_bytes)
                if not orig_meta["encoding_supported"]:
                    raise ReviewError("unsupported_encoding", orig_meta["error"], 422)
                orig_digest = orig_meta["byte_digest"]
                orig_text = orig_meta["text"]
                if expected_base_digest is not None and expected_base_digest != orig_digest:
                    raise ReviewError(
                        "document_conflict",
                        "磁盘文件已变化，请先保留当前草稿并对比差异后再保存",
                        409,
                        {"expected_base_digest": expected_base_digest, "disk_digest": orig_digest},
                    )
                if expected_content is not None and expected_content != orig_text and expected_content != orig_meta["normalized_text"]:
                    raise ReviewError(
                        "document_conflict",
                        "磁盘文件已变化，请先保留当前草稿并对比差异后再保存",
                        409,
                        {"disk_digest": orig_digest},
                    )
                file_mode = stat.S_IMODE(target_full.stat().st_mode)
            else:
                if not allow_create or expected_base_digest not in (None, ""):
                    raise ReviewError("document_conflict", "文件已被移除，请保留草稿并重新确认", 409)
                orig_bytes = b""
                orig_meta = {"has_bom": False, "newline_style": "LF"}
                orig_digest = ""
                file_mode = 0o644

            # Only an explicit timeline revert can change the file's original
            # UTF-8 BOM / newline style. Verify the chosen snapshot before writing.
            if restore_snapshot is not None:
                if channel != "human_revert" or expected_base_digest != orig_digest:
                    raise ReviewError("invalid_recovery", "回退需要指定文件基线", 400)
                new_bytes = restore_snapshot
            else:
                if orig_meta["newline_style"] == "MIXED" and channel != "human_segment_save":
                    new_text = restore_mixed_newlines(orig_meta["text"], new_text)
                new_bytes = encode_text_for_snapshot(
                    new_text,
                    has_bom=orig_meta["has_bom"],
                    newline_style=orig_meta["newline_style"],
                    preserve_exact_newlines=(orig_meta["newline_style"] in ("MIXED", "NONE")),
                )
            after_meta = inspect_raw_bytes(new_bytes)
            if restore_snapshot is not None and (
                not after_meta["encoding_supported"] or after_meta["text"] != new_text
            ):
                raise ReviewError("invalid_recovery", "回退快照与目标文本不一致", 400)

            content_kind = detect_content_kind(norm_path)
            before_snap = (
                self.store.save_snapshot(
                    norm_path,
                    content_kind,
                    orig_bytes,
                    encoding=orig_meta["encoding"],
                    has_bom=orig_meta["has_bom"],
                    newline_style=orig_meta["newline_style"],
                    has_trailing_newline=orig_meta["has_trailing_newline"],
                )
                if existed
                else {"snapshot_id": "", "byte_digest": ""}
            )
            after_snap = self.store.save_snapshot(
                norm_path,
                content_kind,
                new_bytes,
                encoding=after_meta["encoding"],
                has_bom=after_meta["has_bom"],
                newline_style=after_meta["newline_style"],
                has_trailing_newline=after_meta["has_trailing_newline"],
            )

            target_full.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=".vibedoc-human-", suffix=".tmp", dir=str(target_full.parent))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as stream:
                    try:
                        os.chmod(tmp_path, file_mode)
                    except OSError:
                        pass
                    stream.write(new_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())

                # Other editors do not take our lock. Recheck after the slow I/O,
                # immediately before replacing the file, as for approved proposals.
                try:
                    latest_digest = sha256_bytes(target_full.read_bytes())
                except FileNotFoundError:
                    latest_digest = ""
                if latest_digest != orig_digest:
                    raise ReviewError(
                        "document_conflict",
                        "保存期间磁盘文件已变化，已保留磁盘版本，请对比草稿后重试",
                        409,
                        {"expected_base_digest": orig_digest, "disk_digest": latest_digest},
                    )
                os.replace(tmp_path, target_full)
                tmp_path = None
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass

            op = self.store.create_apply_operation(
                idempotency_key=f"human_{uuid.uuid4().hex[:12]}",
                proposal_id="",
                revision=0,
                target_path=norm_path,
                channel=channel,
                actor_kind="human_ui",
                verified_by_host=True,
                before_snapshot_id=before_snap["snapshot_id"],
                after_snapshot_id=after_snap["snapshot_id"],
                before_digest=orig_digest,
                expected_after_digest=after_snap["byte_digest"],
                binding_digest="",
            )
            receipt = self.store.finalize_apply_operation(
                op["receipt_id"],
                status="applied",
                after_digest=after_snap["byte_digest"],
            )
            self.store.append_history_event(
                target_path=norm_path,
                event_type="human_edit_saved",
                actor_kind="human_ui",
                source_kind=channel,
                verified_by_host=True,
                summary_zh=f"人工保存 ({channel})：{norm_path}" + (f" · {note}" if note else ""),
                summary_en=f"Human edit saved ({channel}): {norm_path}" + (f" · {note}" if note else ""),
                payload={
                    "receipt_id": op["receipt_id"],
                    "before_digest": orig_digest,
                    "after_digest": after_snap["byte_digest"],
                    "created_new": not existed,
                },
            )
            return {
                "ok": True,
                "path": norm_path,
                "raw_text": after_meta["text"],
                "base_digest": after_snap["byte_digest"],
                "receipt": receipt,
            }

    def create_revert_proposal(self, receipt_id: str, reason: str = "") -> Dict[str, Any]:
        """
        将回退建模为新的可比较变更提案（A24）：
        - 若原文件在应用后又被人工或外部继续修改，明确标记 subsequent_edits_detected=True
        - 绝不直接静默覆盖后续工作，必须经由审查差异后再决定是否应用
        """
        receipt = self.store.get_apply_operation(receipt_id)
        if not receipt:
            raise ReviewError("receipt_not_found", f"未找到应用回执: {receipt_id}", 404)
        if not receipt.get("before_snapshot_id"):
            raise ReviewError("before_snapshot_unavailable", "该回执没有可回退的修改前快照", 400)
        before_bytes = self.store.read_snapshot_bytes(receipt["before_snapshot_id"])
        if before_bytes is None:
            raise ReviewError("before_snapshot_missing", "修改前快照文件已缺失，无法生成回退提案", 500)
        before_meta = inspect_raw_bytes(before_bytes)
        if not before_meta["encoding_supported"]:
            raise ReviewError("unsupported_encoding", "原快照编码不受支持", 422)

        norm_path, _, cur_bytes, _ = self._read_disk_snapshot(receipt["target_path"])
        cur_digest = sha256_bytes(cur_bytes)
        subsequent_edits = bool(receipt.get("after_digest") and cur_digest != receipt["after_digest"])

        rev_reason = (reason or "").strip() or (
            f"回退应用回执 {receipt_id}"
            + ("（注意：文件在应用后已有后续修改，请仔细核对差异）" if subsequent_edits else "")
        )
        detail = self.create_proposal(
            target_path=norm_path,
            candidate_text=before_meta["normalized_text"],
            title=f"Revert {Path(norm_path).name} ({receipt_id[:12]})",
            reason=rev_reason,
            source_kind="human",
            verified_by_host=True,
            policy_overrides={
                "strict_scope": False,
                "require_per_revision_approval": True,
                "allow_task_authorization_apply": False,
            },
            metadata={
                "is_revert": True,
                "revert_of_receipt_id": receipt_id,
                "revert_of_proposal_id": receipt.get("proposal_id", ""),
                "subsequent_edits_detected": subsequent_edits,
                "receipt_after_digest": receipt.get("after_digest", ""),
                "current_disk_digest_at_revert": cur_digest,
            },
            run_checks_now=True,
        )
        self.store.append_history_event(
            target_path=norm_path,
            proposal_id=detail["proposal"]["proposal_id"],
            revision=1,
            event_type="revert_proposal_created",
            actor_kind="human_ui",
            source_kind="human",
            verified_by_host=True,
            summary_zh=(
                f"已为回执 {receipt_id} 创建回退提案"
                + ("（检测到后续修改，已保留完整对比，未直接覆盖）" if subsequent_edits else "")
            ),
            summary_en=(
                f"Created revert proposal for {receipt_id}"
                + (" (subsequent edits detected; review diff before applying)" if subsequent_edits else "")
            ),
            payload={
                "receipt_id": receipt_id,
                "subsequent_edits_detected": subsequent_edits,
                "revert_proposal_id": detail["proposal"]["proposal_id"],
            },
        )
        return {
            "ok": True,
            "subsequent_edits_detected": subsequent_edits,
            "proposal": self.get_proposal_detail(detail["proposal"]["proposal_id"]),
        }

    # -------------------------------------------------------------------------
    # 外部变化事后观测记录 (A26) 与历史查询
    # -------------------------------------------------------------------------
    def record_external_observation(
        self,
        *,
        rel_path: str,
        before_digest: str,
        after_digest: str,
        touched_blocks: Optional[List[Dict[str, Any]]] = None,
        status_kind: str = "modified",
    ) -> Dict[str, Any]:
        """Watcher 事后观察到磁盘变化：诚实记录为来源未确认，不伪装成已阻止或已事前批准（A26）。"""
        return self.store.append_history_event(
            target_path=rel_path,
            event_type="external_change_observed",
            actor_kind="external_unknown",
            source_kind="external_unknown",
            verified_by_host=False,
            summary_zh=f"外部修改，来源未确认（事后观测，未阻止落盘）：{rel_path} ({status_kind})",
            summary_en=f"External disk change observed (unconfirmed actor, post-hoc): {rel_path} ({status_kind})",
            payload={
                "status_kind": status_kind,
                "before_digest": before_digest,
                "after_digest": after_digest,
                "write_prevented": False,
                "actor_confirmed": False,
                "touched_blocks": touched_blocks or [],
            },
        )

    def get_history(
        self,
        *,
        target_path: Optional[str] = None,
        proposal_id: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        reconciled = self.store.reconcile_pending_operations()
        events = self.store.list_history_events(
            target_path=target_path,
            proposal_id=proposal_id,
            event_types=event_types,
            limit=limit,
        )
        receipts = self.store.list_apply_operations(
            proposal_id=proposal_id,
            target_path=target_path,
            limit=limit,
        )
        return {
            "ok": True,
            "workspace_key": self.store.workspace_key,
            "reconciled_operations": reconciled,
            "events": events,
            "receipts": receipts,
        }

    def get_capabilities(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "adapter_version": ADAPTER_VERSION,
            "qc_calculator": {"name": CALCULATOR_NAME, "version": CALCULATOR_VERSION},
            "coverage": SOURCE_CHECKER_COVERAGE,
            "schemas": list(BUILTIN_JSON_SCHEMAS.values()),
            "trust_boundaries": {
                "managed_apply_scope_zh": "仅对经由 VibeDoc 统一审查服务提交的单文件写入提供基线/策略/检查/授权重验与原子替换。",
                "managed_apply_scope_en": "Pre-write gating and atomic replace apply only to VibeDoc managed single-file writes.",
                "external_processes_zh": "具备本机文件权限的任意外部程序或编辑器仍可直接写盘；文件观察属于事后发现，无法阻止外部写入，也无法仅凭时间确认修改者身份。",
                "external_processes_en": "External processes with OS file permissions can still write directly; watcher reports post-hoc changes with unconfirmed actor identity.",
                "sandbox_copy_zh": "Agent 临时副本目录仅用于减少误改正式文件，不构成操作系统级隔离沙盒。",
                "sandbox_copy_en": "Temporary agent copy directories reduce accidental edits but are not an OS-level sandbox.",
            },
        }


# 按工作区路径缓存 ReviewService 实例（线程安全）
_SERVICE_CACHE_LOCK = threading.RLock()
_SERVICE_CACHE: Dict[str, ReviewService] = {}


def get_review_service(workspace_dir: Path, data_dir: Optional[Path] = None, *,
                       reconcile_on_init: bool = True) -> ReviewService:
    resolved_ws = workspace_dir.resolve()
    resolved_data = data_dir.resolve() if data_dir is not None else None
    key = f"{os.path.normcase(str(resolved_ws))}::{os.path.normcase(str(resolved_data)) if resolved_data else 'default'}"
    with _SERVICE_CACHE_LOCK:
        svc = _SERVICE_CACHE.get(key)
        if svc is None:
            # A cold preview must neither reconcile old writes nor suppress
            # normal startup recovery when the review desk is opened later.
            if not reconcile_on_init:
                return ReviewService(resolved_ws, data_dir=resolved_data, reconcile_on_init=False)
            svc = ReviewService(resolved_ws, data_dir=resolved_data)
            _SERVICE_CACHE[key] = svc
        return svc


def clear_review_service_cache() -> None:
    """测试重启恢复场景时清理进程内服务缓存，验证纯从磁盘/SQLite恢复状态（A25）。"""
    with _SERVICE_CACHE_LOCK:
        _SERVICE_CACHE.clear()
