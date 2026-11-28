"""Rule record types shared by the registry and every rule module (leaf; no rule imports).

`active` says whether a rule can actually fire under a config (beyond its on/off toggle), so
CANON-08 never calls a waiver stale for a rule that was structurally unable to run.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, ParsedFile, RuleOutcome, RuleSpec

BlockChecker = Callable[[ParsedBlock, TopdownConfig], RuleOutcome]
PlainBlockChecker = Callable[[ParsedBlock], RuleOutcome]
FileChecker = Callable[[ParsedFile, TopdownConfig], RuleOutcome]
ActivePredicate = Callable[[TopdownConfig], bool]


# [L3] Default `active` predicate: the rule can fire whenever its config toggle is on
def always_active(config: TopdownConfig) -> bool:
    return True


@dataclass(frozen=True)
class BlockRule:
    """A rule evaluated once per ParsedBlock (one per file, or one per Svelte <script>)."""

    spec: RuleSpec
    check: BlockChecker
    active: ActivePredicate = always_active


@dataclass(frozen=True)
class PlainBlockRule:
    """A block rule whose checker reads nothing from config, so it is always active."""

    spec: RuleSpec
    check: PlainBlockChecker


@dataclass(frozen=True)
class FileRule:
    """A rule evaluated once per ParsedFile (cross-block or path-level, e.g. CANON-02)."""

    spec: RuleSpec
    check: FileChecker
    active: ActivePredicate = always_active
