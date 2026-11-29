"""CANON-03/arity: calibrated parameter limits (4 counted, C 5; Swift 6 total).

Python keyword-only params (after `*`) count toward neither limit; a function over a limit gets one
finding, not one per limit.
"""

from __future__ import annotations

from dataclasses import replace

from topdown.core.bands import arity_limit
from topdown.core.config import TopdownConfig
from topdown.core.lang_adapters import LanguageAdapter, adapter_for
from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.rules.canon03_arity_count import ArityCount, counted_params, parameter_names
from topdown.core.rules.canon03_arity_exempt import is_exempt
from topdown.core.rules.canon03_walk import Confidence, block_functions, violation_at
from topdown.core.rules.rule_types import BlockRule

__all__ = ["ArityCount", "counted_params", "parameter_names"]

MAX_TOTAL = 6
SPEC = RuleSpec("CANON-03", "arity")
WAIVER_HINT = (
    'keep fixed external callbacks intact with topdown-ignore(CANON-03/arity, reason="...").'
)
REVIEW_CANDIDATE_NODES = frozenset({"init_declaration"})
PY_ADVICE = {"positional": "use keyword-only '*' or named inputs"}
OTHER_ADVICE = "group extras into a destructured options object or named inputs"


# [L0] CANON-03/arity For Every Function Over The Calibrated Parameter Limits
def check_arity(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    limit = arity_limit(config.thresholds.bands, block.spec.name)
    adapter = _effective_adapter(block.spec.name, config)
    found = []
    for entry in block_functions(block):
        if is_exempt(block, entry, adapter):
            continue
        count = counted_params(block, entry, adapter)
        for kind, size, cap in _exceeded(block, count, limit):
            found.append(
                violation_at(
                    block,
                    entry.start_line,
                    SPEC,
                    message=_message(block, entry, kind=kind, size=size, limit=cap),
                    confidence=_confidence(block, entry),
                    measure=size,
                )
            )
    return RuleOutcome(tuple(found), frozenset())


# [L1] Adapter With The [thresholds] Exemption Lists Applied When They Are Set
def _effective_adapter(language: str, config: TopdownConfig) -> LanguageAdapter:
    adapter = adapter_for(language)
    thresholds = config.thresholds
    decorators = thresholds.arity_exempt_decorators
    ambient = thresholds.ambient_params
    return replace(
        adapter,
        arity_exempt_decorators=(
            adapter.arity_exempt_decorators if decorators is None else decorators
        ),
        ambient_params=adapter.ambient_params if ambient is None else frozenset(ambient),
    )


# [L1] The One Limit (kind, count, limit) A Parameter Count Exceeds: Positional, Else Swift Total
# Both limits describe the same parameters, so a function over both gets one finding (positional).
def _exceeded(block: ParsedBlock, count: ArityCount, limit: int) -> list[tuple[str, int, int]]:
    if count.positional > limit:
        return [("positional", count.positional, limit)]
    if block.spec.name == "swift" and count.total > MAX_TOTAL:
        return [("total", count.total, MAX_TOTAL)]
    return []


# [L1] Human-Readable Arity Message With The Waiver Hint
def _message(block: ParsedBlock, entry: FunctionEntry, *, kind: str, size: int, limit: int) -> str:
    advice = PY_ADVICE[kind] if block.spec.name == "python" else OTHER_ADVICE
    return (
        f"'{entry.name}' has {size} {_noun(block.spec.name, kind)} (max {limit}) -> {advice} "
        f"for project-owned APIs; {WAIVER_HINT}"
    )


# [L2] Count Noun For A Message: Python args, Swift unlabeled params, otherwise params
def _noun(language: str, kind: str) -> str:
    if language == "python":
        return f"{kind} args"
    return "unlabeled params" if language == "swift" and kind == "positional" else "params"


# [L1] Swift Initializers And Signatures With Only Guessed Imposition Warn (review-candidate);
# Every Other Arity Finding Is Structural
def _confidence(block: ParsedBlock, entry: FunctionEntry) -> Confidence:
    if entry.node.type in REVIEW_CANDIDATE_NODES:
        return "review-candidate"
    guessed = imposition_of(block, entry.node) is Imposition.UNRESOLVED
    return "review-candidate" if guessed else "structural"


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_arity),)
