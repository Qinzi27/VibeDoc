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

# 匹配函数/类/结构签名行 (Python, JS/TS/ESM, Shell/Bash/Zsh, Go, Rust, C/C++)
SIGNATURE_RE = re.compile(
    r"^\s*(?:"
    r"(?:async\s+)?def\s+[a-zA-Z_]\w*\s*\(.*?\)\s*(?:->\s*[^:]+)?\s*:|"
    r"class\s+[a-zA-Z_]\w*(?:\s*\(.*?\))?\s*:|"
    r"(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*[a-zA-Z_$]\w*\s*\(.*?\)\s*\{?|"
    r"(?:export\s+(?:default\s+)?)?class\s+[a-zA-Z_$]\w*(?:\s+extends\s+[a-zA-Z0-9_$.]+)?\s*\{?|"
    r"(?:export\s+)?(?:const|let|var)\s+[a-zA-Z_$]\w*\s*=\s*(?:async\s*)?(?:\(.*?\)|[a-zA-Z_$]\w*)\s*=>\s*\{?|"
    r"function\s+[a-zA-Z_][a-zA-Z0-9_-]*\s*(?:\(\s*\))?\s*\{|"
    r"[a-zA-Z_][a-zA-Z0-9_-]*\s*\(\s*\)\s*\{|"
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
    tag_m = TAG_LINE_RE.match(lines[start_idx])
    tag_kind = tag_m.group(1).upper() if tag_m else ""
    has_inline_note = bool(tag_m and (tag_m.group(2) or "").strip())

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
            # 遇到空行：若单行 CONSTRAINT/CONTEXT/SKIP 标签自身已带行内说明且紧跟空行，则在此直接闭合
            if not seen_non_empty:
                if has_inline_note and tag_kind in ("CONSTRAINT", "CONTEXT", "SKIP"):
                    return start_idx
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

    lower_fn = filename.lower()
    if lower_fn.endswith((".sh", ".bash", ".zsh")):
        segments = _split_shell_segments(segments)
    elif lower_fn.endswith((".md", ".markdown", ".mdx", ".mdc")):
        segments = _split_markdown_segments(segments)
    elif lower_fn.endswith(".py"):
        segments = _split_python_segments(segments)
    elif lower_fn.endswith((".js", ".mjs", ".cjs", ".ts")):
        segments = _split_js_segments(segments)
    elif lower_fn.endswith(".txt"):
        segments = _split_txt_segments(segments)

    # 为所有普通模块化段落补充 signature / purpose_comment / block_hash，支持任意模块点击快速编辑
    for idx_s, s_item in enumerate(segments, start=1):
        if s_item.kind == "text":
            s_item.id = f"seg_{idx_s}"
            _enrich_text_segment_meta(s_item, filename)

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


def _emit_trimmed_chunks(seg: ParsedSegment, lines: List[str], raw_chunks: List[tuple]) -> List[ParsedSegment]:
    """将 (start_idx, end_idx) 索引区间去除首尾纯空行后生成精准行号的 ParsedSegment 列表"""
    out: List[ParsedSegment] = []
    for c_start, c_end in raw_chunks:
        while c_start <= c_end and not lines[c_start].strip():
            c_start += 1
        while c_end >= c_start and not lines[c_end].strip():
            c_end -= 1
        if c_start <= c_end:
            sub_raw = "\n".join(lines[c_start : c_end + 1])
            out.append(
                ParsedSegment(
                    id=seg.id,
                    kind="text",
                    start_line=seg.start_line + c_start,
                    end_line=seg.start_line + c_end,
                    raw_text=sub_raw,
                    in_code_fence=seg.in_code_fence,
                    code_lang=seg.code_lang,
                )
            )
    return out


def _split_markdown_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将普通 Markdown 文档按章节标题 (# / ## / ### / ####) 与顶部 YAML Frontmatter 自动拆分为独立模块段落，
    使没有 @AI:* 注释的 Markdown 文件也能按章节模块独立渲染、悬浮高亮并点击快速编辑。
    """
    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[tuple] = []
        i = 0
        # 1. 识别顶部 YAML Frontmatter (--- ... ---)
        if seg.start_line == 1 and lines[0].strip() == "---":
            fm_end = -1
            for k in range(1, min(n, 60)):
                if lines[k].strip() in ("---", "..."):
                    fm_end = k
                    break
            if fm_end > 0:
                chunks.append((0, fm_end))
                i = fm_end + 1

        # 2. 按围栏外的 Markdown 标题 (# ~ ####) 切分章节模块
        curr_start: Optional[int] = None
        in_fence = False
        for k in range(i, n):
            s = lines[k].strip()
            if s.startswith("```") or s.startswith("~~~"):
                in_fence = not in_fence
            if not in_fence and re.match(r"^#{1,4}\s+\S+", s):
                if curr_start is not None and any(lines[m].strip() for m in range(curr_start, k)):
                    chunks.append((curr_start, k - 1))
                    curr_start = k
            if curr_start is None and s:
                curr_start = k

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _split_python_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将未加 @AI:* 注释的 Python 文件自动按模块拆分为：
    1. 顶部 Header 模块 (Shebang / 编码声明 / 模块 Docstring / 顶层 import 块)
    2. 顶层函数 (def / async def)、类 (class) 及装饰器模块 (@decorator)
    3. 顶层常量配置或 if __name__ == '__main__': 入口模块
    """
    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[tuple] = []
        i = 0

        # 1. 若在文件首部，提取 Python Header (注释 + 模块 Docstring + 顶层 import)
        if seg.start_line == 1:
            header_end = -1
            in_doc = False
            doc_delim = ""
            paren_depth = 0
            while i < n:
                s = lines[i].strip()
                indent = len(lines[i]) - len(lines[i].lstrip())
                if in_doc:
                    header_end = i
                    if doc_delim in s:
                        in_doc = False
                    i += 1
                    continue
                if paren_depth > 0:
                    header_end = i
                    paren_depth += s.count("(") - s.count(")")
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if s.startswith("#"):
                    # 若注释下方紧跟顶层 def / class / @decorator，则将该注释留给下方的函数/类模块
                    look = i + 1
                    while look < n and lines[look].strip().startswith("#"):
                        look += 1
                    if look < n:
                        lk_s = lines[look].strip()
                        lk_ind = len(lines[look]) - len(lines[look].lstrip())
                        if lk_ind == 0 and re.match(r"^(?:async\s+def|def|class|@)\b", lk_s):
                            break
                    header_end = i
                    i += 1
                    continue
                if header_end < i and (s.startswith('"""') or s.startswith("'''")):
                    doc_delim = s[:3]
                    header_end = i
                    if s.count(doc_delim) == 1:
                        in_doc = True
                    i += 1
                    continue
                if indent == 0 and re.match(r"^(?:import\s+|from\s+[a-zA-Z0-9_.]+\s+import\s+)", s):
                    header_end = i
                    paren_depth += s.count("(") - s.count(")")
                    i += 1
                    continue
                break

            if header_end >= 0:
                chunks.append((0, header_end))
                i = header_end + 1
            else:
                i = 0

        # 2. 拆分顶层 def / class / @decorator / if __name__ 模块
        curr_start: Optional[int] = None
        curr_has_code = False
        in_def_or_class = False
        pending_comment_start: Optional[int] = None

        for k in range(i, n):
            raw_l = lines[k]
            s = raw_l.strip()
            indent = len(raw_l) - len(raw_l.lstrip())

            if not s:
                continue

            if indent == 0 and s.startswith("#"):
                if pending_comment_start is None:
                    pending_comment_start = k
                if curr_start is None:
                    curr_start = k
                continue

            is_top_symbol = indent == 0 and bool(
                re.match(r"^(?:async\s+def|def|class)\s+[a-zA-Z_]\w*", s)
                or s.startswith("@")
                or re.match(r"^if\s+__name__\s*==", s)
            )
            # 连续装饰器 (@a \n @b \n def f) 不切分
            prev_non_empty = ""
            if k > i:
                for p_idx in range(k - 1, i - 1, -1):
                    if lines[p_idx].strip():
                        prev_non_empty = lines[p_idx].strip()
                        break
            is_Stacked_After_Decorator = prev_non_empty.startswith("@")

            if is_top_symbol and not is_Stacked_After_Decorator:
                if curr_has_code and curr_start is not None:
                    split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                    if split_end >= curr_start:
                        chunks.append((curr_start, split_end))
                    curr_start = pending_comment_start if pending_comment_start is not None else k
                elif curr_start is None:
                    curr_start = pending_comment_start if pending_comment_start is not None else k
                curr_has_code = True
                in_def_or_class = bool(re.match(r"^(?:async\s+def|def|class)\b", s) or s.startswith("@"))
                pending_comment_start = None
                continue

            # 若之前在顶层函数/类体内，现在回到了 indent == 0 的普通顶层语句，说明上一个函数/类已结束
            if indent == 0 and in_def_or_class and not s.startswith((")", "]", "}")):
                if curr_start is not None:
                    split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                    if split_end >= curr_start:
                        chunks.append((curr_start, split_end))
                curr_start = pending_comment_start if pending_comment_start is not None else k
                in_def_or_class = False

            if curr_start is None:
                curr_start = pending_comment_start if pending_comment_start is not None else k
            curr_has_code = True
            pending_comment_start = None

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _split_js_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将未加 @AI:* 注释的 JS/TS/ESM 文件自动拆分为：
    1. 顶部 Header 模块 (文件头注释 + import / require 块)
    2. 顶层函数、类、export 导出块与独立逻辑模块
    """
    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[tuple] = []
        i = 0

        if seg.start_line == 1:
            header_end = -1
            in_block_comment = False
            while i < n:
                s = lines[i].strip()
                if in_block_comment:
                    header_end = i
                    if "*/" in s:
                        in_block_comment = False
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if s.startswith("#!") or s.startswith('"use strict"') or s.startswith("'use strict'"):
                    header_end = i
                    i += 1
                    continue
                if s.startswith("//") or s.startswith("/*"):
                    # 若注释紧贴在下方的函数/类/export 之上，且已经有过 Header 内容，则留给下方函数做 JSDoc
                    look = i + 1
                    temp_bc = s.startswith("/*") and ("*/" not in s)
                    while look < n:
                        ls = lines[look].strip()
                        if temp_bc:
                            if "*/" in ls:
                                temp_bc = False
                            look += 1
                            continue
                        if ls.startswith("//") or ls.startswith("/*"):
                            if ls.startswith("/*") and "*/" not in ls:
                                temp_bc = True
                            look += 1
                            continue
                        break
                    if look < n and header_end >= 0:
                        lk_s = lines[look].strip()
                        if SIGNATURE_RE.match(lines[look]) or re.match(r"^export\s+(?:default\s+|async\s+|function\b|class\b|const\b|let\b)", lk_s):
                            break
                    header_end = i
                    if s.startswith("/*") and "*/" not in s:
                        in_block_comment = True
                    i += 1
                    continue
                if re.match(r"^(?:import\s+.+|(?:const|let|var)\s+.+?=\s*require\(.+)", s):
                    header_end = i
                    i += 1
                    continue
                break

            if header_end >= 0:
                chunks.append((0, header_end))
                i = header_end + 1
            else:
                i = 0

        curr_start: Optional[int] = None
        curr_has_code = False
        pending_comment_start: Optional[int] = None
        brace_depth = 0
        in_bc = False

        for k in range(i, n):
            raw_l = lines[k]
            s = raw_l.strip()
            indent = len(raw_l) - len(raw_l.lstrip())

            if in_bc:
                if curr_start is None:
                    curr_start = k
                if "*/" in s:
                    in_bc = False
                continue

            if not s:
                continue

            if brace_depth == 0 and indent == 0 and (s.startswith("//") or s.startswith("/*")):
                if pending_comment_start is None:
                    pending_comment_start = k
                if curr_start is None:
                    curr_start = k
                if s.startswith("/*") and "*/" not in s:
                    in_bc = True
                continue

            is_top_decl = (
                brace_depth == 0
                and indent == 0
                and bool(
                    SIGNATURE_RE.match(raw_l)
                    or re.match(r"^export\s+(?:default\s+|async\s+|function\b|class\b|const\b|let\b)", s)
                    or re.match(r"^module\.exports\b", s)
                )
            )

            if is_top_decl and curr_has_code and curr_start is not None:
                split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                if split_end >= curr_start:
                    chunks.append((curr_start, split_end))
                curr_start = pending_comment_start if pending_comment_start is not None else k

            if curr_start is None:
                curr_start = pending_comment_start if pending_comment_start is not None else k
            curr_has_code = True
            pending_comment_start = None

            code_no_comment = re.sub(r"//.*$", "", s)
            brace_depth += code_no_comment.count("{") - code_no_comment.count("}")
            if brace_depth < 0:
                brace_depth = 0

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _split_txt_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将普通 .txt 文档按 ==== / ---- 抬头横幅或空行分隔的章节段落拆分为可独立点击编辑的模块
    """
    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[tuple] = []
        i = 0
        # 识别顶部 ==== / ---- 横幅块
        if n >= 3 and re.match(r"^[=-]{4,}$", lines[0].strip()):
            k = 1
            while k < n and not re.match(r"^[=-]{4,}$", lines[k].strip()):
                k += 1
            if k < n:
                chunks.append((0, k))
                i = k + 1

        curr_start: Optional[int] = None
        curr_lines_count = 0
        for k in range(i, n):
            s = lines[k].strip()
            if not s:
                if curr_start is not None and curr_lines_count >= 2:
                    chunks.append((curr_start, k - 1))
                    curr_start = None
                    curr_lines_count = 0
                continue
            if curr_start is None:
                curr_start = k
            curr_lines_count += 1

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _enrich_text_segment_meta(seg: ParsedSegment, filename: str) -> None:
    """为普通模块段落 (kind == 'text') 提取标题签名、说明摘要与 SHA-256 指纹，供快速编辑弹窗与卡片使用"""
    seg.block_hash = compute_block_hash(seg.raw_text)
    non_empty = [l.strip() for l in seg.raw_text.splitlines() if l.strip()]
    if not non_empty:
        seg.signature = f"Module L{seg.start_line}-{seg.end_line}"
        seg.purpose_comment = ""
        return

    lower_fn = filename.lower()
    if lower_fn.endswith((".sh", ".bash", ".zsh")):
        info = _summarize_shell_segment(seg, filename)
        seg.signature = info["title"]
        seg.purpose_comment = info["subtitle"]
        return

    if lower_fn.endswith((".md", ".markdown", ".mdx", ".mdc")):
        if non_empty[0] == "---":
            fm_title = "YAML Frontmatter"
            fm_desc = ""
            for l in non_empty[1:]:
                if l in ("---", "..."):
                    break
                m = re.match(r"^(name|title|description)\s*:\s*(.+)$", l, re.IGNORECASE)
                if m:
                    k_low = m.group(1).lower()
                    v_val = m.group(2).strip().strip("'\"")
                    if k_low in ("name", "title") and v_val not in ("|", ">"):
                        fm_title = f"Frontmatter · {v_val}"
                    elif k_low == "description" and v_val not in ("|", ">", "|-", ">-"):
                        fm_desc = v_val
            seg.signature = fm_title
            seg.purpose_comment = fm_desc[:80] if fm_desc else f"元数据配置 · L{seg.start_line}-{seg.end_line}"
            return
        first_h = re.match(r"^(#{1,6})\s+(.+)$", non_empty[0])
        if first_h:
            seg.signature = first_h.group(2).strip()
            body_preview = next((l for l in non_empty[1:] if not l.startswith("#") and not l.startswith("```")), "")
            seg.purpose_comment = body_preview[:72] if body_preview else f"Markdown 章节 (H{len(first_h.group(1))})"
            return

    # Python / JS / 通用代码或文本模块：复用 extract_signature_and_purpose
    raw_lines = [l for l in seg.raw_text.splitlines() if not l.strip().startswith("#!")]
    extracted = extract_signature_and_purpose(raw_lines or seg.raw_text.splitlines())
    sig = extracted.get("signature") or non_empty[0][:64]
    purpose = extracted.get("purpose_comment") or ""
    if seg.start_line == 1 and lower_fn.endswith((".py", ".js", ".mjs", ".cjs", ".ts")) and not _extract_func_name(sig):
        base_name = filename.split("/")[-1]
        if sig.startswith(('"""', "'''")) and not purpose:
            purpose = sig.strip("\"' ")
        sig = f"{base_name} · Header"
    seg.signature = sig
    seg.purpose_comment = purpose


def _is_sh_header_var_or_set(stripped: str) -> bool:
    """判断是否为 Shell 顶层安全标志 (set -...) 或简单环境变量赋值 (export VAR=... / VAR=...)"""
    if re.match(r"^set\s+(?:-[a-zA-Z]+|-o\s+[a-zA-Z0-9_-]+)", stripped):
        return True
    if re.match(r"^(?:export\s+|readonly\s+)?[a-zA-Z_][a-zA-Z0-9_]*=", stripped):
        return True
    return False


def _split_shell_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将 Shell 脚本 (.sh / .bash / .zsh) 中的普通文本段按逻辑自动拆分为多个独立段落 (ParsedSegment)：
    1. 顶部 Header 段 (Shebang + 文件头说明注释 + set 安全选项 + 顶层全局常量/环境变量)
    2. 顶层函数定义段 (foo() { ... } 或 function foo() { ... })
    3. 注释引导的逻辑步骤段 (# 检查参数 / # Step 1 / # === ... ===)
    4. 顶层空行分隔或独立控制流段落 (if...fi / for...done / case...esac / 命令组)
    保证每一段都拥有精确的 start_line 与 end_line，支持单独展示卡片、单独弹窗编辑与大纲定位。
    """
    result: List[ParsedSegment] = []
    seg_idx = 1

    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue

        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[tuple] = []  # (start_idx, end_idx) 0-based inclusive within `lines`
        i = 0

        # 1. 若位于文件首部 (start_line == 1)，优先拆分出干净的 Shell Header 段
        if seg.start_line == 1:
            header_end = -1
            # 1a. Shebang
            if i < n and lines[i].strip().startswith("#!"):
                header_end = i
                i += 1
            # 1b. 紧跟在 Shebang 后的文件级说明注释（遇到空行、Stage 横幅或紧贴可执行语句的步骤注释时停止）
            while i < n:
                t = lines[i].strip()
                if not t:
                    i += 1
                    break
                if re.match(r"^#\s*(?:[=-]{3,}\s*)?(?:\[\d+/\d+\]|Step\s+\d+|Stage\s+\d+|Phase\s+\d+|阶段\s*\d+|步骤\s*\d+|\d+\.\s+\S+)", t, re.IGNORECASE):
                    break
                if t.startswith("#"):
                    # 预判该注释块后是否紧跟非 Header 的业务命令（如 if/for/echo/python3/函数）
                    look = i + 1
                    while look < n and lines[look].strip().startswith("#"):
                        look += 1
                    if look < n and lines[look].strip() and not _is_sh_header_var_or_set(lines[look].strip()):
                        if header_end >= 0:
                            break
                    header_end = i
                    i += 1
                else:
                    break

            # 1c. 收集顶部的 set 安全模式与顶层常量配置 (VAR=... / export VAR=...)
            while i < n:
                t = lines[i].strip()
                if not t:
                    i += 1
                    continue
                if _is_sh_header_var_or_set(t):
                    header_end = i
                    i += 1
                    continue
                if t.startswith("#"):
                    # 仅当注释下方仍然是顶层环境变量/set 时才纳入 Header，否则留给第一个业务分段做标题
                    look = i + 1
                    while look < n and (not lines[look].strip() or lines[look].strip().startswith("#")):
                        look += 1
                    if look < n and _is_sh_header_var_or_set(lines[look].strip()):
                        header_end = i
                        i += 1
                        continue
                    break
                break

            if header_end >= 0:
                chunks.append((0, header_end))
                i = header_end + 1
            else:
                i = 0

        # 2. 对剩余代码行进行语法感知的顶层逻辑分段
        curr_start: Optional[int] = None
        curr_end: Optional[int] = None
        curr_has_code = False
        curr_code_lines = 0
        curr_has_comment = False

        if_depth = 0
        loop_depth = 0
        case_depth = 0
        brace_depth = 0
        paren_depth = 0
        heredoc_eof: Optional[str] = None
        line_cont = False

        def flush_curr():
            nonlocal curr_start, curr_end, curr_has_code, curr_code_lines, curr_has_comment
            if curr_start is not None and curr_end is not None and curr_end >= curr_start:
                chunks.append((curr_start, curr_end))
            curr_start = None
            curr_end = None
            curr_has_code = False
            curr_code_lines = 0
            curr_has_comment = False

        k = i
        while k < n:
            raw_l = lines[k]
            s = raw_l.strip()

            # 处理 Heredoc 内部行
            if heredoc_eof is not None:
                if curr_start is None:
                    curr_start = k
                curr_end = k
                if s == heredoc_eof:
                    heredoc_eof = None
                k += 1
                continue

            at_top = (
                if_depth == 0
                and loop_depth == 0
                and case_depth == 0
                and brace_depth == 0
                and paren_depth == 0
                and not line_cont
            )

            if at_top:
                # 规则 A: 顶层空行 —— 若当前段已有可执行代码，则在空行处自然分段
                if not s:
                    if curr_has_code:
                        flush_curr()
                    k += 1
                    continue

                # 规则 B: 顶层注释行 —— 若当前段已有可执行代码（即使无空行），新注释标志着下一逻辑段的开始
                if s.startswith("#"):
                    # 特判三行横幅 (# ==== \n # Title \n # ====) 的闭合底线，不单独切碎
                    is_closing_banner = (
                        re.match(r"^#\s*[-=*]{4,}\s*$", s) is not None
                        and not curr_has_code
                    )
                    if curr_has_code and not is_closing_banner:
                        flush_curr()
                    if curr_start is None:
                        curr_start = k
                    curr_end = k
                    curr_has_comment = True
                    k += 1
                    continue

                # 规则 C: 顶层函数定义或大型控制块开始 —— 若当前段已有代码，先刷出前一段
                is_fn_sig = SIGNATURE_RE.match(raw_l) is not None
                is_compound_start = re.match(r"^(?:if|for|while|until|case)\b", s) is not None
                if curr_has_code and (is_fn_sig or (is_compound_start and (not curr_has_comment or curr_code_lines >= 2))):
                    flush_curr()

            # 将当前非空代码行加入当前分段
            if curr_start is None:
                curr_start = k
            curr_end = k
            if s and not s.startswith("#"):
                curr_has_code = True
                curr_code_lines += 1

            # 剥离行尾注释后更新语法嵌套深度
            code_part = re.sub(r"(?<!\$)#.*$", "", s).strip()

            # 检测 Heredoc 开始 (如 cat <<EOF 或 python3 - <<'PY')
            hd_m = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?\s*$", code_part)
            if hd_m:
                heredoc_eof = hd_m.group(1)

            line_cont = code_part.endswith("\\")

            # 统计控制流关键字深度 (仅匹配语句起始位置)
            for clause in re.split(r"[;&|]+", code_part):
                c_strip = clause.strip()
                if re.match(r"^(?:if)\b", c_strip):
                    if_depth += 1
                elif re.match(r"^(?:fi)\b", c_strip):
                    if_depth = max(0, if_depth - 1)
                elif re.match(r"^(?:for|while|until)\b", c_strip):
                    loop_depth += 1
                elif re.match(r"^(?:done)\b", c_strip):
                    loop_depth = max(0, loop_depth - 1)
                elif re.match(r"^(?:case)\b", c_strip):
                    case_depth += 1
                elif re.match(r"^(?:esac)\b", c_strip):
                    case_depth = max(0, case_depth - 1)

            # 统计顶层花括号函数体深度
            was_brace = brace_depth
            if code_part.endswith("{") or re.match(r"^(?:function\s+[a-zA-Z0-9_-]+|[a-zA-Z_][a-zA-Z0-9_-]*\s*\(\s*\))\s*\{", code_part):
                brace_depth += 1
            if s == "}" or s.startswith("}"):
                brace_depth = max(0, brace_depth - 1)

            if code_part.endswith("(") and not code_part.endswith("$("):
                paren_depth += 1
            elif s.startswith(")") and case_depth == 0:
                paren_depth = max(0, paren_depth - 1)

            # 若一个顶层函数体刚刚闭合 (`}`)，立即成段
            if was_brace > 0 and brace_depth == 0 and if_depth == 0 and loop_depth == 0 and case_depth == 0:
                flush_curr()

            k += 1

        flush_curr()

        if not chunks:
            result.append(seg)
            continue

        for c_start, c_end in chunks:
            sub_raw = "\n".join(lines[c_start : c_end + 1])
            result.append(
                ParsedSegment(
                    id=f"seg_{seg_idx}",
                    kind="text",
                    start_line=seg.start_line + c_start,
                    end_line=seg.start_line + c_end,
                    raw_text=sub_raw,
                    in_code_fence=seg.in_code_fence,
                    code_lang=seg.code_lang,
                )
            )
            seg_idx += 1

    return result


def _summarize_shell_segment(seg: ParsedSegment, filename: str) -> Dict[str, str]:
    """为拆分的每个 Shell 段落提炼人类可读的阶段标题、徽章类型与副标题"""
    lines = [l.strip() for l in seg.raw_text.splitlines() if l.strip()]
    if not lines:
        return {"badge": "STEP", "title": "Shell Segment", "subtitle": f"L{seg.start_line}-{seg.end_line}", "node_type": "heading", "func_name": ""}

    # 1. 首段 Header
    if seg.start_line == 1:
        doc_comments = []
        runtime = "sh"
        for l in lines:
            if l.startswith("#!"):
                m = re.search(r"([a-zA-Z0-9_.-]+)\s*$", l)
                if m:
                    runtime = m.group(1)
            elif l.startswith("#"):
                clean = re.sub(r"^#+\s*|\s*[=-]{3,}\s*$", "", l).strip()
                if clean and not re.match(r"^[-=*_~]{3,}$", clean):
                    doc_comments.append(clean)
        title = doc_comments[0] if doc_comments else f"{filename.split('/')[-1]} · 环境与头部配置"
        return {
            "badge": "HEADER",
            "title": title,
            "subtitle": f"🐚 {runtime} · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
            "func_name": "",
        }

    # 2. 提取段落开头的注释标题与第一条可执行命令
    comments = []
    first_code = ""
    func_sig = ""
    for l in lines:
        if l.startswith("#"):
            clean = re.sub(r"^#+\s*[=-]*\s*|\s*[=-]*$", "", l).strip()
            if clean and not re.match(r"^[-=*_~]{3,}$", clean):
                comments.append(clean)
        else:
            if not first_code:
                first_code = l
            if SIGNATURE_RE.match(l) and not func_sig:
                func_sig = l

    if func_sig:
        fname = _extract_func_name(func_sig) or func_sig
        sub = comments[0] if comments else f"Shell 函数定义 · L{seg.start_line}-{seg.end_line}"
        return {
            "badge": "FUNC",
            "title": f"{fname}()",
            "subtitle": sub,
            "node_type": "code_symbol",
            "func_name": fname,
        }

    # 3. 若有注释，直接以首条注释作为该分段卡片标题
    if comments:
        badge = "STAGE"
        if re.match(r"^if\b", first_code):
            badge = "IF"
        elif re.match(r"^(?:for|while|until)\b", first_code):
            badge = "LOOP"
        elif re.match(r"^case\b", first_code):
            badge = "CASE"
        return {
            "badge": badge,
            "title": comments[0],
            "subtitle": (first_code[:60] + ("..." if len(first_code) > 60 else "")) if first_code else f"L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
            "func_name": "",
        }

    # 4. 若无注释，根据第一条代码语句智能推断分段标题
    if re.match(r"^if\b", first_code):
        cond = re.sub(r"^if\s+|\s*;\s*then.*$", "", first_code).strip()
        return {"badge": "IF", "title": f"条件判断: {cond[:48]}", "subtitle": f"if 分支块 · L{seg.start_line}-{seg.end_line}", "node_type": "heading", "func_name": ""}
    if re.match(r"^(?:for|while|until)\b", first_code):
        loop_head = re.sub(r"\s*;\s*do.*$", "", first_code).strip()
        return {"badge": "LOOP", "title": f"循环处理: {loop_head[:48]}", "subtitle": f"循环块 · L{seg.start_line}-{seg.end_line}", "node_type": "heading", "func_name": ""}
    if re.match(r"^case\b", first_code):
        return {"badge": "CASE", "title": f"多路分支: {first_code[:48]}", "subtitle": f"case 分支块 · L{seg.start_line}-{seg.end_line}", "node_type": "heading", "func_name": ""}

    echo_m = re.match(r"^(?:echo|printf)\s+['\"]?([^'\"]+)['\"]?", first_code)
    if echo_m:
        msg = echo_m.group(1).strip()
        return {"badge": "STEP", "title": msg[:56], "subtitle": f"步骤输出与执行 · L{seg.start_line}-{seg.end_line}", "node_type": "heading", "func_name": ""}

    return {
        "badge": "EXEC",
        "title": first_code[:56] + ("..." if len(first_code) > 56 else ""),
        "subtitle": f"命令执行段 · L{seg.start_line}-{seg.end_line}",
        "node_type": "heading",
        "func_name": "",
    }


def _extract_func_name(signature: str) -> Optional[str]:
    """从函数签名如 'def load_model():'、'export const routeTask = () =>' 或 'run_step() {' 中提取函数标识符"""
    if not signature:
        return None
    m = re.search(
        r"(?:async\s+)?(?:def|function\s*\*?|func|fn|class)\s+([a-zA-Z_$][a-zA-Z0-9_$-]*)",
        signature,
    )
    if m:
        return m.group(1)
    m_arrow = re.search(
        r"(?:const|let|var)\s+([a-zA-Z_$]\w*)\s*=\s*(?:async\s*)?(?:\(.*?\)|[a-zA-Z_$]\w*)\s*=>",
        signature,
    )
    if m_arrow:
        return m_arrow.group(1)
    m_sh = re.match(r"^\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*\(\s*\)\s*\{?", signature)
    return m_sh.group(1) if m_sh else None


def build_flowchart_outline(segments: List[ParsedSegment], filename: str = "document.txt") -> Dict[str, Any]:
    """
    构建文档的“流程图目录”数据结构 (Nodes + Edges)：
    - 节点 (Nodes):
      1. .md / .mdx / .mdc 文档提取 YAML Frontmatter 抬头与 Markdown 章节标题 (# / ## / ###，跳过代码围栏内部注释)
      2. .txt 文档提取顶部 ==== / ---- 抬头横幅标题或章节标题
      3. .py / .js / .sh 代码文件提取阶段横幅、逻辑分段、未加标签的顶层函数与类符号节点
      4. 所有文件中的 @AI:* 语义块
    - 连线 (Edges):
      1. 顺序架构流 (flow): 按文档自上而下的逻辑串联
      2. 函数调用依赖 (call): 自动检测跨块调用及引用的脚本路径
    """
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, str]] = []
    func_map: Dict[str, str] = {}  # func_name -> node_id
    lower_fn = filename.lower()
    is_md = lower_fn.endswith((".md", ".markdown", ".mdx", ".mdc"))
    is_py = lower_fn.endswith(".py")
    is_js = lower_fn.endswith((".js", ".mjs", ".cjs", ".ts"))
    is_sh = lower_fn.endswith((".sh", ".bash", ".zsh"))
    is_txt = lower_fn.endswith(".txt")

    for seg in segments:
        if seg.kind == "text":
            seg_lines = seg.raw_text.splitlines()
            # 0. Shell 脚本：为每个自动拆分的逻辑段生成对应的流程图节点与子脚本引用边
            if is_sh and seg_lines:
                sh_info = _summarize_shell_segment(seg, filename)
                node_id = f"sh_node_{seg.id}"
                if sh_info["func_name"]:
                    func_map[sh_info["func_name"]] = node_id
                nodes.append({
                    "id": node_id,
                    "seg_id": seg.id,
                    "node_type": sh_info["node_type"],
                    "level": 1 if sh_info["badge"] == "HEADER" else 2,
                    "tag": "SH",
                    "title": sh_info["title"],
                    "subtitle": sh_info["subtitle"],
                    "start_line": seg.start_line,
                    "end_line": seg.end_line,
                })
                seen_refs: set = set()
                for line in seg_lines:
                    stripped = line.strip()
                    if stripped.startswith("#"):
                        continue
                    for ref_m in re.finditer(r"(?:\.{0,2}/)?[a-zA-Z0-9_./-]+\.(?:py|sh|bash|zsh|mjs|js|ts|json|yaml|yml)\b", stripped):
                        ref_p = ref_m.group(0)
                        if ref_p not in seen_refs:
                            seen_refs.add(ref_p)
                            edges.append({
                                "from": node_id,
                                "to": ref_p,
                                "kind": "call",
                                "label": ref_p,
                            })
                continue

            # 0b. TXT 文件识别 ==== 或 ---- 包裹的文档抬头横幅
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
                # 3. Python / JS 文件：为拆分出的每个函数/类/入口模块生成大纲节点
                elif (is_py or is_js) and offset == 0:
                    lang_tag = "PY" if is_py else "JS"
                    node_id = f"mod_node_{seg.id}"
                    fname = _extract_func_name(seg.signature or "")
                    if fname:
                        func_map[fname] = node_id
                    is_header = seg.start_line == 1 and not fname
                    nodes.append({
                        "id": node_id,
                        "seg_id": seg.id,
                        "node_type": "heading" if is_header else "code_symbol",
                        "tag": lang_tag,
                        "title": (f"{filename.split('/')[-1]} · Header" if is_header else (seg.signature or f"{lang_tag} Module")),
                        "subtitle": seg.purpose_comment or f"{lang_tag} Module · L{seg.start_line}-{seg.end_line}",
                        "start_line": seg.start_line,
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

    # 2. 生成跨块函数调用边 (Call Dependency Edges，支持有/无 @AI 标签的 Python/JS/Shell 模块互调)
    for seg in segments:
        if seg.kind == "ai_block":
            from_node_id = seg.id
        elif is_sh:
            from_node_id = f"sh_node_{seg.id}"
        elif is_py or is_js:
            from_node_id = f"mod_node_{seg.id}"
        else:
            continue

        body_lines_no_comment = [
            l for l in (f"{seg.hidden_body or ''}\n{seg.raw_text or ''}").splitlines()
            if not l.strip().startswith(("#", "//"))
        ]
        body_to_scan = "\n".join(body_lines_no_comment)
        own_func = _extract_func_name(seg.signature or "")
        for fname, target_node_id in func_map.items():
            if fname != own_func and target_node_id != from_node_id:
                matched = (
                    re.search(rf"(?<!function\s)\b{re.escape(fname)}\b(?!\s*\(\s*\))", body_to_scan)
                    if is_sh
                    else re.search(rf"\b{re.escape(fname)}\s*\(", body_to_scan)
                )
                if matched:
                    edges.append({
                        "from": from_node_id,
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
