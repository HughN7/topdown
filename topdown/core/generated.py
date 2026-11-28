"""Generated-source detection: header marker in the first lines, or a generated file name (pure)."""

from __future__ import annotations

HEADER_LINE_LIMIT = 5
HEADER_MARKERS: tuple[str, ...] = ("@generated", "DO NOT EDIT")
GENERATED_NAME_SUFFIXES: tuple[str, ...] = (".min.js", "_pb2.py", ".pb.go", ".g.dart")


# [L3] True When A File Carries A Generated-Code Marker Or A Known Generated File Name
def is_generated_source(head_text: str, file_name: str) -> bool:
    if file_name.lower().endswith(GENERATED_NAME_SUFFIXES):
        return True
    header = head_text.splitlines()[:HEADER_LINE_LIMIT]
    return any(marker in line for line in header for marker in HEADER_MARKERS)
