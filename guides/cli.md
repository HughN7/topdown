# Topdown CLI Guide

Use this when you need a command, a flag, an exit code, or the review, refactor and audit workflows.

## Install

One tree-sitter checker covers every language. Install it from GitHub; there is no PyPI release.

```bash
uv tool install git+https://github.com/HughN7/topdown
```

- Run without installing: `uvx --from git+https://github.com/HughN7/topdown topdown src/`.
- Zig needs one optional extra. Every other grammar ships as a wheel.

```bash
uv tool install --reinstall "topdown-arch[zig] @ git+https://github.com/HughN7/topdown"
```

- Or copy only the rule packs you need into your repo (about 80 to 120 lines in total).
- `topdown init --write-agents` upserts a managed block into `AGENTS.md` (or `CLAUDE.md`).
- By hand, copy [`core/base.md`](../core/base.md), one language pack from [`languages/`](../languages/) and any [`zones/`](../zones/) profile.

## Agent-driven setup

Preview what `init` would do without writing anything.

```bash
topdown init --dry-run --json
```

Or point your coding agent at Topdown with this prompt:

> Read `https://github.com/HughN7/topdown` and run `topdown init --dry-run --json` on this repo, then run `topdown init --yes` without clobbering existing project settings.

## Commands

```text
topdown doctor [--json]                             # Check Python version, tree-sitter grammars, PATH, and topdown.toml; says when Topdown is an editable install
topdown config                                      # On a terminal: a settings menu (shows each setting's real value and source, the lines that would change, asks before writing)
topdown config show|enable|disable|set|reset [key] [value]  # Rules are default-ON; `set` takes a rule level or any setting key (`allow_loop_index_names true`)
topdown config show <path>                          # Config for one file (nearest topdown.toml, [workspace], [[overrides]]); hooks judge the stricter of approved and disk
topdown init [dir] [--yes] [--write-agents] [--dry-run] [--force] [--baseline] [--loop-names|--no-loop-names] [--json]  # Proposes a topdown.toml from a repo scan, managed AGENTS.md block
topdown setup [dir] [--scope local|global] [--agent antigravity|claude|cursor|generic|opencode|all] [--no-hooks] [--no-skills] [--dry-run] [--yes] [--json]
topdown uninstall [dir] [--scope local|global|all] [--agent ...] [--keep-agents-block] [--remove-config] [--dry-run] [--yes] [--json]
topdown rules [--list|--table [--json]|--digest] [<pack> ...] # List or print bundled packs; --table prints every rule with its default level; --digest prints the 11-line style digest
topdown hook [--always] [--event edit|stop]         # Built-in PostToolUse hook (edit) or end-of-turn check (stop); gated on topdown.toml unless --always
topdown triage [--sample 20] [--rule KEY]           # Sample findings into .topdown/triage.jsonl for a tp/fp/meh verdict
topdown report [--json]                             # Field report: block rate, hook timing, per-rule triage rates
topdown audit [path] --since <commit> [--json]      # re-checks everything changed since a commit with no caches and lists every risky move (waivers, config loosening, ref moves); human-run backstop. Exit 2 when it could not read something (an unreadable file, older config loosenings it skipped, a nested `topdown.toml` it could not judge) or an ignored file's edit log contradicts its old timestamp; a moved, loosened or new nested `topdown.toml` is listed as a move
topdown src/                                        # AST checks across every supported language + Svelte scripts (zero config)
topdown check --changed src/                        # Incremental adoption: only findings new since HEAD in changed files (or --changed=<ref>)
topdown check --strict src/                         # Promote warn findings to block (never the *-target rules)
topdown --outline src/                              # 1-second module outline (outer-layer tags, spans, callers/callees)
topdown --xray src/                                 # Cross-boundary X-Ray: imports [io], await lines, error sites, unknown edges
topdown --refactor-plan [--churn] [--json] src/     # Local-import DAG, Tarjan SCC cycles, leaf-first phases, cognitive-complexity hotspots (--churn ranks by git churn)
topdown --write-baseline .topdown-baseline.json src/ # Snapshot preexisting violations into a line-shift-resilient multiset baseline
topdown --write-baseline .topdown-baseline.json --accept-new src/  # Without --accept-new a rewrite refuses to grow the baseline
topdown --baseline .topdown-baseline.json src/      # Ratchet checks against a baseline (suppresses preexisting multiset counts)
topdown --receipt src/                              # Deterministic Markdown PR verification receipt with Verification Surface
topdown --config topdown.toml src/                  # Adds opt-in cross-file CANON-02 I/O boundary checks
```

Run `--outline` before adding helpers, to avoid `LLM-08` duplicate leaves.

## Exit codes

- `0`: clean, or warn-only.
- `1`: block-level violations.
- `2`: usage, config, parse or internal errors, an explicit unsupported file, or a scan with no supported file.
- Violations take precedence over `2`.
- `warn` findings never change the exit code.
- `--strict` promotes `warn` findings to blocks, except `*-target` rules.
- `--json` reports `{ backend, coverage, violations, parse_errors }`.
- Reported paths are POSIX paths relative to the directory holding the governing `topdown.toml`, else the current directory.
- The same holds in every mode and in baseline files; targets under different roots print a warning.

## Scan scope and adoption

- **Incremental adoption (`check --changed` / `--changed=<ref>`):** Scopes checks, `--outline`, `--xray`, `--refactor-plan` and `--receipt` to files changed in git (committed since `<ref>` plus uncommitted and untracked; bare `--changed` means `HEAD`). Only new findings show.
- **Baseline ratchet (`--write-baseline <path>`, `--baseline <path>`):** Records existing violations in a line-shift-resilient multiset JSON file (`path`, `rule`, `category`, `message`, `count`) and filters matching counts in scans, `--changed`, `--json`, `--receipt` and `--refactor-plan`, so legacy debt can be frozen and burned down.
- **CI ratchet:** run `topdown check --baseline .topdown-baseline.json src/` in CI so only new findings fail. Refreshing with `--write-baseline <path>` refuses to add entries unless you pass `--accept-new`, so the baseline cannot grow by accident.
- **Full-repo refactor planner (`--refactor-plan [--json]`):** Builds the local-import DAG (a map of which files import which), flags import cycles via Tarjan SCC (`Cycles:`), and orders files into a leaf-first `[Phase N]` queue.
  - The same plan lists cognitive-complexity hotspots over 15 (`cc_hotspots`), summarizes X-Ray and `Verification Surface` status, and emits `Phase 3 Dead-Code Verify` commands.
  - See [`full-refactor.md`](full-refactor.md) and [`skills/topdown-refactor/SKILL.md`](../skills/topdown-refactor/SKILL.md).
- **Verify and dead-code discovery (`topdown init`, `--refactor-plan`):** Reads `pyproject.toml`, `package.json`, `Cargo.toml`, `Package.swift`, `.swiftlint.yml`, `.periphery.yml`, `go.mod` and `.golangci.yml` to surface `suggested_verify_commands` (`init --json`) and `suggested_dead_code_commands` (`--refactor-plan --json`; `Phase 3 Dead-Code Verify:` in text; `vulture`, `knip`, `cargo clippy --all-targets`, `swiftlint` / `periphery`, `golangci-lint`).
- Verify commands follow `packageManager`, then the lockfile (npm, pnpm, yarn, bun).
- `init` can upsert a managed block in `AGENTS.md` / `CLAUDE.md` (`--write-agents` / `--yes`); harness wiring is `topdown setup`.

## Inspection and proof

- **Debt and traceability checks** (an unlinked TODO is a traceability gap, not a bug): `CANON-08/stale-waiver` (unused `topdown-ignore` waivers), `CANON-03/type-laundering` (TS/TSX chained casts via `unknown`/`any`), `LLM-06/unlinked-todo` (`TODO`/`FIXME` comments without `#123`, `PROJ-42`, or URL links), and `LLM-06/dead-private` (unused private top-level functions; Python module-level `_name` is a warn, since a sibling module may import it).
- **Cross-boundary X-Ray (`--xray`):** Emits per-file `[io]` imports, `is_async`, `await_lines`, `error_sites` and `unknown_edges` / `module_unknown_edges` (timers, dynamic imports, lifecycle hooks, spawned tasks), as text or `--json`.
- **Class members in `--outline` and `--xray`:** Python, TypeScript, TSX and JavaScript classes list methods as `Owner.method` rows after the top-level functions; Swift and Rust member rows are owner-qualified too. JSON adds `members` (`--outline --json`: each row has `owner`; `--xray --json`: beside `functions`). Closures are not members.
- **Matching-surface receipt (`--receipt`):** Its **`Verification Surface`** row separates pure changes (unit/property tests suffice) from I/O, UI, `shell_dir` or `[entry]`-tagged changes (an unmocked executable run is required; compile-only or mocked I/O is `INCONCLUSIVE`). See [`refactor-preflight.md`](refactor-preflight.md). `--receipt --json` emits one document (schema: `topdown/assets/receipt.schema.json`) with a per-function `needs_unmocked_run`. What `false` means is in [`limits.md`](limits.md).
- Text output groups findings by caller. Each helper `path:line` stays, and `--json` is unchanged.

## Python API and version

- **Library (`topdown.api.check`):** `check(paths, *, changed=None, baseline=None, config=None, cwd=None)` returns a `CheckResult` (`exit_code`, `passed`, `blocking_count`, `advisory_count`, `findings`; `to_dict()` matches the `--json` envelope). It prints nothing and never raises `SystemExit`.
- **Version:** `topdown --version --json` is fast: it imports no parser and reads no `topdown.toml`. Every JSON command carries `schema_version`; see [`json-contract.md`](json-contract.md).
- **Opt-in slop rules:** `LLM-09/vague-name`, `LLM-09/restating-comment` and `LLM-09/dead-branch` are `off` by default. Turn one on with `topdown config enable LLM-09/vague-name` (or any `LLM-09/...` key).
- **Call depth:** `CANON-01/call-depth` counts a call chain per file. It exempts a few trivial shapes (a pass-through wrapper, a tiny leaf) and reports each over-limit chain once. A baselined chain that grows deeper reports again.

## Check the examples

`python3 examples/verify_examples.py` runs `topdown` against the pairs in `examples/fixtures/` and checks that violations drop to zero. It checks structure only: zero violations does not prove the versions behave the same.

| Language | Before Violations | After Violations | Delta | Status |
|---|---:|---:|---:|---|
| Python | 7 | 0 | -7 | PASS |
| TypeScript | 4 | 0 | -4 | PASS |
| Rust | 3 | 0 | -3 | PASS |

## Legacy Codebase Audit, Full Refactor and PR Review

- **PR & Legacy Audit ([`skills/topdown-review/SKILL.md`](../skills/topdown-review/SKILL.md)):** Use with [`refactor-preflight.md`](refactor-preflight.md) for `--changed` scans, `--xray` inspection, Load-Calibrated Complexity, the Review-Loop Circuit Breaker, state-machine discovery and `--receipt` proof.
- **Full-Repo Refactor ([`skills/topdown-refactor/SKILL.md`](../skills/topdown-refactor/SKILL.md)):** Follow [`full-refactor.md`](full-refactor.md): snapshot violations (`--write-baseline`), generate the leaf-first queue (`--refactor-plan`), break `Cycles:`, climb `[Phase 0]` to `[entry]`, tighten `[boundaries]`, burn down `--baseline`, run `Phase 3 Dead-Code Verify` tools, and prove on the matching `--receipt` surface.
- **Human-Only Audit ([`skills/topdown-audit/SKILL.md`](../skills/topdown-audit/SKILL.md)):** A person runs `/topdown-audit` in Claude Code or OpenCode 2, or `@topdown-audit` in Antigravity, after an agent has worked a while. It runs `topdown audit --since <commit>`, lists each risky move, then reads the diff for judgment calls Python cannot make.
  - It is human-only, so it is installed only where the harness can keep it from the model.
  - Claude Code and OpenCode 2 get a hidden skill. Antigravity app and IDE get a manual rule (`.agents/rules/topdown-audit.md`).
  - The Antigravity CLI has no rule mentions, so run `topdown audit --since <commit>` there.

Read-only audit prompt:

```text
Audit this codebase with Topdown, read-only: edit no file. Use skills/topdown-review/SKILL.md, core/base.md and the matching languages/*.md and zones/*.md.
1. Run `topdown --changed=<base> --json .` (or `topdown <src> --json`) and `topdown --xray <target>`; list the findings, [io] imports, await_lines, error_sites and unknown_edges.
2. Check Load-Calibrated Complexity: flag caches, pools or abstractions with no evidence of load. List LLM-06 dead code; do not delete it.
3. Look for implicit state machines (parallel lifecycle booleans, phase-dependent nullables, state changed from several handlers). Describe each and its problem; propose an explicit type only after showing it.
4. Run `topdown --receipt <target>` and list which Verification Surface rows need an unmocked executable run.
For each item, cite file:line. Remediation needs the maintainer's authorization.
```

## Troubleshooting

- **`python -m topdown` dies at startup with "Could not import runpy module" or "module 'types' has no attribute ...":** a file at your project root is named like a standard-library module (such as `types.py`). Use the `topdown` command there instead; the installed hooks already do.
