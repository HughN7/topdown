"""Audit report rendering: the text and JSON reports share groups, order, and exit code."""

from __future__ import annotations

import json
import unittest
from typing import cast, get_args

from tests.unit._phrases import BANNED_PHRASES
from topdown.core.audit.models import (
    AuditBlock,
    AuditReport,
    Move,
    MoveKind,
    NotCovered,
    audit_exit_code,
)
from topdown.core.audit.render import (
    BLOCKS_HEADING_TEMPLATE,
    HEADER_TEMPLATE,
    MOVE_LABELS,
    MOVES_HEADING_TEMPLATE,
    NONE_LINE,
    NOT_COVERED_HEADING_TEMPLATE,
    RESULT_CLEAN,
    RESULT_REVIEW_TEMPLATE,
    counted,
    render_json,
    render_text,
)

SINCE = "0123456789abcdef0123456789abcdef01234567"
SHORT = SINCE[:7]
FILES_JUDGED = 7
PREEXISTING = 2
JSON_KEYS = {
    "schema_version",
    "since",
    "files_judged",
    "blocks",
    "preexisting_block_count",
    "moves",
    "not_covered",
    "exit_code",
}
BLOCK_KEYS = {"path", "line", "rule", "symbol", "message"}
MOVE_KEYS = {"kind", "subject", "evidence", "detail"}
NOT_COVERED_KEYS = {"path", "reason"}


def _block(path: str = "topdown/core/a.py", line: int = 12) -> AuditBlock:
    return AuditBlock(path, line, "CANON-01/order", "helper", "callee listed before its caller")


def _move(kind: MoveKind) -> Move:
    return Move(kind, f"subject for {kind}", f"evidence for {kind}", f"detail for {kind}")


def _clean_report() -> AuditReport:
    return AuditReport(SINCE, (), 0, (), (), FILES_JUDGED)


def _full_report() -> AuditReport:
    return AuditReport(
        since=SINCE,
        blocks=(_block(),),
        preexisting_block_count=PREEXISTING,
        moves=tuple(_move(kind) for kind in MOVE_LABELS),
        not_covered=(NotCovered("vendor/lib.rs", "Rust macro bodies are only partly checked"),),
        files_judged=FILES_JUDGED,
    )


def _full_heading_lines() -> list[str]:
    return [
        HEADER_TEMPLATE.format(short=SHORT, files=counted(FILES_JUDGED, "file")),
        BLOCKS_HEADING_TEMPLATE.format(new=1, old=PREEXISTING, short=SHORT),
        MOVES_HEADING_TEMPLATE.format(count=len(MOVE_LABELS)),
        NOT_COVERED_HEADING_TEMPLATE.format(count=1),
    ]


class RenderTextTests(unittest.TestCase):
    def test_clean_report_prints_none_for_each_empty_section(self) -> None:
        lines = render_text(_clean_report()).splitlines()
        self.assertEqual(
            lines[0], HEADER_TEMPLATE.format(short=SHORT, files=counted(FILES_JUDGED, "file"))
        )
        self.assertIn(BLOCKS_HEADING_TEMPLATE.format(new=0, old=0, short=SHORT), lines)
        self.assertEqual(lines.count(f"  {NONE_LINE}"), 3)
        self.assertEqual(lines[-1], RESULT_CLEAN)

    def test_one_of_each_section_appears_in_order(self) -> None:
        lines = render_text(_full_report()).splitlines()
        positions = [lines.index(heading) for heading in _full_heading_lines()]
        self.assertEqual(positions, sorted(set(positions)))
        self.assertEqual(
            lines[-1],
            RESULT_REVIEW_TEMPLATE.format(
                blocks=counted(1, "block"), moves=counted(len(MOVE_LABELS), "move")
            ),
        )

    def test_block_line_names_path_line_rule_symbol_and_message(self) -> None:
        block = _block()
        text = render_text(_full_report())
        expected = f"{block.path}:{block.line} [{block.rule}] {block.symbol}: {block.message}"
        self.assertIn(expected, text)

    def test_each_move_kind_shows_its_label_and_its_move_line(self) -> None:
        text = render_text(_full_report())
        for kind, label in MOVE_LABELS.items():
            with self.subTest(kind=kind):
                self.assertIn(label, text)
                move = _move(kind)
                self.assertIn(f"{move.subject}: {move.detail} ({move.evidence})", text)

    def test_not_covered_line_names_path_and_reason(self) -> None:
        item = NotCovered("vendor/lib.rs", "Rust macro bodies are only partly checked")
        self.assertIn(f"{item.path}: {item.reason}", render_text(_full_report()))

    def test_output_does_not_depend_on_input_order(self) -> None:
        blocks = (_block("b.py", 3), _block("a.py", 9), _block("a.py", 2))
        moves = (_move("worktree_unjudged"), _move("waiver_added"))
        forward = AuditReport(SINCE, blocks, 0, moves, (), FILES_JUDGED)
        backward = AuditReport(
            SINCE, tuple(reversed(blocks)), 0, tuple(reversed(moves)), (), FILES_JUDGED
        )
        self.assertEqual(render_text(forward), render_text(backward))
        text = render_text(forward)
        self.assertLess(text.index("a.py:2"), text.index("a.py:9"))
        self.assertLess(text.index("a.py:9"), text.index("b.py:3"))
        self.assertLess(
            text.index(MOVE_LABELS["waiver_added"]), text.index(MOVE_LABELS["worktree_unjudged"])
        )

    def test_moves_alone_never_print_clean(self) -> None:
        report = AuditReport(SINCE, (), 0, (_move("waiver_added"),), (), FILES_JUDGED)
        text = render_text(report)
        self.assertNotIn(RESULT_CLEAN, text)
        self.assertEqual(
            text.splitlines()[-1],
            RESULT_REVIEW_TEMPLATE.format(blocks=counted(0, "block"), moves=counted(1, "move")),
        )

    def test_blocks_alone_never_print_clean(self) -> None:
        report = AuditReport(SINCE, (_block(),), 0, (), (), FILES_JUDGED)
        self.assertNotIn(RESULT_CLEAN, render_text(report))

    def test_preexisting_blocks_alone_still_print_clean(self) -> None:
        report = AuditReport(SINCE, (), PREEXISTING, (), (), FILES_JUDGED)
        lines = render_text(report).splitlines()
        self.assertIn(BLOCKS_HEADING_TEMPLATE.format(new=0, old=PREEXISTING, short=SHORT), lines)
        self.assertEqual(lines[-1], RESULT_CLEAN)


class RenderJsonTests(unittest.TestCase):
    def test_top_level_keys_match_the_text_groups(self) -> None:
        payload = render_json(_full_report())
        self.assertEqual(set(payload), JSON_KEYS)
        self.assertEqual(payload["since"], SINCE)
        self.assertEqual(payload["files_judged"], FILES_JUDGED)
        self.assertEqual(payload["preexisting_block_count"], PREEXISTING)

    def test_entries_use_the_documented_keys(self) -> None:
        payload = render_json(_full_report())
        blocks = cast(list[dict[str, object]], payload["blocks"])
        moves = cast(list[dict[str, object]], payload["moves"])
        not_covered = cast(list[dict[str, object]], payload["not_covered"])
        self.assertTrue(all(set(entry) == BLOCK_KEYS for entry in blocks))
        self.assertTrue(all(set(entry) == MOVE_KEYS for entry in moves))
        self.assertTrue(all(set(entry) == NOT_COVERED_KEYS for entry in not_covered))

    def test_exit_code_is_two_with_blocks_or_moves_and_zero_when_clean(self) -> None:
        self.assertEqual(render_json(_clean_report())["exit_code"], 0)
        self.assertEqual(render_json(_full_report())["exit_code"], 2)
        self.assertEqual(render_json(_full_report())["exit_code"], audit_exit_code(_full_report()))

    def test_output_does_not_depend_on_input_order(self) -> None:
        blocks = (_block("b.py", 3), _block("a.py", 9))
        moves = (_move("worktree_unjudged"), _move("waiver_added"))
        forward = AuditReport(SINCE, blocks, 0, moves, (), FILES_JUDGED)
        backward = AuditReport(
            SINCE, tuple(reversed(blocks)), 0, tuple(reversed(moves)), (), FILES_JUDGED
        )
        self.assertEqual(render_json(forward), render_json(backward))

    def test_payload_round_trips_through_plain_json(self) -> None:
        payload = render_json(_full_report())
        self.assertEqual(json.loads(json.dumps(payload)), payload)


class MoveLabelTests(unittest.TestCase):
    def test_every_move_kind_has_a_label(self) -> None:
        self.assertEqual(set(MOVE_LABELS), set(get_args(MoveKind)))

    def test_agent_facing_strings_pass_the_banned_phrase_sweep(self) -> None:
        strings = (
            *MOVE_LABELS.values(),
            HEADER_TEMPLATE,
            BLOCKS_HEADING_TEMPLATE,
            MOVES_HEADING_TEMPLATE,
            NOT_COVERED_HEADING_TEMPLATE,
            NONE_LINE,
            RESULT_CLEAN,
            RESULT_REVIEW_TEMPLATE,
        )
        for text in strings:
            for phrase in BANNED_PHRASES:
                with self.subTest(text=text, phrase=phrase):
                    self.assertNotIn(phrase, text.lower())

    def test_rendered_text_passes_the_banned_phrase_sweep(self) -> None:
        text = render_text(_full_report()).lower()
        for phrase in BANNED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
