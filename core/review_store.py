# -*- coding: utf-8 -*-
"""
VibeDoc 变更审查持久化存储引擎 (Change Review Persistent Store)

基于 Python 标准库 SQLite + 受管理快照/证据文件目录实现，零第三方依赖：
- 按工作区隔离存储于 `<user_data_dir>/review_data/<sha12>_<slug>/`（可通过 VIBEDOC_DATA_DIR 覆盖）
- 持久化对象：ResourceSnapshot、ReviewPolicy、TaskAuthorization、ChangeProposal、
  ProposalRevision、CheckResult、EvidenceRecord、DecisionRecord、ApplyReceipt、Observation、HistoryEvent
- 完整记录应用准备/落盘/回执状态，支持重启后识别中断的待核实操作 (needs_verification)
- 读取外部证据文件时动态校验存在性与 SHA-256 摘要，缺失或篡改不会伪装为有效证据
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from core.platform_utils import get_user_data_dir, is_path_within

STORE_SCHEMA_VERSION = 1


def now_ts() -> float:
    return time.time()


def now_iso(ts: Optional[float] = None) -> str:
    t = ts if ts is not None else time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def canonical_digest(obj: Any) -> str:
    return sha256_text(canonical_json(obj))


def _safe_slug(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (name or "workspace").strip())
    cleaned = cleaned.strip("._-") or "workspace"
    return cleaned[:48]


def workspace_storage_key(workspace_dir: Path) -> str:
    resolved = workspace_dir.resolve()
    norm = os.path.normcase(str(resolved))
    digest = hashlib.sha256(norm.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{digest}_{_safe_slug(resolved.name)}"


def atomic_write_bytes(target: Path, data: bytes, mode: Optional[int] = None) -> None:
    """同目录临时文件 + fsync + os.replace 原子写入字节。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".vibedoc-store-", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            if mode is not None:
                try:
                    os.chmod(tmp_path, mode)
                except OSError:
                    pass
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    target_path TEXT NOT NULL,
    content_kind TEXT NOT NULL,
    byte_digest TEXT NOT NULL,
    canonical_digest TEXT NOT NULL DEFAULT '',
    encoding TEXT NOT NULL DEFAULT 'utf-8',
    has_bom INTEGER NOT NULL DEFAULT 0,
    newline_style TEXT NOT NULL DEFAULT 'LF',
    has_trailing_newline INTEGER NOT NULL DEFAULT 1,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    blob_rel_path TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_ws_digest
    ON resource_snapshots(workspace_key, byte_digest);

CREATE TABLE IF NOT EXISTS review_policies (
    policy_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    workspace_key TEXT NOT NULL,
    target_path TEXT NOT NULL DEFAULT '*',
    template_kind TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    policy_digest TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_policies_ws_target
    ON review_policies(workspace_key, target_path, created_at DESC);

CREATE TABLE IF NOT EXISTS task_authorizations (
    auth_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    title TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    policy_id TEXT NOT NULL DEFAULT '',
    policy_digest TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    granted_by TEXT NOT NULL DEFAULT 'human_ui',
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    expires_at REAL,
    max_applies INTEGER,
    apply_count INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_ws_status
    ON task_authorizations(workspace_key, status, created_at DESC);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    target_path TEXT NOT NULL,
    content_kind TEXT NOT NULL,
    template_kind TEXT NOT NULL,
    current_revision INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'draft',
    title TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL DEFAULT 'human',
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    is_demo INTEGER NOT NULL DEFAULT 0,
    task_auth_id TEXT NOT NULL DEFAULT '',
    policy_id TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proposals_ws_updated
    ON proposals(workspace_key, updated_at DESC);

CREATE TABLE IF NOT EXISTS proposal_revisions (
    proposal_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    base_snapshot_id TEXT NOT NULL,
    base_digest TEXT NOT NULL,
    base_canonical_digest TEXT NOT NULL DEFAULT '',
    candidate_snapshot_id TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    candidate_canonical_digest TEXT NOT NULL DEFAULT '',
    policy_id TEXT NOT NULL,
    policy_digest TEXT NOT NULL,
    selected_groups_json TEXT NOT NULL DEFAULT '[]',
    change_groups_json TEXT NOT NULL DEFAULT '[]',
    diff_payload_json TEXT NOT NULL DEFAULT '{}',
    required_evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    required_evidence_digest TEXT NOT NULL DEFAULT '',
    checker_versions_json TEXT NOT NULL DEFAULT '{}',
    binding_digest TEXT NOT NULL,
    parent_revision INTEGER,
    mutation_note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY (proposal_id, revision)
);

CREATE TABLE IF NOT EXISTS check_results (
    check_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    checker_id TEXT NOT NULL,
    checker_version TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    handling TEXT NOT NULL,
    waivable INTEGER NOT NULL DEFAULT 0,
    scope_desc TEXT NOT NULL DEFAULT '',
    checked_digest TEXT NOT NULL DEFAULT '',
    summary_zh TEXT NOT NULL DEFAULT '',
    summary_en TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    output_text TEXT NOT NULL DEFAULT '',
    exit_code INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checks_prop_rev
    ON check_results(proposal_id, revision, created_at ASC);

CREATE TABLE IF NOT EXISTS evidence_records (
    evidence_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    proposal_id TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    evidence_type TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    input_path TEXT NOT NULL DEFAULT '',
    input_digest TEXT NOT NULL DEFAULT '',
    baseline_config_digest TEXT NOT NULL DEFAULT '',
    candidate_config_digest TEXT NOT NULL DEFAULT '',
    calculator_name TEXT NOT NULL DEFAULT '',
    calculator_version TEXT NOT NULL DEFAULT '',
    artifact_rel_path TEXT NOT NULL DEFAULT '',
    content_digest TEXT NOT NULL DEFAULT '',
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_prop_rev
    ON evidence_records(proposal_id, revision, created_at DESC);

CREATE TABLE IF NOT EXISTS decision_records (
    decision_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    decision TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    reason TEXT NOT NULL DEFAULT '',
    binding_digest TEXT NOT NULL,
    base_digest TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    policy_digest TEXT NOT NULL,
    required_evidence_digest TEXT NOT NULL DEFAULT '',
    waived_check_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_prop_rev
    ON decision_records(proposal_id, revision, created_at DESC);

CREATE TABLE IF NOT EXISTS apply_operations (
    receipt_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL DEFAULT '',
    workspace_key TEXT NOT NULL,
    proposal_id TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    target_path TEXT NOT NULL,
    channel TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL,
    before_snapshot_id TEXT NOT NULL DEFAULT '',
    after_snapshot_id TEXT NOT NULL DEFAULT '',
    before_digest TEXT NOT NULL DEFAULT '',
    after_digest TEXT NOT NULL DEFAULT '',
    expected_after_digest TEXT NOT NULL DEFAULT '',
    binding_digest TEXT NOT NULL DEFAULT '',
    task_auth_id TEXT NOT NULL DEFAULT '',
    decision_id TEXT NOT NULL DEFAULT '',
    checks_summary_json TEXT NOT NULL DEFAULT '[]',
    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    cleanup_warnings_json TEXT NOT NULL DEFAULT '[]',
    reconciliation_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_apply_ws_created
    ON apply_operations(workspace_key, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_apply_idem
    ON apply_operations(workspace_key, idempotency_key);

CREATE TABLE IF NOT EXISTS observations (
    observation_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    proposal_id TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    target_path TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL,
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    facts_json TEXT NOT NULL DEFAULT '[]',
    interpretation TEXT NOT NULL DEFAULT '',
    uncertainties_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_obs_prop
    ON observations(proposal_id, revision, created_at DESC);

CREATE TABLE IF NOT EXISTS history_events (
    event_id TEXT PRIMARY KEY,
    workspace_key TEXT NOT NULL,
    target_path TEXT NOT NULL DEFAULT '',
    proposal_id TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL,
    actor_kind TEXT NOT NULL DEFAULT 'system',
    source_kind TEXT NOT NULL DEFAULT 'host',
    verified_by_host INTEGER NOT NULL DEFAULT 1,
    summary_zh TEXT NOT NULL DEFAULT '',
    summary_en TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_ws_created
    ON history_events(workspace_key, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_history_target
    ON history_events(workspace_key, target_path, created_at DESC);
"""


class ReviewStateChanged(ValueError):
    """A completed check run lost its revision or policy before it could be saved."""


class ReviewStore:
    """按工作区隔离的 SQLite + 文件快照持久化存储。"""

    def __init__(self, workspace_dir: Path, data_dir: Optional[Path] = None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_key = workspace_storage_key(self.workspace_dir)
        self._lock = threading.RLock()
        self.storage_fallback_reason = ""

        candidates: List[Tuple[Path, str]] = []
        if data_dir is not None:
            candidates.append((data_dir.resolve() / "review_data" / self.workspace_key, ""))
        else:
            candidates.append((get_user_data_dir() / "review_data" / self.workspace_key, ""))
            candidates.append((self.workspace_dir / ".vibedoc" / "review_data", "fallback_workspace_vibedoc"))
            candidates.append((Path(tempfile.gettempdir()) / "vibedoc_review_data" / self.workspace_key, "fallback_tempdir"))

        last_err: Optional[Exception] = None
        for root_cand, fallback_tag in candidates:
            self.root_dir = root_cand
            self.db_path = self.root_dir / "review.db"
            self.snapshots_dir = self.root_dir / "snapshots"
            self.evidence_dir = self.root_dir / "evidence"
            try:
                self._init_storage()
                self.storage_fallback_reason = fallback_tag
                return
            except (OSError, sqlite3.Error) as err:
                last_err = err
                continue
        raise RuntimeError(f"Unable to initialize ReviewStore storage: {last_err}")

    def _init_storage(self) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            cur = conn.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'")
            row = cur.fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                    (str(STORE_SCHEMA_VERSION),),
                )
                conn.execute(f"PRAGMA user_version = {STORE_SCHEMA_VERSION}")
            conn.commit()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("PRAGMA journal_mode = WAL")
                yield conn
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # ResourceSnapshot & immutable blob storage
    # -------------------------------------------------------------------------
    def save_snapshot(
        self,
        target_path: str,
        content_kind: str,
        raw_bytes: bytes,
        *,
        canonical_digest_val: str = "",
        encoding: str = "utf-8",
        has_bom: bool = False,
        newline_style: str = "LF",
        has_trailing_newline: bool = True,
    ) -> Dict[str, Any]:
        byte_digest = sha256_bytes(raw_bytes)
        blob_rel = f"snapshots/{byte_digest}.blob"
        blob_full = self.root_dir / blob_rel
        if not blob_full.exists():
            atomic_write_bytes(blob_full, raw_bytes)

        snapshot_id = f"snap_{uuid.uuid4().hex[:14]}"
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO resource_snapshots(
                    snapshot_id, workspace_key, target_path, content_kind,
                    byte_digest, canonical_digest, encoding, has_bom,
                    newline_style, has_trailing_newline, size_bytes, blob_rel_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    self.workspace_key,
                    target_path,
                    content_kind,
                    byte_digest,
                    canonical_digest_val,
                    encoding,
                    1 if has_bom else 0,
                    newline_style,
                    1 if has_trailing_newline else 0,
                    len(raw_bytes),
                    blob_rel,
                    ts,
                ),
            )
            conn.commit()
        return {
            "snapshot_id": snapshot_id,
            "workspace_key": self.workspace_key,
            "target_path": target_path,
            "content_kind": content_kind,
            "byte_digest": byte_digest,
            "canonical_digest": canonical_digest_val,
            "encoding": encoding,
            "has_bom": has_bom,
            "newline_style": newline_style,
            "has_trailing_newline": has_trailing_newline,
            "size_bytes": len(raw_bytes),
            "blob_rel_path": blob_rel,
            "created_at": ts,
        }

    def get_snapshot(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM resource_snapshots WHERE snapshot_id = ? AND workspace_key = ?",
                (snapshot_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["has_bom"] = bool(d["has_bom"])
        d["has_trailing_newline"] = bool(d["has_trailing_newline"])
        return d

    def read_snapshot_bytes(self, snapshot_id: str) -> Optional[bytes]:
        snap = self.get_snapshot(snapshot_id)
        if not snap:
            return None
        blob_full = (self.root_dir / snap["blob_rel_path"]).resolve()
        if not is_path_within(blob_full, self.root_dir) or not blob_full.is_file():
            return None
        raw = blob_full.read_bytes()
        if sha256_bytes(raw) != snap["byte_digest"]:
            return None
        return raw

    # -------------------------------------------------------------------------
    # ReviewPolicy
    # -------------------------------------------------------------------------
    def save_policy(
        self,
        *,
        target_path: str,
        template_kind: str,
        policy_data: Dict[str, Any],
        policy_id: Optional[str] = None,
        version: int = 1,
    ) -> Dict[str, Any]:
        pid = policy_id or f"pol_{uuid.uuid4().hex[:12]}"
        pol_json = canonical_json(policy_data)
        pol_digest = sha256_text(pol_json)
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO review_policies(
                    policy_id, version, workspace_key, target_path,
                    template_kind, policy_json, policy_digest, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, version, self.workspace_key, target_path, template_kind, pol_json, pol_digest, ts),
            )
            conn.commit()
        return {
            "policy_id": pid,
            "version": version,
            "workspace_key": self.workspace_key,
            "target_path": target_path,
            "template_kind": template_kind,
            "policy": policy_data,
            "policy_digest": pol_digest,
            "created_at": ts,
        }

    def get_policy(self, policy_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM review_policies WHERE policy_id = ? AND workspace_key = ?",
                (policy_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["policy"] = json.loads(d.pop("policy_json"))
        return d

    # -------------------------------------------------------------------------
    # TaskAuthorization
    # -------------------------------------------------------------------------
    def save_task_authorization(
        self,
        *,
        title: str,
        scope: Dict[str, Any],
        policy_id: str = "",
        policy_digest: str = "",
        granted_by: str = "human_ui",
        verified_by_host: bool = True,
        expires_at: Optional[float] = None,
        max_applies: Optional[int] = None,
        reason: str = "",
        auth_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = auth_id or f"auth_{uuid.uuid4().hex[:12]}"
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_authorizations(
                    auth_id, workspace_key, title, scope_json, policy_id, policy_digest,
                    status, granted_by, verified_by_host, expires_at, max_applies,
                    apply_count, reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    aid,
                    self.workspace_key,
                    title,
                    canonical_json(scope),
                    policy_id,
                    policy_digest,
                    granted_by,
                    1 if verified_by_host else 0,
                    expires_at,
                    max_applies,
                    reason,
                    ts,
                    ts,
                ),
            )
            conn.commit()
        return self.get_task_authorization(aid)  # type: ignore[return-value]

    def get_task_authorization(self, auth_id: str) -> Optional[Dict[str, Any]]:
        if not auth_id:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM task_authorizations WHERE auth_id = ? AND workspace_key = ?",
                (auth_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_auth(row)

    def list_task_authorizations(self, active_only: bool = False) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM task_authorizations WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if active_only:
            sql += " AND status = 'active'"
        sql += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_auth(r) for r in rows]

    def update_task_authorization_status(self, auth_id: str, status: str) -> Optional[Dict[str, Any]]:
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                "UPDATE task_authorizations SET status = ?, updated_at = ? WHERE auth_id = ? AND workspace_key = ?",
                (status, ts, auth_id, self.workspace_key),
            )
            conn.commit()
        return self.get_task_authorization(auth_id)

    def increment_task_authorization_apply(self, auth_id: str) -> None:
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE task_authorizations
                SET apply_count = apply_count + 1, updated_at = ?
                WHERE auth_id = ? AND workspace_key = ?
                """,
                (ts, auth_id, self.workspace_key),
            )
            conn.commit()

    def _row_to_auth(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["scope"] = json.loads(d.pop("scope_json"))
        d["verified_by_host"] = bool(d["verified_by_host"])
        return d

    # -------------------------------------------------------------------------
    # ChangeProposal & ProposalRevision
    # -------------------------------------------------------------------------
    def create_proposal_record(
        self,
        *,
        proposal_id: str,
        target_path: str,
        content_kind: str,
        template_kind: str,
        title: str,
        reason: str,
        source_kind: str,
        verified_by_host: bool,
        is_demo: bool,
        task_auth_id: str,
        policy_id: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO proposals(
                    proposal_id, workspace_key, target_path, content_kind, template_kind,
                    current_revision, status, title, reason, source_kind, verified_by_host,
                    is_demo, task_auth_id, policy_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id,
                    self.workspace_key,
                    target_path,
                    content_kind,
                    template_kind,
                    title,
                    reason,
                    source_kind,
                    1 if verified_by_host else 0,
                    1 if is_demo else 0,
                    task_auth_id,
                    policy_id,
                    canonical_json(metadata or {}),
                    ts,
                    ts,
                ),
            )
            conn.commit()
        return self.get_proposal_record(proposal_id)  # type: ignore[return-value]

    def save_proposal_revision(
        self,
        *,
        proposal_id: str,
        revision: int,
        base_snapshot_id: str,
        base_digest: str,
        base_canonical_digest: str,
        candidate_snapshot_id: str,
        candidate_digest: str,
        candidate_canonical_digest: str,
        policy_id: str,
        policy_digest: str,
        selected_groups: List[str],
        change_groups: List[Dict[str, Any]],
        diff_payload: Dict[str, Any],
        required_evidence_ids: List[str],
        required_evidence_digest: str,
        checker_versions: Dict[str, str],
        binding_digest: str,
        parent_revision: Optional[int] = None,
        mutation_note: str = "",
    ) -> Dict[str, Any]:
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO proposal_revisions(
                    proposal_id, revision, base_snapshot_id, base_digest, base_canonical_digest,
                    candidate_snapshot_id, candidate_digest, candidate_canonical_digest,
                    policy_id, policy_digest, selected_groups_json, change_groups_json,
                    diff_payload_json, required_evidence_ids_json, required_evidence_digest,
                    checker_versions_json, binding_digest, parent_revision, mutation_note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id,
                    revision,
                    base_snapshot_id,
                    base_digest,
                    base_canonical_digest,
                    candidate_snapshot_id,
                    candidate_digest,
                    candidate_canonical_digest,
                    policy_id,
                    policy_digest,
                    canonical_json(selected_groups),
                    canonical_json(change_groups),
                    canonical_json(diff_payload),
                    canonical_json(required_evidence_ids),
                    required_evidence_digest,
                    canonical_json(checker_versions),
                    binding_digest,
                    parent_revision,
                    mutation_note,
                    ts,
                ),
            )
            conn.execute(
                """
                UPDATE proposals
                SET current_revision = ?, policy_id = ?, updated_at = ?
                WHERE proposal_id = ? AND workspace_key = ?
                """,
                (revision, policy_id, ts, proposal_id, self.workspace_key),
            )
            conn.commit()
        return self.get_proposal_revision(proposal_id, revision)  # type: ignore[return-value]

    def update_proposal_fields(self, proposal_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {"status", "policy_id", "task_auth_id", "template_kind", "title", "reason", "metadata_json"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_proposal_record(proposal_id)
        updates["updated_at"] = now_ts()
        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        params = list(updates.values()) + [proposal_id, self.workspace_key]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE proposals SET {set_clause} WHERE proposal_id = ? AND workspace_key = ?",
                params,
            )
            conn.commit()
        return self.get_proposal_record(proposal_id)

    def update_revision_bindings(
        self,
        proposal_id: str,
        revision: int,
        *,
        required_evidence_ids: Optional[List[str]] = None,
        required_evidence_digest: Optional[str] = None,
        checker_versions: Optional[Dict[str, str]] = None,
        binding_digest: Optional[str] = None,
        policy_id: Optional[str] = None,
        policy_digest: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        updates: Dict[str, Any] = {}
        if required_evidence_ids is not None:
            updates["required_evidence_ids_json"] = canonical_json(required_evidence_ids)
        if required_evidence_digest is not None:
            updates["required_evidence_digest"] = required_evidence_digest
        if checker_versions is not None:
            updates["checker_versions_json"] = canonical_json(checker_versions)
        if binding_digest is not None:
            updates["binding_digest"] = binding_digest
        if policy_id is not None:
            updates["policy_id"] = policy_id
        if policy_digest is not None:
            updates["policy_digest"] = policy_digest
        if not updates:
            return self.get_proposal_revision(proposal_id, revision)
        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        params = list(updates.values()) + [proposal_id, revision]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE proposal_revisions SET {set_clause} WHERE proposal_id = ? AND revision = ?",
                params,
            )
            conn.execute(
                "UPDATE proposals SET updated_at = ? WHERE proposal_id = ? AND workspace_key = ?",
                (now_ts(), proposal_id, self.workspace_key),
            )
            conn.commit()
        return self.get_proposal_revision(proposal_id, revision)

    def get_proposal_record(self, proposal_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM proposals WHERE proposal_id = ? AND workspace_key = ?",
                (proposal_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_proposal(row)

    def list_proposals(self, target_path: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM proposals WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if target_path:
            sql += " AND target_path = ?"
            params.append(target_path)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(limit, 200)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_proposal(r) for r in rows]

    def get_proposal_revision(self, proposal_id: str, revision: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM proposal_revisions WHERE proposal_id = ? AND revision = ?",
                (proposal_id, revision),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_revision(row)

    def list_proposal_revisions(self, proposal_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM proposal_revisions WHERE proposal_id = ? ORDER BY revision DESC",
                (proposal_id,),
            ).fetchall()
        return [self._row_to_revision(r) for r in rows]

    def _row_to_proposal(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["verified_by_host"] = bool(d["verified_by_host"])
        d["is_demo"] = bool(d["is_demo"])
        d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
        return d

    def _row_to_revision(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["selected_groups"] = json.loads(d.pop("selected_groups_json") or "[]")
        d["change_groups"] = json.loads(d.pop("change_groups_json") or "[]")
        d["diff_payload"] = json.loads(d.pop("diff_payload_json") or "{}")
        d["required_evidence_ids"] = json.loads(d.pop("required_evidence_ids_json") or "[]")
        d["checker_versions"] = json.loads(d.pop("checker_versions_json") or "{}")
        return d

    # -------------------------------------------------------------------------
    # CheckResults
    # -------------------------------------------------------------------------
    def replace_check_results(
        self, proposal_id: str, revision: int, checks: List[Dict[str, Any]],
        *, checked_revision: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        ts = now_ts()
        saved: List[Dict[str, Any]] = []
        with self._connect() as conn:
            if checked_revision is not None:
                # Publish results and their approval binding together, only if the
                # original revision, policy and evidence are still current.
                state = checked_revision
                updated = conn.execute(
                    """
                    UPDATE proposals SET updated_at = ?,
                        status = CASE WHEN status = 'draft' THEN 'reviewed' ELSE status END
                    WHERE proposal_id = ? AND workspace_key = ? AND current_revision = ? AND policy_id = ?
                        AND EXISTS (SELECT 1 FROM proposal_revisions
                                    WHERE proposal_id = ? AND revision = ? AND binding_digest = ?)
                    """,
                    (ts, proposal_id, self.workspace_key, revision, state["policy_id"],
                     proposal_id, revision, state["previous_binding"]),
                )
                if updated.rowcount != 1:
                    raise ReviewStateChanged("Proposal revision, policy or check results changed")
                conn.execute(
                    """
                    UPDATE proposal_revisions SET policy_id = ?, policy_digest = ?, selected_groups_json = ?,
                        change_groups_json = ?, diff_payload_json = ?, required_evidence_ids_json = ?,
                        required_evidence_digest = ?, checker_versions_json = ?, binding_digest = ?
                    WHERE proposal_id = ? AND revision = ?
                    """,
                    (state["policy_id"], state["policy_digest"], canonical_json(state["selected_groups"]),
                     canonical_json(state["change_groups"]), canonical_json(state["diff_payload"]),
                     canonical_json(state["required_evidence_ids"]), state["required_evidence_digest"],
                     canonical_json(state["checker_versions"]), state["binding_digest"], proposal_id, revision),
                )
            conn.execute(
                "DELETE FROM check_results WHERE proposal_id = ? AND revision = ?",
                (proposal_id, revision),
            )
            for chk in checks:
                cid = chk.get("check_id") or f"chk_{uuid.uuid4().hex[:12]}"
                rec = {
                    "check_id": cid,
                    "proposal_id": proposal_id,
                    "revision": revision,
                    "checker_id": str(chk["checker_id"]),
                    "checker_version": str(chk.get("checker_version", "1.0.0")),
                    "category": str(chk.get("category", "general")),
                    "status": str(chk["status"]),
                    "handling": str(chk.get("handling", "ALLOWED")),
                    "waivable": bool(chk.get("waivable", False)),
                    "scope_desc": str(chk.get("scope_desc", "")),
                    "checked_digest": str(chk.get("checked_digest", "")),
                    "summary_zh": str(chk.get("summary_zh", "")),
                    "summary_en": str(chk.get("summary_en", "")),
                    "details": chk.get("details") if isinstance(chk.get("details"), dict) else {},
                    "output_text": str(chk.get("output_text", "")),
                    "exit_code": chk.get("exit_code"),
                    "created_at": chk.get("created_at", ts),
                }
                conn.execute(
                    """
                    INSERT INTO check_results(
                        check_id, proposal_id, revision, checker_id, checker_version,
                        category, status, handling, waivable, scope_desc, checked_digest,
                        summary_zh, summary_en, details_json, output_text, exit_code, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec["check_id"],
                        proposal_id,
                        revision,
                        rec["checker_id"],
                        rec["checker_version"],
                        rec["category"],
                        rec["status"],
                        rec["handling"],
                        1 if rec["waivable"] else 0,
                        rec["scope_desc"],
                        rec["checked_digest"],
                        rec["summary_zh"],
                        rec["summary_en"],
                        canonical_json(rec["details"]),
                        rec["output_text"],
                        rec["exit_code"],
                        rec["created_at"],
                    ),
                )
                saved.append(rec)
            if checked_revision is not None:
                self.append_history_event(connection=conn, **checked_revision["history_event"])
            conn.commit()
        return saved

    def list_check_results(self, proposal_id: str, revision: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM check_results WHERE proposal_id = ? AND revision = ? ORDER BY created_at ASC, rowid ASC",
                (proposal_id, revision),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["waivable"] = bool(d["waivable"])
            d["details"] = json.loads(d.pop("details_json") or "{}")
            out.append(d)
        return out

    # -------------------------------------------------------------------------
    # EvidenceRecords & managed artifact files
    # -------------------------------------------------------------------------
    def save_evidence(
        self,
        *,
        proposal_id: str,
        revision: int,
        evidence_type: str,
        source_kind: str,
        verified_by_host: bool,
        is_synthetic: bool,
        input_path: str,
        input_digest: str,
        baseline_config_digest: str,
        candidate_config_digest: str,
        calculator_name: str,
        calculator_version: str,
        artifact_payload: Dict[str, Any],
        summary: Dict[str, Any],
    ) -> Dict[str, Any]:
        eid = f"ev_{uuid.uuid4().hex[:14]}"
        raw_bytes = json.dumps(artifact_payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        content_digest = sha256_bytes(raw_bytes)
        art_rel = f"evidence/{eid}.json"
        atomic_write_bytes(self.root_dir / art_rel, raw_bytes)
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO evidence_records(
                    evidence_id, workspace_key, proposal_id, revision, evidence_type,
                    source_kind, verified_by_host, is_synthetic, input_path, input_digest,
                    baseline_config_digest, candidate_config_digest, calculator_name,
                    calculator_version, artifact_rel_path, content_digest, summary_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    self.workspace_key,
                    proposal_id,
                    revision,
                    evidence_type,
                    source_kind,
                    1 if verified_by_host else 0,
                    1 if is_synthetic else 0,
                    input_path,
                    input_digest,
                    baseline_config_digest,
                    candidate_config_digest,
                    calculator_name,
                    calculator_version,
                    art_rel,
                    content_digest,
                    canonical_json(summary),
                    ts,
                ),
            )
            conn.commit()
        return self.get_evidence(eid, include_artifact=True)  # type: ignore[return-value]

    def get_evidence(self, evidence_id: str, include_artifact: bool = False) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evidence_records WHERE evidence_id = ? AND workspace_key = ?",
                (evidence_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        return self._hydrate_evidence(row, include_artifact=include_artifact)

    def list_evidence(
        self,
        proposal_id: Optional[str] = None,
        revision: Optional[int] = None,
        include_artifact: bool = False,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM evidence_records WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if proposal_id is not None:
            sql += " AND proposal_id = ?"
            params.append(proposal_id)
        if revision is not None:
            sql += " AND revision = ?"
            params.append(revision)
        sql += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._hydrate_evidence(r, include_artifact=include_artifact) for r in rows]

    def _hydrate_evidence(self, row: sqlite3.Row, include_artifact: bool = False) -> Dict[str, Any]:
        d = dict(row)
        d["verified_by_host"] = bool(d["verified_by_host"])
        d["is_synthetic"] = bool(d["is_synthetic"])
        d["summary"] = json.loads(d.pop("summary_json") or "{}")
        art_rel = d.get("artifact_rel_path") or ""
        art_full = (self.root_dir / art_rel).resolve() if art_rel else None
        artifact_ok = False
        artifact_error = ""
        artifact_data = None
        if art_full and is_path_within(art_full, self.root_dir) and art_full.is_file():
            try:
                raw = art_full.read_bytes()
                actual_digest = sha256_bytes(raw)
                if actual_digest == d["content_digest"]:
                    artifact_ok = True
                    if include_artifact:
                        artifact_data = json.loads(raw.decode("utf-8"))
                else:
                    artifact_error = "artifact_digest_mismatch"
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
                artifact_error = f"artifact_read_error: {err}"
        else:
            artifact_error = "artifact_missing"
        d["artifact_available"] = artifact_ok
        d["artifact_error"] = artifact_error
        if include_artifact:
            d["artifact"] = artifact_data
        return d

    # -------------------------------------------------------------------------
    # DecisionRecords
    # -------------------------------------------------------------------------
    def save_decision(
        self,
        *,
        proposal_id: str,
        revision: int,
        decision: str,
        actor_kind: str,
        verified_by_host: bool,
        reason: str,
        binding_digest: str,
        base_digest: str,
        candidate_digest: str,
        policy_digest: str,
        required_evidence_digest: str = "",
        waived_check_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        did = f"dec_{uuid.uuid4().hex[:12]}"
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decision_records(
                    decision_id, workspace_key, proposal_id, revision, decision,
                    actor_kind, verified_by_host, reason, binding_digest, base_digest,
                    candidate_digest, policy_digest, required_evidence_digest,
                    waived_check_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    did,
                    self.workspace_key,
                    proposal_id,
                    revision,
                    decision,
                    actor_kind,
                    1 if verified_by_host else 0,
                    reason,
                    binding_digest,
                    base_digest,
                    candidate_digest,
                    policy_digest,
                    required_evidence_digest,
                    canonical_json(waived_check_ids or []),
                    ts,
                ),
            )
            conn.commit()
        return self.get_decision(did)  # type: ignore[return-value]

    def get_decision(self, decision_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decision_records WHERE decision_id = ? AND workspace_key = ?",
                (decision_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_decision(row)

    def list_decisions(self, proposal_id: str, revision: Optional[int] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM decision_records WHERE workspace_key = ? AND proposal_id = ?"
        params: List[Any] = [self.workspace_key, proposal_id]
        if revision is not None:
            sql += " AND revision = ?"
            params.append(revision)
        sql += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_decision(r) for r in rows]

    def _row_to_decision(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["verified_by_host"] = bool(d["verified_by_host"])
        d["waived_check_ids"] = json.loads(d.pop("waived_check_ids_json") or "[]")
        return d

    # -------------------------------------------------------------------------
    # ApplyOperations / ApplyReceipts & Crash Reconciliation
    # -------------------------------------------------------------------------
    def create_apply_operation(
        self,
        *,
        idempotency_key: str,
        proposal_id: str,
        revision: int,
        target_path: str,
        channel: str,
        actor_kind: str,
        verified_by_host: bool,
        before_snapshot_id: str,
        after_snapshot_id: str,
        before_digest: str,
        expected_after_digest: str,
        binding_digest: str,
        task_auth_id: str = "",
        decision_id: str = "",
        checks_summary: Optional[List[Dict[str, Any]]] = None,
        evidence_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        rid = f"rcpt_{uuid.uuid4().hex[:14]}"
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO apply_operations(
                    receipt_id, idempotency_key, workspace_key, proposal_id, revision,
                    target_path, channel, actor_kind, verified_by_host, status,
                    before_snapshot_id, after_snapshot_id, before_digest, after_digest,
                    expected_after_digest, binding_digest, task_auth_id, decision_id,
                    checks_summary_json, evidence_ids_json, error_code, error_message,
                    cleanup_warnings_json, reconciliation_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'preparing', ?, ?, ?, '', ?, ?, ?, ?, ?, ?, '', '', '[]', '{}', ?, ?)
                """,
                (
                    rid,
                    idempotency_key,
                    self.workspace_key,
                    proposal_id,
                    revision,
                    target_path,
                    channel,
                    actor_kind,
                    1 if verified_by_host else 0,
                    before_snapshot_id,
                    after_snapshot_id,
                    before_digest,
                    expected_after_digest,
                    binding_digest,
                    task_auth_id,
                    decision_id,
                    canonical_json(checks_summary or []),
                    canonical_json(evidence_ids or []),
                    ts,
                    ts,
                ),
            )
            conn.commit()
        return self.get_apply_operation(rid)  # type: ignore[return-value]

    def finalize_apply_operation(
        self,
        receipt_id: str,
        *,
        status: str,
        after_digest: str = "",
        error_code: str = "",
        error_message: str = "",
        cleanup_warnings: Optional[List[Dict[str, Any]]] = None,
        reconciliation: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE apply_operations
                SET status = ?, after_digest = ?, error_code = ?, error_message = ?,
                    cleanup_warnings_json = ?, reconciliation_json = ?, updated_at = ?
                WHERE receipt_id = ? AND workspace_key = ?
                """,
                (
                    status,
                    after_digest,
                    error_code,
                    error_message,
                    canonical_json(cleanup_warnings or []),
                    canonical_json(reconciliation or {}),
                    ts,
                    receipt_id,
                    self.workspace_key,
                ),
            )
            conn.commit()
        return self.get_apply_operation(receipt_id)

    def get_apply_operation(self, receipt_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM apply_operations WHERE receipt_id = ? AND workspace_key = ?",
                (receipt_id, self.workspace_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_receipt(row)

    def find_operation_by_idempotency_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        if not idempotency_key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM apply_operations
                WHERE workspace_key = ? AND idempotency_key = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (self.workspace_key, idempotency_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_receipt(row)

    def list_apply_operations(
        self,
        proposal_id: Optional[str] = None,
        target_path: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM apply_operations WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if proposal_id:
            sql += " AND proposal_id = ?"
            params.append(proposal_id)
        if target_path:
            sql += " AND target_path = ?"
            params.append(target_path)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(limit, 200)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_receipt(r) for r in rows]

    def reconcile_pending_operations(self) -> List[Dict[str, Any]]:
        """重启或检查时扫描未完成记录 (preparing/replaced)，比对真实磁盘 SHA-256 并标为 needs_verification。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM apply_operations
                WHERE workspace_key = ? AND status IN ('preparing', 'replaced')
                ORDER BY created_at ASC
                """,
                (self.workspace_key,),
            ).fetchall()
        reconciled: List[Dict[str, Any]] = []
        for row in rows:
            op = self._row_to_receipt(row)
            target = (self.workspace_dir / op["target_path"]).resolve()
            disk_digest = ""
            state = "file_missing"
            if is_path_within(target, self.workspace_dir) and target.is_file():
                try:
                    disk_digest = sha256_bytes(target.read_bytes())
                    if disk_digest == op["expected_after_digest"]:
                        state = "disk_matches_expected"
                    elif disk_digest == op["before_digest"]:
                        state = "disk_matches_before"
                    else:
                        state = "disk_diverged"
                except OSError:
                    state = "disk_unreadable"
            rec_info = {
                "checked_at": now_ts(),
                "observed_disk_digest": disk_digest,
                "reconciliation_state": state,
                "note_zh": {
                    "disk_matches_expected": "检测到中断写入操作：磁盘文件当前摘要与预期候选一致，但原回执记录未完整提交，请人工核实。",
                    "disk_matches_before": "检测到中断写入操作：磁盘文件仍与修改前基线一致，写入未落盘。",
                    "disk_diverged": "检测到中断写入操作：磁盘文件已发生变化，与预期前后版本均不一致，请立即核对。",
                    "file_missing": "检测到中断写入操作：目标文件不存在。",
                    "disk_unreadable": "检测到中断写入操作：无法读取目标文件。",
                }[state],
                "note_en": {
                    "disk_matches_expected": "Interrupted write detected: disk bytes match expected candidate digest, but receipt commit did not finish. Verify before proceeding.",
                    "disk_matches_before": "Interrupted write detected: disk bytes still match pre-apply baseline.",
                    "disk_diverged": "Interrupted write detected: disk bytes differ from both baseline and expected candidate.",
                    "file_missing": "Interrupted write detected: target file is missing.",
                    "disk_unreadable": "Interrupted write detected: target file cannot be read.",
                }[state],
            }
            updated = self.finalize_apply_operation(
                op["receipt_id"],
                status="needs_verification",
                after_digest=disk_digest,
                error_code="interrupted_apply_needs_verification",
                error_message=rec_info["note_zh"],
                reconciliation=rec_info,
            )
            self.append_history_event(
                target_path=op["target_path"],
                proposal_id=op["proposal_id"],
                revision=op["revision"],
                event_type="apply_needs_verification",
                actor_kind="system",
                source_kind="reconciler",
                verified_by_host=True,
                summary_zh=rec_info["note_zh"],
                summary_en=rec_info["note_en"],
                payload={"receipt_id": op["receipt_id"], "reconciliation": rec_info},
            )
            if updated:
                reconciled.append(updated)
        return reconciled

    def _row_to_receipt(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["verified_by_host"] = bool(d["verified_by_host"])
        d["checks_summary"] = json.loads(d.pop("checks_summary_json") or "[]")
        d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
        d["cleanup_warnings"] = json.loads(d.pop("cleanup_warnings_json") or "[]")
        d["reconciliation"] = json.loads(d.pop("reconciliation_json") or "{}")
        return d

    # -------------------------------------------------------------------------
    # Observations (facts / interpretation / uncertainties / suggestions)
    # -------------------------------------------------------------------------
    def save_observation(
        self,
        *,
        proposal_id: str,
        revision: int,
        target_path: str,
        source_kind: str,
        verified_by_host: bool,
        facts: List[Dict[str, Any]],
        interpretation: str,
        uncertainties: List[str],
        suggestions: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        oid = f"obs_{uuid.uuid4().hex[:12]}"
        ts = now_ts()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO observations(
                    observation_id, workspace_key, proposal_id, revision, target_path,
                    source_kind, verified_by_host, facts_json, interpretation,
                    uncertainties_json, suggestions_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    oid,
                    self.workspace_key,
                    proposal_id,
                    revision,
                    target_path,
                    source_kind,
                    1 if verified_by_host else 0,
                    canonical_json(facts),
                    interpretation,
                    canonical_json(uncertainties),
                    canonical_json(suggestions),
                    ts,
                ),
            )
            conn.commit()
        return {
            "observation_id": oid,
            "workspace_key": self.workspace_key,
            "proposal_id": proposal_id,
            "revision": revision,
            "target_path": target_path,
            "source_kind": source_kind,
            "verified_by_host": verified_by_host,
            "facts": facts,
            "interpretation": interpretation,
            "uncertainties": uncertainties,
            "suggestions": suggestions,
            "created_at": ts,
        }

    def list_observations(
        self,
        proposal_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM observations WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if proposal_id is not None:
            sql += " AND proposal_id = ?"
            params.append(proposal_id)
        if revision is not None:
            sql += " AND revision = ?"
            params.append(revision)
        sql += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["verified_by_host"] = bool(d["verified_by_host"])
            d["facts"] = json.loads(d.pop("facts_json") or "[]")
            d["uncertainties"] = json.loads(d.pop("uncertainties_json") or "[]")
            d["suggestions"] = json.loads(d.pop("suggestions_json") or "[]")
            out.append(d)
        return out

    # -------------------------------------------------------------------------
    # History Events
    # -------------------------------------------------------------------------
    def append_history_event(
        self,
        *,
        target_path: str,
        proposal_id: str = "",
        revision: int = 0,
        event_type: str,
        actor_kind: str = "system",
        source_kind: str = "host",
        verified_by_host: bool = True,
        summary_zh: str = "",
        summary_en: str = "",
        payload: Optional[Dict[str, Any]] = None,
        connection: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        eid = f"evt_{uuid.uuid4().hex[:14]}"
        ts = now_ts()
        with (self._connect() if connection is None else nullcontext(connection)) as conn:
            conn.execute(
                """
                INSERT INTO history_events(
                    event_id, workspace_key, target_path, proposal_id, revision,
                    event_type, actor_kind, source_kind, verified_by_host,
                    summary_zh, summary_en, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    self.workspace_key,
                    target_path,
                    proposal_id,
                    revision,
                    event_type,
                    actor_kind,
                    source_kind,
                    1 if verified_by_host else 0,
                    summary_zh,
                    summary_en,
                    canonical_json(payload or {}),
                    ts,
                ),
            )
            if connection is None:
                conn.commit()
        return {
            "event_id": eid,
            "workspace_key": self.workspace_key,
            "target_path": target_path,
            "proposal_id": proposal_id,
            "revision": revision,
            "event_type": event_type,
            "actor_kind": actor_kind,
            "source_kind": source_kind,
            "verified_by_host": verified_by_host,
            "summary_zh": summary_zh,
            "summary_en": summary_en,
            "payload": payload or {},
            "created_at": ts,
            "time_iso": now_iso(ts),
        }

    def list_history_events(
        self,
        *,
        target_path: Optional[str] = None,
        proposal_id: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM history_events WHERE workspace_key = ?"
        params: List[Any] = [self.workspace_key]
        if target_path:
            sql += " AND target_path = ?"
            params.append(target_path)
        if proposal_id:
            sql += " AND proposal_id = ?"
            params.append(proposal_id)
        if event_types:
            placeholders = ",".join("?" for _ in event_types)
            sql += f" AND event_type IN ({placeholders})"
            params.extend(event_types)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["verified_by_host"] = bool(d["verified_by_host"])
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            d["time_iso"] = now_iso(d["created_at"])
            out.append(d)
        return out
