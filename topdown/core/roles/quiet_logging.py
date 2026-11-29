"""Roles for LLM-02/quiet-fallback: a catch or except handler that logs and then carries on.

Each construct is one language-neutral role. This module holds only the per-language spellings: the
logger names and the keyword literals each language uses. A language missing from a table has no
such construct, and the rule reads nothing for it.

Roles:
- LOG_CALLEE: a logging call. Its callee names a logger in a dotted segment (`logger.error`,
  `self.log.warn`, `console.error`) or is the whole callee (`print`). Matched in lowercase, with
  leading and trailing underscores ignored, so `_logger` and `LOGGER` both count.
- QUIET_TAIL: the optional statement after the logging calls. `pass` and `continue` are words. A
  `return` is quiet when it is bare or returns a literal.
- LITERAL: a returned value that is a literal. Keyword literals are per language; numbers, quoted
  strings and empty collections are spelled the same way in every language.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

# LOG_CALLEE: logger names per language, lowercase. `print` is the bare call in Python and Swift.
LOG_CALLEE_NAMES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"logger", "logging", "log", "print"}),
        "typescript": frozenset({"console", "logger", "log"}),
        "tsx": frozenset({"console", "logger", "log"}),
        "javascript": frozenset({"console", "logger", "log"}),
        "swift": frozenset({"logger", "print"}),
    }
)
# QUIET_TAIL: statement words that let the code go on without the error.
QUIET_TAIL_WORDS = frozenset({"pass", "continue"})
RETURN_WORD = re.compile(r"return(?!\w)")
# LITERAL: keyword literals per language (a Python `None`, a TS `null`, a Swift `nil`).
LITERAL_KEYWORDS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"None", "True", "False"}),
        "typescript": frozenset({"null", "undefined", "true", "false"}),
        "tsx": frozenset({"null", "undefined", "true", "false"}),
        "javascript": frozenset({"null", "undefined", "true", "false"}),
        "swift": frozenset({"nil", "true", "false"}),
    }
)
# LITERAL, shared spellings: a number (`-1`, `0x1F`, `1_000`), a quoted string, an empty collection.
NUMBER_LITERAL = re.compile(r"-?\d[\w.]*")
# EXIT_CODE: a positive integer return is a CLI exit code, an error exit and not a quiet fallback.
EXIT_CODE_LITERAL = re.compile(r"[1-9]\d*")
QUOTED_LITERAL = re.compile(r"\"[^\"\\]*\"|'[^'\\]*'")
EMPTY_COLLECTION_LITERALS = frozenset({"[]", "{}", "()"})
