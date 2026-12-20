"""Slop recall: which planted fixture sites each rule fires on, read from `topdown check --json`.

`expected.json` lists, per language and rule key, the planted `path:line` sites that must fire
(`sites`) and the planted sites the rule misses today (`missed`, each key with a `why`). Run
`python -m tests.slop.recall` to print `language key found/planted` for every entry.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from tests.unit._oracle import run_cli
from topdown.core.rule_table import CHECKED_ROWS

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED_PATH = Path(__file__).parent / "expected.json"
SLOP_LANGUAGES = ("python", "typescript", "rust", "swift", "go", "c", "zig")
RECALL_EXCLUDED: dict[str, str] = {
    **{
        row.key: "taste or size band: measured on the corpus, not slop recall"
        for row in CHECKED_ROWS
        if row.key.startswith("CANON-01/")
    },
    "CANON-02/unmapped-dir": "needs an exhaustive directory layout; covered by conformance",
    "CANON-08/missing-reason": "waiver meta rules; fixtures carry no waivers",
    "CANON-08/stale-waiver": "waiver meta rules; fixtures carry no waivers",
}


# [L0] Languages Whose Fixture Directory Exists (Only These Are Checked)
def present_languages() -> list[str]:
    return [language for language in SLOP_LANGUAGES if (FIXTURES / language).is_dir()]


# [L0] Rule Keys A Language Must Plant Sites For: Default-On Checked Rows, Not Excluded
def required_keys(language: str) -> list[str]:
    return sorted(
        row.key
        for row in CHECKED_ROWS
        if row.checker
        and row.default_level != "off"
        and language in row.languages
        and row.key not in RECALL_EXCLUDED
    )


# [L0] The Parsed `check --json` Payload For One Language's Fixture Directory (Run Once)
@cache
def check_payload(language: str) -> dict[str, Any]:
    fixture = FIXTURES / language
    result = run_cli("check", "--json", "--config", str(fixture / "topdown.toml"), str(fixture))
    return json.loads(result.stdout)


# [L0] Why A Language's Fixtures Cannot Be Checked Here (Zig Without Its Grammar Pack), Else None
def unavailable_reason(language: str) -> str | None:
    if language == "zig" and "zig" not in check_payload(language).get("grammars", {}):
        return "zig grammar not installed"
    return None


# [L0] Rule Key -> The `path:line` Sites It Fires On (Paths Relative To The Fixture Directory)
@cache
def fired_sites(language: str) -> dict[str, set[str]]:
    sites: dict[str, set[str]] = {}
    for violation in check_payload(language)["violations"]:
        key = f"{violation['rule']}/{violation['category']}"
        site = f"{Path(violation['path']).as_posix()}:{violation['line']}"
        sites.setdefault(key, set()).add(site)
    return sites


# [L0] The Expected Recall Table: {language: {rule_key: {"sites", "missed", "why"}}}
def load_expected() -> dict[str, dict[str, dict[str, Any]]]:
    return json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))


# [L1] `language key found/planted` Lines For Every Entry; found counts the sites that fire
def recall_lines() -> list[str]:
    expected = load_expected()
    lines = []
    for language in present_languages():
        fired = fired_sites(language)
        for key, entry in sorted(expected.get(language, {}).items()):
            found = sum(1 for site in entry["sites"] if site in fired.get(key, set()))
            planted = len(entry["sites"]) + len(entry["missed"])
            lines.append(f"{language} {key} {found}/{planted}")
    return lines


if __name__ == "__main__":
    print("\n".join(recall_lines()))
