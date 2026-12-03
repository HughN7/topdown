"""Interactive setup on a real terminal (pty): new config, untouched existing config, one change."""

from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

PROMPTS = (
    ("Select pure_dirs", "\n"),
    ("Select shell_dirs", "\n"),
    ("Require every source dir", "\n"),
    ("tier-tag", "\n"),
    ("Order direction", "\n"),
    ("loop", "\n"),
    ("Change any other setting", "\n"),
)
HARNESS = (
    ("Select harnesses", "\n"),
    ("installation scope", "\n"),
    ("PostToolUse hooks", "\n"),
    ("Install Topdown skills", "\n"),
)
EXISTING = tuple(item for item in PROMPTS if item[0] != "Require every source dir")
COMMENTED = b"# keep me\nexclude_dirs = []  # trailing\n\n[thresholds]\nmax_complexity = 15  # c\n"
TIMEOUT = 90.0


def pick_second(seen: str) -> str:
    """Second choice of a select prompt: arrow-down on questionary, the number 2 on stdlib input."""
    return "\x1b[B\n" if "arrow keys" in seen else "2\n"


def drive(
    argv: list[str], env: dict[str, str], script: tuple[tuple[str, object], ...], cols: int
) -> tuple[int, str]:
    """Run argv on a pty of the given width; send each reply after its needle appears."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, cols, 0, 0))
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, close_fds=True)
    os.close(slave)
    seen, cursor, cursor_before, step = "", 0, 0, 0
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            seen += chunk.decode("utf-8", "replace")
        if step < len(script) and script[step][0] in seen[cursor:]:
            cursor_before, cursor = cursor, len(seen)
            reply = script[step][1]
            reply = reply(seen[cursor_before:]) if callable(reply) else reply
            os.write(master, str(reply).encode())
            step += 1
        elif proc.poll() is not None and not ready:
            break
    else:
        proc.kill()
    code = proc.wait(timeout=10)
    os.close(master)
    return code, seen


class PtyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "repo"
        for name in ("core", "adapters"):
            (self.root / name).mkdir(parents=True)
        self.env = {
            **os.environ,
            "HOME": str(base / "home"),
            "TERM": "xterm",
            "NO_COLOR": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        (base / "home").mkdir()
        self.toml = self.root / "topdown.toml"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def setup(self, script: tuple[tuple[str, object], ...], cols: int = 100) -> tuple[int, str]:
        argv = [sys.executable, "-m", "topdown", "setup", str(self.root)]
        return drive(argv, self.env, (*HARNESS, *script), cols)

    def test_new_config_full_run(self) -> None:
        code, out = self.setup(PROMPTS)
        self.assertEqual(code, 0, out)
        text = self.toml.read_text(encoding="utf-8")
        for expected in (
            'pure_dirs = ["core"]',
            'shell_dirs = ["adapters"]',
            'order = "callers-first"',
        ):
            self.assertIn(expected, text)
        self.assertIn("Changed topdown.toml", out)

    def test_existing_config_all_enter_is_byte_identical(self) -> None:
        self.toml.write_bytes(COMMENTED)
        code, out = self.setup(EXISTING)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.toml.read_bytes(), COMMENTED)

    def test_existing_config_with_one_change(self) -> None:
        self.toml.write_bytes(COMMENTED)
        changed = tuple((n, pick_second if n == "Order direction" else r) for n, r in EXISTING)
        code, out = self.setup(changed)
        self.assertEqual(code, 0, out)
        after = self.toml.read_text(encoding="utf-8")
        self.assertIn('order = "callees-first"', after)
        self.assertIn("# keep me", after)
        self.assertIn("max_complexity = 15  # c", after)

    def test_sixty_column_terminal_gives_the_same_result(self) -> None:
        self.toml.write_bytes(COMMENTED)
        changed = tuple((n, pick_second if n == "Order direction" else r) for n, r in EXISTING)
        code, out = self.setup(changed, cols=60)
        self.assertEqual(code, 0, out)
        self.assertIn('order = "callees-first"', self.toml.read_text(encoding="utf-8"))
        self.assertIn("Select pure_dirs", out)


if __name__ == "__main__":
    unittest.main()
