"""Parse explicitly bounded Python protocol blocks without trusting display heuristics.
解析具有显式边界的 Python 协议块，不采用展示解析器的启发式边界。
"""

import ast
import io
import keyword
import re
import tokenize
from typing import Any, Dict, List, Optional, Tuple


# IDs and tags are deliberately ASCII and case-sensitive in this strict dialect.
# 此严格协议中的标识和标签有意限定为 ASCII，并区分大小写。
_START_MARKER = re.compile(
    r"#\s*@AI:(LOCK|EDIT|CONSTRAINT|CONTEXT|SKIP)\s+([A-Za-z_][A-Za-z0-9_-]*)\s*\Z"
)
_END_MARKER = re.compile(r"#\s*@AI:END\s*\Z")
_PROTOCOL_PREFIX = re.compile(r"#\s*@AI:")
_MODULE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z")
_IMPORT_RULE = re.compile(r"FORBID_IMPORT\s*:\s*(.*?)\s*\Z")


class ProtocolError(ValueError):
    """Expose a stable error code and an explanation for fail-closed callers.
    提供稳定错误码和说明，使调用方能在错误时拒绝放行。
    """

    def __init__(self, code: str, message: str) -> None:
        """Store the machine-readable code while retaining ValueError behavior.
        保存机器可读错误码，同时保留 ValueError 的行为。
        """
        self.code = code
        self.message = message
        super().__init__(message)


def _line_layout(source: str) -> Tuple[List[str], List[int]]:
    """Map Python newline sequences to original string offsets without rewriting them.
    将 Python 换行序列映射到原始字符串偏移，不改写原始换行。
    """
    starts = [0]
    for match in re.finditer(r"\r\n|\r|\n", source):
        starts.append(match.end())
    lines = [source[start:end] for start, end in zip(starts, starts[1:])]
    lines.append(source[starts[-1]:])
    return lines, starts


def _node_lines(node: ast.AST) -> Tuple[int, int]:
    """Include decorators when determining a top-level statement's complete extent.
    确定顶层语句的完整范围时，将装饰器一并包含。
    """
    first = node.lineno
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        first = min([first] + [item.lineno for item in node.decorator_list])
    return first, node.end_lineno


def _validate_function_block(
    block: Dict[str, Any], module: ast.Module, lines: List[str]
) -> None:
    """Require exactly one complete module-level function, including its decorators.
    要求块内恰好包含一个完整的模块级函数，并包含该函数的所有装饰器。
    """
    first_body_line = block["start_line"] + 1
    last_body_line = block["end_line"] - 1
    overlapping = []
    for node in module.body:
        first, last = _node_lines(node)
        if first <= last_body_line and last >= first_body_line:
            overlapping.append((node, first, last))

    if len(overlapping) != 1:
        raise ProtocolError(
            "invalid_function_block",
            "Block {!r} must contain exactly one complete top-level function.".format(block["id"]),
        )
    node, first, last = overlapping[0]
    if (
        not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        or first < first_body_line
        or last > last_body_line
    ):
        raise ProtocolError(
            "invalid_function_block",
            "Block {!r} must contain the whole function and all its decorators.".format(block["id"]),
        )

    # The AST establishes ownership; line text is only a display signature.
    # AST 用于确定代码归属；该行原文仅作为展示签名。
    block["symbol"] = node.name
    block["signature"] = lines[node.lineno - 1].rstrip("\r\n")


def _metadata_comments(block: Dict[str, Any]) -> List[str]:
    """Accept only comment or empty lines in metadata blocks and return their text.
    元数据块仅允许注释行或空行，并返回其中的注释正文。
    """
    lines, _ = _line_layout(block["body"])
    comments = []
    for offset, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            raise ProtocolError(
                "executable_metadata",
                "Block {!r} contains non-comment content on line {}.".format(
                    block["id"], block["start_line"] + offset
                ),
            )
        content = stripped[1:].strip()
        if content:
            comments.append(content)
    return comments


def _read_constraints(
    block: Dict[str, Any], comments: List[str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """Recognize explicit import rules and preserve all other nonempty rule text.
    识别显式导入规则，并保留所有其他非空规则文字。
    """
    constraints = []
    unsupported = []
    for content in comments:
        match = _IMPORT_RULE.fullmatch(content)
        if not match:
            if re.match(r"FORBID_IMPORT\b", content):
                raise ProtocolError(
                    "invalid_constraint",
                    "Block {!r} has a malformed FORBID_IMPORT rule.".format(block["id"]),
                )
            unsupported.append({"block_id": block["id"], "text": content})
            continue

        modules = [item.strip() for item in match.group(1).split(",")]
        if any(
            not _MODULE_NAME.fullmatch(name)
            or any(keyword.iskeyword(part) for part in name.split("."))
            for name in modules
        ):
            raise ProtocolError(
                "invalid_constraint",
                "Block {!r} requires a nonempty comma-separated list of Python module names.".format(
                    block["id"]
                ),
            )
        constraints.append(
            {
                "block_id": block["id"],
                "kind": "forbid_import",
                "modules": list(dict.fromkeys(modules)),
            }
        )
    return constraints, unsupported


def parse_source(source: str) -> Dict[str, Any]:
    """Parse strict Python blocks, exact text spans, and supported or unresolved rules.
    解析严格 Python 协议块、精确文本范围，以及受支持或尚未解析的规则。
    """
    if not isinstance(source, str):
        raise ProtocolError("invalid_source", "Source must be a Python source string.")
    lines, starts = _line_layout(source)
    try:
        # Universal-newline tokenization preserves line numbers; offsets use the original text.
        # 通用换行读取保留行号；字符串偏移始终基于原始文本。
        tokens = list(tokenize.generate_tokens(io.StringIO(source, newline=None).readline))
        module = ast.parse(source)
        # Compilation also checks contextual syntax such as break/await/nonlocal; no code is executed.
        # 编译还会检查 break/await/nonlocal 等上下文语法；不会执行任何代码。
        compile(source, "<vibedoc-preflight>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, tokenize.TokenError) as error:
        raise ProtocolError("invalid_source", "Invalid Python source: {}".format(error)) from error

    blocks = []
    seen_ids = set()
    active: Optional[Dict[str, Any]] = None
    for token in tokens:
        # String contents never become COMMENT tokens and therefore cannot declare policy.
        # 字符串内容不会成为 COMMENT token，因此无法声明协议权限。
        if token.type != tokenize.COMMENT or not _PROTOCOL_PREFIX.match(token.string):
            continue
        line_number, column = token.start
        if lines[line_number - 1][:column].strip():
            raise ProtocolError(
                "invalid_marker", "Protocol markers must occupy their own line (line {}).".format(line_number)
            )
        start_match = _START_MARKER.fullmatch(token.string)
        is_end = _END_MARKER.fullmatch(token.string) is not None
        if not start_match and not is_end:
            raise ProtocolError(
                "invalid_marker", "Malformed or unsupported protocol marker on line {}.".format(line_number)
            )

        if is_end:
            if active is None:
                raise ProtocolError("unexpected_end", "Unmatched @AI:END on line {}.".format(line_number))
            active["end_line"] = line_number
            active["body_end"] = starts[line_number - 1]
            active["body"] = source[active["body_start"]:active["body_end"]]
            end_offset = starts[line_number] if line_number < len(starts) else len(source)
            active["raw_text"] = source[starts[active["start_line"] - 1]:end_offset]
            blocks.append(active)
            active = None
            continue

        if active is not None:
            raise ProtocolError(
                "nested_block", "Nested protocol marker on line {}; close block {!r} first.".format(
                    line_number, active["id"]
                )
            )
        tag, block_id = start_match.groups()
        if block_id in seen_ids:
            raise ProtocolError("duplicate_block_id", "Duplicate protocol block ID {!r}.".format(block_id))
        seen_ids.add(block_id)
        active = {
            "id": block_id,
            "tag": tag,
            "start_line": line_number,
            "body_start": starts[line_number] if line_number < len(starts) else len(source),
            "signature": "",
            "symbol": "",
        }

    if active is not None:
        raise ProtocolError("unclosed_block", "Block {!r} requires an explicit @AI:END.".format(active["id"]))

    constraints = []
    unsupported = []
    for block in blocks:
        if block["tag"] in ("EDIT", "LOCK"):
            _validate_function_block(block, module, lines)
        else:
            comments = _metadata_comments(block)
            if block["tag"] == "CONSTRAINT":
                rules, unknown = _read_constraints(block, comments)
                constraints.extend(rules)
                unsupported.extend(unknown)

    return {"blocks": blocks, "constraints": constraints, "unsupported_constraints": unsupported}
