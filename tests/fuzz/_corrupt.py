"""Hypothesis strategy that corrupts a config or state file's bytes the way disks and agents do."""

from __future__ import annotations

from hypothesis import strategies as st

HUGE_TEXT = b'"' + b"x" * 200_000 + b'"'
WRONG_TYPES = (
    b"thresholds = 5\n",
    b"order = 3\n",
    b'[rules]\n"CANON-05" = 7\n',
    b'[thresholds]\nmax_function_lines = "many"\n',
    b"[thresholds]\nmax_function_lines = 99999999999999999999999\n",
    b"[[exclude]]\n",
    b"[]\n",
    b'{"version": [], "events": 5}',
    b"[1, 2, 3]",
    b"null",
    b'"just a string"',
    b'{"a": ' + b"[" * 3000 + b"]" * 3000 + b"}",
    b'{"count": 1e999, "head": ' + HUGE_TEXT + b"}",
)
JUNK_BYTES = (b"\xff\xfe\xfd", b"\x00" * 64, b"\xc3\x28", b"\x80", b"\r\n\r\n", b"\xef\xbb\xbf")


@st.composite
def corrupted(draw: st.DrawFn, original: bytes) -> bytes:
    """`original` damaged one way: cut short, spliced with junk, replaced, or retyped."""
    kind = draw(st.sampled_from(("truncate", "splice", "binary", "wrong_type", "huge", "empty")))
    cut = draw(st.integers(min_value=0, max_value=len(original)))
    if kind == "truncate":
        return original[:cut]
    if kind == "splice":
        return original[:cut] + draw(st.sampled_from(JUNK_BYTES)) + original[cut:]
    if kind == "binary":
        return draw(st.binary(min_size=1, max_size=400))
    if kind == "wrong_type":
        return draw(st.sampled_from(WRONG_TYPES))
    if kind == "huge":
        return original + b"\n" + HUGE_TEXT * draw(st.integers(min_value=1, max_value=8))
    return b""
