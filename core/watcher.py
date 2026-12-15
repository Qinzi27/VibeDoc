# -*- coding: utf-8 -*-
"""
VibeDoc 外部 AI 实时盯盘与编辑轨迹回放引擎 (Live External-AI Watch & Edit Replay)

面向与 Codex (App / CLI)、Claude Code、Cursor、Antigravity 等外部应用的实时人机协作：
1. 基线快照 (v0 Baseline)：锁定工作区所有受支持文件的精准基线内容与 @AI:LOCK 指纹
2. 增量轮询与改动雷达 (Workspace Edit Radar)：低开销 mtime/size 探测，实时发现被外部 AI 修改/新建/删除的文件
3. 块级轨迹回放 (Step-by-Step Edit Timeline)：每次外部落盘自动记录 v1, v2, ... 步进快照、每步触及的语义模块及行级 Diff
4. 手术式控制 (Surgical Human Controls)：支持仅还原被篡改的 @AI:LOCK 区块（保留外部 AI 的合法改动）、回退任意历史步或基线 v0、认可当前改动并重设基线
"""

import hashlib
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.collab import _build_annotated_diff, review_ai_proposal
from core.languages import get_language_by_filename
from core.parser import parse_document
from core.platform_utils import is_path_within
from core.project import scan_workspace_files
from core.review_service import ReviewError, get_review_service

MAX_WATCH_FILES = 400
MAX_WATCH_FILE_BYTES = 512 * 1024  # 512 KB per text file
MAX_STEPS_PER_FILE = 40
MAX_EVENT_FEED = 60


def _sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def _fmt_time(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def _safe_read_text(path: Path) -> Optional[str]:
    try:
        st = path.stat()
        if st.st_size > MAX_WATCH_FILE_BYTES:
            return None
        # Keep the exact UTF-8 snapshot (including BOM and line endings) for replay.
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _review_text(snapshot: str) -> str:
    """Normalize for parsing and diffing only. Hash and restore the original bytes."""
    return snapshot.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _compute_touched_blocks(prev_text: str, new_text: str, filename: str) -> List[Dict[str, Any]]:
    """识别单步外部编辑具体触及了哪些语义模块（@AI:* 块或普通函数/章节模块）。"""
    prev_parsed = parse_document(prev_text, filename)
    new_parsed = parse_document(new_text, filename)

    prev_segs = prev_parsed.get("segments", [])
    new_segs = new_parsed.get("segments", [])

    prev_hashes = {s.get("block_hash") for s in prev_segs if s.get("block_hash")}
    new_hashes = {s.get("block_hash") for s in new_segs if s.get("block_hash")}

    prev_by_sig = {(s.get("tag") or "NONE", s.get("signature") or ""): s for s in prev_segs}
    new_by_sig = {(s.get("tag") or "NONE", s.get("signature") or ""): s for s in new_segs}

    touched: List[Dict[str, Any]] = []
    seen_keys = set()

    for seg in new_segs:
        bh = seg.get("block_hash") or ""
        if bh in prev_hashes:
            continue
        tag = seg.get("tag") if seg.get("kind") == "ai_block" else "NONE"
        sig = seg.get("signature") or f"Block L{seg['start_line']}-{seg['end_line']}"
        key = (tag, sig)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        existed = key in prev_by_sig
        touched.append({
            "tag": tag,
            "signature": sig,
            "change": "modified" if existed else "added",
            "start_line": seg["start_line"],
            "end_line": seg["end_line"],
        })

    for seg in prev_segs:
        bh = seg.get("block_hash") or ""
        if bh in new_hashes:
            continue
        tag = seg.get("tag") if seg.get("kind") == "ai_block" else "NONE"
        sig = seg.get("signature") or f"Block L{seg['start_line']}-{seg['end_line']}"
        key = (tag, sig)
        if key in seen_keys or key in new_by_sig:
            continue
        seen_keys.add(key)
        touched.append({
            "tag": tag,
            "signature": sig,
            "change": "removed",
            "start_line": seg["start_line"],
            "end_line": seg["end_line"],
        })

    return touched[:12]


@dataclass
class EditStep:
    step_num: int
    timestamp: float
    source: str  # "external_unknown" | "human_restore_lock" | "human_revert"
    content: str
    content_hash: str
    verdict: str
    step_diff_lines: List[Dict[str, Any]]
    step_diff_stats: Dict[str, Any]
    touched_blocks: List[Dict[str, Any]]
    violations_count: int
    warnings_count: int
    actor_confirmed: bool = False
    write_prevented: bool = False

    def to_public_dict(self, include_diff: bool = True) -> Dict[str, Any]:
        is_ext = self.source in ("external_unknown", "external_ai")
        out: Dict[str, Any] = {
            "step_num": self.step_num,
            "timestamp": int(self.timestamp),
            "time_str": _fmt_time(self.timestamp),
            "source": self.source,
            "actor_identity": "external_unknown" if is_ext else self.source,
            "actor_confirmed": False if is_ext else True,
            "actor_label_zh": "外部修改，来源未确认" if is_ext else ("人工恢复保护块" if self.source == "human_restore_lock" else "人工回退"),
            "actor_label_en": "External change (unconfirmed actor)" if is_ext else self.source,
            "observation_mode": "post_hoc_disk_observation" if is_ext else "managed_recovery",
            "write_prevented": False,
            "content_hash": self.content_hash,
            "verdict": self.verdict,
            "step_diff_stats": self.step_diff_stats,
            "touched_blocks": self.touched_blocks,
            "violations_count": self.violations_count,
            "warnings_count": self.warnings_count,
        }
        if include_diff:
            out["step_diff_lines"] = self.step_diff_lines
        return out


@dataclass
class WatchedFileState:
    rel_path: str
    existed_at_baseline: bool
    baseline_text: str
    baseline_hash: str
    current_text: str
    current_hash: str
    mtime_ns: int
    size_bytes: int
    deleted: bool = False
    last_edited_at: float = 0.0
    steps: List[EditStep] = field(default_factory=list)
    latest_review: Optional[Dict[str, Any]] = None


class CollabWatchManager:
    """进程级外部 AI 实时盯盘会话管理器（线程安全）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active: bool = False
        self._session_id: str = ""
        self._workspace_dir: Optional[Path] = None
        self._app_root_dir: Optional[Path] = None
        self._started_at: float = 0.0
        self._label: str = "External AI (Codex / Agent)"
        self._focus_file: str = ""
        self._files: Dict[str, WatchedFileState] = {}
        self._event_feed: List[Dict[str, Any]] = []

    def _snapshot_file(self, rel_path: str, full_path: Path) -> Optional[WatchedFileState]:
        text = _safe_read_text(full_path)
        if text is None:
            return None
        try:
            st = full_path.stat()
            mtime_ns = st.st_mtime_ns
            size_bytes = st.st_size
        except OSError:
            return None
        h = _sha16(text)
        return WatchedFileState(
            rel_path=rel_path,
            existed_at_baseline=True,
            baseline_text=text,
            baseline_hash=h,
            current_text=text,
            current_hash=h,
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
            deleted=False,
            last_edited_at=0.0,
        )

    def start_session(
        self,
        workspace_dir: Path,
        app_root_dir: Path,
        focus_file: str = "",
        label: str = "External AI (Codex / Agent)",
    ) -> Dict[str, Any]:
        with self._lock:
            ws = workspace_dir.resolve()
            root = app_root_dir.resolve()
            rel_files = scan_workspace_files(ws, root)
            if focus_file and focus_file not in rel_files and (ws / focus_file).is_file():
                rel_files.insert(0, focus_file)

            files_map: Dict[str, WatchedFileState] = {}
            for rel in rel_files[:MAX_WATCH_FILES]:
                snap = self._snapshot_file(rel, ws / rel)
                if snap is not None:
                    files_map[rel] = snap

            self._active = True
            self._session_id = uuid.uuid4().hex[:12]
            self._workspace_dir = ws
            self._app_root_dir = root
            self._started_at = time.time()
            self._label = (label or "External AI").strip()
            self._focus_file = focus_file
            self._files = files_map
            self._event_feed = []

            return self._build_status_payload(focus_file or self._focus_file)

    def stop_session(self, focus_file: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            self._active = False
            return self._build_status_payload(focus_file or self._focus_file)

    def _record_transition(
        self,
        fstate: WatchedFileState,
        new_text: str,
        new_mtime_ns: int,
        new_size: int,
        source: str,
        deleted: bool = False,
    ) -> None:
        now = time.time()
        prev_text = fstate.current_text
        new_hash = _sha16(new_text) if not deleted else "DELETED"

        before, after = _review_text(prev_text), _review_text(new_text)
        # 1. 计算针对基线 v0 的累计四重门禁审查
        review = review_ai_proposal(
            _review_text(fstate.baseline_text),
            after,
            filename=fstate.rel_path,
            auto_restore_locks=False,
        )

        # 2. 计算本步增量 Diff（prev_text -> new_text）与触及模块
        lock_ranges = [(ld["start_line"], ld["end_line"]) for ld in review.get("lock_details", [])]
        step_diff_lines, step_diff_stats = _build_annotated_diff(
            before, after, fstate.rel_path, lock_ranges
        )
        touched_blocks = _compute_touched_blocks(before, after, fstate.rel_path)

        step_num = len(fstate.steps) + 1
        step = EditStep(
            step_num=step_num,
            timestamp=now,
            source=source,
            content=new_text,
            content_hash=new_hash,
            verdict=review["verdict"],
            step_diff_lines=step_diff_lines,
            step_diff_stats=step_diff_stats,
            touched_blocks=touched_blocks,
            violations_count=len(review.get("violations", [])),
            warnings_count=len(review.get("warnings", [])),
        )
        fstate.steps.append(step)
        if len(fstate.steps) > MAX_STEPS_PER_FILE:
            fstate.steps = fstate.steps[-MAX_STEPS_PER_FILE:]

        fstate.current_text = new_text
        fstate.current_hash = new_hash
        fstate.mtime_ns = new_mtime_ns
        fstate.size_bytes = new_size
        fstate.deleted = deleted
        fstate.last_edited_at = now
        fstate.latest_review = review

        self._event_feed.insert(0, {
            "id": f"{fstate.rel_path}#{step_num}",
            "path": fstate.rel_path,
            "step_num": step_num,
            "timestamp": int(now),
            "time_str": _fmt_time(now),
            "source": source,
            "actor_identity": "external_unknown" if source in ("external_unknown", "external_ai") else source,
            "actor_confirmed": False if source in ("external_unknown", "external_ai") else True,
            "actor_label_zh": "外部修改，来源未确认（事后观测，未阻止落盘）" if source in ("external_unknown", "external_ai") else source,
            "actor_label_en": "External change, unconfirmed actor (post-hoc observation, not blocked)" if source in ("external_unknown", "external_ai") else source,
            "write_prevented": False,
            "verdict": review["verdict"],
            "step_added": step_diff_stats["added"],
            "step_removed": step_diff_stats["removed"],
            "touches_lock": step_diff_stats["touches_lock"],
            "touched_blocks": touched_blocks[:4],
            "violations_count": len(review.get("violations", [])),
        })
        if len(self._event_feed) > MAX_EVENT_FEED:
            self._event_feed = self._event_feed[:MAX_EVENT_FEED]

        # 事后外部变化同步写入统一审查历史（来源标记为 external_unknown，不伪装成事前审批）
        if source in ("external_unknown", "external_ai") and self._workspace_dir is not None:
            try:
                status_kind = "deleted" if deleted else ("created" if not fstate.existed_at_baseline else "modified")
                get_review_service(self._workspace_dir).record_external_observation(
                    rel_path=fstate.rel_path,
                    before_digest=hashlib.sha256(prev_text.encode("utf-8", errors="replace")).hexdigest(),
                    after_digest=hashlib.sha256(new_text.encode("utf-8", errors="replace")).hexdigest() if not deleted else "DELETED",
                    touched_blocks=touched_blocks[:6],
                    status_kind=status_kind,
                )
            except Exception:
                pass

    def poll(
        self,
        workspace_dir: Path,
        app_root_dir: Path,
        focus_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            ws = workspace_dir.resolve()
            if focus_file:
                self._focus_file = focus_file

            # 若未开启监听或工作区切换，不扫盘，直接返回当前状态
            if not self._active or self._workspace_dir is None or self._workspace_dir != ws:
                if self._workspace_dir is not None and self._workspace_dir != ws:
                    self._active = False
                return self._build_status_payload(self._focus_file)

            # 1. 扫描工作区文件列表以发现外部 AI 新建的文件
            current_rel_files = scan_workspace_files(ws, app_root_dir.resolve())
            if self._focus_file and self._focus_file not in current_rel_files and (ws / self._focus_file).is_file():
                current_rel_files.insert(0, self._focus_file)

            seen_paths = set()
            for rel in current_rel_files[:MAX_WATCH_FILES]:
                seen_paths.add(rel)
                full_path = ws / rel
                try:
                    st = full_path.stat()
                except OSError:
                    continue
                if st.st_size > MAX_WATCH_FILE_BYTES:
                    continue

                fstate = self._files.get(rel)
                if fstate is None:
                    # 外部 AI 新建的文件
                    new_text = _safe_read_text(full_path)
                    if new_text is None:
                        continue
                    fstate = WatchedFileState(
                        rel_path=rel,
                        existed_at_baseline=False,
                        baseline_text="",
                        baseline_hash=_sha16(""),
                        current_text="",
                        current_hash=_sha16(""),
                        mtime_ns=0,
                        size_bytes=0,
                    )
                    self._files[rel] = fstate
                    self._record_transition(fstate, new_text, st.st_mtime_ns, st.st_size, source="external_unknown")
                else:
                    # 仅当 mtime_ns 或 size 变化（或曾被删除后恢复）时才读盘算哈希
                    if fstate.deleted or st.st_mtime_ns != fstate.mtime_ns or st.st_size != fstate.size_bytes:
                        new_text = _safe_read_text(full_path)
                        if new_text is None:
                            continue
                        new_hash = _sha16(new_text)
                        if new_hash != fstate.current_hash or fstate.deleted:
                            self._record_transition(fstate, new_text, st.st_mtime_ns, st.st_size, source="external_unknown")
                        else:
                            fstate.mtime_ns = st.st_mtime_ns
                            fstate.size_bytes = st.st_size

            # 2. 检测已追踪文件是否被外部程序删除
            for rel, fstate in list(self._files.items()):
                if rel not in seen_paths and not fstate.deleted:
                    if not (ws / rel).exists():
                        self._record_transition(fstate, "", 0, 0, source="external_unknown", deleted=True)

            return self._build_status_payload(self._focus_file)

    def _save_recovery(
        self, ws: Path, fstate: WatchedFileState, text: str, source: str,
        expected_current_hash: Optional[str], restore_snapshot: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        # The UI may be one poll behind. The full digest also covers disk edits
        # made after the last poll, even if the client omitted its short hash.
        conflict = {"ok": False, "error": "document_conflict", "message": "磁盘文件已再次变化，请刷新后再恢复"}
        if expected_current_hash and expected_current_hash != fstate.current_hash:
            return conflict
        if fstate.deleted and (expected_current_hash != "DELETED" or restore_snapshot is None):
            return conflict
        expected_digest = "" if fstate.deleted else hashlib.sha256(fstate.current_text.encode("utf-8")).hexdigest()
        try:
            saved = get_review_service(ws).save_human_edit(
                rel_path=fstate.rel_path,
                new_text=text,
                channel=source,
                expected_base_digest=expected_digest,
                allow_create=fstate.deleted,
                restore_snapshot=restore_snapshot,
            )
        except ReviewError as err:
            if err.code in ("file_not_found", "document_conflict"):
                return conflict
            return {"ok": False, "error": err.code, "message": str(err)}

        if restore_snapshot is not None:
            snapshot = restore_snapshot.decode("utf-8")
        else:
            prefix = "\ufeff" if fstate.current_text.startswith("\ufeff") else ""
            snapshot = prefix + saved["raw_text"]
        # Re-read on the next poll so an external edit immediately after the
        # atomic replacement cannot be mistaken for this recovery operation.
        self._record_transition(fstate, snapshot, -1, len(snapshot.encode("utf-8")), source=source)
        return {
            **saved,
            "parsed": parse_document(_review_text(snapshot), filename=fstate.rel_path),
            "watch": self._build_status_payload(fstate.rel_path),
        }

    def restore_locks_for_file(
        self, workspace_dir: Path, rel_path: str, expected_current_hash: Optional[str] = None
    ) -> Dict[str, Any]:
        """手术式仅还原被外部修改篡改/折叠的 @AI:LOCK 保护块，完整保留其他合法改动。"""
        with self._lock:
            ws = workspace_dir.resolve()
            fstate = self._files.get(rel_path)
            if fstate is None or self._workspace_dir != ws:
                return {"ok": False, "error": "file_not_watched"}

            restored = review_ai_proposal(
                _review_text(fstate.baseline_text), _review_text(fstate.current_text),
                filename=rel_path, auto_restore_locks=True,
            )
            saved = self._save_recovery(
                ws, fstate, restored["final_text"], "human_restore_lock", expected_current_hash,
            )
            if saved["ok"]:
                saved["auto_restored_locks"] = restored["auto_restored_locks"]
            return saved

    def revert_file_to_step(
        self, workspace_dir: Path, rel_path: str, step_num: int = 0, expected_current_hash: Optional[str] = None
    ) -> Dict[str, Any]:
        """将文件精准回退到基线 v0 或编辑轨迹中的任意历史步 vK。"""
        with self._lock:
            ws = workspace_dir.resolve()
            fstate = self._files.get(rel_path)
            if fstate is None or self._workspace_dir != ws:
                return {"ok": False, "error": "file_not_watched"}

            # An absent version is different from an existing empty file.
            missing = {"ok": False, "error": "snapshot_missing", "message": "此版本没有可恢复的文件内容"}
            if step_num <= 0:
                if not fstate.existed_at_baseline:
                    return missing
                target_text = fstate.baseline_text
            else:
                matched = next((s for s in fstate.steps if s.step_num == step_num), None)
                if matched is None:
                    return {"ok": False, "error": "step_not_found"}
                if matched.content_hash == "DELETED":
                    return missing
                target_text = matched.content

            saved = self._save_recovery(
                ws, fstate, target_text.removeprefix("\ufeff"), "human_revert", expected_current_hash,
                restore_snapshot=target_text.encode("utf-8"),
            )
            if saved["ok"]:
                saved["reverted_to_step"] = step_num
            return saved

    def rebaseline_file(self, workspace_dir: Path, rel_path: str) -> Dict[str, Any]:
        """人类认可外部 AI 当前编辑结果，将其提升为新的 v0 基线。"""
        with self._lock:
            ws = workspace_dir.resolve()
            target = (ws / rel_path).resolve()
            if not is_path_within(target, ws) or not target.is_file():
                return {"ok": False, "error": "invalid_target"}
            snap = self._snapshot_file(rel_path, target)
            if snap is None:
                return {"ok": False, "error": "read_failed"}
            self._files[rel_path] = snap
            self._event_feed = [e for e in self._event_feed if e["path"] != rel_path]
            return {
                "ok": True,
                "path": rel_path,
                "watch": self._build_status_payload(rel_path),
            }

    def _build_status_payload(self, focus_file: str) -> Dict[str, Any]:
        changed_files: List[Dict[str, Any]] = []
        total_steps = 0

        for rel, fstate in self._files.items():
            total_steps += len(fstate.steps)
            has_diff = (fstate.current_hash != fstate.baseline_hash) or fstate.deleted or (not fstate.existed_at_baseline)
            if not has_diff and not fstate.steps:
                continue
            rev = fstate.latest_review or review_ai_proposal(
                _review_text(fstate.baseline_text), _review_text(fstate.current_text),
                filename=rel, auto_restore_locks=False
            )
            fstate.latest_review = rev
            lang_spec = get_language_by_filename(rel)
            status_kind = "deleted" if fstate.deleted else ("created" if not fstate.existed_at_baseline else "modified")
            latest_step = fstate.steps[-1] if fstate.steps else None
            changed_files.append({
                "path": rel,
                "icon": lang_spec.icon if lang_spec else "📄",
                "lang_tag": lang_spec.tag if lang_spec else "TXT",
                "status": status_kind,
                "has_changes": has_diff,
                "verdict": rev["verdict"],
                "lock_preserved": rev["lock_preserved"],
                "constraint_passed": rev["constraint_passed"],
                "scope_clean": rev["scope_clean"],
                "violations_count": len(rev.get("violations", [])),
                "warnings_count": len(rev.get("warnings", [])),
                "diff_stats": rev["diff_stats"],
                "step_count": len(fstate.steps),
                "last_edited_at": int(fstate.last_edited_at),
                "last_edited_str": _fmt_time(fstate.last_edited_at) if fstate.last_edited_at else "-",
                "touched_blocks": latest_step.touched_blocks[:4] if latest_step else [],
                "baseline_hash": fstate.baseline_hash,
                "current_hash": fstate.current_hash,
            })

        changed_files.sort(key=lambda item: item["last_edited_at"], reverse=True)

        # 构建当前关注文件的完整回放详情
        focus_detail = None
        target_rel = focus_file if (focus_file and focus_file in self._files) else (
            changed_files[0]["path"] if changed_files else ""
        )
        if target_rel and target_rel in self._files:
            fs = self._files[target_rel]
            rev = fs.latest_review or review_ai_proposal(
                _review_text(fs.baseline_text), _review_text(fs.current_text),
                filename=target_rel, auto_restore_locks=False
            )
            fs.latest_review = rev
            focus_detail = {
                "path": target_rel,
                "existed_at_baseline": fs.existed_at_baseline,
                "deleted": fs.deleted,
                "baseline_hash": fs.baseline_hash,
                "current_hash": fs.current_hash,
                "has_changes": (fs.current_hash != fs.baseline_hash) or fs.deleted,
                "steps": [s.to_public_dict(include_diff=True) for s in fs.steps],
                "baseline_review": rev,
            }

        return {
            "ok": True,
            "active": self._active,
            "session_id": self._session_id,
            "workspace": str(self._workspace_dir) if self._workspace_dir else "",
            "label": self._label,
            "started_at": int(self._started_at) if self._started_at else 0,
            "started_str": _fmt_time(self._started_at) if self._started_at else "",
            "tracked_files_count": len(self._files),
            "changed_files_count": sum(1 for c in changed_files if c["has_changes"]),
            "total_steps": total_steps,
            "changed_files": changed_files,
            "event_feed": self._event_feed[:30],
            "focus_detail": focus_detail,
            "observation_disclaimer_zh": "事后文件观察：仅发现已经落盘的变化，不阻止外部写入，且无法仅凭时间确认修改者身份。",
            "observation_disclaimer_en": "Post-hoc disk observation: detects written changes only; does not block writes or prove actor identity.",
            "limits": {
                "max_watch_files": MAX_WATCH_FILES,
                "max_watch_file_bytes": MAX_WATCH_FILE_BYTES,
                "max_steps_per_file": MAX_STEPS_PER_FILE,
                "max_event_feed": MAX_EVENT_FEED,
                "write_prevented": False,
                "persisted_in_review_history": True,
            },
        }


def build_external_agent_prompt(
    text: str,
    filename: str,
    workspace_path: str = "",
    task: str = "",
) -> str:
    """生成给 Codex / Claude Code / Cursor / Antigravity 直接在本地编辑的协作指令。"""
    parsed = parse_document(text, filename)
    locks = [s for s in parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
    edits = [s for s in parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "EDIT"]
    constraints = [s for s in parsed["segments"] if s["kind"] == "ai_block" and s["tag"] == "CONSTRAINT"]

    lines = [
        f"Please collaborate on `{filename}`" + (f" (workspace: `{workspace_path}`)" if workspace_path else "") + ".",
        "",
        "Follow VibeDoc @AI:* boundaries strictly (VibeDoc Live Watch is monitoring edits in real time):",
    ]
    if task.strip():
        lines.extend(["", f"Task:\n{task.strip()}"])
    if edits:
        lines.append("")
        lines.append("Priority @AI:EDIT targets (focus changes here):")
        for e in edits:
            lines.append(f"- L{e['start_line']}-{e['end_line']}: {e.get('signature', '')}")
    if locks:
        lines.append("")
        lines.append("Protected @AI:LOCK regions (DO NOT modify, rename, or delete):")
        for lk in locks:
            lines.append(f"- L{lk['start_line']}-{lk['end_line']}: {lk.get('signature', '')} [hash:{lk.get('block_hash', '')}]")
    if constraints:
        lines.append("")
        lines.append("Mandatory @AI:CONSTRAINT rules (MUST obey):")
        for c in constraints:
            lines.append(f"- {c.get('signature', '')} {c.get('purpose_comment', '')}".strip())
    lines.extend([
        "",
        "Preserve all existing @AI:* annotation markers and avoid modifying unrelated blocks outside @AI:EDIT.",
    ])
    return "\n".join(lines)
