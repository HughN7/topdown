"""Tests for `topdown check --receipt --json` (honest per-function verification surface)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT_DIR / "topdown" / "assets" / "receipt.schema.json"
TYPE_CHECKS = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "boolean": lambda value: isinstance(value, bool),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
}
NO_TAGS = "require_tier_tags = false\n"
FALSE_L1 = (
    "// [L1] Looks Pure\n"
    "export function load(url: string): unknown {\n"
    "  return fetch(url);\n"
    "}\n\n"
    "// [L1] Really Pure\n"
    "export function double(count: number): number {\n"
    "  return count * 2;\n"
    "}\n"
)
MEMBERS = (
    "export class Loader {\n"
    "  // [L0] Load\n"
    "  async load(): Promise<string> {\n"
    '    const r = await fetch("x");\n'
    "    return r.text();\n"
    "  }\n"
    "  // [L1] Clean\n"
    "  clean(text: string): string { return text.trim(); }\n"
    "}\n"
)


# [L1] Hand-Rolled Subset Of JSON Schema: type, enum, const, required, properties, items, minimum
def schema_errors(value: object, schema: dict, where: str = "$") -> list[str]:
    errors = _const_enum_errors(value, schema, where)
    kind = schema.get("type")
    if kind is not None and not TYPE_CHECKS[kind](value):
        return [*errors, f"{where}: expected {kind}"]
    if isinstance(value, int) and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{where}: below minimum")
    if isinstance(value, dict):
        errors.extend(_key_errors(value, schema, where))
        present = [(key, sub) for key, sub in schema.get("properties", {}).items() if key in value]
        for key, sub in present:
            errors.extend(schema_errors(value[key], sub, f"{where}.{key}"))
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(schema_errors(item, schema["items"], f"{where}[{index}]"))
    return errors


# [L3] The Const And Enum Checks, Which Run Before The Type Check
def _const_enum_errors(value: object, schema: dict, where: str) -> list[str]:
    errors: list[str] = []
    if "const" in schema and value != schema["const"]:
        errors.append(f"{where}: expected {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} not in enum")
    return errors


# [L3] Object Keys: Missing Required Keys, Then Unexpected Keys When Extra Keys Are Forbidden
def _key_errors(value: dict, schema: dict, where: str) -> list[str]:
    props = schema.get("properties", {})
    errors = [f"{where}: missing {key}" for key in schema.get("required", []) if key not in value]
    if schema.get("additionalProperties") is False:
        errors.extend(f"{where}: unexpected {key}" for key in value if key not in props)
    return errors


class ReceiptJsonTests(unittest.TestCase):
    def run_receipt(self, files: dict[str, str], *args: str) -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in files.items():
                (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / rel).write_text(text, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "topdown", "check", "--receipt", "--json", *args, "src"],
                cwd=tmp,
                capture_output=True,
                text=True,
                env={"PYTHONPATH": str(ROOT_DIR), "PATH": "/usr/bin:/bin"},
                check=False,
            )
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        payload = json.loads(proc.stdout)
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema_errors(payload, schema), [])
        return proc.returncode, payload

    @staticmethod
    def by_name(payload: dict) -> dict[str, dict]:
        return {row["name"]: row for row in payload["functions"]}

    def test_false_l1_tag_calling_fetch_needs_unmocked_run(self) -> None:
        code, payload = self.run_receipt({"src/a.ts": FALSE_L1})
        rows = self.by_name(payload)
        self.assertEqual(rows["load"]["declared_surface"], "pure_tagged")
        self.assertTrue(rows["load"]["needs_unmocked_run"])
        self.assertEqual(rows["load"]["io_signals"][0]["kind"], "io-call")
        self.assertFalse(rows["double"]["needs_unmocked_run"])
        self.assertEqual(rows["double"]["io_signals"], [])
        self.assertEqual((code, payload["status"], payload["complete"]), (0, "clean", True))

    def test_io_import_call_in_untagged_python_function(self) -> None:
        source = "import requests\n\n\ndef get(url):\n    return requests.get(url)\n"
        _, payload = self.run_receipt({"src/a.py": source, "topdown.toml": NO_TAGS})
        row = self.by_name(payload)["get"]
        self.assertEqual(row["declared_surface"], "untagged")
        self.assertTrue(row["needs_unmocked_run"])

    def test_class_members_included_with_owner(self) -> None:
        _, payload = self.run_receipt({"src/a.ts": MEMBERS})
        rows = self.by_name(payload)
        self.assertEqual(rows["Loader.load"]["owner"], "Loader")
        self.assertTrue(rows["Loader.load"]["needs_unmocked_run"])
        self.assertEqual(rows["Loader.load"]["declared_surface"], "io_tagged")
        self.assertFalse(rows["Loader.clean"]["needs_unmocked_run"])

    def test_l0_tag_alone_needs_unmocked_run(self) -> None:
        source = "// [L0] Entry\nexport function entry(): number {\n  return 1;\n}\n"
        _, payload = self.run_receipt({"src/a.ts": source})
        self.assertTrue(self.by_name(payload)["entry"]["needs_unmocked_run"])

    def test_l0_tagged_class_member_without_io_needs_unmocked_run(self) -> None:
        source = (
            "export class Store {\n  // [L0] Reset\n  reset(): number {\n    return 0;\n  }\n}\n"
        )
        _, payload = self.run_receipt({"src/store.ts": source})
        row = self.by_name(payload)["Store.reset"]
        self.assertEqual(row["io_signals"], [])
        self.assertEqual(row["declared_surface"], "io_tagged")
        self.assertTrue(row["needs_unmocked_run"])

    def test_partial_coverage_is_incomplete_and_exit_code_unchanged(self) -> None:
        files = {"src/a.ts": FALSE_L1, "src/bad.py": "def broken(:\n    pass\n"}
        code, payload = self.run_receipt(files)
        self.assertEqual(code, 2)
        self.assertFalse(payload["complete"])
        self.assertTrue(payload["parse_errors"])
        self.assertEqual(payload["status"], "warn")

    def test_typescript_grammar_gap_is_incomplete_through_the_cli(self) -> None:
        # The TypeScript grammar rejects `typeof import(...)` used as a type argument.
        gap = 'export function run(): void {\n  f<typeof import("./x")>();\n}\n'
        code, payload = self.run_receipt({"src/gap.ts": gap})
        self.assertEqual(code, 2)
        self.assertFalse(payload["complete"])
        self.assertEqual(payload["partial_scopes"], ["syntax-error"])
        self.assertEqual(payload["status"], "warn")

    def test_blocking_finding_exits_one_with_block_status(self) -> None:
        source = "def leaf() -> int:\n    return 1\n\n\ndef caller() -> int:\n    return leaf()\n"
        code, payload = self.run_receipt({"src/a.py": source, "topdown.toml": NO_TAGS})
        self.assertEqual(code, 1)
        self.assertEqual(payload["status"], "block")
        self.assertGreaterEqual(payload["violations_summary"]["block"], 1)

    def test_baseline_counts_present_only_with_baseline(self) -> None:
        _, payload = self.run_receipt({"src/a.ts": FALSE_L1})
        self.assertNotIn("baseline", payload)


if __name__ == "__main__":
    unittest.main()
