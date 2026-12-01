"""Chaos 3: many writers append to `.topdown/events.jsonl` at the same moment.

Two layers: raw `append_event` calls from a process pool (small and very large events), and real
`topdown hook` subprocesses launched together. The log must stay parseable and lose no event.
"""

from __future__ import annotations

import json
import multiprocessing
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.chaos import _world as world
from tests.chaos._cases import ChaosCase, slow
from topdown.shell import event_log

SMALL_PAD = 10
LARGE_PAD = 40_000


def _write_events(job: tuple[str, int, int, int]) -> list[str]:
    root, writer, count, pad = job
    failures = []
    for index in range(count):
        event = {"event": "chaos", "writer": writer, "seq": index, "pad": "x" * pad}
        reason = event_log.append_event(Path(root), event)
        if reason is not None:
            failures.append(reason)
    return failures


def _log_lines(root: Path) -> list[str]:
    path = root / event_log.LOG_DIR / event_log.LOG_FILE
    return [line for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _hook_job(repo: str) -> world.Result:
    return world.run_edit(Path(repo))


class ConcurrentAppendTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)

    def hammer(self, writers: int, count: int, pad: int) -> None:
        jobs = [(str(self.root), writer, count, pad) for writer in range(writers)]
        with multiprocessing.get_context("spawn").Pool(writers) as pool:
            failures = [item for batch in pool.map(_write_events, jobs) for item in batch]
        lines = _log_lines(self.root)
        parsed = []
        broken = 0
        for line in lines:
            try:
                parsed.append(json.loads(line))
            except json.JSONDecodeError:
                broken += 1
        seen = {(item["writer"], item["seq"]) for item in parsed}
        expected = {(writer, index) for writer in range(writers) for index in range(count)}
        # A lost event is acceptable only when append_event reported it (a returned reason).
        self.assertEqual(broken, 0, f"{broken} lines are not valid JSON")
        self.assertEqual(len(parsed), len(seen), "an event was written twice")
        self.assertEqual(len(expected - seen), len(failures), "events lost without being reported")

    def test_smoke_small_events(self) -> None:
        self.hammer(writers=4, count=25, pad=SMALL_PAD)

    @slow
    def test_many_small_events(self) -> None:
        self.hammer(writers=8, count=400, pad=SMALL_PAD)

    @slow
    def test_many_large_events(self) -> None:
        # Bigger than any stdio buffer: a split write would interleave lines from two writers.
        self.hammer(writers=8, count=60, pad=LARGE_PAD)

    @slow
    def test_repeated_rounds(self) -> None:
        for _ in range(15):
            self.root = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, self.root, True)
            self.hammer(writers=6, count=40, pad=2000)


class ConcurrentHookTests(ChaosCase):
    def hooks_together(self, hooks: int, rounds: int) -> None:
        for _ in range(rounds):
            with ThreadPoolExecutor(max_workers=hooks) as pool:
                results = list(pool.map(_hook_job, [str(self.repo)] * hooks))
            self.assert_rule_holds(results)
            for result in results:
                self.assert_blocks(result)
        lines = _log_lines(self.repo)
        for line in lines:
            json.loads(line)
        edits = [line for line in lines if json.loads(line).get("event") == "edit"]
        self.assertEqual(len(edits), hooks * rounds, "an edit event went missing")

    def test_smoke_parallel_edit_hooks(self) -> None:
        self.hooks_together(hooks=4, rounds=2)

    @slow
    def test_many_parallel_edit_hooks(self) -> None:
        self.hooks_together(hooks=8, rounds=8)

    @slow
    def test_edit_hooks_beside_stop(self) -> None:
        with ThreadPoolExecutor(max_workers=6) as pool:
            edits = [pool.submit(_hook_job, str(self.repo)) for _ in range(5)]
            stop = pool.submit(world.run_stop, self.repo)
            results = [future.result() for future in edits] + [stop.result()]
        self.assert_rule_holds(results)
        for line in _log_lines(self.repo):
            json.loads(line)


if __name__ == "__main__":
    unittest.main()
