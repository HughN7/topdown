"""Fuzz 1: mutated real code never crashes or hangs parse plus every rule, and findings are sane."""

from __future__ import annotations

import time
import unittest

from tests.fuzz._budget import examples
from tests.fuzz._mutate import Edit, edits, mutate
from tests.fuzz._seeds import seed_suffixes, seed_text
from tests.property._runs import findings_of
from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.models import VALID_RULE_IDS  # noqa: E402

TIME_BOUND_SECONDS = 5.0
EXAMPLES = examples(25, 400)


# [L1] Assert Every Finding Names A Known Rule And Points Inside The File
def assert_well_formed(source: str, findings, case: unittest.TestCase) -> None:
    last_line = len(source.splitlines()) + 1
    for finding in findings:
        case.assertIn(finding.rule, VALID_RULE_IDS)
        case.assertGreaterEqual(finding.line, 0)
        case.assertLessEqual(finding.line, last_line, f"{finding.rule} line past the file")


class MutatedCodeProperties(unittest.TestCase):
    @settings(max_examples=EXAMPLES)
    @given(st.sampled_from(seed_suffixes()), st.lists(edits(), min_size=1, max_size=6))
    def test_mutations_never_crash_hang_or_misreport(
        self, suffix: str, sequence: list[Edit]
    ) -> None:
        source = mutate(seed_text(suffix), sequence)
        started = time.monotonic()
        findings = findings_of(source, f"pkg/mod{suffix}")
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, TIME_BOUND_SECONDS, f"{suffix} took {elapsed:.1f}s")
        assert_well_formed(source, findings, self)


if __name__ == "__main__":
    unittest.main()
