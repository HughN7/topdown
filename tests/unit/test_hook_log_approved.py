"""[hook] log comes from the approved config (Wave 9 FB2, audit finding 2).

An unapproved `log = false` on disk must not switch the event log off: the edit hook still writes
its event and Stop still re-judges the blocked edit. When the approved config really has the log
off, Stop says so in one named line instead of passing silently.
"""

from __future__ import annotations

import json

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.event_log import read_events
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
LOG_OFF = "\n[hook]\nlog = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
LOG_OFF_TEXT = "cannot recheck edits blocked this session, because the hook log is off"


class HookLogApprovedTests(GitRepoCase):
    def _start(self, toml: str) -> None:
        self.write("topdown.toml", toml)
        self.write("a.py", CLEAN)
        self.write(".gitignore", "ignored/\n")
        self.commit_all()
        write_trust(self.root)

    def test_unapproved_log_off_still_logs_the_blocked_edit(self) -> None:
        self._start(T)
        self.write("topdown.toml", T + LOG_OFF)  # on disk only: not approved by `topdown trust`
        bad = self.write("ignored/bad.py", NESTED)
        code, _, err = self.hook(bad)
        self.assertEqual(code, 2, err)
        self.assertEqual([row["outcome"] for row in read_events(self.root)[0]], ["blocked"])

    def test_unapproved_log_off_stop_still_blocks_the_blocked_edit(self) -> None:
        self._start(T)
        self.write("topdown.toml", T + LOG_OFF)
        bad = self.write("ignored/bad.py", NESTED)
        self.assertEqual(self.hook(bad)[0], 2)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("nested-ternary", result.stderr)
        self.assertNotIn(LOG_OFF_TEXT, result.stderr)

    def test_disk_log_on_keeps_logging_when_the_approved_config_turns_it_off(self) -> None:
        self._start(T + LOG_OFF)
        self.write("topdown.toml", T)  # disk says on: the stricter value wins
        bad = self.write("ignored/bad.py", NESTED)
        self.assertEqual(self.hook(bad)[0], 2)
        self.assertEqual(len(read_events(self.root)[0]), 1)

    def test_approved_log_off_writes_nothing_and_stop_names_it(self) -> None:
        self._start(T + LOG_OFF)
        bad = self.write("ignored/bad.py", NESTED)
        self.assertEqual(self.hook(bad)[0], 2)
        self.assertEqual(read_events(self.root)[0], ())
        result = self.stop()
        self.assertEqual(result.returncode, 0)
        message = json.loads(result.stdout)["systemMessage"]
        self.assertEqual(message.count(LOG_OFF_TEXT), 1)

    def test_approved_log_off_line_also_prints_when_stop_blocks(self) -> None:
        self._start(T + LOG_OFF)
        self.write("a.py", NESTED)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(LOG_OFF_TEXT, result.stderr)

    def test_default_log_prints_no_log_line(self) -> None:
        self._start(T)
        self.write("a.py", NESTED)
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(LOG_OFF_TEXT, result.stderr + result.stdout)
