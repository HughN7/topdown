"""Duplicate-pass cache: a warm Stop equals a cold one, any changed file misses, junk is ignored."""

from __future__ import annotations

import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.models import Violation
from topdown.shell import duplicate_cache, stop_judge
from topdown.shell.duplicate_cache import DUPLICATES_PATH, load_duplicates, save_duplicates
from topdown.shell.event_log import LOG_DIR
from topdown.shell.stop_check import run_stop_check
from topdown.shell.stop_report import STATE_FILE

SIX = (
    "def {name}({arg}):\n    first = {arg} + 1\n    second = first * 2\n"
    "    third = second - 3\n    fourth = third + first\n    fifth = fourth - second\n"
    "    return fifth\n"
)
OTHER = "def {name}({arg}):\n    return {arg} * 2\n"
FINDING = Violation("b.py", 1, "LLM-08", "identical in shape", category="duplicate-function")
RECOMPUTE = "topdown.shell.stop_judge.fresh_duplicates"


class DuplicateCacheTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", "require_tier_tags = false\n")
        self.write("a.py", SIX.format(name="alpha", arg="value"))
        self.write("c.py", OTHER.format(name="gamma", arg="item"))
        self.commit_all("base")
        self.write("b.py", SIX.format(name="beta", arg="other"))

    def _stop(self) -> str:
        out, err = StringIO(), StringIO()
        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": False})
        with redirect_stdout(out), redirect_stderr(err):
            run_stop_check(payload)
        return out.getvalue() + err.getvalue()

    def _recomputes(self) -> tuple[str, int]:
        real = stop_judge.fresh_duplicates
        with mock.patch(RECOMPUTE, side_effect=real) as spy:
            text = self._findings(self._stop())
        return text, spy.call_count

    def _findings(self, text: str) -> str:
        """The LLM-08 lines of a Stop (JSON message on stdout, or block text on stderr)."""
        raw = text.strip()
        message = json.loads(raw)["systemMessage"] if raw.startswith("{") else raw
        return "\n".join(line for line in message.splitlines() if "LLM-08" in line)

    def _cache_path(self):
        return self.root.joinpath(*DUPLICATES_PATH)

    def _clear_stop_state(self) -> None:
        # Clear exit-0 warning dedup state so the next Stop prints full warning lines.
        (self.root / LOG_DIR / STATE_FILE).unlink(missing_ok=True)

    def test_warm_stop_equals_cold_stop_and_skips_the_pass(self) -> None:
        cold, cold_calls = self._recomputes()
        self._clear_stop_state()
        warm, warm_calls = self._recomputes()
        self.assertIn("duplicate-function", cold)
        self.assertGreater(cold_calls, 0)
        self.assertEqual(warm, cold)
        self.assertEqual(warm_calls, 0)

    def _commit_edit(self, rel: str, text: str) -> None:
        """An edit already committed, so the file is not a changed one against HEAD."""
        self.write(rel, text)
        self.git("add", rel)
        self.git("commit", "-q", "-m", f"edit {rel}")

    def test_editing_any_file_of_the_group_invalidates_it(self) -> None:
        self._recomputes()
        self._commit_edit("c.py", OTHER.format(name="gamma", arg="item") + "\nLIMIT = 3\n")
        _text, calls = self._recomputes()
        self.assertGreater(calls, 0)

    def test_an_edit_git_does_not_report_still_invalidates_it(self) -> None:
        self._recomputes()
        self.git("update-index", "--assume-unchanged", "c.py")
        self.write("c.py", OTHER.format(name="gamma", arg="item") + "\nLIMIT = 3\n")
        _text, calls = self._recomputes()
        self.assertGreater(calls, 0)

    def test_editing_a_partner_drops_the_finding_a_stale_entry_would_keep(self) -> None:
        cold, _calls = self._recomputes()
        self.assertIn("duplicate-function", cold)
        self._commit_edit("a.py", OTHER.format(name="alpha", arg="value"))
        text, calls = self._recomputes()
        self.assertGreater(calls, 0)
        self.assertNotIn("duplicate-function", text)

    def test_a_changed_config_invalidates_it(self) -> None:
        self._recomputes()
        self.write("topdown.toml", "require_tier_tags = false\nmax_function_lines = 55\n")
        _text, calls = self._recomputes()
        self.assertGreater(calls, 0)

    def test_corrupt_cache_is_ignored_and_rewritten(self) -> None:
        cold, _calls = self._recomputes()
        for junk in (b"", b"\xff\xfe", b"[1, 2]", b'{"format": 1}', b"[" * 5000):
            self._clear_stop_state()
            self._cache_path().write_bytes(junk)
            text, calls = self._recomputes()
            self.assertEqual(text, cold)
            self.assertGreater(calls, 0)
            self.assertIsNotNone(load_duplicates(self.root, ".", self._key()))

    def _key(self) -> str:
        entry = json.loads(self._cache_path().read_text(encoding="utf-8"))["groups"]["."]
        return str(entry["key"])

    def test_a_forged_finding_shape_is_a_miss(self) -> None:
        self._recomputes()
        body = json.loads(self._cache_path().read_text(encoding="utf-8"))
        key = self._key()
        for row in ({"path": 3}, {"level": "off"}, {"bogus": 1}, "text", {"line": "x"}):
            body["groups"]["."]["found"] = [row]
            self._cache_path().write_text(json.dumps(body), encoding="utf-8")
            self.assertIsNone(load_duplicates(self.root, ".", key))

    def test_save_then_load_round_trips_and_other_keys_miss(self) -> None:
        self.assertIsNone(save_duplicates(self.root, ".", "k1", (FINDING,)))
        self.assertEqual(load_duplicates(self.root, ".", "k1"), (FINDING,))
        self.assertIsNone(load_duplicates(self.root, ".", "k2"))
        self.assertIsNone(load_duplicates(self.root, "sub", "k1"))

    def test_an_unfinished_pass_is_never_stored(self) -> None:
        with mock.patch("topdown.shell.stop_judge.STOP_BUDGET_S", 0.0):
            self._stop()
        self.assertFalse(self._cache_path().exists())

    def test_the_key_names_the_base_and_the_changed_set(self) -> None:
        session_stub = mock.Mock()
        session_stub.targets.files = ()
        session_stub.parsed = ()
        session_stub.config = mock.sentinel.config
        base = stop_judge.BaseRef("HEAD", "head")
        with (
            mock.patch.object(duplicate_cache, "resolve_commit", side_effect=["c1", "c2", "c1"]),
            mock.patch.object(duplicate_cache, "file_keys", return_value={}),
            mock.patch.object(duplicate_cache, "outcome_key", side_effect=lambda *args: repr(args)),
        ):
            first = duplicate_cache.duplicates_key(
                self.root, session_stub, changed=[], approved=mock.sentinel.approved, base=base
            )
            second = duplicate_cache.duplicates_key(
                self.root, session_stub, changed=[], approved=mock.sentinel.approved, base=base
            )
            third = duplicate_cache.duplicates_key(
                self.root,
                session_stub,
                changed=[self.root / "a.py"],
                approved=mock.sentinel.approved,
                base=base,
            )
        self.assertNotEqual(first, second)  # another base commit
        with (
            mock.patch.object(duplicate_cache, "resolve_commit", return_value="c1"),
            mock.patch.object(duplicate_cache, "file_keys", return_value={self.root / "a.py": "x"}),
            mock.patch.object(duplicate_cache, "outcome_key", side_effect=lambda *args: repr(args)),
        ):
            fourth = duplicate_cache.duplicates_key(
                self.root, session_stub, changed=[], approved=mock.sentinel.approved, base=base
            )
        self.assertNotEqual(first, fourth)  # another file key
        self.assertNotEqual(first, third)  # another changed set
