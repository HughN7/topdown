"""Stop: a hostile `events.jsonl` is no memory; the full text prints and nothing crashes."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.config import TopdownConfig
from topdown.shell import stop_check
from topdown.shell.event_log import LOG_DIR, LOG_FILE, read_events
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

    def test_a_hostile_line_anywhere_skips_only_that_line(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        good = log.read_text(encoding="utf-8")
        for name, line in HOSTILE.items():
            for where, body in (
                ("first", line + "\n" + good),
                ("last", good + line + "\n"),
                ("middle", good + line + "\n" + good),
                ("several", line + "\n" + good + line + "\n" + line + "\n"),
            ):
                with self.subTest(name=name, where=where):
                    log.write_text(body, encoding="utf-8")
                    again = self.stop(session_id="s1")
                    self.assertEqual(again.returncode, 2, again.stderr[-300:])
                    self.assertNotIn("Traceback", again.stderr)
                    self.assertIn("b.py:2", again.stderr)

    def test_the_log_remembers_a_blocked_edit_through_a_hostile_line(self) -> None:
        self.write(".gitignore", "scratch.py\n.topdown/\n")
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.write("a.py", "def f(a: int) -> int:\n    return a\n")
        self.commit_all()
        write_trust(self.root)
        scratch = self.write("scratch.py", NESTED_TWO)
        self.hook(scratch)
        log = self.root / LOG_DIR / LOG_FILE
        log.write_text(log.read_text(encoding="utf-8") + "[" * 200000 + "\n", encoding="utf-8")
        again = self.stop(session_id="")
        self.assertEqual(again.returncode, 2, again.stderr[-300:])
        self.assertIn("scratch.py", again.stderr)

    def test_hostile_log_with_stop_hook_active_does_not_crash(self) -> None:
        log = self._start()
        self.stop(session_id="s1")
        log.write_text(HOSTILE["brackets"] + "\n", encoding="utf-8")
        guard = self.stop(session_id="s1", stop_hook_active=True)
        self.assertEqual(guard.returncode, 0, guard.stderr[-300:])
        self.assertIn("2 block finding(s) remain", guard.stdout)
        self.assertNotIn(NO_CRASH, guard.stdout.lower())

    def test_memory_error_reading_the_log_is_no_repeat_memory(self) -> None:
        self._start()
        self.stop(session_id="s1")
        with mock.patch.object(Path, "read_text", side_effect=MemoryError):
            memory = stop_check._memory(TopdownConfig(), self.root, "s1")
            self.assertIsNone(memory.events)
            with self.assertRaises(OSError):  # callers that must fail closed see it
                read_events(self.root)

    def test_memory_error_while_parsing_a_line_skips_that_line(self) -> None:
        self._start()
        self.stop(session_id="s1")
        with mock.patch("topdown.shell.event_log.json.loads", side_effect=MemoryError):
            events, skipped = read_events(self.root)
        self.assertEqual(events, ())
        self.assertGreater(skipped, 0)
