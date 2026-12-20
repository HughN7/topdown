"""Shared schema version for Topdown `--json` CLI outputs (pure leaf)."""

from __future__ import annotations

SCHEMA_VERSION = 1
VERSION_JSON_ARGVS = (["--version", "--json"], ["--json", "--version"])


# Payload For `topdown --version --json`
def version_json_payload(version: str) -> dict[str, object]:
    return {"schema_version": SCHEMA_VERSION, "version": version}
