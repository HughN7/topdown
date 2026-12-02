"""Human-readable `--refactor-plan` text rendering from the plan payload (pure)."""

from __future__ import annotations

from topdown.core.report.narrow import dict_rows, items

CYCLES_HEADER = "Cycles:"
EMPTY_QUEUE = "(no files in refactor queue)"
DEAD_CODE_HEADER = "Phase 3 Dead-Code Verify:"
DEAD_CODE_NONE = "Phase 3 Dead-Code Verify: none discovered"


# [L0] Render Cycles, Phase-Grouped Queue, And The Dead-Code Verify Footer
def format_refactor_plan_text(plan_payload: dict[str, object]) -> str:
    lines: list[str] = []
    cycles = dict_rows(plan_payload.get("cycles"))
    if cycles:
        lines.append(CYCLES_HEADER)
        for row in cycles:
            files = ", ".join(str(file_path) for file_path in items(row.get("files")))
            lines.append(f"  {row['id']}: {files}")
    queue = dict_rows(plan_payload.get("queue"))
    lines.extend(_queue_lines(queue))
    if not queue:
        lines.append(EMPTY_QUEUE)
    dead_cmds = [str(cmd) for cmd in items(plan_payload.get("suggested_dead_code_commands"))]
    if dead_cmds:
        lines.append(DEAD_CODE_HEADER)
        lines.extend(f"  {cmd}" for cmd in dead_cmds)
    else:
        lines.append(DEAD_CODE_NONE)
    return "\n".join(lines)


# [L1] Phase Headers And Per-File Queue Lines
def _queue_lines(queue: list[dict[str, object]]) -> list[str]:
    lines: list[str] = []
    current_phase: int | None = None
    for row in queue:
        phase = int(str(row["phase"]))
        if current_phase != phase:
            current_phase = phase
            lines.append(f"[Phase {phase}]")
        deps_text = ", ".join(str(dep) for dep in items(row.get("local_deps")))
        hotspots = len(items(row.get("cc_hotspots")))
        lines.append(
            f"  [{row['verification_surface']}] {row['path']} — "
            f"{row['violations_count']} violations, {hotspots} hotspots, deps=[{deps_text}]"
        )
    return lines
