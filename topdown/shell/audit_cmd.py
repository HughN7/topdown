"""`topdown audit --since <commit> [--json] [PATH]` entry point (wired end to end in lane A5)."""

from __future__ import annotations

import sys
from pathlib import Path

EXIT_ERROR = 2


# [L0] Run The Audit And Return Its Exit Code (0 Clean, 2 Blocks, Moves, Or Errors)
def run_audit(since: str, path: Path, as_json: bool) -> int:
    print(
        f"topdown audit: not implemented (since={since}, path={path}, json={as_json})",
        file=sys.stderr,
    )
    return EXIT_ERROR
