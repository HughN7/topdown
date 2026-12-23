# Topdown

**An opinionated structure and style enforcer for code written with AI agents.** It finds long functions, deep nesting and tangled call order, so each file stays easy to read.

- **Opinionated.** Strong defaults, and every rule can be tuned or turned off.
- **Verifier only.** It reports and never edits your code.
- **Structure only.** It does not prove behavior, so you still need tests.
- **One engine.** A tree-sitter parser reads every language below.

## Quickstart

Install it, then check a folder:

```bash
uv tool install git+https://github.com/HughN7/topdown
topdown check src/
```

No install? Run `uvx --from git+https://github.com/HughN7/topdown topdown check src/`.

Each finding is one line: `file:line`, a rule id, and a fix hint.

```text
python_before.py:10: [CANON-01/order] 'process_payouts' calls '_fmt' defined above it ...
python_before.py:10: [CANON-05/nesting-max] 'process_payouts' has nesting depth 5 (cap 3) ...
python_before.py:27: [LLM-02/empty-catch] Empty or silent error handler swallows errors ...
```

## Before and after

A simplified example, not an equivalent migration. Real files: [`python_before.py`](examples/fixtures/python_before.py) and [`python_after.py`](examples/fixtures/python_after.py).

Before: 7 violations.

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
topdown init     # scan the repo, propose a topdown.toml
topdown setup    # install hooks and skills for your agent
topdown doctor   # confirm the install works
```

- `init` proposes a `topdown.toml`; `--write-agents` adds a managed `AGENTS.md` block.
- `setup` adds hooks (commands your agent runs after each edit and turn) and skills for Antigravity, Claude Code, Cursor, OpenCode, or a generic `AGENTS.md`. `topdown uninstall` removes them.
- Commit and push `topdown.toml` so hooks lock to your remote base branch (local-only repos compare against `HEAD`).
- To turn one rule off, run `topdown config disable <RULE>`.

More in [hooks](guides/hooks.md), [Antigravity hooks](guides/antigravity-hooks.md) and [configuration](guides/configuration.md).

## Everyday commands

| I want to... | Run |
|---|---|
| Check files or folders | `topdown check src/` |
| Check only what my branch changed | `topdown check --changed src/` |
| See a module's shape before editing | `topdown --outline src/` |
| See where code crosses I/O boundaries | `topdown --xray src/` |
| Find import cycles and complexity hotspots | `topdown --refactor-plan src/` |
| Adopt on legacy code without a flood of findings | `topdown --write-baseline .topdown-baseline.json src/` |
| Get a Markdown receipt for a PR | `topdown --receipt src/` |
| Re-check everything since a commit and list risky moves | `topdown audit --since <commit>` |
| List every rule and its default level | `topdown rules --table` |
| Get machine-readable output | add `--json` ([contract](guides/json-contract.md)) |

`topdown triage` and `topdown report` help you tune noisy rules. Python callers can use `topdown.api.check`. All commands and flags: [CLI guide](guides/cli.md).

## What it checks

Rules have ids like `CANON-01/order` (structure) and `LLM-02/empty-catch` (habits common in AI-written code). `LLM-09` is opt-in and off by default.

- **Order:** each helper sits on the same side of its callers throughout a project. Pick the direction with `order` in `topdown.toml`: `callers-first` (the default) or `callees-first`.
- **Size:** functions, types and files stay short (functions 60 lines target, 80 cap; files 400 target, 800 cap).
- **Shape:** nesting and cognitive complexity (how hard code is to follow) stay low.
- **Layers:** pure code (code that only computes, with no file, network or other outside access) does not import I/O code, once you declare folders in `topdown.toml`.
- **Errors:** no silent catch blocks or quiet fallbacks.
- **Types:** no untyped dictionaries; names say what things are.
- **Duplicates:** near-identical small functions (`LLM-08`).

### Outer-layer tag (`[entry]`)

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

Rules come from [`core/base.md`](core/base.md), plus one language pack and optional [`zones/`](zones/) overrides. Another language? See [`CONTRIBUTING.md`](CONTRIBUTING.md).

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
| See the Antigravity hook payloads | [Antigravity hooks](guides/antigravity-hooks.md) |
| Parse `--json` output | [JSON contract](guides/json-contract.md) |
| Decide where new code goes | [Where code lives](guides/where-code-lives.md) |
| Know what is not checked | [Limits guide](guides/limits.md) |
| Review a PR or audit legacy code | [Review skill](skills/topdown-review/SKILL.md) |
| Refactor a whole repo | [Full refactor guide](guides/full-refactor.md) |
| Plan a risky change | [Refactor preflight](guides/refactor-preflight.md) |

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and the [changelog](CHANGELOG.md). Licensed under [MIT](LICENSE).
