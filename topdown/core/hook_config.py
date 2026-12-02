"""[hook] table: block_on mode, time budget and event-log switch (pure parsing)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, NamedTuple, cast

BlockOn = Literal["new", "touched", "all"]
BLOCK_ON_MODES: tuple[str, ...] = ("new", "touched", "all")
DEFAULT_BUDGET_MS = 1500
HOOK_LOG_MESSAGE = "[hook] log must be a boolean."
HOOK_BUDGET_MESSAGE = "[hook] budget_ms must be a positive integer."
HOOK_BLOCK_ON_MESSAGE = '[hook] block_on must be one of "new", "touched", "all".'
HOOK_TABLE_MESSAGE = "[hook] must be a table."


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
        return HookConfig(), HOOK_TABLE_MESSAGE
    block_on = raw.get("block_on", "new")
    if block_on not in BLOCK_ON_MODES:
        return HookConfig(), HOOK_BLOCK_ON_MESSAGE
    budget = raw.get("budget_ms", DEFAULT_BUDGET_MS)
    if type(budget) is not int or budget <= 0:
        return HookConfig(), HOOK_BUDGET_MESSAGE
    flag = raw.get("log", True)
    if type(flag) is not bool:
        return HookConfig(), HOOK_LOG_MESSAGE
    return HookConfig(cast(BlockOn, block_on), budget, flag), None
