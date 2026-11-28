"""Rule registry: pluggable block/file checkers plus the unified CANON-08 suppression pipeline."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from topdown.core.config import TopdownConfig, is_rule_enabled
from topdown.core.models import ParsedBlock, ParsedFile, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.suppress import (
    filter_suppressed_with_hits,
    missing_reason_violations,
    stale_waiver_violations,
)

BlockChecker = Callable[[ParsedBlock, TopdownConfig], RuleOutcome]
FileChecker = Callable[[ParsedFile, TopdownConfig], RuleOutcome]


@dataclass(frozen=True)
class BlockRule:
    """A rule evaluated once per ParsedBlock (one per file, or one per Svelte <script>)."""

    spec: RuleSpec
    check: BlockChecker


@dataclass(frozen=True)
class FileRule:
    """A rule evaluated once per ParsedFile (cross-block or path-level, e.g. CANON-02)."""

    spec: RuleSpec
    check: FileChecker


# Pattern: each lane's rule module exports its checker functions (and optionally its own
# BlockRule/FileRule tuples) without touching this file. Only Task 2.1 edits the two tuples
# below, importing those exports, so parallel lanes never conflict here.
BLOCK_RULES: tuple[BlockRule, ...] = ()
FILE_RULES: tuple[FileRule, ...] = ()


# [L0] Run Every Enabled Rule Once, Then Apply CANON-08 Suppression
def evaluate_parsed_file(
    parsed: ParsedFile,
    config: TopdownConfig,
    *,
    block_rules: Sequence[BlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> tuple[Violation, ...]:
    active_block = _enabled(BLOCK_RULES if block_rules is None else block_rules, config)
    active_file = _enabled(FILE_RULES if file_rules is None else file_rules, config)
    evaluated = _evaluated_rule_keys([rule.spec for rule in (*active_block, *active_file)])
    kept: list[Violation] = []
    used: set[int] = set()
    for block in parsed.blocks:
        block_kept, block_used = _evaluate_block(block, active_block, config)
        kept.extend(block_kept)
        used |= block_used
    file_kept, file_used = _evaluate_file_rules(parsed, active_file, config)
    kept.extend(file_kept)
    used |= file_used
    kept.extend(_waiver_violations(parsed, config, frozenset(used), evaluated))
    return tuple(sorted(kept, key=lambda entry: (entry.line, entry.rule, entry.category or "")))


# [L3] Run Block Rules Against One Block And Filter Its Waivers
def _evaluate_block(
    block: ParsedBlock, rules: Sequence[BlockRule], config: TopdownConfig
) -> tuple[list[Violation], frozenset[int]]:
    raw: list[Violation] = []
    consumed: set[int] = set()
    if is_rule_enabled("CANON-01", None, config):
        raw.extend(block.multi_tag_violations)
    for rule in rules:
        outcome = rule.check(block, config)
        raw.extend(outcome.violations)
        consumed |= outcome.used_directive_lines
    kept, hit_lines = filter_suppressed_with_hits(raw, block)
    return kept, frozenset(consumed) | hit_lines


# [L3] Run File Rules Once; Filter Against Every Block's Waivers In Turn
def _evaluate_file_rules(
    parsed: ParsedFile, rules: Sequence[FileRule], config: TopdownConfig
) -> tuple[list[Violation], frozenset[int]]:
    raw: list[Violation] = []
    consumed: set[int] = set()
    for rule in rules:
        outcome = rule.check(parsed, config)
        raw.extend(outcome.violations)
        consumed |= outcome.used_directive_lines
    for block in parsed.blocks:
        raw, hit_lines = filter_suppressed_with_hits(raw, block)
        consumed |= hit_lines
    return raw, frozenset(consumed)


# [L3] Missing-Reason And Unified Stale-Waiver Violations For Every Block
def _waiver_violations(
    parsed: ParsedFile, config: TopdownConfig, used: frozenset[int], evaluated: frozenset[str]
) -> list[Violation]:
    found: list[Violation] = []
    check_reason = is_rule_enabled("CANON-08", "missing-reason", config)
    check_stale = is_rule_enabled("CANON-08", "stale-waiver", config)
    for block in parsed.blocks:
        if check_reason:
            found.extend(missing_reason_violations(block))
        if check_stale:
            found.extend(
                stale_waiver_violations(
                    block.directives, used, evaluated_rules=evaluated, file_path=block.file_path
                )
            )
    return found


# [L3] Rules Whose Parent/Category Toggle Is On
def _enabled[RuleT: (BlockRule, FileRule)](
    rules: Sequence[RuleT], config: TopdownConfig
) -> tuple[RuleT, ...]:
    return tuple(r for r in rules if is_rule_enabled(r.spec.rule, r.spec.category, config))


# [L3] Rule IDs And Scoped Keys That Waivers May Legitimately Name
def _evaluated_rule_keys(specs: Sequence[RuleSpec]) -> frozenset[str]:
    return frozenset({spec.rule for spec in specs} | {spec.key for spec in specs})
