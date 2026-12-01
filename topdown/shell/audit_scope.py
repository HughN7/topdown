"""Which audited files get judged, and the reason for every one that does not (read-only)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from topdown.core.audit.models import COULD_NOT_READ, NotCovered
from topdown.core.config import TopdownConfig
from topdown.core.generated import is_generated_source
from topdown.shell.audit_git import AuditFileSet
from topdown.shell.discovery import (
    describe_file_extension,
    is_skipped_dir_name,
    is_supported_target,
)
from topdown.shell.hook_basis import is_excluded
from topdown.shell.workspace_config import CONFIG_FILENAME


class Scope(NamedTuple):
    """`texts` are the judged files (repo-relative path to disk text); `generated` the supported
    files carrying a generated marker now; `not_covered` everything no check judged."""

    texts: dict[str, str]
    generated: tuple[str, ...]
    not_covered: tuple[NotCovered, ...]


# [L0] Split Every Audited Path Into Judged Files And Not-Covered Entries With A Reason
def classify_files(root: Path, files: AuditFileSet, configs: Sequence[TopdownConfig]) -> Scope:
    nested = frozenset(files.nested)
    every = sorted({*files.changed, *files.untracked, *files.ignored, *nested})
    texts: dict[str, str] = {}
    generated: list[str] = []
    skipped: list[NotCovered] = [
        NotCovered("(audit)", f"{COULD_NOT_READ}: {reason}") for reason in files.unreadable
    ]
    for rel in every:
        reason = _reason_not_judged(root, rel, rel in nested, configs)
        if reason is None:
            reason = _read_into(root, rel, texts, generated)
        if reason is not None:
            skipped.append(NotCovered(rel, reason))
    return Scope(texts, tuple(generated), tuple(skipped))


# [L2] Why A Path Is Not Judged Before Its Text Is Read, Or None When It Should Be Read
def _reason_not_judged(
    root: Path, rel: str, in_nested_repo: bool, configs: Sequence[TopdownConfig]
) -> str | None:
    posix = PurePosixPath(rel)
    if any(is_skipped_dir_name(part) for part in posix.parts[:-1]):
        return "inside a directory Topdown skips (virtualenv, node_modules and the like)"
    if not is_supported_target(Path(rel)):
        return f"not a supported source file ({describe_file_extension(Path(rel))})"
    if in_nested_repo and _own_config_above(root, posix) is not None:
        return f"inside a nested repository with its own {CONFIG_FILENAME}"
    if all(is_excluded(rel, config) for config in configs):
        return "excluded by exclude_dirs in the config"
    return None


# [L3] The Nested Repository's Own Config File Above A Path (Below Root), Else None
def _own_config_above(root: Path, posix: PurePosixPath) -> Path | None:
    for parent in posix.parents:
        if str(parent) == ".":
            return None
        if (root / parent / ".git").exists():
            candidate = root / parent / CONFIG_FILENAME
            return candidate if candidate.is_file() else None
    return None


# [L2] Judge One Readable File (Fills `texts`, Or `generated`), Else Return Why It Is Not Covered
def _read_into(root: Path, rel: str, texts: dict[str, str], generated: list[str]) -> str | None:
    text, problem = _read_text(root, rel)
    if text is None:
        return problem
    if is_generated_source(text, PurePosixPath(rel).name):
        generated.append(rel)
        return "generated file (marker or generated file name)"
    texts[rel] = text
    return None


# [L3] A File's UTF-8 Text And None, Or None And The Reason It Could Not Be Read
def _read_text(root: Path, rel: str) -> tuple[str | None, str | None]:
    try:
        return (root / rel).read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as error:
        return None, f"{COULD_NOT_READ} the file: {type(error).__name__}"
