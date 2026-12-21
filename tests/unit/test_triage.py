"""Pins `topdown triage --sample`: pure sampling, the triage-line reader, snippets and the CLI's
JSONL write (Task 2.2)."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from collections.abc import Sequence
from contextlib import redirect_stdout
from pathlib import Path

from topdown.core.models import Violation
from topdown.core.report.fieldstats import TriageRecord
from topdown.core.report.triage import (
    TriageCandidate,
    candidate_from_violation,
    existing_identities,
    parse_triage_lines,
    sample_candidates,
    snippet_around,
    triage_record,
)
from topdown.shell.cli import main_entry

ORDER = "CANON-01/order"
VAGUE = "LLM-03/vague-name"
CONFIG_TEXT = "require_tier_tags = false\n"
VAGUE_SOURCE = "def f(i):\n    return i\n"
ORDER_MULTI_SOURCE = (
    "def a() -> int:\n    return 1\n\n"
    "def b() -> int:\n    return 2\n\n"
    "def c() -> int:\n    return 3\n\n"
    "def hand_back() -> int:\n    return a() + b() + c()\n"
)


def _candidate(
    *,
    key: str = ORDER,
    path: str = "a.py",
    symbol: str = "f",
    line: int = 1,
    message: str = "",
) -> TriageCandidate:
    return TriageCandidate(key=key, path=path, symbol=symbol, line=line, message=message)


def _identities(candidates: Sequence[TriageCandidate]) -> list[tuple[str, str, str]]:
    return sorted((item.path, item.key, item.symbol) for item in candidates)


class SampleCandidatesTest(unittest.TestCase):
    def test_sample_dedupes_and_skips_existing(self) -> None:
        candidates = [
            _candidate(path="a.py", symbol="f", line=1),
            _candidate(path="a.py", symbol="f", line=9),
            _candidate(path="b.py", symbol="g", line=3),
            _candidate(path="c.py", symbol="h", line=5),
        ]
        sampled = sample_candidates(
            candidates,
            existing=frozenset({("c.py", ORDER, "h")}),
            per_key=10,
            rule=None,
            seed=0,
            verdicts_per_rule={},
        )
        self.assertEqual(_identities(sampled), [("a.py", ORDER, "f"), ("b.py", ORDER, "g")])

    def test_sample_respects_30_verdict_cap(self) -> None:
        candidates = [_candidate(key=ORDER, path="a.py"), _candidate(key=VAGUE, path="b.py")]
        sampled = sample_candidates(
            candidates,
            existing=frozenset(),
            per_key=5,
            rule=None,
            seed=0,
            verdicts_per_rule={ORDER: 30, VAGUE: 29},
        )
        self.assertEqual([item.key for item in sampled], [VAGUE])

    def test_sample_deterministic(self) -> None:
        candidates = [_candidate(path=f"file_{index}.py", line=index + 1) for index in range(40)]
        first = sample_candidates(
            candidates, existing=frozenset(), per_key=5, rule=None, seed=7, verdicts_per_rule={}
        )
        again = sample_candidates(
            list(reversed(candidates)),
            existing=frozenset(),
            per_key=5,
            rule=None,
            seed=7,
            verdicts_per_rule={},
        )
        other = sample_candidates(
            candidates, existing=frozenset(), per_key=5, rule=None, seed=8, verdicts_per_rule={}
        )
        self.assertEqual(len(first), 5)
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    def test_sample_caps_each_key_at_n(self) -> None:
        candidates = [
            _candidate(key=key, path=f"{key.split('/')[1]}_{index}.py")
            for key in (ORDER, VAGUE)
            for index in range(10)
        ]
        sampled = sample_candidates(
            candidates, existing=frozenset(), per_key=3, rule=None, seed=0, verdicts_per_rule={}
        )
        self.assertEqual(sorted(item.key for item in sampled), [ORDER] * 3 + [VAGUE] * 3)

    def test_rule_filter_keeps_only_that_key(self) -> None:
        candidates = [_candidate(key=ORDER, path="a.py"), _candidate(key=VAGUE, path="b.py")]
        sampled = sample_candidates(
            candidates, existing=frozenset(), per_key=5, rule=VAGUE, seed=0, verdicts_per_rule={}
        )
        self.assertEqual([item.key for item in sampled], [VAGUE])

    def test_distinct_messages_under_same_symbol_are_kept(self) -> None:
        messages = (
            "'hand_back' calls 'a' defined above it -> move 'a' below.",
            "'hand_back' calls 'b' defined above it -> move 'b' below.",
            "'hand_back' calls 'c' defined above it -> move 'c' below.",
        )
        candidates = [
            _candidate(path="x.py", symbol="hand_back", line=10, message=text) for text in messages
        ]
        candidates.append(_candidate(path="x.py", symbol="hand_back", line=25, message=messages[0]))
        sampled = sample_candidates(
            candidates, existing=frozenset(), per_key=10, rule=None, seed=0, verdicts_per_rule={}
        )
        self.assertEqual(sorted(item.message for item in sampled), sorted(messages))

    def test_existing_message_identity_skips_only_matching_finding(self) -> None:
        first = Violation(
            "x.py",
            10,
            "CANON-01",
            "'hand_back' calls 'a' (line 1) -> move.",
            "order",
            symbol="hand_back",
        )
        second = Violation(
            "x.py",
            10,
            "CANON-01",
            "'hand_back' calls 'b' (line 4) -> move.",
            "order",
            symbol="hand_back",
        )
        existing_record = triage_record(candidate_from_violation(first), "snippet")
        # Shift line number in the recorded message; normalized message must still match.
        existing_record["message"] = "'hand_back' calls 'a' (line 99) -> move."
        sampled = sample_candidates(
            [candidate_from_violation(first), candidate_from_violation(second)],
            existing=existing_identities([existing_record]),
            per_key=10,
            rule=None,
            seed=0,
            verdicts_per_rule={},
        )
        self.assertEqual(
            [item.message for item in sampled], [candidate_from_violation(second).message]
        )

    def test_legacy_record_without_message_suppresses_symbol(self) -> None:
        legacy = {"rule": ORDER, "path": "x.py", "symbol": "hand_back", "line": 10, "verdict": "tp"}
        candidate = _candidate(
            path="x.py",
            symbol="hand_back",
            line=10,
            message="'hand_back' calls 'a' -> move.",
        )
        sampled = sample_candidates(
            [candidate],
            existing=existing_identities([legacy]),
            per_key=10,
            rule=None,
            seed=0,
            verdicts_per_rule={},
        )
        self.assertEqual(sampled, [])


class ParseTriageLinesTest(unittest.TestCase):
    def test_counts_unparsable_and_bad_verdicts(self) -> None:
        lines = [
            json.dumps({"rule": ORDER, "verdict": ""}),
            json.dumps({"rule": ORDER, "verdict": "tp"}),
            "not json",
            json.dumps({"rule": ORDER, "verdict": "maybe"}),
            json.dumps([1, 2]),
            "",
        ]
        records, skipped = parse_triage_lines(lines)
        self.assertEqual([record["verdict"] for record in records], ["", "tp"])
        self.assertEqual(skipped, 3)


class SnippetTest(unittest.TestCase):
    def test_snippet_is_the_line_and_one_either_side(self) -> None:
        source = "one\ntwo\nthree\nfour\n"
        self.assertEqual(snippet_around(source, 2), "one\ntwo\nthree")
        self.assertEqual(snippet_around(source, 1), "one\ntwo")
        self.assertEqual(snippet_around(source, 4), "three\nfour")


class TriageCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "topdown.toml").write_text(CONFIG_TEXT, encoding="utf-8")
        (self.root / "src").mkdir()
        (self.root / "src" / "v.py").write_text(VAGUE_SOURCE, encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, *argv: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main_entry(["triage", *argv])
        return code, output.getvalue()

    def _lines(self) -> list[str]:
        log = self.root / ".topdown" / "triage.jsonl"
        return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []

    def test_cli_writes_jsonl(self) -> None:
        code, output = self._run("--sample", "5", str(self.root))
        self.assertEqual(code, 0)
        from topdown.shell.triage_cmd import LOG_DIR, TRIAGE_FILE

        self.assertIn("Added 1 findings", output)
        self.assertIn(f"{LOG_DIR}/{TRIAGE_FILE}", output)
        self.assertIn('"verdict"', output)
        lines = self._lines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(set(record), set(TriageRecord.__annotations__) | {"message"})
        self.assertEqual(record["verdict"], "")
        self.assertEqual(record["note"], "")
        self.assertEqual(record["path"], "src/v.py")
        self.assertEqual(record["snippet"], "def f(i):\n    return i")
        self.assertIsInstance(record["message"], str)
        self.assertTrue(record["message"])

    def test_rerun_does_not_duplicate(self) -> None:
        self._run("--sample", "5", str(self.root))
        before = self._lines()
        code, output = self._run("--sample", "5", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("Added 0 findings", output)
        self.assertEqual(self._lines(), before)

    def test_cli_keeps_distinct_order_findings_in_same_function(self) -> None:
        (self.root / "src" / "multi.py").write_text(ORDER_MULTI_SOURCE, encoding="utf-8")
        code, output = self._run(
            "--rule", ORDER, "--sample", "10", str(self.root / "src" / "multi.py")
        )
        self.assertEqual(code, 0)
        self.assertIn("Added 3 findings", output)
        records = [json.loads(line) for line in self._lines()]
        self.assertEqual(len(records), 3)
        self.assertEqual({record["symbol"] for record in records}, {"hand_back"})
        self.assertEqual(len({record["message"] for record in records}), 3)
        # Rerunning adds nothing even with distinct messages.
        code_again, output_again = self._run(
            "--rule", ORDER, "--sample", "10", str(self.root / "src" / "multi.py")
        )
        self.assertEqual(code_again, 0)
        self.assertIn("Added 0 findings", output_again)

    def test_event_log_findings_are_the_candidates_when_path_omitted(self) -> None:
        log_dir = self.root / ".topdown"
        log_dir.mkdir()
        finding = {"key": ORDER, "path": "src/v.py", "line": 1, "symbol": "zed", "level": "block"}
        event = {"event": "edit", "file": "src/v.py", "outcome": "blocked", "findings": [finding]}
        (log_dir / "events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        previous_cwd = Path.cwd()
        self.addCleanup(os.chdir, previous_cwd)
        os.chdir(self.root)
        code, _output = self._run("--sample", "5")
        self.assertEqual(code, 0)
        record = json.loads(self._lines()[0])
        self.assertEqual((record["rule"], record["symbol"]), (ORDER, "zed"))
        self.assertNotIn("message", record)

    def test_explicit_path_scans_path_instead_of_event_log(self) -> None:
        log_dir = self.root / ".topdown"
        log_dir.mkdir()
        finding = {"key": ORDER, "path": "src/v.py", "line": 1, "symbol": "stale", "level": "block"}
        event = {"event": "edit", "file": "src/v.py", "outcome": "blocked", "findings": [finding]}
        (log_dir / "events.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        code, _output = self._run("--sample", "5", str(self.root))
        self.assertEqual(code, 0)
        records = [json.loads(line) for line in self._lines()]
        self.assertEqual(len(records), 1)
        self.assertNotEqual(records[0]["symbol"], "stale")
        self.assertEqual(records[0]["path"], "src/v.py")
        self.assertIn("message", records[0])

    def test_usage_errors_exit_2(self) -> None:
        self.assertEqual(self._run("--sample", "0", str(self.root))[0], 2)
        self.assertEqual(self._run("--sample", "5", str(self.root / "missing"))[0], 2)
        self.assertEqual(self._lines(), [])


if __name__ == "__main__":
    unittest.main()
