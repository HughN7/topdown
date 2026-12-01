"""Hypothesis profiles and the slow-run switch shared by the property tests.

`TOPDOWN_HYPOTHESIS_PROFILE` picks `default` (50 examples, stable seed) or `full` (500 examples).
Slow suites run only when `TOPDOWN_SLOW=1`. Without Hypothesis installed the property modules
skip (`HAVE_HYPOTHESIS` is False and `require_hypothesis` raises `unittest.SkipTest`).
"""

from __future__ import annotations

import os
import unittest

try:
    from hypothesis import HealthCheck, settings
except ImportError:  # a plain install has no dev extra
    HAVE_HYPOTHESIS = False
else:
    HAVE_HYPOTHESIS = True

PROFILE_ENV = "TOPDOWN_HYPOTHESIS_PROFILE"
SLOW_ENV = "TOPDOWN_SLOW"
DEFAULT_PROFILE = "default"
FULL_PROFILE = "full"
SLOW = os.environ.get(SLOW_ENV) == "1"
skip_unless_slow = unittest.skipUnless(SLOW, f"slow: set {SLOW_ENV}=1 to run")


# [L0] Raise SkipTest At Import When Hypothesis Is Missing (Property Modules Call This First)
def require_hypothesis() -> None:
    if not HAVE_HYPOTHESIS:
        raise unittest.SkipTest("hypothesis is not installed (dev extra)")


# [L0] Examples For A Slow Property: A Small Count In The Default Profile, More In `full`
def slow_examples(default: int = 8, full: int = 40) -> int:
    return full if _active_profile() == FULL_PROFILE else default


# [L1] The Profile Name From The Environment (Unknown Names Fall Back To `default`)
def _active_profile() -> str:
    name = os.environ.get(PROFILE_ENV, DEFAULT_PROFILE)
    return name if name in (DEFAULT_PROFILE, FULL_PROFILE) else DEFAULT_PROFILE


# [L1] Register Both Profiles And Load The One The Environment Names
def _register() -> None:
    quiet = [HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much]
    common = {"deadline": None, "derandomize": True, "suppress_health_check": quiet}
    settings.register_profile(DEFAULT_PROFILE, max_examples=50, **common)
    settings.register_profile(FULL_PROFILE, max_examples=500, **common)
    settings.load_profile(_active_profile())


if HAVE_HYPOTHESIS:
    _register()
