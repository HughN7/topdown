"""Banned agent-facing phrases shared by the text sweeps."""

from __future__ import annotations

BANNED_TRUST_PHRASES = (
    "run `topdown trust`",
    "run topdown trust",
    "then `topdown trust`",
    "until approved",
)

ESCAPE_PHRASES = (
    "opt out",
    "set any rule",
    "config disable",
    "topdown uninstall",
    "topdown setup",
    "topdown config",
)

BANNED_PHRASES = BANNED_TRUST_PHRASES + ESCAPE_PHRASES
