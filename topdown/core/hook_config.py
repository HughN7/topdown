"""[hook] table: block_on mode, time budget and event-log switch (pure parsing)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, NamedTuple, cast

BlockOn = Literal["new", "touched", "all"]
BLOCK_ON_MODES: tuple[str, ...] = ("new", "touched", "all")
DEFAULT_BUDGET_MS = 1500


@dataclass(frozen=True)
class HookConfig:
    block_on: BlockOn = "new"
    budget_ms: int = DEFAULT_BUDGET_MS
    log: bool = True


class Deadline(NamedTuple):
    """A hook time budget: the monotonic clock reading at start and the allowance in seconds."""

    start: float
    budget_s: float


# [L0] Whether The Budget Is Spent At `now` (Pure: The Shell Reads The Clock)
def expired(deadline: Deadline, now: float) -> bool:
    return now - deadline.start >= deadline.budget_s


# [L0] Read The [hook] Table (absent keeps the defaults; each bad key yields one error string)
def parse_hook_config(raw: object) -> tuple[HookConfig, str | None]:
    if raw is None:
        return HookConfig(), None
    if not isinstance(raw, dict):
        return HookConfig(), "[hook] must be a table."
    block_on = raw.get("block_on", "new")
    if block_on not in BLOCK_ON_MODES:
        return HookConfig(), '[hook] block_on must be one of "new", "touched", "all".'
    budget = raw.get("budget_ms", DEFAULT_BUDGET_MS)
    if type(budget) is not int or budget <= 0:
        return HookConfig(), "[hook] budget_ms must be a positive integer."
    flag = raw.get("log", True)
    if type(flag) is not bool:
        return HookConfig(), "[hook] log must be a boolean."
    return HookConfig(cast(BlockOn, block_on), budget, flag), None
