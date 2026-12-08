# Topdown

Topdown is a checker for code written with AI agents. It finds long functions, deep nesting and tangled structure, so each file reads top-down like a memo.

It only reports. It never edits your code, and it checks structure only, so you still need tests.

## Quickstart

Install it, then check a folder:

```bash
uv tool install git+https://github.com/HughN7/topdown
topdown check src/
```

Sample output (excerpt). Each line is one finding: `file:line`, a rule id, and a fix hint.

```text
python_before.py:10: [CANON-01/order] 'process_payouts' calls '_fmt' defined above it ...
python_before.py:10: [CANON-05/nesting-max] 'process_payouts' has nesting depth 5 (cap 3) ...
python_before.py:27: [LLM-02/empty-catch] Empty or silent error handler swallows errors ...
```

No install? Run it with `uvx --from git+https://github.com/HughN7/topdown topdown check src/`.

## Before and after

This is a structural example, not an equivalent migration. Both are simplified; the real files are [`python_before.py`](examples/fixtures/python_before.py) and [`python_after.py`](examples/fixtures/python_after.py).

Before: 9 violations.

```python
def process_payouts(data: list[dict[str, Any]], tier: str) -> dict[str, Any]:
    result = []
    for item in data:
        try:
            if item.get("active"):
                if amount > 0:
                    if not item.get("is_blocked"):
                        result.append({"id": item["id"]})
        except Exception:
            pass
    return {"payouts": result}
```

After: 0 violations.

```python
def process_payout_batch(requests: tuple[PayoutRequest, ...]) -> BatchSummary:
    settled = settle_eligible_payouts(requests)
    return BatchSummary(settled_payouts=settled)

def settle_eligible_payouts(requests: tuple[PayoutRequest, ...]) -> tuple[SettledPayout, ...]:
    eligible = [request for request in requests if request.is_active and request.is_cleared]
    return tuple(settle(request) for request in eligible)
```

Zero violations means the structure is clean. It does not prove the behavior is the same.

## Set it up for your agent

```bash
topdown init
topdown setup
```

- `init` scans your repo and proposes a `topdown.toml`.
- `setup` adds hooks (commands your agent runs after each edit or turn) and skills for Antigravity, Claude Code, Cursor, OpenCode or a generic `AGENTS.md`.
- Commit and push `topdown.toml` so hooks lock to your remote base branch (local-only repos compare against `HEAD`).
- `topdown doctor` checks that your install works.
- To turn one rule off, run `topdown config disable <RULE>`.

More in [hooks](guides/hooks.md) and [configuration](guides/configuration.md).

## What it checks

- **Order:** callers come before the helpers they use.
- **Size:** functions, types and files stay short.
- **Shape:** nesting and cognitive complexity (how hard code is to follow) stay low.
- **Layers:** pure code (code that only computes, with no file, network or other outside access) does not import I/O code, once you declare folders in `topdown.toml`.
- **Errors:** no silent catch blocks or quiet fallbacks.
- **Types:** no untyped dictionaries; names say what things are.

## Outer-layer tag (`[entry]`)

Add an optional `# [entry]` or `// [entry]` comment above entry points and outer I/O shell functions. Leave ordinary helpers untagged.

- An `[entry]` function may call other `[entry]` functions or untagged helpers in the same file.
- An untagged helper should not call back into an `[entry]` function (`CANON-01/l0-caller`).
- Legacy `[L0]` comments still work as an alias; numbered tier tags warn (`CANON-01/tag-lookalike`).

## What blocks, what warns

A rule is `block`, `warn` or `off`. Only `block` findings fail the run.

| Exit | Meaning |
|---|---|
| `0` | Clean, or warnings only |
| `1` | At least one block finding |
| `2` | Usage, config, parse or internal error, or nothing to scan |

## Languages

| Language | Pack | Linter |
|---|---|---|
| Python | [`python.md`](languages/python.md) | Ruff |
| TypeScript / JS | [`typescript.md`](languages/typescript.md) | Oxlint / ESLint |
| Svelte | [`typescript.md`](languages/typescript.md) | none; only `<script>` blocks are checked |
| Rust | [`rust.md`](languages/rust.md) | Clippy |
| Swift | [`swift.md`](languages/swift.md) | SwiftLint |
| Go | `core/base.md` | golangci-lint |
| C | `core/base.md` | none |
| **Zig** | `core/base.md` | none; needs the `topdown-arch[zig]` extra |

Another language? Use [`core/base.md`](core/base.md) as a template, or see [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Know the limits

- Topdown does not prove behavior. Zero findings is not zero bugs.
- Some files are skipped: `.git`, `node_modules`, `.venv` and harness folders. The end-of-turn hook (Stop) prints `N git-ignored source files were not checked` and never blocks.
- Some checks need the whole tree, so a single-file run can miss them.
- A file that fails to parse is reported as a partial check, never as clean.
- The config lock is a speed bump, not a wall. The real gate is the PR workflow.

Details: [limits](guides/limits.md).

## Find more

| I want to... | Read |
|---|---|
| Look up a command, flag or exit code | [CLI guide](guides/cli.md) |
| Change settings or map my folders | [Configuration guide](guides/configuration.md) |
| Check every agent edit | [Hooks guide](guides/hooks.md) |
| Know what is not checked | [Limits guide](guides/limits.md) |
| Review a PR or audit legacy code | [Review skill](skills/topdown-review/SKILL.md) |
| Refactor a whole repo | [Full refactor guide](guides/full-refactor.md) |
| Plan a risky change | [Refactor preflight](guides/refactor-preflight.md) |

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Licensed under [MIT](LICENSE).
