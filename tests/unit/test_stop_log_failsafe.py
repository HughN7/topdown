"""Stop never exits 0 where a11c5f0 exited 2, whatever state the event log is in.

Measured on a11c5f0 (an ignored file the edit hook blocked, so only the log remembers it):
hostile line (first, last, deep object, several) 2; chmod 000 2; symlink to the log 2; deleted,
truncated, forged clear stop, directory in place of the log 0; FIFO hangs in old and new alike
(not run here: it only waits for the timeout).
"""

from __future__ import annotations

import json
import os
import shutil

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.event_log import LOG_DIR, LOG_FILE
from topdown.shell.trust import write_trust

NESTED = "def first(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
BLOCKED = 2
OLD_EXIT = {
    "hostile_last": 2,
    "hostile_first": 2,
    "deep_object": 2,
    "several": 2,
    "chmod000": 2,
    "symlink": 2,
    "deleted": 0,
    "truncated": 0,
    "forged_clear": 0,
    "directory": 0,
}


class LogFailsafeTests(GitRepoCase):
    def _prepare(self) -> tuple[str, str]:
        self.write(".gitignore", "scratch.py\n.topdown/\n")
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = false\n")
        self.write("a.py", "def f(a: int) -> int:\n    return a\n")
        self.commit_all()
        write_trust(self.root)
        scratch = self.write("scratch.py", NESTED)
        self.hook(scratch)
        log = self.root / LOG_DIR / LOG_FILE
        return str(log), log.read_text(encoding="utf-8")

    def _damage(self, name: str, path: str, good: str) -> None:
        log = self.root / LOG_DIR / LOG_FILE
        bad = "[" * 200000 + "\n"
        deep = '{"a":' * 100000 + "\n"
        clear = {"ts": "2999-01-01T00:00:00+00:00", "event": "stop", "outcome": "clean"}
        clear["session"] = "s1"
        text = {
            "hostile_last": good + bad,
            "hostile_first": bad + good,
            "deep_object": good + deep,
            "several": bad + good + bad + deep,
            "truncated": good[: len(good) // 2],
            "forged_clear": good + json.dumps(clear) + "\n",
        }
        if name in text:
            log.write_text(text[name], encoding="utf-8")
        elif name == "deleted":
            log.unlink()
        elif name == "chmod000":
            if os.geteuid() == 0:
                self.skipTest("root reads a chmod 000 file, so it cannot be made unreadable")
            log.chmod(0)
            self.addCleanup(log.chmod, 0o600)
        elif name == "directory":
            log.unlink()
            log.mkdir()
        elif name == "symlink":
            target = self.root / "real.jsonl"
            shutil.move(path, target)
            log.symlink_to(target)

    def test_no_state_exits_0_where_the_old_stop_exited_2(self) -> None:
        for name, old in OLD_EXIT.items():
            with self.subTest(name=name):
                self.setUp()
                path, good = self._prepare()
                self._damage(name, path, good)
                result = self.stop(session_id="s1")
                self.assertGreaterEqual(result.returncode, old, result.stderr[-200:])
