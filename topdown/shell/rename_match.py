"""Spot a plain `mv`: an untracked file whose units mostly match a file HEAD still lists."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import PurePosixPath

from topdown.core.ir.builder import build_parsed_file
from topdown.core.report.diff_findings import unit_fingerprints
from topdown.shell.grammar_probe import probe_grammar_facts

MIN_UNIT_MATCH = 0.5


# [L1] The Deleted HEAD Path Whose Units Most Match The New File's (None Below Half Of Them)
def moved_source(new_rel: str, new_text: str, deleted_texts: Mapping[str, str]) -> str | None:
    current = _fingerprints(new_rel, new_text)
    if not current:
        return None
    best_path: str | None = None
    best_share = 0.0
    for old_rel, old_text in deleted_texts.items():
        if PurePosixPath(old_rel).suffix != PurePosixPath(new_rel).suffix:
            continue
        old_prints = set(_fingerprints(old_rel, old_text).values())
        matched = sum(1 for digest in current.values() if digest in old_prints)
        share = matched / len(current)
        if share >= MIN_UNIT_MATCH and share > best_share:
            best_path, best_share = old_rel, share
    return best_path


# [L2] Unit Fingerprints Of Source Text Under A Repository-Relative Name
def _fingerprints(rel_posix: str, text: str) -> dict[str, str]:
    return unit_fingerprints(build_parsed_file(text, rel_posix, rel_posix, probe_grammar_facts()))
