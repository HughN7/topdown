"""CANON-01 tier tags: an [L0] function is only in the effect layer when every caller is [L0]."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.unit._oracle import parse, run_cli
from topdown.core.config import load_config_from_toml
from topdown.core.models import Violation
from topdown.core.rules.canon01_tiers import check_tier_tags

TOML = "[thresholds]\nrequire_tier_tags = true\n"

UNDER_CALLER = """{caller}
def run(name):
    return fetch(name)


# [L0] Fetch
def fetch(name):
    return finish(name)


# [L3] Finish
def finish(name):
    return name
"""
CALLERS = {"an [L1] caller": "# [L1] Run", "an untagged caller": ""}


def _fetch_findings(found: list[Violation], line: int) -> list[tuple[int, str]]:
    return [(v.line, v.category) for v in found if v.line == line]


def _source_with(caller_tag: str) -> str:
    return UNDER_CALLER.format(caller=caller_tag).lstrip("\n")


class L0UnderOtherCallersTests(unittest.TestCase):
    def test_check_tier_tags_flags_the_l0_callee(self) -> None:
        config, error = load_config_from_toml(TOML, "/repo")
        self.assertIsNone(error)
        for label, tag in CALLERS.items():
            with self.subTest(label):
                source = _source_with(tag)
                line = source.splitlines().index("def fetch(name):") + 1
                found = check_tier_tags(parse(source, "chain.py").blocks[0], config)
                self.assertEqual(_fetch_findings(found, line), [(line, "tier-tag")])

    def test_cli_reports_the_l0_callee(self) -> None:
        for label, tag in CALLERS.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                (root / "topdown.toml").write_text(TOML, encoding="utf-8")
                (root / "chain.py").write_text(_source_with(tag), encoding="utf-8")
                payload = json.loads(run_cli("check", "chain.py", "--json", cwd=root).stdout)
                tiers = [
                    item
                    for item in payload["violations"]
                    if item["symbol"] == "fetch" and item["category"] == "tier-tag"
                ]
                self.assertEqual([item["rule"] for item in tiers], ["CANON-01"])


if __name__ == "__main__":
    unittest.main()
