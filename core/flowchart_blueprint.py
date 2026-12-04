# -*- coding: utf-8 -*-
"""
VibeDoc 多视角流程图蓝图引擎 (Multi-Perspective Flowchart Blueprint Engine)

为每个项目工作区提供可独立持久化的架构规划蓝图集合，支持：
1. 多蓝图 / 多视角规划（系统架构、数据流、迭代路线、治理边界、自定义），
   同一蓝图可在「泳道分层 / 依赖拓扑 / 进度与治理」三种投影视角间即时切换。
2. 极简文本骨架 DSL 与结构化蓝图模型的 100% 无损双向同步（人类快速敲字 + AI 友好读写）。
3. 蓝图节点与真实工作区文件 / `@AI:*` 语义块 / 函数符号的实时绑定与状态检测
   （未创建 / 已绑定文件 / 已绑定精确区块 / 区块缺失 + 实时 LOCK/EDIT/CONSTRAINT 计数）。
4. 一键从当前工作区真实模块与跨文件依赖（`core/workspace_collab.py`）生成初始可编辑蓝图。
5. 持久化存储：`<workspace>/.vibedoc/flowcharts.json`（只读工作区自动回退 `~/.vibedoc/flowcharts/`），
   零第三方依赖，原子写回。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import textwrap
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core.languages import get_language_by_filename
from core.parser import _extract_func_name, parse_document
from core.platform_utils import is_path_within
from core.project import scan_workspace_files
from core.workspace_collab import scan_workspace_collab_index

FLOWCHART_STORE_VERSION = 1

VALID_PERSPECTIVES = ("architecture", "dataflow", "roadmap", "governance", "custom")
VALID_VIEWS = ("lanes", "flow", "status")
VALID_LANE_COLORS = ("accent", "edit", "lock", "constraint", "context", "neutral")
VALID_NODE_STATUSES = ("planned", "active", "done", "locked")
VALID_NODE_TAGS = ("", "LOCK", "EDIT", "CONSTRAINT", "CONTEXT", "SKIP")
VALID_EDGE_KINDS = ("flow", "async", "data", "contract")

_STORE_LOCK = threading.RLock()

_EDGE_SECTION_NAMES = {
    "依赖连线",
    "连线",
    "流程连线",
    "依赖关系",
    "edges",
    "links",
    "connections",
    "dependencies",
    "flows",
}

_ARROW_TO_KIND = {
    "->": "flow",
    "-->": "async",
    "==>": "data",
    "-!>": "contract",
}
_KIND_TO_ARROW = {
    "flow": "->",
    "async": "-->",
    "data": "==>",
    "contract": "-!>",
}

_EDGE_LINE_RE = re.compile(
    r"^\s*([^\s:][^-=>]*?)\s*(-->|==>|-!>|->)\s*([^:\n]+?)(?:\s*:\s*(.*))?$"
)
_LANE_HEADER_RE = re.compile(r"^##\s+(.+?)\s*$")
_LANE_META_SUFFIX_RE = re.compile(r"^(.*?)\s*\[([^\]]+)\]\s*$")
_META_LINE_RE = re.compile(r"^@([a-zA-Z_]+)\s+(.+?)\s*$")
_NODE_BULLET_RE = re.compile(r"^[-*]\s+(.+?)\s*$")
_ID_TOKEN_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")
_KV_RE = re.compile(r"^([a-zA-Z_\u4e00-\u9fff]+)\s*:\s*(.*)$")


def _now_ts() -> int:
    return int(time.time())


def _safe_slug(text: str, fallback: str = "item", max_len: int = 40) -> str:
    raw = str(text or "").strip()
    ascii_part = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_-").lower()
    if ascii_part:
        return ascii_part[:max_len]
    digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:6] if raw else uuid.uuid4().hex[:6]
    return f"{fallback}_{digest}"[:max_len]


def _unique_id(candidate: str, used: Set[str], fallback_prefix: str = "item") -> str:
    base = _safe_slug(candidate, fallback=fallback_prefix)
    if base not in used:
        used.add(base)
        return base
    idx = 2
    while f"{base}_{idx}" in used:
        idx += 1
    out = f"{base}_{idx}"
    used.add(out)
    return out


def get_primary_flowcharts_path(workspace_dir: Path) -> Path:
    return workspace_dir.resolve() / ".vibedoc" / "flowcharts.json"


def get_fallback_flowcharts_path(workspace_dir: Path) -> Path:
    resolved = workspace_dir.resolve()
    digest = hashlib.sha256(str(resolved).encode("utf-8", errors="replace")).hexdigest()[:12]
    slug = _safe_slug(resolved.name, fallback="workspace", max_len=48)
    return Path.home() / ".vibedoc" / "flowcharts" / f"{digest}_{slug}.json"


def _normalize_perspective(value: Any, default: str = "architecture") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_PERSPECTIVES:
        return raw
    aliases = {
        "arch": "architecture",
        "分层": "architecture",
        "架构": "architecture",
        "data": "dataflow",
        "pipeline": "dataflow",
        "数据流": "dataflow",
        "plan": "roadmap",
        "iter": "roadmap",
        "迭代": "roadmap",
        "路线": "roadmap",
        "gov": "governance",
        "治理": "governance",
        "边界": "governance",
        "自定义": "custom",
    }
    return aliases.get(raw, default)


def _normalize_view(value: Any, default: str = "lanes") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_VIEWS:
        return raw
    aliases = {
        "lane": "lanes",
        "swimlane": "lanes",
        "泳道": "lanes",
        "dag": "flow",
        "topology": "flow",
        "拓扑": "flow",
        "progress": "status",
        "governance": "status",
        "进度": "status",
        "状态": "status",
    }
    return aliases.get(raw, default)


def _normalize_lane_color(value: Any, default: str = "accent") -> str:
    raw = str(value or "").strip().lower()
    return raw if raw in VALID_LANE_COLORS else default


def _normalize_node_status(value: Any, default: str = "planned") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_NODE_STATUSES:
        return raw
    aliases = {
        "todo": "planned",
        "plan": "planned",
        "draft": "planned",
        "规划": "planned",
        "规划中": "planned",
        "待开发": "planned",
        "doing": "active",
        "wip": "active",
        "in_progress": "active",
        "dev": "active",
        "开发": "active",
        "开发中": "active",
        "进行中": "active",
        "completed": "done",
        "complete": "done",
        "finished": "done",
        "完成": "done",
        "已完成": "done",
        "lock": "locked",
        "frozen": "locked",
        "稳定": "locked",
        "已锁定": "locked",
        "冻结": "locked",
    }
    return aliases.get(raw, default)


def _normalize_node_tag(value: Any) -> str:
    raw = str(value or "").strip().upper()
    if raw.startswith("@AI:"):
        raw = raw[4:]
    return raw if raw in VALID_NODE_TAGS else ""


def _normalize_edge_kind(value: Any, default: str = "flow") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_EDGE_KINDS:
        return raw
    aliases = {
        "depends": "flow",
        "call": "flow",
        "next": "flow",
        "dashed": "async",
        "ref": "async",
        "reference": "async",
        "event": "async",
        "stream": "data",
        "constraint": "contract",
        "guard": "contract",
    }
    return aliases.get(raw, default)


def _normalize_rel_file(raw_path: Any) -> str:
    text = str(raw_path or "").strip().replace("\\", "/")
    if not text:
        return ""
    parts = [p for p in text.split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)[:260]


def normalize_plan(raw: Dict[str, Any], fallback_ts: Optional[int] = None) -> Dict[str, Any]:
    """将外部/磁盘/DSL 输入的蓝图字典规范化为稳定结构，保证 ID 唯一与引用有效。"""
    if not isinstance(raw, dict):
        raw = {}
    ts = fallback_ts if fallback_ts is not None else _now_ts()
    plan_id = str(raw.get("id", "") or "").strip() or f"plan_{uuid.uuid4().hex[:8]}"
    title = str(raw.get("title", "") or "").strip()[:120] or "模块化架构蓝图"
    description = str(raw.get("description", "") or "").strip()[:600]
    perspective = _normalize_perspective(raw.get("perspective"))
    default_view = _normalize_view(raw.get("default_view"))

    used_lane_ids: Set[str] = set()
    lanes: List[Dict[str, str]] = []
    raw_lanes = raw.get("lanes") if isinstance(raw.get("lanes"), list) else []
    for item in raw_lanes:
        if not isinstance(item, dict):
            continue
        l_title = str(item.get("title", "") or "").strip()[:80]
        if not l_title:
            continue
        raw_lid = str(item.get("id", "") or "").strip()
        lid = _unique_id(raw_lid or l_title, used_lane_ids, fallback_prefix="lane")
        lanes.append({
            "id": lid,
            "title": l_title,
            "color": _normalize_lane_color(item.get("color")),
        })

    if not lanes:
        lanes.append({"id": "general", "title": "核心模块", "color": "accent"})
        used_lane_ids.add("general")

    lane_id_set = {l["id"] for l in lanes}
    default_lane_id = lanes[0]["id"]

    used_node_ids: Set[str] = set()
    nodes: List[Dict[str, Any]] = []
    raw_nodes = raw.get("nodes") if isinstance(raw.get("nodes"), list) else []
    for item in raw_nodes:
        if not isinstance(item, dict):
            continue
        n_title = str(item.get("title", "") or "").strip()[:120]
        if not n_title:
            continue
        raw_nid = str(item.get("id", "") or "").strip()
        nid = _unique_id(raw_nid or n_title, used_node_ids, fallback_prefix="mod")
        lane_id = str(item.get("lane_id", "") or "").strip()
        if lane_id not in lane_id_set:
            lane_id = default_lane_id
        nodes.append({
            "id": nid,
            "title": n_title,
            "lane_id": lane_id,
            "status": _normalize_node_status(item.get("status")),
            "tag": _normalize_node_tag(item.get("tag")),
            "summary": str(item.get("summary", "") or "").strip()[:800],
            "io": str(item.get("io", "") or "").strip()[:160],
            "linked_file": _normalize_rel_file(item.get("linked_file")),
            "linked_block": str(item.get("linked_block", "") or "").strip()[:140],
        })

    node_id_set = {n["id"] for n in nodes}
    used_edge_ids: Set[str] = set()
    seen_edge_keys: Set[Tuple[str, str, str, str]] = set()
    edges: List[Dict[str, str]] = []
    raw_edges = raw.get("edges") if isinstance(raw.get("edges"), list) else []
    for item in raw_edges:
        if not isinstance(item, dict):
            continue
        src = str(item.get("from", "") or "").strip()
        dst = str(item.get("to", "") or "").strip()
        if not src or not dst or src == dst or src not in node_id_set or dst not in node_id_set:
            continue
        kind = _normalize_edge_kind(item.get("kind"))
        label = str(item.get("label", "") or "").strip()[:120]
        dedup_key = (src, dst, kind, label)
        if dedup_key in seen_edge_keys:
            continue
        seen_edge_keys.add(dedup_key)
        raw_eid = str(item.get("id", "") or "").strip()
        eid = _unique_id(raw_eid or f"e_{src}_{dst}", used_edge_ids, fallback_prefix="edge")
        edges.append({
            "id": eid,
            "from": src,
            "to": dst,
            "label": label,
            "kind": kind,
        })

    try:
        created_at = int(raw.get("created_at")) if raw.get("created_at") is not None else ts
    except (TypeError, ValueError):
        created_at = ts
    try:
        updated_at = int(raw.get("updated_at")) if raw.get("updated_at") is not None else created_at
    except (TypeError, ValueError):
        updated_at = created_at

    return {
        "id": plan_id,
        "title": title,
        "perspective": perspective,
        "description": description,
        "default_view": default_view,
        "lanes": lanes,
        "nodes": nodes,
        "edges": edges,
        "created_at": created_at,
        "updated_at": updated_at,
    }


# -----------------------------------------------------------------------------
# 极简文本骨架 DSL 双向编解码器 (Flow Outline DSL Codec)
# -----------------------------------------------------------------------------

def serialize_plan_to_dsl(plan: Dict[str, Any]) -> str:
    """将规范化蓝图序列化为易读、易编辑、AI 友好的极简骨架文本，支持无损往返。"""
    p = normalize_plan(plan)
    lines: List[str] = [
        f"@title {p['title']}",
        f"@perspective {p['perspective']}",
    ]
    if p["default_view"] != "lanes":
        lines.append(f"@view {p['default_view']}")
    if p["description"]:
        single_desc = " ".join(p["description"].splitlines()).strip()
        lines.append(f"@desc {single_desc}")

    nodes_by_lane: Dict[str, List[Dict[str, Any]]] = {l["id"]: [] for l in p["lanes"]}
    for node in p["nodes"]:
        nodes_by_lane.setdefault(node["lane_id"], []).append(node)

    for lane in p["lanes"]:
        lines.append("")
        meta_parts: List[str] = []
        if _safe_slug(lane["title"], fallback="lane") != lane["id"]:
            meta_parts.append(f"id:{lane['id']}")
        if lane["color"] != "accent":
            meta_parts.append(f"color:{lane['color']}")
        suffix = f" [{', '.join(meta_parts)}]" if meta_parts else ""
        lines.append(f"## {lane['title']}{suffix}")

        for node in nodes_by_lane.get(lane["id"], []):
            parts: List[str] = [node["id"], node["title"]]
            if node["status"] != "planned":
                parts.append(f"status:{node['status']}")
            if node["tag"]:
                parts.append(f"tag:{node['tag']}")
            if node["linked_file"]:
                parts.append(f"file:{node['linked_file']}")
            if node["linked_block"]:
                parts.append(f"block:{node['linked_block']}")
            if node["io"]:
                parts.append(f"io:{node['io']}")
            lines.append("- " + " | ".join(parts))
            if node["summary"]:
                for s_line in node["summary"].splitlines():
                    cleaned = s_line.strip()
                    if cleaned:
                        lines.append(f"  {cleaned}")

    if p["edges"]:
        lines.append("")
        lines.append("## 依赖连线")
        for edge in p["edges"]:
            arrow = _KIND_TO_ARROW.get(edge["kind"], "->")
            if edge["label"]:
                lines.append(f"{edge['from']} {arrow} {edge['to']} : {edge['label']}")
            else:
                lines.append(f"{edge['from']} {arrow} {edge['to']}")

    return "\n".join(lines).rstrip() + "\n"


def _parse_lane_header(raw_header: str) -> Tuple[str, str, str]:
    """解析 `## 泳道标题 [id:xxx, color:yyy]` -> (title, explicit_id, color)。"""
    text = raw_header.strip()
    explicit_id = ""
    color = "accent"
    m = _LANE_META_SUFFIX_RE.match(text)
    if m:
        candidate_title = m.group(1).strip()
        meta_body = m.group(2).strip()
        if candidate_title:
            text = candidate_title
            for part in re.split(r"[,;]+", meta_body):
                part = part.strip()
                if not part:
                    continue
                kv = _KV_RE.match(part)
                if kv:
                    k = kv.group(1).strip().lower()
                    v = kv.group(2).strip()
                    if k == "id" and v:
                        explicit_id = v
                    elif k == "color" and v:
                        color = _normalize_lane_color(v)
    return text, explicit_id, color


def parse_dsl_to_plan(
    dsl_text: str,
    base_plan: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    将极简骨架文本解析为规范化蓝图，返回：
      {"ok": True, "plan": {...}, "warnings": [{"line": int, "message": str}]}
    对局部格式不完整保持宽容并产出精准行号提醒，绝不崩溃。
    """
    base = base_plan if isinstance(base_plan, dict) else {}
    title = str(base.get("title", "") or "模块化架构蓝图")
    perspective = _normalize_perspective(base.get("perspective", "architecture"))
    default_view = _normalize_view(base.get("default_view", "lanes"))
    description = ""

    lanes: List[Dict[str, str]] = []
    used_lane_ids: Set[str] = set()
    nodes: List[Dict[str, Any]] = []
    used_node_ids: Set[str] = set()
    raw_edge_entries: List[Tuple[int, str, str, str, str]] = []  # (line_no, from_ref, to_ref, kind, label)
    warnings: List[Dict[str, Any]] = []

    current_lane_id: Optional[str] = None
    in_edges_section = False
    last_node: Optional[Dict[str, Any]] = None

    def _ensure_lane() -> str:
        nonlocal current_lane_id
        if current_lane_id:
            return current_lane_id
        lid = _unique_id("general", used_lane_ids, fallback_prefix="lane")
        lanes.append({"id": lid, "title": "核心模块", "color": "accent"})
        current_lane_id = lid
        return lid

    dedented_dsl = textwrap.dedent(str(dsl_text or ""))
    for line_no, raw_line in enumerate(dedented_dsl.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            last_node = None
            continue
        if stripped.startswith("//") or (stripped.startswith("#") and not stripped.startswith("##")):
            continue

        # 1. 顶部元数据指令 (@title / @perspective / @view / @desc)
        meta_m = _META_LINE_RE.match(stripped)
        if meta_m and not raw_line.startswith((" ", "\t")):
            key = meta_m.group(1).lower()
            val = meta_m.group(2).strip()
            if key in ("title", "name"):
                title = val[:120]
            elif key in ("perspective", "kind", "type"):
                perspective = _normalize_perspective(val)
            elif key in ("view", "layout"):
                default_view = _normalize_view(val)
            elif key in ("desc", "description", "summary"):
                description = val[:600]
            else:
                warnings.append({"line": line_no, "message": f"未识别指令 @{key}，已忽略"})
            last_node = None
            continue

        # 2. 泳道 / 分组标题 (## ...)
        lane_m = _LANE_HEADER_RE.match(stripped)
        if lane_m:
            raw_hdr = lane_m.group(1).strip()
            l_title, explicit_id, l_color = _parse_lane_header(raw_hdr)
            if l_title.lower() in _EDGE_SECTION_NAMES:
                in_edges_section = True
                last_node = None
                continue
            in_edges_section = False
            lid = _unique_id(explicit_id or l_title, used_lane_ids, fallback_prefix="lane")
            lanes.append({"id": lid, "title": l_title[:80], "color": l_color})
            current_lane_id = lid
            last_node = None
            continue

        # 3. 节点说明续行（缩进 2+ 空格或 Tab，紧跟在节点下方）
        if last_node is not None and (raw_line.startswith("  ") or raw_line.startswith("\t")) and not _NODE_BULLET_RE.match(stripped):
            if not _EDGE_LINE_RE.match(stripped):
                prev = last_node["summary"]
                last_node["summary"] = f"{prev}\n{stripped}" if prev else stripped
                continue

        # 4. 节点定义行 (- id | title | key:val ...)
        bullet_m = _NODE_BULLET_RE.match(stripped)
        if bullet_m and not in_edges_section:
            body = bullet_m.group(1)
            # 若连线被误写成了 `- a -> b`，兼容解析为连线
            if "|" not in body and _EDGE_LINE_RE.match(body):
                em = _EDGE_LINE_RE.match(body)
                assert em is not None
                raw_edge_entries.append((
                    line_no,
                    em.group(1).strip(),
                    em.group(3).strip(),
                    _ARROW_TO_KIND.get(em.group(2), "flow"),
                    (em.group(4) or "").strip(),
                ))
                last_node = None
                continue

            parts = [p.strip() for p in body.split("|") if p.strip()]
            if not parts:
                warnings.append({"line": line_no, "message": "空节点行，已跳过"})
                last_node = None
                continue

            explicit_id = ""
            n_title = ""
            kv_parts: List[str] = []

            if len(parts) >= 2 and _ID_TOKEN_RE.match(parts[0]) and not _KV_RE.match(parts[1]):
                explicit_id = parts[0]
                n_title = parts[1]
                kv_parts = parts[2:]
            else:
                n_title = parts[0]
                kv_parts = parts[1:]

            status = "planned"
            tag = ""
            linked_file = ""
            linked_block = ""
            io_text = ""

            for kv_str in kv_parts:
                kv_m = _KV_RE.match(kv_str)
                if not kv_m:
                    # 兼容将第三段裸文本作为 io 或补充描述
                    if not io_text:
                        io_text = kv_str[:160]
                    continue
                k = kv_m.group(1).strip().lower()
                v = kv_m.group(2).strip()
                if k == "id" and v:
                    explicit_id = v
                elif k in ("status", "state", "状态"):
                    status = _normalize_node_status(v)
                elif k in ("tag", "ai", "标签"):
                    tag = _normalize_node_tag(v)
                elif k in ("file", "path", "文件"):
                    linked_file = _normalize_rel_file(v)
                elif k in ("block", "symbol", "seg", "区块"):
                    linked_block = v[:140]
                elif k in ("io", "contract", "接口"):
                    io_text = v[:160]
                else:
                    warnings.append({"line": line_no, "message": f"节点属性 `{k}` 未识别，已忽略"})

            nid = _unique_id(explicit_id or n_title, used_node_ids, fallback_prefix="mod")
            lane_id = _ensure_lane()
            node_obj = {
                "id": nid,
                "title": n_title[:120],
                "lane_id": lane_id,
                "status": status,
                "tag": tag,
                "summary": "",
                "io": io_text,
                "linked_file": linked_file,
                "linked_block": linked_block,
            }
            nodes.append(node_obj)
            last_node = node_obj
            continue

        # 5. 依赖连线行 (from -> to : label)
        edge_m = _EDGE_LINE_RE.match(stripped)
        if edge_m:
            raw_edge_entries.append((
                line_no,
                edge_m.group(1).strip(),
                edge_m.group(3).strip(),
                _ARROW_TO_KIND.get(edge_m.group(2), "flow"),
                (edge_m.group(4) or "").strip(),
            ))
            last_node = None
            continue

        warnings.append({"line": line_no, "message": f"无法识别的骨架行：{stripped[:48]}"})
        last_node = None

    # 解析连线端点（支持按节点 ID 或节点标题匹配）
    id_set = {n["id"] for n in nodes}
    title_to_id: Dict[str, str] = {}
    for n in nodes:
        t_low = n["title"].strip().lower()
        if t_low and t_low not in title_to_id:
            title_to_id[t_low] = n["id"]

    def _resolve_ref(ref: str) -> Optional[str]:
        if ref in id_set:
            return ref
        return title_to_id.get(ref.strip().lower())

    edges: List[Dict[str, str]] = []
    for line_no, src_ref, dst_ref, kind, label in raw_edge_entries:
        src_id = _resolve_ref(src_ref)
        dst_id = _resolve_ref(dst_ref)
        if not src_id or not dst_id:
            missing = []
            if not src_id:
                missing.append(src_ref)
            if not dst_id:
                missing.append(dst_ref)
            warnings.append({
                "line": line_no,
                "message": f"连线目标不存在：{', '.join(missing)}",
            })
            continue
        if src_id == dst_id:
            warnings.append({"line": line_no, "message": f"忽略自环连线：{src_id} -> {dst_id}"})
            continue
        edges.append({
            "id": f"e_{src_id}_{dst_id}_{len(edges) + 1}",
            "from": src_id,
            "to": dst_id,
            "kind": kind,
            "label": label[:120],
        })

    ts = _now_ts()
    plan = normalize_plan(
        {
            "id": base.get("id") or f"plan_{uuid.uuid4().hex[:8]}",
            "title": title,
            "perspective": perspective,
            "description": description,
            "default_view": default_view,
            "lanes": lanes,
            "nodes": nodes,
            "edges": edges,
            "created_at": base.get("created_at", ts),
            "updated_at": ts,
        },
        fallback_ts=ts,
    )
    return {"ok": True, "plan": plan, "warnings": warnings}


# -----------------------------------------------------------------------------
# 拓扑分层计算 (Topological Tier & Upstream/Downstream Graph Analysis)
# -----------------------------------------------------------------------------

def compute_plan_topology(plan: Dict[str, Any]) -> Dict[str, Any]:
    """
    为「依赖拓扑视角」计算节点的拓扑层级（0, 1, 2...）、上下游邻接表及循环依赖检测。
    """
    nodes = plan.get("nodes") or []
    edges = plan.get("edges") or []
    node_ids = [n["id"] for n in nodes]
    id_set = set(node_ids)

    outgoing: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    incoming: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    indeg: Dict[str, int] = {nid: 0 for nid in node_ids}

    for e in edges:
        src, dst = e.get("from", ""), e.get("to", "")
        if src in id_set and dst in id_set and src != dst:
            if dst not in outgoing[src]:
                outgoing[src].append(dst)
                incoming[dst].append(src)
                indeg[dst] += 1

    # Kahn 算法 + 最长路径层级（使依赖链视觉上从左向右自然铺开）
    queue = deque([nid for nid in node_ids if indeg[nid] == 0])
    tier: Dict[str, int] = {nid: 0 for nid in node_ids}
    visited_order: List[str] = []

    while queue:
        u = queue.popleft()
        visited_order.append(u)
        for v in outgoing[u]:
            if tier[u] + 1 > tier[v]:
                tier[v] = tier[u] + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)

    visited_set = set(visited_order)
    cycle_nodes = [nid for nid in node_ids if nid not in visited_set]
    if cycle_nodes:
        max_existing = max(tier.values(), default=0)
        for idx, nid in enumerate(cycle_nodes):
            # 尽力依据已确定的入边定位，否则放到后置层级
            pred_tiers = [tier[p] for p in incoming[nid] if p in visited_set]
            tier[nid] = (max(pred_tiers) + 1) if pred_tiers else (max_existing + 1 if visited_order else idx % 2)

    tiers_map: Dict[int, List[str]] = {}
    for nid in node_ids:
        t = tier.get(nid, 0)
        tiers_map.setdefault(t, []).append(nid)

    tier_list = [
        {"tier": t, "node_ids": tiers_map[t]}
        for t in sorted(tiers_map.keys())
    ]

    return {
        "tiers": tier_list,
        "node_tiers": tier,
        "upstream": incoming,
        "downstream": outgoing,
        "cycle_nodes": cycle_nodes,
        "has_cycle": bool(cycle_nodes),
    }


# -----------------------------------------------------------------------------
# 真实工作区文件 / @AI:* 区块绑定解析 (Live Code Binding Resolver)
# -----------------------------------------------------------------------------

def list_file_bindable_blocks(workspace_dir: Path, rel_path: str) -> Dict[str, Any]:
    """解析单个工作区文件的所有可绑定区块（@AI:* 块、顶层函数/类、章节标题）。"""
    clean_rel = _normalize_rel_file(rel_path)
    if not clean_rel:
        return {"ok": False, "error": "文件路径为空或非法", "blocks": []}
    ws = workspace_dir.resolve()
    target = (ws / clean_rel).resolve()
    if not is_path_within(target, ws):
        return {"ok": False, "error": "拒绝访问工作区以外的路径", "blocks": []}
    if not target.exists() or not target.is_file():
        return {"ok": True, "exists": False, "file": clean_rel, "blocks": [], "tag_counts": {}}

    try:
        raw_text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as err:
        return {"ok": False, "error": str(err), "blocks": []}

    parsed = parse_document(raw_text, filename=clean_rel)
    fc_nodes = (parsed.get("flowchart") or {}).get("nodes") or []
    lang_spec = get_language_by_filename(clean_rel)
    tag_counts = dict(parsed.get("counts") or parsed.get("tag_counts") or {})
    blocks: List[Dict[str, Any]] = []

    for node in fc_nodes:
        title = str(node.get("title") or "").strip()
        sym_name = _extract_func_name(title) or ""
        blocks.append({
            "node_id": str(node.get("id") or ""),
            "seg_id": str(node.get("seg_id") or ""),
            "node_type": str(node.get("node_type") or ""),
            "tag": str(node.get("tag") or ""),
            "title": title,
            "symbol": sym_name,
            "subtitle": str(node.get("subtitle") or ""),
            "start_line": int(node.get("start_line") or 1),
            "end_line": int(node.get("end_line") or 1),
        })

    return {
        "ok": True,
        "exists": True,
        "file": clean_rel,
        "lang": lang_spec.tag if lang_spec else Path(clean_rel).suffix.lstrip(".").upper() or "TEXT",
        "line_count": len(raw_text.splitlines()),
        "tag_counts": tag_counts,
        "blocks": blocks,
    }


def _match_block_in_list(query: str, blocks: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    q = str(query or "").strip()
    if not q or not blocks:
        return None
    q_low = q.lower()

    # 1. 精确匹配 seg_id / node_id / symbol
    for blk in blocks:
        if q in (blk.get("seg_id"), blk.get("node_id"), blk.get("symbol")):
            return blk
    # 2. 精确匹配 title（不区分大小写）或符号名（不区分大小写）
    for blk in blocks:
        if q_low in (str(blk.get("title", "")).lower(), str(blk.get("symbol", "")).lower()):
            return blk
    # 3. 唯一子串匹配（例如输入函数名匹配 `def foo(a, b):`）
    matches = [
        blk for blk in blocks
        if q_low in str(blk.get("title", "")).lower() or q_low in str(blk.get("symbol", "")).lower()
    ]
    if len(matches) == 1:
        return matches[0]
    if matches:
        # 优先匹配 ai_block 或 code_symbol
        preferred = [m for m in matches if m.get("node_type") in ("ai_block", "code_symbol")]
        return preferred[0] if preferred else matches[0]
    return None


def resolve_blueprint_bindings(workspace_dir: Path, plan: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """
    为蓝图中的每个节点解析实时代码绑定状态（对同一文件仅解析一次）。
    返回 `{node_id: binding_info}`。
    """
    ws = workspace_dir.resolve()
    file_cache: Dict[str, Dict[str, Any]] = {}
    bindings: Dict[str, Dict[str, Any]] = {}

    for node in plan.get("nodes") or []:
        nid = node["id"]
        rel = _normalize_rel_file(node.get("linked_file"))
        req_block = str(node.get("linked_block") or "").strip()
        if not rel:
            bindings[nid] = {"state": "unbound"}
            continue

        if rel not in file_cache:
            file_cache[rel] = list_file_bindable_blocks(ws, rel)
        finfo = file_cache[rel]

        if not finfo.get("ok") or not finfo.get("exists"):
            bindings[nid] = {
                "state": "uncreated",
                "file": rel,
                "exists": False,
                "requested_block": req_block,
            }
            continue

        base_info = {
            "file": rel,
            "exists": True,
            "lang": finfo.get("lang", ""),
            "line_count": finfo.get("line_count", 0),
            "tag_counts": finfo.get("tag_counts", {}),
            "block_count": len(finfo.get("blocks") or []),
        }

        if not req_block:
            bindings[nid] = {"state": "bound_file", **base_info}
            continue

        matched = _match_block_in_list(req_block, finfo.get("blocks") or [])
        if matched:
            bindings[nid] = {
                "state": "bound_block",
                **base_info,
                "requested_block": req_block,
                "matched_block": matched,
            }
        else:
            bindings[nid] = {
                "state": "block_missing",
                **base_info,
                "requested_block": req_block,
            }

    return bindings


def enrich_plan(workspace_dir: Path, plan: Dict[str, Any]) -> Dict[str, Any]:
    """生成前端渲染与双向编辑所需的完整蓝图视图载荷（含 DSL、拓扑与实时绑定）。"""
    normalized = normalize_plan(plan)
    bindings = resolve_blueprint_bindings(workspace_dir, normalized)
    topology = compute_plan_topology(normalized)
    dsl = serialize_plan_to_dsl(normalized)

    bound_count = sum(1 for b in bindings.values() if b.get("state") in ("bound_file", "bound_block"))
    uncreated_count = sum(1 for b in bindings.values() if b.get("state") == "uncreated")
    missing_block_count = sum(1 for b in bindings.values() if b.get("state") == "block_missing")

    status_counts = {s: 0 for s in VALID_NODE_STATUSES}
    for n in normalized["nodes"]:
        status_counts[n["status"]] = status_counts.get(n["status"], 0) + 1

    return {
        "plan": normalized,
        "dsl": dsl,
        "bindings": bindings,
        "topology": topology,
        "stats": {
            "lane_count": len(normalized["lanes"]),
            "node_count": len(normalized["nodes"]),
            "edge_count": len(normalized["edges"]),
            "bound_count": bound_count,
            "uncreated_count": uncreated_count,
            "missing_block_count": missing_block_count,
            "status_counts": status_counts,
        },
    }


# -----------------------------------------------------------------------------
# 内置规划模板 & 从当前项目自动生成初始蓝图
# -----------------------------------------------------------------------------

def create_plan_from_template(template_id: str = "architecture", title: str = "", lang: str = "zh") -> Dict[str, Any]:
    """根据模板创建一份即开即用的模块化规划蓝图。"""
    is_en = str(lang or "").lower().startswith("en")
    tpl = str(template_id or "architecture").strip().lower()
    ts = _now_ts()

    if tpl == "dataflow":
        data = {
            "title": title or ("Data Processing Pipeline" if is_en else "数据处理与管线流"),
            "perspective": "dataflow",
            "description": "Plan input ingestion, transformation stages, and validation outputs." if is_en else "从数据接入、清洗转换到质量校验与输出的分段流水线规划",
            "default_view": "flow",
            "lanes": [
                {"id": "ingest", "title": "Ingestion" if is_en else "数据接入", "color": "context"},
                {"id": "transform", "title": "Transform" if is_en else "处理转换", "color": "edit"},
                {"id": "verify", "title": "Verify & Output" if is_en else "校验与输出", "color": "lock"},
            ],
            "nodes": [
                {"id": "source_loader", "title": "Source Loader" if is_en else "原始数据加载", "lane_id": "ingest", "status": "active", "tag": "CONTEXT", "io": "raw file -> records", "summary": "读取外部文件并完成基础格式校验" if not is_en else "Load external source files and normalize schema"},
                {"id": "filter_engine", "title": "Filter & Transform" if is_en else "过滤与特征计算", "lane_id": "transform", "status": "planned", "tag": "EDIT", "io": "records -> clean_set", "summary": "核心规则与参数变换逻辑" if not is_en else "Apply core transformation and filtering rules"},
                {"id": "qc_gate", "title": "Quality Gate" if is_en else "确定性质量门禁", "lane_id": "verify", "status": "planned", "tag": "CONSTRAINT", "io": "clean_set -> report", "summary": "核对边界条件并生成可审计证据" if not is_en else "Verify invariants and emit auditable evidence"},
            ],
            "edges": [
                {"from": "source_loader", "to": "filter_engine", "kind": "data", "label": "标准化记录" if not is_en else "normalized records"},
                {"from": "filter_engine", "to": "qc_gate", "kind": "data", "label": "候选结果集" if not is_en else "candidate set"},
            ],
        }
    elif tpl == "roadmap":
        data = {
            "title": title or ("Modular Iteration Roadmap" if is_en else "模块化迭代路线"),
            "perspective": "roadmap",
            "description": "Break development into clear phases with frozen contracts and active modules." if is_en else "按阶段拆分模块开发任务，区分冻结契约与当前迭代区",
            "default_view": "status",
            "lanes": [
                {"id": "p0_core", "title": "Phase 1 · Foundation" if is_en else "阶段 1 · 核心骨架", "color": "lock"},
                {"id": "p1_feature", "title": "Phase 2 · Modules" if is_en else "阶段 2 · 业务模块", "color": "edit"},
                {"id": "p2_verify", "title": "Phase 3 · Verification" if is_en else "阶段 3 · 联调验收", "color": "constraint"},
            ],
            "nodes": [
                {"id": "contract_schema", "title": "Interface Contract" if is_en else "数据结构与接口契约", "lane_id": "p0_core", "status": "locked", "tag": "LOCK", "summary": "先冻结输入输出结构，避免下游返工" if not is_en else "Freeze schema and interface boundaries first"},
                {"id": "module_a", "title": "Core Module A" if is_en else "核心业务模块 A", "lane_id": "p1_feature", "status": "active", "tag": "EDIT", "summary": "围绕契约独立开发与单元测试" if not is_en else "Implement independently against contract"},
                {"id": "module_b", "title": "UI / CLI Surface" if is_en else "交互入口与装配层", "lane_id": "p1_feature", "status": "planned", "tag": "EDIT", "summary": "连接核心能力与用户操作" if not is_en else "Wire core module into UI or CLI"},
                {"id": "e2e_checks", "title": "Acceptance Tests" if is_en else "端到端回归门禁", "lane_id": "p2_verify", "status": "planned", "tag": "CONSTRAINT", "summary": "覆盖主链路与异常边界" if not is_en else "Verify main flows and edge cases"},
            ],
            "edges": [
                {"from": "contract_schema", "to": "module_a", "kind": "contract", "label": "接口约束" if not is_en else "contract"},
                {"from": "contract_schema", "to": "module_b", "kind": "contract", "label": "协议定义" if not is_en else "schema"},
                {"from": "module_a", "to": "module_b", "kind": "flow", "label": "提供能力" if not is_en else "provides API"},
                {"from": "module_b", "to": "e2e_checks", "kind": "flow", "label": "验收覆盖" if not is_en else "verified by"},
            ],
        }
    elif tpl == "blank":
        data = {
            "title": title or ("New Blueprint" if is_en else "新建规划蓝图"),
            "perspective": "custom",
            "description": "",
            "default_view": "lanes",
            "lanes": [
                {"id": "lane_1", "title": "Core Layer" if is_en else "核心分组", "color": "accent"},
            ],
            "nodes": [
                {"id": "entry_module", "title": "Entry Module" if is_en else "起步模块", "lane_id": "lane_1", "status": "planned", "summary": "点击节点可编辑属性或绑定源码文件" if not is_en else "Click to edit details or bind a source file"},
            ],
            "edges": [],
        }
    else:  # "architecture"
        data = {
            "title": title or ("Modular System Architecture" if is_en else "系统模块化架构"),
            "perspective": "architecture",
            "description": "Layered modular blueprint mapping entry UI, core services, and storage adapters." if is_en else "按交互入口、核心引擎、数据适配三层规划模块职责与依赖边界",
            "default_view": "lanes",
            "lanes": [
                {"id": "entry", "title": "Entry & UI Layer" if is_en else "交互与入口层", "color": "accent"},
                {"id": "core", "title": "Core Engine Layer" if is_en else "核心逻辑层", "color": "edit"},
                {"id": "adapter", "title": "Storage & Adapters" if is_en else "数据与适配层", "color": "lock"},
            ],
            "nodes": [
                {"id": "ui_shell", "title": "Workspace UI" if is_en else "交互工作台", "lane_id": "entry", "status": "active", "tag": "EDIT", "io": "Events -> API", "summary": "承载视图呈现、表单操作与状态反馈" if not is_en else "Renders views, user actions, and live feedback"},
                {"id": "orchestrator", "title": "Domain Service" if is_en else "核心编排服务", "lane_id": "core", "status": "active", "tag": "EDIT", "io": "Command -> Result", "summary": "封装主流程编排与业务规则校验" if not is_en else "Coordinates workflows and business rules"},
                {"id": "guardrails", "title": "Policy & Guardrails" if is_en else "规则与契约校验", "lane_id": "core", "status": "locked", "tag": "CONSTRAINT", "io": "Candidate -> Verdict", "summary": "拦截越界修改与非法数据输入" if not is_en else "Enforces hard constraints and validation gates"},
                {"id": "persistence", "title": "Local Store" if is_en else "持久化存储层", "lane_id": "adapter", "status": "locked", "tag": "LOCK", "io": "State -> Disk", "summary": "负责原子读写与版本一致性保护" if not is_en else "Atomic persistence and version integrity"},
            ],
            "edges": [
                {"from": "ui_shell", "to": "orchestrator", "kind": "flow", "label": "调用接口" if not is_en else "calls API"},
                {"from": "orchestrator", "to": "guardrails", "kind": "contract", "label": "前置校验" if not is_en else "validates"},
                {"from": "orchestrator", "to": "persistence", "kind": "data", "label": "原子落盘" if not is_en else "persists"},
            ],
        }

    return normalize_plan(data, fallback_ts=ts)


def seed_plan_from_workspace(
    workspace_dir: Path,
    app_root_dir: Optional[Path] = None,
    title: str = "",
    lang: str = "zh",
    max_nodes: int = 24,
) -> Dict[str, Any]:
    """
    扫描当前工作区的真实目录模块、@AI:* 治理状态与跨文件依赖边，
    自动生成一份已绑定真实源码文件的初始蓝图，供用户直接二次规划。
    """
    ws = workspace_dir.resolve()
    root_ref = app_root_dir.resolve() if app_root_dir is not None else (ws / "__vibedoc_non_root__")
    rel_files = scan_workspace_files(ws, root_ref)
    index = scan_workspace_collab_index(ws, rel_files)
    is_en = str(lang or "").lower().startswith("en")

    files_meta_map = index.get("files_meta") or {}
    file_items: List[Dict[str, Any]] = list(files_meta_map.values()) if isinstance(files_meta_map, dict) else []
    modules: List[Dict[str, Any]] = index.get("modules") or []
    ws_edges: List[Dict[str, Any]] = index.get("edges") or []

    # 按治理权重 + 跨文件连接度排序，优先挑选架构主干文件
    degree: Dict[str, int] = {}
    for e in ws_edges:
        s, t = e.get("from", ""), e.get("to", "")
        if s:
            degree[s] = degree.get(s, 0) + 1
        if t:
            degree[t] = degree.get(t, 0) + 1

    gov_rank = {"edit_target": 4, "protected": 3, "annotated": 2, "plain": 1}
    sorted_files = sorted(
        file_items,
        key=lambda f: (
            -gov_rank.get(f.get("governed_level", "plain"), 0),
            -degree.get(f.get("path", ""), 0),
            0 if (f.get("language") or {}).get("category") == "code" else 1,
            f.get("path", ""),
        ),
    )[: max(1, min(int(max_nodes), 40))]

    selected_paths = {f["path"] for f in sorted_files}
    module_label_map = {m["id"]: m["label"] for m in modules}
    lane_colors_cycle = ("accent", "edit", "lock", "context", "constraint", "neutral")

    lanes: List[Dict[str, str]] = []
    lane_id_by_mod: Dict[str, str] = {}
    used_lane_ids: Set[str] = set()

    for f in sorted_files:
        mod_id = str(f.get("module_id") or "__root__")
        if mod_id not in lane_id_by_mod:
            label = module_label_map.get(mod_id, "Root" if mod_id == "__root__" else mod_id)
            lid = _unique_id("root" if mod_id == "__root__" else mod_id, used_lane_ids, fallback_prefix="mod")
            color = lane_colors_cycle[len(lanes) % len(lane_colors_cycle)]
            lanes.append({"id": lid, "title": label, "color": color})
            lane_id_by_mod[mod_id] = lid

    used_node_ids: Set[str] = set()
    path_to_node_id: Dict[str, str] = {}
    nodes: List[Dict[str, Any]] = []

    for f in sorted_files:
        rel = f["path"]
        stem = Path(rel).stem
        nid = _unique_id(stem, used_node_ids, fallback_prefix="file")
        path_to_node_id[rel] = nid

        tc = f.get("tag_counts") or {}
        if tc.get("EDIT", 0) > 0:
            status, tag = "active", "EDIT"
        elif tc.get("LOCK", 0) > 0:
            status, tag = "locked", "LOCK"
        elif tc.get("CONSTRAINT", 0) > 0:
            status, tag = "locked", "CONSTRAINT"
        elif tc.get("CONTEXT", 0) > 0:
            status, tag = "done", "CONTEXT"
        else:
            status, tag = "done", ""

        nodes.append({
            "id": nid,
            "title": Path(rel).name,
            "lane_id": lane_id_by_mod[str(f.get("module_id") or "__root__")],
            "status": status,
            "tag": tag,
            "summary": str(f.get("summary") or "").strip()[:240],
            "io": "",
            "linked_file": rel,
            "linked_block": "",
        })

    edges: List[Dict[str, str]] = []
    edge_kind_map = {"import": "flow", "script_ref": "flow", "doc_ref": "async", "path_ref": "async"}
    edge_label_map = {
        "import": "import",
        "script_ref": "exec",
        "doc_ref": "doc ref",
        "path_ref": "ref",
    }
    for e in ws_edges:
        src_p, dst_p = e.get("from", ""), e.get("to", "")
        if src_p in selected_paths and dst_p in selected_paths and src_p != dst_p:
            raw_k = str(e.get("kind") or "import")
            edges.append({
                "from": path_to_node_id[src_p],
                "to": path_to_node_id[dst_p],
                "kind": edge_kind_map.get(raw_k, "flow"),
                "label": edge_label_map.get(raw_k, raw_k),
            })

    ws_title = ws.name or "Workspace"
    plan_title = title or (f"{ws_title} Module Map" if is_en else f"{ws_title} 模块依赖蓝图")
    plan_desc = (
        f"Auto-seeded from {len(nodes)} workspace files and {len(edges)} cross-file references."
        if is_en
        else f"从当前工作区自动导入 {len(nodes)} 个核心文件与 {len(edges)} 条跨文件引用，可直接编辑重组"
    )
    return normalize_plan(
        {
            "title": plan_title,
            "perspective": "architecture",
            "description": plan_desc,
            "default_view": "lanes",
            "lanes": lanes,
            "nodes": nodes,
            "edges": edges,
        },
        fallback_ts=_now_ts(),
    )


# -----------------------------------------------------------------------------
# 工作区持久化存储 (Per-Workspace Blueprint Store)
# -----------------------------------------------------------------------------

def _resolve_read_path(workspace_dir: Path) -> Tuple[Path, str]:
    primary = get_primary_flowcharts_path(workspace_dir)
    if primary.exists():
        return primary, "workspace"
    fallback = get_fallback_flowcharts_path(workspace_dir)
    if fallback.exists():
        return fallback, "fallback"
    return primary, "workspace"


def _atomic_write_json(target: Path, payload: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    raw = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp_path.write_text(raw, encoding="utf-8")
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _read_store_raw(workspace_dir: Path) -> Tuple[Dict[str, Any], Path, str]:
    ws = workspace_dir.resolve()
    store_path, mode = _resolve_read_path(ws)
    default_store = {
        "version": FLOWCHART_STORE_VERSION,
        "workspace_name": ws.name,
        "active_plan_id": "",
        "updated_at": 0,
        "plans": [],
    }
    if not store_path.exists():
        return default_store, store_path, mode

    try:
        loaded = json.loads(store_path.read_text(encoding="utf-8"))
    except Exception:
        return default_store, store_path, mode

    if not isinstance(loaded, dict):
        return default_store, store_path, mode

    raw_plans = loaded.get("plans") if isinstance(loaded.get("plans"), list) else []
    plans: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for rp in raw_plans:
        if not isinstance(rp, dict):
            continue
        p = normalize_plan(rp)
        if p["id"] in seen_ids:
            p["id"] = f"{p['id']}_{uuid.uuid4().hex[:4]}"
        seen_ids.add(p["id"])
        plans.append(p)

    active_id = str(loaded.get("active_plan_id") or "").strip()
    if active_id not in seen_ids:
        active_id = plans[0]["id"] if plans else ""

    return {
        "version": FLOWCHART_STORE_VERSION,
        "workspace_name": ws.name,
        "active_plan_id": active_id,
        "updated_at": int(loaded.get("updated_at") or 0),
        "plans": plans,
    }, store_path, mode


def _write_store_raw(workspace_dir: Path, store: Dict[str, Any]) -> Tuple[Path, str]:
    ws = workspace_dir.resolve()
    store["version"] = FLOWCHART_STORE_VERSION
    store["workspace_name"] = ws.name
    store["updated_at"] = _now_ts()

    primary = get_primary_flowcharts_path(ws)
    try:
        _atomic_write_json(primary, store)
        return primary, "workspace"
    except OSError:
        fallback = get_fallback_flowcharts_path(ws)
        _atomic_write_json(fallback, store)
        return fallback, "fallback"


def _build_store_response(
    workspace_dir: Path,
    store: Dict[str, Any],
    store_path: Path,
    storage_mode: str,
    selected_plan_id: Optional[str] = None,
    warnings: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    ws = workspace_dir.resolve()
    plans = store.get("plans") or []
    active_id = selected_plan_id or store.get("active_plan_id") or (plans[0]["id"] if plans else "")
    active_plan = next((p for p in plans if p["id"] == active_id), plans[0] if plans else None)
    if active_plan:
        active_id = active_plan["id"]

    plan_summaries = [
        {
            "id": p["id"],
            "title": p["title"],
            "perspective": p["perspective"],
            "description": p["description"],
            "default_view": p["default_view"],
            "lane_count": len(p["lanes"]),
            "node_count": len(p["nodes"]),
            "edge_count": len(p["edges"]),
            "updated_at": p["updated_at"],
        }
        for p in plans
    ]

    storage_display = ".vibedoc/flowcharts.json" if storage_mode == "workspace" else str(store_path)
    out: Dict[str, Any] = {
        "ok": True,
        "workspace_name": ws.name,
        "workspace_path": str(ws),
        "storage_mode": storage_mode,
        "storage_display": storage_display,
        "active_plan_id": active_id,
        "plans": plan_summaries,
        "active": enrich_plan(ws, active_plan) if active_plan else None,
    }
    if warnings is not None:
        out["warnings"] = warnings
    return out


def load_blueprints(workspace_dir: Path, plan_id: Optional[str] = None) -> Dict[str, Any]:
    with _STORE_LOCK:
        store, store_path, mode = _read_store_raw(workspace_dir)
        return _build_store_response(workspace_dir, store, store_path, mode, selected_plan_id=plan_id)


def create_blueprint(
    workspace_dir: Path,
    *,
    template: str = "architecture",
    title: str = "",
    lang: str = "zh",
    app_root_dir: Optional[Path] = None,
    dsl: Optional[str] = None,
) -> Dict[str, Any]:
    with _STORE_LOCK:
        store, _, _ = _read_store_raw(workspace_dir)
        warnings: List[Dict[str, Any]] = []
        if dsl is not None and str(dsl).strip():
            parsed = parse_dsl_to_plan(dsl, base_plan={"title": title or "新建规划蓝图"})
            new_plan = parsed["plan"]
            warnings = parsed["warnings"]
        elif str(template).strip().lower() == "workspace":
            new_plan = seed_plan_from_workspace(workspace_dir, app_root_dir=app_root_dir, title=title, lang=lang)
        else:
            new_plan = create_plan_from_template(template_id=template, title=title, lang=lang)

        existing_ids = {p["id"] for p in store["plans"]}
        while new_plan["id"] in existing_ids:
            new_plan["id"] = f"plan_{uuid.uuid4().hex[:8]}"

        store["plans"].append(new_plan)
        store["active_plan_id"] = new_plan["id"]
        store_path, mode = _write_store_raw(workspace_dir, store)
        return _build_store_response(workspace_dir, store, store_path, mode, selected_plan_id=new_plan["id"], warnings=warnings)


def save_blueprint(
    workspace_dir: Path,
    *,
    plan: Optional[Dict[str, Any]] = None,
    plan_id: str = "",
    dsl: Optional[str] = None,
) -> Dict[str, Any]:
    """保存蓝图更新：既支持直接提交结构化 `plan`（画布编辑），也支持提交 `dsl` 文本（骨架编辑）。"""
    with _STORE_LOCK:
        store, _, _ = _read_store_raw(workspace_dir)
        target_id = str(plan_id or (plan.get("id") if isinstance(plan, dict) else "") or store.get("active_plan_id") or "").strip()
        existing = next((p for p in store["plans"] if p["id"] == target_id), None)

        warnings: List[Dict[str, Any]] = []
        ts = _now_ts()
        if dsl is not None:
            parsed = parse_dsl_to_plan(dsl, base_plan=existing or {"id": target_id or f"plan_{uuid.uuid4().hex[:8]}"})
            updated = parsed["plan"]
            warnings = parsed["warnings"]
        elif isinstance(plan, dict):
            merged = dict(plan)
            if existing:
                merged["id"] = existing["id"]
                merged["created_at"] = existing.get("created_at", ts)
            elif target_id:
                merged["id"] = target_id
            merged["updated_at"] = ts
            updated = normalize_plan(merged, fallback_ts=ts)
        else:
            return {"ok": False, "error": "缺少 plan 或 dsl 参数"}

        replaced = False
        for idx, p in enumerate(store["plans"]):
            if p["id"] == updated["id"]:
                store["plans"][idx] = updated
                replaced = True
                break
        if not replaced:
            store["plans"].append(updated)

        store["active_plan_id"] = updated["id"]
        store_path, mode = _write_store_raw(workspace_dir, store)
        return _build_store_response(workspace_dir, store, store_path, mode, selected_plan_id=updated["id"], warnings=warnings)


def set_active_blueprint(workspace_dir: Path, plan_id: str) -> Dict[str, Any]:
    with _STORE_LOCK:
        store, store_path, mode = _read_store_raw(workspace_dir)
        pid = str(plan_id or "").strip()
        if not any(p["id"] == pid for p in store["plans"]):
            return {"ok": False, "error": f"找不到蓝图：{pid}"}
        store["active_plan_id"] = pid
        if store_path.exists():
            store_path, mode = _write_store_raw(workspace_dir, store)
        return _build_store_response(workspace_dir, store, store_path, mode, selected_plan_id=pid)


def delete_blueprint(workspace_dir: Path, plan_id: str) -> Dict[str, Any]:
    with _STORE_LOCK:
        store, _, _ = _read_store_raw(workspace_dir)
        pid = str(plan_id or "").strip()
        before = len(store["plans"])
        store["plans"] = [p for p in store["plans"] if p["id"] != pid]
        if len(store["plans"]) == before:
            return {"ok": False, "error": f"找不到蓝图：{pid}"}
        if store["active_plan_id"] == pid:
            store["active_plan_id"] = store["plans"][0]["id"] if store["plans"] else ""
        store_path, mode = _write_store_raw(workspace_dir, store)
        return _build_store_response(workspace_dir, store, store_path, mode)


def export_blueprint_markdown(workspace_dir: Path, plan_id: Optional[str] = None, lang: str = "zh") -> Dict[str, Any]:
    """将当前蓝图导出为适合文档留存或交付给 AI 编码助手的 Markdown 架构规格。"""
    is_en = str(lang or "").lower().startswith("en")
    loaded = load_blueprints(workspace_dir, plan_id=plan_id)
    active = loaded.get("active")
    if not active:
        return {"ok": False, "error": "当前工作区暂无可导出的规划蓝图"}

    plan = active["plan"]
    dsl = active["dsl"]
    bindings = active["bindings"]
    lane_map = {l["id"]: l["title"] for l in plan["lanes"]}

    md_lines: List[str] = [
        f"# {plan['title']}",
        "",
        f"> {'Perspective' if is_en else '规划视角'}: `{plan['perspective']}` · "
        f"{'Workspace' if is_en else '工作区'}: `{loaded['workspace_name']}`",
    ]
    if plan["description"]:
        md_lines.extend(["", plan["description"]])

    md_lines.extend([
        "",
        "## " + ("Flow Outline (Editable DSL)" if is_en else "流程图骨架（双向同步格式）"),
        "",
        "```text",
        dsl.rstrip(),
        "```",
        "",
        "## " + ("Module & Code Binding Matrix" if is_en else "模块与源码绑定清单"),
        "",
        "| Module | Lane | Status | Governance | Bound Source | Live State |"
        if is_en
        else "| 模块 | 泳道 | 开发状态 | 治理标记 | 绑定源码 | 实时同步状态 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])

    state_labels = {
        "unbound": "Unbound" if is_en else "未绑定",
        "uncreated": "Not created yet" if is_en else "待创建",
        "bound_file": "File linked" if is_en else "已绑定文件",
        "bound_block": "Block linked" if is_en else "已绑定区块",
        "block_missing": "Block missing" if is_en else "区块未找到",
    }

    for node in plan["nodes"]:
        b = bindings.get(node["id"], {"state": "unbound"})
        src_col = "-"
        if node["linked_file"]:
            src_col = f"`{node['linked_file']}`" + (f" · `{node['linked_block']}`" if node["linked_block"] else "")
        live_col = state_labels.get(b.get("state", "unbound"), b.get("state", ""))
        if b.get("state") == "bound_block" and b.get("matched_block"):
            mb = b["matched_block"]
            live_col += f" (`{mb.get('tag') or mb.get('node_type')}` L{mb.get('start_line')}-{mb.get('end_line')})"
        elif b.get("state") == "bound_file":
            tc = b.get("tag_counts") or {}
            badges = [f"{k}:{tc[k]}" for k in ("LOCK", "EDIT", "CONSTRAINT") if tc.get(k)]
            if badges:
                live_col += f" ({', '.join(badges)})"
        md_lines.append(
            f"| `{node['id']}` {node['title']} | {lane_map.get(node['lane_id'], node['lane_id'])} | "
            f"`{node['status']}` | `{node['tag'] or '-'}` | {src_col} | {live_col} |"
        )

    return {
        "ok": True,
        "plan_id": plan["id"],
        "title": plan["title"],
        "markdown": "\n".join(md_lines) + "\n",
    }
