"""Header walking: contiguous comment/attribute/decorator lines directly above a declaration."""

from __future__ import annotations

import re
from bisect import bisect_right, insort
from collections.abc import Sequence
from dataclasses import dataclass, field

from topdown.core.models import FunctionEntry, IgnoreDirective, OverloadSpan

PY_HEADER_COMMENT_PATTERN = re.compile(r"^#(?:!|\s*-\*-|\s*coding[:=])")
TS_HEADER_COMMENT_PATTERN = re.compile(
    r"^(?://|/\*+)\s*(?:@ts-|eslint-disable|copyright\b|license\b|spdx-license-identifier\b)",
    re.IGNORECASE,
)
CHAR_LITERAL_PATTERN = r"'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^'\\])'"
HEADER_NOISE_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|#.*'),
    "rust": re.compile(
        rf'(?<![A-Za-z0-9_])(?:[bc])?r(#*)"[\s\S]*?"\1|"(?:\\.|[^"\\])*"|{CHAR_LITERAL_PATTERN}|//.*'
    ),
}
DEFAULT_HEADER_NOISE_PATTERN = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|/\*[\s\S]*?\*/|//.*'
)
HEADER_PAIR_MAP = {"]": "[", ")": "(", "}": "{"}
AT_ATTRIBUTE_LANGS = frozenset({"python", "typescript", "tsx", "javascript", "swift"})
JS_FAMILY = frozenset({"typescript", "tsx", "javascript"})
# A band's max-category waiver also covers its target category (one band, two findings).
MAX_CATEGORY_OF_TARGET: dict[str, str] = {
    "CANON-01/fn-target": "CANON-01/fn-lines",
    "CANON-01/file-target": "CANON-01/file-lines",
    "CANON-01/type-target": "CANON-01/type-lines",
    "CANON-05/nesting-depth": "CANON-05/nesting-max",
}
AnchorHeader = tuple[frozenset[int], tuple[OverloadSpan, ...]]


@dataclass(frozen=True)
class HeaderContext:
    raw_lines: tuple[str, ...]
    prev_end_line: int
    comment_lines: frozenset[int]
    lang_name: str


@dataclass
class HeaderScan:
    line_no: int
    collected: set[int] = field(default_factory=set)
    attr_stack: list[str] = field(default_factory=list)
    attr_lines: list[int] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    cur_code: str = ""


# [L0] Header Lines Above Each Function (Own Anchor Plus Absorbed Overload Stubs)
def entry_anchor_headers(
    entries: Sequence[FunctionEntry],
    extra_spans: Sequence[OverloadSpan],
    *,
    raw_lines: tuple[str, ...],
    comment_lines: frozenset[int],
    lang_name: str,
) -> list[AnchorHeader]:
    anchor_sets = [function_anchors(entry) for entry in entries]
    all_spans: list[OverloadSpan] = []
    for anchors in anchor_sets:
        all_spans.extend(anchors)
    all_spans.extend(extra_spans)
    ordered = sorted(
        all_spans,
        key=lambda span: (span.outer_start_line, span.start_line, span.end_line),
    )
    index_by_id = {id(span): idx for idx, span in enumerate(ordered)}
    previous_ends = _previous_ends(ordered)
    results: list[AnchorHeader] = []
    for anchors in anchor_sets:
        lines: set[int] = set()
        for anchor in anchors:
            prev_end = previous_ends[index_by_id[id(anchor)]]
            leading = collect_contiguous_header_lines(
                raw_lines,
                anchor.outer_start_line,
                prev_end_line=prev_end,
                comment_lines=comment_lines,
                lang_name=lang_name,
            )
            lines |= leading | set(range(anchor.outer_start_line, anchor.start_line))
        results.append((frozenset(lines), anchors))
    return results


# [L1] Collect Contiguous Header Lines Above An Anchor
def collect_contiguous_header_lines(
    raw_lines: tuple[str, ...],
    outer_start: int,
    *,
    prev_end_line: int,
    comment_lines: frozenset[int],
    lang_name: str,
) -> set[int]:
    ctx = HeaderContext(raw_lines, prev_end_line, comment_lines, lang_name)
    scan = HeaderScan(line_no=outer_start - 1)
    keep_going = True
    while keep_going:
        if scan.pending:
            keep_going = _step_delimiters(scan)
        elif scan.attr_lines and not scan.attr_stack:
            keep_going = _flush_attributes(scan, ctx)
        elif scan.line_no <= ctx.prev_end_line or scan.line_no < 1:
            keep_going = False
        else:
            keep_going = _scan_line(scan, ctx)
    return scan.collected


# [L2] Examine The Current Line Above The Declaration
def _scan_line(scan: HeaderScan, ctx: HeaderContext) -> bool:
    raw = ctx.raw_lines[scan.line_no - 1]
    in_attr = bool(scan.attr_stack)
    if not in_attr and _is_file_header(raw.strip(), scan.line_no, ctx.lang_name):
        return False
    if scan.line_no in ctx.comment_lines:
        _record_comment(scan, in_attr)
        return True
    noise = HEADER_NOISE_PATTERNS.get(ctx.lang_name, DEFAULT_HEADER_NOISE_PATTERN)
    scan.cur_code = noise.sub(" ", raw).strip()
    return _classify_code_line(scan, ctx, in_attr)


# [L3] Own Span Followed By Absorbed Overload Stub Spans
def function_anchors(entry: FunctionEntry) -> tuple[OverloadSpan, ...]:
    own = OverloadSpan(entry.outer_start_line or entry.start_line, entry.start_line, entry.end_line)
    return (own, *entry.overload_anchors)


# [L3] Match A Directive Against One Violation Identity
def directive_matches(rule: str, category: str | None, directive: IgnoreDirective) -> bool:
    if not directive.has_reason:
        return False
    if directive.is_wildcard or rule in directive.rules:
        return True
    if not category:
        return False
    key = f"{rule}/{category}"
    return key in directive.rules or MAX_CATEGORY_OF_TARGET.get(key, key) in directive.rules


# [L3] Consume Pending Bracket Characters Of A Multi-Line Attribute
def _step_delimiters(scan: HeaderScan) -> bool:
    if scan.pending[-1] in "])}":
        scan.attr_stack.append(scan.pending.pop())
        return True
    if not scan.attr_stack or HEADER_PAIR_MAP[scan.attr_stack[-1]] != scan.pending[-1]:
        return False
    scan.pending.pop()
    scan.attr_stack.pop()
    return True


# [L3] Commit Buffered Attribute Lines When They Open A Real Attribute
def _flush_attributes(scan: HeaderScan, ctx: HeaderContext) -> bool:
    code = scan.cur_code
    at_open = ctx.lang_name in AT_ATTRIBUTE_LANGS and code.startswith("@")
    rust_open = ctx.lang_name == "rust" and code.startswith("#[") and not code.startswith("#![")
    if not (rust_open or at_open):
        return False
    scan.collected.update(scan.attr_lines)
    scan.attr_lines.clear()
    return True


# [L3] Record A Comment Line Either As Header Or Attribute Interior
def _record_comment(scan: HeaderScan, in_attr: bool) -> None:
    if in_attr:
        scan.attr_lines.append(scan.line_no)
    else:
        scan.collected.add(scan.line_no)
    scan.line_no -= 1


# [L3] Classify A Code Line As Bare Decorator, Attribute Tail, Or Boundary
def _classify_code_line(scan: HeaderScan, ctx: HeaderContext, in_attr: bool) -> bool:
    code = scan.cur_code
    closes = code.endswith((")", "]"))
    supports_at = ctx.lang_name in AT_ATTRIBUTE_LANGS
    if not in_attr and supports_at and code.startswith("@") and not closes:
        scan.collected.add(scan.line_no)
        scan.line_no -= 1
        return True
    if not in_attr and not closes:
        return False
    scan.attr_lines.append(scan.line_no)
    scan.pending = [ch for ch in code if ch in "[](){}"]
    scan.line_no -= 1
    return True


# [L3] Detect Shebang, Encoding, License, And Lint-Pragma File Headers
def _is_file_header(trimmed: str, line_no: int, lang_name: str) -> bool:
    if lang_name == "python":
        return bool(PY_HEADER_COMMENT_PATTERN.match(trimmed))
    return (
        line_no == 1 and lang_name in JS_FAMILY and bool(TS_HEADER_COMMENT_PATTERN.search(trimmed))
    )


# [L3] Latest End Line, Per Anchor, Among Earlier Anchors That End On Or Before Its Outer Start
def _previous_ends(ordered: Sequence[OverloadSpan]) -> list[int]:
    # `ordered` is sorted by outer start, so "starts earlier" is exactly "sits earlier in the list".
    seen_ends: list[int] = []
    result: list[int] = []
    for span in ordered:
        within = bisect_right(seen_ends, span.outer_start_line)
        result.append(seen_ends[within - 1] if within else 0)
        insort(seen_ends, span.end_line)
    return result
