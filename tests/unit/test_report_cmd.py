"""Pins `topdown report`: the field report's text and JSON over the event log, the triage file and a
scan of the repo (Task 2.3)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from topdown.core.report.fieldstats import RuleStats
from topdown.shell.cli import main_entry

KEY = "LLM-03/single-char"
CONFIG_TEXT = "require_tier_tags = false\n"
SOURCE = "def f(i):\n    return i\n"
REPORT_KEYS = {
    "schema_version",
    "edits",
    "kloc",
    "block_rate",
    "hook_ms",
    "partials",
    "waivers_per_kloc",
    "rules",
    "demoted",
}


def _edit(outcome: str, ms: int, blocked: tuple[str, ...] = ()) -> dict[str, object]:
    return {
        "event": "edit",
        "file": "src/v.py",
        "outcome": outcome,
        "new_block": list(blocked),
        "ms": ms,
    }


def _verdict(verdict: str) -> dict[str, object]:
    return {
        "rule": KEY,
        "path": "src/v.py",
        "symbol": "f",
        "line": 1,
        "snippet": "",
        "verdict": verdict,
        "note": "",
    }


class ReportCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "topdown.toml").write_text(CONFIG_TEXT, encoding="utf-8")
        (self.root / "src").mkdir()
        (self.root / "src" / "v.py").write_text(SOURCE, encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, *argv: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main_entry(["report", *argv])
        return code, output.getvalue()

    def _write_log(self, name: str, records: list[dict[str, object]]) -> None:
        log_dir = self.root / ".topdown"
        log_dir.mkdir(exist_ok=True)
        text = "".join(json.dumps(record) + "\n" for record in records)
        (log_dir / name).write_text(text, encoding="utf-8")

    def _write_field_data(self) -> None:
        self._write_log("events.jsonl", [_edit("blocked", 10, (KEY,)), _edit("clean", 30)])
        self._write_log("triage.jsonl", [_verdict("tp") for _ in range(30)])

    def test_report_text_has_rule_rows(self) -> None:
        self._write_field_data()
        code, output = self._run(str(self.root))
        self.assertEqual(code, 0)
        lines = output.splitlines()
        self.assertTrue(lines[0].startswith("Topdown field report"))
        self.assertIn("(2 edits, 0.0 kloc)", lines[0])
        self.assertIn("block rate 50.0%", lines[1])
        self.assertIn("hook ms median 10 p95 30", lines[1])
        self.assertIn("waivers 0.0/kloc", lines[1])
        row = next(line for line in lines if line.startswith(KEY))
        self.assertIn("warn", row)
        self.assertIn("fp 0.0% (30)", row)
        self.assertIn("promote to block", row)
        self.assertEqual(lines[-1], "Demoted since defaults: none")

    def test_report_json_shape(self) -> None:
        self._write_field_data()
        code, output = self._run("--json", str(self.root))
        self.assertEqual(code, 0)
        document = json.loads(output)
        self.assertEqual(set(document), REPORT_KEYS)
        self.assertEqual(set(document["hook_ms"]), {"median", "p95"})
        rule = next(entry for entry in document["rules"] if entry["key"] == KEY)
        self.assertEqual(set(rule), set(RuleStats._fields))
        self.assertEqual(rule["triaged"], 30)
        self.assertEqual(document["demoted"], [])

    def test_report_without_log(self) -> None:
        code, output = self._run(str(self.root))
        self.assertEqual(code, 0)
        self.assertTrue(output.startswith("Topdown field report"))
        self.assertIn("(0 edits, ", output)
        code, output = self._run("--json", str(self.root))
        self.assertEqual(code, 0)
        document = json.loads(output)
        self.assertEqual(document["edits"], 0)
        self.assertGreater(document["kloc"], 0)
        rule = next(entry for entry in document["rules"] if entry["key"] == KEY)
        self.assertEqual(rule["findings"], 1)

    def test_missing_path_exits_2(self) -> None:
        code, _output = self._run(str(self.root / "missing"))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
