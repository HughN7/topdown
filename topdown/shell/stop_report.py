"""What the Stop hook tells a human: pending waivers and visible bypass moves (spec R6, R11, R12).

`.topdown/stop-state.json` remembers the comparison base of the last stop (including blocked stops
when `[hook] log` is enabled); a change between two stops is reported, never acted on.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from topdown.shell.event_log import LOG_DIR, prepare_log_dir
from topdown.shell.git import BaseRef

STATE_FILE = "stop-state.json"
BASE_MOVED = "Topdown: the comparison base changed since the last stop ({old} -> {new})."
UNRECORDED = "Topdown: comparing against {base}."
ENV_ACTIVE = "Topdown: TOPDOWN_* override active: {names}."
PENDING_HEADER = "Topdown: {count} new waiver(s) not applied until a human approves it:"
SAME_WARNS = "Topdown: same {count} {noun} as the last Stop."
MAX_PENDING_LINES = 10
# The TOPDOWN_* variables that change what hooks judge. None does today (TOPDOWN_LOCK_CONFIGS only
# adds protection), so none is reported; add a name here only when a variable loosens a hook.
LOOSENING_VARS: frozenset[str] = frozenset()
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


class StopState(NamedTuple):
    base: str
    warn_hash: str = ""


# [entry] The State To Remember After A Stop: Base Identity And Optional Warning Digest
def current_state(base: BaseRef, warn_hash: str = "") -> StopState:
    return StopState(f"{base.source}:{base.label}:{base.ref or '-'}", warn_hash)


# The Last Remembered State; None When There Is None Or It Does Not Read
def read_state(root: Path) -> StopState | None:
    try:
        data = json.loads((root / LOG_DIR / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    base = data.get("base")
    if not isinstance(base, str):
        return None
    warn_hash = data.get("warn_hash")
    return StopState(base, warn_hash if isinstance(warn_hash, str) else "")


# Remember STATE; The Failure Reason Or None, Never Raises
def write_state(root: Path, state: StopState) -> str | None:
    try:
        prepare_log_dir(root / LOG_DIR)
        body = json.dumps(state._asdict())
        (root / LOG_DIR / STATE_FILE).write_text(body, encoding="utf-8")
    except OSError as exc:
        return exc.strerror or str(exc)
    return None


# Warning Lines For An Exit-0 Stop: Full Text When Changed, One Summary Line When Unchanged
def deduped_warn_lines(
    rendered: Sequence[str], context_count: int, previous: StopState | None
) -> tuple[list[str], str]:
    if not rendered:
        return [], ""
    digest = warn_digest(rendered)
    if previous is not None and previous.warn_hash and previous.warn_hash == digest:
        noun = "warning" if context_count == 1 else "warnings"
        return [SAME_WARNS.format(count=context_count, noun=noun)], digest
    return list(rendered), digest


# SHA-256 Digest Of Rendered Exit-0 Warning Lines ("" When There Are None)
def warn_digest(lines: Sequence[str]) -> str:
    if not lines:
        return ""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# Lines For Moves Since The Previous Stop And For Active TOPDOWN_* Overrides
def bypass_lines(previous: StopState | None, state: StopState, env: Mapping[str, str]) -> list[str]:
    lines: list[str] = []
    if previous is not None:
        lines.extend(_moved_lines(previous, state))
    else:
        lines.extend(_unrecorded_lines(state))
    names = sorted(name for name in env if name in LOOSENING_VARS)
    if names:
        lines.append(ENV_ACTIVE.format(names=", ".join(names)))
    return lines


# One Line Naming The Base When No Earlier Stop Is Recorded And It Is Not The Remote Default
# (A Deleted State File Must Not Hide A Non-Default Setup)
def _unrecorded_lines(state: StopState) -> list[str]:
    if state.base.startswith("remote:"):
        return []
    source_label, _, ref = state.base.rpartition(":")
    label = source_label.partition(":")[2]
    base = label if ref in ("-", label) else f"{label} {ref[:12]}"
    base = base or "no base (every file counts as new)"
    return [UNRECORDED.format(base=base)]


# The Base Move Between Two States
def _moved_lines(previous: StopState, state: StopState) -> list[str]:
    if previous.base == state.base:
        return []
    old, new = (
        _FULL_SHA.sub(lambda hit: hit[0][:12], text) for text in (previous.base, state.base)
    )
    return [BASE_MOVED.format(old=old, new=new)]


# The Pending-Waiver Header And Up To Ten `path:line key` Lines
def pending_lines(pending: Sequence[tuple[str, int, str]]) -> list[str]:
    if not pending:
        return []
    shown = [f"  {path}:{line} {key}" for path, line, key in pending[:MAX_PENDING_LINES]]
    more = len(pending) - MAX_PENDING_LINES
    return [
        PENDING_HEADER.format(count=len(pending)),
        *shown,
        *([f"  +{more} more"] if more > 0 else []),
    ]
