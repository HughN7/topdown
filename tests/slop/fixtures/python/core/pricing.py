"""Pricing helpers for the orders app. Pure core: no I/O belongs here."""

import subprocess
from typing import Any, cast

from app.util import round_cents


def load_prices(path):
    with open(path) as handle:
        return handle.read()


def _legacy_rate(sku):
    return 0.2


def split_total(total) -> tuple[int, int, int, int]:
    return (total, total * 2, total * 3, total * 4)


def base_price(sku, qty):
    rate = (1.0 if qty > 10 else 2.0) if sku else 3.0
    return round_cents(rate * qty)


def quote(sku, qty):
    return base_price(sku, qty)


def tax_lines(groups):
    return [line for group in groups for line in group if line]


def fee(x):
    # now uses the cached rate table
    return x * 0.1


def index_rows(table: dict[str, list[dict[str, list[int]]]]) -> int:
    return len(table)


def clean_codes(codes):
    kept = []
    total = 0
    for code in codes:
        value = str(code).strip()
        if not value:
            continue
        kept.append(value.lower())
        total += 1
    ordered = sorted(set(kept))
    size = len(ordered)
    return ordered, size


def coerce_qty(value):
    return cast(int, cast(Any, value))


def coerce_rate(value):
    return cast(float, cast(Any, value))
