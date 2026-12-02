"""The nightly schedule runs only the slow tier: per-push jobs must not run on `schedule`."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
JOB_HEADER = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
NOT_SCHEDULED = "if: github.event_name != 'schedule'"
SLOW_ONLY = "if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'"


def _job_blocks(text: str) -> dict[str, list[str]]:
    """Each job's own lines (its header up to the next job), keyed by job name."""
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.split("\n"):
        header = JOB_HEADER.match(line)
        if header:
            current = header.group(1)
            blocks[current] = []
        elif current is not None:
            blocks[current].append(line.strip())
    return blocks


class NightlyGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = _job_blocks(WORKFLOW.read_text(encoding="utf-8"))

    def test_ci_nightly_runs_only_slow_suites(self) -> None:
        for job in ("verify", "declared-deps"):
            with self.subTest(job=job):
                self.assertIn(NOT_SCHEDULED, self.jobs[job])

    def test_slow_suites_still_run_on_schedule_and_manual_dispatch(self) -> None:
        self.assertIn(SLOW_ONLY, self.jobs["slow-suites"])
        self.assertIn("workflow_dispatch:", WORKFLOW.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
