"""CANON-08: topdown-ignore suppression, missing-reason, and stale-waiver detection."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from topdown.core.ir.headers import directive_matches, entry_anchor_headers
from topdown.core.models import FunctionEntry, IgnoreDirective, ParsedBlock, Violation


class SpanHeader(NamedTuple):
    """Function span (outer decorator/attribute line to end) and its suppression header lines."""

    outer_start_line: int
    end_line: int
    header_lines: frozenset[int]


# [L0] Drop Waived Violations And Report Which Directive Lines Were Used
def filter_suppressed_with_hits(
    violations: Sequence[Violation], block: ParsedBlock
) -> tuple[list[Violation], frozenset[int]]:
    functions = block.top_functions + block.member_functions
    spans = _span_headers(functions, block)
    decl_starts = {span.outer_start_line for span in spans} | {fn.start_line for fn in functions}
    kept: list[Violation] = []
    used: set[int] = set()
    for entry in violations:
        matched = _matched_directive_lines(entry, spans, decl_starts, block=block)
        if matched:
            used.update(matched)
        else:
            kept.append(entry)
    return kept, frozenset(used)


# [L3] Violations For Directives Missing A Non-Empty reason="..."
def missing_reason_violations(block: ParsedBlock) -> tuple[Violation, ...]:
    return tuple(
        Violation(
            block.file_path,
            line_no,
            "CANON-08",
            'topdown-ignore requires a non-empty reason="...".',
            category="missing-reason",
        )
        for line_no, directive in sorted(block.directives.items())
        if not directive.has_reason
    )


# [L3] Violations For Reasoned Waivers That Matched Nothing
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
            f"Unused topdown-ignore({', '.join(sorted(directive.rules))}) waiver "
            "-> remove stale override.",
            category="stale-waiver",
        )
        for line_no, directive in sorted(directives.items())
        if directive.has_reason
        and not directive.is_wildcard
        and bool(directive.rules)
        and directive.rules <= evaluated_rules
        and line_no not in used_lines
    )


# [L3] Per-Function Spans With Their Header Lines (Decorators, Attributes, Comments)
def _span_headers(functions: Sequence[FunctionEntry], block: ParsedBlock) -> list[SpanHeader]:
    headers = entry_anchor_headers(
        functions,
        (),
        raw_lines=block.raw_lines,
        comment_lines=block.comment_lines,
        lang_name=block.spec.name,
    )
    return [
        SpanHeader(
            entry.outer_start_line or entry.start_line,
            entry.end_line,
            lines | {anchor.start_line for anchor in anchors},
        )
        for entry, (lines, anchors) in zip(functions, headers, strict=True)
    ]


# [L3] Directive Lines Whose Rule Selector Matches This Violation
def _matched_directive_lines(
    entry: Violation, spans: Sequence[SpanHeader], decl_starts: set[int], *, block: ParsedBlock
) -> list[int]:
    span_lines = {
        line_num
        for span in spans
        if span.outer_start_line <= entry.line <= span.end_line
        and not (
            span.outer_start_line < span.end_line
            and entry.line == span.end_line
            and entry.line in decl_starts
        )
        for line_num in span.header_lines
    }
    prev_is_comment = (entry.line - 1) in block.comment_lines and entry.line not in decl_starts
    candidates = {entry.line} | ({entry.line - 1} if prev_is_comment else set()) | span_lines
    return [
        line
        for line in candidates
        if (directive := block.directives.get(line)) is not None
        and directive_matches(entry.rule, entry.category, directive)
    ]
