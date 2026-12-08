"""CANON-08: topdown-ignore suppression, missing-reason, and stale-waiver detection."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.ir.headers import (
    collect_contiguous_header_lines,
    directive_matches,
    entry_anchor_headers,
)
from topdown.core.models import (
    FunctionEntry,
    IgnoreDirective,
    OverloadSpan,
    ParsedBlock,
    Violation,
)
from topdown.core.rules.canon01_types import type_declaration_spans

MISSING_REASON_MESSAGE = (
    "topdown-ignore needs a reason of at least 3 words; this waiver suppresses nothing."
)


class SpanHeader(NamedTuple):
    """Declaration span (outer decorator/attribute line to end; a type's declaration line alone)
    and its suppression header lines."""

    outer_start_line: int
    end_line: int
    header_lines: frozenset[int]


# Drop Waived Violations And Report Which Directive Lines Were Used
def filter_suppressed_with_hits(
    violations: Sequence[Violation], block: ParsedBlock
) -> tuple[list[Violation], frozenset[int]]:
    functions = block.top_functions + block.member_functions
    spans = _span_headers(functions, type_declaration_spans(block), block)
    decl_starts = {span.outer_start_line for span in spans} | {fn.start_line for fn in functions}
    by_line = _spans_by_line(spans)
    kept: list[Violation] = []
    used: set[int] = set()
    for entry in violations:
        matched = _matched_directive_lines(entry, by_line, decl_starts, block=block)
        if matched:
            used.update(matched)
        else:
            kept.append(entry)
    return kept, frozenset(used)


# Violations For Directives Whose reason Is Under Three Words
def missing_reason_violations(block: ParsedBlock) -> tuple[Violation, ...]:
    return tuple(
        Violation(
            block.file_path,
            line_no,
            "CANON-08",
            MISSING_REASON_MESSAGE,
            category="missing-reason",
        )
        for line_no, directive in sorted(block.directives.items())
        if not directive.has_reason
    )


# Violations For Reasoned Waivers That Matched Nothing
def stale_waiver_violations(
    directives: dict[int, IgnoreDirective],
    used_lines: frozenset[int],
    *,
    evaluated_rules: frozenset[str],
    file_path: str,
) -> tuple[Violation, ...]:
    return tuple(
        Violation(
            file_path,
            line_no,
            "CANON-08",
            _stale_waiver_message(directive),
            category="stale-waiver",
        )
        for line_no, directive in sorted(directives.items())
        if directive.has_reason
        and not directive.is_wildcard
        and bool(directive.rules)
        and directive.rules <= evaluated_rules
        and line_no not in used_lines
    )


# Stale-Waiver Message, Noting Retired Tier-Tag Enforcement When Applicable
def _stale_waiver_message(directive: IgnoreDirective) -> str:
    rules = ", ".join(sorted(directive.rules))
    tail = (
        " (`require_tier_tags` and [L1]-[L3] were removed)"
        if "CANON-01/tier-tag" in directive.rules
        else ""
    )
    return f"Unused topdown-ignore({rules}) waiver{tail} -> remove stale override."


# Declaration Spans With Their Header Lines (Decorators, Attributes, Comments): Functions Span
# To Their End; A Type Matches Only On Its Declaration Line
def _span_headers(
    functions: Sequence[FunctionEntry],
    type_spans: Sequence[OverloadSpan],
    block: ParsedBlock,
) -> list[SpanHeader]:
    headers = entry_anchor_headers(
        functions,
        (),
        raw_lines=block.raw_lines,
        comment_lines=block.comment_lines,
        lang_name=block.spec.name,
    )
    spans: list[SpanHeader] = []
    for lines, anchors in headers:
        anchor_lines = {anchor.start_line for anchor in anchors}
        spans.append(
            SpanHeader(anchors[0].outer_start_line, anchors[0].end_line, lines | anchor_lines)
        )
    ends = [span.end_line for span in spans] + [span.end_line for span in type_spans]
    for span in type_spans:
        prev_end = max((end for end in ends if end < span.outer_start_line), default=0)
        lines = collect_contiguous_header_lines(
            block.raw_lines,
            span.outer_start_line,
            prev_end_line=prev_end,
            comment_lines=block.comment_lines,
            lang_name=block.spec.name,
        )
        header = lines | set(range(span.outer_start_line, span.start_line + 1))
        spans.append(SpanHeader(span.outer_start_line, span.outer_start_line, frozenset(header)))
    return spans


# Every Span, Listed Under Each Line It Covers (Span Order Kept)
def _spans_by_line(spans: Sequence[SpanHeader]) -> dict[int, list[SpanHeader]]:
    by_line: dict[int, list[SpanHeader]] = {}
    for span in spans:
        for line in range(span.outer_start_line, span.end_line + 1):
            by_line.setdefault(line, []).append(span)
    return by_line


# Directive Lines Whose Rule Selector Matches This Violation
def _matched_directive_lines(
    entry: Violation,
    by_line: dict[int, list[SpanHeader]],
    decl_starts: set[int],
    *,
    block: ParsedBlock,
) -> list[int]:
    span_lines: set[int] = set()
    for span in by_line.get(entry.line, ()):
        closes_declaration = (
            span.outer_start_line < span.end_line
            and entry.line == span.end_line
            and entry.line in decl_starts
        )
        if not closes_declaration:
            span_lines.update(span.header_lines)
    prev_is_comment = (entry.line - 1) in block.comment_lines and entry.line not in decl_starts
    candidates = {entry.line} | ({entry.line - 1} if prev_is_comment else set()) | span_lines
    return [
        line
        for line in candidates
        if (directive := block.directives.get(line)) is not None
        and directive_matches(entry.rule, entry.category, directive)
    ]
