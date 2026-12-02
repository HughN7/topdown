"""Lexical import resolution for CANON-02 and the one coverage predicate."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from topdown.core.boundary_coverage import CoverageRow, boundary_coverage
from topdown.core.boundary_match import classify_import, lexical_candidates, owned_by
from topdown.core.config import load_config_from_toml
from topdown.core.rules.layer_entry import entry_covers
from topdown.shell.cli import main_entry

NODE = ("src/node",)


def _shell_findings(toml_text: str, files: dict[str, str]) -> list[tuple[str, int, str | None]]:
    """(path, line, category) of every CANON-02 finding `topdown --json` reports."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "topdown.toml").write_text(toml_text, "utf-8")
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, "utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main_entry(["--json", str(root)])
    found = json.loads(out.getvalue())["violations"]
    return [(v["path"], v["line"], v["category"]) for v in found if v["rule"] == "CANON-02"]


class ClassifyImportTests(unittest.TestCase):
    def test_exact_file_entry_matches_relative_ts_import(self):
        verdict = classify_import("typescript", "src/app.ts", "./node/fs.ts", ("src/node/fs.ts",))
        self.assertEqual(verdict, "inside")

    def test_extensionless_relative_import_reaches_exact_file_entry(self):
        verdict = classify_import("typescript", "src/app.ts", "./node/fs", ("src/node/fs.ts",))
        self.assertEqual(verdict, "inside")

    def test_js_specifier_means_ts_file(self):
        verdict = classify_import("typescript", "src/app.ts", "./node/fs.js", ("src/node/fs.ts",))
        self.assertEqual(verdict, "inside")

    def test_directory_import_reaches_index_file(self):
        verdict = classify_import("typescript", "src/app.ts", "./node", ("src/node/index.ts",))
        self.assertEqual(verdict, "inside")

    def test_svelte_component_import(self):
        verdict = classify_import("svelte", "src/App.svelte", "./node/Box.svelte", NODE)
        self.assertEqual(verdict, "inside")

    def test_sibling_with_shared_prefix_is_outside(self):
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "./node-extra/x", NODE), "outside"
        )

    def test_python_absolute_import_with_source_root(self):
        dirs = ("topdown/shell",)
        self.assertEqual(
            classify_import("python", "topdown/core/a.py", "topdown.shell.git", dirs), "inside"
        )
        under_src = ("src/topdown/shell",)
        self.assertEqual(
            classify_import("python", "x/a.py", "topdown.shell.git", under_src), "inside"
        )

    def test_python_relative_import_resolves_against_importer(self):
        verdict = classify_import("python", "topdown/core/a.py", "..shell.git", ("topdown/shell",))
        self.assertEqual(verdict, "inside")
        self.assertEqual(
            classify_import("python", "topdown/core/a.py", ".sibling", ("topdown/shell",)),
            "outside",
        )

    def test_python_stdlib_and_lookalike_are_outside(self):
        self.assertEqual(classify_import("python", "a/b.py", "os.path", ("shell",)), "outside")
        self.assertEqual(
            classify_import("python", "a/b.py", "topdown.shelly", ("topdown/shell",)), "outside"
        )

    def test_node_specifier_never_matches(self):
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "node:fs", ("src/node",)), "outside"
        )
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "node:path", ("node",)), "outside"
        )

    def test_alias_keeps_tail_matching(self):
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "@/shell/db", ("src/shell",)), "inside"
        )
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "~/shell/db", ("shell",)), "inside"
        )
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "#shell/db", ("shell",)), "inside"
        )
        self.assertEqual(
            classify_import("typescript", "src/a.ts", "@/other/db", ("shell",)), "outside"
        )

    def test_bare_package_is_unchecked_only_where_tail_would_fire(self):
        self.assertEqual(classify_import("typescript", "src/a.ts", "node/utils", NODE), "unchecked")
        self.assertEqual(classify_import("typescript", "src/a.ts", "react", NODE), "outside")

    def test_windows_separators(self):
        self.assertEqual(
            classify_import("typescript", "src\\app.ts", ".\\node\\fs", NODE), "inside"
        )
        self.assertEqual(classify_import("typescript", "src/a.ts", "..\\other\\x", NODE), "outside")
        self.assertEqual(
            classify_import("typescript", "src\\a.ts", "./fs", ("src\\node",)), "outside"
        )

    def test_parent_escape_is_outside_not_error(self):
        self.assertEqual(classify_import("typescript", "a.ts", "../../x", ("src",)), "outside")
        self.assertEqual(lexical_candidates("typescript", "a.ts", "../../x"), ())

    def test_go_and_rust_keep_tail_matching(self):
        self.assertEqual(
            classify_import("go", "a.go", "example.com/app/shell/db", ("shell",)), "inside"
        )
        self.assertEqual(
            classify_import("rust", "src/a.rs", "crate::shell::db", ("src/shell",)), "inside"
        )
        self.assertEqual(
            classify_import("go", "a.go", "example.com/app/other", ("shell",)), "outside"
        )

    def test_for_each_old_tail_false_hit(self):
        # vitest-shaped: a `src/node` entry used to fire on any import containing a `node` segment
        expected = {
            "../other/node/x": "outside",
            "node:fs": "outside",
            "lodash": "outside",
            "./nodes/a": "outside",
            "node/x": "unchecked",
            "./node/x": "inside",
        }
        for target, verdict in expected.items():
            with self.subTest(target=target):
                self.assertEqual(classify_import("typescript", "src/a.ts", target, NODE), verdict)

    def test_empty_entry_matches_nothing(self):
        self.assertEqual(classify_import("typescript", "src/a.ts", "./x", ("",)), "outside")
        self.assertEqual(classify_import("python", "a.py", "x.y", ("",)), "outside")

    def test_entry_with_trailing_slash(self):
        with_slash = classify_import("typescript", "src/a.ts", "./node/x", ("src/node/",))
        self.assertEqual(with_slash, classify_import("typescript", "src/a.ts", "./node/x", NODE))
        self.assertEqual(with_slash, "inside")


class RefinementTests(unittest.TestCase):
    def test_python_relative_import_has_no_tail_fallback(self):
        dirs = ("shell",)
        self.assertEqual(classify_import("python", "pkg/core/a.py", "..shell", dirs), "outside")
        self.assertEqual(classify_import("python", "pkg/core/a.py", "pkg.shell", dirs), "inside")

    def test_root_relative_ts_import(self):
        self.assertEqual(classify_import("typescript", "a/b.ts", "/src/node/x", NODE), "inside")
        self.assertEqual(classify_import("typescript", "a/b.ts", "/usr/x", NODE), "unchecked")

    def test_most_specific_entry_owns_a_path(self):
        self.assertTrue(owned_by("src/shell/a.py", ("src/shell",), ("src",)))
        self.assertFalse(owned_by("src/shell/a.py", ("src",), ("src/shell",)))
        self.assertTrue(owned_by("src/a.py", ("src",), ("src",)))  # tie goes to the first list
        self.assertTrue(owned_by("src/x.ts", ("src/x.ts",), ("src",)))  # exact file is deepest

    def test_ownership_ranks_by_literal_folder_prefix(self):
        table = (
            (("src/core",), ("src/**/*.py",), "src/core/a.py", True),
            (("src",), ("src/**/*.py",), "src/a.py", True),
            (("src/**",), ("src",), "src/a.py", True),
            (("src",), ("src/core/**",), "src/core/a.py", False),
            (("src/co*",), ("src/core",), "src/core/a.py", False),
            (("src/app/[slug]",), ("src/app",), "src/app/[slug]/a.py", True),
            (("src",), ("*/core",), "src/core/a.py", True),
            (("*/core",), ("src",), "src/core/a.py", False),
            (("src/core/a.py",), ("src/core/**",), "src/core/a.py", True),
            (("src",), ("src/core/a.py",), "src/core/a.py", False),
        )
        for pure, shell, path, pure_owns in table:
            with self.subTest(pure=pure, shell=shell):
                self.assertEqual(owned_by(path, pure, shell), pure_owns)
                if pure_owns:  # same ranking decides a target: the tie goes to the other list
                    continue
                self.assertTrue(owned_by(path, shell, pure))

    def test_glob_shell_entry_does_not_switch_the_check_off(self):
        for pure in ("src/core", "src"):
            with self.subTest(pure=pure):
                toml_text = (
                    f'require_tier_tags = false\n[boundaries]\npure_dirs = ["{pure}"]\n'
                    'shell_dirs = ["src/**/*.ts"]\nexhaustive_dirs = false\n'
                )
                files = {
                    "src/core/a.ts": "import { b } from '../other/b';\nexport const a = b;\n",
                    "src/other/b.ts": "export const b = 1;\n",
                }
                found = _shell_findings(toml_text, files)
                hits = [item for item in found if item[2] == "shell-import"]
                self.assertEqual(hits, [("src/core/a.ts", 1, "shell-import")])

    def test_overlap_pure_parent_shell_child(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src"]\n'
            'shell_dirs = ["src/shell"]\nexhaustive_dirs = false\n'
        )
        files = {
            "src/shell/a.ts": "import { b } from './b';\nexport const a = b;\n",
            "src/shell/b.ts": "export const b = 1;\n",
            "src/a.ts": "import { b } from './shell/b';\nexport const a = b;\n",
        }
        found = [item for item in _shell_findings(toml_text, files) if item[2] == "shell-import"]
        self.assertEqual(found, [("src/a.ts", 1, "shell-import")])

    def test_overlap_shell_parent_pure_child(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src/core"]\n'
            'shell_dirs = ["src"]\nexhaustive_dirs = false\n'
        )
        files = {
            "src/core/a.ts": (
                "import { io } from '../io';\nimport { b } from './b';\nexport const a = [io, b];\n"
            ),
            "src/core/b.ts": "export const b = 1;\n",
            "src/io.ts": "export const io = 1;\n",
        }
        found = [item for item in _shell_findings(toml_text, files) if item[2] == "shell-import"]
        self.assertEqual(found, [("src/core/a.ts", 1, "shell-import")])

    def test_same_path_in_both_lists_keeps_old_behaviour(self):
        # pure and shell name the same folder: the file is pure and its sibling import is shell
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src"]\n'
            'shell_dirs = ["src"]\nexhaustive_dirs = false\n'
        )
        files = {
            "src/a.ts": "import { b } from './b';\nexport const a = b;\n",
            "src/b.ts": "export const b = 1;\n",
        }
        found = [item for item in _shell_findings(toml_text, files) if item[2] == "shell-import"]
        self.assertEqual(found, [("src/a.ts", 1, "shell-import")])

    def test_exact_file_entry_is_most_specific(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src/core/pure.ts"]\n'
            'shell_dirs = ["src/core"]\nexhaustive_dirs = false\n'
        )
        files = {
            "src/core/pure.ts": "import { b } from './b';\nexport const a = b;\n",
            "src/core/b.ts": "export const b = 1;\n",
        }
        found = [item for item in _shell_findings(toml_text, files) if item[2] == "shell-import"]
        self.assertEqual(found, [("src/core/pure.ts", 1, "shell-import")])


class UncheckedNoticeTests(unittest.TestCase):
    TOML = (
        'require_tier_tags = false\n[boundaries]\npure_dirs = ["src/core"]\n'
        'shell_dirs = ["src/node"]\nexhaustive_dirs = false\n'
    )
    FILES = {
        "src/core/a.ts": (
            'import u from "node/utils";\nimport w from "node/more";\nexport const x = [u, w];\n'
        ),
    }

    @staticmethod
    def _run(toml_text: str, files: dict[str, str]) -> tuple[dict, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "topdown.toml").write_text(toml_text, "utf-8")
            for rel, text in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text, "utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                with contextlib.suppress(SystemExit):
                    main_entry(["--json", str(root)])
            text_err = err.getvalue()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                with contextlib.suppress(SystemExit):
                    main_entry([str(root)])
            return json.loads(out.getvalue()), err.getvalue() + text_err

    def test_unchecked_is_counted_and_never_blocks(self):
        payload, stderr = self._run(self.TOML, self.FILES)
        self.assertEqual(payload["coverage"]["imports_unchecked"], 2)
        self.assertEqual([v for v in payload["violations"] if v["rule"] == "CANON-02"], [])
        self.assertIn(", 2 imports not checked", stderr)

    def test_no_note_when_nothing_unchecked(self):
        payload, stderr = self._run(self.TOML, {"src/core/a.ts": "export const x = 1;\n"})
        self.assertEqual(payload["coverage"]["imports_unchecked"], 0)
        self.assertNotIn("imports not checked", stderr)

    def test_not_counted_when_rule_is_off_or_file_not_judged(self):
        no_shell = self.TOML.replace('shell_dirs = ["src/node"]\n', "")
        self.assertEqual(self._run(no_shell, self.FILES)[0]["coverage"]["imports_unchecked"], 0)
        elsewhere = {"src/other/a.ts": self.FILES["src/core/a.ts"]}
        self.assertEqual(self._run(self.TOML, elsewhere)[0]["coverage"]["imports_unchecked"], 0)


class ExcludeDirsAgreementTests(unittest.TestCase):
    def test_exclude_dirs_stay_literal_in_unmapped_dir(self):
        toml_text = (
            'require_tier_tags = false\nexclude_dirs = ["src/a*"]\n[boundaries]\n'
            'pure_dirs = ["core"]\nexhaustive_dirs = true\n'
        )
        files = {"core/x.py": "x = 1\n", "src/ab/y.py": "y = 1\n"}
        found = _shell_findings(toml_text, files)
        self.assertIn(("src/ab/y.py", 1, "unmapped-dir"), found)


class LexicalCandidatesTests(unittest.TestCase):
    def test_ts_relative_candidates_cover_extension_swap_and_index(self):
        found = lexical_candidates("typescript", "src/a.ts", "./node/fs.js")
        self.assertIn("src/node/fs.ts", found)
        self.assertIn("src/node/fs.js/index.ts", found)

    def test_unresolvable_targets_give_nothing(self):
        self.assertEqual(lexical_candidates("typescript", "src/a.ts", "react"), ())
        self.assertEqual(lexical_candidates("go", "a.go", "x/y"), ())


class CoverageAgreementTests(unittest.TestCase):
    def test_entry_covers_table(self):
        cases = (
            ("topdown/__init__.py", "topdown/__init__.py", True),
            ("a/b", "a/b/c.py", True),
            ("a/b/", "a/b/c.py", True),
            ("a/b", "a/bc/c.py", False),
            ("", "a.py", False),
            ("/", "a.py", False),
            ("src/app/[slug]", "src/app/[slug]/page.ts", True),
            ("src/app/[slug]", "src/app/[slug]", True),
            ("src/app/[ab]", "src/app/a/page.ts", False),
            ("src/app/[ab]", "src/app/[ab]/page.ts", True),
            ("src\\core", "src/core/a.py", True),
            ("src/core", "src\\core\\a.py", True),
            ("a/*.py", "a/x.py", True),
        )
        for entry, path, expected in cases:
            with self.subTest(entry=entry, path=path):
                self.assertEqual(entry_covers(entry, path), expected)

    def test_exact_file_shell_dirs_entry_now_blocks(self):  # reproduced field bug
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src/core"]\n'
            'shell_dirs = ["src/node/fs.ts"]\n'
        )
        files = {
            "src/core/a.ts": 'import { read } from "../node/fs";\nexport const x = read;\n',
            "src/node/fs.ts": "export const read = 1;\n",
        }
        found = _shell_findings(toml_text, files)
        self.assertEqual(
            [item for item in found if item[2] == "shell-import"],
            [("src/core/a.ts", 1, "shell-import")],
        )

    def test_vitest_shaped_false_hits_do_not_fire(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["src/core"]\n'
            'shell_dirs = ["src/node"]\n'
        )
        files = {
            "src/core/a.ts": (
                'import fs from "node:fs";\nimport x from "../other/node/x";\n'
                'import real from "../node/real";\nexport const y = [fs, x, real];\n'
            ),
        }
        found = _shell_findings(toml_text, files)
        # the one true import blocks (positive control); the two false hits stay quiet
        self.assertEqual(
            [item for item in found if item[2] == "shell-import"],
            [("src/core/a.ts", 3, "shell-import")],
        )

    def test_exact_file_pure_dirs_entry_still_applies(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["topdown/__init__.py"]\n'
            'shell_dirs = ["topdown/shell"]\n'
        )
        files = {
            "topdown/__init__.py": "from topdown.shell import git\n",
            "topdown/shell/git.py": "x = 1\n",
        }
        found = _shell_findings(toml_text, files)
        self.assertEqual(
            [item for item in found if item[2] == "shell-import"],
            [("topdown/__init__.py", 1, "shell-import")],
        )

    def test_core_importing_shell_still_blocks_absolute_and_relative(self):
        toml_text = (
            'require_tier_tags = false\n[boundaries]\npure_dirs = ["topdown/core"]\n'
            'shell_dirs = ["topdown/shell"]\n'
        )
        files = {
            "topdown/core/a.py": "from topdown.shell import git\n",
            "topdown/core/b.py": "from ..shell import git\n",
            "topdown/shell/git.py": "x = 1\n",
        }
        found = _shell_findings(toml_text, files)
        shell_hits = sorted(item[0] for item in found if item[2] == "shell-import")
        self.assertEqual(shell_hits, ["topdown/core/a.py", "topdown/core/b.py"])


class BoundaryCoverageTests(unittest.TestCase):
    def test_rows_in_fixed_order_with_activity(self):
        config, error = load_config_from_toml(
            '[boundaries]\npure_dirs = ["core"]\nshell_dirs = ["shell"]\n'
            'exhaustive_dirs = false\nlayers = ["app", "core"]\n'
            '[[boundaries.forbid]]\nfrom = "core"\nto = "shell"\n',
            ".",
        )
        self.assertIsNone(error)
        rows = boundary_coverage(config)
        self.assertEqual(
            [row.category for row in rows],
            ["io-import", "shell-import", "unmapped-dir", "layer-import", "forbid"],
        )
        by_category = {row.category: row for row in rows}
        self.assertEqual(by_category["io-import"], CoverageRow("io-import", True, ("core",)))
        self.assertTrue(by_category["shell-import"].active)
        self.assertFalse(by_category["unmapped-dir"].active)
        self.assertEqual(by_category["layer-import"].entries, ("app", "core"))
        self.assertEqual(by_category["forbid"], CoverageRow("forbid", True, ("core", "shell")))

    def test_nothing_declared_means_nothing_active(self):
        config, _ = load_config_from_toml("", ".")
        rows = boundary_coverage(config)
        self.assertFalse(any(row.active for row in rows))
        self.assertTrue(all(row.entries == () for row in rows))


if __name__ == "__main__":
    unittest.main()
