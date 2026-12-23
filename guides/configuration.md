# Topdown Configuration Guide

Use this when you need to change a setting, map your folders, pick a rule level or understand the layers.

## Layers

Precedence: **`core/base.md` → `languages/<lang>.md` → `zones/<zone>.md` → `topdown-ignore`**

| Layer | Path | Purpose |
|---|---|---|
| **Core** | [`core/base.md`](../core/base.md) | **Pre-Code Gate** (Question & Complete + Load-Calibrated Complexity) + 16 language-agnostic rules (`CANON-01..08`, `LLM-01..08`): consistent call order (`CANON-01`), I/O shell / pure core, function bands (60 target, 80 cap; tests 80/150), type and file bands, nesting (warn at 3, block at 4), cognitive complexity (warn above 15), explicit types, no duplicate leaf primitives, no test-runner branching, human-gated overrides. |
| **Languages** | [`languages/`](../languages/) | Idiom mappings + runnable linter configs. |
| **Zones** | [`zones/`](../zones/) | Optional directory-scoped overrides: **relaxing** rules where framework/systems mechanics require it ([`frontend-ui.md`](../zones/frontend-ui.md), [`svelte-state.md`](../zones/svelte-state.md), [`systems-hotpath.md`](../zones/systems-hotpath.md)), **tightening** them for high-stakes code ([`security-critical.md`](../zones/security-critical.md)), or throwaway spikes ([`prototype.md`](../zones/prototype.md)). |
| **Checker** | `topdown/` | One tree-sitter package: `topdown/core/` (pure rules, IR, graph, reports) and `topdown/shell/` (CLI, hooks, harness setup); `.github/workflows/topdown-escape-hatch.yml` gates `topdown-ignore` in PRs. |
| **Guides** | [`refactor-preflight.md`](refactor-preflight.md), [`full-refactor.md`](full-refactor.md), [`cli.md`](cli.md), [`hooks.md`](hooks.md), [`antigravity-hooks.md`](antigravity-hooks.md), [`json-contract.md`](json-contract.md), [`where-code-lives.md`](where-code-lives.md), [`limits.md`](limits.md) | Preflight boundary/lifecycle checklist, the 4-phase leaf-first full-repo refactor workflow (`Phase 0`–`Phase 3`), the CLI, hook, Antigravity payload, JSON and limits references, and folder-layout advice. |
| **Skills** | [`skills/`](../skills/) | Daily workflow ([`skills/topdown/`](../skills/topdown/SKILL.md)), PR/legacy audit ([`skills/topdown-review/`](../skills/topdown-review/SKILL.md)), full-repo refactor ([`skills/topdown-refactor/`](../skills/topdown-refactor/SKILL.md)), and a human-only audit ([`skills/topdown-audit/`](../skills/topdown-audit/SKILL.md)) skills (`/topdown-audit` is human-only: Claude Code, OpenCode 2 and, as a manual rule, Antigravity); `topdown setup` bundles `./references/` packs into `topdown`;  `topdown-review` and `topdown-refactor` load packs on demand via `topdown rules`. |

Adopt the packs as-is, fork them, or override directories via `zones/` and `topdown-ignore`.

## Rule levels and bands

Every rule has a level: `block` (exit `1`), `warn` (printed, never affects the exit code) or `off`. `topdown rules --table` prints each rule's default; set one with `topdown config set RULE <level>` or per path with `[[overrides]]`. Size and shape defaults:

| Band | Target (warn) | Max (block) |
|---|---|---|
| Function (`CANON-01/fn-lines`) | 60 code lines | 80 |
| Test function | 80 | 150 |
| Type (`CANON-01/type-lines`) | 300 | 500 (Rust/Zig 400 / 700) |
| File (`CANON-01/file-lines`) | 400 | 800, **warn only** |
| Nesting (`CANON-05/nesting-max`) | warn at 3 | block at 4 or more |
| Cognitive complexity (`CANON-05/complexity`) | | warn above 15 |

- A test file's size is counted per test: each `describe`, `it`/`test` and hook callback is its own unit, named `[test] ` plus its title path (`[test] suite / test name`).
- A title that is not a plain string shows `#N`, which can shift.
- Recognised modifiers (TypeScript, JavaScript, Svelte only): `.each`, `.skip`, `.only`, `.todo`, `.concurrent`, `.runIf`, `.skipIf`, `.for`, `.if`, `.todoIf`.
- Newer rules (levels and scope: `topdown rules --table`): `CANON-05/recursion` and `CANON-05/complex-comprehension` (warn; prefer a loop with an explicit stack or a helper), `CANON-07/edit-narration`, `LLM-06/dead-param`, `LLM-01/trampoline`, `LLM-01/single-use-tiny` (3 code lines or fewer, one caller), `CANON-02/io-call`, `LLM-02/quiet-fallback`, `LLM-02/discarded-error`, and `LLM-08/duplicate-function` (cross-file; `check` and `stop` only).
- Names: single-character names only as math coordinates (`x`, `y`, `z`, `w`, `u`, `v`; also `i`, `j`, `k` in a loop header with `allow_loop_index_names = true`); vague names (`data`, `item`, `result`) only in scopes past 15 lines; ternary chains of at most 2 conditions.

## One config file, many folders

- Each file is checked with its nearest `topdown.toml`.
- A package config inherits a repo-root `[workspace]` config (`inherit = true`) and layers `[[overrides]]` (path globs with `[rules]` and thresholds).
- `topdown config show <path>` shows the disk config for one file. It names the origin (remote base, last commit (HEAD), defaults, or a git-ignored or uncommitted `topdown.toml`) wherever the approved config is stricter.
- The hooks use the stricter of the two, so a loosening on disk does not reach them until it is committed and merged into the remote base branch (or committed in a local-only repo).

## Proposals from `init` and `setup`

- `topdown init` and `topdown setup` ask about `pure_dirs`, `shell_dirs`, `exhaustive_dirs`, order and loop names.
- With an existing config, `setup` asks only unset keys; `init` asks nothing unless `--force`; Enter writes nothing; `--yes` asks nothing.
- They print the other settings, value and source. They warn (exit code unchanged) about unknown keys, missing pure/shell folders, an unreadable config and approval state; `doctor` checks the same.
- `init` proposes `[boundaries]`, excludes and rule levels. `--yes` accepts them. `--dry-run` previews; `setup` does not list unapplied proposals, so run `topdown init --dry-run`.
- `--loop-names` / `--no-loop-names` set `allow_loop_index_names`, `--baseline` writes `.topdown-baseline.json` (`--tier-tags` / `--no-tier-tags` are deprecated no-ops).
- `config set` and the settings menu (`topdown config` on a terminal) change only the one setting you name. They refuse, and leave the file as it was, when the edit would touch anything else, when the file mixes LF and CRLF line endings or is read-only, or when its folder is read-only. A file with CRLF line endings keeps them. Refused `setup` and `init` flags exit 2.
- A read-only `topdown.toml` is never replaced, even in a writable folder: `setup`, `init` and `config set` refuse and leave it as it was, so make it writable or edit it by hand.
- A writable `topdown.toml` in a read-only folder is refused too, because the safe write first needs a temporary file beside it.

## Boundaries

Topdown **never assumes directory names**. Cross-file `CANON-02` checks run *only* when you declare `pure_dirs` in `topdown.toml`. Once `[boundaries]` maps `pure_dirs` or `shell_dirs`, `exhaustive_dirs` defaults to `true`, so `CANON-02/unmapped-dir` flags unmapped subdirectories (opt out with `exhaustive_dirs = false`).

```toml
exclude_dirs = [".svelte-kit", "migrations"]   # optional: skip generated code

[thresholds]
allow_loop_index_names = false  # optional: true allows i, j and k declared in a loop header

[boundaries]
pure_dirs = ["src/domain"]        # required to enable cross-file CANON-02 checks; a folder or an exact file path
shell_dirs = ["src/adapters"]     # optional: pure_dirs cannot import from shell_dirs
extra_io_imports = ["stripe"]     # optional: project-specific I/O packages
# exhaustive_dirs = false         # default true when dirs are mapped: set false to skip CANON-02/unmapped-dir

# Opt-in import direction (CANON-02/layer-import, warn): nothing is inferred, so it runs only on what you write.
layers = ["app", "features", "shared"]   # a folder may import folders listed AFTER it, never before

[[boundaries.forbid]]             # or an explicit edge: files under `from` must not import files under `to`
from = "shared/**"
to = "features/**"
allow = ["features/public"]       # optional: imported paths that stay legal
```

- For TypeScript, JavaScript, Svelte and Python, a `pure_dirs` or `shell_dirs` entry matches only the folder or exact file path you wrote. There is no matching on the tail of the path.
- `layers` and `[[boundaries.forbid]]` take globs (or bare folder names) relative to the config root.
- The finding sits on the import line and names both folders and the rule.
- Covered: Python, TS/TSX/JS, Svelte `<script>`, Rust `use crate::` paths, Go package imports, and Swift only when a folder is named after its module.
- Where it runs, and what it skips, is in [`limits.md`](limits.md).

## Outer-layer tags (optional `[entry]`)

An `[entry]` comment above a function marks an entry point: a function with no callers in its file, or one called only by other `[entry]`s in that file (`[L0]` is accepted as a legacy alias). Nothing inside it calls back out to it. It is an outer-layer boundary claim, not a proof of purity.

- **Per file.** Depth is counted inside one file (for class methods, inside one type). A call into another file is not an edge.
- **Warnings.** An untagged function that calls an `[entry]` in the same file gets `CANON-01/l0-caller` (warn; also methods of one type, except in Go and for one-line accessors). A look-alike tag such as `[T0]`, `[L4]`, `[l0]`, `[Entry]`, or a retired numbered tier tag gets `CANON-01/tag-lookalike` (warn). An `[entry]` never exempts the call-depth limit.
- **Not edges.** Module-level registrations, such as Svelte `$effect`, `onMount`, listener registration and markup event handlers, are not call-depth edges.
- **Upgrading.** `require_tier_tags` and numbered tier tags are retired: missing tags are never reported, and numbered tier tags warn as lookalikes. Configs that still set `require_tier_tags` load cleanly, print a one-line notice, and can drop the line with `topdown config reset require_tier_tags`. Old `CANON-01/tier-tag` waivers for missing tags or retired numbered tier tags become stale and block until removed.
