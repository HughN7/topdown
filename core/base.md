# Topdown Core Specification (Universal Invariants)
**Precedence:** `core/base.md` -> `languages/<lang>.md` -> `zones/<zone>.md` -> `topdown-ignore`.
Topdown advises; you edit. Labels: `[checked]` enforced, `[partial: scope]` only that scope, `[taught]` guidance only. Levels: `topdown config show`. Full list: `topdown rules --table`. Rules apply where their construct exists; nesting counts control flow, never markup or brackets. † language-overridable.

## How code here should look
- Load-Calibrated Flat Code: start boring and local; reuse helpers; smallest complete change. [taught]
- Pre-Code Gate: `topdown check --outline` before adding helpers. [taught]
- Newspaper order (`order` in topdown.toml: `callers-first` default; `callees-first` puts helpers on top). `CANON-01/order` [checked]
- Optional `# [L0]`: outer layer; an entry point or called only by `[L0]`s in its file. Untagged is fine unless `require_tier_tags = true`. `CANON-01/l0-caller` [checked]; `CANON-01/tag-lookalike` [checked]; `CANON-01/tier-tag` [checked]; `CANON-01/call-depth` [checked] counts per file only (no cross-file edges); an `[L0]` with only `[L0]` callers is valid at any height.
- Early returns and guard clauses; aim for nesting 2. `CANON-05/guard-clause` [checked]
- Pure core, I/O in the shell. `CANON-02/io-import` [checked]
- Explicit domain types, no parallel lifecycle booleans. `CANON-03/escape-bag` [checked]†
- Never mutate arguments; units in names. `CANON-04` [taught]
- Comments say why, not what changed. `CANON-07/edit-narration` [partial: comments that narrate the edit]
- Prefer named steps of 4+ lines over fragments of 3 or fewer. `LLM-01/single-use-tiny` [checked]

## What the checker blocks or warns on
- Function: target 60 code lines, 80 is the cap; tests 80/150. `CANON-01/fn-lines` [checked]
- Type: 300 target, 500 cap (Rust/Zig 400/700). `CANON-01/type-lines` [checked]; target `CANON-01/type-target` [partial: provisional numbers; Python/TS/Swift/Rust]
- File: 400 target, 800 cap, warn only. `CANON-01/file-lines` [checked]
- Nesting: warn at 3, block at 4. `CANON-05/nesting-max` [checked]
- Complexity (cognitive): aim for 10, warn above 15. `CANON-05/complexity` [checked]
- Ternary chains: at most 2 conditions. `CANON-05/nested-ternary` [checked]
- Recursion is discouraged: prefer an explicit-stack loop; a depth param documents the bound. `CANON-05/recursion` [checked]†
- Complex comprehensions, long iterator chains. `CANON-05/complex-comprehension` [checked]
- Single-letter names, except x/y/z/w/u/v in math code. `LLM-03/single-char` [checked]†
- Vague names (`data`, `item`) past 15 lines of scope. `LLM-03/vague-name` [checked]
- Swallowed errors: empty catch-all, discarded errors, quiet fallbacks. `LLM-02/empty-catch` [partial: catch handlers in Python, TS/JS and Swift; no Rust, Go, C or Zig detector]
- Pass-through trampolines. `LLM-01/trampoline` [checked]
- Dead code: `LLM-06/dead-private` [partial: unused private functions in one file; Rust files with `mod x;` skipped]; unlinked TODOs `LLM-06/unlinked-todo` [checked]
- Duplicates: `LLM-08/duplicate-leaf` [partial: same file, leaf functions and methods, exact shape]
- Test-runner branching in production. `LLM-07/test-branching` [checked]
- Overrides need `topdown-ignore(RULE, reason="...")` and a human sign-off. `CANON-08/missing-reason` [checked]

## Delivery Gate
Edit surgically, format, lint, run `topdown check <paths>`, fix every violation without unapproved `topdown-ignore`, unit-test new pure logic.
