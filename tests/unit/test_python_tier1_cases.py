"""Tier-1 Python engine checks that conformance JSON cannot express.

Finding-level expectations ("this Python snippet gives these violations") live in
tests/conformance/cases/python.json. Conformance steps check violations by presence, so the exact
counts, exact line lists and clean negatives that the JSON cannot assert also live here. What
stays here: outline helper return shapes, parse-tree waiver directives, Violation metadata
defaults, and the unreadable-bytes exit (conformance case files are text only, so raw invalid
UTF-8 cannot be written there).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from topdown.core.lang_adapters import adapter_for
from topdown.core.models import Violation, format_rule_label

from ._oracle import check_source, outline_rows, parse, run_cli


class TestCheckPython(unittest.TestCase):
    def test_invalid_utf8_exits_2_without_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_utf8 = Path(tmp_dir) / "bad_utf8.py"
            bad_utf8.write_bytes(b"\xff\xfe\x00\x00")
            for flags in ((), ("--json",)):
                proc = run_cli(*flags, str(bad_utf8), cwd=Path(tmp_dir))
                self.assertEqual(proc.returncode, 2, msg=str(flags))
                self.assertIn("unreadable source file", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_overload_stubs_excluded_and_headers_absorbed(self) -> None:
        overloaded = (
            "import typing\n"
            "from typing import overload\n\n"
            "# [entry] Orchestrator\n"
            "def run_pipeline(raw_value: str) -> str:\n"
            "    return parse_value(raw_value.strip())\n\n"
            "# [entry] Leaf parser\n"
            '# topdown-ignore(CANON-03, reason="legacy overloaded positional signature")\n'
            "@overload\n"
            "def parse_value(val: int, p2: int, p3: int, x: int, p4: int) -> int: ...\n"
            "@typing.overload\n"
            "def parse_value(val: str, p2: int, p3: int, x: int, p4: int) -> str: ...\n"
            "def "
            "parse_value(val: "
            "int | str, p2: int = 0, p3: int = 0, extra: int = 0, more: int = 0) -> int | str:\n"
            "    return val if p2 or p3 or extra or more else val\n\n"
            "class Formatter:\n"
            '    # topdown-ignore(CANON-03, reason="legacy method overload")\n'
            "    @overload\n"
            "    def format_cell(self, raw: int, p2: int, p3: int, p4: int, p5: int) -> str: ...\n"
            "    @typing.overload\n"
            "    def format_cell(self, raw: str, p2: int, p3: int, p4: int, p5: int) -> str: ...\n"
            " "
            " "
            " "
            " "
            "def "
            "format_cell(self, raw: int | str, p2: int = 0, p3: int = 0, p4: int = 0, "
            "p5: int = 0) -> str:\n"
            "        return str(raw) if p2 or p3 or p4 or p5 else str(raw)\n"
        )
        outline = outline_rows(overloaded, "ov.py")
        self.assertEqual([entry["name"] for entry in outline], ["run_pipeline", "parse_value"])
        self.assertEqual(outline[1]["declared_tier"], "L0")

        non_contiguous = (
            "from typing import overload\n\n"
            "# [entry] Interrupted header\n"
            "@overload\n"
            "def parse_value(val: int) -> int: ...\n\n"
            "SENTINEL = 1\n\n"
            "def parse_value(val: int | str) -> int | str:\n"
            "    return val\n"
        )
        nc_outline = outline_rows(non_contiguous, "ov_nc.py")
        self.assertIsNone(nc_outline[0]["declared_tier"])

    def test_duplicate_top_level_names_are_isolated(self) -> None:
        dup_source = (
            "# [entry] Entrypoint\n"
            "def run_job(amount_cents: int) -> int:\n"
            "    return render_value(amount_cents + 1)\n\n"
            "# [entry] First variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return double_amount(amount_cents) + 1\n\n"
            "# Second variant\n"
            "def render_value(amount_cents: int) -> int:\n"
            "    return amount_cents + 1\n\n"
            "# Leaf\n"
            "def double_amount(amount_cents: int) -> int:\n"
            "    return amount_cents * 2\n"
        )
        outline = outline_rows(dup_source, "dup_names.py")
        self.assertEqual(len(outline), 4)
        self.assertEqual(outline[0]["callees"], ["render_value"])
        self.assertEqual(outline[1]["declared_tier"], "L0")
        self.assertEqual(outline[1]["callers"], ["run_job"])
        self.assertEqual(outline[1]["callees"], ["double_amount"])
        self.assertIsNone(outline[2]["declared_tier"])
        self.assertEqual(outline[2]["callers"], ["run_job"])
        self.assertEqual(outline[2]["callees"], [])
        self.assertEqual(outline[3]["callers"], ["render_value"])

    def test_decorator_calls_excluded_from_local_calls(self) -> None:
        source = (
            "def make_decorator(config: dict[str, str]):\n"
            "    return lambda fn: fn if config else fn\n\n"
            "def build_config() -> dict[str, str]:\n"
            '    return {"mode": "strict"}\n\n'
            "def make_type() -> type[str]:\n"
            "    return str\n\n"
            "# [L0] Orchestrator\n"
            "@make_decorator(build_config())\n"
            "def run_handler(\n"
            "    raw_text: make_type(),\n"
            "    suffix: str = default_suffix(),\n"
            "    *,\n"
            "    prefix: str = default_prefix(),\n"
            ") -> make_type():\n"
            "    return prefix + finish_task(raw_text) + suffix\n\n"
            "# [L3] Leaf\n"
            "@make_decorator(build_config())\n"
            "def finish_task(raw_text: make_type()) -> make_type():\n"
            "    return raw_text.strip()\n\n"
            "# [L3] Default suffix\n"
            "def default_suffix() -> str:\n"
            '    return "!"\n\n'
            "# [L3] Default prefix\n"
            "def default_prefix() -> str:\n"
            '    return ">"\n'
        )
        outline = outline_rows(source, "dec_calls.py")
        handler_row = next(row for row in outline if row["name"] == "run_handler")
        finish_row = next(row for row in outline if row["name"] == "finish_task")
        self.assertEqual(
            handler_row["callees"], ["default_prefix", "default_suffix", "finish_task"]
        )
        self.assertEqual(finish_row["callees"], [])

    def test_violation_metadata_rendering_and_category_waivers(self) -> None:
        default_v = Violation("app.py", 1, "CANON-01", "msg")
        self.assertEqual((default_v.category, default_v.confidence), (None, "structural"))
        self.assertEqual(format_rule_label(default_v.rule, default_v.category), "[CANON-01]")
        self.assertEqual(format_rule_label("CANON-03", "arity"), "[CANON-03/arity]")
        self.assertEqual(format_rule_label("CANON-03", "tuple-width"), "[CANON-03/tuple-width]")

        wide = "-> tuple[int, int, int, int]:\n    return (1, 2, 3, 4)\n"
        source = (
            '# topdown-ignore(CANON-03/tuple-width, reason="preserve CANON-03/arity for tests")\n'
            f"def waived_tuple() {wide}\n"
            '# topdown-ignore(CANON-03/bogus, reason="unknown category for tests")\n'
            f"def bogus_waiver() {wide}\n"
            '# topdown-ignore(CANON-03, reason="rule-level for tests")\n'
            f"def rule_waiver() {wide}"
        )
        found = [(v.line, v.rule, v.category) for v in check_source(source, "app.py")]
        # A category waiver covers only that category, an unknown category waives nothing, and
        # a rule-level waiver covers every category of the rule.
        self.assertEqual(found, [(6, "CANON-03", "tuple-width")])

        arity_src = (
            '# topdown-ignore(CANON-03/arity, reason="positional signature for tests")\n'
            "def many(first: int, second: int, third: int, fourth: int, fifth: int) "
            "-> tuple[int, int, int, int]:\n"
            "    return (first, second, third, fourth + fifth)\n"
        )
        remaining = [(v.line, v.category) for v in check_source(arity_src, "arity.py")]
        self.assertEqual(remaining, [(2, "tuple-width")])

    def test_malformed_category_tokens_do_not_promote_to_rule_waivers(self) -> None:
        malformed_tokens = (
            "CANON-03/tuple_width",
            "CANON-03/TupleWidth",
            "CANON-03/arity/extra",
            "CANON-03/",
            "CANON-03-foo",
        )
        for token in malformed_tokens:
            src = (
                f'# topdown-ignore({token}, reason="malformed category for tests")\n'
                "def keep_tuple() -> tuple[int, int, int, int]:\n"
                "    return (1, 2, 3, 4)\n"
            )
            (block,) = parse(src, "malformed.py").blocks
            self.assertEqual(block.directives[1].rules, frozenset(), msg=token)
            self.assertFalse(block.directives[1].is_wildcard, msg=token)

        valid_src = (
            '# topdown-ignore(CANON-03, CANON-03/tuple-width, reason="valid comma for tests")\n'
            "def waived_tuple() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n\n"
            '# topdown-ignore(reason="valid space and paren", (CANON-03 CANON-03/tuple-width))\n'
            "def waived_space_paren() -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n"
        )
        (valid_block,) = parse(valid_src, "valid.py").blocks
        for directive_line in (1, 5):
            valid_directive = valid_block.directives[directive_line]
            self.assertEqual(valid_directive.rules, frozenset({"CANON-03", "CANON-03/tuple-width"}))
            self.assertFalse(valid_directive.is_wildcard)

    def test_single_char_tuple_loop_target_flags_llm03(self) -> None:
        bad_loop = (
            "def list_names(names: list[str]) -> list[str]:\n"
            "    lines: list[str] = []\n"
            "    for q, n in enumerate(names):\n"
            '        lines.append(f"{q}: {n}")\n'
            "    return lines\n"
        )
        self.assertIn("LLM-03", [finding.rule for finding in check_source(bad_loop, "sc1.py")])

    def test_pytest_branch_in_tests_path_is_not_llm07(self) -> None:
        prod_pytest = (
            "import os\n\n"
            "def send_email(address: str) -> str:\n"
            '    if os.getenv("PYTEST_CURRENT_TEST"):\n'
            '        return "stub"\n'
            "    return address\n"
        )
        self.assertEqual(check_source(prod_pytest, "tests/test_mailer.py"), [])

    def test_helper_suffix_split_flags_llm05_at_def_line(self) -> None:
        # A helper-suffixed name is a split only with one caller and a body of at most 5 lines.
        bad_helper = (
            "def run(amount_cents: int) -> int:\n"
            "    return fee_helper(amount_cents)\n\n\n"
            "def fee_helper(amount_cents: int) -> int:\n    return amount_cents + 1\n"
        )
        good_name = (
            "def run(amount_cents: int) -> int:\n"
            "    return calculate_fee_cents(amount_cents)\n\n\n"
            "def calculate_fee_cents(amount_cents: int) -> int:\n    return amount_cents + 1\n"
        )
        helper_gaming = [
            finding for finding in check_source(bad_helper, "ag2.py") if finding.rule == "LLM-05"
        ]
        self.assertEqual([finding.line for finding in helper_gaming], [5])
        good_gaming = [
            finding for finding in check_source(good_name, "ag3.py") if finding.rule == "LLM-05"
        ]
        self.assertEqual(good_gaming, [])

    def test_state_candidate_frozen_dataclass_and_exact_counts(self) -> None:
        bad_dataclass = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class FetchState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
        )
        init_and_locals = (
            "class FetchController:\n"
            "    def __init__(self) -> None:\n"
            "        self.is_loading = False\n"
            "        self.is_error = False\n\n"
            "def run_request() -> bool:\n"
            "    is_loading = True\n"
            "    is_error = False\n"
            "    return is_loading or is_error\n"
        )
        class_ignore_does_not_hide_method = (
            '# topdown-ignore(CANON-03, reason="legacy state class")\n'
            "class LegacyController:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
            "    def compute(self, a1: int, a2: int, a3: int, a4: int, a5: int) -> int:\n"
            "        return a1 + a2 + a3 + a4 + a5\n"
        )
        self.assertIn(
            "CANON-03", [finding.rule for finding in check_source(bad_dataclass, "state.py")]
        )
        init_findings = [
            finding
            for finding in check_source(init_and_locals, "init.py")
            if finding.rule == "CANON-03"
        ]
        self.assertEqual(len(init_findings), 2)
        self.assertEqual(
            [finding.line for finding in check_source(class_ignore_does_not_hide_method, "cls.py")],
            [5],
        )

    def test_three_positional_with_keyword_only_is_arity_clean(self) -> None:
        good_kw = (
            "def fn_good(first: int, second: int, third: int, *, fourth: int, fifth: int) -> int:\n"
            "    return first + second + third + fourth + fifth\n"
        )
        self.assertEqual(check_source(good_kw, "p2.py"), [])

    def test_llm08_short_and_l0_pairs_clean_and_two_tier_once(self) -> None:
        short_with_doc = (
            "def short_one(raw_text: str) -> str:\n"
            '    """Long\n    multi-line\n    docstring."""\n'
            "    # comment line\n\n"
            "    step_one = raw_text.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace('-', '_')\n"
            "    step_four = step_three.title()\n"
            "    return step_four\n\n"
            "def short_two(input_str: str) -> str:\n"
            '    """Another\n    multi-line\n    docstring."""\n'
            "    # comment line\n\n"
            "    part_one = input_str.strip()\n"
            "    part_two = part_one.lower()\n"
            "    part_three = part_two.replace('-', '_')\n"
            "    part_four = part_three.title()\n"
            "    return part_four\n"
        )
        l0_exempt = (
            "# [L0] Adapter A\n"
            "def fetch_alpha(endpoint: str) -> str:\n"
            "    step_one = endpoint.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '')\n"
            "    step_four = step_three.removeprefix('http://')\n"
            "    step_five = step_four.removesuffix('/')\n"
            "    return step_five\n\n"
            "# [L0] Adapter B\n"
            "def fetch_beta(target_url: str) -> str:\n"
            "    step_one = target_url.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '')\n"
            "    step_four = step_three.removeprefix('http://')\n"
            "    step_five = step_four.removesuffix('/')\n"
            "    return step_five\n"
        )
        untagged_two_tier = (
            "# [L0] Entry\n"
            "def run_two_tier(first_text: str, second_text: str) -> tuple[str, str]:\n"
            "    return clean_alpha(first_text), clean_beta(second_text)\n\n"
            "def clean_alpha(raw_text: str) -> str:\n"
            "    step_one = raw_text.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '_')\n"
            "    step_four = step_three.removeprefix('pre_')\n"
            "    step_five = step_four.removesuffix('_post')\n"
            "    return step_five\n\n"
            "def clean_beta(other_text: str) -> str:\n"
            "    step_one = other_text.strip()\n"
            "    step_two = step_one.lower()\n"
            "    step_three = step_two.replace(' ', '_')\n"
            "    step_four = step_three.removeprefix('pre_')\n"
            "    step_five = step_four.removesuffix('_post')\n"
            "    return step_five\n"
        )
        self.assertEqual(check_source(short_with_doc, "short.py"), [])
        self.assertEqual(check_source(l0_exempt, "l0_exempt.py"), [])
        two_tier_findings = [
            finding
            for finding in check_source(untagged_two_tier, "two_tier.py")
            if finding.rule == "LLM-08"
        ]
        self.assertEqual(len(two_tier_findings), 1)

    def test_canon03_generic_count_and_clean_signatures(self) -> None:
        bad_code = (
            "from typing import Optional\n\n"
            "def deep_return(\n"
            "    matrix: dict[str, dict[str, list[set[int]]]],\n"
            ") -> dict[tuple[tuple[str, list[int]], tuple[str, int]], int]:\n"
            "    state: tuple[int, int, int, int, bool, list[str]] = (1, 2, 3, 4, True, [])\n"
            "    return {}\n\n"
            "def wide_return() -> tuple[str, int, bool, float]:\n"
            "    return ('a', 1, True, 2.0)\n\n"
            '# topdown-ignore(CANON-03, reason="external wire format")\n'
            "def suppressed_wide() -> tuple[str, int, bool, float]:\n"
            "    return ('a', 1, True, 2.0)\n"
        )
        violations = [
            finding for finding in check_source(bad_code, "types.py") if finding.rule == "CANON-03"
        ]
        self.assertEqual(len(violations), 4, msg=str(violations))
        good_code = (
            "from typing import Callable, Optional, TypeAlias\n\n"
            "DeepMap = dict[tuple[tuple[str, int], tuple[str, int]], int]\n"
            "WideRow: TypeAlias = tuple[int, int, int, int]\n"
            "type Pep695Wide = tuple[int, int, int, int]\n\n"
            "def clean_signatures(\n"
            "    grouped: dict[str, list[int]],\n"
            "    pairs: list[tuple[str, int]],\n"
            "    callback: Callable[[int, str], bool],\n"
            ") -> Optional[dict[str, list[int]]]:\n"
            "    maybe: dict[str, list[int]] | None = None\n"
            "    variadic: tuple[str, ...] = ('a', 'b')\n"
            "    triple: tuple[str, int, bool] = ('a', 1, True)\n"
            "    return maybe\n"
        )
        good_violations = [
            finding
            for finding in check_source(good_code, "clean_types.py")
            if finding.rule == "CANON-03"
        ]
        self.assertEqual(good_violations, [], msg=str(good_violations))

    def test_module_size_exact_findings_and_llm05_packing_count(self) -> None:
        monolith = "\n".join(
            f"def fn_{idx}(value: int) -> int:\n"
            + "".join(f"    step_{step} = value + {step}\n" for step in range(28))
            + "    return value\n"
            for idx in range(16)
        )
        size_findings = _canon01_at_line_one(monolith, "src/big.py")
        self.assertEqual(len(size_findings), 1)
        self.assertEqual(_canon01_at_line_one(monolith, "tests/test_big.py"), [])
        waived = '# topdown-ignore(CANON-01, reason="standalone CLI for tests")\n' + monolith
        self.assertEqual(_canon01_at_line_one(waived, "src/big.py"), [])
        table_only = (
            "\n".join(f"ENTRY_{idx} = {idx}" for idx in range(470))
            + "\ndef lookup(key: int) -> int:\n    return key\n"
        )
        # Wave 6 Design Call 5: the module ceiling is a hard OR, so 470 constant lines now fail
        # even with a single function (the legacy script needed BOTH limits exceeded).
        table_findings = [
            (finding.line, finding.rule)
            for finding in check_source(table_only, "src/table.py")
            if finding.rule == "CANON-01"
        ]
        self.assertEqual(table_findings, [(1, "CANON-01")])

        packed = (
            "def cramped(flag_a: bool, flag_b: bool) -> int:\n"
            "    first = 1; second = 2\n"
            "    pair = (1 if flag_a else 2, 3 if flag_b else 4)\n"
            "    return first + second + pair[0]\n"
        )
        llm05 = [
            finding for finding in check_source(packed, "src/packed.py") if finding.rule == "LLM-05"
        ]
        # Only `first = 1; second = 2` is packed; the ternary pair is an expression.
        self.assertEqual(len(llm05), 1, msg=str(llm05))

    def test_l0_l1_l3_tier_chain_with_l0_adapter_is_clean(self) -> None:
        valid_with_l0_adapter = (
            "# [entry] Orchestrator\n"
            "def run_job(job_id: str) -> str:\n"
            "    raw = fetch_payload(job_id)\n"
            "    return transform_payload(raw)\n\n"
            "# [entry] I/O Adapter Leaf\n"
            "def fetch_payload(job_id: str) -> str:\n"
            "    return job_id\n\n"
            "# Pure Workflow\n"
            "def transform_payload(raw: str) -> str:\n"
            "    return normalize_text(raw).lower()\n\n"
            "# Leaf Primitive\n"
            "def normalize_text(raw: str) -> str:\n"
            "    return raw.strip()\n"
        )
        self.assertEqual(check_source(valid_with_l0_adapter, "ok.py"), [])

    def test_tier_tag_single_l1_l0_finding_and_no_l4_text(self) -> None:
        untagged_calling_entry = (
            "def workflow(count: int) -> int:\n"
            "    return middle(count)\n\n"
            "# [entry] Invalid [entry] below untagged caller\n"
            "def middle(count: int) -> int:\n"
            "    return count + 1\n"
        )
        entry_viols = [
            finding
            for finding in check_source(untagged_calling_entry, "l1_l0.py")
            if finding.rule == "CANON-01"
        ]
        self.assertEqual(
            [(finding.line, finding.category) for finding in entry_viols],
            [(1, "l0-caller"), (5, "tier-tag")],
        )

        entry_deep_chain = (
            "# [entry] Start\n"
            "def mid_step(count: int) -> int:\n"
            "    return sub_step(count)\n\n"
            "def sub_step(count: int) -> int:\n"
            "    return inner_leaf(count)\n\n"
            "# [entry] Invalid [entry] at dist 2\n"
            "def inner_leaf(count: int) -> int:\n"
            "    return count + 1\n"
        )
        chain_viols = [
            finding
            for finding in check_source(entry_deep_chain, "no_l4.py")
            if finding.rule == "CANON-01"
        ]
        self.assertTrue(chain_viols)
        for finding in chain_viols:
            self.assertNotIn("L4", finding.message)
        leaf_msgs = [
            finding.message
            for finding in chain_viols
            if finding.line == 9 and finding.category == "tier-tag"
        ]
        self.assertEqual(len(leaf_msgs), 1)
        self.assertIn("outside the outer layer", leaf_msgs[0])
        self.assertIn("[entry]", leaf_msgs[0])


class TestCheckPythonFieldReport(unittest.TestCase):
    def test_field_report_arity_and_type_findings_exact(self) -> None:
        arity_pos_src = (
            "def "
            "dispatch_event(channel: "
            "str, event_name: str, payload_json: str, timeout_ms: int, retry_ms: int) -> int:\n"
            "    return len(channel + event_name + payload_json) + timeout_ms + retry_ms\n"
        )
        arity_pos_viols = check_source(arity_pos_src, "arity_pos.py")
        self.assertEqual(_finding_fields(arity_pos_viols), [(1, "CANON-03", "arity", "structural")])
        self.assertIn(adapter_for("python").arity_remedy, arity_pos_viols[0].message)
        self.assertNotIn("topdown-ignore", arity_pos_viols[0].message)

        arity_total_src = (
            "def "
            "dispatch_many(first: "
            "int, "
            "second: "
            "int, third: int, fourth: int, fifth: int, *, sixth: int, seventh: int) -> int:\n"
            "    return first + second + third + fourth + fifth + sixth + seventh\n"
        )
        arity_total_viols = check_source(arity_total_src, "arity_total.py")
        self.assertEqual(
            _finding_fields(arity_total_viols), [(1, "CANON-03", "arity", "structural")]
        )
        self.assertIn(adapter_for("python").arity_remedy, arity_total_viols[0].message)
        self.assertNotIn("topdown-ignore", arity_total_viols[0].message)

        type_src = (
            "def "
            "build_report(matrix: "
            "dict[str, dict[str, list[set[int]]]]) -> tuple[str, int, bool, float]:\n"
            "    return ('ok', len(matrix), True, 1.0)\n"
        )
        type_viols = check_source(type_src, "types_cat.py")
        self.assertEqual(
            _finding_fields(type_viols),
            [
                (1, "CANON-03", "generic-depth", "structural"),
                (1, "CANON-03", "tuple-width", "structural"),
            ],
        )

    def test_field_report_state_and_catch_findings_exact(self) -> None:
        state_src = (
            "class SyncState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n\n"
            "def dashboard_facts() -> tuple[bool, bool]:\n"
            "    is_loading = True\n"
            "    has_error = False\n"
            "    return is_loading, has_error\n"
        )
        state_viols = check_source(state_src, "state_cat.py")
        self.assertEqual([finding.line for finding in state_viols], [1, 5], msg=str(state_viols))
        for finding in state_viols:
            self.assertEqual(
                (finding.rule, finding.category, finding.confidence),
                ("CANON-03", "state-candidate", "review-candidate"),
            )
            self.assertIn("state-machine", finding.message)
            self.assertIn("mutually exclusive", finding.message)
            self.assertIn("orthogonal", finding.message)
        self.assertIn("SyncState", state_viols[0].message)
        self.assertIn("dashboard_facts", state_viols[1].message)

        empty_catch_src = (
            "def parse_num(raw_text: str) -> int:\n"
            "    try:\n"
            "        return int(raw_text)\n"
            "    except Exception:\n"
            "        pass\n"
            "    return 0\n\n"
            "def parse_opt(raw_text: str) -> int | None:\n"
            "    try:\n"
            "        return int(raw_text)\n"
            "    except:\n"
            "        pass\n"
        )
        catch_viols = check_source(empty_catch_src, "catch_cat.py")
        self.assertEqual([finding.line for finding in catch_viols], [4, 11], msg=str(catch_viols))
        for finding in catch_viols:
            self.assertEqual(
                (finding.rule, finding.category, finding.confidence),
                ("LLM-02", "empty-catch", "review-candidate"),
            )
            self.assertIn("outer layer", finding.message)
            self.assertIn("cleanup", finding.message)
            self.assertIn("log", finding.message)

        cleanup_ok = (
            "def release_all(resources: list[object]) -> list[Exception]:\n"
            "    errors: list[Exception] = []\n"
            "    for resource in resources:\n"
            "        try:\n"
            "            resource.close()\n"
            "        except Exception as exc:\n"
            "            errors.append(exc)\n"
            "    return errors\n"
        )
        self.assertEqual(check_source(cleanup_ok, "cleanup.py"), [])

    def test_field_report_waivers_do_not_bleed_into_neighbours(self) -> None:
        non_bleed_state = (
            '# topdown-ignore(CANON-03/state-candidate, reason="orthogonal facts for tests")\n'
            "def collect_facts(first: int, second: int, third: int, fourth: int, "
            "fifth: int) -> int:\n"
            "    is_loading = True\n"
            "    has_error = False\n"
            "    total = first + second + third + fourth + fifth\n"
            "    return total if (is_loading or has_error) else 0\n"
        )
        self.assertEqual(
            _finding_fields(check_source(non_bleed_state, "nb_state.py")),
            [(2, "CANON-03", "arity", "structural")],
        )
        non_bleed_arity = (
            '# topdown-ignore(CANON-03/arity, reason="fixed external callback")\n'
            "def "
            "external_cb(first: "
            "int, second: int, third: int, fourth: int, fifth: int) -> tuple[int, int, int, int]:\n"
            "    return (first, second, third, fourth + fifth)\n"
        )
        self.assertEqual(
            _finding_fields(check_source(non_bleed_arity, "nb_arity.py")),
            [(2, "CANON-03", "tuple-width", "structural")],
        )


class FindingFields(NamedTuple):
    line: int
    rule: str
    category: str | None
    confidence: str


def _finding_fields(findings: list[Violation]) -> list[FindingFields]:
    return [
        FindingFields(finding.line, finding.rule, finding.category, finding.confidence)
        for finding in findings
    ]


def _canon01_at_line_one(source: str, filename: str) -> list[Violation]:
    return [
        finding
        for finding in check_source(source, filename)
        if finding.rule == "CANON-01" and finding.line == 1
    ]


if __name__ == "__main__":
    unittest.main()
