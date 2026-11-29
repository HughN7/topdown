"""Limits: proposed ceilings and floors from tuning rates, and the `limits` subcommand.

The harness is loaded by file path, as in test_corpus_script. Pins and scans are stand-ins and the
limit files are temp copies, so no corpus checkout is needed.
"""

import contextlib
import importlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_corpus_script import load_corpus_module
from topdown.core.rule_table import ROWS_BY_KEY

corpus = load_corpus_module()
harness_limits = importlib.import_module("corpus_limits")  # importable once the harness is loaded
SHA = "e" * 40
PLAIN = corpus.Pin("plain", "https://github.com/x/plain", SHA, ("src",), "go")
HELD = corpus.Pin("held", "https://github.com/x/held", SHA, ("src",), "go", held_out=True)
LOCKED = corpus.Pin(
    "locked", "https://github.com/x/locked", SHA, ("src",), "go", held_out=True, locked=True
)
ARITY = "CANON-03/arity"  # the stand-in scan finds one of these in one kloc of go
SINGLE = "LLM-03/single-char"  # listed in both limit files, never found by the stand-in scan
SCAN = corpus.PinScan("plain", "go", [{"rule": "CANON-03", "category": "arity"}], 1.0, [], False)


def canonical(limits):
    """The text `limits --write` saves for a limits mapping."""
    return json.dumps(limits, indent=2, sort_keys=True) + "\n"


class ProposalTests(unittest.TestCase):
    def test_ceiling_is_headroom_rounded_up_to_a_tenth(self):
        self.assertEqual(corpus.propose_ceiling(75.12), 82.7)
        self.assertEqual(corpus.propose_ceiling(2.07), 2.3)

    def test_ceiling_never_drops_below_the_minimum(self):
        self.assertEqual(corpus.propose_ceiling(0.0), 0.1)
        self.assertEqual(corpus.propose_ceiling(0.05), 0.1)

    def test_ceiling_ignores_float_noise(self):
        self.assertEqual(corpus.propose_ceiling(1.0), 1.1)

    def test_floor_is_half_rounded_down_to_a_hundredth(self):
        self.assertEqual(corpus.propose_floor(2.07), 1.03)

    def test_floor_below_a_hundredth_is_none(self):
        self.assertIsNone(corpus.propose_floor(0.01))
        self.assertIsNone(corpus.propose_floor(0.0))

    def test_merged_limits_sets_measured_languages_only(self):
        merged = corpus.merged_limits(
            {"go": {"A": 9.0}},
            {"go": {"B": 1.0}, "c": {}},
            ["B"],
            {"B": ("go", "c", "zig")},
            propose=corpus.propose_ceiling,
        )
        self.assertEqual(merged, {"c": {"B": 0.1}, "go": {"A": 9.0, "B": 1.1}})

    def test_merged_limits_removes_an_entry_whose_proposal_is_none(self):
        merged = corpus.merged_limits(
            {"go": {"B": 0.3}}, {"go": {}}, ["B"], {"B": ("go",)}, propose=corpus.propose_floor
        )
        self.assertEqual(merged, {"go": {}})

    def test_limit_keys_never_proposes_a_taste_rule(self):
        keys = corpus.limit_keys("CANON-01/call-depth,LLM-08/duplicate-leaf", {}, {})
        self.assertEqual(keys, ["LLM-08/duplicate-leaf"])


class LimitsCommandTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.ceilings = Path(scratch.name) / "ceilings.json"
        self.floors = Path(scratch.name) / "drift_floors.json"
        self.ceilings.write_text(canonical({"go": {ARITY: 0.2, SINGLE: 82.7}}), encoding="utf-8")
        self.floors.write_text(canonical({"go": {ARITY: 0.1, SINGLE: 61.0}}), encoding="utf-8")
        self.enterContext(mock.patch.object(corpus, "CEILINGS_PATH", self.ceilings))
        self.enterContext(mock.patch.object(corpus, "DRIFT_FLOORS_PATH", self.floors))

    def run_limits(self, argv, pins=(PLAIN, LOCKED)):
        """Run `limits` over stand-in pins and one stand-in scan; return (code, out, err, seen)."""
        seen = []

        def scan_all(scanned, root, pin_configs=None, default_config=None):
            seen.append([pin.name for pin in scanned])
            return [SCAN]

        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(corpus, "load_all_pins", return_value=list(pins)),
            mock.patch.object(corpus, "scan_all", side_effect=scan_all),
            mock.patch.object(corpus, "corpus_root", return_value=Path(".")),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = corpus.main(argv)
        return code, out.getvalue(), err.getvalue(), seen

    def test_write_updates_only_listed_keys(self):
        code, _, _, _ = self.run_limits(["limits", "--keys", ARITY, "--write"])
        self.assertEqual(code, 0)
        self.assertEqual(
            self.ceilings.read_text(encoding="utf-8"),
            canonical({"go": {ARITY: 1.1, SINGLE: 82.7}}),
        )
        self.assertEqual(
            self.floors.read_text(encoding="utf-8"),
            canonical({"go": {ARITY: 0.5, SINGLE: 61.0}}),
        )

    def test_without_write_files_stay_and_changes_are_listed(self):
        before = (
            self.ceilings.read_text(encoding="utf-8"),
            self.floors.read_text(encoding="utf-8"),
        )
        code, out, _, _ = self.run_limits(["limits", "--keys", ARITY])
        self.assertEqual(code, 0)
        after = (self.ceilings.read_text(encoding="utf-8"), self.floors.read_text(encoding="utf-8"))
        self.assertEqual(before, after)
        self.assertIn("go CANON-03/arity 0.2 -> 1.1", out)
        self.assertIn("go CANON-03/arity 0.1 -> 0.5", out)
        self.assertNotIn(SINGLE, out)

    def test_limits_never_scans_locked(self):
        _, _, _, seen = self.run_limits(["limits", "--include-locked"])
        self.assertEqual(seen, [["plain"]])

    def test_limits_never_scans_held_out(self):
        _, _, _, seen = self.run_limits(["limits"], pins=(PLAIN, HELD))
        self.assertEqual(seen, [["plain"]])

    def test_unknown_key_is_refused_before_scanning(self):
        code, _, err, seen = self.run_limits(["limits", "--keys", "NOPE/none"])
        self.assertEqual(code, 2)
        self.assertIn("NOPE/none", err)
        self.assertEqual(seen, [])


class Phase3CeilingTests(unittest.TestCase):
    def test_every_phase3_rule_has_a_ceiling_where_it_applies(self):
        ceilings = corpus.load_ceilings(corpus.CEILINGS_PATH)
        languages = {pin.language for pin in corpus.load_pins(corpus.PINS_PATH)}
        for key in harness_limits.PHASE3_RULES:
            for language in sorted(languages & set(ROWS_BY_KEY[key].languages)):
                self.assertIn(key, ceilings.get(language, {}), f"no ceiling for {language} {key}")
                self.assertGreaterEqual(ceilings[language][key], 0.1, f"{language} {key}")

    def test_phase3_set_matches_rule_table(self):
        missing = [key for key in harness_limits.PHASE3_RULES if key not in ROWS_BY_KEY]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
