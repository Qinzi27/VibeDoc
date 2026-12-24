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
from typing import List, Dict, Optional, Any, Tuple

from core.languages import LanguageSpec, get_language_by_filename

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
#   /* @AI:LOCK [可选说明] */
#   <!-- @AI:LOCK [可选说明] -->
#   -- @AI:LOCK [可选说明]
#   % @AI:LOCK [可选说明]
#   @AI:LOCK [可选说明]
TAG_LINE_RE = re.compile(
    r"^\s*(?:#|//|/\*+|<!--|--|%)?\s*@AI:(LOCK|EDIT|SKIP|CONSTRAINT|CONTEXT)\b\s*(?:[:-]?\s*(.*?))?(?:\*+/|-->)?\s*$",
    re.IGNORECASE,
)

# 匹配显式结束标签: # @AI:END / // @AI:END / /* @AI:END */ / <!-- @AI:END --> / -- @AI:END
END_TAG_RE = re.compile(
    r"^\s*(?:#|//|/\*+|<!--|--|%)?\s*@AI:END\b.*$",
    re.IGNORECASE,
)

# 匹配函数/类/接口/结构签名行 (Python, JS/TS/TSX/JSX, Shell, Go, Rust, C/C++, Java/C#/Swift/Kotlin, R, SQL, Julia, Lua, Ruby)
SIGNATURE_RE = re.compile(
    r"^\s*(?:"
    r"(?:async\s+)?def\s+[a-zA-Z_]\w*\s*\(.*?\)\s*(?:->\s*[^:]+)?\s*:|"
    r"class\s+[a-zA-Z_]\w*(?:\s*\(.*?\))?\s*:|"
    r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:async\s+)?function\s*\*?\s*[a-zA-Z_$]\w*\s*(?:<[^>]*>)?\s*\(.*|"
    r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?class\s+[a-zA-Z_$]\w*.*|"
    r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?interface\s+[a-zA-Z_$]\w*.*|"
    r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?type\s+[a-zA-Z_$]\w*(?:<[^>]*>)?\s*=.*|"
    r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:const\s+)?enum\s+[a-zA-Z_$]\w*.*|"
    r"(?:export\s+)?(?:const|let|var)\s+[a-zA-Z_$]\w*(?:\s*:\s*[^=]+)?\s*=\s*(?:async\s*)?(?:<[^>]*>\s*)?(?:\(.*?\)|[a-zA-Z_$]\w*)(?:\s*:\s*[^=]+)?\s*=>.*|"
    r"(?:export\s+)?(?:const|let|var)\s+[a-zA-Z_$]\w*(?:\s*:\s*[^=]+)?\s*=\s*(?:async\s+)?function\b.*|"
    r"(?:module\.)?exports\.[a-zA-Z_$]\w*\s*=\s*(?:async\s+)?(?:function\b|class\b|\([^)]*\)\s*=>|[a-zA-Z_$]\w*\s*=>).*|"
    r"module\.exports\s*=\s*(?:async\s+)?(?:function\b|class\b|\{).*|"
    r"function\s+[a-zA-Z_][a-zA-Z0-9_-]*\s*(?:\(\s*\))?\s*\{|"
    r"[a-zA-Z_][a-zA-Z0-9_-]*\s*\(\s*\)\s*\{|"
    r"(?:(?:public|private|fileprivate|internal|open|final|indirect|nonisolated|static|class|override|mutating|nonmutating|convenience|required|async)\s+)*func\s+(?:\([^)]*\)\s*)?[a-zA-Z_]\w*.*|"
    r"(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?(?:extern\s+\"[^\"]+\"\s+)?(?:fn|struct|enum|trait|impl|mod)\s+[a-zA-Z_<].*|"
    r"macro_rules!\s+[a-zA-Z_]\w*.*|"
    r"type\s+[a-zA-Z_]\w*(?:\[[^\]]*\])?\s+(?:struct|interface|func|[a-zA-Z_*\[].*)|"
    r"(?:(?:public|protected|private|internal|open|abstract|final|static|sealed|non-sealed|partial|readonly|ref|unsafe|data|enum|annotation|value|inline|suspend|override|operator|infix|tailrec|companion|virtual|async|extern)\s+)*(?:class|interface|struct|enum|record|protocol|extension|actor|object|namespace|fun)\s+[a-zA-Z_]\w*.*|"
    r"(?:typedef\s+)?(?:struct|enum|union|namespace|concept)\s+[a-zA-Z_]\w*.*|"
    r"[a-zA-Z_.][a-zA-Z0-9_.]*\s*(?:<-|=)\s*function\s*\(.*|"
    r"(?:local\s+)?function\s+[a-zA-Z_][a-zA-Z0-9_.:]*\s*\(.*|"
    r"(?:local\s+)?[a-zA-Z_][a-zA-Z0-9_.]*\s*=\s*function\s*\(.*|"
    r"(?:mutable\s+struct|abstract\s+type|primitive\s+type|baremodule|module|macro)\s+[a-zA-Z_]\w*.*|"
    r"def\s+(?:self\.)?[a-zA-Z_]\w*[!?=]?.*|"
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+|MATERIALIZED\s+)?(?:TABLE|VIEW|FUNCTION|PROCEDURE|TRIGGER|INDEX|TYPE|SCHEMA)\b.*"
    r")",
    re.IGNORECASE,
)

# 匹配 C/C++/Java/C# 风格的函数/方法声明行（如 `int main(int argc, char **argv) {` 或 `public User findById(long id) {`）
_C_LIKE_CONTROL_WORDS = frozenset({
    "if", "else", "for", "while", "switch", "catch", "return", "sizeof", "typeof",
    "alignof", "decltype", "new", "delete", "throw", "try", "lock", "using", "fixed",
    "foreach", "synchronized", "assert", "case", "default", "do", "goto", "break", "continue",
})

_C_LIKE_FUNC_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|inline|virtual|override|final|abstract|extern|constexpr|consteval|explicit|friend|synchronized|native|async|unsafe|sealed|partial|new|unsigned|signed|struct|enum|const|volatile|register)\s+)*"
    r"(?:[a-zA-Z_~][\w:<>,\s*&\[\]?]*?\s+)?"
    r"([a-zA-Z_~][a-zA-Z0-9_:~]*)\s*(?:<[^>]*>)?\s*\([^;]*\)\s*"
    r"(?:const\s*)?(?:noexcept(?:\([^)]*\))?\s*)?(?:override\s*)?(?:final\s*)?"
    r"(?:throws\s+[a-zA-Z0-9_.,\s]+)?(?:where\s+[^{]+)?(?::\s*[^{]+)?\{?\s*$"
)


def _match_c_like_func_name(line: str) -> Optional[str]:
    """识别 C/C++/Java/C# 函数或方法定义并返回函数名，严格排除控制流与赋值表达式。"""
    s = line.strip()
    if not s or s.startswith(("#", "//", "/*", "*", "@", "[")) or s.endswith(";"):
        return None
    if "=" in s.split("(", 1)[0]:
        return None
    if "(" not in s:
        return None
    # 函数定义通常以 { 结尾，或者参数列表闭合 (多行参数或 Allman 风格换行 `{`)
    m = _C_LIKE_FUNC_RE.match(s)
    if not m:
        return None
    raw_name = m.group(1)
    short_name = raw_name.split("::")[-1].lstrip("~")
    if not short_name or short_name in _C_LIKE_CONTROL_WORDS:
        return None
    # 若行首没有返回类型且既不是构造函数/析构函数，也没有 `{` 结尾，排除普通函数调用语句 foo(a, b)
    prefix = s[: s.index("(")].strip()
    has_type_or_mod = (" " in prefix) or ("::" in prefix) or prefix.startswith("~")
    if not has_type_or_mod and not s.endswith("{"):
        return None
    return raw_name


def _strip_strings_and_comments(
    line: str,
    comment_line: str = "//",
    block_start: Optional[str] = "/*",
    block_end: Optional[str] = "*/",
    in_block: bool = False,
) -> Tuple[str, bool]:
    """剥离行内注释与字符串字面量，仅保留可用于花括号/结构计数判断的代码骨架。"""
    out: List[str] = []
    i = 0
    n = len(line)
    in_quote: Optional[str] = None
    bs_len = len(block_start) if block_start else 0
    be_len = len(block_end) if block_end else 0
    cl_len = len(comment_line) if comment_line else 0

    while i < n:
        if in_block:
            if block_end and line[i : i + be_len] == block_end:
                in_block = False
                i += be_len
            else:
                i += 1
            continue

        ch = line[i]
        if in_quote:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if block_start and line[i : i + bs_len] == block_start:
            in_block = True
            i += bs_len
            continue

        if comment_line and line[i : i + cl_len] == comment_line:
            break

        if ch in ("'", '"', "`"):
            in_quote = ch
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out), in_block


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
    fence_marker: str = ""  # Opening delimiter when a Markdown sample spans @AI segments.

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
    elif s.startswith("#="):
        s = re.sub(r"^#=\s*|\s*=#$", "", s).strip()
    elif s.startswith("--[["):
        s = re.sub(r"^--\[\[\s*|\s*\]\]$", "", s).strip()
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

    # 1. 查找是否存在函数/类声明签名行 (如 def load_model(): 或 export function routeAgent() { 或 C/C++/Java/C# 方法)
    for idx, line in non_empty:
        if SIGNATURE_RE.match(line) or _match_c_like_func_name(line):
            sig_line_idx = idx
            signature_str = line.strip()
            break

    purpose_parts: List[str] = []
    is_strict_block_id = bool(inline_note and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", inline_note))
    if inline_note and (sig_line_idx is None or not is_strict_block_id):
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
            elif raw_l.startswith(("@", "#[", "[", "template")):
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


def _markdown_fence(line: str, marker: str) -> str:
    """Return the active fence after a trimmed line. Shorter delimiters are literals."""
    if marker:
        if line.startswith(marker) and not line.rstrip(marker[0]):
            return ""
        return marker
    if not line.startswith(("```", "~~~")):
        return ""
    match = re.match(r"^(`{3,}|~{3,})", line)
    return match.group() if match else ""


def _find_ai_block_end(lines: List[str], start_idx: int, in_code_fence: bool, marker: str = "") -> int:
    """
    给定 @AI:* 所在行 start_idx (0-based)，向上下文探测该语义块的结束行索引 (inclusive)。
    规则：
    1. 若遇到显式 # @AI:END，则在该行结束；
    2. 若遇到下一个 # @AI:* 标签，则在前一行结束；
    3. Markdown 代码围栏内的区块在同类型且长度足够的闭合标记前一行结束；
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

    def closes_fence(value: str) -> bool:
        if marker:
            return not _markdown_fence(value, marker)
        return in_code_fence and value.startswith("```")

    # 优先探测当前块是否具有显式闭合标签 # @AI:END（在下一个 @AI:* 标签或代码围栏闭合前）
    for j in range(start_idx + 1, n):
        j_line = lines[j]
        if closes_fence(j_line.strip()):
            break
        if TAG_LINE_RE.match(j_line):
            break
        if END_TAG_RE.match(j_line):
            return j

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 闭合代码围栏
        if closes_fence(stripped):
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
                        and not (closes_fence(next_strip) if marker else next_strip.startswith("```"))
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
        if (SIGNATURE_RE.match(line) or _match_c_like_func_name(line)) and not has_signature:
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


def parse_document(text: str, filename: str = "document.txt", *, include_flowchart: bool = True) -> Dict[str, Any]:
    """
    将 .txt / .md（或代码文本）无损解析为段落流（Segments），
    支持顶层 @AI:* 块以及 Markdown ``` 代码块内部的 @AI:* 块。
    """
    lines = text.splitlines()
    n = len(lines)
    segments: List[ParsedSegment] = []

    text_buf: List[str] = []
    text_start_line = 1
    text_start_marker = ""
    text_start_lang = ""
    seg_counter = 1

    lang_spec = get_language_by_filename(filename)
    splitter = lang_spec.splitter if lang_spec else ""
    marker = ""
    code_lang = ""

    def flush_text_buf(end_line_num: int):
        nonlocal text_buf, seg_counter
        if text_buf:
            if any(l.strip() for l in text_buf):
                raw = "\n".join(text_buf)
                segments.append(
                    ParsedSegment(
                        id=f"seg_{seg_counter}",
                        kind="text",
                        start_line=text_start_line,
                        end_line=end_line_num,
                        raw_text=raw,
                        in_code_fence=bool(text_start_marker),
                        fence_marker=text_start_marker,
                        code_lang=text_start_lang,
                    )
                )
                seg_counter += 1
            text_buf = []

    i = 0
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Preserve the opening delimiter through splits around governed blocks.
        if not text_buf:
            text_start_line = i + 1
            text_start_marker = marker
            text_start_lang = code_lang
        next_marker = marker
        if splitter == "markdown":
            next_marker = _markdown_fence(stripped, marker)
        elif stripped.startswith("```"):
            next_marker = "" if marker else "```"
        if marker != next_marker:
            marker = next_marker
            code_lang = (stripped[len(marker):].strip() or "text") if marker else ""
            text_buf.append(line)
            i += 1
            continue

        tag_match = TAG_LINE_RE.match(line)
        if tag_match:
            # 先把之前的普通文本段落刷入列表
            flush_text_buf(i)

            tag_name = tag_match.group(1).upper()
            inline_note = re.sub(r"\s*(?:\*+/|-->)\s*$", "", (tag_match.group(2) or "")).strip()
            end_idx = _find_ai_block_end(lines, i, bool(marker), marker if splitter == "markdown" else "")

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
                    in_code_fence=bool(marker),
                    fence_marker=marker,
                    code_lang=code_lang,
                    block_hash=compute_block_hash(raw_block),
                )
            )
            seg_counter += 1
            i = end_idx + 1
        else:
            text_buf.append(line)
            i += 1

    flush_text_buf(n)

    if splitter == "shell":
        segments = _split_shell_segments(segments)
    elif splitter == "markdown":
        segments = _split_markdown_segments(segments)
    elif splitter == "python":
        segments = _split_python_segments(segments)
    elif splitter == "js":
        segments = _split_js_segments(segments)
    elif splitter == "brace":
        segments = _split_brace_language_segments(segments, lang_spec)
    elif splitter == "r":
        segments = _split_r_segments(segments)
    elif splitter == "sql":
        segments = _split_sql_segments(segments)
    elif splitter == "end_block":
        segments = _split_end_block_segments(segments, lang_spec)
    elif splitter == "html":
        segments = _split_html_segments(segments)
    elif splitter == "css":
        segments = _split_css_segments(segments)
    elif splitter == "txt":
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

    # Review and Git selection need only the segments, not a rendered outline.
    flowchart = build_flowchart_outline(segments, filename=filename) if include_flowchart else None

    return {
        "filename": filename,
        "language": lang_spec.to_public_dict() if lang_spec else None,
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
        marker = ""
        for k in range(i, n):
            s = lines[k].strip()
            marker = _markdown_fence(s, marker)
            if not marker and re.match(r"^#{1,4}\s+\S+", s):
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
    将未加 @AI:* 注释的 JS/CJS/TS/TSX/JSX/ESM 文件自动拆分为：
    1. 顶部 Header 模块 (文件头注释 + 单行/多行 import / import type / require 块)
    2. 顶层函数、React 组件、类、interface / type / enum、CommonJS exports / module.exports 导出块与 CLI 入口段
    """
    js_top_decl_re = re.compile(
        r"^(?:"
        r"export\s+(?:default\s+|declare\s+)?(?:async\s+|abstract\s+|const\s+)?(?:function\b|class\b|interface\b|type\b|enum\b|namespace\b|const\b|let\b|var\b)|"
        r"(?:declare\s+)?(?:async\s+)?function\b|"
        r"(?:declare\s+)?(?:abstract\s+)?class\b|"
        r"(?:declare\s+)?interface\b|"
        r"(?:declare\s+)?type\s+[a-zA-Z_$]\w*(?:<[^>]*>)?\s*=|"
        r"(?:declare\s+)?(?:const\s+)?enum\b|"
        r"(?:declare\s+)?namespace\b|"
        r"(?:const|let|var)\s+[a-zA-Z_$]\w*\s*=\s*(?:async\s+)?function\b|"
        r"module\.exports\b|"
        r"exports\.[a-zA-Z_$]\w*\s*=|"
        r"Object\.defineProperty\s*\(\s*(?:module\.)?exports\b|"
        r"if\s*\(\s*require\.main\s*===\s*module\s*\)"
        r")"
    )

    def _find_multiline_require_end(lines_list: List[str], start_idx: int) -> Optional[int]:
        """探测多行解构 require（如 const {\n  a,\n  b\n} = require('./x');）的结束行索引。"""
        first = lines_list[start_idx].strip()
        if not re.match(r"^(?:const|let|var)\s*\{", first):
            return None
        if re.search(r"=\s*require(?:\.resolve)?\s*\(", first):
            return start_idx
        limit = min(len(lines_list), start_idx + 28)
        for probe in range(start_idx + 1, limit):
            ps = lines_list[probe].strip()
            if re.search(r"\}\s*=\s*require(?:\.resolve)?\s*\(", ps):
                return probe
            if ps.endswith(";") and "require" not in ps:
                return None
        return None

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
            in_multiline_import = False
            while i < n:
                s = lines[i].strip()
                if in_block_comment:
                    header_end = i
                    if "*/" in s:
                        in_block_comment = False
                    i += 1
                    continue
                if in_multiline_import:
                    header_end = i
                    if re.search(r"\bfrom\s+['\"][^'\"]+['\"]", s) or s.endswith(";"):
                        in_multiline_import = False
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if (
                    s.startswith("#!")
                    or s.startswith('"use strict"')
                    or s.startswith("'use strict'")
                    or s.startswith('"use client"')
                    or s.startswith("'use client'")
                    or s.startswith('"use server"')
                    or s.startswith("'use server'")
                    or s.startswith("/// <reference")
                ):
                    header_end = i
                    i += 1
                    continue
                if s.startswith("//") or s.startswith("/*"):
                    # 若注释紧贴在下方的函数/类/接口/export 之上，且已经有过 Header 内容，则留给下方声明做 JSDoc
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
                        if (
                            SIGNATURE_RE.match(lines[look])
                            or js_top_decl_re.match(lk_s)
                            or lk_s.startswith("@")
                        ):
                            break
                    header_end = i
                    if s.startswith("/*") and "*/" not in s:
                        in_block_comment = True
                    i += 1
                    continue
                if re.match(r"^(?:import\b|(?:const|let|var)\s+.+?=\s*require(?:\.resolve)?\(|require\s*\(\s*['\"])", s):
                    header_end = i
                    if s.startswith("import") and "{" in s and "}" not in s:
                        in_multiline_import = True
                    elif re.match(r"^import\s+(?:type\s+)?\{", s) and not re.search(r"\bfrom\s+['\"]", s):
                        in_multiline_import = True
                    i += 1
                    continue
                ml_req_end = _find_multiline_require_end(lines, i)
                if ml_req_end is not None:
                    header_end = ml_req_end
                    i = ml_req_end + 1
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

            # TypeScript 装饰器 (@Component / @Injectable) 紧随下方类声明
            if brace_depth == 0 and indent == 0 and s.startswith("@"):
                if curr_has_code and curr_start is not None:
                    prev_non_empty = ""
                    for p_idx in range(k - 1, i - 1, -1):
                        if lines[p_idx].strip():
                            prev_non_empty = lines[p_idx].strip()
                            break
                    if not prev_non_empty.startswith("@"):
                        split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                        if split_end >= curr_start:
                            chunks.append((curr_start, split_end))
                        curr_start = pending_comment_start if pending_comment_start is not None else k
                        curr_has_code = False
                elif curr_start is None:
                    curr_start = pending_comment_start if pending_comment_start is not None else k
                pending_comment_start = None
                continue

            is_top_decl = (
                brace_depth == 0
                and indent == 0
                and bool(SIGNATURE_RE.match(raw_l) or js_top_decl_re.match(s))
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

            skeleton, in_bc = _strip_strings_and_comments(raw_l, comment_line="//", block_start="/*", block_end="*/", in_block=in_bc)
            brace_depth += skeleton.count("{") - skeleton.count("}")
            if brace_depth < 0:
                brace_depth = 0

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _split_html_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将 HTML 文档 (.html / .htm) 按自然结构拆分为：
    1. 头部元数据块 (<!DOCTYPE> / <html> / <head>)
    2. 嵌入式样式块 (<style>...</style>)
    3. 语义主体区块 (<header> / <nav> / <main> / <section> / <article> / <aside> / <footer> 或顶级注释分段)
    4. 嵌入式脚本块 (<script>...</script>)
    保证不产生孤立的 </body></html> 碎片且 100% 保留所有非空源码行。
    """
    semantic_open_re = re.compile(
        r"^<(header|nav|main|section|article|aside|footer)\b",
        re.IGNORECASE,
    )
    closing_wrapper_re = re.compile(r"^(?:</(?:head|body|html)>|<body\b[^>]*>)\s*$", re.IGNORECASE)

    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[Tuple[int, int]] = []
        i = 0
        curr_start: Optional[int] = None

        def flush_before(end_idx: int):
            nonlocal curr_start
            if curr_start is not None and end_idx >= curr_start:
                if any(lines[m].strip() for m in range(curr_start, end_idx + 1)):
                    chunks.append((curr_start, end_idx))
            curr_start = None

        while i < n:
            s = lines[i].strip()
            low = s.lower()

            # 1. 识别独立的 <style>...</style> 块
            if re.match(r"^<style\b", low):
                flush_before(i - 1)
                block_start = i
                if "</style>" in low:
                    chunks.append((block_start, i))
                    i += 1
                    continue
                j = i + 1
                while j < n and "</style>" not in lines[j].lower():
                    j += 1
                block_end = min(j, n - 1)
                chunks.append((block_start, block_end))
                i = block_end + 1
                continue

            # 2. 识别独立的 <script>...</script> 块（跳过外部单行 <script src="..."></script> 留给 head/body）
            if re.match(r"^<script\b", low) and not re.search(r"\bsrc\s*=", low):
                flush_before(i - 1)
                block_start = i
                if "</script>" in low:
                    chunks.append((block_start, i))
                    i += 1
                    continue
                j = i + 1
                while j < n and "</script>" not in lines[j].lower():
                    j += 1
                block_end = min(j, n - 1)
                chunks.append((block_start, block_end))
                i = block_end + 1
                continue

            # 3. 遇到 </head> 时结束顶部 Header 段
            if "</head>" in low:
                if curr_start is None:
                    curr_start = i
                flush_before(i)
                i += 1
                continue

            # 4. 顶层/一级缩进的 HTML 语义标签 (<header>/<nav>/<main>/<section>/<article>/<aside>/<footer>)
            indent = len(lines[i]) - len(lines[i].lstrip())
            if indent <= 4 and semantic_open_re.match(s):
                if curr_start is not None and any(
                    lines[m].strip() and not closing_wrapper_re.match(lines[m].strip())
                    for m in range(curr_start, i)
                ):
                    flush_before(i - 1)
                if curr_start is None:
                    curr_start = i
                i += 1
                continue

            # 5. 顶层 HTML 章节横幅注释 <!-- === Section === --> 或独立注释块
            if indent <= 4 and s.startswith("<!--") and "-->" in s and len(s) >= 12:
                if curr_start is not None and (i - curr_start) >= 6:
                    flush_before(i - 1)
                if curr_start is None:
                    curr_start = i
                i += 1
                continue

            if s and curr_start is None:
                curr_start = i
            i += 1

        flush_before(n - 1)

        # 合并仅包含 </head> / </body> / </html> 的极短闭合碎片到相邻段落，避免界面出现无意义空壳卡片
        merged: List[Tuple[int, int]] = []
        for c_start, c_end in chunks:
            non_empty_c = [lines[m].strip() for m in range(c_start, c_end + 1) if lines[m].strip()]
            is_closing_only = bool(non_empty_c) and all(closing_wrapper_re.match(l) for l in non_empty_c)
            if is_closing_only and merged:
                prev_s, _ = merged[-1]
                merged[-1] = (prev_s, c_end)
            else:
                merged.append((c_start, c_end))

        emitted = _emit_trimmed_chunks(seg, lines, merged)
        result.extend(emitted if emitted else [seg])
    return result


def _summarize_html_segment(seg: ParsedSegment, filename: str) -> Dict[str, str]:
    """为拆分的 HTML 段落提炼卡片徽章、标题与副标题。"""
    raw = seg.raw_text
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    if not lines:
        return {"badge": "HTML", "title": filename.split("/")[-1], "subtitle": f"L{seg.start_line}-{seg.end_line}", "node_type": "heading"}

    first_low = lines[0].lower()
    if re.match(r"^<style\b", first_low):
        rule_cnt = raw.count("{")
        return {
            "badge": "STYLE",
            "title": "<style> 嵌入式样式表",
            "subtitle": f"🎨 CSS 规则块 ({rule_cnt} 组规则) · L{seg.start_line}-{seg.end_line}",
            "node_type": "code_symbol",
        }
    if re.match(r"^<script\b", first_low) and not re.search(r"\bsrc\s*=", first_low):
        fn_names = re.findall(r"\bfunction\s+([a-zA-Z_$]\w*)", raw)
        preview = ", ".join(f"{fn}()" for fn in fn_names[:4]) if fn_names else f"{len(lines)} 行交互脚本"
        return {
            "badge": "SCRIPT",
            "title": "<script> 嵌入式脚本",
            "subtitle": f"⚡ {preview} · L{seg.start_line}-{seg.end_line}",
            "node_type": "code_symbol",
        }
    if seg.start_line == 1 or re.match(r"^(?:<!doctype|<html|<head)\b", first_low):
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
        doc_title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else f"{filename.split('/')[-1]} · Document Head"
        return {
            "badge": "HEAD",
            "title": doc_title[:72],
            "subtitle": f"🌐 HTML 文档头部 · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
        }

    # 语义区域或注释标题
    comment_m = re.match(r"^<!--\s*[=-]*\s*(.*?)\s*[=-]*\s*-->$", lines[0])
    tag_m = None
    for l in lines[:4]:
        m = re.match(r"^<([a-zA-Z][a-zA-Z0-9-]*)\b([^>]*)>", l)
        if m and m.group(1).lower() not in ("body", "html"):
            tag_m = m
            break
    if tag_m:
        tag_name = tag_m.group(1).lower()
        attrs = tag_m.group(2)
        id_m = re.search(r'\bid\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        cls_m = re.search(r'\bclass\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        ident = f"#{id_m.group(1)}" if id_m else (f".{cls_m.group(1).split()[0]}" if cls_m else "")
        h_m = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", raw, re.IGNORECASE | re.DOTALL)
        h_text = re.sub(r"<[^>]+>", "", h_m.group(1)).strip() if h_m else ""
        title = comment_m.group(1) if (comment_m and comment_m.group(1)) else (h_text or f"<{tag_name}{ident}>")
        return {
            "badge": tag_name.upper() if tag_name in ("header", "nav", "main", "section", "article", "aside", "footer") else "HTML",
            "title": title[:72],
            "subtitle": f"<{tag_name}{ident}> · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
        }
    if comment_m and comment_m.group(1):
        return {
            "badge": "HTML",
            "title": comment_m.group(1)[:72],
            "subtitle": f"HTML 区块 · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
        }
    return {
        "badge": "HTML",
        "title": lines[0][:64],
        "subtitle": f"HTML 区块 · L{seg.start_line}-{seg.end_line}",
        "node_type": "heading",
    }


def _split_css_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将 CSS / SCSS / Less 样式表按逻辑结构拆分为独立可编辑卡片：
    1. 顶部 Header / Tokens 块 (文件注释 + @charset/@import + :root 自定义变量)
    2. 注释分组块 (/* ==== Section ==== */ 或顶层 /* 区块标题 */ 注释)
    3. 顶层 @media / @keyframes / @supports / @layer / @font-face 块
    4. 无注释长规则集在空行与合理粒度处自动切分，避免单卡过长或碎成单条规则
    """
    at_block_re = re.compile(r"^@(?:media|keyframes|-webkit-keyframes|supports|layer|font-face|container|page)\b", re.IGNORECASE)

    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[Tuple[int, int]] = []
        curr_start: Optional[int] = None
        curr_has_rule = False
        brace_depth = 0
        in_bc = False
        pending_comment_start: Optional[int] = None

        for k in range(n):
            raw_l = lines[k]
            s = raw_l.strip()

            if in_bc:
                if curr_start is None:
                    curr_start = k
                if "*/" in s:
                    in_bc = False
                continue

            if not s:
                # 若当前无注释分组已经超过 32 行，则在顶层空行自然断开
                if brace_depth == 0 and curr_has_rule and curr_start is not None and (k - curr_start) >= 32:
                    chunks.append((curr_start, k - 1))
                    curr_start = None
                    curr_has_rule = False
                    pending_comment_start = None
                continue

            if brace_depth == 0 and (s.startswith("/*") or s.startswith("//")):
                is_banner = bool(
                    re.search(r"[=-]{4,}", s)
                    or (k + 1 < n and re.search(r"[=-]{4,}", lines[k + 1]))
                )
                # 顶层独立注释在已有样式规则之后出现时，切分为新分组
                if curr_has_rule and curr_start is not None:
                    if is_banner or (k - curr_start) >= 6:
                        chunks.append((curr_start, k - 1))
                        curr_start = k
                        curr_has_rule = False
                        pending_comment_start = k
                    elif pending_comment_start is None:
                        pending_comment_start = k
                else:
                    if pending_comment_start is None:
                        pending_comment_start = k
                    if curr_start is None:
                        curr_start = k
                if s.startswith("/*") and "*/" not in s:
                    in_bc = True
                continue

            is_root_block = brace_depth == 0 and bool(re.match(r"^:root\b", s))
            is_at_block = brace_depth == 0 and bool(at_block_re.match(s))

            if (is_at_block or (is_root_block and curr_has_rule)) and curr_has_rule and curr_start is not None:
                split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                if split_end >= curr_start:
                    chunks.append((curr_start, split_end))
                curr_start = pending_comment_start if pending_comment_start is not None else k
                curr_has_rule = False

            if curr_start is None:
                curr_start = pending_comment_start if pending_comment_start is not None else k
            pending_comment_start = None
            curr_has_rule = True

            skeleton, in_bc = _strip_strings_and_comments(raw_l, comment_line="//", block_start="/*", block_end="*/", in_block=in_bc)
            prev_depth = brace_depth
            brace_depth += skeleton.count("{") - skeleton.count("}")
            if brace_depth < 0:
                brace_depth = 0

            # :root 变量块闭合后立即成段，让顶部 Tokens 独立展示
            if prev_depth > 0 and brace_depth == 0 and curr_start is not None:
                chunk_head = "\n".join(lines[curr_start : min(curr_start + 8, k + 1)])
                if re.search(r"(?:^|\n)\s*:root\b", chunk_head):
                    chunks.append((curr_start, k))
                    curr_start = None
                    curr_has_rule = False

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _summarize_css_segment(seg: ParsedSegment, filename: str) -> Dict[str, str]:
    """为拆分的 CSS/SCSS/Less 段落提炼徽章、标题与副标题。"""
    raw = seg.raw_text
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    if not lines:
        return {"badge": "CSS", "title": filename.split("/")[-1], "subtitle": f"L{seg.start_line}-{seg.end_line}", "node_type": "heading"}

    comments: List[str] = []
    first_selector = ""
    for l in lines:
        if l.startswith(("/*", "*", "*/", "//")):
            c = _clean_comment_prefix(l)
            c = re.sub(r"^[=-]{3,}|[=-]{3,}$", "", c).strip()
            if c and not re.match(r"^[-=*_~]{3,}$", c):
                comments.append(c)
        elif not first_selector:
            first_selector = l

    if re.search(r"(?:^|\n)\s*:root\b", raw):
        var_cnt = len(re.findall(r"--[a-zA-Z0-9_-]+\s*:", raw))
        title = comments[0] if comments else ":root 主题变量与设计令牌"
        return {
            "badge": "TOKENS",
            "title": title[:72],
            "subtitle": f"🎨 :root ({var_cnt} 个 CSS 变量) · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
        }

    at_m = re.match(r"^@(media|keyframes|-webkit-keyframes|supports|layer|font-face|container)\b(.*?)\{?$", first_selector, re.IGNORECASE)
    if at_m:
        kind = at_m.group(1).upper().replace("-WEBKIT-", "")
        detail = at_m.group(2).strip().rstrip("{").strip()
        title = comments[0] if comments else f"@{at_m.group(1)} {detail}".strip()
        return {
            "badge": kind,
            "title": title[:72],
            "subtitle": f"@{at_m.group(1)} {detail[:48]} · L{seg.start_line}-{seg.end_line}",
            "node_type": "code_symbol",
        }

    selectors = [
        re.sub(r"\s*\{.*$", "", l).strip()
        for l in lines
        if "{" in l and not l.startswith(("/*", "//", "@"))
    ]
    sel_preview = ", ".join(selectors[:3]) if selectors else first_selector.rstrip("{").strip()
    if comments:
        return {
            "badge": "SECTION",
            "title": comments[0][:72],
            "subtitle": f"{sel_preview[:56]} · L{seg.start_line}-{seg.end_line}",
            "node_type": "heading",
        }
    return {
        "badge": "CSS",
        "title": (sel_preview or first_selector)[:72],
        "subtitle": f"🎨 {len(selectors) or 1} 组样式规则 · L{seg.start_line}-{seg.end_line}",
        "node_type": "code_symbol",
    }


def _split_brace_language_segments(segments: List[ParsedSegment], lang_spec: Optional[LanguageSpec]) -> List[ParsedSegment]:
    """
    配置驱动的通用花括号语言分块引擎（服务于 Go / Rust / C / C++ / Java / C# / Swift / Kotlin）：
    1. 顶部 Header 模块：文件头注释 + package / import / use / using / #include（支持 Go 多行 import (...) 与 Rust 多行 use {...};）
    2. 顶层声明模块（brace_depth == 0）：函数、方法、类、结构体、接口、trait、impl、enum、namespace、宏，自动吸附上方注释与属性/注解/template
    3. 类作用域语言（Java / C# / Swift / Kotlin）在单容器类/命名空间内部自动按方法边界细分为可独立编辑与追踪调用边的模块卡片
    """
    if lang_spec is None:
        return segments

    header_res = [re.compile(p) for p in lang_spec.header_patterns]
    decl_res = [re.compile(p) for p in lang_spec.decl_patterns]
    dec_prefixes = lang_spec.decorator_prefixes
    is_c_family = lang_spec.id in ("c", "cpp")
    is_class_scoped = lang_spec.class_scoped

    def _is_header_line(s: str) -> bool:
        return any(r.match(s) for r in header_res)

    def _is_decl_line(raw_l: str, s: str) -> bool:
        if any(r.match(s) for r in decl_res):
            return True
        if is_c_family or is_class_scoped:
            return _match_c_like_func_name(raw_l) is not None
        return False

    def _is_decorator_line(s: str) -> bool:
        if not dec_prefixes:
            return False
        for pref in dec_prefixes:
            if pref == "template":
                if re.match(r"^template\s*<", s):
                    return True
            elif pref == "[":
                if s.startswith("[") and s.endswith("]"):
                    return True
            elif s.startswith(pref):
                return True
        return False

    def _is_container_open(s: str) -> bool:
        return bool(
            re.search(
                r"\b(?:namespace|class|interface|struct|record|protocol|extension|actor|object)\b",
                s,
            )
            and not s.rstrip().endswith(";")
        )

    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[Tuple[int, int]] = []
        i = 0

        # 1. 顶部 Header 模块提取 (package / import / use / using / #include)
        if seg.start_line == 1:
            header_end = -1
            in_bc = False
            header_paren = 0
            header_brace = 0
            while i < n:
                s = lines[i].strip()
                if in_bc:
                    header_end = i
                    if "*/" in s:
                        in_bc = False
                    i += 1
                    continue
                if header_paren > 0 or header_brace > 0:
                    header_end = i
                    skel, in_bc = _strip_strings_and_comments(lines[i], "//", "/*", "*/", in_bc)
                    header_paren = max(0, header_paren + skel.count("(") - skel.count(")"))
                    header_brace = max(0, header_brace + skel.count("{") - skel.count("}"))
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if s.startswith(("//", "/*")):
                    look = i + 1
                    temp_bc = s.startswith("/*") and ("*/" not in s)
                    while look < n:
                        ls = lines[look].strip()
                        if temp_bc:
                            if "*/" in ls:
                                temp_bc = False
                            look += 1
                            continue
                        if ls.startswith(("//", "/*")):
                            if ls.startswith("/*") and "*/" not in ls:
                                temp_bc = True
                            look += 1
                            continue
                        break
                    if look < n and header_end >= 0:
                        lk_s = lines[look].strip()
                        if _is_decl_line(lines[look], lk_s) or _is_decorator_line(lk_s):
                            break
                    header_end = i
                    if s.startswith("/*") and "*/" not in s:
                        in_bc = True
                    i += 1
                    continue
                if _is_header_line(s):
                    header_end = i
                    skel, in_bc = _strip_strings_and_comments(lines[i], "//", "/*", "*/", in_bc)
                    header_paren = max(0, header_paren + skel.count("(") - skel.count(")"))
                    header_brace = max(0, header_brace + skel.count("{") - skel.count("}"))
                    i += 1
                    continue
                break

            if header_end >= 0:
                chunks.append((0, header_end))
                i = header_end + 1
            else:
                i = 0

        # 2. 扫描声明并切分顶层（以及类作用域语言中的成员方法）
        curr_start: Optional[int] = None
        curr_has_code = False
        pending_meta_start: Optional[int] = None
        brace_depth = 0
        in_bc = False
        container_depths: List[int] = []  # 追踪外层 namespace/class/struct 的闭合深度
        pending_container_open = False    # 兼容 C# / C++ Allman 换行花括号风格

        for k in range(i, n):
            raw_l = lines[k]
            s = raw_l.strip()

            if in_bc:
                if curr_start is None:
                    curr_start = k
                if "*/" in s:
                    in_bc = False
                continue

            if not s:
                continue

            member_split_depth = container_depths[-1] if (is_class_scoped and container_depths) else -1
            at_split_level = (brace_depth == 0) or (is_class_scoped and brace_depth == member_split_depth)

            # 注释与注解/属性吸附到紧随其后的声明
            if at_split_level and (s.startswith(("//", "/*")) or _is_decorator_line(s)):
                if pending_meta_start is None:
                    pending_meta_start = k
                if curr_start is None:
                    curr_start = k
                if s.startswith("/*") and "*/" not in s:
                    in_bc = True
                continue

            is_decl = False
            if brace_depth == 0:
                is_decl = _is_decl_line(raw_l, s)
            elif is_class_scoped and brace_depth == member_split_depth:
                # 类/结构体/命名空间内的方法、构造器或嵌套类型声明
                is_decl = _is_decl_line(raw_l, s)

            if is_decl and curr_has_code and curr_start is not None:
                split_end = (pending_meta_start - 1) if pending_meta_start is not None else (k - 1)
                if split_end >= curr_start:
                    chunks.append((curr_start, split_end))
                curr_start = pending_meta_start if pending_meta_start is not None else k

            if curr_start is None:
                curr_start = pending_meta_start if pending_meta_start is not None else k
            curr_has_code = True
            pending_meta_start = None

            skel, in_bc = _strip_strings_and_comments(raw_l, "//", "/*", "*/", in_bc)
            prev_depth = brace_depth
            opened = skel.count("{")
            closed = skel.count("}")
            brace_depth = max(0, brace_depth + opened - closed)

            if is_class_scoped:
                # 进入 namespace / class / struct / extension 容器时记录其成员层级深度（兼容同行 `{` 与 Allman 换行 `{`）
                if _is_container_open(s) and prev_depth <= 1:
                    if opened > closed:
                        container_depths.append(brace_depth)
                        pending_container_open = False
                    elif opened == 0:
                        pending_container_open = True
                elif pending_container_open and opened > closed and prev_depth <= 1:
                    container_depths.append(brace_depth)
                    pending_container_open = False
                elif opened > 0 or s.endswith(";"):
                    pending_container_open = False
                while container_depths and brace_depth < container_depths[-1]:
                    container_depths.pop()

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        # 合并仅包含闭合花括号 `}` / `};` 的尾段碎片到前一段
        merged: List[Tuple[int, int]] = []
        for c_start, c_end in chunks:
            non_empty_c = [lines[m].strip() for m in range(c_start, c_end + 1) if lines[m].strip()]
            is_brace_only = bool(non_empty_c) and all(re.match(r"^[}\]);]+$", l) for l in non_empty_c)
            if is_brace_only and merged:
                prev_s, _ = merged[-1]
                merged[-1] = (prev_s, c_end)
            else:
                merged.append((c_start, c_end))

        emitted = _emit_trimmed_chunks(seg, lines, merged)
        result.extend(emitted if emitted else [seg])
    return result


def _split_r_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将 R 语言脚本 (.R / .r) 拆分为：
    1. 顶部 Header 模块 (文件说明注释 + library / require / source / options)
    2. 函数定义模块 (`name <- function(...)` / `name = function(...)` / `R6Class` / `setClass`)
    3. RStudio 章节横幅段 (`# Section Name ----` / `# ==== Section ====`)
    """
    r_header_re = re.compile(r"^(?:suppressPackageStartupMessages\s*\(\s*)?(?:library|require|source|options)\s*\(")
    r_decl_re = re.compile(
        r"^(?:[a-zA-Z_.][a-zA-Z0-9_.]*\s*(?:<-|=)\s*(?:function\s*\(|R6::R6Class\s*\(|R6Class\s*\()|setClass\s*\()"
    )
    r_section_re = re.compile(r"^#\s*.+?(?:[-=#]{4,})\s*$")

    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[Tuple[int, int]] = []
        i = 0

        if seg.start_line == 1:
            header_end = -1
            paren_depth = 0
            while i < n:
                s = lines[i].strip()
                if paren_depth > 0:
                    header_end = i
                    skel, _ = _strip_strings_and_comments(lines[i], "#", None, None, False)
                    paren_depth = max(0, paren_depth + skel.count("(") - skel.count(")"))
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if s.startswith("#"):
                    if r_section_re.match(s) and header_end >= 0:
                        break
                    look = i + 1
                    while look < n and lines[look].strip().startswith("#"):
                        look += 1
                    if look < n and header_end >= 0 and r_decl_re.match(lines[look].strip()):
                        break
                    header_end = i
                    i += 1
                    continue
                if r_header_re.match(s):
                    header_end = i
                    skel, _ = _strip_strings_and_comments(lines[i], "#", None, None, False)
                    paren_depth = max(0, paren_depth + skel.count("(") - skel.count(")"))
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
        paren_depth = 0

        for k in range(i, n):
            raw_l = lines[k]
            s = raw_l.strip()
            if not s:
                continue

            if brace_depth == 0 and paren_depth == 0 and s.startswith("#"):
                # RStudio 章节标记 `# Load data ----` 直接作为新分析阶段切分点
                if r_section_re.match(s) and curr_has_code and curr_start is not None:
                    split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                    if split_end >= curr_start:
                        chunks.append((curr_start, split_end))
                    curr_start = k
                    curr_has_code = False
                    pending_comment_start = k
                    continue
                if pending_comment_start is None:
                    pending_comment_start = k
                if curr_start is None:
                    curr_start = k
                continue

            if brace_depth == 0 and paren_depth == 0 and r_decl_re.match(s):
                if curr_has_code and curr_start is not None:
                    split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                    if split_end >= curr_start:
                        chunks.append((curr_start, split_end))
                    curr_start = pending_comment_start if pending_comment_start is not None else k

            if curr_start is None:
                curr_start = pending_comment_start if pending_comment_start is not None else k
            curr_has_code = True
            pending_comment_start = None

            skel, _ = _strip_strings_and_comments(raw_l, "#", None, None, False)
            brace_depth = max(0, brace_depth + skel.count("{") - skel.count("}"))
            paren_depth = max(0, paren_depth + skel.count("(") - skel.count(")"))

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _split_sql_segments(segments: List[ParsedSegment]) -> List[ParsedSegment]:
    """
    将 SQL 脚本 (.sql) 按顶层语句与 DDL/DML 对象拆分为独立模块：
    支持多行 CTE (`WITH ... SELECT ...`)、PostgreSQL `$$...$$` 函数体、`BEGIN ... END` 存储过程块与注释吸附。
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

        chunks: List[Tuple[int, int]] = []
        curr_start: Optional[int] = None
        curr_has_sql = False
        in_bc = False
        dollar_tag: Optional[str] = None
        begin_depth = 0
        paren_depth = 0

        for k in range(n):
            raw_l = lines[k]
            s = raw_l.strip()

            if not s:
                continue

            if curr_start is None:
                curr_start = k

            if in_bc:
                if "*/" in s:
                    in_bc = False
                continue

            # 处理 PostgreSQL 美元引号体 ($$ ... $$ 或 $body$ ... $body$)
            if dollar_tag is not None:
                curr_has_sql = True
                if dollar_tag in raw_l:
                    dollar_tag = None
                    if ";" in raw_l.split(dollar_tag or "$$")[-1] and begin_depth == 0 and paren_depth == 0:
                        chunks.append((curr_start, k))
                        curr_start = None
                        curr_has_sql = False
                continue

            if s.startswith("--"):
                continue
            if s.startswith("/*"):
                if "*/" not in s:
                    in_bc = True
                continue

            curr_has_sql = True
            # 检测新开的 PostgreSQL 美元引号
            dq_matches = re.findall(r"\$[a-zA-Z_]*\$", s)
            if len(dq_matches) % 2 == 1:
                dollar_tag = dq_matches[-1]

            skel, in_bc = _strip_strings_and_comments(raw_l, "--", "/*", "*/", in_bc)
            paren_depth = max(0, paren_depth + skel.count("(") - skel.count(")"))
            up = skel.upper()
            begin_depth += len(re.findall(r"\bBEGIN\b", up))
            begin_depth = max(0, begin_depth - len(re.findall(r"\bEND\b", up)))

            if dollar_tag is None and begin_depth == 0 and paren_depth == 0 and ";" in skel:
                chunks.append((curr_start, k))
                curr_start = None
                curr_has_sql = False

        if curr_start is not None and curr_start < n:
            if not curr_has_sql and chunks:
                prev_s, _ = chunks[-1]
                chunks[-1] = (prev_s, n - 1)
            else:
                chunks.append((curr_start, n - 1))

        emitted = _emit_trimmed_chunks(seg, lines, chunks)
        result.extend(emitted if emitted else [seg])
    return result


def _summarize_sql_segment(seg: ParsedSegment, filename: str) -> Dict[str, str]:
    """提取 SQL 段落的 DDL/DML 徽章、对象名与说明。"""
    lines = [l.strip() for l in seg.raw_text.splitlines() if l.strip()]
    if not lines:
        return {"badge": "SQL", "title": filename.split("/")[-1], "subtitle": f"L{seg.start_line}-{seg.end_line}", "symbol": ""}

    comments: List[str] = []
    sql_lines: List[str] = []
    for l in lines:
        if l.startswith("--"):
            c = l.lstrip("-").strip()
            if c and not c.startswith("@AI:"):
                comments.append(c)
        elif l.startswith(("/*", "*", "*/")):
            c = _clean_comment_prefix(l)
            if c and not c.startswith("@AI:"):
                comments.append(c)
        else:
            sql_lines.append(l)

    joined = " ".join(sql_lines)
    create_m = re.match(
        r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+|MATERIALIZED\s+)?(TABLE|VIEW|FUNCTION|PROCEDURE|TRIGGER|INDEX|TYPE|SCHEMA)\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z0-9_.\"`]+)",
        joined,
        re.IGNORECASE,
    )
    if create_m:
        kind = create_m.group(1).upper()
        obj_name = create_m.group(2).strip('"`')
        short_sym = obj_name.split(".")[-1]
        return {
            "badge": kind,
            "title": f"CREATE {kind} {obj_name}",
            "subtitle": comments[0] if comments else f"SQL {kind} 定义 · L{seg.start_line}-{seg.end_line}",
            "symbol": short_sym,
        }

    cte_m = re.match(r"WITH\s+(?:RECURSIVE\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\b", joined, re.IGNORECASE)
    if cte_m:
        cte_name = cte_m.group(1)
        return {
            "badge": "CTE",
            "title": f"WITH {cte_name} AS (...)",
            "subtitle": comments[0] if comments else f"SQL 公共表表达式查询 · L{seg.start_line}-{seg.end_line}",
            "symbol": cte_name,
        }

    verb_m = re.match(r"^(SELECT|INSERT|UPDATE|DELETE|ALTER|DROP|MERGE|SET|USE|PRAGMA)\b", joined, re.IGNORECASE)
    verb = verb_m.group(1).upper() if verb_m else "SQL"
    first_sql = sql_lines[0][:68] if sql_lines else lines[0][:68]
    return {
        "badge": verb,
        "title": first_sql,
        "subtitle": comments[0] if comments else f"SQL {verb} 语句 · L{seg.start_line}-{seg.end_line}",
        "symbol": "",
    }


def _split_end_block_segments(segments: List[ParsedSegment], lang_spec: Optional[LanguageSpec]) -> List[ParsedSegment]:
    """
    通用 `end` 闭合块语言分块引擎（服务于 Julia / Lua / Ruby）：
    1. 顶部 Header 模块 (using / import / include / require)
    2. 顶层（及 Ruby class/module 内部）函数、类、结构体、模块、宏切块，追踪 `end` 嵌套深度
    """
    if lang_spec is None:
        return segments

    header_res = [re.compile(p) for p in lang_spec.header_patterns]
    decl_res = [re.compile(p) for p in lang_spec.decl_patterns]
    c_line = lang_spec.comment_line or "#"
    b_start, b_end = lang_spec.comment_block if lang_spec.comment_block else (None, None)
    lang_id = lang_spec.id
    is_class_scoped = lang_spec.class_scoped

    def _count_end_delta(code_skel: str) -> Tuple[int, int]:
        s = code_skel.strip()
        if not s:
            return 0, 0
        opens = 0
        closes = len(re.findall(r"\bend\b", s))
        if lang_id == "julia":
            opens += len(re.findall(r"\b(?:function|macro|module|baremodule|struct|begin|let|for|while|if|try|quote|do)\b", s))
        elif lang_id == "lua":
            # `for ... do` / `while ... do` 只算 1 个 opener，不重复计 `do`
            opens += len(re.findall(r"\bfunction\b", s))
            if re.match(r"^(?:for|while)\b", s):
                opens += 1
            elif re.match(r"^if\b", s):
                opens += 1
            elif re.match(r"^do\b", s):
                opens += 1
            else:
                opens += len(re.findall(r"\bif\b|\bfor\b|\bwhile\b", s))
        elif lang_id == "ruby":
            # 行首关键字开块，忽略行尾修饰符 `return x if cond`
            if re.match(r"^(?:module|class|def|if|unless|case|while|until|for|begin)\b", s):
                opens += 1
            elif re.search(r"=\s*(?:if|unless|case|begin)\b", s):
                opens += 1
            if re.search(r"\bdo\b(?:\s*\|[^|]*\|)?\s*$", s):
                opens += 1
        return opens, closes

    result: List[ParsedSegment] = []
    for seg in segments:
        if seg.kind != "text" or seg.in_code_fence:
            result.append(seg)
            continue
        lines = seg.raw_text.splitlines()
        n = len(lines)
        if n == 0:
            continue

        chunks: List[Tuple[int, int]] = []
        i = 0

        if seg.start_line == 1:
            header_end = -1
            in_bc = False
            while i < n:
                s = lines[i].strip()
                if in_bc:
                    header_end = i
                    if b_end and b_end in s:
                        in_bc = False
                    i += 1
                    continue
                if not s:
                    i += 1
                    continue
                if s.startswith(c_line) or (b_start and s.startswith(b_start)):
                    look = i + 1
                    while look < n and lines[look].strip().startswith(c_line):
                        look += 1
                    if look < n and header_end >= 0 and any(r.match(lines[look].strip()) for r in decl_res):
                        break
                    header_end = i
                    if b_start and s.startswith(b_start) and (not b_end or b_end not in s[len(b_start):]):
                        in_bc = True
                    i += 1
                    continue
                if any(r.match(s) for r in header_res):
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
        block_depth = 0
        in_bc = False
        in_doc = False
        container_depths: List[int] = []

        for k in range(i, n):
            raw_l = lines[k]
            s = raw_l.strip()

            if in_bc:
                if curr_start is None:
                    curr_start = k
                if b_end and b_end in s:
                    in_bc = False
                continue

            if in_doc:
                if curr_start is None:
                    curr_start = k
                if '"""' in s:
                    in_doc = False
                continue

            if not s:
                continue

            member_depth = container_depths[-1] if (is_class_scoped and container_depths) else -1
            at_split_level = (block_depth == 0) or (is_class_scoped and block_depth == member_depth)

            # Julia """docstring""" 直接紧贴在声明上方
            if at_split_level and lang_id == "julia" and s.startswith('"""'):
                if pending_comment_start is None:
                    pending_comment_start = k
                if curr_start is None:
                    curr_start = k
                if s.count('"""') == 1:
                    in_doc = True
                continue

            if at_split_level and (s.startswith(c_line) or (b_start and s.startswith(b_start))):
                if pending_comment_start is None:
                    pending_comment_start = k
                if curr_start is None:
                    curr_start = k
                if b_start and s.startswith(b_start) and (not b_end or b_end not in s[len(b_start):]):
                    in_bc = True
                continue

            is_decl = at_split_level and any(r.match(s) for r in decl_res)
            if is_decl and curr_has_code and curr_start is not None:
                split_end = (pending_comment_start - 1) if pending_comment_start is not None else (k - 1)
                if split_end >= curr_start:
                    chunks.append((curr_start, split_end))
                curr_start = pending_comment_start if pending_comment_start is not None else k

            if curr_start is None:
                curr_start = pending_comment_start if pending_comment_start is not None else k
            curr_has_code = True
            pending_comment_start = None

            skel, in_bc = _strip_strings_and_comments(raw_l, c_line, b_start, b_end, in_bc)
            prev_depth = block_depth
            opens, closes = _count_end_delta(skel)
            block_depth = max(0, block_depth + opens - closes)

            if is_class_scoped:
                if opens > closes and re.match(r"^(?:module|class)\b", s) and prev_depth <= 1:
                    container_depths.append(block_depth)
                while container_depths and block_depth < container_depths[-1]:
                    container_depths.pop()

        if curr_start is not None and curr_start < n:
            chunks.append((curr_start, n - 1))

        # 合并仅包含孤立 `end` 的闭合行到前一段
        merged: List[Tuple[int, int]] = []
        for c_start, c_end in chunks:
            non_empty_c = [lines[m].strip() for m in range(c_start, c_end + 1) if lines[m].strip()]
            is_end_only = bool(non_empty_c) and all(l == "end" for l in non_empty_c)
            if is_end_only and merged:
                prev_s, _ = merged[-1]
                merged[-1] = (prev_s, c_end)
            else:
                merged.append((c_start, c_end))

        emitted = _emit_trimmed_chunks(seg, lines, merged)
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


def _extract_cjs_exports(raw_text: str) -> List[str]:
    """从 CommonJS 片段中提取对外导出的符号名列表（支持 module.exports = {...} / exports.foo = ... / module.exports = fn）。"""
    names: List[str] = []
    seen: set = set()

    def _add(name: str) -> None:
        cleaned = (name or "").strip()
        if cleaned and cleaned not in seen and cleaned not in ("default", "function", "class", "async"):
            seen.add(cleaned)
            names.append(cleaned)

    # 1. module.exports.foo = ... / exports.foo = ...
    for m in re.finditer(r"(?m)^\s*(?:module\.)?exports\.([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=", raw_text):
        _add(m.group(1))

    # 2. module.exports = { ... } 顶层键值提取（仅追踪对象第一层深度）
    obj_m = re.search(r"(?m)^\s*module\.exports\s*=\s*\{", raw_text)
    if obj_m:
        body = raw_text[obj_m.end():]
        depth = 1
        top_chars: List[str] = []
        in_str: Optional[str] = None
        escaped = False
        idx = 0
        blen = len(body)
        while idx < blen and depth > 0:
            ch = body[idx]
            nxt = body[idx + 1] if idx + 1 < blen else ""
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == in_str:
                    in_str = None
                idx += 1
                continue
            if ch == "/" and nxt == "/":
                while idx < blen and body[idx] != "\n":
                    idx += 1
                continue
            if ch == "/" and nxt == "*":
                idx += 2
                while idx + 1 < blen and not (body[idx] == "*" and body[idx + 1] == "/"):
                    idx += 1
                idx += 2
                continue
            if ch in ("'", '"', "`"):
                in_str = ch
                idx += 1
                continue
            if ch == "{":
                depth += 1
                idx += 1
                continue
            if ch == "}":
                depth -= 1
                if depth == 0:
                    break
                idx += 1
                continue
            if depth == 1:
                top_chars.append(ch)
            idx += 1

        top_level = "".join(top_chars)
        for entry in top_level.split(","):
            item = entry.strip()
            if not item or item.startswith("..."):
                continue
            key_m = re.match(r"^(?:async\s+)?(?:get\s+|set\s+)?['\"]?([a-zA-Z_$][a-zA-Z0-9_$]*)['\"]?\s*(?::|\(|$)", item)
            if key_m:
                _add(key_m.group(1))

    # 3. module.exports = class Foo / function bar / singleIdentifier
    if not names:
        single_m = re.search(
            r"(?m)^\s*module\.exports\s*=\s*(?:async\s+)?(?:class|function)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)",
            raw_text,
        )
        if single_m:
            _add(single_m.group(1))
        else:
            id_m = re.search(r"(?m)^\s*module\.exports\s*=\s*([a-zA-Z_$][a-zA-Z0-9_$]*)\s*;?\s*$", raw_text)
            if id_m:
                _add(id_m.group(1))

    return names


def _enrich_text_segment_meta(seg: ParsedSegment, filename: str) -> None:
    """为普通模块段落 (kind == 'text') 提取标题签名、说明摘要与 SHA-256 指纹，供快速编辑弹窗与卡片使用"""
    seg.block_hash = compute_block_hash(seg.raw_text)
    non_empty = [l.strip() for l in seg.raw_text.splitlines() if l.strip()]
    if not non_empty:
        seg.signature = f"Module L{seg.start_line}-{seg.end_line}"
        seg.purpose_comment = ""
        return

    lang_spec = get_language_by_filename(filename)
    splitter = lang_spec.splitter if lang_spec else ""

    if splitter == "shell":
        info = _summarize_shell_segment(seg, filename)
        seg.signature = info["title"]
        seg.purpose_comment = info["subtitle"]
        return

    if splitter == "html":
        info = _summarize_html_segment(seg, filename)
        seg.signature = info["title"]
        seg.purpose_comment = info["subtitle"]
        return

    if splitter == "css":
        info = _summarize_css_segment(seg, filename)
        seg.signature = info["title"]
        seg.purpose_comment = info["subtitle"]
        return

    if splitter == "sql":
        info = _summarize_sql_segment(seg, filename)
        seg.signature = info["title"]
        seg.purpose_comment = info["subtitle"]
        return

    lower_fn = filename.lower()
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
        html_h = re.search(r"<h([1-6])\b[^>]*>(.*?)</h\1>", seg.raw_text, re.IGNORECASE | re.DOTALL)
        if html_h:
            clean_title = re.sub(r"<[^>]+>", "", html_h.group(2)).strip()
            if clean_title:
                seg.signature = clean_title
                plain_lines = [
                    re.sub(r"<[^>]+>", "", l).strip()
                    for l in non_empty
                    if not re.match(r"^<h[1-6]\b", l, re.IGNORECASE)
                ]
                plain_lines = [p for p in plain_lines if p]
                seg.purpose_comment = plain_lines[0][:72] if plain_lines else f"Markdown HTML 标题 (H{html_h.group(1)})"
                return

    # Python / JS / TS / 通用代码或文本模块：复用 extract_signature_and_purpose
    raw_lines = [l for l in seg.raw_text.splitlines() if not l.strip().startswith("#!")]
    extracted = extract_signature_and_purpose(raw_lines or seg.raw_text.splitlines())
    sig = extracted.get("signature") or non_empty[0][:64]
    purpose = extracted.get("purpose_comment") or ""

    if splitter == "js":
        first_code = next(
            (l for l in non_empty if not l.startswith(("//", "/*", "*", "#!"))),
            "",
        )
        if re.match(r"^if\s*\(\s*require\.main\s*===\s*module\s*\)", first_code):
            seg.signature = "CLI Entry · require.main === module"
            seg.purpose_comment = purpose or "CommonJS 直接执行入口 (require.main === module)"
            return
        if re.match(r"^module\.exports\s*=\s*\{", first_code):
            exported = _extract_cjs_exports(seg.raw_text)
            if exported:
                preview = ", ".join(exported[:5]) + ("…" if len(exported) > 5 else "")
                seg.signature = f"module.exports {{ {preview} }}"
                seg.purpose_comment = purpose or f"CommonJS 导出接口（共 {len(exported)} 项）"
                return

    if seg.start_line == 1 and lang_spec and lang_spec.category == "code" and not _extract_func_name(sig):
        base_name = filename.split("/")[-1]
        if sig.startswith(('"""', "'''")) and not purpose:
            purpose = sig.strip("\"' ")
        if splitter == "js" and not purpose:
            req_cnt = len(re.findall(r"\brequire(?:\.resolve)?\s*\(\s*['\"][^'\"]+['\"]\s*\)", seg.raw_text))
            if req_cnt > 0:
                purpose = f"CommonJS 模块头 · {req_cnt} 项 require 依赖"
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
    """从函数/类/接口/类型签名中提取主符号标识符（兼容多语言声明）。"""
    if not signature:
        return None
    # Go 带接收器的方法: func (s *Server) Handle(...)
    m_go_recv = re.search(r"\bfunc\s*\([^)]*\)\s*([a-zA-Z_]\w*)", signature)
    if m_go_recv:
        return m_go_recv.group(1)
    # Rust impl Trait for Type / impl Type
    m_impl = re.search(r"\bimpl(?:<[^>]*>)?\s+(?:[a-zA-Z0-9_:]+\s+for\s+)?([a-zA-Z_]\w*)", signature)
    if m_impl:
        return m_impl.group(1)
    # Rust macro_rules! name
    m_macro = re.search(r"\bmacro_rules!\s+([a-zA-Z_]\w*)", signature)
    if m_macro:
        return m_macro.group(1)
    # CommonJS 具名属性导出: exports.foo = ... / module.exports.foo = ...
    m_cjs_exp = re.match(r"^\s*(?:module\.)?exports\.([a-zA-Z_$]\w*)\s*=", signature)
    if m_cjs_exp:
        return m_cjs_exp.group(1)
    # 箭头函数与函数表达式优先匹配（避免参数中含类型关键字干扰）
    m_arrow = re.search(
        r"\b(?:const|let|var)\s+([a-zA-Z_$]\w*)(?:\s*:\s*[^=]+)?\s*=\s*(?:async\s*)?(?:<[^>]*>\s*)?(?:\([^)]*\)|[a-zA-Z_$]\w*)(?:\s*:\s*[^=]+)?\s*=>",
        signature,
    )
    if m_arrow:
        return m_arrow.group(1)
    m_js_fn_expr = re.search(
        r"\b(?:const|let|var)\s+([a-zA-Z_$]\w*)(?:\s*:\s*[^=]+)?\s*=\s*(?:async\s+)?function\b",
        signature,
    )
    if m_js_fn_expr:
        return m_js_fn_expr.group(1)
    # R 函数赋值: name <- function(...) 或 name = function(...)
    m_r = re.match(r"^\s*([a-zA-Z_.][a-zA-Z0-9_.]*)\s*(?:<-|=)\s*function\s*\(", signature)
    if m_r:
        return m_r.group(1)
    # Lua 表方法或匿名函数赋值: local function M.foo(...) / M.foo = function(...)
    m_lua = re.match(r"^\s*(?:local\s+)?function\s+([a-zA-Z_][a-zA-Z0-9_.:]*)\s*\(", signature)
    if m_lua:
        return m_lua.group(1).split(":")[-1].split(".")[-1]
    m_lua_eq = re.match(r"^\s*(?:local\s+)?([a-zA-Z_][a-zA-Z0-9_.]*)\s*=\s*function\s*\(", signature)
    if m_lua_eq:
        return m_lua_eq.group(1).split(".")[-1]
    # Ruby def self.foo / def foo? / def foo!
    m_rb = re.match(r"^\s*def\s+(?:self\.)?([a-zA-Z_]\w*[!?]?)", signature)
    if m_rb:
        return m_rb.group(1)
    # Julia 短函数定义: foo(x, y) = ...
    m_jl_short = re.match(r"^\s*([a-zA-Z_]\w*[!?]?)(?:\{[^}]*\})?\s*\([^)]*\)\s*=(?!=)", signature)
    if m_jl_short:
        return m_jl_short.group(1)
    # SQL CREATE TABLE/VIEW/FUNCTION/CTE
    m_sql = re.match(
        r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+|MATERIALIZED\s+)?(?:TABLE|VIEW|FUNCTION|PROCEDURE|TRIGGER|INDEX|TYPE|SCHEMA)\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z0-9_.\"`]+)",
        signature,
        re.IGNORECASE,
    )
    if m_sql:
        return m_sql.group(1).strip('"`').split(".")[-1]
    # 仅在参数列表 `(` 之前的声明头中匹配关键字，避免把 `dot_prod(struct Vec2 a)` 误提取为 `Vec2`
    head_before_paren = signature.split("(", 1)[0]
    m = re.search(
        r"\b(?:async\s+)?(?:def|function\s*\*?|func|fn|fun|class|interface|type|enum|struct|trait|protocol|extension|actor|object|record|namespace|module|baremodule|macro)\s+([a-zA-Z_$][a-zA-Z0-9_$-]*[!?]?)",
        head_before_paren,
    )
    if m:
        return m.group(1)
    # C / C++ / Java / C# 函数或方法签名
    c_like = _match_c_like_func_name(signature)
    if c_like:
        return c_like.split("::")[-1].lstrip("~")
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
    lang_spec = get_language_by_filename(filename)
    splitter = lang_spec.splitter if lang_spec else ""
    is_md = splitter == "markdown"
    is_py = splitter == "python"
    is_js = splitter == "js"
    is_sh = splitter == "shell"
    is_html = splitter == "html"
    is_css = splitter == "css"
    is_txt = splitter == "txt"
    is_code_mod = bool(lang_spec and lang_spec.category == "code" and splitter != "shell")
    code_lang_tag = lang_spec.tag if lang_spec else "CODE"
    is_jsx_like = bool(lang_spec and lang_spec.id in ("tsx", "jsx"))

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

            # 0a. HTML / CSS 文件：为每个自动拆分的逻辑区块生成结构节点与资源依赖边
            if is_html and seg_lines:
                html_info = _summarize_html_segment(seg, filename)
                node_id = f"mod_node_{seg.id}"
                nodes.append({
                    "id": node_id,
                    "seg_id": seg.id,
                    "node_type": html_info["node_type"],
                    "level": 1 if html_info["badge"] == "HEAD" else 2,
                    "tag": "HTML",
                    "title": html_info["title"],
                    "subtitle": html_info["subtitle"],
                    "start_line": seg.start_line,
                    "end_line": seg.end_line,
                })
                seen_html_refs: set = set()
                for ref_m in re.finditer(r'\b(?:src|href)\s*=\s*["\']([^"\']+\.(?:css|js|mjs|ts|html|htm|json))["\']', seg.raw_text, re.IGNORECASE):
                    ref_p = ref_m.group(1).strip()
                    if not re.match(r"^https?://", ref_p, re.IGNORECASE) and ref_p not in seen_html_refs:
                        seen_html_refs.add(ref_p)
                        edges.append({
                            "from": node_id,
                            "to": ref_p,
                            "kind": "call",
                            "label": ref_p,
                        })
                continue

            if is_css and seg_lines:
                css_info = _summarize_css_segment(seg, filename)
                node_id = f"mod_node_{seg.id}"
                nodes.append({
                    "id": node_id,
                    "seg_id": seg.id,
                    "node_type": css_info["node_type"],
                    "level": 1 if css_info["badge"] in ("TOKENS", "SECTION") else 2,
                    "tag": "CSS",
                    "title": css_info["title"],
                    "subtitle": css_info["subtitle"],
                    "start_line": seg.start_line,
                    "end_line": seg.end_line,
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

            marker = seg.fence_marker if seg.in_code_fence else ""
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
                    next_marker = _markdown_fence(stripped, marker)
                    if marker != next_marker:
                        marker = next_marker
                        continue

                    if not marker:
                        hm = re.match(r"^(#{1,3})\s+(.+)$", stripped)
                        html_hm = re.search(r"<h([1-3])\b[^>]*>(.*?)</h\1>", stripped, re.IGNORECASE) if not hm else None
                        if hm or html_hm:
                            h_level = len(hm.group(1)) if hm else int(html_hm.group(1))
                            h_title = hm.group(2).strip() if hm else re.sub(r"<[^>]+>", "", html_hm.group(2)).strip()
                            if h_title:
                                node_id = f"heading_{seg.id}_{offset}"
                                nodes.append({
                                    "id": node_id,
                                    "seg_id": seg.id,
                                    "node_type": "heading",
                                    "level": h_level,
                                    "tag": "SECTION",
                                    "title": h_title,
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
                # 3. 代码文件（Python / JS / TS / JSX / 及后续多语言）：为拆分出的每个函数/类/入口模块生成大纲节点
                elif is_code_mod and offset == 0:
                    lang_tag = code_lang_tag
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

    # 2. 生成跨块函数调用边 (Call Dependency Edges，支持有/无 @AI 标签的多语言模块互调)
    for seg in segments:
        if seg.kind == "ai_block":
            from_node_id = seg.id
        elif is_sh:
            from_node_id = f"sh_node_{seg.id}"
        elif is_code_mod:
            from_node_id = f"mod_node_{seg.id}"
        else:
            continue

        body_lines_no_comment = [
            l for l in (f"{seg.hidden_body or ''}\n{seg.raw_text or ''}").splitlines()
            if not l.strip().startswith(("#", "//", "--", "/*", "*"))
        ]
        body_to_scan = "\n".join(body_lines_no_comment)

        # CommonJS / JS 本地相对路径 require('./...') 依赖边（点击徽章可直接打开目标文件）
        if is_js:
            seen_cjs_reqs: set = set()
            for req_m in re.finditer(r"\brequire(?:\.resolve)?\s*\(\s*['\"](\.[^'\"]+)['\"]\s*\)", body_to_scan):
                req_target = req_m.group(1).strip()
                if req_target and req_target not in seen_cjs_reqs:
                    seen_cjs_reqs.add(req_target)
                    edges.append({
                        "from": from_node_id,
                        "to": req_target,
                        "kind": "call",
                        "label": f"require {req_target}",
                    })

            # CommonJS module.exports = { ... } 指向文件内部已定义函数的导出边
            if re.search(r"(?m)^\s*module\.exports\s*=", body_to_scan):
                exported_syms = _extract_cjs_exports(body_to_scan)
                for exp_sym in exported_syms:
                    target_nid = func_map.get(exp_sym)
                    if target_nid and target_nid != from_node_id:
                        edges.append({
                            "from": from_node_id,
                            "to": target_nid,
                            "kind": "call",
                            "label": f"导出 {exp_sym}",
                        })
                # 同时识别 `alias: internalFn` / `alias: exports.internalFn` 的值引用
                for val_m in re.finditer(r":\s*(?:(?:module\.)?exports\.)?([a-zA-Z_$]\w*)\b", body_to_scan):
                    val_sym = val_m.group(1)
                    target_nid = func_map.get(val_sym)
                    if target_nid and target_nid != from_node_id and val_sym not in exported_syms:
                        edges.append({
                            "from": from_node_id,
                            "to": target_nid,
                            "kind": "call",
                            "label": f"导出 {val_sym}",
                        })

        own_func = _extract_func_name(seg.signature or "")
        for fname, target_node_id in func_map.items():
            if fname != own_func and target_node_id != from_node_id:
                if is_sh:
                    matched = re.search(rf"(?<!function\s)\b{re.escape(fname)}\b(?!\s*\(\s*\))", body_to_scan)
                elif splitter == "sql":
                    matched = re.search(rf"(?:\b(?:FROM|JOIN|INTO|UPDATE)\s+(?:[a-zA-Z0-9_]+\.)?{re.escape(fname)}\b|\b{re.escape(fname)}\s*\()", body_to_scan, re.IGNORECASE)
                elif is_jsx_like and fname[0].isupper():
                    matched = re.search(rf"(?:\b{re.escape(fname)}\s*\(|(?<![a-zA-Z0-9_$.])<{re.escape(fname)}(?=[\s/>]))", body_to_scan)
                elif splitter == "end_block" and lang_spec and lang_spec.id == "ruby":
                    matched = re.search(rf"\b{re.escape(fname)}(?:\s*\(|\b)", body_to_scan)
                else:
                    matched = re.search(rf"\b{re.escape(fname)}\s*\(", body_to_scan)
                if matched:
                    label = f"引用 {fname}" if splitter == "sql" else f"调用 {fname}()"
                    edges.append({
                        "from": from_node_id,
                        "to": target_node_id,
                        "kind": "call",
                        "label": label,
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
    # Keep the original separators outside the edit, even in a mixed LF/CRLF file.
    lines = original_text.splitlines(keepends=True)
    start = max(0, start_line - 1)
    endings = [line[len(line.rstrip("\r\n")):] for line in lines[start:end_line]]
    replacement = new_raw_text.splitlines()
    if replacement:
        # New lines inherit a local separator. The final line keeps its boundary
        # with the next block (or the absence of a trailing newline at EOF).
        fallback = next((e for e in endings if e), "\r\n" if "\r\n" in original_text else "\n")
        for i in range(len(replacement) - 1):
            replacement[i] += (endings[i] if i < len(endings) else "") or fallback
        replacement[-1] += endings[-1] if endings else ""
    lines[start:end_line] = replacement
    return "".join(lines)
