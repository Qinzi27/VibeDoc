"""Three-way merge of a saved proposal onto a newer, read-only disk snapshot."""

import difflib
import json
from typing import Callable, Dict, List, Optional, Tuple

from core.content_adapters import parse_json_strict, serialize_json_preserving_format


def _edits(base: List[str], changed: List[str], side: str):
    # Trim identical ends before matching. Even a large file of repeated lines
    # can have a small, unambiguous edit in the middle.
    start, end, other_end = 0, len(base), len(changed)
    while start < min(end, other_end) and base[start] == changed[start]:
        start += 1
    while min(end, other_end) > start and base[end - 1] == changed[other_end - 1]:
        end -= 1
        other_end -= 1
    matcher = difflib.SequenceMatcher(None, base[start:end], changed[start:other_end])
    for op, a, b, c, d in matcher.get_opcodes():
        if op == "replace" and b - a == d - c:
            # Do not make a choice for one overlapping line discard an
            # independent neighbouring replacement in the same diff hunk.
            for offset in range(b - a):
                line = start + a + offset
                yield line, line + 1, side, [changed[start + c + offset]]
        elif op != "equal":
            yield start + a, start + b, side, changed[start + c:start + d]


def _merge_lines(base: str, disk: str, candidate: str, choose: Callable) -> str:
    original = base.splitlines(keepends=True)
    edits = sorted([
        *_edits(original, disk.splitlines(keepends=True), "disk"),
        *_edits(original, candidate.splitlines(keepends=True), "candidate"),
    ])
    output = []
    cursor = index = 0
    while index < len(edits):
        # Half-open ranges overlap strictly. Insertions at either boundary
        # are independent, except for two insertions at the exact same gap.
        first = index
        start, end = edits[first][:2]
        index += 1
        while index < len(edits):
            a, b = edits[index][:2]
            # Removing the EOF newline and appending at EOF would join two
            # distinct lines. Treat that pair as one explicit conflict.
            joins_lines = a == b == end == len(original) and any(
                side != edits[index][2] and part and not part[-1].endswith(("\r", "\n"))
                for _, _, side, part in edits[first:index]
            )
            if a >= end and not (a == b == start == end or joins_lines):
                break
            end = max(end, b)
            index += 1

        output.extend(original[cursor:start])
        versions = {}
        for a, b, side, replacement in edits[first:index]:
            if side not in versions:
                versions[side] = ([], start)
            lines, pos = versions[side]
            lines.extend(original[pos:a])
            lines.extend(replacement)
            versions[side] = (lines, b)
        variants = {side: "".join(lines + original[pos:end]) for side, (lines, pos) in versions.items()}
        if len(variants) == 1 or variants["disk"] == variants["candidate"]:
            output.append(next(iter(variants.values())))
        else:
            location = f"L{start + 1}" if end <= start + 1 else f"L{start + 1}–{end}"
            side = choose(location, "".join(original[start:end]), variants["disk"], variants["candidate"])
            output.append(variants[side])
        cursor = end
    output.extend(original[cursor:])
    return "".join(output)


def _merge_json(base: str, disk: str, candidate: str, choose: Callable) -> str:
    parsed = [parse_json_strict(text) for text in (base, disk, candidate)]
    if not all(item["ok"] for item in parsed):
        raise ValueError("合并前请先修复无效或重复的 JSON 字段 / Fix invalid JSON or duplicate keys before merging")
    missing = object()

    def show(value):
        # Distinguish a missing key, null, false and 0, even inside arrays.
        return None if value is missing else json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)

    def merge(old, current, proposed, path):
        if all(isinstance(v, dict) for v in (old, current, proposed)):
            result = {}
            for key in dict.fromkeys([*current, *proposed, *old]):
                value = merge(old.get(key, missing), current.get(key, missing), proposed.get(key, missing),
                              f"{path}[{json.dumps(key, ensure_ascii=False)}]")
                if value is not missing:
                    result[key] = value
            return result
        # Arrays and type changes are atomic, as in the JSON review view.
        before, left, right = map(show, (old, current, proposed))
        if left == right or right == before:
            return current
        if left == before:
            return proposed
        return current if choose(path, before, left, right) == "disk" else proposed

    merged = merge(*(item["data"] for item in parsed), "$")
    if show(merged) == show(parsed[1]["data"]):
        return disk
    return serialize_json_preserving_format(merged, disk)


def merge_revision(
    base: str, disk: str, candidate: str, *, json_config: bool, choices: List[str],
) -> Tuple[Optional[str], List[Dict[str, Optional[str]]]]:
    """Return no candidate until every overlap has an explicit side selection."""
    conflicts = []

    def choose(location, original, current, proposed):
        index = len(conflicts)
        conflicts.append({"location": location, "base": original, "disk": current, "candidate": proposed})
        return choices[index] if index < len(choices) else "disk"

    if base == candidate or candidate == disk:
        result = disk
    elif base == disk:
        result = candidate
    elif json_config:
        result = _merge_json(base, disk, candidate, choose)
    else:
        result = _merge_lines(base, disk, candidate, choose)
    return (result if len(choices) == len(conflicts) else None), conflicts
