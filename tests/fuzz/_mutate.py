"""Hypothesis mutation strategy: damage a seed with line, bracket, byte, unicode and EOL edits."""

from __future__ import annotations

from typing import NamedTuple

from hypothesis import strategies as st

BRACKETS = "(){}[]<>"
JUNK = ("\x00", "‮", "﻿", "\U0001f600", "é", "́", "퟿", "\t\t", "\r", "\\")
KINDS = ("drop_line", "dup_line", "swap_brackets", "drop_bracket", "truncate", "insert", "eol")


class Edit(NamedTuple):
    kind: str
    first: int
    second: int
    junk: str


@st.composite
def edits(draw: st.DrawFn) -> Edit:
    """One mutation; the indices are folded into range by `apply_mutation`."""
    return Edit(
        draw(st.sampled_from(KINDS)),
        draw(st.integers(min_value=0, max_value=100_000)),
        draw(st.integers(min_value=0, max_value=100_000)),
        draw(st.sampled_from(JUNK)),
    )


# [L0] Positions Of Every Bracket Character In `text`
def _bracket_positions(text: str) -> list[int]:
    return [index for index, char in enumerate(text) if char in BRACKETS]


# [L1] Drop Or Duplicate The Line Picked By `pick`
def _edit_line(text: str, pick: int, *, duplicate: bool) -> str:
    lines = text.splitlines(keepends=True)
    if not lines:
        return text
    index = pick % len(lines)
    middle = [lines[index], lines[index]] if duplicate else []
    return "".join(lines[:index] + middle + lines[index + 1 :])


# [L1] Swap Two Bracket Characters
def _swap_brackets(text: str, first: int, second: int) -> str:
    spots = _bracket_positions(text)
    if len(spots) < 2:
        return text
    chars = list(text)
    left, right = spots[first % len(spots)], spots[second % len(spots)]
    chars[left], chars[right] = chars[right], chars[left]
    return "".join(chars)


# [L1] Delete One Bracket Character
def _drop_bracket(text: str, pick: int) -> str:
    spots = _bracket_positions(text)
    if not spots:
        return text
    index = spots[pick % len(spots)]
    return text[:index] + text[index + 1 :]


# [L1] Cut The UTF-8 Bytes At A Random Offset And Decode Leniently
def _truncate(text: str, pick: int) -> str:
    raw = text.encode("utf-8", errors="replace")
    return raw[: pick % (len(raw) + 1)].decode("utf-8", errors="replace")


# [L1] CRLF On The Lines Whose Bit Is Set In `mask`, LF On The Rest
def _mix_eols(text: str, mask: int) -> str:
    lines = text.splitlines()
    return "".join(
        line + ("\r\n" if (mask >> (index % 16)) & 1 else "\n") for index, line in enumerate(lines)
    )


# [L2] Apply One Mutation To Text
def apply_mutation(text: str, edit: Edit) -> str:
    kind, first, second, junk = edit
    if kind in ("drop_line", "dup_line"):
        return _edit_line(text, first, duplicate=kind == "dup_line")
    if kind == "swap_brackets":
        return _swap_brackets(text, first, second)
    if kind == "drop_bracket":
        return _drop_bracket(text, first)
    if kind == "truncate":
        return _truncate(text, first)
    if kind == "insert":
        spot = first % (len(text) + 1)
        return text[:spot] + junk + text[spot:]
    return _mix_eols(text, first)


# [L3] Apply A Sequence Of Mutations In Order
def mutate(text: str, sequence: list[Edit]) -> str:
    for edit in sequence:
        text = apply_mutation(text, edit)
    return text
