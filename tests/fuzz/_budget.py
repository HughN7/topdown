"""Example counts for the fuzz tests: small by default, larger with `TOPDOWN_SLOW=1`."""

from __future__ import annotations

from tests.support.hypothesis_profiles import SLOW


# [L0] `quick` Examples By Default, `slow` When TOPDOWN_SLOW=1
def examples(quick: int, slow: int) -> int:
    return slow if SLOW else quick
