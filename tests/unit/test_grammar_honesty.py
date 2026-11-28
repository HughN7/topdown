"""Grammar honesty: provenance in doctor and check --json, the ABI gate, the hook, and --prefetch.

Every test that would reach the language pack patches `parser_loader._pack_language`, so the suite
never downloads a grammar.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tree_sitter
import tree_sitter_python
from tree_sitter import Language

from topdown.core.ir import parser_loader
from topdown.shell.cli import main_entry
from topdown.shell.hook import run_hook_payload

PY_SOURCE = "def total(count: int) -> int:\n    return count\n"


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main_entry(list(argv))
    return code, out.getvalue(), err.getvalue()


def _pack_stand_in() -> Language:
    """A real Language standing in for the pack's download (no network)."""
    return Language(tree_sitter_python.language())


def _missing_pack(lang_name: str) -> Language:
    raise RuntimeError(f"offline: cannot fetch {lang_name}")


class GrammarInfoTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_grammar_info_python_wheel(self) -> None:
        info = parser_loader.grammar_info("python")
        self.assertEqual(info.source, "wheel")
        self.assertIsNone(info.error)
        self.assertNotEqual(info.version, "unknown")
        self.assertIsNotNone(info.abi)

    def test_abi_mismatch_message(self) -> None:
        with mock.patch.object(parser_loader, "_language_abi", return_value=99):
            parser, error = parser_loader.get_language_parser("python")
        self.assertIsNone(parser)
        self.assertIn("has ABI 99", error or "")
        self.assertIn("Grammar 'python' (wheel", error or "")
        bounds = f"{tree_sitter.MIN_COMPATIBLE_LANGUAGE_VERSION}-{tree_sitter.LANGUAGE_VERSION}"
        self.assertIn(f"supports {bounds}", error or "")
        self.assertIn("topdown doctor", error or "")

    def test_broken_installed_wheel_is_not_masked_by_the_pack(self) -> None:
        with (
            mock.patch.object(parser_loader, "_wheel_language", side_effect=ValueError("bad")),
            mock.patch.object(
                parser_loader, "_pack_language", return_value=_pack_stand_in()
            ) as pack,
        ):
            parser, error = parser_loader.get_language_parser("python")
        self.assertIsNone(parser)
        self.assertIn("wheel", error or "")
        pack.assert_not_called()

    def test_missing_wheel_falls_back_to_pack_with_pack_provenance(self) -> None:
        with (
            mock.patch.object(parser_loader, "_wheel_installed", return_value=False),
            mock.patch.object(parser_loader, "_pack_language", return_value=_pack_stand_in()),
        ):
            info = parser_loader.grammar_info("python")
        self.assertEqual(info.source, "pack")
        self.assertIsNone(info.error)

    def test_missing_grammar_is_reported_not_raised(self) -> None:
        with (
            mock.patch.object(parser_loader, "_wheel_installed", return_value=False),
            mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
        ):
            info = parser_loader.grammar_info("python")
        self.assertEqual(info.source, "missing")
        self.assertIsNone(info.abi)
        self.assertIn("topdown doctor", info.error or "")


class DoctorProvenanceTests(unittest.TestCase):
    def test_doctor_text_row_names_source_version_and_abi(self) -> None:
        _, out, _ = _run("doctor")
        self.assertRegex(out, r"grammar python: wheel \S+ \(ABI \d+\)")

    def test_doctor_json_has_provenance(self) -> None:
        _, out, _ = _run("doctor", "--json")
        rows = {row["name"]: row for row in json.loads(out)["checks"]}
        row = rows["grammar python"]
        self.assertEqual(row["source"], "wheel")
        self.assertIn("version", row)
        self.assertIsInstance(row["abi"], int)


class CheckJsonGrammarTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_check_json_grammars_for_languages_in_the_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            Path(tmp, "app.py").write_text(PY_SOURCE, "utf-8")
            code, out, _ = _run("check", "--json", "app.py")
        self.assertEqual(code, 0)
        expected = parser_loader.grammar_info("python")
        self.assertEqual(
            json.loads(out)["grammars"],
            {"python": {"source": "wheel", "version": expected.version}},
        )

    def test_missing_grammar_makes_check_exit_2_and_names_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            Path(tmp, "app.py").write_text(PY_SOURCE, "utf-8")
            with (
                mock.patch.object(parser_loader, "_wheel_installed", return_value=False),
                mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
            ):
                code, out, _ = _run("check", "--json", "app.py")
        envelope = json.loads(out)
        self.assertEqual(code, 2)
        self.assertTrue(
            any("app.py" in error and "unavailable" in error for error in envelope["parse_errors"])
        )
        self.assertEqual(envelope["grammars"]["python"]["source"], "missing")


class HookGrammarTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_hook_lets_the_edit_through_but_says_it_could_not_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "app.py")
            target.write_text(PY_SOURCE, "utf-8")
            payload = json.dumps({"tool_input": {"file_path": str(target)}})
            err = io.StringIO()
            with (
                mock.patch.object(parser_loader, "_wheel_installed", return_value=False),
                mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
                contextlib.redirect_stderr(err),
            ):
                code = run_hook_payload(payload, always=True)
        self.assertEqual(code, 0)
        self.assertIn("Topdown could not check", err.getvalue())
        self.assertIn("run `topdown doctor`", err.getvalue())


class PrefetchTests(unittest.TestCase):
    def test_prefetch_loads_every_grammar_through_the_pack(self) -> None:
        with mock.patch.object(
            parser_loader, "_pack_language", return_value=_pack_stand_in()
        ) as pack:
            code, out, _ = _run("doctor", "--prefetch")
        self.assertEqual(code, 0)
        requested = sorted(call.args[0] for call in pack.call_args_list)
        self.assertEqual(requested, sorted(parser_loader.GRAMMAR_NAMES))
        self.assertIn("grammar python: pack", out)

    def test_prefetch_reports_each_failure_and_exits_2(self) -> None:
        def flaky(lang_name: str) -> Language:
            if lang_name == "rust":
                return _missing_pack(lang_name)
            return _pack_stand_in()

        with mock.patch.object(parser_loader, "_pack_language", side_effect=flaky):
            code, out, _ = _run("doctor", "--prefetch")
        self.assertEqual(code, 2)
        self.assertIn("[FAIL] grammar rust", out)
        self.assertIn("[OK  ] grammar python: pack", out)


if __name__ == "__main__":
    unittest.main()
