"""Roles shared by CANON-03/arity and CANON-03/escape-bag: caller-context params, metatypes, and
Any openers.

Per-language spellings are data here; the rule modules read them through their predicates. Every
table is keyed by language, so `tests/unit/test_roles_completeness.py` requires each other
supported language to be listed there with a reason.
"""

from __future__ import annotations

# Role CALLER_CONTEXT_PARAM: a parameter whose default is the caller's location (Swift `#fileID`,
# `#filePath`, `#file`, `#line`, `#column`, `#function`, `#dsohandle`). The compiler supplies it at
# every call site, so it is not a value the author passes and does not count toward arity.
CALLER_CONTEXT_PARAM: dict[str, frozenset[str]] = {
    "swift": frozenset(
        {"#fileID", "#filePath", "#file", "#line", "#column", "#function", "#dsohandle"}
    ),
}

# Role METATYPE_SUFFIX: a type spelled `Name.Type` (or `.Protocol`) names a type object, not a value
# of `Name`. `Any.Type` and `any P.Type` are not value erasure. `AnyClass` is a metatype alias that
# is not in any erasure set, so it needs no entry.
METATYPE_SUFFIXES: dict[str, frozenset[str]] = {
    "swift": frozenset({".Type", ".Protocol"}),
}

# Role ANY_OPENER: a call that reads the dynamic type of its argument, mapped to the argument label
# it reads. A function that passes one of its erased (Any) parameters to such a call has opened the
# value, which makes its signature a review candidate, not a structural escape bag.
ANY_OPENER_CALLS: dict[str, dict[str, str]] = {
    "swift": {"Mirror": "reflecting", "type": "of"},
}
