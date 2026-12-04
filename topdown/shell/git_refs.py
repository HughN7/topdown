"""Ref strings Topdown hands to git: a ref must never read as an option."""

from __future__ import annotations


# [L3] A Ref Git Would Read As An Option (`--output=...`), Which Topdown Never Passes
def is_option_like(ref: str) -> bool:
    return ref.startswith("-")
