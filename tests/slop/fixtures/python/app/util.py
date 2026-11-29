"""Shared helpers for the orders app (shell side)."""

import sys
from typing import Any


def round_cents(value):
    return _cents(value) / 100


def _cents(value):
    return int(value * 100)


def load_blob(payload: Any) -> dict[str, Any]:
    return {"raw": payload}


def runtime_mode():
    if "pytest" in sys.modules:
        return "test"
    return "live"


def rate_helper(value):
    return value * 1.2


def flush_rows(rows):
    # TODO: drop the legacy rounding path once finance signs off
    return rows


def quote_rate(value):
    return rate_helper(value) * 2
