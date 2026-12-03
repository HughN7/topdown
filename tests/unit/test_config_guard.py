"""The shared config write guard: `config set/enable/disable/reset` change one key or nothing."""

from __future__ import annotations

import contextlib
import io
import math
import os
import stat
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.test_setup_config_edits import AWKWARD_SHAPES
from topdown.core.config import mutate_rule_config
from topdown.shell.config_cmd import edit_config

ACTIONS = (
    ("set", "pure_dirs", "core"),
    ("set", "max_complexity", "9"),
    ("set", "CANON-05", "off"),
    ("enable", "CANON-05", None),
    ("disable", "CANON-05", None),
    ("reset", "CANON-05", None),
)


def run_edit(path: Path, action: str, key: str, value: str | None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = edit_config(action, key, value, config_path=path)
    return code, out.getvalue(), err.getvalue()


class _Folder(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "topdown.toml"

    def write(self, data: bytes) -> None:
        self.path.write_bytes(data)


class RefusalTests(_Folder):
    def test_duplicate_boundaries_set_pure_dirs_refused(self) -> None:
        text = '[boundaries]\nshell_dirs = ["s"]\n[boundaries.pure_dirs]\nx = 1\n'
        self.write(text.encode())
        code, _out, err = run_edit(self.path, "set", "pure_dirs", "core")
        self.assertEqual(code, 2)
        self.assertEqual(self.path.read_bytes(), text.encode())
        self.assertIn("pure_dirs", err)

    def test_array_of_tables_holding_the_key_is_refused_not_overwritten(self) -> None:
        text = (
            '[[boundaries]]\nname = "a"\npure_dirs = ["core"]\n\n'
            '[[boundaries]]\nname = "b"\npure_dirs = ["shell"]\n'
        )
        self.write(text.encode())
        code, out, err = run_edit(self.path, "set", "pure_dirs", "shell")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.path.read_bytes(), text.encode())
        self.assertIn("pure_dirs", err)

    def test_multiline_string_with_table_header_refused(self) -> None:
        text = '[rules]\nnote = """\n[boundaries]\n"""\n'
        self.write(text.encode())
        code, _out, err = run_edit(self.path, "set", "pure_dirs", "core")
        self.assertEqual(code, 2)
        self.assertEqual(self.path.read_bytes(), text.encode())
        self.assertIn("pure_dirs", err)

    def test_refusal_exits_2_file_byte_identical_names_key(self) -> None:
        text = 'x = """\n[rules]\n"CANON-05" = false\n"""\n'
        self.write(text.encode())
        code, out, err = run_edit(self.path, "disable", "CANON-05", None)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.path.read_bytes(), text.encode())
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("CANON-05", err)
        self.assertIn("by hand", err)

    def test_mixed_line_endings_refused_unchanged(self) -> None:
        text = b'[rules]\r\n"CANON-05" = false\n'
        self.write(text)
        code, _out, err = run_edit(self.path, "reset", "CANON-05", None)
        self.assertEqual(code, 2)
        self.assertEqual(self.path.read_bytes(), text)
        self.assertIn("CANON-05", err)


class ByteKeepingTests(_Folder):
    def test_crlf_bytes_unchanged_outside_edited_line(self) -> None:
        self.write(b"# note\r\n[thresholds]\r\nmax_complexity = 15\r\n")
        code, _out, _err = run_edit(self.path, "set", "max_complexity", "9")
        self.assertEqual(code, 0)
        self.assertEqual(
            self.path.read_bytes(), b"# note\r\n[thresholds]\r\nmax_complexity = 9\r\n"
        )

    def test_inline_comment_and_final_newline_kept(self) -> None:
        self.write(b'[boundaries]\nshell_dirs = ["a"]  # keep\n\n[thresholds]\nmax_complexity = 15')
        code, _out, _err = run_edit(self.path, "set", "pure_dirs", "core")
        self.assertEqual(code, 0)
        data = self.path.read_bytes()
        self.assertIn(b'shell_dirs = ["a"]  # keep', data)
        self.assertTrue(data.endswith(b"max_complexity = 15"))
        self.assertEqual(tomllib.loads(data.decode())["boundaries"]["pure_dirs"], ["core"])

    def test_reset_rule_may_drop_its_own_children(self) -> None:
        text = '[rules]\n"CANON-05" = "warn"\n"CANON-05/complexity" = "off"\n"LLM-03" = false\n'
        out, err = mutate_rule_config(text, action="reset", key="CANON-05")
        self.assertIsNone(err)
        self.assertEqual(tomllib.loads(out or ""), {"rules": {"LLM-03": False}})


class EveryShapeTests(_Folder):
    def test_every_shape_every_action_changes_only_intended_key_or_nothing(self) -> None:
        for shape, text, _edits, _expected in AWKWARD_SHAPES:
            for action, key, value in ACTIONS:
                with self.subTest(shape=shape, action=action, key=key):
                    raw = text.encode()
                    self.write(raw)
                    code, _out, _err = run_edit(self.path, action, key, value)
                    after = self.path.read_bytes()
                    if code != 0:
                        self.assertEqual(after, raw)
                        continue
                    self.assertEqual(
                        _outside(tomllib.loads(after.decode()), action, key),
                        _outside(_load(text), action, key),
                    )


def _load(text: str) -> dict[str, object]:
    return tomllib.loads(text.replace("\r\n", "\n"))


def _outside(parsed: dict[str, object], action: str, key: str) -> dict[str, object]:
    """The parsed file without the key an action may touch (and the rule's own children)."""
    pruned: dict[str, object] = {}
    for name, found in parsed.items():
        if not isinstance(found, dict):
            pruned[name] = found
            continue
        kept = {n: v for n, v in found.items() if n != key and not n.startswith(f"{key}/")}
        if kept:  # Why: an emptied or newly made table is the edit's own doing
            pruned[name] = kept
    return pruned


class WriteBehaviourTests(_Folder):
    def test_readonly_file_symlink_interrupted_write_behave_as_setup(self) -> None:
        original = b"[thresholds]\nmax_complexity = 15\n"
        self.write(original)
        os.chmod(self.path, 0o444)
        if os.access(self.path, os.W_OK):  # running as root: chmod does not bind
            os.chmod(self.path, 0o644)
        else:
            code, _out, err = run_edit(self.path, "set", "max_complexity", "9")
            self.assertEqual(code, 2)
            self.assertIn("read-only", err)
            self.assertEqual(self.path.read_bytes(), original)
            os.chmod(self.path, 0o644)
        real = self.path.with_name("real.toml")
        real.write_bytes(original)
        self.path.unlink()
        self.path.symlink_to(real)
        code, _out, _err = run_edit(self.path, "set", "max_complexity", "9")
        self.assertEqual(code, 0)
        self.assertTrue(self.path.is_symlink())
        self.assertIn(b"max_complexity = 9", real.read_bytes())
        before = real.read_bytes()
        with mock.patch("os.replace", side_effect=OSError(5, "boom")):
            code, _out, err = run_edit(self.path, "set", "max_complexity", "3")
        self.assertEqual(code, 2)
        self.assertEqual(real.read_bytes(), before)
        self.assertEqual(
            sorted(p.name for p in real.parent.iterdir()), ["real.toml", "topdown.toml"]
        )


if __name__ == "__main__":
    unittest.main()


class NanAndModeTests(_Folder):
    def test_set_on_a_file_holding_nan_writes_the_key(self) -> None:
        self.write(b"[extra]\nscore = nan\n\n[thresholds]\nmax_complexity = 15\n")
        code, _out, err = run_edit(self.path, "set", "max_complexity", "9")
        self.assertEqual(code, 0, err)
        parsed = tomllib.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(parsed["thresholds"]["max_complexity"], 9)
        self.assertTrue(math.isnan(parsed["extra"]["score"]))

    def test_enable_and_reset_on_a_file_holding_nan_write_the_key(self) -> None:
        self.write(b'[extra]\nscore = nan\n\n[rules]\n"CANON-05" = false\n')
        code, _out, err = run_edit(self.path, "enable", "CANON-05", None)
        self.assertEqual(code, 0, err)
        self.assertTrue(tomllib.loads(self.path.read_text(encoding="utf-8"))["rules"]["CANON-05"])
        code, _out, err = run_edit(self.path, "reset", "CANON-05", None)
        self.assertEqual(code, 0, err)
        self.assertNotIn(
            "CANON-05", tomllib.loads(self.path.read_text(encoding="utf-8")).get("rules", {})
        )

    def test_config_set_keeps_the_file_mode(self) -> None:
        for mode in (0o600, 0o755):
            with self.subTest(mode=oct(mode)):
                self.write(b"[thresholds]\nmax_complexity = 15\n")
                os.chmod(self.path, mode)
                code, _out, err = run_edit(self.path, "set", "max_complexity", "9")
                self.assertEqual(code, 0, err)
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), mode)


class SameValueTests(unittest.TestCase):
    def test_nan_matches_nan_but_type_changes_still_differ(self) -> None:
        from topdown.core.config_guard import Expectation, guard_reason

        nothing = Expectation(None, frozenset(), ())
        self.assertIsNone(guard_reason("a = nan\n", "a = nan\n", nothing))
        self.assertIsNotNone(guard_reason("a = 1\n", "a = 1.0\n", nothing))
        self.assertIsNotNone(guard_reason("a = 1\n", "a = true\n", nothing))
        self.assertIsNotNone(guard_reason("a = nan\n", "a = 1.0\n", nothing))
