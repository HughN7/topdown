"""Rule registry: pluggable block/file checkers plus the unified CANON-08 suppression pipeline."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from topdown.core.config import RuleConfig, TopdownConfig, is_rule_enabled
from topdown.core.ir.unit_symbols import attach_symbols
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import ParsedBlock, ParsedFile, RuleOutcome, Violation
from topdown.core.rule_levels import apply_levels, with_language_defaults
from topdown.core.rules import (
    canon01_layout,
    canon02_boundaries,
    canon02_iocall,
    canon03_arity,
    canon03_escape,
    canon03_state,
    canon03_types,
    canon05_complexity,
    canon05_comprehension,
    canon05_flow,
    canon05_guard,
    canon05_recursion,
    canon07_narration,
    llm01_fragments,
    llm02_errors,
    llm03_names,
    llm05_gaming,
    llm06_debt,
    llm06_params,
    llm07_tests,
    llm08_dedup,
    llm09_slop,
)
from topdown.core.rules.rule_types import BlockRule, FileRule, PlainBlockRule
from topdown.core.rules.suppress import (
    filter_suppressed_with_hits,
    missing_reason_violations,
    stale_waiver_violations,
)

BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    *canon01_layout.BLOCK_RULES,
    *canon03_arity.BLOCK_RULES,
    *canon03_escape.BLOCK_RULES,
    *canon03_state.BLOCK_RULES,
    *canon03_types.BLOCK_RULES,
    *canon05_flow.BLOCK_RULES,
    *canon05_guard.BLOCK_RULES,
    *canon05_complexity.BLOCK_RULES,
    *canon07_narration.BLOCK_RULES,
    *canon05_comprehension.BLOCK_RULES,
    *canon05_recursion.BLOCK_RULES,
    *llm01_fragments.BLOCK_RULES,
    *llm02_errors.BLOCK_RULES,
    *llm03_names.BLOCK_RULES,
    *llm05_gaming.BLOCK_RULES,
    *llm06_debt.BLOCK_RULES,
    *llm06_params.BLOCK_RULES,
    *llm07_tests.BLOCK_RULES,
    *llm08_dedup.BLOCK_RULES,
    *llm09_slop.BLOCK_RULES,
    *canon02_iocall.BLOCK_RULES,
)
FILE_RULES: tuple[FileRule, ...] = (*canon02_boundaries.FILE_RULES,)


# Run Every Enabled Rule Once, Then Apply CANON-08 Suppression
def evaluate_parsed_file(
    parsed: ParsedFile,
    config: TopdownConfig,
    *,
    block_rules: Sequence[BlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> tuple[Violation, ...]:
    config = _with_language_defaults(parsed, config)
    active_block = _enabled(BLOCK_RULES if block_rules is None else block_rules, config)
    active_file = _enabled(FILE_RULES if file_rules is None else file_rules, config)
    active_rules = [rule for rule in (*active_block, *active_file) if _rule_active(rule, config)]
    # Rule IDs and scoped keys that waivers may legitimately name
    evaluated = frozenset(
        {rule.spec.rule for rule in active_rules} | {rule.spec.key for rule in active_rules}
    )
    kept: list[Violation] = []
    used: set[int] = set()
    for block in parsed.blocks:
        block_kept, block_used = _evaluate_block(block, active_block, config)
        kept.extend(block_kept)
        used |= block_used
    file_kept, file_used = _evaluate_file_rules(parsed, active_file, config)
    kept.extend(file_kept)
    used |= file_used
    kept.extend(_waiver_violations(parsed, config, frozenset(used), evaluated=evaluated))
    leveled = attach_symbols(apply_levels(kept, config.rules.overrides), parsed, config)
    return tuple(sorted(leveled, key=lambda entry: (entry.line, entry.rule, entry.category or "")))


# The Config With The File's Language Defaults Under Its [rules] (Same Config When None)
def _with_language_defaults(parsed: ParsedFile, config: TopdownConfig) -> TopdownConfig:
    if not parsed.blocks:
        return config
    defaults = adapter_for(parsed.blocks[0].spec.name).default_rule_levels
    if not defaults:
        return config
    return replace(
        config, rules=RuleConfig(with_language_defaults(defaults, config.rules.overrides))
    )


# Run Block Rules Against One Block And Filter Its Waivers
def _evaluate_block(
    block: ParsedBlock, rules: Sequence[BlockRule | PlainBlockRule], config: TopdownConfig
) -> tuple[list[Violation], frozenset[int]]:
    raw: list[Violation] = []
    consumed: set[int] = set()
    if is_rule_enabled("CANON-01", "tier-tag", config):
        raw.extend(block.multi_tag_violations)
    for rule in rules:
        outcome = _check_block(rule, block, config)
        raw.extend(outcome.violations)
        consumed |= outcome.used_directive_lines
    kept, hit_lines = filter_suppressed_with_hits(raw, block)
    return kept, frozenset(consumed) | hit_lines


# Run One Block Checker: Plain Rules Take The Block Only, Configured Rules Also Take config
def _check_block(
    rule: BlockRule | PlainBlockRule, block: ParsedBlock, config: TopdownConfig
) -> RuleOutcome:
    if isinstance(rule, PlainBlockRule):
        return rule.check(block)
    return rule.check(block, config)


# Run File Rules Once; Filter Against Every Block's Waivers In Turn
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


# Missing-Reason And Unified Stale-Waiver Violations For Every Block
def _waiver_violations(
    parsed: ParsedFile, config: TopdownConfig, used: frozenset[int], *, evaluated: frozenset[str]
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


# Rules Whose Parent/Category Toggle Is On
def _enabled[RuleT: BlockRule | PlainBlockRule | FileRule](
    rules: Sequence[RuleT], config: TopdownConfig
) -> tuple[RuleT, ...]:
    return tuple(
        rule for rule in rules if is_rule_enabled(rule.spec.rule, rule.spec.category, config)
    )


# Whether A Rule Can Fire Under config; A Plain Block Rule Reads No Config, So It Always Can
def _rule_active(rule: BlockRule | PlainBlockRule | FileRule, config: TopdownConfig) -> bool:
    if isinstance(rule, PlainBlockRule):
        return True
    return rule.active(config)
