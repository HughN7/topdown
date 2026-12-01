"""M1.6: per-type member call graphs with the R8 exemptions."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.unit._oracle import parse
from topdown.core.rules import canon01_member_graph
from topdown.core.rules.canon01_member_graph import MEMBER_TIER_LANGUAGES, member_tier_graphs
from topdown.core.specs import LANGUAGE_SPECS

SWIFT = """struct Shelf: View {
    var count: Int {
        items.count
    }

    var body: some View {
        Text(title(count))
    }

    func title(_ n: Int) -> String {
        let base = "Items"
        let label = base + ": "
        return label + format(n)
    }

    func format(_ n: Int) -> String {
        let text = String(n)
        let padded = " " + text
        return padded
    }

    func badge() -> some View {
        Text("new")
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        let a = 1
        let b = a + 1
        print(b)
    }
}
"""

SWIFT_OVERRIDE = (
    "class Screen: UIViewController {\n    override func viewDidLoad() {\n"
    "        super.viewDidLoad()\n        setup(1)\n    }\n\n"
    "    func setup(_ n: Int) {\n        let a = n + 1\n        let b = a + 1\n"
    "        print(b)\n    }\n}\n"
)

RUST = """struct List { items: Vec<u32> }

impl List {
    fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    pub fn summary(&self, limit: usize) -> String {
        let shown = self.shown(limit);
        let empty = self.is_empty();
        format!("{shown} {empty}")
    }

    fn shown(&self, limit: usize) -> usize {
        let count = self.items.len();
        let capped = count.min(limit);
        capped
    }

    fn view(&self, cx: u32) -> impl IntoElement {
        let a = cx + 1;
        let b = a + 1;
        b
    }
}

impl Focusable for List {
    fn focus_handle(&self, _cx: &App) -> FocusHandle {
        self.handle.clone()
    }
}
"""

PYTHON = (
    "class Store:\n    @property\n    def size(self):\n        return len(self._items)\n\n"
    "    def report(self, limit):\n        shown = self._shown(limit)\n"
    '        total = self.size\n        return f"{shown}/{total}"\n\n'
    "    def _shown(self, limit):\n        count = len(self._items)\n"
    "        capped = min(count, limit)\n        return capped\n"
)


def _graphs(source: str, path: str) -> dict:
    return {g.domain: g for g in member_tier_graphs(parse(source, path).blocks[0])}


def _names(graph) -> tuple[str, ...]:
    return tuple(e.name for e in graph.members)


def _edges(graph) -> dict:
    return {c[0]: sorted(k[0] for k in cs) for c, cs in graph.call_graph.items()}


class MemberTierGraphTests(unittest.TestCase):
    def test_swift_view_members(self) -> None:
        graph = _graphs(SWIFT, "Shelf.swift")["Shelf"]
        self.assertEqual(_names(graph), ("title", "format", "applicationDidFinishLaunching"))
        self.assertEqual(_edges(graph)["title"], ["format"])
        self.assertEqual([key[0] for key in graph.tag_exempt], ["applicationDidFinishLaunching"])

    def test_swift_override_is_a_node_with_its_own_tag_waived(self) -> None:
        graph = _graphs(SWIFT_OVERRIDE, "Screen.swift")["Screen"]
        self.assertEqual(_names(graph), ("viewDidLoad", "setup"))
        self.assertEqual([key[0] for key in graph.tag_exempt], ["viewDidLoad"])

    def test_rust_inherent_impl(self) -> None:
        graphs = _graphs(RUST, "src/list.rs")
        self.assertEqual(list(graphs), ["List"])
        self.assertEqual(_names(graphs["List"]), ("summary", "shown", "focus_handle"))
        self.assertEqual(
            _edges(graphs["List"]), {"summary": ["shown"], "shown": [], "focus_handle": []}
        )

    def test_python_property_exempt(self) -> None:
        graph = _graphs(PYTHON, "store.py")["Store"]
        self.assertEqual(_names(graph), ("report", "_shown"))

    def test_other_types_are_not_resolved(self) -> None:
        source = RUST.replace("self.shown(limit)", "Other::shown(limit)")
        graph = _graphs(source, "src/list.rs")["List"]
        self.assertEqual(_edges(graph), {"summary": [], "shown": [], "focus_handle": []})

    def test_member_tier_languages_match_specs(self) -> None:
        expected = frozenset(spec.name for spec in LANGUAGE_SPECS if spec.container_nodes)
        self.assertEqual(MEMBER_TIER_LANGUAGES, expected)

    def test_scope_switch_is_the_constant(self) -> None:
        cases = (
            (
                "swift",
                "Shelf.swift",
                SWIFT,
                "Shelf",
                ("title", "format", "applicationDidFinishLaunching"),
            ),
            ("rust", "src/list.rs", RUST, "List", ("summary", "shown", "focus_handle")),
            ("python", "store.py", PYTHON, "Store", ("report", "_shown")),
        )
        for language, path, source, domain, names in cases:
            with self.subTest(language):
                block = parse(source, path).blocks[0]
                with mock.patch.object(canon01_member_graph, "MEMBER_TIER_LANGUAGES", frozenset()):
                    self.assertEqual(member_tier_graphs(block), ())
                with mock.patch.object(
                    canon01_member_graph, "MEMBER_TIER_LANGUAGES", frozenset({language})
                ):
                    graphs = {g.domain: g for g in member_tier_graphs(block)}
                    self.assertEqual(_names(graphs[domain]), names)


if __name__ == "__main__":
    unittest.main()
