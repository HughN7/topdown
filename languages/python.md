# Topdown Language Pack: Python 3.12+

## 1. Idiom Mapping

| Rule | Python 3.12+ Idiom |
|---|---|
| `CANON-01` | Format first with `ruff format`, then measure the function size: target 60 body lines, 80 is the cap. |
| `CANON-02` | Keep I/O (`pathlib`, `sqlite3`, `httpx`, `datetime.now`) in an optional `[entry]` function or thin `fetch_*`/`save_*` adapters; keep other functions pure. |
| `CANON-03` / `LLM-04` | Use `@dataclass(frozen=True)` or `TypedDict` at boundaries—never raw `dict[str, Any]`. Model mutually exclusive lifecycle states with `Enum` or `Literal["idle", "loading", "ready", "error"]` unions rather than parallel booleans (`CANON-03/state-candidate`, keeping orthogonal facts separate). Use `*` keyword-only arguments beyond 4 positional params on project-owned APIs (`CANON-03/arity`); keep fixed external callback signatures intact via category-scoped waiver. |
| `CANON-04` | Prefer `@dataclass(frozen=True)`, `tuple`, and `frozenset` over mutating caller lists/dicts. |
| `CANON-05` | Use guard clauses and exhaustive `match` statements; ban nested `def` / `async def`; cap ternary chains at 2 conditions (`a if x else (b if y else c)` is the limit; a third flags `CANON-05/nested-ternary`). |
| `LLM-02` | Ban bare `except:` and broad `except Exception: pass` / `return None` inside pure logic (`LLM-02/empty-catch`); prefer typed returns/result objects in pure logic, or log/report failure when isolating multi-resource cleanup so later releases still run. |
| `LLM-06` | Catch dead code with `vulture src/ --min-confidence 80`. |
| `LLM-08` | Inspect module layout with `--outline` before adding helpers; reuse existing 6+ line leaf functions rather than adding duplicates. |
| `CANON-08` | `# topdown-ignore(RULE-ID[/category], reason="...")` on the `def` line, preceding line, or target line (e.g., `# topdown-ignore(CANON-03/arity, reason="...")` for fixed external callbacks). |

## 2. Standard Linter Config (`pyproject.toml` — Ruff)

```toml
[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "C901", "PLR0912", "PLR0913", "PLR0915"]

[tool.ruff.lint.mccabe]
max-complexity = 10

[tool.ruff.lint.pylint]
max-args = 6
max-branches = 8
max-statements = 50
```

## 3. Structural Checker

Tree-sitter checker (`topdown`, Python 3.12+):

```bash
topdown check [--outline] [--json] src/
```

Checks `CANON-01` (topological order, call depth, optional `[entry]` tag warnings, 80-line cap, `--outline` pre-edit call-graph X-Ray), `CANON-03` (max 4 positional args, implicit state machines, generic nesting deeper than 3 levels (warns at 4) & 4+ tuples), `CANON-05` (nesting depth warns at 3 and blocks at 4, inner `def`, ternary chains over 2 conditions), `LLM-02` (error swallowing), `LLM-03` (vague/single-char names), `LLM-05` (anti-gaming names), `LLM-07` (test-runner branching), `LLM-08` (duplicate leaf primitives), and `CANON-08` (`topdown-ignore` reason). `topdown hook` automatically appends a capped `--outline` summary on `CANON-01` or `LLM-08` failures.

## 4. Known Limits

- **Pure core.** The checker sees I/O only through known imports and call names. An ordinary function that does I/O another way is for the human audit to judge.
- **Callback families.** Two sibling callbacks, or three same-signature helpers, can slip past the callback exemption; the human audit judges them.
