"""CANON-03/escape-bag is quiet for erased values a known Apple API dictates (Swift)."""

from __future__ import annotations

import unittest

from ._oracle import check_source

PATH = "Sources/App/Store.swift"


# [L0] (Line, Level) Of Each escape-bag Finding
def bags(source: str) -> list[tuple[int, str]]:
    return [
        (v.line, v.level)
        for v in check_source(source, PATH)
        if v.rule == "CANON-03" and v.category == "escape-bag"
    ]


class AppleFlowTests(unittest.TestCase):
    # [L0] Each SecItem call takes the query at a known position
    def test_secitem_queries_are_quiet(self) -> None:
        for call in (
            "SecItemAdd(query as CFDictionary, nil)",
            "SecItemCopyMatching(query as CFDictionary, &result)",
            "SecItemDelete(query as CFDictionary)",
            "SecItemAdd(query, nil)",
        ):
            with self.subTest(call=call):
                source = f"func run(query: [CFString: Any]) {{\n    {call}\n}}\n"
                self.assertEqual(bags(source), [])

    # [L0] The second SecItemUpdate argument is a known position too
    def test_secitem_update_changes_are_quiet(self) -> None:
        source = (
            "func run(query: [String: Any], changes: [String: Any]) {\n"
            "    SecItemUpdate(query as CFDictionary, changes as CFDictionary)\n}\n"
        )
        self.assertEqual(bags(source), [])

    # [L0] A userInfo parameter passed to post or Notification is quiet
    def test_notification_user_info_is_quiet(self) -> None:
        posted = (
            "func send(info: [AnyHashable: Any]) {\n"
            "    NotificationCenter.default.post(name: .ready, object: nil, userInfo: info)\n}\n"
        )
        built = (
            "func make(info: [AnyHashable: Any]) -> Notification {\n"
            "    return Notification(name: .ready, object: nil, userInfo: info)\n}\n"
        )
        self.assertEqual(bags(posted), [])
        self.assertEqual(bags(built), [])

    # [L0] A monitor token stored from a monitor factory is quiet
    def test_monitor_token_is_quiet(self) -> None:
        source = (
            "final class Keys {\n    private var monitor: Any?\n    func start() {\n"
            "        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { $0 }\n"
            "    }\n}\n"
        )
        via_self = source.replace("        monitor =", "        self.monitor =").replace(
            "addLocal", "addGlobal"
        )
        self.assertEqual(bags(source), [])
        self.assertEqual(bags(via_self), [])

    # [L0] A plain stored dictionary still blocks
    def test_plain_stored_dictionary_still_blocks(self) -> None:
        source = "final class Box {\n    var payload: [String: Any] = [:]\n}\n"
        self.assertEqual(bags(source), [(2, "block")])

    # [L0] A stored `Any?` that no monitor factory assigns still blocks
    def test_unrelated_any_property_still_blocks(self) -> None:
        source = (
            "final class Box {\n    var token: Any?\n    func set(_ value: Int) {\n"
            "        token = value\n    }\n}\n"
        )
        self.assertEqual(bags(source), [(2, "block")])

    # [L0] A dictionary built and returned, not passed to an API, still blocks
    def test_built_and_returned_still_blocks(self) -> None:
        source = "func makeQuery() -> [String: Any] {\n    return [kSecClass as String: x]\n}\n"
        self.assertEqual(bags(source), [(1, "block")])

    # [L0] A parameter passed to a non-listed call, or at the wrong position, still blocks
    def test_other_calls_and_positions_still_block(self) -> None:
        other = "func run(query: [String: Any]) {\n    store(query)\n}\n"
        wrong = "func run(query: [String: Any]) {\n    SecItemAdd(kind, query as CFDictionary)\n}\n"
        unlabelled = "func run(query: [String: Any]) {\n    post(query)\n}\n"
        for source in (other, wrong, unlabelled):
            with self.subTest(source=source):
                self.assertEqual(bags(source), [(1, "block")])

    # [L0] Only the exempt parameter is silenced; a sibling and the return type still report
    def test_sibling_parameter_still_blocks(self) -> None:
        source = (
            "func run(query: [String: Any],\n         extra: [String: Any]) {\n"
            "    SecItemAdd(query as CFDictionary, nil)\n}\n"
        )
        self.assertEqual(bags(source), [(2, "block")])


if __name__ == "__main__":
    unittest.main()
