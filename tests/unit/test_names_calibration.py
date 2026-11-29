"""LLM-03 single-char flags every one-letter binding; vague-name exemptions stay (Task 0.15b)."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation

from ._oracle import NO_TIER_TAGS_TOML, check_source

PY_LOOP_INDEX = "def run(count):\n    for i in range(count):\n        print(i)\n"
PY_X_PARAM = "def square(x: int) -> int:\n    return x * x\n"
PY_TWO_PARAM_DEF = "def cmp(a, b):\n    return a - b\n"
PY_UNDERSCORE = "def run(items):\n    for _ in items:\n        pass\n"
TS_COMPARATOR = (
    "export function sorted(xs: number[]): number[] {\n    return xs.sort((a, b) => a - b);\n}\n"
)
TS_HANDLER = 'const matched = entries.filter((e) => e.value === "search");\n'
RUST_UPPER_LET = "fn f() {\n    let C = 3;\n    let _ = C;\n}\n"
RUST_FMT = "impl X {\n    fn fmt(&self, f: &mut Formatter) -> Result {\n        Ok(())\n    }\n}\n"
SWIFT_DATA_PARAM = (
    "class Sender {\n    func send(data: Data) {\n" + "        _ = 0\n" * 16 + "    }\n}\n"
)
SWIFT_OTHER_TYPE = (
    "class Sender {\n    func send(data: Payload) {\n" + "        _ = 0\n" * 16 + "    }\n}\n"
)
SWIFT_FOR_TUPLE = (
    "class Table {\n"
    "    func total(rows: [String: Int]) -> Int {\n"
    "        var sum = 0\n"
    "        for (k, v) in rows {\n"
    "            sum += v\n"
    "        }\n"
    "        return sum\n"
    "    }\n"
    "}\n"
)


# [L0] Single-Char Findings (LLM-03/single-char) For One Source, Under No Tier-Tag Requirement
def single_char_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [entry for entry in found if (entry.rule, entry.category) == ("LLM-03", "single-char")]


# [L0] Vague-Name Findings (LLM-03/vague-name) For One Source, Under No Tier-Tag Requirement
def vague_of(source: str, path: str) -> list[Violation]:
    found = check_source(source, path, NO_TIER_TAGS_TOML)
    return [entry for entry in found if (entry.rule, entry.category) == ("LLM-03", "vague-name")]


class SingleCharFlaggedTests(unittest.TestCase):
    def test_loop_index_i_flagged_warn(self) -> None:
        found = single_char_of(PY_LOOP_INDEX, "loop.py")
        self.assertEqual(len(found), 1)
        self.assertIn("'i'", found[0].message)
        self.assertEqual([entry.level for entry in found], ["warn"])

    def test_param_x_in_numeric_function_is_math_exempt(self) -> None:
        # `square(x: int)` is math-shaped (its typed parameters are numeric), so U3 exempts x
        self.assertEqual(single_char_of(PY_X_PARAM, "sq.py"), [])

    def test_comparator_a_b_flagged(self) -> None:
        self.assertEqual(len(single_char_of(TS_COMPARATOR, "sort.ts")), 2)

    def test_two_param_def_a_b_flagged(self) -> None:
        self.assertEqual(len(single_char_of(PY_TWO_PARAM_DEF, "cmp.py")), 2)

    def test_closure_e_flagged(self) -> None:
        self.assertEqual(len(single_char_of(TS_HANDLER, "entries.ts")), 1)

    def test_rust_f_flagged(self) -> None:
        self.assertEqual(len(single_char_of(RUST_FMT, "fmt.rs")), 1)

    def test_upper_let_flagged(self) -> None:
        self.assertEqual(len(single_char_of(RUST_UPPER_LET, "f.rs")), 1)

    def test_swift_for_tuple_flagged(self) -> None:
        self.assertEqual(len(single_char_of(SWIFT_FOR_TUPLE, "Table.swift")), 2)


class SingleCharExemptTests(unittest.TestCase):
    def test_underscore_not_flagged(self) -> None:
        self.assertEqual(single_char_of(PY_UNDERSCORE, "loop_us.py"), [])


class VagueNameExemptionTests(unittest.TestCase):
    def test_vague_same_as_type(self) -> None:
        self.assertEqual(vague_of(SWIFT_DATA_PARAM, "Sender.swift"), [])

    def test_vague_other_type_flagged(self) -> None:
        self.assertEqual(len(vague_of(SWIFT_OTHER_TYPE, "Sender.swift")), 1)


PY_LAMBDA = "def run(items):\n    return sorted(items, key=lambda v: v)\n"
PY_EXCEPT_ALIAS = (
    "def run(fn):\n"
    "    try:\n"
    "        return fn()\n"
    "    except ValueError as e:\n"
    "        return None\n"
)
TS_CATCH = (
    "export function run(fn: () => void): void {\n"
    "    try {\n"
    "        fn();\n"
    "    } catch (e) {\n"
    "        console.log(e);\n"
    "    }\n"
    "}\n"
)
RUST_CLOSURE = "fn run(xs: Vec<i32>) -> Vec<i32> {\n    xs.iter().map(|x| x + 1).collect()\n}\n"
RUST_MATCH = (
    "fn run(option: Option<i32>) -> i32 {\n"
    "    match option {\n"
    "        Some(n) => n,\n"
    "        None => 0,\n"
    "    }\n"
    "}\n"
)
RUST_IF_LET = (
    "fn run(option: Option<i32>) -> i32 {\n"
    "    if let Some(n) = option {\n"
    "        n\n"
    "    } else {\n"
    "        0\n"
    "    }\n"
    "}\n"
)
RUST_WHILE_LET = (
    "fn run(stack: Vec<i32>) -> i32 {\n"
    "    let mut total = 0;\n"
    "    while let Some(n) = stack.pop() {\n"
    "        total += n;\n"
    "    }\n"
    "    total\n"
    "}\n"
)
SWIFT_CLOSURE = (
    "class Doubler {\n"
    "    func run(values: [Int]) -> [Int] {\n"
    "        return values.map { q in q + 1 }\n"
    "    }\n"
    "}\n"
)
GO_RECEIVER = "package main\n\ntype S struct{}\n\nfunc (s *S) Start() {}\n"
PY_MODULE_CONST = "C = 3\n\ndef run(items):\n    return items\n"
PY_MODULE_TYPEVAR = 'T = TypeVar("T")\n\ndef run(items: list[T]) -> list[T]:\n    return items\n'
RUST_MODULE_CONST = "const C: i32 = 3;\n\nfn run() -> i32 {\n    C\n}\n"


# [L0] Names Flagged As Single-Char For One Source (the quoted name in each message)
def flagged_names(source: str, path: str) -> list[str]:
    return [entry.message.split("'")[1] for entry in single_char_of(source, path)]


class BindingPositionTests(unittest.TestCase):
    def test_python_lambda_param_flagged(self) -> None:
        self.assertEqual(flagged_names(PY_LAMBDA, "lam.py"), ["v"])

    def test_python_except_alias_flagged(self) -> None:
        self.assertEqual(flagged_names(PY_EXCEPT_ALIAS, "handler.py"), ["e"])

    def test_ts_catch_param_flagged(self) -> None:
        self.assertEqual(flagged_names(TS_CATCH, "catch.ts"), ["e"])

    def test_rust_untyped_closure_param_flagged(self) -> None:
        self.assertEqual(flagged_names(RUST_CLOSURE, "closure.rs"), ["x"])

    def test_rust_match_some_binding_flagged(self) -> None:
        self.assertEqual(flagged_names(RUST_MATCH, "match.rs"), ["n"])

    def test_rust_if_let_binding_flagged(self) -> None:
        self.assertEqual(flagged_names(RUST_IF_LET, "if_let.rs"), ["n"])

    def test_rust_while_let_binding_flagged(self) -> None:
        self.assertEqual(flagged_names(RUST_WHILE_LET, "while_let.rs"), ["n"])

    def test_swift_closure_param_flagged(self) -> None:
        self.assertEqual(flagged_names(SWIFT_CLOSURE, "Doubler.swift"), ["q"])

    def test_go_receiver_flagged(self) -> None:
        self.assertEqual(flagged_names(GO_RECEIVER, "receiver.go"), ["s"])

    def test_python_module_assignment_flagged(self) -> None:
        self.assertEqual(flagged_names(PY_MODULE_CONST, "const.py"), ["C"])

    def test_rust_module_const_flagged(self) -> None:
        self.assertEqual(flagged_names(RUST_MODULE_CONST, "const.rs"), ["C"])

    def test_python_typevar_declaration_not_flagged(self) -> None:
        self.assertEqual(flagged_names(PY_MODULE_TYPEVAR, "generic.py"), [])


# [L0] Vague-Name Names Flagged For One Source (the quoted name in each message), in line order
def vague_names(source: str, path: str) -> list[str]:
    return [entry.message.split("'")[1] for entry in vague_of(source, path)]


PY_FOR_ITEM = (
    "def run(items):\n    total = 0\n    for item in items:\n"
    "        total += item\n" + "        _ = 0\n" * 16 + "    return total\n"
)
PY_COMPREHENSION_ITEM = (
    "def run(items):\n    return [\n        item * 2\n        for item in items\n"
    + "        if item is not None\n" * 16
    + "    ]\n"
)
PY_MAP_LAMBDA = (
    "def run(items):\n    return list(map(lambda item: sum([\n"
    + "        1,\n" * 16
    + "        item,\n    ]), items))\n"
)
PY_SORT_LAMBDA = (
    "def run(items):\n    return sorted(items, key=lambda item: sum([\n"
    + "        1,\n" * 16
    + "        item,\n    ]))\n"
)
PY_FUNCTION_RESULT = (
    "def run(items):\n    for item in items:\n        print(item)\n"
    "    result = len(items)\n" + "    _ = 0\n" * 16 + "    return result\n"
)
TS_FOR_OF = (
    "export function run(items: number[]): number {\n"
    "  let total = 0;\n"
    "  for (const item of items) {\n"
    "    total += item;\n" + "    void 0;\n" * 16 + "  }\n"
    "  return total;\n"
    "}\n"
)
TS_MAP_ARROW = (
    "export function run(items: number[]): number[] {\n"
    "  return items.map((item) => {\n" + "    void 0;\n" * 16 + "    return item * 2;\n"
    "  });\n"
    "}\n"
)
TS_FOREACH_FUNCTION = (
    "export function run(items: number[]): void {\n"
    "  items.forEach(function (item) {\n"
    "    console.log(item);\n" + "    void 0;\n" * 16 + "  });\n"
    "}\n"
)
TS_FUNCTION_RESULT = (
    "export function run(items: number[]): number {\n"
    "  const result = items.length;\n" + "  void 0;\n" * 16 + "  return result;\n"
    "}\n"
)
TS_MAP_BODY_LOCAL = (
    "export function run(items: number[]): number[] {\n"
    "  return items.map((item) => {\n"
    "    const result = item * 2;\n" + "    void 0;\n" * 16 + "    return result;\n"
    "  });\n"
    "}\n"
)
TS_CALL_ARROW = (
    "export function run(items: number[]): number[] {\n"
    "  return items.map(wrap((item) => {\n" + "    void 0;\n" * 16 + "    return item;\n"
    "  }));\n"
    "}\n"
    "function wrap(fn: (value: number) => number) {\n"
    "  return fn;\n"
    "}\n"
)
RUST_FOR_ITEM = (
    "fn run(xs: Vec<i32>) -> i32 {\n"
    "    let mut total = 0;\n"
    "    for item in xs.iter() {\n"
    "        total += item;\n" + "        let _ = 0;\n" * 16 + "    }\n"
    "    total\n"
    "}\n"
)
RUST_ITEM_CLOSURE = (
    "fn run(xs: Vec<i32>) -> Vec<i32> {\n    xs.iter().map(|item| {\n"
    + "        let _ = 0;\n" * 16
    + "        item + 1\n    }).collect()\n}\n"
)
RUST_FUNCTION_RESULT = (
    "fn run(xs: Vec<i32>) -> i32 {\n    let result = xs.len() as i32;\n"
    + "    let _ = 0;\n" * 16
    + "    result\n}\n"
)
SWIFT_FOR_ITEM = (
    "class Table {\n"
    "    func total(values: [Int]) -> Int {\n"
    "        var sum = 0\n"
    "        for item in values {\n"
    "            sum += item\n" + "            _ = 0\n" * 16 + "        }\n"
    "        return sum\n"
    "    }\n"
    "}\n"
)
SWIFT_SINGLE_FOR = (
    "class Table {\n"
    "    func total(values: [Int]) -> Int {\n"
    "        var sum = 0\n"
    "        for q in values {\n"
    "            sum += q\n"
    "        }\n"
    "        return sum\n"
    "    }\n"
    "}\n"
)
SWIFT_MAP_CLOSURE = (
    "class Doubler {\n"
    "    func run(values: [Int]) -> [Int] {\n"
    "        return values.map { item in\n" + "            _ = 0\n" * 16 + "            item + 1\n"
    "        }\n"
    "    }\n"
    "}\n"
)
SWIFT_REDUCE_CLOSURE = (
    "class Summer {\n"
    "    func run(values: [Int]) -> Int {\n"
    "        return values.reduce(0) { acc, item in\n"
    + "            _ = 0\n"
    * 16
    + "            acc + item\n"
    "        }\n"
    "    }\n"
    "}\n"
)
SWIFT_FUNCTION_RESULT = (
    "class Doubler {\n"
    "    func run(values: [Int]) -> Int {\n"
    "        let result = values.count\n" + "        _ = 0\n" * 16 + "        return result\n"
    "    }\n"
    "}\n"
)
ZIG_FOR_CAPTURE = (
    "fn run(items: []const u32) u32 {\n"
    "    var total: u32 = 0;\n"
    "    for (items) |item| {\n"
    "        total += item;\n" + "        _ = 0;\n" * 16 + "    }\n"
    "    return total;\n"
    "}\n"
)
ZIG_SINGLE_CAPTURE = (
    "fn run(items: []const u32) u32 {\n"
    "    var total: u32 = 0;\n"
    "    for (items) |x| {\n"
    "        total += x;\n"
    "    }\n"
    "    return total;\n"
    "}\n"
)
ZIG_WHILE_CAPTURE = (
    "fn run(maybe: ?u32) u32 {\n"
    "    var total: u32 = 0;\n"
    "    while (maybe) |item| {\n"
    "        total += item;\n" + "        _ = 0;\n" * 16 + "        break;\n"
    "    }\n"
    "    return total;\n"
    "}\n"
)
ZIG_IF_CAPTURE = (
    "fn run(maybe: ?u32) u32 {\n    if (maybe) |result| {\n"
    + "        _ = 0;\n" * 16
    + "        return result;\n    }\n"
    "    return 0;\n}\n"
)
ZIG_FUNCTION_RESULT = (
    "fn run(items: []const u32) u32 {\n"
    "    const result: u32 = @intCast(items.len);\n" + "    _ = 0;\n" * 16 + "    return result;\n"
    "}\n"
)


ZIG_SWITCH_CAPTURE = (
    "const Tag = union(enum) { a: u32, b: u32 };\n"
    "fn run(tag: Tag) u32 {\n"
    "    return switch (tag) {\n"
    "        .a => |result| result +\n" + "            0 +\n" * 16 + "            0,\n"
    "        .b => 0,\n"
    "    };\n"
    "}\n"
)
RUST_WHILE_LET_ITEM = (
    "fn run(stack: Vec<i32>) -> i32 {\n"
    "    let mut total = 0;\n"
    "    while let Some(item) = stack.clone().pop() {\n"
    "        total += item;\n" + "        let _ = 0;\n" * 16 + "    }\n"
    "    total\n"
    "}\n"
)
RUST_IF_LET_RESULT = (
    "fn run(stack: Vec<i32>) -> i32 {\n"
    "    let mut total = 0;\n"
    "    if let Some(result) = stack.first() {\n"
    "        total += *result;\n" + "        let _ = 0;\n" * 16 + "    }\n"
    "    total\n"
    "}\n"
)
GO_RANGE_ITEM = (
    "package main\n\n"
    "func run(items []int) int {\n"
    "\ttotal := 0\n"
    "\tfor _, item := range items {\n"
    "\t\ttotal += item\n" + "\t\t_ = 0\n" * 16 + "\t}\n"
    "\treturn total\n"
    "}\n"
)
GO_RANGE_KEY = (
    "package main\n\n"
    "func run(entries map[string]int) int {\n"
    "\ttotal := 0\n"
    "\tfor key, item := range entries {\n"
    "\t\ttotal += item\n"
    "\t\t_ = key\n" + "\t\t_ = 0\n" * 16 + "\t}\n"
    "\treturn total\n"
    "}\n"
)
GO_RANGE_SINGLE = (
    "package main\n\n"
    "func run(items []int) int {\n"
    "\ttotal := 0\n"
    "\tfor i, v := range items {\n"
    "\t\ttotal += v + i\n"
    "\t}\n"
    "\treturn total\n"
    "}\n"
)
GO_FUNCTION_RESULT = (
    "package main\n\nfunc run(items []int) int {\n\tresult := len(items)\n"
    + "\t_ = 0\n" * 16
    + "\treturn result\n}\n"
)


class LoopBindingExemptTests(unittest.TestCase):
    """A for, for-in/of, comprehension, range, or while-let binding is loop-scoped: never vague."""

    def test_python_for_target_exempt(self) -> None:
        self.assertEqual(vague_names(PY_FOR_ITEM, "loop.py"), [])

    def test_python_comprehension_target_exempt(self) -> None:
        self.assertEqual(vague_names(PY_COMPREHENSION_ITEM, "comp.py"), [])

    def test_python_map_lambda_param_exempt(self) -> None:
        self.assertEqual(vague_names(PY_MAP_LAMBDA, "map.py"), [])

    def test_typescript_for_of_target_exempt(self) -> None:
        self.assertEqual(vague_names(TS_FOR_OF, "total.ts"), [])

    def test_typescript_map_arrow_param_exempt(self) -> None:
        self.assertEqual(vague_names(TS_MAP_ARROW, "double.ts"), [])

    def test_typescript_foreach_function_expression_param_exempt(self) -> None:
        self.assertEqual(vague_names(TS_FOREACH_FUNCTION, "print.ts"), [])

    def test_rust_for_pattern_exempt(self) -> None:
        self.assertEqual(vague_names(RUST_FOR_ITEM, "total.rs"), [])

    def test_rust_iter_map_closure_param_exempt(self) -> None:
        self.assertEqual(vague_names(RUST_ITEM_CLOSURE, "closure.rs"), [])

    def test_swift_for_item_exempt(self) -> None:
        self.assertEqual(vague_names(SWIFT_FOR_ITEM, "Table.swift"), [])

    def test_swift_map_and_reduce_closure_params_exempt(self) -> None:
        self.assertEqual(vague_names(SWIFT_MAP_CLOSURE, "Doubler.swift"), [])
        self.assertEqual(vague_names(SWIFT_REDUCE_CLOSURE, "Summer.swift"), [])

    def test_zig_for_capture_exempt(self) -> None:
        self.assertEqual(vague_names(ZIG_FOR_CAPTURE, "total.zig"), [])

    def test_zig_while_capture_exempt(self) -> None:
        self.assertEqual(vague_names(ZIG_WHILE_CAPTURE, "total.zig"), [])

    def test_rust_while_let_pattern_exempt(self) -> None:
        self.assertEqual(vague_names(RUST_WHILE_LET_ITEM, "pop.rs"), [])

    def test_go_range_value_exempt(self) -> None:
        self.assertEqual(vague_names(GO_RANGE_ITEM, "sum.go"), [])

    def test_go_range_key_and_value_exempt(self) -> None:
        self.assertEqual(vague_names(GO_RANGE_KEY, "entries.go"), [])


class ZigPayloadCaptureExemptTests(unittest.TestCase):
    """Zig payload captures stay exempt from vague-name on if and switch, as before LOOP_BINDING."""

    def test_zig_if_capture_exempt(self) -> None:
        self.assertEqual(vague_names(ZIG_IF_CAPTURE, "maybe.zig"), [])

    def test_zig_switch_capture_exempt(self) -> None:
        self.assertEqual(vague_names(ZIG_SWITCH_CAPTURE, "tag.zig"), [])


class FunctionLevelStillFlaggedTests(unittest.TestCase):
    """Function-level locals and returns stay flagged, even beside an exempt loop binding."""

    def test_python_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(PY_FUNCTION_RESULT, "run.py"), ["result"])

    def test_python_non_iterator_lambda_param_flagged(self) -> None:
        self.assertEqual(vague_names(PY_SORT_LAMBDA, "sort.py"), ["item"])

    def test_typescript_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(TS_FUNCTION_RESULT, "run.ts"), ["result"])

    def test_typescript_closure_body_local_flagged_param_exempt(self) -> None:
        self.assertEqual(vague_names(TS_MAP_BODY_LOCAL, "body.ts"), ["result"])

    def test_typescript_closure_through_other_call_flagged(self) -> None:
        self.assertEqual(vague_names(TS_CALL_ARROW, "wrap.ts"), ["item"])

    def test_rust_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(RUST_FUNCTION_RESULT, "run.rs"), ["result"])

    def test_swift_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(SWIFT_FUNCTION_RESULT, "Doubler.swift"), ["result"])

    def test_zig_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(ZIG_FUNCTION_RESULT, "run.zig"), ["result"])

    def test_rust_if_let_binding_flagged(self) -> None:
        self.assertEqual(vague_names(RUST_IF_LET_RESULT, "if_let.rs"), ["result"])

    def test_go_function_result_flagged(self) -> None:
        self.assertEqual(vague_names(GO_FUNCTION_RESULT, "run.go"), ["result"])


class LoopSingleCharUnchangedTests(unittest.TestCase):
    """The single-char rule still flags every one-letter name, loop targets included."""

    def test_swift_for_single_char_still_flagged(self) -> None:
        self.assertEqual(flagged_names(SWIFT_SINGLE_FOR, "Table.swift"), ["q"])

    def test_zig_capture_single_char_still_flagged(self) -> None:
        self.assertEqual(flagged_names(ZIG_SINGLE_CAPTURE, "single.zig"), ["x"])

    def test_go_range_single_char_still_flagged(self) -> None:
        self.assertEqual(flagged_names(GO_RANGE_SINGLE, "single.go"), ["i", "v"])


if __name__ == "__main__":
    unittest.main()
