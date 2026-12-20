"""Language-agnostic black-box CLI/JSON conformance suite for Topdown.

Every case in ``cases/*.json`` is a self-contained description of a tiny project (``files``) and a
sequence of ``steps``. A step runs ``python -m topdown <argv>`` in a fresh temporary project
directory (or a ``git`` command / a ``write_files`` mutation) and asserts only on externally
observable behaviour: exit code, stdout/stderr text, JSON documents and files on disk.

Nothing here imports Topdown internals, so the same cases can gate a future native (Rust) core:
point ``TOPDOWN_CONFORMANCE_CMD`` at any executable that honours the same CLI contract, e.g.
``TOPDOWN_CONFORMANCE_CMD="topdown-core"`` (whitespace separated argv prefix).

Case schema (all keys optional unless stated):
  id, description, files{relpath: str | {"generate": {header, line, count, footer}}}, steps[]
Step keys:
  argv[]                       CLI arguments after the program name
  stdin                        text piped to the process (e.g. a hook payload; "{root}" expands to
                               the project directory)
  env{}                        extra environment variables for this step (e.g. TOPDOWN_LOCK_CONFIGS)
  stderr_not_contains[]        substrings stderr must not contain
  git[] / write_files{}        non-CLI steps (run git in the project / write or overwrite files)
  exit_code, exit_code_in[]    exact / allowed process exit codes
  stdout_contains[], stdout_not_contains[], stderr_contains[]
  stdout_regex[], output_regex[]   regexes searched in stdout / stdout+stderr
  json                         subset-matched against parsed stdout (dict keys, list elements as an
                               ordered subsequence, "~re:<pattern>" string = regex search)
  violations[]                 each {path, line?, rule, category?, message_contains?} present;
                               paths match EXACTLY after POSIX normalization (no suffix leniency;
                               add "path_suffix": true to a single entry to opt in)
  rules_exact[]                exact set of "RULE" / "RULE/category" labels reported
  paths_exact[], violation_count, violations_sorted, violation_keys[], repeat_identical
  file_json{path: subset}, file_contains{path: [str]}, file_regex{path: [re]},
  file_not_regex{path: [re]}
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
CASES_DIR = Path(__file__).resolve().parent / "cases"
STEP_TIMEOUT_SECONDS = 120
GIT_IDENTITY = (
    "-c",
    "user.name=conformance",
    "-c",
    "user.email=conformance@example.com",
    "-c",
    "commit.gpgsign=false",
)

CANONICAL_RULE_LABELS: frozenset[str] = frozenset(
    {
        "CANON-01", "CANON-02", "CANON-03", "CANON-05", "CANON-07", "CANON-08",
        "LLM-01", "LLM-02", "LLM-03", "LLM-05", "LLM-06", "LLM-07", "LLM-08", "LLM-09",
        "LLM-01/trampoline", "LLM-01/single-use-tiny",
        "CANON-01/order", "CANON-01/tier-tag", "CANON-01/call-depth", "CANON-01/l0-caller",
        "CANON-01/tag-lookalike",
        "CANON-01/fn-lines", "CANON-01/fn-target", "CANON-01/file-lines",
        "CANON-01/file-target", "CANON-01/type-lines", "CANON-01/type-target",
        "CANON-02/io-import", "CANON-02/shell-import", "CANON-02/unmapped-dir",
        "CANON-03/arity", "CANON-03/state-candidate", "CANON-03/tuple-width",
        "CANON-03/generic-depth", "CANON-03/type-laundering", "CANON-03/escape-bag",
        "CANON-05/complexity", "CANON-05/nesting-depth", "CANON-05/nesting-max",
        "CANON-05/nested-fn", "CANON-05/nested-ternary", "CANON-05/complex-comprehension",
        "CANON-07/edit-narration",
        "CANON-02/io-call",
        "CANON-02/layer-import",
        "LLM-08/duplicate-function",
        "CANON-05/recursion", "CANON-05/guard-clause",
        "CANON-08/missing-reason", "CANON-08/stale-waiver",
        "LLM-02/empty-catch", "LLM-02/panic-unwrap", "LLM-02/default-fallback",
        "LLM-02/discarded-error", "LLM-02/quiet-fallback",
        "LLM-03/vague-name", "LLM-03/single-char",
        "LLM-05/gaming-name", "LLM-05/line-packing",
        "LLM-06/unlinked-todo", "LLM-06/dead-private", "LLM-06/dead-param",
        "LLM-07/test-branching", "LLM-08/duplicate-leaf",
        "LLM-09/vague-name", "LLM-09/restating-comment", "LLM-09/dead-branch",
    }
)  # fmt: skip
# Labels no fixture can reach with a plain default-config scan (documented, not silently skipped).
UNREACHED_LABELS_ALLOWED: frozenset[str] = frozenset()
LANGUAGE_EXTENSIONS: dict[str, str] = {
    "python": ".py", "typescript": ".ts", "javascript": ".js",
    "svelte": ".svelte", "rust": ".rs", "go": ".go", "swift": ".swift", "c": ".c",
    "zig": ".zig",
}  # fmt: skip
REQUIRED_FLAGS: tuple[str, ...] = (
    "--outline", "--xray", "--receipt", "--baseline", "--write-baseline",
    "--refactor-plan", "--changed", "--json", "--config",
)  # fmt: skip
REQUIRED_SUBCOMMANDS: tuple[str, ...] = ("config", "init", "doctor", "hook")


# ---------------------------------------------------------------- command + project plumbing
def command_prefix() -> list[str]:
    override = os.environ.get("TOPDOWN_CONFORMANCE_CMD", "").strip()
    return shlex.split(override) if override else [sys.executable, "-m", "topdown"]


def materialize(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict) and isinstance(content.get("generate"), dict):
        spec = content["generate"]
        body = "".join(str(spec["line"]).format(i=index) for index in range(int(spec["count"])))
        return f"{spec.get('header', '')}{body}{spec.get('footer', '')}"
    raise ValueError(f"unsupported file content spec: {content!r}")


def write_files(project: Path, files: dict[str, object]) -> None:
    for rel_path, content in files.items():
        target = project / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(materialize(content))


def subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("TOPDOWN_LOCK_CONFIGS", None)
    env.setdefault("GIT_CEILING_DIRECTORIES", tempfile.gettempdir())  # no enclosing repo
    env.update(extra or {})
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT_DIR}{os.pathsep}{existing}" if existing else str(ROOT_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env["NO_COLOR"] = "1"
    for forcing in (
        "GITHUB_ACTIONS",
        "FORCE_COLOR",
        "PY_COLORS",
    ):  # typer forces rich color under CI
        env.pop(forcing, None)
    env["COLUMNS"] = "200"
    env.pop("TERM", None)
    return env


class RunResult:
    def __init__(self, returncode: int | None, stdout: str, stderr: str, note: str = "") -> None:
        self.returncode, self.stdout, self.stderr, self.note = returncode, stdout, stderr, note

    def transcript(self) -> str:
        return (
            f"exit={self.returncode} {self.note}\n--- stdout ---\n{self.stdout[-1500:]}"
            f"\n--- stderr ---\n{self.stderr[-1500:]}"
        )


def run_process(argv: list[str], project: Path, step: dict[str, object] | None = None) -> RunResult:
    step = step or {}
    stdin_text = str(step["stdin"]).replace("{root}", project.as_posix()) if "stdin" in step else ""
    try:
        proc = subprocess.run(
            argv, cwd=project, env=subprocess_env(step.get("env")), capture_output=True,
            input=stdin_text.encode("utf-8"), timeout=STEP_TIMEOUT_SECONDS, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return RunResult(None, "", "", f"TIMEOUT after {STEP_TIMEOUT_SECONDS}s")
    except OSError as exc:
        return RunResult(None, "", "", f"could not launch {argv[0]}: {exc}")
    decode = lambda raw: raw.decode("utf-8", errors="replace").replace("\r\n", "\n")  # noqa: E731
    return RunResult(proc.returncode, decode(proc.stdout), decode(proc.stderr))


# ---------------------------------------------------------------- matching helpers
def norm_path(raw: object) -> str:
    text = str(raw).replace("\\", "/")
    return text[2:] if text.startswith("./") else text


def path_matches(actual: object, expected: str, *, suffix: bool = False) -> bool:
    """Exact match after POSIX normalization; `suffix=True` (opt-in) allows an `endswith` tail."""
    actual_norm, expected_norm = norm_path(actual), norm_path(expected)
    return actual_norm == expected_norm or (suffix and actual_norm.endswith("/" + expected_norm))


def json_subset(expected: object, actual: object, where: str = "$") -> list[str]:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{where}: expected object, got {type(actual).__name__}"]
        problems: list[str] = []
        for key, value in expected.items():
            if key not in actual:
                problems.append(f"{where}.{key}: missing key (have {sorted(actual)[:12]})")
            else:
                problems.extend(json_subset(value, actual[key], f"{where}.{key}"))
        return problems
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return [f"{where}: expected array, got {type(actual).__name__}"]
        return list_subsequence(expected, actual, where)
    if isinstance(expected, str) and expected.startswith("~re:"):
        pattern = expected[4:]
        ok = isinstance(actual, str) and re.search(pattern, actual.replace("\\", "/")) is not None
        return [] if ok else [f"{where}: {actual!r} does not match /{pattern}/"]
    return (
        []
        if expected == actual and type(expected) is type(actual)
        else [f"{where}: expected {expected!r}, got {actual!r}"]
    )


def list_subsequence(expected: list[object], actual: list[object], where: str) -> list[str]:
    cursor = 0
    for index, wanted in enumerate(expected):
        while cursor < len(actual) and json_subset(wanted, actual[cursor], where):
            cursor += 1
        if cursor >= len(actual):
            nearest = (
                json_subset(wanted, actual[min(index, len(actual) - 1)], f"{where}[{index}]")
                if actual
                else ["actual array is empty"]
            )
            return [
                f"{where}: no element matching expected[{index}]={wanted!r} "
                f"(as ordered subsequence); nearest diff: {nearest[:3]}"
            ]
        cursor += 1
    return []


def parse_stdout_json(result: RunResult) -> tuple[object | None, str | None]:
    try:
        return json.loads(result.stdout), None
    except json.JSONDecodeError as exc:
        return (
            None,
            f"stdout is not valid JSON ({exc.msg} at char {exc.pos}); "
            f"head: {result.stdout[:200]!r}",
        )


def extract_violations(doc: object) -> list[dict[str, object]] | None:
    rows = doc.get("violations") if isinstance(doc, dict) else None
    if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
        return rows
    return None


def label_of(row: dict[str, object]) -> str:
    category = row.get("category")
    return f"{row.get('rule')}/{category}" if category else str(row.get("rule"))


# ---------------------------------------------------------------- violation assertions
def violation_matches(row: dict[str, object], want: dict[str, object]) -> bool:
    if not path_matches(
        row.get("path", ""), str(want["path"]), suffix=bool(want.get("path_suffix"))
    ):
        return False
    if want.get("line") is not None and row.get("line") != want["line"]:
        return False
    if row.get("rule") != want["rule"]:
        return False
    if "category" in want and (row.get("category") or None) != want["category"]:
        return False
    needle = want.get("message_contains")
    return needle is None or str(needle) in str(row.get("message", ""))


def check_violations(step: dict[str, object], doc: object) -> list[str]:
    rows = extract_violations(doc)
    if rows is None:
        return [
            "stdout JSON has no 'violations' array (top-level: "
            f"{sorted(doc) if isinstance(doc, dict) else type(doc).__name__})"
        ]
    problems: list[str] = []
    for want in step.get("violations", []):
        if not any(violation_matches(row, want) for row in rows):
            seen = [(norm_path(r.get("path")), r.get("line"), label_of(r)) for r in rows]
            problems.append(f"missing violation {want}; actual violations: {seen}")
    if "rules_exact" in step:
        actual_labels = sorted({label_of(row) for row in rows})
        if actual_labels != sorted(step["rules_exact"]):
            problems.append(
                f"rule set mismatch: expected {sorted(step['rules_exact'])}, got {actual_labels}"
            )
    problems.extend(check_violation_shape(step, rows))
    return problems


def check_violation_shape(step: dict[str, object], rows: list[dict[str, object]]) -> list[str]:
    problems: list[str] = []
    if "violation_count" in step and len(rows) != step["violation_count"]:
        problems.append(f"expected {step['violation_count']} violations, got {len(rows)}")
    if "paths_exact" in step:
        actual = {norm_path(row.get("path")) for row in rows}
        stray = [
            p for p in actual if not any(path_matches(p, want) for want in step["paths_exact"])
        ]
        absent = [w for w in step["paths_exact"] if not any(path_matches(p, w) for p in actual)]
        if stray or absent:
            problems.append(
                f"violating paths differ: unexpected={sorted(stray)} missing={sorted(absent)}"
            )
    if step.get("violations_sorted"):
        keys = [(norm_path(row.get("path")), int(row.get("line") or 0)) for row in rows]
        if keys != sorted(keys):
            problems.append(f"violations not sorted by (path, line): {keys}")
    for key in step.get("violation_keys", []):
        missing = [row for row in rows if key not in row]
        if not rows or missing:
            problems.append(f"violation objects lack key '{key}' (rows={len(rows)})")
    return problems


# ---------------------------------------------------------------- per-step assertions
def check_text(step: dict[str, object], result: RunResult) -> list[str]:
    problems = check_substrings(step, result)
    combined = result.stdout + "\n" + result.stderr
    for pattern in step.get("stdout_regex", []):
        if not re.search(pattern, result.stdout, re.MULTILINE):
            problems.append(f"stdout does not match /{pattern}/")
    for pattern in step.get("output_regex", []):
        if not re.search(pattern, combined, re.MULTILINE):
            problems.append(f"stdout+stderr does not match /{pattern}/")
    return problems


def check_substrings(step: dict[str, object], result: RunResult) -> list[str]:
    problems: list[str] = []
    for needle in step.get("stdout_contains", []):
        if needle not in result.stdout:
            problems.append(f"stdout lacks {needle!r}")
    for needle in step.get("stdout_not_contains", []):
        if needle in result.stdout:
            problems.append(f"stdout unexpectedly contains {needle!r}")
    for needle in step.get("stderr_contains", []):
        if needle.lower() not in result.stderr.lower():
            problems.append(f"stderr lacks {needle!r} (case-insensitive)")
    for needle in step.get("stderr_not_contains", []):
        if needle.lower() in result.stderr.lower():
            problems.append(f"stderr unexpectedly contains {needle!r}")
    return problems


def check_exit(step: dict[str, object], result: RunResult) -> list[str]:
    if result.returncode is None:
        return [f"process did not complete: {result.note}"]
    if "exit_code" in step and result.returncode != step["exit_code"]:
        return [f"exit code: expected {step['exit_code']}, got {result.returncode}"]
    allowed = step.get("exit_code_in")
    if allowed and result.returncode not in allowed:
        return [f"exit code: expected one of {allowed}, got {result.returncode}"]
    if "Traceback (most recent call last)" in result.stderr + result.stdout:
        return ["Python traceback leaked to the user (errors must be clean messages with exit 2)"]
    return []


def check_files(step: dict[str, object], project: Path) -> list[str]:
    problems: list[str] = []
    for spec_key, check in (
        ("file_json", check_file_json), ("file_contains", check_file_contains),
        ("file_regex", check_file_regex), ("file_not_regex", check_file_not_regex),
    ):  # fmt: skip
        for rel_path, expectation in step.get(spec_key, {}).items():
            target = project / rel_path
            if not target.is_file():
                problems.append(f"{spec_key}: file {rel_path} was not created")
                continue
            problems.extend(
                f"{rel_path}: {message}"
                for message in check(expectation, target.read_text(encoding="utf-8"))
            )
    return problems


def check_file_json(expected: object, text: str) -> list[str]:
    try:
        return json_subset(expected, json.loads(text))
    except json.JSONDecodeError as exc:
        return [f"not valid JSON: {exc.msg}"]


def check_file_contains(needles: list[str], text: str) -> list[str]:
    return [f"lacks {needle!r}" for needle in needles if needle not in text]


def check_file_regex(patterns: list[str], text: str) -> list[str]:
    return [f"does not match /{p}/" for p in patterns if not re.search(p, text)]


def check_file_not_regex(patterns: list[str], text: str) -> list[str]:
    return [f"unexpectedly matches /{p}/" for p in patterns if re.search(p, text)]


def check_cli_step(step: dict[str, object], project: Path, result: RunResult) -> list[str]:
    problems = check_exit(step, result) + check_text(step, result)
    needs_json = any(
        key in step
        for key in (
            "json",
            "violations",
            "rules_exact",
            "violation_count",
            "paths_exact",
            "violations_sorted",
            "violation_keys",
        )
    )
    if needs_json and result.returncode is not None:
        doc, error = parse_stdout_json(result)
        if error is not None:
            problems.append(error)
        else:
            problems.extend(json_subset(step["json"], doc) if "json" in step else [])
            problems.extend(
                check_violations(step, doc)
                if any(
                    k in step
                    for k in (
                        "violations",
                        "rules_exact",
                        "violation_count",
                        "paths_exact",
                        "violations_sorted",
                        "violation_keys",
                    )
                )
                else []
            )
    problems.extend(check_files(step, project))
    if step.get("repeat_identical") and result.returncode is not None:
        again = run_process([*command_prefix(), *step["argv"]], project, step)
        if (again.returncode, again.stdout) != (result.returncode, result.stdout):
            problems.append("output is not deterministic across two identical runs")
    return problems


# ---------------------------------------------------------------- case execution
def execute_step(step: dict[str, object], project: Path) -> tuple[list[str], str]:
    if "write_files" in step:
        write_files(project, step["write_files"])
        return [], "write_files"
    if "git" in step:
        result = run_process(["git", *GIT_IDENTITY, *step["git"]], project)
        failed = result.returncode != 0
        return (
            [f"git {' '.join(step['git'])} failed: {result.transcript()}"] if failed else []
        ), f"git {' '.join(step['git'])}"
    result = run_process([*command_prefix(), *step["argv"]], project, step)
    problems = check_cli_step(step, project, result)
    label = f"topdown {' '.join(step['argv'])}"
    return ([*problems, "  actual run -> " + result.transcript()] if problems else []), label


def run_case(case: dict[str, object]) -> None:
    with tempfile.TemporaryDirectory(prefix="topdown-conf-", ignore_cleanup_errors=True) as tmp:
        project = Path(tmp).resolve()
        write_files(project, case.get("files", {}))
        for index, step in enumerate(case["steps"], start=1):
            problems, label = execute_step(step, project)
            if problems:
                detail = "\n  - ".join(problems)
                raise AssertionError(
                    f"conformance case '{case['id']}' step {index} [{label}] failed\n"
                    f"  what: {case.get('description', '')}\n  - {detail}"
                )


# ---------------------------------------------------------------- discovery + dynamic tests
def load_all_cases() -> tuple[list[tuple[str, dict[str, object]]], list[str]]:
    loaded: list[tuple[str, dict[str, object]]] = []
    errors: list[str] = []
    for path in sorted(CASES_DIR.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            loaded.extend((path.stem, case) for case in document["cases"])
        except (OSError, ValueError, KeyError) as exc:
            errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
    return loaded, errors


ALL_CASES, LOAD_ERRORS = load_all_cases()


def make_case_test(case: dict[str, object]) -> Callable[[unittest.TestCase], None]:
    def test(self: unittest.TestCase) -> None:
        run_case(case)

    test.__doc__ = f"{case['id']}: {case.get('description', '')}"
    return test


class TestConformanceCases(unittest.TestCase):
    """One generated test per case (see cases/*.json); names are test_<suite>__<case_id>."""


for _suite, _case in ALL_CASES:
    _name = "test_" + _suite + "__" + re.sub(r"[^0-9a-zA-Z]+", "_", str(_case["id"]))
    setattr(TestConformanceCases, _name, make_case_test(_case))


# ---------------------------------------------------------------- meta tests (suite integrity)
# Every key that makes check_cli_step / check_text / check_exit / check_files assert something.
ASSERTION_KEYS = (
    "exit_code", "exit_code_in", "json", "violations", "rules_exact", "violation_count",
    "paths_exact", "violations_sorted", "violation_keys", "stdout_contains",
    "stdout_not_contains", "stderr_contains", "stderr_not_contains", "stdout_regex",
    "output_regex", "file_json", "file_contains", "file_regex", "file_not_regex",
    "repeat_identical",
)  # fmt: skip


def collect_labels() -> set[str]:
    labels: set[str] = set()
    for _, case in ALL_CASES:
        for step in case["steps"]:
            labels.update(step.get("rules_exact", []))
            labels.update(label_of(want) for want in step.get("violations", []))
    return labels


def collect_case_paths() -> set[str]:
    paths: set[str] = set()
    for _, case in ALL_CASES:
        paths.update(case.get("files", {}))
    return paths


class TestSuiteIntegrity(unittest.TestCase):
    def test_all_case_files_load(self) -> None:
        self.assertEqual(LOAD_ERRORS, [])
        self.assertGreater(len(ALL_CASES), 100)

    def test_every_cli_step_asserts_something(self) -> None:
        # Why: an argv-only step passes whatever topdown prints; it must check at least one thing.
        bare = [
            f"{case['id']} step {index}"
            for _, case in ALL_CASES
            for index, step in enumerate(case["steps"], start=1)
            if "argv" in step and not any(key in step for key in ASSERTION_KEYS)
        ]
        self.assertEqual(bare, [], msg="argv-only steps assert nothing; add an assertion")

    def test_case_ids_are_unique_and_well_formed(self) -> None:
        ids = [case["id"] for _, case in ALL_CASES]
        self.assertEqual(len(ids), len(set(ids)), msg="duplicate case ids")
        for _, case in ALL_CASES:
            self.assertTrue(case.get("description"), msg=case["id"])
            self.assertTrue(case.get("steps"), msg=case["id"])

    def test_canonical_labels_match_core_models(self) -> None:
        from topdown.core.models import VALID_RULE_CATEGORIES, VALID_RULE_IDS

        self.assertEqual(CANONICAL_RULE_LABELS, VALID_RULE_IDS | VALID_RULE_CATEGORIES)

    def test_every_rule_and_category_has_a_case(self) -> None:
        covered = collect_labels()
        uncovered = [
            label
            for label in CANONICAL_RULE_LABELS - UNREACHED_LABELS_ALLOWED
            if label not in covered and not any(seen.startswith(label + "/") for seen in covered)
        ]
        self.assertEqual(sorted(uncovered), [], msg="rules/categories lacking a conformance case")

    def test_every_language_and_svelte_script_kind_is_covered(self) -> None:
        paths = collect_case_paths()
        for language, extension in LANGUAGE_EXTENSIONS.items():
            self.assertTrue(any(p.endswith(extension) for p in paths), msg=f"no {language} fixture")
        svelte = [
            content
            for _, case in ALL_CASES
            for content in case.get("files", {}).values()
            if isinstance(content, str) and "<script" in content
        ]
        self.assertTrue(
            any("<script module" in text for text in svelte), msg="no <script module> fixture"
        )
        self.assertTrue(
            any("<script lang" in text and "module" not in text.split(">")[0] for text in svelte),
            msg="no instance <script> fixture",
        )

    def test_every_mode_flag_and_subcommand_is_exercised(self) -> None:
        argv_tokens = {
            token.split("=")[0]
            for _, case in ALL_CASES
            for step in case["steps"]
            for token in step.get("argv", [])
        }
        for flag in REQUIRED_FLAGS:
            self.assertIn(flag, argv_tokens, msg=f"no case exercises {flag}")
        for subcommand in (*REQUIRED_SUBCOMMANDS, "check"):
            self.assertIn(subcommand, argv_tokens, msg=f"no case exercises 'topdown {subcommand}'")

    def test_harness_json_subset_semantics(self) -> None:
        self.assertEqual(json_subset({"a": [1, 3]}, {"a": [1, 2, 3], "b": 0}), [])
        self.assertTrue(json_subset({"a": [3, 1]}, {"a": [1, 2, 3]}))
        self.assertEqual(json_subset("~re:b\\.py$", "x\\b.py"), [])
        self.assertTrue(json_subset({"flag": True}, {"flag": 1}))  # bool must not equal int
        self.assertTrue(json_subset({"missing": 1}, {}))


if __name__ == "__main__":
    unittest.main()
