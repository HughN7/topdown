"""HookBasis: judge each edited file under the stricter of the approved and the on-disk config.

R7: an unpushed config edit may only tighten. The approved config comes from the base ref
(or the root trust copy); `stricter_hook` and `stricter_findings` keep the harder of the two.
The order direction is not a strictness, so the hooks use the approved (base) value in place of
the on-disk one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.config_overrides import config_for_path
from topdown.core.config_tighten import same_rules, stricter_findings, stricter_hook
from topdown.core.models import ParsedFile, Violation
from topdown.core.rules.registry import BlockRule, FileRule, PlainBlockRule, evaluate_parsed_file
from topdown.shell.base_config import BaseOrigin, base_config_for
from topdown.shell.git import BaseRef, git_root_of, probe_dir_of, resolve_base_ref
from topdown.shell.hook_diff import gate_violations
from topdown.shell.runner import relative_posix
from topdown.shell.setup_health import setup_health
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, root_trust

TRUST_UNREADABLE_NOTICE = (
    "Topdown: the trust file is unreadable or was changed by hand; "
    "no base is trusted, so every file counts as new."
)
ORDER_DIFFERS_NOTICE = (
    "Topdown: CANON-01/order is {hook} in the hooks and Stop (the approved config) "
    "but {disk} in `topdown check` (the on-disk config); "
    "the hooks and Stop keep {hook} until a human approves the change with `topdown trust`."
)


@dataclass(frozen=True)
class HookBasis:
    base: BaseRef
    current: TopdownConfig
    baseline: TopdownConfig
    rel_current: str
    rel_base: str
    origin: BaseOrigin


# [L0] The Approved And On-Disk Configs For One Edited File, Each Resolved For Its Own Path
def basis_for(target: Path, disk: TopdownConfig, base: BaseRef | None = None) -> HookBasis:
    base = base or base_ref_for(target.parent)  # Stop passes the base its health check chose
    found = base_config_for(target.parent, base, disk)
    rel_current = relative_posix(target, Path(disk.root_posix))
    rel_base = relative_posix(target, Path(found.config.root_posix))
    return HookBasis(
        base,
        config_for_path(disk, rel_current),
        config_for_path(found.config, rel_base),
        rel_current,
        rel_base,
        found.origin,
    )


# [L1] The Base The Hooks Judge Against: The Setup Health Check's Base When The Setup Is Healthy
def base_ref_for(probe: Path) -> BaseRef:
    git_top = git_root_of(probe_dir_of(probe))
    if git_top is None:
        return resolve_base_ref(probe)
    health = setup_health(git_top)
    return health.base if health.ok else _fallback_base(probe)


# [L2] Base Ref From The Root Trust Commit; A Trust File That Fails Validation Means No Base
def _fallback_base(probe: Path) -> BaseRef:
    record = root_trust(probe)
    base = resolve_base_ref(probe, record.commit if record else None)
    if base.source in ("remote", "none"):
        return base
    if record is not None:  # a trust point exists but is unreachable: never the agent's HEAD
        return base if base.source == "trust" else BaseRef(None, "trust", "", base.notice)
    git_top = git_root_of(probe_dir_of(probe))
    if git_top is not None and (git_top / TRUST_DIR / TRUST_NAME).exists():
        return BaseRef(None, "trust", "", TRUST_UNREADABLE_NOTICE)
    return base


# [L0] The Current Config With The Stricter [hook] Table Of The Two
def judged_config(basis: HookBasis) -> TopdownConfig:
    return replace(basis.current, hook=stricter_hook(basis.baseline.hook, basis.current.hook))


# [L1] The Notice When The Approved Order Direction Differs From The On-Disk One (Empty If Equal)
def order_notice(basis: HookBasis) -> str:
    if basis.current.order == basis.baseline.order:
        return ""
    return ORDER_DIFFERS_NOTICE.format(hook=basis.baseline.order, disk=basis.current.order)


# [L0] Excluded Only When Both The On-Disk And The Approved Config Exclude The File
def is_excluded_under(basis: HookBasis) -> bool:
    return is_excluded(basis.rel_current, basis.current) and is_excluded(
        basis.rel_base, basis.baseline
    )


# [L3] True When A Path Sits Under One Of The Config's exclude_dirs
def is_excluded(rel_posix: str, config: TopdownConfig) -> bool:
    return any(
        rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in config.exclude_dirs
    )


# [L1] One File's Gated Findings Under The Stricter Of The On-Disk And Approved Config; The Order
# Direction Is Not A Strictness, So The Approved (Base) Value Replaces The On-Disk One
def evaluate_under(
    parsed: ParsedFile,
    basis: HookBasis,
    *,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None = None,
    file_rules: Sequence[FileRule] | None = None,
) -> tuple[Violation, ...]:
    # E.20: the order direction is the base config's until the change is approved (never the disk's)
    current_cfg = replace(basis.current, order=basis.baseline.order)
    current = _gated(parsed, current_cfg, block_rules, file_rules)
    if basis.rel_base == basis.rel_current and same_rules(current_cfg, basis.baseline):
        return tuple(current)
    rerooted = _rerooted(parsed, basis.rel_base)
    approved = _gated(rerooted, basis.baseline, block_rules, file_rules)
    back = [replace(entry, path=basis.rel_current) for entry in approved]
    return stricter_findings(current, back)  # one file's findings only: the key has no path


# [L2] A File's Findings Under One Resolved Config, With Boundary Findings Gated
def _gated(
    parsed: ParsedFile,
    config: TopdownConfig,
    block_rules: Sequence[BlockRule | PlainBlockRule] | None,
    file_rules: Sequence[FileRule] | None,
) -> list[Violation]:
    found = evaluate_parsed_file(parsed, config, block_rules=block_rules, file_rules=file_rules)
    return gate_violations(found, config)


# [L2] The Parsed File Re-Rooted To The Path The Approved Config Sees
def _rerooted(parsed: ParsedFile, rel_base: str) -> ParsedFile:
    if rel_base == parsed.rel_posix_path:
        return parsed
    blocks = tuple(replace(block, file_path=rel_base) for block in parsed.blocks)
    return replace(parsed, rel_posix_path=rel_base, blocks=blocks)
