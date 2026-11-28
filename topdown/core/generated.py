"""Generated-source detection: leading header-comment markers or generated file names (pure)."""

from __future__ import annotations

import re

HEADER_LINE_LIMIT = 5
HEADER_READ_LIMIT = 1024
GENERATED_NAME_SUFFIXES: tuple[str, ...] = (".min.js", "_pb2.py", ".pb.go", ".g.dart")
GO_GENERATED_LINE = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
LEAD_MARKER_LINE = re.compile(r"^[ \t]*(?:#|//|/\*|\*|--|;)[ \t]*(?:@generated|DO NOT EDIT)\b")


# [L3] True When A File Carries A Generated-Code Marker Or A Known Generated File Name
def is_generated_source(head_text: str, file_name: str) -> bool:
    if file_name.lower().endswith(GENERATED_NAME_SUFFIXES):
        return True
    header = head_text[:HEADER_READ_LIMIT].splitlines()[:HEADER_LINE_LIMIT]
    return any(GO_GENERATED_LINE.match(line) or LEAD_MARKER_LINE.match(line) for line in header)
