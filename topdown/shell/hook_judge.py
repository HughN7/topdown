"""One file judge for the edit hook: base ref, stricter config, pending waivers (R5, R6, R7)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import NamedTuple

from topdown.core.hook_config import Deadline
from topdown.core.models import ParsedFile
from topdown.core.report.diff_findings import HookVerdict
from topdown.core.report.waiver_gate import pending_waiver_lines, without_waivers
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule
from topdown.shell.git import head_blob
from topdown.shell.hook_basis import HookBasis, evaluate_under, judged_config
from topdown.shell.hook_diff import judge_edit, with_syntax_verdict

PENDING_NOTICE = (
    "topdown-ignore at {path}:{line} is new since the base and is not applied by the hook"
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
    pending = pending_waiver_lines(parsed, blob.text if blob.status == "tracked" else None)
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
    notices = tuple(PENDING_NOTICE.format(path=basis.rel_current, line=line) for line in pending)
    return JudgedFile(verdict._replace(notices=(*verdict.notices, *notices)), pending)
