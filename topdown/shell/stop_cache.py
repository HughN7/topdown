"""On-disk verdict cache and unjudged list for the Stop check (`.topdown/cache/`).

A file's verdict is keyed by (content hash, effective config hash, base blob hash, topdown
version), so an edited file, a changed config or a moved base never matches a stale entry. A
missing, corrupt or unwritable cache only means re-judge; nothing here raises.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import asdict, fields, is_dataclass
from pathlib import Path
from typing import NamedTuple

from topdown import __version__
from topdown.core.models import Violation
from topdown.core.report.balance import BalanceTally
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell.event_log import LOG_DIR, prepare_log_dir

VERDICT_PATH = (LOG_DIR, "cache", "stop-verdicts.json")
UNJUDGED_PATH = (LOG_DIR, "cache", "stop-unjudged.json")
# Bump whenever what a cached verdict means changes inside one topdown version.
CACHE_FORMAT = 1

Entries = dict[str, dict[str, object]]


class FileOutcome(NamedTuple):
    """Everything the Stop fold needs from one judged file, so a cache hit needs no parse."""

    verdict: HookVerdict
    pending: tuple[tuple[str, int, str], ...]
    before: BalanceTally
    after: BalanceTally


# [L1] The Cache Key For One File Under One Basis: Content, Configs, Base Blob, Matches, Version
# The base matches are the renames and deletions a new file's base came from ("" for a base file).
def outcome_key(
    text: str, configs: tuple[object, ...], base_blob: str, base_matches: str = ""
) -> str:
    try:
        stable = json.dumps(configs, sort_keys=True, default=_plain)
    except TypeError:  # Why: mixed-type mapping keys cannot sort; the order is still stable
        stable = json.dumps(configs, default=_plain)
    parts = (
        __version__,
        str(CACHE_FORMAT),
        _digest(text),
        _digest(stable),
        _digest(base_blob),
        _digest(base_matches),
    )
    return "|".join(parts)


# [L3] A Config Value JSON Cannot Hold: Dataclass Fields, Mappings And Sets In A Fixed Order
def _plain(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(str(item) for item in value)
    return str(value)


# [L3] A Short Stable Hash Of Text
def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:32]


# [L2] The Cached Entries By Root-Relative Path ({} On A Missing, Corrupt Or Foreign File)
def load_verdicts(root: Path) -> Entries:
    try:
        data = json.loads(root.joinpath(*VERDICT_PATH).read_text(encoding="utf-8"))
        if data["format"] != CACHE_FORMAT or data["version"] != __version__:
            return {}
        files = data["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(files, dict):
        return {}
    return {rel: item for rel, item in files.items() if isinstance(item, dict)}


# [L1] The Cached Outcome Of One Path When Its Key Matches (None Is A Miss, Including A Bad Shape)
def cached_outcome(entries: Entries, rel: str, key: str) -> FileOutcome | None:
    item = entries.get(rel)
    if item is None or item.get("key") != key:
        return None
    try:
        return _decode(item["outcome"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


# [L1] One Cache Entry For A Judged File
def entry_for(key: str, outcome: FileOutcome) -> dict[str, object]:
    return {"key": key, "outcome": _encode(outcome)}


# [L1] Write The Verdict Cache Atomically; The Failure Reason Or None (Never Raises)
def save_verdicts(root: Path, entries: Entries) -> str | None:
    body = {"format": CACHE_FORMAT, "version": __version__, "files": entries}
    return _write_json(root.joinpath(*VERDICT_PATH), body)


class Unjudged(NamedTuple):
    """What the last stop did not get to: file paths, and whether the duplicate pass was cut."""

    paths: frozenset[str] = frozenset()
    duplicates: bool = False


# [L2] What The Last Stop Left Over (Nothing On A Missing Or Unreadable List; Never Raises)
def load_unjudged(root: Path) -> Unjudged:
    try:
        data = json.loads(root.joinpath(*UNJUDGED_PATH).read_text(encoding="utf-8"))
        names = data["paths"]
        duplicates = data["duplicates"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return Unjudged()
    if not isinstance(names, list):
        return Unjudged()
    return Unjudged(frozenset(name for name in names if isinstance(name, str)), duplicates)


# [L2] Remember What This Stop Did Not Get To (Nothing Clears The List); The Failure Or None
def save_unjudged(root: Path, left: Unjudged) -> str | None:
    target = root.joinpath(*UNJUDGED_PATH)
    if not left.paths and not left.duplicates:
        try:
            target.unlink(missing_ok=True)
        except OSError as err:
            return f"unjudged list not cleared: {err}"
        return None
    return _write_json(target, {"paths": sorted(left.paths), "duplicates": left.duplicates})


# [L3] Write JSON Atomically Under `.topdown/cache`; The Failure Reason Or None
def _write_json(target: Path, body: object) -> str | None:
    scratch = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        prepare_log_dir(target.parent.parent)
        target.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_text(json.dumps(body), encoding="utf-8")
        os.replace(scratch, target)
    except OSError as err:
        scratch.unlink(missing_ok=True)
        return f"stop cache not saved: {err}"
    return None


# [L2] One Outcome As JSON Data
def _encode(outcome: FileOutcome) -> dict[str, object]:
    verdict = outcome.verdict
    return {
        "blocking": [asdict(item) for item in verdict.blocking],
        "context": [asdict(item) for item in verdict.context],
        "notices": list(verdict.notices),
        "preexisting": verdict.preexisting,
        "skipped": list(verdict.skipped),
        "syntax_blocked": verdict.syntax_blocked,
        "partial": verdict.partial,
        "pending": [list(row) for row in outcome.pending],
        "before": outcome.before._asdict(),
        "after": outcome.after._asdict(),
    }


# [L2] One Outcome From JSON Data (Raises KeyError/TypeError/ValueError On A Wrong Shape)
def _decode(data: object) -> FileOutcome:
    if not isinstance(data, dict):
        raise TypeError("outcome is not an object")
    verdict = HookVerdict(
        blocking=tuple(Violation(**item) for item in data["blocking"]),
        context=tuple(Violation(**item) for item in data["context"]),
        notices=tuple(str(item) for item in data["notices"]),
        preexisting=int(data["preexisting"]),
        skipped=tuple(str(item) for item in data["skipped"]),
        syntax_blocked=data["syntax_blocked"] is True,
        partial=data["partial"] is True,
    )
    pending = tuple((str(path), int(line), str(key)) for path, line, key in data["pending"])
    return FileOutcome(verdict, pending, _tally(data["before"]), _tally(data["after"]))


# [L3] A Balance Tally From JSON Data
def _tally(data: object) -> BalanceTally:
    if not isinstance(data, dict):
        raise TypeError("tally is not an object")
    return BalanceTally(
        over_lines=int(data["over_lines"]),
        code_lines=int(data["code_lines"]),
        functions=int(data["functions"]),
        single_use=int(data["single_use"]),
        cap_hugging=int(data["cap_hugging"]),
        body_lengths=tuple(int(item) for item in data["body_lengths"]),
    )
