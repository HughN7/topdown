"""On-disk cache of the Stop's cross-file duplicate findings (`stop-duplicates.json`).

One entry per config group, keyed by every file's content key in the group, the changed paths,
the on-disk and approved configs, the base commit, the grammars and the topdown version. Any
changed file therefore misses, and a hit equals what a recompute would give. Only a finished
pass is stored. A missing, corrupt or unwritable cache only means recompute; nothing here raises.
`topdown audit` never reads it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from dataclasses import asdict
from pathlib import Path

from topdown import __version__
from topdown.core.config import TopdownConfig
from topdown.core.models import Violation
from topdown.shell.event_log import LOG_DIR
from topdown.shell.git import BaseRef, resolve_commit
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.runner import ScanSession, relative_posix
from topdown.shell.skeleton_cache import file_keys
from topdown.shell.stop_cache import _write_json, outcome_key

DUPLICATES_PATH = (LOG_DIR, "cache", "stop-duplicates.json")
# Bump whenever what a cached finding list means changes inside one topdown version.
CACHE_FORMAT = 1
_LEVELS = ("block", "warn")
_CONFIDENCES = ("structural", "review-candidate")


# [L2] The Key Of One Group's Duplicate Pass; None When The Base Commit Cannot Be Named
def duplicates_key(
    root: Path,
    session: ScanSession,
    *,
    changed: Collection[Path],
    approved: TopdownConfig,
    base: BaseRef,
) -> str | None:
    commit = "no-base" if base.ref is None else resolve_commit(root, base.ref)
    if commit is None:
        return None
    keys = file_keys(root, list(session.targets.files))
    # Why: the parsed text is what the findings come from, so it is keyed as it was parsed.
    parsed_keys = []
    for item in session.parsed:
        digest = hashlib.sha256(item.raw_source.encode(errors="replace")).hexdigest()
        parsed_keys.append(f"{item.rel_posix_path}\0{digest}")
    names = sorted(f"{relative_posix(path, root)}\0{key}" for path, key in keys.items())
    changed_rels = sorted(relative_posix(path, root) for path in changed)
    text = "\n".join([*names, "parsed", *sorted(parsed_keys), "changed", *changed_rels])
    return outcome_key(text, (session.config, approved, probe_grammar_facts()), commit)


# [L2] The Findings Cached For A Group When Their Key Matches (None: Miss, Corrupt Or Foreign)
def load_duplicates(root: Path, group: str, key: str) -> tuple[Violation, ...] | None:
    try:
        item = _read_groups(root)[group]
        if not isinstance(item, dict) or item["key"] != key:
            return None
        return tuple(_decode(row) for row in item["found"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


# [L2] Store One Group's Finished Findings Beside The Other Groups'; The Failure Or None
def save_duplicates(root: Path, group: str, key: str, found: Collection[Violation]) -> str | None:
    try:
        groups = _read_groups(root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        groups = {}
    groups[group] = {"key": key, "found": [asdict(item) for item in found]}
    body = {"format": CACHE_FORMAT, "version": __version__, "groups": groups}
    return _write_json(root.joinpath(*DUPLICATES_PATH), body)


# [L3] The Cached Groups (Raises On A Missing, Foreign Or Mistyped File)
def _read_groups(root: Path) -> dict[str, object]:
    data = json.loads(root.joinpath(*DUPLICATES_PATH).read_text(encoding="utf-8"))
    if data["format"] != CACHE_FORMAT or data["version"] != __version__:
        raise ValueError("foreign duplicates cache")
    groups = data["groups"]
    if not isinstance(groups, dict):
        raise TypeError("groups is not an object")
    return groups


# [L3] One Violation From JSON Data (Raises ValueError/TypeError On A Wrong Shape)
def _decode(row: object) -> Violation:
    if not isinstance(row, dict):
        raise TypeError("finding is not an object")
    found = Violation(**row)
    texts = (found.path, found.rule, found.message, found.symbol)
    if not all(isinstance(text, str) for text in texts) or not isinstance(found.line, int):
        raise TypeError("finding field has the wrong type")
    if found.level not in _LEVELS or found.confidence not in _CONFIDENCES:
        raise ValueError("finding has an unknown level or confidence")
    if found.category is not None and not isinstance(found.category, str):
        raise TypeError("finding category is not text")
    if found.measure is not None and not isinstance(found.measure, int):
        raise TypeError("finding measure is not a number")
    return found
