"""Behavioral pins for the core rules ported onto the ParsedFile IR (Task 1A)."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import (
    BoundaryConfig,
    RuleConfig,
    ThresholdConfig,
    TopdownConfig,
    load_config_from_toml,
)
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules import (
    canon01_layout,
    canon02_boundaries,
    canon05_flow,
    llm05_gaming,
    llm06_debt,
    llm08_dedup,
)
from topdown.core.rules.canon01_order import ORDER_MESSAGES
from topdown.core.rules.canon02_boundaries import IO_MESSAGE, SHELL_MESSAGE
from topdown.core.rules.registry import evaluate_parsed_file

BLOCK_RULES = (
    *canon01_layout.BLOCK_RULES,
    *canon05_flow.BLOCK_RULES,
    *llm05_gaming.BLOCK_RULES,
    *llm06_debt.BLOCK_RULES,
    *llm08_dedup.BLOCK_RULES,
)
FILE_RULES = canon02_boundaries.FILE_RULES
DEFAULT = TopdownConfig()
REQUIRE_TAGS = TopdownConfig(thresholds=ThresholdConfig(require_tier_tags=True))


def parse(source: str, path: str = "pkg/mod.py") -> ParsedFile:
    return build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)


def run(source: str, path: str = "pkg/mod.py", config: TopdownConfig = DEFAULT) -> list[Violation]:
    parsed = parse(source, path)
    return list(
        evaluate_parsed_file(parsed, config, block_rules=BLOCK_RULES, file_rules=FILE_RULES)
    )


def keys(violations: list[Violation]) -> list[str]:
    return [f"{v.rule}/{v.category}" if v.category else v.rule for v in violations]


def messages(violations: list[Violation], rule: str) -> list[str]:
    return [v.message for v in violations if v.rule == rule]


class Canon01LayoutTests(unittest.TestCase):
    def test_callee_above_caller_is_flagged_with_line_reference(self) -> None:
        found = run(
            """
            # [L1]
            def leaf():
                return 1

            # [L0]
            def entry():
                return leaf()
            """
        )
        self.assertEqual(keys(found), ["CANON-01/order"])
        self.assertEqual(
            found[0].message,
            ORDER_MESSAGES["callers-first"].format(name="entry", callee="leaf", line=2),
        )

    def test_missing_and_out_of_range_tier_tags(self) -> None:
        found = run(
            """
            def entry():
                return helper()

            def helper():
                return 1
            """,
            config=REQUIRE_TAGS,
        )
        self.assertEqual(keys(found), ["CANON-01/tier-tag", "CANON-01/tier-tag"])
        self.assertTrue(all("missing a tier signpost" in v.message for v in found))
        wrong = run(
            """
            # [L3]
            def entry():
                return helper()

            # [L0]
            def helper():
                return 1
            """,
            config=REQUIRE_TAGS,
        )
        self.assertIn("CANON-01/tier-tag", keys(wrong))
        self.assertTrue(any("'entry'" in v.message for v in wrong))

    def test_missing_tags_are_not_required_by_default(self) -> None:
        source = "def entry():\n    return helper()\n\ndef helper():\n    return 1\n"
        self.assertEqual(run(source), [])

    def test_require_tier_tags_false_silences_missing_tags(self) -> None:
        config = TopdownConfig(thresholds=ThresholdConfig(require_tier_tags=False))
        source = "def entry():\n    return helper()\n\ndef helper():\n    return 1\n"
        self.assertEqual(run(source, config=config), [])

    def test_function_length_uses_configured_limit(self) -> None:
        body = "\n".join(f"    x{i} = {i}" for i in range(9))
        source = f"def long():\n{body}\n"
        self.assertEqual(run(source), [])
        config, error = load_config_from_toml("[thresholds]\nmax_function_lines = 5\n", "")
        self.assertIsNone(error)
        found = run(source, config=config)
        self.assertEqual(keys(found), ["CANON-01/fn-lines"])
        self.assertEqual(found[0].measure, 9)
        self.assertIn("'long'", found[0].message)

    def test_multi_tag_violation_is_emitted_once_by_the_registry(self) -> None:
        found = run("# [L1]\n# [L2]\ndef only():\n    return 1\n")
        self.assertEqual([v.message for v in found].count(found[0].message), 1)
        self.assertIn("multiple tier tags", found[0].message)


class ModuleCeilingTests(unittest.TestCase):
    @staticmethod
    def lines(count: int) -> str:
        return "\n".join(f"value_{i} = {i}" for i in range(count)) + "\n"

    @staticmethod
    def functions(count: int) -> str:
        return "".join(f"def f{i}():\n    return {i}\n\n" for i in range(count))

    def test_code_line_ceiling_is_strictly_greater_than_800(self) -> None:
        self.assertEqual(keys(run(self.lines(800))), ["CANON-01/file-target"])
        found = run(self.lines(801))
        self.assertEqual(keys(found), ["CANON-01/file-lines"])
        self.assertEqual(found[0].measure, 801)

    def test_function_count_no_longer_flags(self) -> None:
        self.assertEqual(run(self.functions(40)), [])

    def test_legacy_max_module_functions_key_is_ignored(self) -> None:
        config, error = load_config_from_toml("[thresholds]\nmax_module_functions = 3\n", "")
        self.assertIsNone(error)
        self.assertEqual(run(self.functions(4), config=config), [])

    def test_member_functions_do_not_count_toward_a_ceiling(self) -> None:
        methods = "".join(f"    def m{i}(self):\n        return {i}\n" for i in range(16))
        self.assertEqual(run(f"class Box:\n{methods}"), [])

    def test_test_paths_and_comment_lines_are_exempt(self) -> None:
        self.assertEqual(run(self.lines(600), path="tests/test_big.py"), [])
        comments = "\n".join(f"# note {i}" for i in range(600)) + "\nvalue = 1\n"
        self.assertEqual(run(comments), [])

    def test_preamble_waiver_with_reason_is_consumed_without_stale_report(self) -> None:
        waiver = '# topdown-ignore(CANON-01, reason="generated table for tests")\n'
        self.assertEqual(run(waiver + self.lines(460)), [])
        bare = "# topdown-ignore(CANON-01)\n"
        self.assertTrue(run(bare + self.lines(460)))

    def test_rust_cfg_test_module_is_excluded_from_the_ceiling(self) -> None:
        fns = "".join(f"    fn t{i}() {{}}\n" for i in range(600))
        real = "".join(f"pub fn r{i}() {{}}\n" for i in range(450))
        masked = f"{real}\n#[cfg(test)]\nmod tests {{\n{fns}}}\n"
        self.assertEqual(run(masked, path="src/lib.rs"), [])
        plain = "".join(f"pub fn t{i}() {{}}\n" for i in range(1001))
        self.assertEqual(keys(run(plain, path="src/lib.rs")), ["CANON-01/file-lines"])


class Canon05FlowTests(unittest.TestCase):
    def test_nesting_depth_and_nested_function_are_separate_categories(self) -> None:
        found = run(
            """
            def deep(items):
                for item in items:
                    if item:
                        while item:
                            item -= 1

            def outer():
                def inner():
                    return 1
                return inner
            """
        )
        self.assertEqual(
            keys(found),
            ["CANON-05/nesting-depth", "CANON-05/nested-fn"],
        )
        self.assertIn("nesting depth 3 (target 2)", found[0].message)

    def test_category_toggle_disables_only_that_category(self) -> None:
        config = TopdownConfig(rules=RuleConfig({"CANON-05/nested-fn": False}))
        found = run(
            "def outer():\n    def inner():\n        return 1\n    return inner\n", config=config
        )
        self.assertEqual(found, [])

    def test_else_if_chains_do_not_deepen_nesting(self) -> None:
        source = (
            "export function f(a: number) {\n  if (a > 1) { return 1; }\n"
            "  else if (a > 0) { return 2; }\n  else { return 3; }\n}\n"
        )
        self.assertEqual(run(source, path="mod.ts"), [])

    def test_nested_ternary_python_typescript_and_swift(self) -> None:
        py = run("value = (1 if a else 2) if b else 3\n")
        self.assertEqual(keys(py), ["CANON-05/nested-ternary"])
        ts = run("const v = (a ? 1 : 2) ? 3 : 4;\n", path="mod.ts")
        self.assertEqual(keys(ts), ["CANON-05/nested-ternary"])
        swift = run("let v = a ? b ? 1 : 2 : 3\n", path="Mod.swift")
        self.assertEqual(keys(swift), ["CANON-05/nested-ternary"])

    def test_flat_ternaries_are_not_nested(self) -> None:
        self.assertEqual(run("value = 1 if a else 2\n"), [])
        self.assertEqual(run("const v = a ? 1 : 2;\nconst w = b ? 3 : 4;\n", path="mod.ts"), [])
        self.assertEqual(run("value = 1 if a else 2 if b else 3\n"), [])
        self.assertEqual(run("const v = a ? 1 : b ? 2 : 3;\n", path="mod.ts"), [])

    def test_nested_ternary_waiver_is_honored(self) -> None:
        source = (
            '# topdown-ignore(CANON-05/nested-ternary, reason="table lookup for tests")\n'
            "value = (1 if a else 2) if b else 3\n"
        )
        self.assertEqual(run(source), [])

    def test_complexity_measurement_and_hotspots(self) -> None:
        branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(16))
        parsed = parse(f"def busy(x):\n{branches}\n    return -1\n\ndef calm():\n    return 1\n")
        hotspots = canon05_flow.collect_cc_hotspots(parsed, DEFAULT)
        self.assertEqual([(h.name, h.line, h.complexity) for h in hotspots], [("busy", 1, 16)])
        self.assertEqual(hotspots[0].path, "pkg/mod.py")
        loose = TopdownConfig(thresholds=ThresholdConfig(max_complexity=16))
        self.assertEqual(canon05_flow.collect_cc_hotspots(parsed, loose), ())
        self.assertGreater(canon05_flow.complexity_mass(parsed), 12.0)

    def test_measure_function_complexity_counts_short_circuit_and_skips_nested(self) -> None:
        parsed = parse("def f(a, b):\n    return a and b or (1 if a else 2)\n")
        block = parsed.blocks[0]
        cc, sloc, mass = canon05_flow.measure_function_complexity(
            block.top_functions[0].node, block.source_bytes, block.spec
        )
        self.assertEqual((cc, sloc), (3, 2))
        self.assertEqual(mass, round(3 * 2**0.5, 2))

    def test_typescript_logical_operators_count(self) -> None:
        parsed = parse("function f(a, b, c) { return a && b || c; }\n", "mod.ts")
        block = parsed.blocks[0]
        cc, _, _ = canon05_flow.measure_function_complexity(
            block.top_functions[0].node, block.source_bytes, block.spec
        )
        self.assertEqual(cc, 2)


class Llm05GamingTests(unittest.TestCase):
    def gaming_lines(self, source: str, path: str = "pkg/mod.py") -> list[int]:
        return [item.line for item in run(source, path) if item.category == "gaming-name"]

    def test_single_caller_one_liner_split_is_flagged(self) -> None:
        single = "def run():\n    return build_part2()\n\n\ndef build_part2():\n    return 1\n"
        self.assertEqual(self.gaming_lines(single), [5])
        rust = "fn run() -> i64 {\n    fee_part2()\n}\n\nfn fee_part2() -> i64 {\n    1\n}\n"
        self.assertEqual(self.gaming_lines(rust, "src/g.rs"), [5])
        ts = (
            "function run() {\n  return feeHelper();\n}\n\nfunction feeHelper() {\n  return 1;\n}\n"
        )
        self.assertEqual(self.gaming_lines(ts, "src/g.ts"), [5])

    def test_caller_count_is_distinct_calling_functions(self) -> None:
        two_callers = (
            "def a():\n    return build_part2()\n\n\n"
            "def b():\n    return build_part2()\n\n\n"
            "def build_part2():\n    return 1\n"
        )
        self.assertEqual(self.gaming_lines(two_callers), [])
        # Two calls from one function are still one caller; a module-level call is a caller too.
        same_caller = (
            "def run():\n    return build_part2() + build_part2()\n\n\n"
            "def build_part2():\n    return 1\n"
        )
        self.assertEqual(self.gaming_lines(same_caller), [5])
        module_level = "def build_part2():\n    return 1\n\n\nVALUE = build_part2()\n"
        self.assertEqual(self.gaming_lines(module_level), [1])

    def test_zero_callers_long_bodies_plain_names_and_self_recursion(self) -> None:
        self.assertEqual(self.gaming_lines("def build_part2():\n    return 1\n"), [])
        long_body = (
            "def run():\n    return build_part2(1)\n\n\n"
            "def build_part2(x):\n    a = x + 1\n    b = a + 1\n    c = b + 1\n"
            "    d = c + 1\n    e = d + 1\n    return e\n"
        )
        self.assertEqual(self.gaming_lines(long_body), [])
        plain = "def run():\n    return build()\n\n\ndef build():\n    return 1\n"
        self.assertEqual(self.gaming_lines(plain), [])
        recursive = (
            "def run():\n    return build_part2(3)\n\n\n"
            "def build_part2(n):\n    return build_part2(n - 1) if n else 0\n"
        )
        self.assertEqual(self.gaming_lines(recursive), [5])

    def test_c_dereference_lines_are_code_not_comments(self) -> None:
        # Six code lines, one of them `*p = 1;`: over the five-line limit, so not a split.
        six = (
            "int run(int *p) {\n    return fee_part2(p);\n}\n\n"
            "int fee_part2(int *p) {\n    *p = 1;\n    int a = 2;\n    int b = a + 1;\n"
            "    int c = b + 1;\n    int d = c + 1;\n    return d;\n}\n"
        )
        self.assertEqual(self.gaming_lines(six, "src/g.c"), [])
        # Five code lines, one of them `*p = 1;`: at the limit with one caller, so flagged.
        five = (
            "int run(int *p) {\n    return fee_part2(p);\n}\n\n"
            "int fee_part2(int *p) {\n    *p = 1;\n    int a = 2;\n    int b = a + 1;\n"
            "    int c = b + 1;\n    return c;\n}\n"
        )
        self.assertEqual(self.gaming_lines(five, "src/g.c"), [5])

    def test_block_comment_continuation_lines_are_not_code(self) -> None:
        # Five code lines plus a four-line block comment: its `*` lines are comment text.
        source = (
            "int run(int *p) {\n    return fee_part2(p);\n}\n\n"
            "int fee_part2(int *p) {\n    /* first\n     * second\n     * third\n     */\n"
            "    *p = 1;\n    int a = 2;\n"
            "    int b = a + 1;\n    int c = b + 1;\n    return c;\n}\n"
        )
        self.assertEqual(self.gaming_lines(source, "src/g.c"), [5])

    def test_packed_statements_and_inline_conditionals(self) -> None:
        packed = run("a = 1; b = 2\n")
        self.assertEqual(keys(packed), ["LLM-05/line-packing"])
        self.assertIn("Multiple statements packed", packed[0].message)
        # Ternary expressions are not statements, so two on one line are not packing.
        self.assertEqual(run("x = (1 if a else 2) + (3 if b else 4)\n"), [])
        inline = run("def f(a):\n    if a: b = 1\n    return 0\n")
        self.assertEqual(keys(inline), ["LLM-05/line-packing"])
        self.assertIn("Inline conditional body", inline[0].message)

    def test_packing_toggle(self) -> None:
        config = TopdownConfig(rules=RuleConfig({"LLM-05": False}))
        self.assertEqual(run("a = 1; b = 2\n", config=config), [])


class Llm06TodoTests(unittest.TestCase):
    def todo_lines(self, comment: str, path: str = "pkg/mod.py") -> list[int]:
        found = run(f"# {comment}\nvalue = 1\n", path=path)
        return [v.line for v in found if v.category == "unlinked-todo"]

    def test_unlinked_marker_is_flagged_and_links_are_accepted(self) -> None:
        self.assertEqual(self.todo_lines("TODO: fix this"), [1])
        self.assertEqual(self.todo_lines("FIXME later"), [1])
        for link in ("#123", "PROJ-42", "https://x.dev/1", "gh-9", "issue #7", "ABC-1"):
            self.assertEqual(self.todo_lines(f"TODO {link}"), [], link)

    def test_rule_and_standard_identifiers_are_not_ticket_links(self) -> None:
        for token in (
            "CANON-01",
            "LLM-05",
            "UTF-8",
            "PEP-8",
            "ISO-8601",
            "HTTP-404",
            "RFC-2119",
            "CVE-2024-1",
        ):
            self.assertEqual(self.todo_lines(f"TODO per {token}"), [1], token)

    def test_ticket_embedded_in_a_longer_prefix_still_links(self) -> None:
        self.assertEqual(self.todo_lines("TODO XCANON-1"), [])

    def test_test_paths_are_exempt(self) -> None:
        self.assertEqual(self.todo_lines("TODO: fix this", path="tests/test_mod.py"), [])

    def test_rust_cfg_test_comment_lines_are_skipped(self) -> None:
        source = (
            "// TODO real debt\npub fn real() {}\n\n#[cfg(test)]\nmod tests {\n"
            "    // TODO fine inside tests\n    fn t() {}\n}\n"
        )
        found = [v for v in run(source, path="src/lib.rs") if v.category == "unlinked-todo"]
        self.assertEqual([v.line for v in found], [1])

    def test_multiline_comment_reports_each_marker_line(self) -> None:
        source = "/* TODO one\n   FIXME two\n   TODO #1 ok */\nexport const a = 1;\n"
        found = [v for v in run(source, path="mod.ts") if v.category == "unlinked-todo"]
        self.assertEqual([v.line for v in found], [1, 2])


class Llm06DeadPrivateTests(unittest.TestCase):
    def dead(self, source: str, path: str = "pkg/mod.py") -> list[str]:
        return [
            v.message.split("'")[1] for v in run(source, path=path) if v.category == "dead-private"
        ]

    def test_python_guards(self) -> None:
        source = """
            __all__ = ["_exported"]

            def _unused():
                return 1

            def _used():
                return 2

            def _exported():
                return 3

            def _referenced_by_name():
                return 4

            @decorator
            def _decorated():
                return 5

            def __dunder__():
                return 6

            def _recursive(n):
                return _recursive(n - 1)

            REGISTRY = [_referenced_by_name]

            def public():
                return _used()
            """
        # `_unused` and `_recursive` (it only calls itself) are the survivors; every guard holds.
        self.assertEqual(self.dead(source), ["_unused", "_recursive"])

    def test_python_dead_private_is_a_warn_and_typescript_stays_a_block(self) -> None:
        python_levels = [
            v.level for v in run("def _unused():\n    return 1\n") if v.category == "dead-private"
        ]
        self.assertEqual(python_levels, ["warn"])
        typescript_levels = [
            v.level
            for v in run("function _unused(): number { return 1; }\n", "mod.ts")
            if v.category == "dead-private"
        ]
        self.assertEqual(typescript_levels, ["block"])

    def test_python_overload_stubs_are_not_candidates(self) -> None:
        source = """
            from typing import overload

            @overload
            def _pick(x: int) -> int: ...
            @overload
            def _pick(x: str) -> str: ...
            def _pick(x):
                return x
            """
        self.assertEqual(self.dead(source), [])

    def test_typescript_exports_are_public(self) -> None:
        source = (
            "export function shown() { return 1; }\n"
            "function hidden() { return 2; }\n"
            "function used() { return 3; }\n"
            "export const run = () => used();\n"
        )
        self.assertEqual(self.dead(source, "mod.ts"), ["hidden"])

    def test_rust_pub_main_and_attributes_are_not_private(self) -> None:
        source = (
            "pub fn api() {}\nfn main() {}\n#[test]\nfn checked() {}\nfn orphan() {}\n"
            "fn used() {}\npub fn caller() { used(); }\n"
        )
        self.assertEqual(self.dead(source, "src/lib.rs"), ["orphan"])

    def test_swift_only_explicit_private_is_candidate(self) -> None:
        source = "private func gone() {}\nfunc shown() {}\nprivate func kept() {}\nkept()\n"
        self.assertEqual(self.dead(source, "Mod.swift"), ["gone"])

    def test_go_and_test_files_are_skipped(self) -> None:
        self.assertEqual(self.dead("package main\n\nfunc hidden() {}\n", "main.go"), [])
        unused_py = "def _unused():\n    return 1\n"
        self.assertEqual(self.dead(unused_py, "src/x.py"), ["_unused"])
        self.assertEqual(self.dead(unused_py, "tests/test_x.py"), [])
        unused_ts = "function _unused(): number { return 1; }\n"
        self.assertEqual(self.dead(unused_ts, "src/x.ts"), ["_unused"])
        self.assertEqual(self.dead(unused_ts, "tests/a.test.ts"), [])

    def test_svelte_markup_reference_counts_as_use(self) -> None:
        source = (
            '<script lang="ts">\n  function _onClick() { return 1; }\n'
            "  function _orphan() { return 2; }\n</script>\n"
            "<button on:click={_onClick}>go</button>\n"
        )
        self.assertEqual(self.dead(source, "Comp.svelte"), ["_orphan"])


class Llm08DuplicateTests(unittest.TestCase):
    BODY = """
    def {name}(rows, key):
        out = []
        for row in rows:
            value = row.get(key)
            if value is None:
                continue
            out.append(value)
        return out
    """

    def test_alpha_renamed_duplicate_leaf_is_flagged_once(self) -> None:
        first = self.BODY.format(name="collect")
        second = self.BODY.format(name="gather").replace("rows", "items").replace("out", "acc")
        found = [v for v in run(first + "\n" + second) if v.rule == "LLM-08"]
        self.assertEqual([v.category for v in found], ["duplicate-leaf"])
        self.assertIn("'gather'", found[0].message)
        self.assertIn("'collect'", found[0].message)

    def test_distinct_bodies_and_short_bodies_are_not_duplicates(self) -> None:
        other = self.BODY.format(name="other").replace("is None", "is not None")
        found = [v for v in run(self.BODY.format(name="a") + "\n" + other) if v.rule == "LLM-08"]
        self.assertEqual(found, [])
        short = "def a():\n    return 1\n\ndef b():\n    return 1\n"
        self.assertEqual([v for v in run(short) if v.rule == "LLM-08"], [])

    def test_l0_tagged_functions_are_exempt(self) -> None:
        first = "# [L0]\n" + self.BODY.format(name="a").lstrip("\n")
        second = "# [L0]\n" + self.BODY.format(name="b").lstrip("\n")
        self.assertEqual([v for v in run(first + "\n" + second) if v.rule == "LLM-08"], [])


class Canon02BoundaryTests(unittest.TestCase):
    @staticmethod
    def config(**overrides: object) -> TopdownConfig:
        base = {"pure_dirs": ("core",), "shell_dirs": ("shell",), "exhaustive_dirs": False}
        return TopdownConfig(boundaries=BoundaryConfig(**{**base, **overrides}))  # type: ignore[arg-type]

    def run_file(self, source: str, path: str, config: TopdownConfig) -> list[Violation]:
        return run(source, path=path, config=config)

    def test_io_and_shell_imports_in_pure_dirs(self) -> None:
        source = "import subprocess\nfrom pkg.shell import runner\nimport json\n"
        found = self.run_file(source, "core/a.py", self.config())
        self.assertEqual(keys(found), ["CANON-02/io-import", "CANON-02/shell-import"])
        self.assertEqual(found[0].message, IO_MESSAGE.format(target="subprocess"))
        self.assertEqual(found[1].message, SHELL_MESSAGE.format(target="pkg.shell"))

    def test_files_outside_pure_dirs_are_unchecked(self) -> None:
        found = self.run_file("import subprocess\n", "shell/a.py", self.config())
        self.assertEqual(found, [])

    def test_extra_imports_and_default_disable(self) -> None:
        cfg = self.config(extra_io_imports=("redis",), use_default_io_imports=False)
        found = self.run_file("import subprocess\nimport redis\n", "core/a.py", cfg)
        self.assertEqual([v.line for v in found], [2])

    def test_waiver_on_the_line_above_suppresses_and_is_not_stale(self) -> None:
        source = '# topdown-ignore(CANON-02, reason="bootstrap for tests")\nimport subprocess\n'
        self.assertEqual(self.run_file(source, "core/a.py", self.config()), [])

    def test_unused_canon02_waiver_is_reported_stale(self) -> None:
        source = '# topdown-ignore(CANON-02, reason="old for tests")\nimport json\n'
        found = self.run_file(source, "core/a.py", self.config())
        self.assertEqual(keys(found), ["CANON-08/stale-waiver"])

    def test_exhaustive_dirs_flags_unmapped_directories_only(self) -> None:
        cfg = self.config(exhaustive_dirs=True)
        found = self.run_file("x = 1\n", "misc/a.py", cfg)
        self.assertEqual(keys(found), ["CANON-02/unmapped-dir"])
        self.assertIn("Directory 'misc' is unmapped", found[0].message)
        self.assertEqual(self.run_file("x = 1\n", "core/a.py", cfg), [])
        self.assertEqual(self.run_file("x = 1\n", "shell/a.py", cfg), [])
        self.assertEqual(self.run_file("x = 1\n", "root.py", cfg), [])
        self.assertEqual(self.run_file("x = 1\n", "tests/test_a.py", cfg), [])
        self.assertEqual(self.run_file("x = 1\n", "../outside/a.py", cfg), [])

    def test_exclude_dirs_count_as_mapped_and_toggle_off_works(self) -> None:
        cfg = TopdownConfig(
            boundaries=BoundaryConfig(pure_dirs=("core",), exhaustive_dirs=True),
            exclude_dirs=("gen",),
        )
        self.assertEqual(self.run_file("x = 1\n", "gen/a.py", cfg), [])
        off = TopdownConfig(
            boundaries=cfg.boundaries, rules=RuleConfig({"CANON-02/unmapped-dir": False})
        )
        self.assertEqual(self.run_file("x = 1\n", "misc/a.py", off), [])

    def test_unmapped_dir_waiver_on_line_one(self) -> None:
        source = '# topdown-ignore(CANON-02/unmapped-dir, reason="scratch for tests")\nx = 1\n'
        cfg = self.config(exhaustive_dirs=True)
        self.assertEqual(self.run_file(source, "misc/a.py", cfg), [])

    def test_check_boundaries_honors_category_toggles(self) -> None:
        parsed = parse("import subprocess\n", "core/a.py")
        outcome = canon02_boundaries.check_boundaries(parsed, self.config())
        self.assertEqual(keys(list(outcome.violations)), ["CANON-02/io-import"])
        off = TopdownConfig(
            boundaries=self.config().boundaries, rules=RuleConfig({"CANON-02/io-import": False})
        )
        self.assertEqual(canon02_boundaries.check_boundaries(parsed, off).violations, ())

    def test_svelte_script_imports_use_file_global_lines(self) -> None:
        source = '<div></div>\n<script lang="ts">\n  import fs from "fs";\n</script>\n'
        found = self.run_file(source, "core/Comp.svelte", self.config())
        self.assertEqual([(v.line, v.category) for v in found], [(3, "io-import")])


if __name__ == "__main__":
    unittest.main()
