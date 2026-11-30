"""Top-level `order` key: callers-first or callees-first, set once per project topdown.toml."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, cast

OrderDirection = Literal["callers-first", "callees-first"]
ORDER_DIRECTIONS: tuple[OrderDirection, ...] = ("callers-first", "callees-first")
DEFAULT_ORDER: OrderDirection = "callers-first"
ORDER_KEY = "order"
VALUE_ERROR = 'order must be "callers-first" or "callees-first".'
WORKSPACE_ERROR = (
    "order cannot be set in [workspace]; each project sets it once in its own topdown.toml."
)
THRESHOLDS_ERROR = "order is a top-level key; it cannot be set in [thresholds]."
OVERRIDE_ERROR = "order is set once per project in its own topdown.toml, not per path."


# [L0] Read A Project's Own order Key (Errors Carry No "Invalid topdown.toml:" Prefix)
def parse_order(own: Mapping[str, object]) -> tuple[OrderDirection, str | None]:
    workspace = own.get("workspace")
    if isinstance(workspace, dict) and ORDER_KEY in workspace:
        return DEFAULT_ORDER, WORKSPACE_ERROR
    thresholds = own.get("thresholds")
    if isinstance(thresholds, dict) and ORDER_KEY in thresholds:
        return DEFAULT_ORDER, THRESHOLDS_ERROR
    value = own.get(ORDER_KEY, DEFAULT_ORDER)
    if value in ORDER_DIRECTIONS:
        return cast(OrderDirection, value), None
    return DEFAULT_ORDER, VALUE_ERROR


# [L0] Why A [[overrides]] Entry Cannot Set order (It Is Per Project, Not Per Path), Or None
def override_order_error(entry: Mapping[str, object]) -> str | None:
    thresholds = entry.get("thresholds")
    nested = isinstance(thresholds, dict) and ORDER_KEY in thresholds
    return OVERRIDE_ERROR if ORDER_KEY in entry or nested else None
