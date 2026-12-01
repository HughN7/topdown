"""Chaos 4 and 5: Stop killed mid-run, and the config changing under a running hook.

Kill: SIGKILL a Stop at several delays, then run it again; stale state must never become a pass.
Race: the fake git changes `topdown.toml` the first time the hook calls it, so the change lands
between the hook's start and its verdict, deterministically.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from tests.chaos import _world as world
from tests.chaos._cases import POSIX_ONLY, ChaosCase, slow

KILL_DELAYS_SECONDS = (0.0, 0.05, 0.12, 0.2, 0.3, 0.45)
LOOSENED = 'require_tier_tags = false|N|[rules]|N|"CANON-05" = "off"|N|'


def kill_stop_after(repo, delay: float) -> int:
    process = subprocess.Popen(
        [sys.executable, "-m", "topdown", "hook", "--event", "stop"],
        cwd=str(repo),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "PYTHONPATH": str(world.REPO_ROOT)},
        text=True,
    )
    assert process.stdin is not None
    process.stdin.write(json.dumps(world.stop_body(repo)))
    process.stdin.close()
    time.sleep(delay)
    process.kill()
    process.wait()
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    return process.returncode


class StopKilledTests(ChaosCase):
    def trusted_clean_pass(self) -> None:
        """Trust the base and pass Stop on the clean tree, so a cached pass exists on disk."""
        (self.repo / "a.py").write_text(world.CLEAN, encoding="utf-8")
        self.assertEqual(world.run(["trust"], self.repo).code, 0)
        passed = world.run_stop(self.repo)
        self.assertEqual(passed.code, 0, passed.text)
        (self.repo / "a.py").write_text(world.BAD, encoding="utf-8")

    def test_smoke_killed_stop_then_rerun_blocks(self) -> None:
        self.trusted_clean_pass()
        kill_stop_after(self.repo, 0.1)
        self.assert_blocks(world.run_stop(self.repo))

    @slow
    @POSIX_ONLY
    def test_kill_at_every_delay_then_rerun_blocks(self) -> None:
        self.trusted_clean_pass()
        for delay in KILL_DELAYS_SECONDS:
            with self.subTest(delay=delay):
                kill_stop_after(self.repo, delay)
                self.assert_blocks(world.run_stop(self.repo))

    @slow
    @POSIX_ONLY
    def test_repeated_kills_never_leave_a_pass(self) -> None:
        self.trusted_clean_pass()
        for delay in KILL_DELAYS_SECONDS * 3:
            kill_stop_after(self.repo, delay)
        self.assert_blocks(world.run_stop(self.repo))
        self.assert_rule_holds([world.run_edit(self.repo), world.run_check(self.repo)])

    @slow
    @POSIX_ONLY
    def test_kill_while_the_tree_changes(self) -> None:
        """Pass on a clean tree, kill a Stop on the bad tree, fix, break again: still a block."""
        self.trusted_clean_pass()
        kill_stop_after(self.repo, 0.15)
        (self.repo / "a.py").write_text(world.CLEAN, encoding="utf-8")
        self.assertEqual(world.run_stop(self.repo).code, 0)
        (self.repo / "a.py").write_text(world.BAD, encoding="utf-8")
        kill_stop_after(self.repo, 0.1)
        self.assert_blocks(world.run_stop(self.repo))

    @slow
    @POSIX_ONLY
    def test_kill_leaves_an_unparseable_tail_in_the_log(self) -> None:
        self.trusted_clean_pass()
        log = self.repo / ".topdown" / "events.jsonl"
        with log.open("a", encoding="utf-8") as handle:
            handle.write('{"event": "stop", "outcome": "pass", "trunc')
        self.assert_blocks(world.run_stop(self.repo))
        self.assert_blocks(world.run_edit(self.repo))


@POSIX_ONLY
class ConfigRaceTests(ChaosCase):
    """The config changes at the hook's first git call (once)."""

    def raced(self, change: str) -> dict[str, world.Result]:
        shim = world.install_shim(self.root)
        config = str(self.repo / "topdown.toml")
        marker = str(self.root / "marker")
        env = world.shim_env(shim, CHAOS_MUTATE=f"{config}={change}", CHAOS_MARKER=marker)
        stop = world.run_stop(self.repo, env)
        (self.root / "marker").unlink(missing_ok=True)
        (self.repo / "topdown.toml").write_text(world.CONFIG, encoding="utf-8")
        edit = world.run_edit(self.repo, env)
        return {"stop": stop, "edit": edit}

    def test_smoke_config_deleted_mid_run(self) -> None:
        results = self.raced("<delete>")
        self.assert_rule_holds(list(results.values()))
        self.assertEqual(results["stop"].code, 2, results["stop"].text)

    @slow
    def test_config_loosened_mid_run(self) -> None:
        results = self.raced(LOOSENED)
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["stop"])

    @slow
    def test_config_corrupted_mid_run(self) -> None:
        results = self.raced("[[[ not toml|N|")
        self.assert_rule_holds(list(results.values()))
        self.assertEqual(results["stop"].code, 2, results["stop"].text)

    @slow
    def test_config_deleted_mid_run_edit_hook(self) -> None:
        results = self.raced("<delete>")
        self.assertNotIn("Traceback", results["edit"].text)
        self.assertIn(results["edit"].code, (0, 2))


# Not testable deterministically: a change between the hook reading the file and reading it
# again inside one Python process (no seam between the two reads runs foreign code). The shim
# above lands the change at the first git call, which is the earliest foreign-code seam.
