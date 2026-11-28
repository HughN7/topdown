"""Leaf helpers narrowing loosely-typed payload values (pure, zero I/O)."""

from __future__ import annotations


# [L3] Narrow To A List Of Dict Rows
def dict_rows(value: object) -> list[dict[str, object]]:
    return (
        [row for row in value if isinstance(row, dict)] if isinstance(value, (list, tuple)) else []
    )


# [L3] Narrow To A List
def items(value: object) -> list[object]:
    return list(value) if isinstance(value, (list, tuple)) else []
