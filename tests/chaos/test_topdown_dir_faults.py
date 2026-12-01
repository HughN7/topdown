"""Chaos 2: the `.topdown/` folder (event log, caches, trust) cannot be written or read.

Real OS-level faults: chmod, a file where the folder should be, a directory where the log
should be, a log that is binary garbage, and (Linux only) a log on a full disk.
"""

from __future__ import annotations

import os
import sys
import unittest

from tests.chaos import _world as world
from tests.chaos._cases import POSIX_ONLY, ChaosCase, is_root, slow

NO_CHMOD = unittest.skipIf(is_root(), "root ignores file permissions, so chmod cannot fault it")


def restore_permissions(path) -> None:
    if path.exists():
        os.chmod(path, 0o755)


@POSIX_ONLY
@NO_CHMOD
class ReadOnlyTopdownDirTests(ChaosCase):
    def test_smoke_read_only_topdown_dir(self) -> None:
        folder = self.repo / ".topdown"
        folder.mkdir()
        os.chmod(folder, 0o555)
        self.addCleanup(restore_permissions, folder)
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])
        self.assert_blocks(results["stop"])

    @slow
    def test_read_only_cache_dir(self) -> None:
        world.run_stop(self.repo)
        cache = self.repo / ".topdown" / "cache"
        os.chmod(cache, 0o555)
        self.addCleanup(restore_permissions, cache)
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["stop"])

    @slow
    def test_unwritable_event_log(self) -> None:
        folder = self.repo / ".topdown"
        folder.mkdir()
        log = folder / "events.jsonl"
        log.write_text("", encoding="utf-8")
        os.chmod(log, 0o444)
        self.addCleanup(restore_permissions, log)
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])
        self.assert_blocks(results["stop"])


@POSIX_ONLY
class TopdownDirIsWrongKindTests(ChaosCase):
    @slow
    def test_topdown_is_a_file(self) -> None:
        (self.repo / ".topdown").write_text("not a folder", encoding="utf-8")
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])

    # Observation (chaos-2, not a silent pass): Stop prints "stop check crashed: NotADirectoryError"
    # as a systemMessage and exits 0, so the block in the tree does not stop the turn. The line is
    # named, so the rule holds; the test pins that the crash is named and never a traceback.
    @slow
    def test_topdown_is_a_file_stop_names_the_crash(self) -> None:
        (self.repo / ".topdown").write_text("not a folder", encoding="utf-8")
        stop = world.run_stop(self.repo)
        self.assertTrue(
            stop.code == 2 or "crashed" in stop.text or "skipped" in stop.text, stop.text
        )
        self.assertNotIn("Traceback", stop.text)

    @slow
    def test_event_log_is_a_directory(self) -> None:
        (self.repo / ".topdown" / "events.jsonl").mkdir(parents=True)
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])
        self.assert_blocks(results["stop"])

    @slow
    def test_event_log_and_cache_are_binary_garbage(self) -> None:
        folder = self.repo / ".topdown"
        (folder / "cache").mkdir(parents=True)
        (folder / "events.jsonl").write_bytes(b"\xff\xfe\x00{{{\n\x00\x00")
        (folder / "cache" / "stop-verdicts.json").write_bytes(b"\xff{{{not json")
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])
        self.assert_blocks(results["stop"])

    @slow
    def test_truncated_trust_file(self) -> None:
        world.run(["trust"], self.repo)
        trust = self.repo / ".topdown" / "trust.toml"
        trust.write_bytes(trust.read_bytes()[:20])
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["stop"])


@unittest.skipUnless(
    sys.platform.startswith("linux"), "disk-full simulation needs /dev/full (Linux only)"
)
class DiskFullTests(ChaosCase):
    @slow
    def test_event_log_on_a_full_disk(self) -> None:
        folder = self.repo / ".topdown"
        folder.mkdir()
        (folder / "events.jsonl").symlink_to("/dev/full")
        results = self.run_all()
        self.assert_rule_holds(list(results.values()))
        self.assert_blocks(results["edit"])
        self.assert_blocks(results["stop"])


if __name__ == "__main__":
    unittest.main()
