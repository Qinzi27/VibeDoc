# -*- coding: utf-8 -*-
"""
@AI:* 协议解析器 (优先面向 .txt 与 .md 纯文本格式，兼容代码块内嵌与顶层标签)

支持的 5 大核心标签：
- @AI:LOCK       保护区域 | 不允许修改（渲染时折叠实现，仅显示函数名/标题与作用注释）
- @AI:EDIT       修改目标 | 优先检查并修改
- @AI:SKIP       无关注释 | 可以忽略其内容
- @AI:CONSTRAINT 关键约束 | 必须阅读并遵守
- @AI:CONTEXT    背景说明 | 需要时阅读
"""

import hashlib
import re
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Any

AI_TAGS: Dict[str, Dict[str, str]] = {
    "LOCK": {
        "tag": "@AI:LOCK",
        "meaning": "保护区域",
        "behavior": "不允许修改",
        "render_mode": "collapsed_signature",
        "badge_color": "lock",
    },
    "EDIT": {
        "tag": "@AI:EDIT",
        "meaning": "修改目标",
        "behavior": "优先检查并修改",
        "render_mode": "expanded_focus",
        "badge_color": "edit",
    },
    "SKIP": {
        "tag": "@AI:SKIP",
        "meaning": "无关注释",
        "behavior": "可以忽略其内容",
        "render_mode": "Collapsed_muted",
        "badge_color": "skip",
    },
    "CONSTRAINT": {
        "tag": "@AI:CONSTRAINT",
        "meaning": "关键约束",
        "behavior": "必须阅读并遵守",
        "render_mode": "pinned_rule",
        "badge_color": "constraint",
    },
    "CONTEXT": {
        "tag": "@AI:CONTEXT",
        "meaning": "背景说明",
        "behavior": "需要时阅读",
        "render_mode": "context_card",
        "badge_color": "context",
    },
}

# 匹配行首的 @AI:* 注释标签：
# 支持:
#   # @AI:LOCK [可选说明]
#   // @AI:LOCK [可选说明]
#   <!-- @AI:LOCK [可选说明] -->
#   @AI:LOCK [可选说明]
TAG_LINE_RE = re.compile(
    r"^\s*(?:#|//|<!--|--|%)?\s*@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)\b\s*(?:[:-]?\s*(.*?))?(?:-->)?\s*$",
    re.IGNORECASE,
)

# 匹配显式结束标签: # @AI:END 或 <!-- @AI:END -->
END_TAG_RE = re.compile(
    r"^\s*(?:#|//|<!--|--|%)?\s*@AI:END\b.*$",
    re.IGNORECASE,
)

# 匹配函数/类/结构签名行 (Python, JS/TS/ESM, Go, Rust, C/C++)
SIGNATURE_RE = re.compile(
    r"^\s*(?:"
    r"(?:async\s+)?def\s+[a-zA-Z_]\w*\s*\(.*?\)\s*(?:->\s*[^:]+)?\s*:|"
    r"class\s+[a-zA-Z_]\w*(?:\s*\(.*?\))?\s*:|"
    r"(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*[a-zA-Z_$]\w*\s*\(.*?\)\s*\{?|"
    r"(?:export\s+(?:default\s+)?)?class\s+[a-zA-Z_$]\w*(?:\s+extends\s+[a-zA-Z0-9_$.]+)?\s*\{?|"
    r"(?:export\s+)?(?:const|let|var)\s+[a-zA-Z_$]\w*\s*=\s*(?:async\s*)?(?:\(.*?\)|[a-zA-Z_$]\w*)\s*=>\s*\{?|"
    r"func\s+[a-zA-Z_]\w*\s*\(.*?\)|"
    r"(?:pub\s+)?fn\s+[a-zA-Z_]\w*\s*\(.*?\)"
    r")"
)


def compute_block_hash(text: str) -> str:
    """计算文本块的 SHA-256 指纹（统一行尾空白，用于校验 @AI:LOCK 是否被篡改）"""
    normalized = "\n".join(line.rstrip() for line in text.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


@dataclass
class ParsedSegment:
    """文档中的单个解析段落：可以是普通 Markdown/TXT 文本段，也可以是 @AI:* 语义方块"""
    id: str
    kind: str  # "text" | "ai_block"
    start_line: int  # 1-based inclusive
    end_line: int    # 1-based inclusive
    raw_text: str
    # 以下字段仅当 kind == "ai_block" 时有效
    tag: Optional[str] = None
    meaning: Optional[str] = None
    behavior: Optional[str] = None
    signature: Optional[str] = None
    purpose_comment: Optional[str] = None
    hidden_body: Optional[str] = None
    hidden_line_count: int = 0
    in_code_fence: bool = False
    code_lang: str = ""
    block_hash: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _clean_comment_prefix(line: str) -> str:
    """去除注释前缀符号 (#, //, /* */, *, <!-- -->, 等)，提取纯文字说明"""
    s = line.strip()
    if s.startswith("<!--") and s.endswith("-->"):
        s = s[4:-3].strip()
    elif s.startswith("/**") or s.startswith("/*"):
        s = re.sub(r"^/\*+\s*|\s*\*+/$", "", s).strip()
    elif s.startswith("*/"):
        s = ""
    elif s.startswith("*"):
        s = s.lstrip("*").strip()
    elif s.startswith("#"):
        s = s.lstrip("#").strip()
    elif s.startswith("//"):
        s = s[2:].strip()
    elif s.startswith("--"):
        s = s[2:].strip()
    return s


def extract_signature_and_purpose(body_lines: List[str], inline_note: str = "") -> Dict[str, Any]:
    """
    从 @AI:* 块内容中提取：
    1. signature (函数名/类声明或首行核心标识)
    2. purpose_comment (作用注释，支持在函数上方或函数体第一行，兼容 # / // / JSDoc /** */ / Python docstring)
    3. hidden_body (被折叠的具体实现代码)
    """
    non_empty = [(idx, l) for idx, l in enumerate(body_lines) if l.strip()]
    if not non_empty:
        return {
            "signature": inline_note or "(空区块)",
            "purpose_comment": "无附加说明",
            "hidden_body": "",
            "hidden_line_count": 0,
        }

    sig_line_idx: Optional[int] = None
    signature_str: str = ""

    # 1. 查找是否存在函数/类声明签名行 (如 def load_model(): 或 export function routeAgent() {)
    for idx, line in non_empty:
        if SIGNATURE_RE.match(line):
            sig_line_idx = idx
            signature_str = line.strip()
            break

    purpose_parts: List[str] = []
    if inline_note:
        purpose_parts.append(inline_note)

    hidden_lines: List[str] = []

    if sig_line_idx is not None:
        decorators: List[str] = []
        # 收集签名之前的注释 (支持 #, //, /* ... */, * ) 作为作用注释，以及 @decorator 装饰器
        for idx in range(0, sig_line_idx):
            raw_l = body_lines[idx].strip()
            if raw_l.startswith(("#", "//", "<!--", "/*", "*", "*/")):
                cleaned = _clean_comment_prefix(raw_l)
                if cleaned:
                    purpose_parts.append(cleaned)
            elif raw_l.startswith("@"):
                decorators.append(raw_l)
        if decorators:
            signature_str = " ".join(decorators) + " " + signature_str

        # 检查签名之后紧跟的注释或 docstring / JSDoc 作为作用注释
        idx = sig_line_idx + 1
        in_docstring = False
        doc_delim = ""
        while idx < len(body_lines):
            stripped = body_lines[idx].strip()
            if not stripped and not purpose_parts:
                idx += 1
                continue
            if not in_docstring and stripped.startswith(("#", "//")):
                cleaned = _clean_comment_prefix(stripped)
                if cleaned:
                    purpose_parts.append(cleaned)
                idx += 1
            elif not in_docstring and stripped.startswith("/*"):
                if "*/" in stripped:
                    cleaned = _clean_comment_prefix(stripped)
                    if cleaned:
                        purpose_parts.append(cleaned)
                    idx += 1
                else:
                    in_docstring = True
                    doc_delim = "*/"
                    cleaned = _clean_comment_prefix(stripped)
                    if cleaned:
                        purpose_parts.append(cleaned)
                    idx += 1
            elif not in_docstring and (stripped.startswith('"""') or stripped.startswith("'''")):
                doc_delim = stripped[:3]
                if stripped.count(doc_delim) >= 2 and len(stripped) > 3:
                    purpose_parts.append(stripped.strip(doc_delim).strip())
                    idx += 1
                    break
                else:
                    in_docstring = True
                    first_doc = stripped[3:].strip()
                    if first_doc:
                        purpose_parts.append(first_doc)
                    idx += 1
            elif in_docstring:
                if doc_delim in stripped:
                    before_end = stripped.split(doc_delim)[0].strip()
                    cleaned = _clean_comment_prefix(before_end) if doc_delim == "*/" else before_end
                    if cleaned:
                        purpose_parts.append(cleaned)
                    idx += 1
                    in_docstring = False
                    break
                else:
                    cleaned = _clean_comment_prefix(stripped) if doc_delim == "*/" else stripped
                    if cleaned:
                        purpose_parts.append(cleaned)
                    idx += 1
            else:
                break

        # 剩余的所有行归入 hidden_body (具体实现代码)
        hidden_lines = [l for l in body_lines[idx:] if l.strip() or hidden_lines]
        # 去除尾部多余空行
        while hidden_lines and not hidden_lines[-1].strip():
            hidden_lines.pop()

    else:
        # 如果不是代码函数块（例如纯文本/Markdown 约束说明或注释块）
        first_idx, first_line = non_empty[0]
        cleaned_first = _clean_comment_prefix(first_line)
        if inline_note:
            signature_str = inline_note
            rest_lines = [
                _clean_comment_prefix(l) if l.strip().startswith(("#", "//")) else l
                for _, l in non_empty
            ]
            purpose_parts = [l.strip() for l in rest_lines if l.strip()]
        else:
            signature_str = cleaned_first
            for idx, l in non_empty[1:]:
                if l.strip().startswith(("#", "//", "<!--")):
                    purpose_parts.append(_clean_comment_prefix(l))
                else:
                    hidden_lines.append(l)

    purpose_str = " ".join(purpose_parts).strip()

    return {
        "signature": signature_str,
        "purpose_comment": purpose_str,
        "hidden_body": "\n".join(hidden_lines),
        "hidden_line_count": len(hidden_lines),
    }


def _find_ai_block_end(lines: List[str], start_idx: int, in_code_fence: bool) -> int:
    """
    给定 @AI:* 所在行 start_idx (0-based)，向上下文探测该语义块的结束行索引 (inclusive)。
    规则：
    1. 若遇到显式 # @AI:END，则在该行结束；
    2. 若遇到下一个 # @AI:* 标签，则在前一行结束；
    3. 若在 Markdown 代码围栏 ``` 内且遇到闭合 ```，则在闭合 ``` 前一行结束；
    4. 若块内包含缩进代码块（如 def xxx():），则持续包含所有缩进体；当回到顶格且遇到空行后的新段落时结束；
    5. 若是纯注释/文本块（如 # @AI:CONSTRAINT / # @AI:SKIP），则在连续非空行结束（遇到空行）时结束。
    """
    n = len(lines)
    i = start_idx + 1
    has_signature = False
    base_indent: Optional[int] = None
    seen_non_empty = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 闭合代码围栏
        if in_code_fence and stripped.startswith("```"):
            return max(start_idx, i - 1)

        # 显式结束标签
        if END_TAG_RE.match(line):
            return i

        # 下一个 @AI:* 标签
        if TAG_LINE_RE.match(line):
            # 回退末尾空行
            end_i = i - 1
            while end_i > start_idx and not lines[end_i].strip():
                end_i -= 1
            return end_i

        # Markdown 二级及以上顶格标题 (## Heading) 视为新章节边界（排除缩进的 Python # 注释）
        curr_indent = len(line) - len(line.lstrip())
        if (
            not in_code_fence
            and seen_non_empty
            and curr_indent == 0
            and not has_signature
            and re.match(r"^#{2,6}\s+\S+", line)
        ):
            end_i = i - 1
            while end_i > start_idx and not lines[end_i].strip():
                end_i -= 1
            return end_i

        if not stripped:
            # 遇到空行：
            if not seen_non_empty:
                i += 1
                continue
            if has_signature:
                # 预判空行后是否仍然是缩进体的一部分
                lookahead = i + 1
                while lookahead < n and not lines[lookahead].strip():
                    lookahead += 1
                if lookahead < n:
                    next_line = lines[lookahead]
                    next_strip = next_line.strip()
                    next_indent = len(next_line) - len(next_line.lstrip())
                    if (
                         not TAG_LINE_RE.match(next_line)
                        and not next_strip.startswith("```")
                        and base_indent is not None
                        and next_indent > base_indent
                    ):
                        i = lookahead
                        continue
                return i - 1
            else:
                # 普通注释/文本块在空行处自然闭合
                return i - 1

        seen_non_empty = True
        if SIGNATURE_RE.match(line) and not has_signature:
            has_signature = True
            base_indent = len(line) - len(line.lstrip())
        elif has_signature and base_indent is not None:
            curr_indent = len(line) - len(line.lstrip())
            # 如果已经进入了函数体，之后又出现了同级非缩进的新语句（且不是闭合括号），说明函数已结束
            if curr_indent <= base_indent and not stripped.startswith((")", "}", "]", "#", "@")):
                end_i = i - 1
                while end_i > start_idx and not lines[end_i].strip():
                    end_i -= 1
                return end_i

        i += 1

    end_i = n - 1
    while end_i > start_idx and not lines[end_i].strip():
        end_i -= 1
    return end_i


def parse_document(text: str, filename: str = "document.txt") -> Dict[str, Any]:
    """
    将 .txt / .md（或代码文本）无损解析为段落流（Segments），
    支持顶层 @AI:* 块以及 Markdown ``` 代码块内部的 @AI:* 块。
    """
    lines = text.splitlines()
    n = len(lines)
    segments: List[ParsedSegment] = []

    text_buf: List[str] = []
    text_start_line = 1
    text_start_in_fence = False
    text_start_lang = ""
    seg_counter = 1

    in_code_fence = False
    code_lang = ""

    def flush_text_buf(end_line_num: int):
        nonlocal text_buf, seg_counter
        if text_buf:
            raw = "\n".join(text_buf)
            segments.append(
                ParsedSegment(
                    id=f"seg_{seg_counter}",
                    kind="text",
                    start_line=text_start_line,
                    end_line=end_line_num,
                    raw_text=raw,
                    in_code_fence=text_start_in_fence,
                    code_lang=text_start_lang,
                )
            )
            seg_counter += 1
            text_buf = []

    i = 0
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 追踪 Markdown 代码围栏状态
        if stripped.startswith("```"):
            if not text_buf:
                text_start_line = i + 1
                text_start_in_fence = in_code_fence
                text_start_lang = code_lang
            if not in_code_fence:
                in_code_fence = True
                code_lang = stripped[3:].strip() or "text"
            else:
                in_code_fence = False
                code_lang = ""
            text_buf.append(line)
            i += 1
            continue

        tag_match = TAG_LINE_RE.match(line)
        if tag_match:
            # 先把之前的普通文本段落刷入列表
            flush_text_buf(i)

            tag_name = tag_match.group(1).upper()
            inline_note = (tag_match.group(2) or "").strip()
            end_idx = _find_ai_block_end(lines, i, in_code_fence)

            block_lines = lines[i : end_idx + 1]
            body_lines = lines[i + 1 : end_idx + 1]
            # 如果最后一行是 @AI:END，不计入 body_lines 提取
            if body_lines and END_TAG_RE.match(body_lines[-1]):
                body_lines = body_lines[:-1]

            extracted = extract_signature_and_purpose(body_lines, inline_note)
            raw_block = "\n".join(block_lines)
            meta = AI_TAGS[tag_name]

            segments.append(
                ParsedSegment(
                    id=f"ai_{seg_counter}",
                    kind="ai_block",
                    start_line=i + 1,
                    end_line=end_idx + 1,
                    raw_text=raw_block,
                    tag=tag_name,
                    meaning=meta["meaning"],
                    behavior=meta["behavior"],
                    signature=extracted["signature"],
                    purpose_comment=extracted["purpose_comment"],
                    hidden_body=extracted["hidden_body"],
                    hidden_line_count=extracted["hidden_line_count"],
                    in_code_fence=in_code_fence,
                    code_lang=code_lang,
                    block_hash=compute_block_hash(raw_block),
                )
            )
            seg_counter += 1
            i = end_idx + 1
            text_start_line = i + 1
            text_start_in_fence = in_code_fence
            text_start_lang = code_lang
        else:
            if not text_buf:
                text_start_line = i + 1
                text_start_in_fence = in_code_fence
                text_start_lang = code_lang
            text_buf.append(line)
            i += 1

    flush_text_buf(n)

    # 统计标签概览
    ai_blocks = [s for s in segments if s.kind == "ai_block"]
    summary_counts = {k: 0 for k in AI_TAGS.keys()}
    for b in ai_blocks:
        if b.tag in summary_counts:
            summary_counts[b.tag] += 1

    flowchart = build_flowchart_outline(segments, filename=filename)

    return {
        "filename": filename,
        "total_lines": n,
        "tag_registry": AI_TAGS,
        "counts": summary_counts,
        "flowchart": flowchart,
        "segments": [s.to_dict() for s in segments],
    }


def _extract_func_name(signature: str) -> Optional[str]:
    """从函数签名如 'def load_model():' 或 'export const routeTask = () =>' 中提取函数标识符"""
    if not signature:
        return None
    m = re.search(
        r"(?:async\s+)?(?:def|function\s*\*?|func|fn|class)\s+([a-zA-Z_$]\w*)",
        signature,
    )
    if m:
        return m.group(1)
    m_arrow = re.search(
        r"(?:const|let|var)\s+([a-zA-Z_$]\w*)\s*=\s*(?:async\s*)?(?:\(.*?\)|[a-zA-Z_$]\w*)\s*=>",
        signature,
    )
    return m_arrow.group(1) if m_arrow else None


def build_flowchart_outline(segments: List[ParsedSegment], filename: str = "document.txt") -> Dict[str, Any]:
    """
    构建文档的“流程图目录”数据结构 (Nodes + Edges)：
    - 节点 (Nodes):
      1. .md / .mdx / .mdc 文档提取 YAML Frontmatter 抬头与 Markdown 章节标题 (# / ## / ###，跳过代码围栏内部注释)
      2. .txt 文档提取顶部 ==== / ---- 抬头横幅标题或章节标题
      3. .py / .js 代码文件提取未加标签的顶层函数与类符号节点
      4. 所有文件中的 @AI:* 语义块
    - 连线 (Edges):
      1. 顺序架构流 (flow): 按文档自上而下的逻辑串联
      2. 函数调用依赖 (call): 自动检测如 @AI:EDIT 块内调用了 @AI:LOCK 块定义的函数 (例如 load_model())
    """
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, str]] = []
    func_map: Dict[str, str] = {}  # func_name -> node_id
    lower_fn = filename.lower()
    is_md = lower_fn.endswith((".md", ".markdown", ".mdx", ".mdc"))
    is_py = lower_fn.endswith(".py")
    is_js = lower_fn.endswith((".js", ".mjs", ".cjs"))
    is_txt = lower_fn.endswith(".txt")

    for seg in segments:
        if seg.kind == "text":
            seg_lines = seg.raw_text.splitlines()
            # 0. TXT 文件识别 ==== 或 ---- 包裹的文档抬头横幅
            if is_txt and seg_lines:
                idx_l = 0
                while idx_l < len(seg_lines):
                    s_line = seg_lines[idx_l].strip()
                    if re.match(r"^[=-]{4,}$", s_line):
                        banner_start = idx_l
                        idx_l += 1
                        banner_content = []
                        while idx_l < len(seg_lines) and not re.match(r"^[=-]{4,}$", seg_lines[idx_l].strip()):
                            if seg_lines[idx_l].strip():
                                banner_content.append(seg_lines[idx_l].strip())
                            idx_l += 1
                        if idx_l < len(seg_lines) and re.match(r"^[=-]{4,}$", seg_lines[idx_l].strip()) and banner_content:
                            node_id = f"txt_banner_{seg.id}_{banner_start}"
                            nodes.append({
                                "id": node_id,
                                "seg_id": seg.id,
                                "node_type": "heading",
                                "level": 1,
                                "tag": "SECTION",
                                "title": banner_content[0],
                                "subtitle": " · ".join(banner_content[1:]) if len(banner_content) > 1 else f"L{seg.start_line + banner_start}",
                                "start_line": seg.start_line + banner_start,
                                "end_line": seg.start_line + idx_l,
                            })
                            idx_l += 1
                            continue
                    idx_l += 1

            in_fence_local = bool(seg.in_code_fence)
            in_frontmatter = False
            fm_name = ""
            fm_desc = ""
            last_md_node_id: Optional[str] = None
            seen_ref_paths: set = set()

            for offset, line in enumerate(seg_lines):
                stripped = line.strip()
                if is_md:
                    # 识别顶部 YAML Frontmatter (--- ... ---) 并提取 Skill/文档元数据节点
                    if seg.start_line == 1 and offset == 0 and stripped == "---":
                        in_frontmatter = True
                        continue
                    if in_frontmatter:
                        if stripped in ("---", "..."):
                            in_frontmatter = False
                            if fm_name:
                                fm_node_id = f"fm_{seg.id}"
                                nodes.append({
                                    "id": fm_node_id,
                                    "seg_id": seg.id,
                                    "node_type": "heading",
                                    "level": 1,
                                    "tag": "CONTEXT",
                                    "title": fm_name,
                                    "subtitle": (fm_desc[:72] + "...") if len(fm_desc) > 72 else (fm_desc or f"Frontmatter · L1-{offset + 1}"),
                                    "start_line": 1,
                                    "end_line": offset + 1,
                                })
                                last_md_node_id = fm_node_id
                        else:
                            kv_m = re.match(r"^(name|title|description)\s*:\s*(.+)$", stripped, re.IGNORECASE)
                            if kv_m:
                                k_low = kv_m.group(1).lower()
                                v_clean = kv_m.group(2).strip().strip("'\"")
                                if k_low in ("name", "title") and not fm_name and v_clean not in ("|", ">"):
                                    fm_name = v_clean
                                elif k_low == "description" and v_clean not in ("|", ">", "|-", ">-"):
                                    fm_desc = v_clean
                        continue
                    # 追踪代码围栏，防止将 ```bash 内部的 # 注释误判为 Markdown 标题
                    if stripped.startswith("```"):
                        in_fence_local = not in_fence_local
                        continue

                    if not in_fence_local:
                        hm = re.match(r"^(#{1,3})\s+(.+)$", stripped)
                        if hm:
                            node_id = f"heading_{seg.id}_{offset}"
                            nodes.append({
                                "id": node_id,
                                "seg_id": seg.id,
                                "node_type": "heading",
                                "level": len(hm.group(1)),
                                "tag": "SECTION",
                                "title": hm.group(2).strip(),
                                "subtitle": f"章节 · L{seg.start_line + offset}",
                                "start_line": seg.start_line + offset,
                                "end_line": seg.end_line,
                            })
                            last_md_node_id = node_id
                            seen_ref_paths = set()

                    # 自动探测 Markdown (尤其是 SKILL.md) 中引用的 scripts/、references/、resources/、examples/ 子文件
                    if last_md_node_id:
                        for ref_m in re.finditer(r"(?:scripts|references|resources|examples)/[a-zA-Z0-9_./-]+\.[a-zA-Z0-9]+", line):
                            ref_p = ref_m.group(0)
                            if ref_p not in seen_ref_paths:
                                seen_ref_paths.add(ref_p)
                                edges.append({
                                    "from": last_md_node_id,
                                    "to": ref_p,
                                    "kind": "call",
                                    "label": ref_p,
                                })
                # 2. Python / JS 文件提取未标注 @AI:* 的顶层函数或类作为代码符号节点
                elif (is_py or is_js) and (len(line) - len(line.lstrip()) == 0) and SIGNATURE_RE.match(line):
                    lang_tag = "PY" if is_py else "JS"
                    node_id = f"{lang_tag.lower()}_{seg.id}_{offset}"
                    fname = _extract_func_name(stripped)
                    if fname:
                        func_map[fname] = node_id
                    nodes.append({
                        "id": node_id,
                        "seg_id": seg.id,
                        "node_type": "code_symbol",
                        "tag": lang_tag,
                        "title": stripped,
                        "subtitle": f"{lang_tag} Top-level · L{seg.start_line + offset}",
                        "start_line": seg.start_line + offset,
                        "end_line": seg.end_line,
                    })
        elif seg.kind == "ai_block":
            func_name = _extract_func_name(seg.signature or "")
            if func_name:
                func_map[func_name] = seg.id
            nodes.append({
                "id": seg.id,
                "seg_id": seg.id,
                "node_type": "ai_block",
                "tag": seg.tag,
                "meaning": seg.meaning,
                "behavior": seg.behavior,
                "title": seg.signature or seg.meaning or seg.tag,
                "subtitle": seg.purpose_comment or seg.behavior or "",
                "hidden_line_count": seg.hidden_line_count,
                "start_line": seg.start_line,
                "end_line": seg.end_line,
            })

    # 1. 生成主干顺序流边 (Sequential Flow Edges)
    for idx in range(len(nodes) - 1):
        edges.append({
            "from": nodes[idx]["id"],
            "to": nodes[idx + 1]["id"],
            "kind": "flow",
            "label": "next",
        })

    # 2. 生成跨块函数调用边 (Call Dependency Edges，如 @AI:EDIT 调用 @AI:LOCK 的 load_model)
    for seg in segments:
        if seg.kind == "ai_block":
            body_to_scan = f"{seg.hidden_body or ''}\n{seg.raw_text or ''}"
            own_func = _extract_func_name(seg.signature or "")
            for fname, target_node_id in func_map.items():
                if fname != own_func and target_node_id != seg.id:
                    if re.search(rf"\b{re.escape(fname)}\s*\(", body_to_scan):
                        edges.append({
                            "from": seg.id,
                            "to": target_node_id,
                            "kind": "call",
                            "label": f"调用 {fname}()",
                        })

    return {
        "nodes": nodes,
        "edges": edges,
    }


def update_segment_in_document(
    original_text: str,
    start_line: int,
    end_line: int,
    new_raw_text: str,
) -> str:
    """
    窗口化修改保存：将用户在弹窗中修改后的方块内容精准替换回原文档对应行（1-based），
    保证其余所有文本与格式 100% 无损。
    """
    lines = original_text.splitlines()
    before = lines[: max(0, start_line - 1)]
    after = lines[end_line:]
    replacement = new_raw_text.splitlines()
    return "\n".join(before + replacement + after) + ("\n" if original_text.endswith("\n") else "")
