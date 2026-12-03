"""`topdown init` output builders: starter topdown.toml, manifest, and text summary."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from topdown.core.config import THRESHOLD_DEFAULTS
from topdown.core.config_guard import (
    Expectation,
    guard_reason,
    refusal_line,
    restore_line_endings,
    split_line_endings,
)
from topdown.core.config_order import DEFAULT_ORDER, OrderDirection
from topdown.core.report.level_proposal import findings_per_kloc
from topdown.shell.config_write import unwritable_reason, write_atomically
from topdown.shell.init_scan import (
    LANG_PACK_PATHS,
    FindingScan,
    RepoScan,
    proposed_levels,
    proposed_order,
)

TEST_DIRS_SHOWN = 3
TIER_TAG_QUESTION = (
    "Require a tier-tag comment above every function? "
    "(off is fine: tags are optional, only an optional [L0] is taught)"
)
LOOP_NAME_QUESTION = (
    "Allow i, j and k as names declared in a loop header (for i in ..., for (let i = 0; ...))? "
    "(recommended: yes; other one-letter names stay flagged)"
)
THRESHOLDS_HEADER = re.compile(r"^\s*\[thresholds\]\s*(#.*)?$")
TABLE_HEADER = re.compile(r"^\s*\[")
THRESHOLDS_KEY = re.compile(r"^\s*thresholds\s*[.=]")
EXISTS_STATUS = "exists (kept; pass --force to overwrite)"
WRITTEN_STATUSES = frozenset({"created", "overwritten"})
NOT_APPLIED_LINE = (
    "topdown.toml exists; proposals NOT applied "
    "(a human can edit topdown.toml or rerun with --force)"
)
SVELTE_SCRIPT_NOTE = (
    "Svelte script-only analysis inspects <script> and <script module> blocks "
    "(markup/CSS/runes are excluded)."
)
RULE_QUICK_REFERENCE = (
    '# "LLM-03" = "block"               # level of a whole rule family (a human sets it)',
    '# "CANON-03/escape-bag" = "block"   # level of one category (a human sets it)',
    "# Rule families: CANON-01 CANON-02 CANON-03 CANON-05 CANON-08 LLM-02 LLM-03 LLM-05",
    "#                 LLM-06 LLM-07 LLM-08  "
    "(levels: block | warn | off; `topdown rules --table` lists keys)",
)
# Legacy [thresholds] keys the starter leaves out: config still reads them, no rule does.
STARTER_OMITTED_THRESHOLDS = frozenset({"max_nesting_depth"})
HOOK_SNIPPET: dict[str, object] = {
    "hooks": {
        "PostToolUse": [
            {
                "matcher": "Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": "topdown hook"}],
            }
        ]
    }
}


@dataclass(frozen=True)
class StarterSettings:
    """Choices rendered into the starter topdown.toml."""

    exclude_dirs: tuple[str, ...] = ()
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    candidate_pure_dirs: tuple[str, ...] = ()
    candidate_shell_dirs: tuple[str, ...] = ()
    require_tier_tags: bool = False
    allow_loop_index_names: bool = False
    exhaustive_dirs: bool = True
    rule_levels: tuple[tuple[str, str], ...] = ()
    workspace_packages: tuple[str, ...] = ()
    block_on: str = "new"
    order: OrderDirection = DEFAULT_ORDER


# [L2] Commented [rules] Quick Reference, Accepted Levels, Active [thresholds], And [boundaries]
def build_starter_toml(settings: StarterSettings) -> str:
    lines = [
        "# topdown.toml - all AST rules default ON. Rule levels are changed by a human.",
        "# A level takes effect in hooks only after `topdown trust` (or a push).",
        "# Use bare directory prefixes relative to this file (do not append /** globs).",
        "",
        f"exclude_dirs = {json.dumps(list(settings.exclude_dirs))}",
        "# CANON-01/order direction: set once here (not inherited, not per path)",
        f'order = "{settings.order}"',
        "",
        *workspace_lines(settings.workspace_packages),
        "[rules]",
        *(f'"{key}" = "{level}"' for key, level in settings.rule_levels),
        *RULE_QUICK_REFERENCE,
        "",
        "[thresholds]",
        *threshold_lines(settings),
        "",
        "[boundaries]",
        *boundary_lines(settings),
        *hook_lines(settings),
    ]
    return "\n".join(lines) + "\n"


# [L3] `[hook]` Table Only When A Clean Repo Blocks On All Findings (Otherwise The Default "new")
def hook_lines(settings: StarterSettings) -> list[str]:
    if settings.block_on != "all":
        return []
    return ["", "[hook]", 'block_on = "all"']


# [L3] Root `[workspace]` Table For Detected Packages (Empty When The Repo Declares No Workspace)
def workspace_lines(packages: tuple[str, ...]) -> list[str]:
    if not packages:
        return []
    return ["[workspace]", f"packages = {json.dumps(list(packages))}", "inherit = true", ""]


# [L2] Manifest Dict (JSON Output And Text Summary Source)
def build_init_manifest(
    scan: RepoScan, toml_status: str, settings: StarterSettings
) -> dict[str, object]:
    packs = recommended_packs(scan)
    has_boundaries = bool(settings.pure_dirs or settings.shell_dirs)
    manifest: dict[str, object] = {
        "root": str(scan.root_dir),
        "detected_languages": list(scan.languages),
        "detected_frameworks": list(scan.frameworks),
        "recommended_zones": list(scan.recommended_zones),
        "recommended_packs": list(packs),
        "topdown_toml_status": toml_status,
        "existing_agent_files": list(scan.existing_agent_files),
        "suggested_verify_commands": list(scan.suggested_verify_commands),
        "boundaries": {
            "pure_dirs": list(settings.pure_dirs),
            "shell_dirs": list(settings.shell_dirs),
            "candidate_pure_dirs": list(scan.candidate_pure_dirs),
            "candidate_shell_dirs": list(scan.candidate_shell_dirs),
        },
        "hook_snippet": HOOK_SNIPPET,
        "next_steps": build_next_steps(scan, packs, has_boundaries),
        "scan": scan_manifest(scan.findings),
        "proposed_levels": proposal_rows(scan),
        "proposals_applied": not toml_status.startswith("exists"),
        "workspace_packages": list(settings.workspace_packages),
        "order": order_manifest(scan.findings, proposed_order(scan), toml_status, settings),
    }
    return manifest


# [L3] Order Proposal Counts For The Manifest (written Is None When An Existing Config Is Kept)
def order_manifest(
    findings: FindingScan, proposed: str, toml_status: str, settings: StarterSettings
) -> dict[str, object]:
    return {
        "proposed": proposed,
        "callee_above": findings.order_callee_above,
        "callee_below": findings.order_callee_below,
        "written": None if toml_status.startswith("exists") else settings.order,
    }


# [L3] Scan Counts For The Manifest (Files, Test-Classified Files, Their Dirs, Code kloc)
def scan_manifest(findings: FindingScan) -> dict[str, object]:
    return {
        "files": findings.file_count,
        "test_files": findings.test_file_count,
        "test_dirs": list(findings.test_dirs),
        "kloc": round(findings.kloc, 1),
    }


# [L3] Proposed Level And Findings Per kloc For Each Proposed Rule Key
def proposal_rows(scan: RepoScan) -> dict[str, dict[str, object]]:
    findings = scan.findings
    return {
        key: {
            "level": level,
            "per_kloc": round(findings_per_kloc(findings.counts.get(key, 0), findings.kloc), 1),
        }
        for key, level in proposed_levels(scan).items()
    }


# [L3] Starter Pack List: Base + Language Packs + Zones
def recommended_packs(scan: RepoScan) -> tuple[str, ...]:
    lang_packs = [LANG_PACK_PATHS[lang] for lang in scan.languages if lang in LANG_PACK_PATHS]
    return ("core/base.md", *lang_packs, *scan.recommended_zones)


# [L3] Next Steps (Never References enforcement/run_hook.py)
def build_next_steps(scan: RepoScan, packs: tuple[str, ...], has_boundaries: bool) -> list[str]:
    steps = [
        f"Add {', '.join(packs)} to AGENTS.md (or CLAUDE.md / .cursor/rules), "
        "or let `topdown init --write-agents` manage the block.",
        "Run `topdown setup` to wire the PostToolUse hook (`topdown hook`) and the bundled "
        "skills (topdown, topdown-review, topdown-refactor; topdown-audit is human-only) "
        "into your agent harness.",
        "A human changes rule levels with `topdown config set <key> <value>`; "
        "`topdown config show` lists them. Hooks apply a change after `topdown trust` or a push "
        "(all rules are ON by default).",
        "Run `topdown --receipt <src>` on PRs for a deterministic verification summary.",
        "Once the current code is reviewed, a human runs `topdown trust` to approve it "
        "(Claude Code asks before an agent's shell command does).",
    ]
    if not has_boundaries:
        steps.insert(
            3,
            "A human sets pure_dirs/shell_dirs in topdown.toml (or `topdown config set pure_dirs "
            "a,b`) to enforce CANON-02 boundaries; hooks apply them after `topdown trust` "
            "or a push.",
        )
    if "svelte" in scan.frameworks:
        steps.append(SVELTE_SCRIPT_NOTE)
    return steps


# [L3] Write The Starter Config Unless One Exists (Overwrite Only With force)
def apply_starter_toml(toml_path: Path, content: str, *, dry_run: bool, force: bool) -> str:
    existed = toml_path.exists()
    if existed and not force:
        return EXISTS_STATUS
    if dry_run:
        return "would_overwrite" if existed else "would_create"
    toml_path.write_text(content, encoding="utf-8")
    return "overwritten" if existed else "created"


# [L3] Active [thresholds] Lines From The Shared Defaults
def threshold_lines(settings: StarterSettings) -> list[str]:
    values = {
        **THRESHOLD_DEFAULTS,
        "require_tier_tags": settings.require_tier_tags,
        "allow_loop_index_names": settings.allow_loop_index_names,
    }
    return [
        f"{name} = {json.dumps(value)}"
        for name, value in values.items()
        if name not in STARTER_OMITTED_THRESHOLDS
    ]


# [L3] Active Boundaries When Chosen; Otherwise Commented Candidates
def boundary_lines(settings: StarterSettings) -> list[str]:
    if settings.pure_dirs or settings.shell_dirs:
        return [
            f"pure_dirs = {json.dumps(list(settings.pure_dirs))}",
            f"shell_dirs = {json.dumps(list(settings.shell_dirs))}",
            f"exhaustive_dirs = {json.dumps(settings.exhaustive_dirs)}",
            "use_default_io_imports = true",
            "extra_io_imports = []",
        ]
    pure = json.dumps(list(settings.candidate_pure_dirs) or ["src/domain"])
    shell = json.dumps(list(settings.candidate_shell_dirs) or ["src/adapters"])
    return [
        f"# pure_dirs = {pure}      # candidates detected; confirm before enabling"
        if settings.candidate_pure_dirs
        else f"# pure_dirs = {pure}      # example, not detected; set your pure directory",
        f"# shell_dirs = {shell}",
        "# exhaustive_dirs = true  # defaults to true once pure_dirs or shell_dirs is set",
        "use_default_io_imports = true",
        "extra_io_imports = []",
    ]


# [L0] Human-Readable Summary Of An Init Manifest
def format_init_text(manifest: dict[str, object]) -> str:
    lines = [f"Topdown init ({manifest['root']})"]
    rows = (
        ("Detected languages", manifest.get("detected_languages"), "(none detected)"),
        ("Detected frameworks", manifest.get("detected_frameworks"), ""),
        ("Recommended zones", manifest.get("recommended_zones"), ""),
        ("Recommended packs", manifest.get("recommended_packs"), ""),
        ("Workspace packages", manifest.get("workspace_packages"), ""),
    )
    for label, value, empty in rows:
        text = ", ".join(map(str, value)) if isinstance(value, list) and value else empty
        if text:
            lines.append(f"  {label + ':':<22}{text}")
    lines.extend(scan_text_lines(manifest))
    lines.extend(order_text_lines(manifest))
    lines.append(f"  {'topdown.toml:':<22}{manifest['topdown_toml_status']}")
    lines.extend(workspace_text_lines(manifest))
    if isinstance(manifest.get("agents_md_status"), str):
        doc_label = str(manifest.get("agents_md_file") or "AGENTS.md")
        lines.append(f"  {doc_label + ':':<22}{manifest['agents_md_status']}")
    verify = manifest.get("suggested_verify_commands")
    if isinstance(verify, list) and verify:
        lines.append(f"  {'Suggested verify:':<22}{'; '.join(map(str, verify))}")
    lines.extend(["", "Next steps:"])
    steps = manifest.get("next_steps")
    step_items = steps if isinstance(steps, list) else []
    lines.extend(f"  {idx}. {step}" for idx, step in enumerate(step_items, start=1))
    return "\n".join(lines)


# [L3] "Order direction:" Line (Empty For Manifests Without An Order Entry)
def order_text_lines(manifest: dict[str, object]) -> list[str]:
    order = manifest.get("order")
    if not isinstance(order, dict):
        return []
    above = int(order["callee_above"])
    total = above + int(order["callee_below"])
    written = order.get("written")
    detected = order["proposed"]
    if written is None:
        tail = "topdown.toml exists, order not changed"
    elif written == detected:
        tail = f'topdown.toml: order = "{written}"'
    else:
        tail = f'kept {written}; to adopt it set order = "{detected}" in topdown.toml'
    return [
        f"Order direction: detected {detected} ({above} of {total} call edges "
        f"have the callee above its caller); {tail}"
    ]


# [L3] "Package configs" Hint Printed Only When The Root Config Declares Workspace Packages
def workspace_text_lines(manifest: dict[str, object]) -> list[str]:
    packages = manifest.get("workspace_packages")
    if not isinstance(packages, list) or not packages:
        return []
    hint = "add pkg/topdown.toml only where a package differs (e.g. a strict pure core)."
    inherit = "package topdown.toml files do not inherit order; set it in each one"
    return [f"  Package configs: {hint} Note: {inherit}."]


# [L1] "Scan:" Summary Line And One Line Per Proposed Rule Level (Empty For Manifests Without Scan)
def scan_text_lines(manifest: dict[str, object]) -> list[str]:
    scan = manifest.get("scan")
    proposals = manifest.get("proposed_levels")
    if not isinstance(scan, dict) or not isinstance(proposals, dict):
        return []
    lines = [f"  Scan: {scan_summary_text(scan)}"]
    if proposals and manifest.get("proposals_applied") is False:
        lines.append(f"  {NOT_APPLIED_LINE}")
        lines.append("  Proposed rule levels (not written):")
    elif proposals:
        lines.append("  Proposed rule levels (accepted by --yes or the prompt):")
    for key, row in proposals.items():
        lines.append(f'    "{key}" = "{row["level"]}"  # {row["per_kloc"]}/kloc in this repo')
    return lines


# [L2] "<n> files (<t> treated as tests in <dirs>), <k> kloc" From A scan Manifest Entry
def scan_summary_text(scan: dict[str, object]) -> str:
    test_files = scan.get("test_files", 0)
    test_dirs = scan.get("test_dirs")
    dirs = test_dirs if isinstance(test_dirs, list) else []
    where = f" in {_dirs_text(dirs)}" if test_files and dirs else ""
    return (
        f"{scan.get('files', 0)} files ({test_files} treated as tests{where}), "
        f"{scan.get('kloc', 0.0)} kloc"
    )


# [L3] At Most TEST_DIRS_SHOWN Test Directories Named, The Rest Counted
def _dirs_text(dirs: list[object]) -> str:
    shown = ", ".join(map(str, dirs[:TEST_DIRS_SHOWN]))
    extra = len(dirs) - TEST_DIRS_SHOWN
    if extra <= 0:
        return shown
    return f"{shown} +{extra} more"


# [L0] One Flag's Edit Of An Existing Config As Status Text (Empty When The Flag Was Not Given)
def edit_existing_threshold(
    toml_path: Path, key: str, chosen: bool | None, *, dry_run: bool
) -> str:
    if chosen is None:
        return ""
    refusal = threshold_toml_error(toml_path, key)
    if refusal is not None:
        return f"{key} not changed: {refusal}"
    edited = apply_threshold_file(toml_path, key, enabled=chosen, dry_run=dry_run)
    return f"{key} = {str(chosen).lower()}: {edited}"


# [L1] Write One Boolean [thresholds] Key Into topdown.toml (Created If Missing); The Status Word,
# Or "not changed" With The Reason When The File Is Left Alone (Unsafe Edit, Read-Only, Failed
# Write)
def apply_threshold_file(toml_path: Path, key: str, *, enabled: bool, dry_run: bool) -> str:
    existed = toml_path.is_file()
    raw = toml_path.read_bytes().decode("utf-8") if existed else ""
    if (unsafe := unsafe_edit_reason(raw)) is not None:
        return f"not changed: {refusal_line(key, unsafe)}"
    current, ending, _ = split_line_endings(raw)
    updated = set_threshold_text(current, key, enabled=enabled)
    parsed = tomllib.loads(current)
    legacy = key in parsed and "thresholds" not in parsed  # Why: an old top-level key
    expect = Expectation(None if legacy else "thresholds", frozenset(), ((key, enabled),))
    if (reason := guard_reason(current, updated, expect)) is not None:
        return f"not changed: {refusal_line(key, reason)}"
    final = restore_line_endings(updated, current, ending)
    if final == raw:
        return "unchanged"
    if (blocked := unwritable_reason(toml_path)) is not None:
        return f"not changed: cannot write {toml_path}: {blocked}."
    if dry_run:
        return "would_update" if existed else "would_create"
    try:
        write_atomically(toml_path, final)
    except OSError as exc:
        return f"not changed: cannot write {toml_path}: {exc.strerror or exc}."
    return "updated" if existed else "created"


# [L2] topdown.toml Text With One Boolean Key Set Under [thresholds]; The Key Is Always Written
# (Never Left To The Default) So A Later Default Change Shows
def set_threshold_text(toml_text: str, key: str, *, enabled: bool) -> str:
    value_line = f"{key} = {'true' if enabled else 'false'}"
    line_pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    lines = toml_text.splitlines()
    header = next((idx for idx, row in enumerate(lines) if THRESHOLDS_HEADER.match(row)), None)
    if header is None:
        legacy = _top_level_line(lines, line_pattern)
        if legacy is not None:
            lines[legacy] = value_line
            return "\n".join(lines) + "\n"
        return _with_thresholds_table(toml_text, value_line)
    end = next(
        (idx for idx in range(header + 1, len(lines)) if TABLE_HEADER.match(lines[idx])),
        len(lines),
    )
    existing = next((idx for idx in range(header + 1, end) if line_pattern.match(lines[idx])), None)
    if existing is not None:
        lines[existing] = value_line
    else:
        lines.insert(header + 1, value_line)
    return "\n".join(lines) + "\n"


# The require_tier_tags and allow_loop_index_names forms of the writers above
apply_tier_tags_file = partial(apply_threshold_file, key="require_tier_tags")
apply_loop_names_file = partial(apply_threshold_file, key="allow_loop_index_names")
set_tier_tags_text = partial(set_threshold_text, key="require_tier_tags")
set_loop_names_text = partial(set_threshold_text, key="allow_loop_index_names")


# [L3] Index Of A Wave 6 Top-Level Key Line (Before Any Table Header), Or None
def _top_level_line(lines: list[str], line_pattern: re.Pattern[str]) -> int | None:
    for index, row in enumerate(lines):
        if TABLE_HEADER.match(row):
            return None
        if line_pattern.match(row):
            return index
    return None


# [L3] Text Plus A New [thresholds] Table Holding The Given Line (Existing Text Is Kept)
def _with_thresholds_table(toml_text: str, value_line: str) -> str:
    base = toml_text.rstrip("\n")
    if not base:
        return f"[thresholds]\n{value_line}\n"
    return f"{base}\n\n[thresholds]\n{value_line}\n"


# [L2] Why A [thresholds] Boolean Line Cannot Be Edited Safely (Invalid TOML, Inline/Dotted Or
# Non-Table thresholds, Mixed Line Endings), Or None When It Can Be Edited
def threshold_toml_error(toml_path: Path, key: str) -> str | None:
    if not toml_path.is_file():
        return None
    try:
        text = toml_path.read_bytes().decode("utf-8")
        parsed = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as exc:
        return f"Invalid topdown.toml: {exc}"
    if "thresholds" in parsed and any(THRESHOLDS_KEY.match(row) for row in text.splitlines()):
        return (
            "topdown.toml writes thresholds as an inline table or dotted keys; "
            f"set {key} there by hand."
        )
    if "thresholds" in parsed and not isinstance(parsed["thresholds"], dict):
        return f"topdown.toml has a non-table thresholds value; set {key} there by hand."
    unsafe = unsafe_edit_reason(text)
    return None if unsafe is None else refusal_line(key, unsafe)


# The tier-tag form of the check above
tier_tags_toml_error = partial(threshold_toml_error, key="require_tier_tags")


# Characters str.splitlines() also ends a line on; set_threshold_text would turn them into LF
OTHER_LINE_BREAKS = ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")


# [L3] Why The Text Cannot Be Edited Line By Line (None When It Can): Mixed Or Unusual Line Breaks,
# Or Text That Is Not Valid TOML
def unsafe_edit_reason(raw: str) -> str | None:
    _, _, mixed = split_line_endings(raw)
    if mixed is not None:
        return mixed
    if any(mark in raw for mark in OTHER_LINE_BREAKS):
        return "it has a line break other than LF or CRLF"
    try:
        tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        return f"topdown.toml is not valid TOML: {exc}"
    return None
