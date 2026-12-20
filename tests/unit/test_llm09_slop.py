# ruff: noqa: E501 -- compact per-language source snippets make assertions readable
"""LLM-09: vague function names, restating comments, and trivial constant dead branches."""

from __future__ import annotations

import unittest

from topdown.core.config import load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rule_levels import apply_levels
from topdown.core.rule_table import ROWS_BY_KEY
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell.init_toml import RULE_QUICK_REFERENCE

from ._oracle import check_source

VAGUE_SLOP_NAMES = (
    "do_stuff",
    "do_thing",
    "do_things",
    "handle_stuff",
    "handle_thing",
    "process_stuff",
    "process_thing",
    "process_data",
    "handle_data",
    "run_helper",
    "do_work",
    "helper",
    "misc",
    "temp_fn",
    "tmp_fn",
)

RESTATING_SNIPPETS: dict[str, tuple[str, str, int]] = {
    "python-return": ("mod.py", "def fetch(result):\n    # return result\n    return result\n", 2),
    "python-fn": ("mod.py", "# get user\ndef get_user(user_id):\n    return user_id\n", 1),
    "typescript": ("mod.ts", "// calculate total\nexport function calculateTotal(items: number[]): number {\n  return items.length;\n}\n", 1),
    "tsx": ("mod.tsx", "// render view\nexport function renderView(): string {\n  return '';\n}\n", 1),
    "javascript": ("mod.js", "// return total\nfunction sum(total) {\n  // return total\n  return total;\n}\n", 3),
    "rust": ("mod.rs", "// return count\npub fn measure(count: i32) -> i32 {\n    // return count\n    return count;\n}\n", 3),
    "go": ("mod.go", "package mod\n\n// get user\nfunc getUser(userID int) int {\n\treturn userID\n}\n", 3),
    "c": ("mod.c", "// get user\nint get_user(int user_id) {\n    return user_id;\n}\n", 1),
    "swift": ("mod.swift", "// return value\nfunc fetch(value: Int) -> Int {\n    // return value\n    return value\n}\n", 3),
    "zig": ("mod.zig", "// get user\npub fn getUser(user_id: i32) i32 {\n    return user_id;\n}\n", 1),
}  # fmt: skip

DEAD_BRANCH_SNIPPETS: dict[str, tuple[str, str, list[int]]] = {
    "python-false": ("mod.py", "def run(flag):\n    if False:\n        return 0\n    return flag\n", [2]),
    "python-paren-false": ("mod.py", "def run(flag):\n    if (False):\n        return 0\n    return flag\n", [2]),
    "python-zero": ("mod.py", "def run(flag):\n    if (0):\n        return 0\n    return flag\n", [2]),
    "python-true-bare": ("mod.py", "def run(flag):\n    if True:\n        return flag\n    return 0\n", [2]),
    "typescript": ("mod.ts", "export function run(flag: number): number {\n  if (false) {\n    return 0;\n  }\n  if (0) {\n    return 1;\n  }\n  if (true) {\n    return flag;\n  }\n  return 2;\n}\n", [2, 5, 8]),
    "javascript": ("mod.js", "export function run(flag) {\n  if (false) {\n    return 0;\n  }\n  return flag;\n}\n", [2]),
    "rust": ("mod.rs", "pub fn run(flag: i32) -> i32 {\n    if false {\n        return 0;\n    }\n    if true {\n        return flag;\n    }\n    flag\n}\n", [2, 5]),
    "go": ("mod.go", "package mod\n\nfunc run(flag int) int {\n\tif false {\n\t\treturn 0\n\t}\n\tif true {\n\t\treturn flag\n\t}\n\treturn flag\n}\n", [4, 7]),
    "c": ("mod.c", "int run(int flag) {\n    if (0) {\n        return 0;\n    }\n    if (false) {\n        return 1;\n    }\n    if (true) {\n        return flag;\n    }\n    return flag;\n}\n", [2, 5, 8]),
    "swift": ("mod.swift", "func run(flag: Int) -> Int {\n    if false {\n        return 0\n    }\n    if true {\n        return flag\n    }\n    return flag\n}\n", [2, 5]),
    "zig": ("mod.zig", "pub fn run(flag: i32) i32 {\n    if (false) {\n        return 0;\n    }\n    if (true) {\n        return flag;\n    }\n    return flag;\n}\n", [2, 5]),
}  # fmt: skip


LLM09_WARN_TOML = '[thresholds]\nrequire_tier_tags = false\n\n[rules]\n"LLM-09" = "warn"\n'


def _llm09(source: str, path: str, category: str | None = None) -> list[Violation]:
    return [
        entry
        for entry in check_source(source, path, LLM09_WARN_TOML)
        if entry.rule == "LLM-09" and (category is None or entry.category == category)
    ]


class VagueFnNameTests(unittest.TestCase):
    def test_flags_all_slop_names_and_leading_underscores(self) -> None:
        variants = (*VAGUE_SLOP_NAMES, *(f"_{name}" for name in VAGUE_SLOP_NAMES))
        for variant in variants:
            with self.subTest(name=variant):
                source = f"def {variant}(value):\n    return value\n"
                found = _llm09(source, "mod.py", "vague-name")
                self.assertEqual([entry.line for entry in found], [1])

    def test_flags_camel_case_and_methods(self) -> None:
        ts_source = (
            "export class Runner {\n"
            "  processData(payload: string): string {\n"
            "    return payload;\n"
            "  }\n"
            "}\n"
            "export const handleThing = (value: number): number => value;\n"
        )
        found = _llm09(ts_source, "runner.ts", "vague-name")
        self.assertEqual([entry.line for entry in found], [2, 6])

    def test_allows_domain_specific_names(self) -> None:
        source = (
            "def process_user_order(order):\n    return order\n"
            "def parse_helper_header(header):\n    return header\n"
            "def handle_http_request(request):\n    return request\n"
            "def helper_registry(entries):\n    return entries\n"
        )
        self.assertEqual(_llm09(source, "domain.py", "vague-name"), [])


class RestatingCommentTests(unittest.TestCase):
    def test_flags_restating_comments_across_languages(self) -> None:
        for name, (path, source, expected_line) in RESTATING_SNIPPETS.items():
            with self.subTest(language=name):
                found = _llm09(source, path, "restating-comment")
                self.assertEqual([entry.line for entry in found], [expected_line])

    def test_ignores_stop_words_and_trailing_period(self) -> None:
        source = "# get the user for this.\ndef get_user(user_id):\n    return user_id\n"
        found = _llm09(source, "mod.py", "restating-comment")
        self.assertEqual([entry.line for entry in found], [1])

    def test_skips_why_doc_directive_header_and_multiline_comments(self) -> None:
        cases = (
            "# cache because the API is rate-limited\ndef get_user(user_id):\n    return user_id\n",
            "# return early when token expired\ndef fetch(result):\n    return result\n",
            "# Collect Module Tier Context\ndef collect_module_tier_context(mod):\n    return mod\n",
            "# [entry]\ndef get_user(user_id):\n    return user_id\n",
            '# topdown-ignore(LLM-09, reason="get user is historical")\ndef get_user(user_id):\n    return user_id\n',
            "# TODO: get user\ndef get_user(user_id):\n    return user_id\n",
            "# --- get user ---\ndef get_user(user_id):\n    return user_id\n",
            "# get user:\ndef get_user(user_id):\n    return user_id\n",
            "# GET USER\ndef get_user(user_id):\n    return user_id\n",
            "# first line explains why\n# get user\ndef get_user(user_id):\n    return user_id\n",
            "# user\ndef get_user(user_id):\n    return user_id\n",
            "# get user\n\ndef get_user(user_id):\n    return user_id\n",
            "def fetch(result):\n    return result  # return result\n",
            "# return result: safe fallback\ndef fetch(result):\n    return result\n",
        )
        for source in cases:
            with self.subTest(source=source.splitlines()[0]):
                self.assertEqual(_llm09(source, "mod.py", "restating-comment"), [])

    def test_skips_rust_doc_comments(self) -> None:
        source = "/// get user\npub fn get_user(user_id: i32) -> i32 {\n    user_id\n}\n"
        self.assertEqual(_llm09(source, "mod.rs", "restating-comment"), [])


class DeadBranchTests(unittest.TestCase):
    def test_flags_constant_dead_branches_across_languages(self) -> None:
        for name, (path, source, expected_lines) in DEAD_BRANCH_SNIPPETS.items():
            with self.subTest(language=name):
                found = _llm09(source, path, "dead-branch")
                self.assertEqual([entry.line for entry in found], expected_lines)

    def test_skips_true_with_else_or_elif_and_python_guards(self) -> None:
        python_cases = (
            "def run(flag):\n    if True:\n        return flag\n    else:\n        return 0\n",
            "def run(flag):\n    if True:\n        return flag\n    elif flag:\n        return 1\n",
            "TYPE_CHECKING = False\nif TYPE_CHECKING:\n    import typing\n",
            'if __name__ == "__main__":\n    print("hi")\n',
        )
        for source in python_cases:
            with self.subTest(source=source.splitlines()[0]):
                self.assertEqual(_llm09(source, "mod.py", "dead-branch"), [])

    def test_skips_c_preproc_and_do_while_zero_and_rust_else(self) -> None:
        c_source = "#if 0\nint disabled = 1;\n#endif\n#define NOOP do { } while (0)\n"
        self.assertEqual(_llm09(c_source, "mod.c", "dead-branch"), [])
        rust_source = "pub fn pick() -> i32 {\n    if true { 1 } else { 2 }\n}\n"
        self.assertEqual(_llm09(rust_source, "mod.rs", "dead-branch"), [])
        go_source = "package mod\n\nfunc pick() int {\n\tif true {\n\t\treturn 1\n\t} else {\n\t\treturn 2\n\t}\n}\n"
        self.assertEqual(_llm09(go_source, "mod.go", "dead-branch"), [])
        swift_source = "func pick() -> Int {\n    if true {\n        return 1\n    } else {\n        return 2\n    }\n}\n"
        self.assertEqual(_llm09(swift_source, "mod.swift", "dead-branch"), [])
        zig_source = "pub fn pick() i32 {\n    if (true) {\n        return 1;\n    } else {\n        return 2;\n    }\n}\n"
        self.assertEqual(_llm09(zig_source, "mod.zig", "dead-branch"), [])


class Llm09ConfigAndWaiverTests(unittest.TestCase):
    def test_default_level_off_and_configurable(self) -> None:
        source = (
            "def do_stuff(result):\n"
            "    if False:\n"
            "        return 0\n"
            "    # return result\n"
            "    return result\n"
        )
        for key in ("LLM-09/vague-name", "LLM-09/restating-comment", "LLM-09/dead-branch"):
            self.assertEqual(ROWS_BY_KEY[key].default_level, "off")
        default_found = [
            entry for entry in check_source(source, "mod.py") if entry.rule == "LLM-09"
        ]
        self.assertEqual(default_found, [])
        self.assertEqual(apply_levels(default_found, {}), ())

        parsed = build_parsed_file(source, "mod.py", "/proj/mod.py")
        warn_cfg, err = load_config_from_toml('[rules]\n"LLM-09" = "warn"\n', "/proj")
        self.assertIsNone(err)
        warned = [
            entry for entry in evaluate_parsed_file(parsed, warn_cfg) if entry.rule == "LLM-09"
        ]
        self.assertEqual([entry.level for entry in warned], ["warn", "warn", "warn"])

        block_cfg, err = load_config_from_toml('[rules]\n"LLM-09" = "block"\n', "/proj")
        self.assertIsNone(err)
        blocked = [
            entry for entry in evaluate_parsed_file(parsed, block_cfg) if entry.rule == "LLM-09"
        ]
        self.assertEqual([entry.level for entry in blocked], ["block", "block", "block"])

        off_cfg, err = load_config_from_toml('[rules]\n"LLM-09" = "off"\n', "/proj")
        self.assertIsNone(err)
        disabled = [
            entry for entry in evaluate_parsed_file(parsed, off_cfg) if entry.rule == "LLM-09"
        ]
        self.assertEqual(disabled, [])

        split_cfg, err = load_config_from_toml(
            '[rules]\n"LLM-09/vague-name" = "block"\n"LLM-09/restating-comment" = "warn"\n',
            "/proj",
        )
        self.assertIsNone(err)
        split = [
            (entry.category, entry.level)
            for entry in evaluate_parsed_file(parsed, split_cfg)
            if entry.rule == "LLM-09"
        ]
        self.assertEqual(split, [("vague-name", "block"), ("restating-comment", "warn")])

    def test_waiver_suppresses_without_stale_error(self) -> None:
        source = '# topdown-ignore(LLM-09/vague-name, reason="legacy public api")\ndef helper(value):\n    return value\n'
        parsed = build_parsed_file(source, "mod.py", "/proj/mod.py")
        cfg, err = load_config_from_toml('[rules]\n"LLM-09" = "warn"\n', "/proj")
        self.assertIsNone(err)
        found = evaluate_parsed_file(parsed, cfg)
        self.assertEqual([entry for entry in found if entry.rule in {"LLM-09", "CANON-08"}], [])

    def test_quick_reference_lists_llm09(self) -> None:
        self.assertIn("LLM-09", "\n".join(RULE_QUICK_REFERENCE))


if __name__ == "__main__":
    unittest.main()
