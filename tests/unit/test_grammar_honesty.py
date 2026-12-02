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

from topdown.core.config import load_config_from_toml
from topdown.core.ir import parser_loader
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell.check_output import coverage_of
from topdown.shell.cli import main_entry
from topdown.shell.discovery import ScanTargets
from topdown.shell.doctor import (
    PACK_FAILED,
    PACK_MISSING,
    PACK_NETWORK,
    PACK_REINSTALL,
    PACK_WHEEL_USED,
)
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook import run_hook_payload
from topdown.shell.install_text import REINSTALL_COMMAND, extra_install_command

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


def _boundary_hits(source: str, path: str, toml_text: str) -> list[Violation]:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    config, error = load_config_from_toml(toml_text, "/repo")
    assert error is None, error
    return [entry for entry in evaluate_parsed_file(parsed, config) if entry.rule == "CANON-02"]


class GrammarInfoTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_grammar_info_python_wheel(self) -> None:
        info = parser_loader.grammar_info("python", probe_grammar_facts()["python"])
        self.assertEqual(info.source, "wheel")
        self.assertIsNone(info.error)
        self.assertNotEqual(info.version, "unknown")
        self.assertIsNotNone(info.abi)

    def test_abi_mismatch_message(self) -> None:
        with mock.patch.object(parser_loader, "language_abi", return_value=99):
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

    def test_missing_wheel_reports_pack_availability_without_loading_it(self) -> None:
        facts = parser_loader.GrammarFacts(False, "unknown", True, "1.25.2")
        with mock.patch.object(
            parser_loader, "_pack_language", side_effect=AssertionError("download")
        ) as pack:
            info = parser_loader.grammar_info("python", facts)
        pack.assert_not_called()
        self.assertEqual((info.source, info.abi, info.error), ("pack", None, None))

    def test_missing_grammar_is_reported_not_raised(self) -> None:
        facts = parser_loader.GrammarFacts(False, "unknown", False, "unknown")
        with mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack):
            info = parser_loader.grammar_info("python", facts)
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
        expected = parser_loader.grammar_info("python", probe_grammar_facts()["python"])
        self.assertEqual(
            json.loads(out)["grammars"],
            {"python": {"source": "wheel", "version": expected.version}},
        )

    def test_missing_grammar_makes_check_exit_2_and_names_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            Path(tmp, "app.py").write_text(PY_SOURCE, "utf-8")
            with (
                mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
                mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
            ):
                code, out, _ = _run("check", "--json", "app.py")
        envelope = json.loads(out)
        self.assertEqual(code, 2)
        self.assertTrue(
            any("app.py" in error and "unavailable" in error for error in envelope["parse_errors"])
        )
        self.assertEqual(envelope["grammars"]["python"]["source"], "missing")

    def test_one_missing_grammar_exits_2_and_the_other_language_is_still_reported(self) -> None:
        # A TypeScript block finding would exit 1 (violations win over parse errors), so this
        # file carries a warn-level debt marker: exit 2 still shows the missing grammar, and TS
        # is still checked.
        ts_source = "// TODO: drop the cast once the decoder lands\nexport const first = 1;\n"
        ts_wheel = parser_loader.WHEEL_ENTRYPOINTS["typescript"][0]
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            Path(tmp, "app.py").write_text(PY_SOURCE, "utf-8")
            Path(tmp, "web.ts").write_text(ts_source, "utf-8")
            with (
                mock.patch(
                    "topdown.shell.grammar_probe.module_available",
                    side_effect=lambda name: name == ts_wheel,
                ),
                mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
            ):
                code, out, _ = _run("check", "--json", "app.py", "web.ts")
        envelope = json.loads(out)
        self.assertEqual(code, 2)
        self.assertTrue(
            any("app.py" in error and "unavailable" in error for error in envelope["parse_errors"])
        )
        self.assertEqual(envelope["grammars"]["python"]["source"], "missing")
        self.assertEqual(envelope["grammars"]["typescript"]["source"], "wheel")
        debt = [
            (row["path"], row["line"], row["rule"], row["level"])
            for row in envelope["violations"]
            if row["category"] == "unlinked-todo"
        ]
        self.assertEqual(debt, [("web.ts", 1, "LLM-06", "warn")])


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
                mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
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
            if lang_name == "zig":
                return _missing_pack(lang_name)
            return _pack_stand_in()

        with mock.patch.object(parser_loader, "_pack_language", side_effect=flaky):
            code, out, _ = _run("doctor", "--prefetch")
        self.assertEqual(code, 2)
        self.assertIn("[FAIL] grammar zig", out)
        self.assertIn("[OK  ] grammar python: pack", out)


class CoreIoImportListTests(unittest.TestCase):
    """The self-clean gate must see importlib probes in pure code (default CANON-02 I/O list)."""

    BOUNDARY_TOML = '[boundaries]\npure_dirs = ["src/domain"]\nexhaustive_dirs = false\n'

    def test_pure_dir_importing_importlib_probes_is_flagged(self) -> None:
        for module in ("importlib.metadata", "importlib.util", "importlib.resources"):
            with self.subTest(module=module):
                found = _boundary_hits(
                    f"import {module}\n", "src/domain/probe.py", self.BOUNDARY_TOML
                )
                self.assertEqual([(v.rule, v.category) for v in found], [("CANON-02", "io-import")])

    def test_pure_dir_importing_plain_stdlib_is_not_flagged(self) -> None:
        self.assertEqual(
            _boundary_hits("import math\n", "src/domain/calc.py", self.BOUNDARY_TOML), []
        )


class NoSurpriseDownloadTests(unittest.TestCase):
    def setUp(self) -> None:
        parser_loader.clear_parser_cache()
        self.addCleanup(parser_loader.clear_parser_cache)

    def test_plain_doctor_and_check_json_never_call_the_pack_when_wheels_present(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.chdir(tmp),
            mock.patch.object(
                parser_loader, "_pack_language", side_effect=AssertionError("download")
            ) as pack,
        ):
            Path(tmp, "app.py").write_text(PY_SOURCE, "utf-8")
            _run("doctor")
            code, _, _ = _run("check", "--json", "app.py")
        self.assertEqual(code, 0)
        pack.assert_not_called()

    def test_doctor_with_wheel_missing_reports_pack_availability_without_loading_it(self) -> None:
        with (
            mock.patch(
                "topdown.shell.grammar_probe.module_available",
                side_effect=lambda name: name == parser_loader.PACK_MODULE,
            ),
            mock.patch.object(
                parser_loader, "_pack_language", return_value=_pack_stand_in()
            ) as pack,
        ):
            _, out, _ = _run("doctor")
        pack.assert_not_called()
        self.assertIn("grammar python: pack", out)
        self.assertIn("not verified", out)


class MissingGrammarHintTests(unittest.TestCase):
    def test_missing_grammar_row_shows_the_reinstall_hint(self) -> None:
        with (
            mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
            mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
        ):
            code, out, _ = _run("doctor")
        self.assertEqual(code, 2)
        row = next(line for line in out.splitlines() if line.startswith("[FAIL] grammar python:"))
        self.assertIn(f"run: {REINSTALL_COMMAND}", row)
        self.assertNotIn("topdown doctor", row)

    def test_optional_zig_row_names_the_extra(self) -> None:
        with (
            mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
            mock.patch.object(parser_loader, "_pack_language", side_effect=_missing_pack),
        ):
            _, out, _ = _run("doctor")
        self.assertIn(extra_install_command("zig"), _row(out, "WARN", "zig"))


def _row(out: str, status: str, lang_name: str) -> str:
    """The doctor row with `status` for one grammar, or "" when the output has none."""
    prefix = f"[{status}] grammar {lang_name}:"
    return next((line for line in out.splitlines() if line.startswith(prefix)), "")


def _failed(cause: str) -> str:
    return PACK_FAILED.format(cause=cause)


def _pack_except(failing: str, lang_name: str) -> Language:
    """The pack stand-in for every grammar except `failing`, whose download raises."""
    return _missing_pack(lang_name) if lang_name == failing else _pack_stand_in()


class PrefetchHintTests(unittest.TestCase):
    """A reinstall hint only when no wheel is installed and the pack cannot supply the grammar."""

    def _prefetch(self, installed: set[str], failing: str) -> tuple[int, str]:
        with (
            mock.patch(
                "topdown.shell.grammar_probe.module_available",
                side_effect=lambda name: name in installed,
            ),
            mock.patch.object(
                parser_loader,
                "_pack_language",
                side_effect=lambda name: _pack_except(failing, name),
            ),
        ):
            code, out, _ = _run("doctor", "--prefetch")
        return code, out

    def test_pack_failure_with_installed_wheel_warns_and_exits_0(self) -> None:
        code, out = self._prefetch({"tree_sitter_rust", parser_loader.PACK_MODULE}, failing="rust")
        self.assertEqual(
            _row(out, "WARN", "rust"),
            "[WARN] grammar rust: "
            + PACK_WHEEL_USED.format(head=_failed("RuntimeError: offline: cannot fetch rust")),
        )
        self.assertEqual(code, 0)

    def test_pack_failure_without_wheel_keeps_the_reinstall_hint(self) -> None:
        _, out = self._prefetch({parser_loader.PACK_MODULE}, failing="rust")
        self.assertEqual(
            _row(out, "FAIL", "rust"),
            "[FAIL] grammar rust: "
            + PACK_REINSTALL.format(
                head=_failed("RuntimeError: offline: cannot fetch rust"), command=REINSTALL_COMMAND
            ),
        )

    def test_pack_only_grammar_points_to_a_network_retry(self) -> None:
        _, out = self._prefetch({parser_loader.PACK_MODULE}, failing="zig")
        self.assertEqual(
            _row(out, "FAIL", "zig"),
            "[FAIL] grammar zig: "
            + PACK_NETWORK.format(head=_failed("RuntimeError: offline: cannot fetch zig")),
        )

    def test_missing_pack_module_is_named_not_a_failed_download(self) -> None:
        with (
            mock.patch("topdown.shell.grammar_probe.module_available", return_value=False),
            mock.patch.object(
                parser_loader,
                "_pack_language",
                side_effect=ModuleNotFoundError("No module named 'tree_sitter_language_pack'"),
            ),
        ):
            _, out, _ = _run("doctor", "--prefetch")
        self.assertEqual(
            _row(out, "FAIL", "c"),
            "[FAIL] grammar c: "
            + PACK_MISSING.format(dist="tree-sitter-language-pack", command=REINSTALL_COMMAND),
        )
        self.assertNotIn("download failed", out)

    def test_missing_pack_module_with_installed_wheel_warns(self) -> None:
        with (
            mock.patch(
                "topdown.shell.grammar_probe.module_available",
                side_effect=lambda name: name == "tree_sitter_rust",
            ),
            mock.patch.object(
                parser_loader,
                "_pack_language",
                side_effect=ModuleNotFoundError("No module named 'tree_sitter_language_pack'"),
            ),
        ):
            _, out, _ = _run("doctor", "--prefetch")
        self.assertEqual(
            _row(out, "WARN", "rust"),
            "[WARN] grammar rust: "
            + PACK_MISSING.format(dist="tree-sitter-language-pack", command=REINSTALL_COMMAND),
        )

    def test_broken_installed_wheel_gets_no_reinstall_hint(self) -> None:
        with (
            mock.patch("topdown.shell.grammar_probe.module_available", return_value=True),
            mock.patch.object(parser_loader, "_wheel_language", side_effect=ValueError("bad")),
        ):
            _, out, _ = _run("doctor")
        self.assertEqual(
            _row(out, "FAIL", "python"),
            "[FAIL] grammar python: "
            + parser_loader.UNAVAILABLE_MESSAGE.format(
                lang="python", reason="wheel: ValueError: bad", hint=parser_loader.DOCTOR_HINT
            ).removesuffix("; " + parser_loader.DOCTOR_HINT + "."),
        )


class TestCoverageScopeNames(unittest.TestCase):
    """A missing grammar and a syntax error are two partial scopes in the coverage line."""

    MISSING_NOTE = (
        "Tree-sitter grammar 'zig' is unavailable (tree-sitter-language-pack is not installed); "
        "run `topdown doctor` for grammar installation guidance."
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _file(self, name: str, note: str) -> tuple[Path, ParsedFile]:
        path = self.root / name
        path.write_text("", "utf-8")
        return path, ParsedFile(name, str(path.resolve()), "", (), parse_errors=(note,))

    def test_missing_grammar_is_grammar_unavailable(self) -> None:
        path, parsed = self._file("a.zig", self.MISSING_NOTE)
        coverage = coverage_of(ScanTargets(files=(path,)), [parsed])
        self.assertEqual(coverage.partial_scopes, ("grammar-unavailable",))
        self.assertEqual(coverage.files_partial, 1)

    def test_syntax_error_keeps_its_scope(self) -> None:
        path, parsed = self._file("a.zig", "syntax error in a.zig:3")
        coverage = coverage_of(ScanTargets(files=(path,)), [parsed])
        self.assertEqual(coverage.partial_scopes, ("syntax-error",))

    def test_both_kinds_listed_once_each(self) -> None:
        gap_path, gap = self._file("a.zig", self.MISSING_NOTE)
        bad_path, bad = self._file("b.zig", "syntax error in b.zig:3")
        targets = ScanTargets(files=(gap_path, bad_path))
        coverage = coverage_of(targets, [gap, bad])
        self.assertEqual(coverage.partial_scopes, ("syntax-error", "grammar-unavailable"))
        self.assertEqual(coverage.files_partial, 2)


if __name__ == "__main__":
    unittest.main()
