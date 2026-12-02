"""One file judge for the edit hook: base ref, stricter config, pending waivers (R5, R6, R7)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import NamedTuple

from topdown.core.hook_config import Deadline
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.waiver_gate import (
    moved_waiver_lines,
    pending_waiver_lines,
    without_waivers,
)
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule
from topdown.shell.config_origin import without_spent_tier_hint
from topdown.shell.git import head_blob
from topdown.shell.grammar_probe import probe_grammar_facts
from topdown.shell.hook_basis import HookBasis, evaluate_under, judged_config
from topdown.shell.hook_diff import judge_edit, with_syntax_verdict

PENDING_NOTICE = (
    "topdown-ignore at {path}:{line} is new since the base and is not applied by the hook"
)
MOVED_NOTICE = (
    "topdown-ignore at {path}:{line} moved or was renamed onto a different symbol since the base "
    "and is not applied by the hook"
)


class JudgedFile(NamedTuple):
    verdict: HookVerdict
    pending: tuple[int, ...]


# [L0] Judge One Edited File Against Its Base Under The Stricter Config, Without New Waivers
def judge_target(
    target: Path,
    parsed: ParsedFile,
    basis: HookBasis,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
    deadline: Deadline | None = None,
) -> JudgedFile:
    blob = head_blob(target, basis.base.ref)
    base_text = blob.text if blob.status == "tracked" else None
    base_parsed = _parsed_base(parsed, base_text)
    pending = pending_waiver_lines(parsed, base_text, base_parsed=base_parsed)
    judged = without_waivers(parsed, pending) if pending else parsed
    evaluate = partial(evaluate_under, basis=basis, block_rules=block_rules, file_rules=file_rules)
    verdict = judge_edit(
        target,
        judged,
        evaluate(judged),
        judged_config(basis),
        blob=blob,
        evaluate=evaluate,
        ref=basis.base.ref,
        deadline=deadline,
        pregated=True,  # evaluate_under gated each side under its own config
    )
    verdict = with_syntax_verdict(verdict, target, parsed, deadline=deadline, ref=basis.base.ref)
    moved = set(moved_waiver_lines(parsed, pending, base_parsed))
    notices = tuple(
        (MOVED_NOTICE if line in moved else PENDING_NOTICE).format(
            path=basis.rel_current, line=line
        )
        for line in pending
    )
    verdict = verdict._replace(
        blocking=without_spent_tier_hint(verdict.blocking, basis),
        context=without_spent_tier_hint(verdict.context, basis),
        notices=(*verdict.notices, *notices),
    )
    return JudgedFile(verdict, pending)


# [L2] The Base Text Parsed Under The Probed Grammars, None Without A Base
def _parsed_base(parsed: ParsedFile, base_text: str | None) -> ParsedFile | None:
    if base_text is None:
        return None
    return build_parsed_file(
        base_text, parsed.rel_posix_path, parsed.abs_path_str, probe_grammar_facts()
    )
