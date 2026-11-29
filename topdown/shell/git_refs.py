"""Ref strings Topdown hands to git: a ref must never read as an option, and a trust point must
name a full commit id, because a symbolic name such as HEAD or main moves on every commit."""

from __future__ import annotations

import re

_FULL_COMMIT_ID = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")


# [L3] A Ref Git Would Read As An Option (`--output=...`), Which Topdown Never Passes
def is_option_like(ref: str) -> bool:
    return ref.startswith("-")


# [L3] A Full 40- Or 64-Digit Hex Object Id (The Only Form A Trust Point May Take)
def is_full_commit_id(rev: str) -> bool:
    return _FULL_COMMIT_ID.fullmatch(rev) is not None
