"""F2 round 2: an accessor body is ONE value expression, so a tiny change cannot dodge the tier
rules. Implicit-self writes, a dummy declared return, a write through a stored property's method
and Rust interior mutability all keep the stage chain visible; real getters stay exempt.
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source, parse
from topdown.core.rules.canon01_order import order_domains
from topdown.core.rules.member_exemptions import is_short_getter, tier_exempt_keys


# [L0] A Six-Stage Swift Chain Whose Stages All Share One Body Template
def swift_chain(stage_body: str, ret: str = " -> Int") -> str:
    names = ["stageOne", "stageTwo", "stageThree", "stageFour", "stageFive"]
    lines = ["final class Pipeline {", "    var stage = 0", "    var log: [Int] = []", ""]
    lines += [f"    func run(){ret} {{ return stageOne() }}", ""]
    for index, name in enumerate(names):
        nxt = names[index + 1] + "()" if index + 1 < len(names) else "stage"
        body = stage_body.format(n=index + 1, nxt=nxt)
        lines += [f"    func {name}(){ret} {{", f"        {body}", "    }", ""]
    lines.append("}")
    return "\n".join(lines) + "\n"


# [L0] A Six-Stage Rust Chain Whose Stages All Share One Body Template
def rust_chain(stage_body: str) -> str:
    names = ["stage_one", "stage_two", "stage_three", "stage_four", "stage_five"]
    lines = ["struct Pipeline { stage: std::cell::Cell<u32> }", "", "impl Pipeline {"]
    lines += ["    fn run(&self) -> u32 { self.stage_one() }", ""]
    for index, name in enumerate(names):
        nxt = "self." + names[index + 1] + "()" if index + 1 < len(names) else "7"
        body = stage_body.format(n=index + 1, nxt=nxt)
        lines += [f"    fn {name}(&self) -> u32 {{", f"        {body}", "    }", ""]
    lines.append("}")
    return "\n".join(lines) + "\n"


# [L0] Categories Of The Default Rule Set's Findings For One Source
def categories(source: str, path: str) -> set[str]:
    return {violation.category for violation in check_source(source, path, None)}


class ChainDodgeTests(unittest.TestCase):
    def test_implicit_self_write_with_declared_return_is_visible(self) -> None:
        source = swift_chain("stage = {n}; return {nxt}")
        self.assertIn("call-depth", categories(source, "Pipeline.swift"))

    def test_write_through_stored_property_method_is_visible(self) -> None:
        source = swift_chain("self.log.append({n}); return {nxt}")
        self.assertIn("call-depth", categories(source, "Pipeline.swift"))

    def test_single_expression_mutating_call_is_visible(self) -> None:
        source = swift_chain("self.log.removeLast() + {nxt}")
        self.assertIn("call-depth", categories(source, "Pipeline.swift"))

    def test_rust_interior_mutability_set_is_visible(self) -> None:
        source = rust_chain("self.stage.set({n}); {nxt}")
        self.assertIn("call-depth", categories(source, "src/pipeline.rs"))

    def test_rust_set_in_a_tail_expression_is_not_an_accessor(self) -> None:
        source = (
            "struct B { c: Cell<u32> }\nimpl B {\n    fn put(&self) -> () { self.c.set(1) }\n}\n"
        )
        self.assertFalse(_shape(source, "src/b.rs", "put"))


class ShapeTests(unittest.TestCase):
    def test_swift_inout_argument_is_a_write(self) -> None:
        source = "final class C {\n    var n = 0\n    func f() -> Int { bump(&n) + 1 }\n}\n"
        self.assertFalse(_shape(source, "C.swift", "f"))

    def test_python_getter_with_a_docstring_is_an_accessor(self) -> None:
        source = (
            "class B:\n    def size(self):\n"
            '        """How many."""\n        return len(self._items)\n'
        )
        self.assertTrue(_shape(source, "b.py", "size"))

    def test_discardable_result_bump_is_not_an_accessor(self) -> None:
        source = (
            "final class C {\n    var n = 0\n"
            "    @discardableResult func bump() -> Int { n += 1; return n }\n}\n"
        )
        self.assertFalse(_shape(source, "C.swift", "bump"))

    def test_compound_assignment_without_self_is_not_an_accessor(self) -> None:
        source = "final class C {\n    var n = 0\n    func next() -> Int { n += 1 }\n}\n"
        self.assertFalse(_shape(source, "C.swift", "next"))

    def test_single_return_of_a_value_is_an_accessor(self) -> None:
        source = "final class C {\n    var n = 0\n    func get() -> Int { return n + 1 }\n}\n"
        self.assertTrue(_shape(source, "C.swift", "get"))

    def test_get_set_computed_property_is_an_accessor_with_either_setter_spelling(self) -> None:
        for setter in ("self._x = newValue", "_x = newValue"):
            source = (
                "final class C {\n    var _x = 0\n    var x: Int {\n"
                f"        get {{ _x }}\n        set {{ {setter} }}\n    }}\n}}\n"
            )
            self.assertTrue(_shape(source, "C.swift", "x"), setter)

    def test_swiftui_body_is_exempt_from_tier_tags(self) -> None:
        source = 'struct V {\n    var body: some View {\n        Text("a")\n    }\n}\n'
        self.assertNotIn("tier-tag", categories(source, "V.swift"))
        self.assertTrue(_exempt(source, "V.swift", "body"))

    def test_rust_real_getters_are_accessors(self) -> None:
        source = (
            "struct B { items: Vec<u32>, name: String }\nimpl B {\n"
            "    fn len(&self) -> usize { self.items.len() }\n"
            "    fn is_empty(&self) -> bool { self.len() == 0 }\n"
            "    fn name(&self) -> &str { &self.name }\n}\n"
        )
        for name in ("len", "is_empty", "name"):
            self.assertTrue(_shape(source, "src/b.rs", name), name)

    def test_gpui_render_is_not_flagged(self) -> None:
        source = (
            "struct V;\nimpl V {\n"
            "    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>)"
            " -> impl IntoElement {\n"
            "        div()\n    }\n}\n"
        )
        self.assertNotIn("tier-tag", categories(source, "src/v.rs"))
        self.assertTrue(_exempt(source, "src/v.rs", "render"))


# [L0] Whether The Named Member Of The First Type Is In The Tier-Tag Exempt Keys
def _exempt(source: str, path: str, name: str) -> bool:
    block = parse(source, path).blocks[0]
    keys = tier_exempt_keys(block, block.member_functions, {})
    return any(key[0] == name for key in keys)


# [L0] Whether The Named Member Of The First Type Has The Structural Accessor Shape
def _shape(source: str, path: str, name: str) -> bool:
    block = parse(source, path).blocks[0]
    members = {entry.name: entry for entry in order_domains(block)[1].members}
    return is_short_getter(block, members[name])


if __name__ == "__main__":
    unittest.main()
