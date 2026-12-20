"""Top-level `baseline` key: optional baseline JSON path relative to the config's folder (pure)."""

from __future__ import annotations

from collections.abc import Mapping

BASELINE_KEY = "baseline"
TYPE_ERROR = "baseline must be a non-empty path string."
WORKSPACE_ERROR = (
    "baseline cannot be set in [workspace]; set it in each project's own topdown.toml."
)
THRESHOLDS_ERROR = "baseline is a top-level key; it cannot be set in [thresholds]."


# Read A Project's Own baseline Path String (Errors Carry No "Invalid topdown.toml:" Prefix)
def parse_baseline(own: Mapping[str, object]) -> tuple[str | None, str | None]:
    workspace = own.get("workspace")
    if isinstance(workspace, dict) and BASELINE_KEY in workspace:
        return None, WORKSPACE_ERROR
    thresholds = own.get("thresholds")
    if isinstance(thresholds, dict) and BASELINE_KEY in thresholds:
        return None, THRESHOLDS_ERROR
    if BASELINE_KEY not in own:
        return None, None
    value = own[BASELINE_KEY]
    if not isinstance(value, str) or not value.strip():
        return None, TYPE_ERROR
    return value.strip(), None
