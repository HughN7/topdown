"""`topdown config show <path>`: the hook setting that wins, where it comes from, and coverage."""

from __future__ import annotations

import contextlib
import io
import tempfile
from collections.abc import Callable
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.core.boundary_coverage import CoverageRow, coverage_text
from topdown.shell import runner
from topdown.shell.config_cmd import run_config, show_path_config
from topdown.shell.config_origin import IGNORED_PHRASE, stricter_than_disk_notes
from topdown.shell.hook_basis import basis_for, judged_config

BASE_FIX = "a human merges topdown.toml into the base branch"
IGNORED_BASE_FIX = "a human merges an un-ignored topdown.toml into the base branch"
STRICT_LINES = "[thresholds]\nmax_function_lines = 40\n"
LOOSE_LINES = "[thresholds]\nmax_function_lines = 80\n"
WEAKER_THAN_DEFAULT = "[thresholds]\nmax_function_lines = 200\n"  # weaker than the built-in default
PY_FILE = "def f(v: int) -> int:\n    return v\n"
STRICTER = "stricter in the hooks and Stop"


def call(func: Callable[..., int], *args: object, **kwargs: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


def show(target: Path) -> tuple[int, str, str]:
    return call(show_path_config, target, None, as_json=False)


class ShowEffectiveHookTests(GitRepoCase):
    def test_show_prints_effective_hook_where_it_differs(self) -> None:
        self.write("topdown.toml", STRICT_LINES)
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", LOOSE_LINES)  # an unpushed edit that loosens the disk config
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertIn(STRICTER, text)
        self.assertIn("(the approved config: remote base)", text)
        self.assertIn("max_function_lines 40 (disk 80)", text)
        self.assertIn(BASE_FIX, text)

    def test_show_adds_nothing_when_approved_equals_disk(self) -> None:
        self.write("topdown.toml", STRICT_LINES)
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertNotIn(STRICTER, text)
        self.assertNotIn("approved", text)

    def test_show_names_ignored_toml_case(self) -> None:
        self.write(".gitignore", "topdown.toml\n")
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", WEAKER_THAN_DEFAULT)  # git-ignored, so the base never holds it
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertIn(IGNORED_PHRASE, text)
        self.assertIn(IGNORED_BASE_FIX, text)

    def test_show_never_hints_value_already_set(self) -> None:
        self.write("topdown.toml", STRICT_LINES + '[hook]\nblock_on = "all"\n')
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", STRICT_LINES + '[hook]\nblock_on = "new"\n')
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("[hook] block_on all (disk new)", text)
        self.assertNotIn("max_function_lines 40 (disk", text)

    def test_show_effective_value_equals_what_the_hook_judges(self) -> None:
        self.write("topdown.toml", STRICT_LINES + '[hook]\nblock_on = "all"\n')
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", STRICT_LINES + '[hook]\nblock_on = "new"\n')
        target = self.root / "a.py"
        disk = runner.load_effective_config(self.root, None)[0]
        basis = basis_for(target, disk)
        self.assertEqual(judged_config(basis).hook.block_on, "all")
        _, text, _ = show(target)
        for note in stricter_than_disk_notes(basis, Path(disk.root_posix)):
            self.assertIn(note, text)

    def test_show_names_nested_governing_config(self) -> None:
        self.write("pkg/topdown.toml", STRICT_LINES)
        self.write("pkg/a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("pkg/topdown.toml", LOOSE_LINES)
        code, text, _ = show(self.root / "pkg" / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("governed by:", text)
        self.assertIn("max_function_lines 40 (disk 80)", text)

    def test_show_says_when_approved_config_cannot_be_read(self) -> None:
        self.write("topdown.toml", "[thresholds\nmax_function_lines = \n")  # broken at the base
        self.write("a.py", PY_FILE)
        self.commit_all()
        self.make_remote()
        self.write("topdown.toml", LOOSE_LINES)
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("cannot be read", text)
        self.assertNotIn("the same", text)

    def test_show_outside_git_repo_has_no_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "topdown.toml").write_text(LOOSE_LINES, encoding="utf-8")
            (folder / "a.py").write_text(PY_FILE, encoding="utf-8")
            code, text, err = show(folder / "a.py")
        self.assertEqual(code, 0)
        self.assertNotIn(STRICTER, text)
        self.assertNotIn("Traceback", err)

    def test_show_with_unreadable_disk_config_still_prints_error(self) -> None:
        self.write("topdown.toml", "[thresholds\n")
        self.write("a.py", PY_FILE)
        self.commit_all()
        code, _, err = show(self.root / "a.py")
        self.assertEqual(code, 2)
        self.assertTrue(err.strip())
        self.assertNotIn("Traceback", err)


class CoverageTextTests(GitRepoCase):
    BOUNDARIES = (
        '[boundaries]\npure_dirs = ["core"]\nshell_dirs = ["shell"]\n'
        'layers = ["app", "core"]\n[[boundaries.forbid]]\nfrom = "core"\nto = "shell"\n'
    )

    def test_coverage_rows_for_each_category_with_layers_and_forbid(self) -> None:
        self.write("topdown.toml", self.BOUNDARIES)
        self.write("core/a.py", PY_FILE)
        code, text, _ = show(self.root / "core" / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("io-import: active (pure_dirs: core)", text)
        self.assertIn("shell-import: active (shell_dirs: shell)", text)
        self.assertIn("layer-import: active (layers: app, core)", text)
        self.assertIn("forbid: active (core -> shell)", text)

    def test_coverage_inactive_explains_missing_setting(self) -> None:
        self.write("topdown.toml", "")
        self.write("a.py", PY_FILE)
        code, text, _ = show(self.root / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("io-import: inactive (needs pure_dirs)", text)

    def test_coverage_off_rule_is_reported_as_off_by_rules(self) -> None:
        self.write("topdown.toml", self.BOUNDARIES + '[rules]\n"CANON-02/io-import" = false\n')
        self.write("core/a.py", PY_FILE)
        code, text, _ = show(self.root / "core" / "a.py")
        self.assertEqual(code, 0)
        self.assertIn("io-import: off by [rules]", text)
        self.assertNotIn("io-import: active", text)

    def test_coverage_text_lines_for_plain_rows(self) -> None:
        rows = (
            CoverageRow("io-import", False, ()),
            CoverageRow("forbid", True, ("core", "shell")),
        )
        self.assertEqual(
            coverage_text(rows),
            ["io-import: inactive (needs pure_dirs)", "forbid: active (core -> shell)"],
        )

    def test_run_config_show_text_keeps_the_disk_config_section(self) -> None:
        self.write("topdown.toml", self.BOUNDARIES)
        code, text, _ = call(run_config, "show", config_path=self.root / "topdown.toml")
        self.assertEqual(code, 0)
        self.assertIn("[boundaries]", text)
        self.assertIn("io-import: active (pure_dirs: core)", text)
