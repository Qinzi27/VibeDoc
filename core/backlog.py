# -*- coding: utf-8 -*-
"""
VibeDoc 文件夹待定事项管理器 (Per-Workspace Backlog & Roadmap Store)

为每个打开的项目文件夹独立维护「待定事项列表」（未来计划新增的功能与应用）：
- 主存储路径：<workspace>/.vibedoc/backlog.json（延迟创建，仅在首次写入时落盘）
- 只读降级路径：~/.vibedoc/backlogs/<sha12>_<folder_name>.json（权限受限时自动回退）
- 线程安全 + 原子替换写入（临时文件 -> os.replace），零第三方依赖
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKLOG_VERSION = 1
VALID_CATEGORIES = ("feature", "app")
VALID_STATUSES = ("todo", "in_progress", "done")
VALID_PRIORITIES = ("high", "medium", "low")

_STORE_LOCK = threading.RLock()


def _now_ts() -> int:
    return int(time.time())


def _safe_slug(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (name or "workspace").strip())
    cleaned = cleaned.strip("._-") or "workspace"
    return cleaned[:48]


def get_primary_backlog_path(workspace_dir: Path) -> Path:
    return workspace_dir.resolve() / ".vibedoc" / "backlog.json"


def get_fallback_backlog_path(workspace_dir: Path) -> Path:
    resolved = workspace_dir.resolve()
    digest = hashlib.sha256(str(resolved).encode("utf-8", errors="replace")).hexdigest()[:12]
    slug = _safe_slug(resolved.name)
    return Path.home() / ".vibedoc" / "backlogs" / f"{digest}_{slug}.json"


def _normalize_category(value: Any, default: str = "feature") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_CATEGORIES:
        return raw
    if raw in ("feat", "func", "function", "功能"):
        return "feature"
    if raw in ("application", "tool", "plugin", "应用"):
        return "app"
    return default


def _normalize_status(value: Any, default: str = "todo") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_STATUSES:
        return raw
    if raw in ("pending", "open", "backlog", "待定"):
        return "todo"
    if raw in ("doing", "wip", "active", "进行中"):
        return "in_progress"
    if raw in ("completed", "complete", "finished", "已完成"):
        return "done"
    return default


def _normalize_priority(value: Any, default: str = "medium") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_PRIORITIES:
        return raw
    if raw in ("p0", "p1", "urgent", "高"):
        return "high"
    if raw in ("p2", "normal", "中"):
        return "medium"
    if raw in ("p3", "minor", "低"):
        return "low"
    return default


def _normalize_tags(raw_tags: Any) -> List[str]:
    if isinstance(raw_tags, str):
        parts = re.split(r"[,，、;；]+", raw_tags)
    elif isinstance(raw_tags, (list, tuple)):
        parts = [str(t) for t in raw_tags]
    else:
        parts = []
    out: List[str] = []
    seen = set()
    for part in parts:
        cleaned = part.strip().lstrip("#")[:32]
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            out.append(cleaned)
        if len(out) >= 12:
            break
    return out


def _normalize_linked_file(raw_path: Any) -> str:
    text = str(raw_path or "").strip().replace("\\", "/")
    if not text:
        return ""
    # 拒绝路径穿越片段，保持纯工作区相对路径
    parts = [p for p in text.split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)[:260]


def _normalize_item(raw: Dict[str, Any], fallback_ts: Optional[int] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title", "")).strip()
    if not title:
        return None
    ts = fallback_ts if fallback_ts is not None else _now_ts()
    item_id = str(raw.get("id", "")).strip() or f"bl_{uuid.uuid4().hex[:8]}"
    notes = str(raw.get("notes", "") or "").strip()[:4000]
    created_at = raw.get("created_at")
    updated_at = raw.get("updated_at")
    try:
        created_at = int(created_at) if created_at is not None else ts
    except (TypeError, ValueError):
        created_at = ts
    try:
        updated_at = int(updated_at) if updated_at is not None else created_at
    except (TypeError, ValueError):
        updated_at = created_at
    return {
        "id": item_id,
        "title": title[:240],
        "category": _normalize_category(raw.get("category")),
        "status": _normalize_status(raw.get("status")),
        "priority": _normalize_priority(raw.get("priority")),
        "notes": notes,
        "linked_file": _normalize_linked_file(raw.get("linked_file")),
        "tags": _normalize_tags(raw.get("tags")),
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _compute_summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    todo = sum(1 for it in items if it["status"] == "todo")
    in_progress = sum(1 for it in items if it["status"] == "in_progress")
    done = sum(1 for it in items if it["status"] == "done")
    by_category = {
        "feature": sum(1 for it in items if it["category"] == "feature"),
        "app": sum(1 for it in items if it["category"] == "app"),
    }
    active_by_category = {
        "feature": sum(1 for it in items if it["category"] == "feature" and it["status"] != "done"),
        "app": sum(1 for it in items if it["category"] == "app" and it["status"] != "done"),
    }
    return {
        "total": len(items),
        "todo": todo,
        "in_progress": in_progress,
        "done": done,
        "active": todo + in_progress,
        "by_category": by_category,
        "active_by_category": active_by_category,
    }


def _read_store_unlocked(workspace_dir: Path) -> Tuple[List[Dict[str, Any]], Path, str, bool]:
    primary = get_primary_backlog_path(workspace_dir)
    fallback = get_fallback_backlog_path(workspace_dir)

    source_path = primary
    storage_mode = "workspace"
    exists = False

    if primary.exists() and primary.is_file():
        source_path = primary
        storage_mode = "workspace"
        exists = True
    elif fallback.exists() and fallback.is_file():
        source_path = fallback
        storage_mode = "user_home"
        exists = True

    if not exists:
        return [], primary, "workspace", False

    try:
        raw_data = json.loads(source_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return [], source_path, storage_mode, True

    raw_items = raw_data.get("items", []) if isinstance(raw_data, dict) else []
    items: List[Dict[str, Any]] = []
    seen_ids = set()
    for raw in raw_items:
        norm = _normalize_item(raw)
        if not norm:
            continue
        if norm["id"] in seen_ids:
            norm["id"] = f"bl_{uuid.uuid4().hex[:8]}"
        seen_ids.add(norm["id"])
        items.append(norm)
    return items, source_path, storage_mode, True


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex[:6]}.tmp")
    raw = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp_path.write_text(raw, encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _write_store_unlocked(workspace_dir: Path, items: List[Dict[str, Any]]) -> Tuple[Path, str]:
    resolved = workspace_dir.resolve()
    document = {
        "version": BACKLOG_VERSION,
        "workspace_name": resolved.name,
        "updated_at": _now_ts(),
        "items": items,
    }
    primary = get_primary_backlog_path(resolved)
    try:
        _atomic_write_json(primary, document)
        return primary, "workspace"
    except OSError:
        fallback = get_fallback_backlog_path(resolved)
        _atomic_write_json(fallback, document)
        return fallback, "user_home"


def _build_payload(
    workspace_dir: Path,
    items: List[Dict[str, Any]],
    storage_path: Path,
    storage_mode: str,
    exists: bool,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    resolved = workspace_dir.resolve()
    home_str = str(Path.home())
    full_storage = str(storage_path)
    display_storage = (
        ".vibedoc/backlog.json"
        if storage_mode == "workspace"
        else ("~" + full_storage[len(home_str):] if full_storage.startswith(home_str) else full_storage)
    )
    payload: Dict[str, Any] = {
        "ok": True,
        "workspace_name": resolved.name,
        "workspace_path": str(resolved),
        "storage_path": full_storage,
        "storage_display": display_storage,
        "storage_mode": storage_mode,
        "persisted": exists,
        "summary": _compute_summary(items),
        "items": items,
    }
    if extra:
        payload.update(extra)
    return payload


def load_backlog(workspace_dir: Path) -> Dict[str, Any]:
    """读取当前文件夹的待定事项列表（不产生额外落盘文件）。"""
    with _STORE_LOCK:
        items, path, mode, exists = _read_store_unlocked(workspace_dir)
        return _build_payload(workspace_dir, items, path, mode, exists)


def add_item(
    workspace_dir: Path,
    title: str,
    category: str = "feature",
    priority: str = "medium",
    status: str = "todo",
    notes: str = "",
    linked_file: str = "",
    tags: Any = None,
) -> Dict[str, Any]:
    """为当前文件夹新增一条待定事项并持久化。"""
    clean_title = str(title or "").strip()
    if not clean_title:
        return {"ok": False, "error": "待定事项标题不能为空 / Title cannot be empty"}

    now = _now_ts()
    new_item = _normalize_item(
        {
            "id": f"bl_{uuid.uuid4().hex[:8]}",
            "title": clean_title,
            "category": category,
            "status": status,
            "priority": priority,
            "notes": notes,
            "linked_file": linked_file,
            "tags": tags,
            "created_at": now,
            "updated_at": now,
        },
        fallback_ts=now,
    )
    assert new_item is not None

    with _STORE_LOCK:
        items, _, _, _ = _read_store_unlocked(workspace_dir)
        # 新建条目插在未完成列表顶部，便于立即看到
        items.insert(0, new_item)
        path, mode = _write_store_unlocked(workspace_dir, items)
        return _build_payload(workspace_dir, items, path, mode, True, extra={"item": new_item})


def update_item(workspace_dir: Path, item_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    """按 ID 更新一条待定事项的字段。"""
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return {"ok": False, "error": "Missing item id"}
    if not isinstance(patch, dict):
        return {"ok": False, "error": "Invalid patch payload"}

    with _STORE_LOCK:
        items, _, _, _ = _read_store_unlocked(workspace_dir)
        target_idx = next((idx for idx, it in enumerate(items) if it["id"] == clean_id), -1)
        if target_idx < 0:
            return {"ok": False, "error": f"Item not found: {clean_id}"}

        cur = dict(items[target_idx])
        if "title" in patch:
            new_title = str(patch.get("title") or "").strip()
            if not new_title:
                return {"ok": False, "error": "待定事项标题不能为空 / Title cannot be empty"}
            cur["title"] = new_title[:240]
        if "category" in patch:
            cur["category"] = _normalize_category(patch.get("category"), default=cur["category"])
        if "status" in patch:
            cur["status"] = _normalize_status(patch.get("status"), default=cur["status"])
        if "priority" in patch:
            cur["priority"] = _normalize_priority(patch.get("priority"), default=cur["priority"])
        if "notes" in patch:
            cur["notes"] = str(patch.get("notes") or "").strip()[:4000]
        if "linked_file" in patch:
            cur["linked_file"] = _normalize_linked_file(patch.get("linked_file"))
        if "tags" in patch:
            cur["tags"] = _normalize_tags(patch.get("tags"))

        cur["updated_at"] = _now_ts()
        items[target_idx] = cur
        path, mode = _write_store_unlocked(workspace_dir, items)
        return _build_payload(workspace_dir, items, path, mode, True, extra={"item": cur})


def delete_item(workspace_dir: Path, item_id: str) -> Dict[str, Any]:
    """删除指定 ID 的待定事项。"""
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return {"ok": False, "error": "Missing item id"}

    with _STORE_LOCK:
        items, _, _, _ = _read_store_unlocked(workspace_dir)
        next_items = [it for it in items if it["id"] != clean_id]
        if len(next_items) == len(items):
            return {"ok": False, "error": f"Item not found: {clean_id}"}
        path, mode = _write_store_unlocked(workspace_dir, next_items)
        return _build_payload(workspace_dir, next_items, path, mode, True, extra={"deleted_id": clean_id})


def reorder_items(
    workspace_dir: Path,
    ordered_ids: Optional[List[str]] = None,
    item_id: Optional[str] = None,
    direction: Optional[str] = None,
) -> Dict[str, Any]:
    """重新排序待定事项（支持传入完整 ID 序列，或单条 up/down 移动）。"""
    with _STORE_LOCK:
        items, _, _, _ = _read_store_unlocked(workspace_dir)
        if isinstance(ordered_ids, list) and ordered_ids:
            by_id = {it["id"]: it for it in items}
            next_items: List[Dict[str, Any]] = []
            seen = set()
            for raw_id in ordered_ids:
                sid = str(raw_id or "").strip()
                if sid in by_id and sid not in seen:
                    next_items.append(by_id[sid])
                    seen.add(sid)
            for it in items:
                if it["id"] not in seen:
                    next_items.append(it)
            items = next_items
        elif item_id and direction in ("up", "down"):
            idx = next((i for i, it in enumerate(items) if it["id"] == item_id), -1)
            if idx < 0:
                return {"ok": False, "error": f"Item not found: {item_id}"}
            swap_idx = idx - 1 if direction == "up" else idx + 1
            if 0 <= swap_idx < len(items):
                items[idx], items[swap_idx] = items[swap_idx], items[idx]
        else:
            return {"ok": False, "error": "Provide ordered_ids or (id, direction)"}

        path, mode = _write_store_unlocked(workspace_dir, items)
        return _build_payload(workspace_dir, items, path, mode, True)


def clear_done_items(workspace_dir: Path) -> Dict[str, Any]:
    """清理当前文件夹下所有已完成的待定事项。"""
    with _STORE_LOCK:
        items, path, mode, exists = _read_store_unlocked(workspace_dir)
        remaining = [it for it in items if it["status"] != "done"]
        removed = len(items) - len(remaining)
        if removed == 0:
            return _build_payload(workspace_dir, items, path, mode, exists, extra={"removed_count": 0})
        path, mode = _write_store_unlocked(workspace_dir, remaining)
        return _build_payload(
            workspace_dir,
            remaining,
            path,
            mode,
            True,
            extra={"removed_count": removed},
        )


def export_backlog_markdown(workspace_dir: Path, lang: str = "zh") -> Dict[str, Any]:
    """将当前文件夹的待定事项导出为结构化 Markdown 清单，方便归档或粘贴给 AI。"""
    data = load_backlog(workspace_dir)
    items = data["items"]
    is_en = str(lang or "zh").strip().lower() == "en"

    ws_name = data["workspace_name"]
    lines: List[str] = []
    if is_en:
        lines.append(f"# Pending Backlog · {ws_name}")
        lines.append("")
        lines.append(f"- Workspace: `{data['workspace_path']}`")
        lines.append(
            f"- Summary: {data['summary']['active']} pending / {data['summary']['done']} done "
            f"(Features: {data['summary']['by_category']['feature']}, Apps: {data['summary']['by_category']['app']})"
        )
    else:
        lines.append(f"# 文件夹待定事项清单 · {ws_name}")
        lines.append("")
        lines.append(f"- 目标目录：`{data['workspace_path']}`")
        lines.append(
            f"- 概览：未完成 {data['summary']['active']} 项 / 已完成 {data['summary']['done']} 项"
            f"（功能 {data['summary']['by_category']['feature']} · 应用 {data['summary']['by_category']['app']}）"
        )
    lines.append("")

    sections = (
        ("feature", "⚙️ Features / Enhancements" if is_en else "⚙️ 待定功能（Features）"),
        ("app", "📱 Apps / Modules" if is_en else "📱 待定应用（Apps）"),
    )
    prio_label = {
        "high": "P1 High" if is_en else "高优先",
        "medium": "P2 Medium" if is_en else "中优先",
        "low": "P3 Low" if is_en else "低优先",
    }
    status_box = {"todo": "[ ]", "in_progress": "[-]", "done": "[x]"}

    for cat_key, heading in sections:
        cat_items = [it for it in items if it["category"] == cat_key]
        lines.append(f"## {heading}")
        lines.append("")
        if not cat_items:
            lines.append("_None yet._" if is_en else "_暂无事项_")
            lines.append("")
            continue
        for it in cat_items:
            box = status_box.get(it["status"], "[ ]")
            prio = prio_label.get(it["priority"], "")
            meta_parts = [prio]
            if it["status"] == "in_progress":
                meta_parts.append("In Progress" if is_en else "进行中")
            if it["linked_file"]:
                meta_parts.append(f"`{it['linked_file']}`")
            if it["tags"]:
                meta_parts.append(" ".join(f"#{t}" for t in it["tags"]))
            meta_str = f" ({' · '.join(p for p in meta_parts if p)})" if any(meta_parts) else ""
            lines.append(f"- {box} **{it['title']}**{meta_str}")
            if it["notes"]:
                for note_line in it["notes"].splitlines():
                    lines.append(f"  > {note_line}")
        lines.append("")

    return {
        "ok": True,
        "workspace_name": ws_name,
        "markdown": "\n".join(lines).rstrip() + "\n",
        "summary": data["summary"],
    }
