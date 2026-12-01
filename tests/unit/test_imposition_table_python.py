"""Imposition table, Python: what a snippet imposes (exempt) or flags, one row per case.

Each row is (case, path, source, probe, expected). Probes are listed in _imposition_rows.py.
Positive twins sit next to the negative rows they were written against.
"""

from __future__ import annotations

import unittest

from topdown.core.roles.imposed_signatures import Imposition

from ._imposition_rows import Row, check_rows, finding_rows, member_rows
from .test_member_tier_graph import PYTHON

SEVEN = "alpha, beta, gamma, delta, eps, zeta, eta"
PY_HANDLE = f"def handle({SEVEN}):\n    return alpha\n"
FAMILY_COPIES = "".join(f"def {name}({SEVEN}):\n    return alpha\n" for name in "abc")
FAMILY_NAMED_COPIES = "".join(f"def fn_{name}({SEVEN}):\n    return alpha\n" for name in "abc")
STUB_FAMILY = (
    "".join(f"def {name}(a, b, c, d, e, f, g):\n    return 0\n" for name in ("handle", "h2", "h3"))
    + "T = [h2]\n"
)

PY_SAME_FILE_OVERRIDE = (
    "from typing import Any\n"
    "class Base:\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_TRANSITIVE_OVERRIDE = (
    "from typing import Any\n"
    "class Root:\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Middle(Root):\n"
    "    pass\n"
    "class Leaf(Middle):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_OVERRIDE_OTHER_NAME = (
    "from typing import Any\n"
    "class Base:\n"
    "    def fetch(self, key: Any) -> int:\n"
    "        return 1\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_OVERRIDE_IMPORTED_BASE = (
    "from typing import Any\n"
    "from asyncio import base_events\n"
    "class Impl(base_events.BaseEventLoop):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 2\n"
)
PY_ABSTRACT_STUB = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    '        """Load one value."""\n'
    "        raise NotImplementedError\n"
)
PY_STUB_WITH_OTHER_STATEMENT = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    "        log(key)\n"
    "        raise NotImplementedError\n"
)
PY_STUB_OTHER_EXCEPTION = (
    "from typing import Any\n"
    "class Store:\n"
    "    def load(self, key: Any) -> int:\n"
    "        raise ValueError('no')\n"
)
PY_FREE_STUB = "from typing import Any\ndef load(key: Any) -> int:\n    raise NotImplementedError\n"
PY_FAMILY_WITH_OUTLIER = (
    "from typing import Any\n"
    "def handle_a(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_b(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_c(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_d(first: Any) -> None:\n"
    "    return None\n"
)
PY_TABLE = 'HANDLERS = {"a": handle_a}\n'
PY_FAMILY_OF_TWO = (
    "from typing import Any\n"
    "def handle_a(first: Any, second: str) -> None:\n"
    "    return None\n"
    "def handle_b(first: Any, second: str) -> None:\n"
    "    return None\n"
)
PY_DUNDER_EQ = (
    "from typing import Any\nclass Vector:\n    def __eq__(self, other: Any) -> bool:\n"
    "        return True\n"
)
PY_PLAIN_ANY = (
    "from typing import Any\nclass Vector:\n    def scale(self, other: Any) -> bool:\n"
    "        return True\n"
)
PY_INIT_ANY = (
    "from typing import Any\nclass Vector:\n    def __init__(self, payload: Any) -> None:\n"
    "        self.payload = payload\n"
)
PY_FREE_DUNDER = "from typing import Any\ndef __eq__(other: Any) -> bool:\n    return True\n"
PY_SUBCLASS = (
    "from typing import Any\n"
    "class Impl(Base):\n"
    "    def load(self, key: Any) -> int:\n"
    "        return 1\n"
)
PY_HOOK = (
    "from typing import Any\n\ndef hook(payload: Any) -> None:\n    return None\n\nregister(hook)\n"
)
PY_STAR_FORMAT = "def log(fmt, *args: Any):\n    return fmt\n"
PY_STAR_NO_FORMAT = "def collect(values, *args: Any):\n    return values\n"
PY_BASE_RUN = "class Base:\n    def run(self):\n        raise NotImplementedError\n\n"
PY_WIDE_BASE_RUN = f"class Base:\n    def run(self, {SEVEN}):\n        return alpha\n\n"
PY_GETTER_DOCSTRING = (
    'class B:\n    def size(self):\n        """How many."""\n        return len(self._items)\n'
)
PY_BOX = (
    "class Box:\n"
    "    def name(self):\n"
    "        return self._name\n"
    "\n"
    "    def reset(self):\n"
    "        self._name = None\n"
    "\n"
    "    def size(self) -> int:\n"
    "        return len(self._name)\n"
)
PY_ROLES = (
    "class K:\n"
    "    @property\n"
    "    def size(self):\n"
    "        return 1\n"
    "\n"
    "    def at(self, i):\n"
    "        return i\n"
)

ROWS: tuple[Row, ...] = (
    # Role IMPOSED_SIGNATURE: a same-file base fixes the override's signature.
    Row(
        "same-file-override-exempt-base-flagged",
        "store.py",
        PY_SAME_FILE_OVERRIDE,
        "escape-bag",
        [3],
    ),
    Row("override-resolves-through-bases", "store.py", PY_TRANSITIVE_OVERRIDE, "escape-bag", [3]),
    Row("override-of-other-name-flagged", "store.py", PY_OVERRIDE_OTHER_NAME, "escape-bag", [3, 6]),
    Row("imported-base-not-resolved", "store.py", PY_OVERRIDE_IMPORTED_BASE, "escape-bag", [4]),
    Row("abstract-stub-exempt", "store.py", PY_ABSTRACT_STUB, "escape-bag", []),
    Row(
        "stub-with-other-statement-flagged",
        "store.py",
        PY_STUB_WITH_OTHER_STATEMENT,
        "escape-bag",
        [3],
    ),
    Row("stub-other-exception-flagged", "store.py", PY_STUB_OTHER_EXCEPTION, "escape-bag", [3]),
    Row("free-function-raises-not-implemented-flagged", "load.py", PY_FREE_STUB, "escape-bag", [2]),
    Row("protocol-dunder-in-class-exempt", "vector.py", PY_DUNDER_EQ, "escape-bag", []),
    Row("plain-method-any-flagged", "vector.py", PY_PLAIN_ANY, "escape-bag", [3]),
    Row("init-any-flagged", "vector.py", PY_INIT_ANY, "escape-bag", [3]),
    Row("free-dunder-any-flagged", "vector.py", PY_FREE_DUNDER, "escape-bag", [2]),
    Row("star-args-after-format-exempt", "log.py", PY_STAR_FORMAT, "escape-bag", []),
    Row("plain-star-args-flagged", "collect.py", PY_STAR_NO_FORMAT, "escape-bag", [1]),
    Row("subclass-is-not-an-imposing-container", "impl.py", PY_SUBCLASS, "escape-bag", [3]),
    # Signature families: a shared parameter list alone is not a table; a table entry makes it one.
    Row(
        "two-functions-sharing-a-list-flag-any",
        "handlers.py",
        PY_FAMILY_OF_TWO,
        "escape-bag",
        [2, 4],
    ),
    Row(
        "family-members-warn-outlier-blocks",
        "handlers.py",
        PY_FAMILY_WITH_OUTLIER + PY_TABLE,
        "escape-bag/block",
        [8],
    ),
    Row(
        "family-members-warn",
        "handlers.py",
        PY_FAMILY_WITH_OUTLIER + PY_TABLE,
        "escape-bag/warn",
        [2, 4, 6],
    ),
    # Escape-bag probes and arity probes for the same callback and copy shapes.
    Row(
        "escape-bag-callback-warns",
        "hook.py",
        PY_HOOK,
        "escape-bag/warn",
        [3],
    ),
    Row(
        "escape-bag-callback-does-not-block",
        "hook.py",
        PY_HOOK,
        "escape-bag/block",
        [],
    ),
    Row(
        "escape-bag-copies-without-table-all-flag",
        "bag.py",
        "from typing import Any\n"
        + "".join(
            f"def fn_{name}(first1: Any, second2: int) -> None:\n    return None\n"
            for name in "abc"
        ),
        "escape-bag/block",
        [2, 4, 6],
    ),
    # Arity: a callback or table entry warns, a plain binding blocks, and a family
    # without a table blocks.
    Row(
        "throwaway-assignment-does-not-exempt",
        "keep.py",
        PY_HANDLE + "_keep = handle\n",
        "arity/block",
        [1],
    ),
    Row(
        "same-named-parameter-does-not-exempt",
        "shadow.py",
        PY_HANDLE + "\ndef other(handle):\n    print(handle)\n",
        "arity/block",
        [1],
    ),
    Row(
        "same-named-local-does-not-exempt",
        "local.py",
        PY_HANDLE + "\ndef other():\n    handle = 1\n    print(handle)\n",
        "arity/block",
        [1],
    ),
    Row(
        "unrelated-member-read-does-not-exempt",
        "member.py",
        f"def total({SEVEN}):\n    return alpha\n\n"
        "def use(order):\n    amount = order.total\n    show(order.total)\n",
        "arity/block",
        [1],
    ),
    Row(
        "function-passed-as-argument-warns",
        "register.py",
        PY_HANDLE + "\nregister(handle)\n",
        "arity/warn",
        [1],
    ),
    Row(
        "function-passed-as-argument-does-not-block",
        "register.py",
        PY_HANDLE + "\nregister(handle)\n",
        "arity/block",
        [],
    ),
    Row(
        "handler-table-warns",
        "table.py",
        PY_HANDLE + 'HANDLERS = {"report": handle}\n',
        "arity/warn",
        [1],
    ),
    Row(
        "handler-table-does-not-block",
        "table.py",
        PY_HANDLE + 'HANDLERS = {"report": handle}\n',
        "arity/block",
        [],
    ),
    Row(
        "three-copies-without-table-all-flag",
        "copies.py",
        FAMILY_COPIES,
        "arity/block",
        [1, 3, 5],
    ),
    Row(
        "three-copies-with-table-entry-warn",
        "table.py",
        FAMILY_NAMED_COPIES + 'TABLE = {"a": fn_a}\n',
        "arity/warn",
        [1, 3, 5],
    ),
    Row(
        "three-copies-with-table-entry-do-not-block",
        "table.py",
        FAMILY_NAMED_COPIES + 'TABLE = {"a": fn_a}\n',
        "arity/block",
        [],
    ),
    Row(
        "siblings-in-different-containers-are-not-a-family",
        "split.py",
        f"def fn_a({SEVEN}):\n    return alpha\n\n"
        f"class Left:\n    def fn_b(self, {SEVEN}):\n        return alpha\n\n"
        f"class Right:\n    def fn_c(self, {SEVEN}):\n        return alpha\n\n"
        'TABLE = {"a": fn_a}\n',
        "arity/block",
        [5, 9],
    ),
    Row("stub-family-dodge-does-not-block", "mod.py", STUB_FAMILY, "arity/block", []),
    Row("stub-family-dodge-warns", "mod.py", STUB_FAMILY, "arity/warn-count", 3),
    Row(
        "override-that-widens-the-base-flags",
        "job.py",
        PY_BASE_RUN + f"class Job(Base):\n    def run(self, {SEVEN}):\n        return alpha\n",
        "arity/block",
        [6],
    ),
    Row(
        "override-with-base-signature-stays-exempt",
        "job.py",
        PY_WIDE_BASE_RUN + f"class Job(Base):\n    def run(self, {SEVEN}):\n        return beta\n",
        "arity/block",
        [2],
    ),
    # Resolution state of a callback reference (not a signature).
    Row(
        "callback-reference-is-unresolved",
        "r.py",
        PY_HANDLE + "\nregister(handle)\n",
        "imposition",
        Imposition.UNRESOLVED,
        member="handle",
    ),
    # Members: accessor shape, role and tier-tag exemption.
    Row(
        "getter-with-docstring-is-accessor",
        "b.py",
        PY_GETTER_DOCSTRING,
        "accessor",
        True,
        member="size",
    ),
    Row("method-without-return-not-accessor", "box.py", PY_BOX, "accessor", False, member="reset"),
    Row("getter-returning-value-is-accessor", "box.py", PY_BOX, "accessor", True, member="name"),
    Row(
        "getter-with-declared-return-is-accessor", "box.py", PY_BOX, "accessor", True, member="size"
    ),
    Row("property-is-receiver-only", "k.py", PY_ROLES, "role-receiver-only", True, member="size"),
    Row(
        "method-with-parameter-not-receiver-only",
        "k.py",
        PY_ROLES,
        "role-receiver-only",
        False,
        member="at",
    ),
    Row(
        "property-is-not-computed", "k.py", PY_ROLES, "role-computed-property", False, member="size"
    ),
    Row("property-needs-no-tier-tag", "store.py", PYTHON, "tier-tag", [6, 11]),
)


class PythonImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))

    def test_member_rows(self) -> None:
        check_rows(self, member_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
