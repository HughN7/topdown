"""Taste report and judgment table of scripts/corpus: pure helpers on in-memory data, and the
`taste` and `judge-table` subcommands with scans and pins stubbed (no network, no checkout).
"""

import contextlib
import importlib
import io
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from tests.unit.test_corpus_script import load_corpus_module

corpus = load_corpus_module()
judge = importlib.import_module("corpus_judge")
limits = importlib.import_module("corpus_limits")
HEADER = (
    "| Repo | Rule | Before /kloc | After /kloc | Control /kloc | After findings | Judged | FP | "
    "FP % | Verdict |"
)
SHA = "e" * 40


def measure(counts, kloc):
    return corpus.Measure(Counter(counts), kloc, 0)


def payload(language, per_kloc, findings):
    """A `measure --json` payload with one language, in its held-out section."""
    section = {"kloc": 1.0, "parse_error_files": 0, "findings": findings, "per_kloc": per_kloc}
    return {"held_out": {language: section}}


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


class TasteTests(unittest.TestCase):
    def test_tier_tag_comes_from_the_tagged_pass(self):
        neutral = {"rust": measure({"CANON-01/order": 4, "CANON-01/tier-tag": 0}, 2.0)}
        tagged = {"rust": measure({"CANON-01/tier-tag": 10, "CANON-01/order": 4}, 2.0)}
        self.assertEqual(
            judge.taste_rows(neutral, tagged),
            [
                ("rust", "CANON-01/call-depth", 0, 0.0),
                ("rust", "CANON-01/order", 4, 2.0),
                ("rust", "CANON-01/tier-tag", 10, 5.0),
            ],
        )

    def test_taste_scans_tuning_pins_twice(self):
        with (
            mock.patch.object(corpus, "scan_all", return_value=[]) as scan,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(corpus.main(["taste"]), 0)
        configs = [call.kwargs.get("default_config") for call in scan.call_args_list]
        self.assertEqual(configs, [None, judge.TIER_TAGS_CONFIG])
        self.assertEqual(judge.TIER_TAGS_CONFIG, "require_tier_tags = true\n")

    def test_taste_command_never_fails(self):
        rows = [{"rule": "CANON-01", "category": name} for name in ("order", "tier-tag")]
        scans = [corpus.PinScan("p1", "rust", rows, 2.0, [], False)]
        out = io.StringIO()
        with (
            mock.patch.object(corpus, "scan_all", return_value=scans),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(corpus.main(["taste"]), 0)
        self.assertIn("CANON-01/order", out.getvalue())

    def test_judge_sets_are_taste_rules(self):
        self.assertTrue(set(judge.TASTE_REPORT_RULES) <= limits.TASTE_RULES)
        self.assertTrue(judge.JUDGE_TASTE <= limits.TASTE_RULES)


class VerdictTests(unittest.TestCase):
    def row(self, klass, judged, false_positives):
        return judge.JudgeRow(
            "p1", "CANON-03/arity", klass, 1.2, 0.8, 0.85, 31, judged, false_positives
        )

    def test_fp_verdict(self):
        self.assertEqual(judge.fp_verdict(self.row("correctness", 20, 1)), "PASS")
        self.assertEqual(judge.fp_verdict(self.row("correctness", 20, 2)), "FAIL")
        self.assertEqual(judge.fp_verdict(self.row("correctness", 12, 1)), "FAIL")
        self.assertEqual(judge.fp_verdict(self.row("correctness", 0, 0)), "no findings")
        self.assertEqual(judge.fp_verdict(self.row("taste", 20, 1)), "reported")

    def test_bad_verdict_is_rejected(self):
        with tempfile.TemporaryDirectory() as scratch:
            pin_dir = Path(scratch) / "p1"
            pin_dir.mkdir()
            record = {"pin": "p1", "rule": "CANON-03/arity", "level": "block", "verdict": ""}
            (pin_dir / "CANON-03_arity.jsonl").write_text(json.dumps(record) + "\n", "utf-8")
            with self.assertRaisesRegex(ValueError, "verdict must be tp or fp"):
                judge.read_verdicts(Path(scratch))

    def test_read_verdicts_counts_judged_and_false_positives(self):
        with tempfile.TemporaryDirectory() as scratch:
            pin_dir = Path(scratch) / "p1"
            pin_dir.mkdir()
            verdicts = [{"rule": "CANON-03/arity", "verdict": v} for v in ("tp", "fp", "fp")]
            text = "\n".join(json.dumps(record) for record in verdicts) + "\n\n"
            (pin_dir / "CANON-03_arity.jsonl").write_text(text, encoding="utf-8")
            found = judge.read_verdicts(Path(scratch))
        self.assertEqual(found, {("p1", "CANON-03/arity"): (3, 2)})


class JudgeTableTests(unittest.TestCase):
    def test_render_table_columns_and_order(self):
        rows = [
            judge.JudgeRow("p1", "CANON-01/order", "taste", 1.0, 0.9, 0.95, 40, 20, 3),
            judge.JudgeRow("p1", "CANON-03/arity", "correctness", 1.2, 0.8, 0.85, 31, 20, 1),
        ]
        lines = judge.render_table(rows).splitlines()
        headers = [index for index, line in enumerate(lines) if line == HEADER]
        correctness = lines.index(
            "| p1 | CANON-03/arity | 1.20 | 0.80 | 0.85 | 31 | 20 | 1 | 5.0 | PASS |"
        )
        taste = lines.index(
            "| p1 | CANON-01/order | 1.00 | 0.90 | 0.95 | 40 | 20 | 3 | 15.0 | reported |"
        )
        self.assertEqual(len(headers), 2)
        self.assertLess(headers[0], correctness)
        self.assertLess(correctness, headers[1])
        self.assertLess(headers[1], taste)

    def test_judge_rows_reads_held_out_rates(self):
        before = payload("rust", {"CANON-03/arity": 1.2}, {"CANON-03/arity": 6})
        after = payload("rust", {"CANON-03/arity": 0.8}, {"CANON-03/arity": 31})
        control = payload("rust", {"CANON-03/arity": 0.85}, {"CANON-03/arity": 1})
        verdicts = {
            ("p1", "CANON-01/order"): (3, 0),
            ("p1", "CANON-03/arity"): (20, 1),
            ("p2", "CANON-03/arity"): (5, 0),
        }
        rows = judge.judge_rows(
            verdicts, before, after, control, pin_languages={"p1": "rust", "p2": "go"}
        )
        self.assertEqual(
            rows,
            [
                judge.JudgeRow("p1", "CANON-01/order", "taste", 0.0, 0.0, 0.0, 0, 3, 0),
                judge.JudgeRow("p1", "CANON-03/arity", "correctness", 1.2, 0.8, 0.85, 31, 20, 1),
                judge.JudgeRow("p2", "CANON-03/arity", "correctness", None, None, None, 0, 5, 0),
            ],
        )

    def test_judge_rows_refuses_a_pin_pins_toml_does_not_list(self):
        with self.assertRaises(RuntimeError):
            judge.judge_rows(
                {("p9", "CANON-03/arity"): (1, 0)}, {}, {}, {}, pin_languages={"p1": "rust"}
            )

    def test_judge_table_exits_zero_with_fail_rows(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            pin_dir = root / "verdicts" / "p1"
            pin_dir.mkdir(parents=True)
            record = {"pin": "p1", "rule": "CANON-03/arity", "verdict": "fp"}
            (pin_dir / "CANON-03_arity.jsonl").write_text(json.dumps(record) + "\n", "utf-8")
            pin = corpus.Pin("p1", "https://github.com/x/p1", SHA, ("src",), "rust")
            argv = [
                "judge-table",
                "--verdicts",
                str(root / "verdicts"),
                "--before",
                write_json(root / "before.json", payload("rust", {}, {})),
                "--after",
                write_json(root / "after.json", payload("rust", {}, {"CANON-03/arity": 4})),
                "--control",
                write_json(root / "control.json", payload("rust", {}, {})),
            ]
            out = io.StringIO()
            with (
                mock.patch.object(corpus, "load_all_pins", return_value=[pin]),
                contextlib.redirect_stdout(out),
            ):
                code = corpus.main(argv)
        self.assertEqual(code, 0)
        self.assertIn(
            "| p1 | CANON-03/arity | 0.00 | 0.00 | 0.00 | 4 | 1 | 1 | 100.0 | FAIL |",
            out.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
