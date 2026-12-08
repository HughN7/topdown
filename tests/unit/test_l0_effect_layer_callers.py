"""CANON-01 [entry] rule: [entry] stays in the outer layer only when every caller is [entry]."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import parse, run_cli
from topdown.core.models import Violation
from topdown.core.rules.canon01_tiers import check_tier_tags

UNDER_CALLER = """{caller}
def run(name):
    return fetch(name)


# [entry] Fetch
def fetch(name):
    return finish(name)


def finish(name):
    return name
"""


def _fetch_findings(found: list[Violation], line: int) -> list[tuple[int, str]]:
    return [(v.line, v.category) for v in found if v.line == line]


def _source_with(caller_tag: str) -> str:
    return UNDER_CALLER.format(caller=caller_tag).lstrip("\n")


class L0UnderOtherCallersTests(unittest.TestCase):
    def test_entry_caller_keeps_effect_layer_clean(self) -> None:
        source = _source_with("# [entry] Run")
        self.assertEqual(check_tier_tags(parse(source, "chain.py").blocks[0]), [])

    def test_check_tier_tags_flags_the_entry_callee_under_untagged_or_lookalike(self) -> None:
        for label, tag in (("untagged caller", ""), ("lookalike [L1] caller", "# [L1] Run")):
            with self.subTest(label):
                source = _source_with(tag)
                line = source.splitlines().index("def fetch(name):") + 1
                found = check_tier_tags(parse(source, "chain.py").blocks[0])
                self.assertEqual(_fetch_findings(found, line), [(line, "tier-tag")])

    def test_cli_reports_the_entry_callee_under_untagged_caller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "chain.py").write_text(_source_with(""), encoding="utf-8")
            payload = json.loads(run_cli("check", "chain.py", "--json", cwd=root).stdout)
            tiers = [
                item
                for item in payload["violations"]
                if item["symbol"] == "fetch" and item["category"] == "tier-tag"
            ]
            self.assertEqual([item["rule"] for item in tiers], ["CANON-01"])


if __name__ == "__main__":
    unittest.main()
