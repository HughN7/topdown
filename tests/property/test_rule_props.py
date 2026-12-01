"""Properties 4, 5, 7: order direction mirror, local renaming and appended code (rule behaviour)."""

from __future__ import annotations

import re
import unittest

from tests.property._runs import config_from, findings_of
from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import assume, given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

NO_TIERS = "[thresholds]\nrequire_tier_tags = false\n"
ORDER_EDGE = re.compile(r"'(\w+)' calls '(\w+)'")
WORDS = ("alpha", "bravo", "carol", "delta", "echo_x", "fargo", "golf_a", "hotel", "india", "julia")


@st.composite
def call_layouts(draw: st.DrawFn) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """Function names, the call edges between them (cycles allowed) and one file layout."""
    count = draw(st.integers(min_value=2, max_value=6))
    names = [f"step_{WORDS[index]}" for index in range(count)]
    pairs = [(caller, callee) for caller in names for callee in names]
    edges = draw(st.lists(st.sampled_from(pairs), max_size=8, unique=True))
    return names, edges, draw(st.permutations(names))


# [L0] A module defining each name in `layout` order; each body calls that name's callees
def render_functions(layout: list[str], edges: list[tuple[str, str]]) -> str:
    chunks = []
    for name in layout:
        callees = [callee for caller, callee in edges if caller == name]
        calls = "".join(f"    out_{callee} = {callee}()\n" for callee in callees)
        chunks.append(f"def {name}():\n{calls}    return 1\n")
    return "\n\n".join(chunks)


# [L1] The (caller, callee) pairs CANON-01/order reports for `source` under `direction`
def order_edges(source: str, direction: str) -> list[tuple[str, str]]:
    config = config_from(f'order = "{direction}"\n{NO_TIERS}')
    found = findings_of(source, "m.py", config)
    pairs = [
        ORDER_EDGE.search(f.message) for f in found if (f.rule, f.category) == ("CANON-01", "order")
    ]
    return sorted(match.groups() for match in pairs if match)


class OrderMirrorProperty(unittest.TestCase):
    @given(call_layouts())
    def test_callees_first_equals_line_reversed_callers_first(self, drawn) -> None:
        # "Line-reversed": the same functions, each unchanged, laid out in the opposite top-to-
        # bottom order. A callee below its caller is a callees-first fault; above, a callers-first.
        _names, edges, layout = drawn
        forward = render_functions(layout, edges)
        mirrored = render_functions(layout[::-1], edges)
        self.assertEqual(
            order_edges(forward, "callees-first"), order_edges(mirrored, "callers-first")
        )
        self.assertEqual(
            order_edges(forward, "callers-first"), order_edges(mirrored, "callees-first")
        )


LOCAL_STATEMENTS = (
    "{a} = {b} + 1",
    "{c} = [{a}, {b}]",
    "{d} = len({c})",
    "{a} = {d} * 2",
    "if {a}:\n        {b} = {d}",
    "{c} = {a} + {b}",
    "for {d} in {c}:\n        {a} = {d}",
    "{b} = str({a})",
)
LOCAL_POOL = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")


# [L0] A Leaf Function Whose Four Locals Are Named By `names` And Whose Body Follows `steps`
def leaf_function(function: str, steps: list[int], names: list[str]) -> str:
    slots = dict(zip("abcd", names))
    body = "\n    ".join(LOCAL_STATEMENTS[step].format(**slots) for step in steps)
    setup = "\n    ".join(
        f"{slots[slot]} = {side}" for slot, side in zip("abcd", ("left", "right") * 2)
    )
    return f"def {function}(left, right):\n    {setup}\n    {body}\n    return {slots['a']}\n"


# [L1] Duplicate-Rule Findings (Rule, Category, Line, Symbol) For `source`
def duplicate_findings(source: str) -> list[tuple[str, str | None, int, str]]:
    found = findings_of(source, "m.py", config_from(NO_TIERS))
    return sorted((f.rule, f.category, f.line, f.symbol) for f in found if f.rule == "LLM-08")


class RenamedLocalsProperty(unittest.TestCase):
    @given(
        st.lists(st.integers(0, len(LOCAL_STATEMENTS) - 1), min_size=6, max_size=9),
        st.permutations(LOCAL_POOL),
        st.permutations(LOCAL_POOL),
    )
    def test_renaming_locals_in_one_copy_keeps_duplicate_findings(
        self, steps, first, second
    ) -> None:
        original = leaf_function("load_one", steps, first[:4]) + "\n\n"
        same = original + leaf_function("load_two", steps, first[:4])
        renamed = original + leaf_function("load_two", steps, second[:4])
        assume(duplicate_findings(same))  # the pair is a duplicate to begin with
        self.assertEqual(duplicate_findings(renamed), duplicate_findings(same))


BASE_TEMPLATES = (
    "def {name}(a, b):\n    if a:\n        if b:\n"
    "            if a > b:\n                return 1\n    return 0\n",
    "def {name}(one, two, three, four, five, six, seven):\n    return one\n",
    "def {name}(value):\n    try:\n        return int(value)\n"
    "    except Exception:\n        pass\n",
    "def {name}(value):\n    # TODO: handle more\n    return value\n",
    "def {name}(value):\n    x = value\n    return x\n",
    "def {name}(value):\n    return (1 if value else 2) if value else 3\n",
)
EXTRA_TEMPLATES = (
    "def {name}(count: int) -> int:\n    return count + 1\n",
    "def {name}(label: str) -> str:\n    return label.strip()\n",
    "class {name}:\n    size = 3\n",
)


# [L1] Findings Keyed By Identity (Rule, Category, Symbol, Line) Mapped To The Measured Value
def measured(source: str, tiers: str) -> dict[tuple, int | None]:
    found = findings_of(source, "m.py", config_from(tiers))
    return {(f.rule, f.category, f.symbol, f.line): f.measure for f in found}


class AppendedCodeProperty(unittest.TestCase):
    @given(
        st.lists(st.sampled_from(BASE_TEMPLATES), min_size=1, max_size=5),
        st.lists(st.sampled_from(EXTRA_TEMPLATES), min_size=1, max_size=3),
        st.sampled_from(("", NO_TIERS)),
    )
    def test_appending_unrelated_code_removes_no_finding(self, bases, extras, tiers) -> None:
        base = "\n\n".join(t.format(name=f"base_{i}_fn") for i, t in enumerate(bases)) + "\n"
        extra = "\n\n".join(t.format(name=f"extra_{i}_item") for i, t in enumerate(extras))
        before = measured(base, tiers)
        after = measured(base + "\n\n" + extra + "\n", tiers)
        for key, value in before.items():
            self.assertIn(key, after, f"finding removed: {key}")
            if value is not None and after[key] is not None:
                self.assertGreaterEqual(after[key], value, f"measure dropped: {key}")


if __name__ == "__main__":
    unittest.main()
