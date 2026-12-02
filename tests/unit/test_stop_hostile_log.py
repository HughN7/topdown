"""Stop: a hostile `events.jsonl` is no memory; the full text prints and nothing crashes."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config import TopdownConfig
from topdown.shell import stop_check
from topdown.shell.event_log import LOG_DIR, LOG_FILE, read_events
from topdown.shell.stop_crash import last_crash
from topdown.shell.trust import write_trust

NESTED_TWO = (
    "def first(a: int) -> int:\n    return (1 if a else 2) if a else 3\n\n\n"
    "def second(a: int) -> int:\n    return (4 if a else 5) if a else 6\n"
)
HOSTILE = {
    "brackets": "[" * 200000,
    "braces": '{"a":' * 100000,
    "deep_event": '{"event":"stop","session":"s1","x":' + "[" * 50000,
}
NO_CRASH = "internal"


class HostileLogTests(GitRepoCase):
    def _start(self) -> Path:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.write("a.py", "def f(a: int) -> int:\n    return a\n")
        self.commit_all()
        write_trust(self.root)
        self.write("b.py", NESTED_TWO)
        return self.root / LOG_DIR / LOG_FILE

    def test_hostile_lines_never_crash_and_print_full_text(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        good = log.read_text(encoding="utf-8")
        for name, line in HOSTILE.items():
            with self.subTest(name=name):
                log.write_text(good + line + "\n", encoding="utf-8")
                again = self.stop(session_id="s1")
                self.assertEqual(again.returncode, 2, again.stderr[-300:])
                self.assertNotIn(NO_CRASH, again.stderr.lower())
                self.assertNotIn("Traceback", again.stderr)
                self.assertIn("block b.py:2:", again.stderr)
                self.assertNotIn("same 2 findings", again.stderr)

    def test_hostile_log_with_stop_hook_active_does_not_crash(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        log.write_text(HOSTILE["brackets"] + "\n", encoding="utf-8")
        guard = self.stop(session_id="s1", stop_hook_active=True)
        self.assertEqual(guard.returncode, 0, guard.stderr[-300:])
        self.assertIn("2 block finding(s) remain", guard.stdout)
        self.assertNotIn(NO_CRASH, guard.stdout.lower())

    def test_a_hostile_line_makes_the_whole_log_unread(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        good = log.read_text(encoding="utf-8")
        log.write_text(HOSTILE["brackets"] + "\n" + good, encoding="utf-8")
        with self.assertRaises(ValueError):
            read_events(self.root)

    def test_memory_error_reading_the_log_is_no_memory(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        self.assertTrue(log.is_file())
        config = TopdownConfig()
        with mock.patch.object(Path, "read_text", side_effect=MemoryError):
            memory = stop_check._memory(config, self.root, "s1")
            self.assertIsNone(memory.events)
            self.assertIsNone(last_crash(self.root))

    def test_memory_error_while_parsing_a_line_is_unread(self) -> None:
        self._start()
        self.stop(session_id="s1")
        with mock.patch("topdown.shell.event_log.json.loads", side_effect=MemoryError):
            with self.assertRaises(ValueError):
                read_events(self.root)
