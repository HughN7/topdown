# Topdown Core Specification (Universal Invariants)
**Precedence:** `core/base.md` -> `languages/<lang>.md` -> `zones/<zone>.md` -> `topdown-ignore`.
Topdown verifies and advises; you make every edit. Labels: `[checked]` the tool enforces it, `[partial: scope]` only that scope, `[taught]` guidance only. Levels: `topdown config show`. Full list: `topdown rules --table`.

## How code here should look
- Load-Calibrated Flat Code: start boring and local; reuse existing helpers; make the smallest complete change. [taught]
- Pre-Code Gate: run `topdown check --outline` before adding helpers. [taught]
- Newspaper order (`order` in topdown.toml: `callers-first` by default; `callees-first` puts helpers on top). `CANON-01/order` [checked]
- Tier tags `# [L0]..[L3]` are depth claims, not a proof of purity. Depth counts per file; cross-file calls are not edges. An `[L0]` whose direct callers are all `[L0]` (or none) is valid at any height. `CANON-01/tier-tag` [checked]; `CANON-01/call-depth` [checked]
- Early returns and guard clauses; aim for nesting 2. `CANON-05/guard-clause` [checked]
- Pure core, I/O in the shell. `CANON-02/io-import` [checked]
- Explicit domain types, no parallel lifecycle booleans. `CANON-03/escape-bag` [checked]
- Never mutate arguments; units in names. `CANON-04` [taught]
- Comments say why, not what changed. `CANON-07/edit-narration` [partial: comments that narrate the edit]
- Prefer named steps of 4+ lines; avoid fragments of 3 lines or fewer. `LLM-01/single-use-tiny` [checked]

## What the checker blocks or warns on
- Function: target 60 code lines, 80 is the cap; tests 80/150. `CANON-01/fn-lines` [checked]
- Type: 300 target, 500 cap (Rust/Zig 400/700). `CANON-01/type-lines` [checked]; target `CANON-01/type-target` [partial: provisional numbers; Python/TS/Swift/Rust]
- File: 400 target, 800 cap, warn only. `CANON-01/file-lines` [checked]
- Nesting: warn at 3, block at 4. `CANON-05/nesting-max` [checked]
- Complexity (cognitive): aim for 10, warn above 15. `CANON-05/complexity` [checked]
- Ternary chains: at most 2 conditions. `CANON-05/nested-ternary` [checked]
- Recursion is discouraged: prefer an explicit-stack loop; a depth or limit param documents the bound. `CANON-05/recursion` [checked]
- Complex comprehensions and long iterator chains. `CANON-05/complex-comprehension` [checked]
- Single-letter names, except x/y/z/w/u/v in math-shaped code. `LLM-03/single-char` [checked]
- Vague names (`data`, `item`, `result`) past a 15-line scope. `LLM-03/vague-name` [checked]
- Swallowed errors: empty catch-all, discarded errors, quiet fallbacks. `LLM-02/empty-catch` [partial: catch handlers in Python, TS/JS and Swift; no Rust, Go, C or Zig detector]
- Pass-through trampolines. `LLM-01/trampoline` [checked]
- Dead code: `LLM-06/dead-private` [partial: unused private functions in one file; Rust files with `mod x;` skipped]; unlinked TODOs `LLM-06/unlinked-todo` [checked]
- Duplicates: `LLM-08/duplicate-leaf` [partial: same file, leaf functions and methods, exact shape]
- Test-runner branching in production. `LLM-07/test-branching` [checked]
- Overrides need `topdown-ignore(RULE, reason="...")`; with the escape-hatch workflow (`topdown doctor` reports it), a human signs off. `CANON-08/missing-reason` [checked]

## Delivery Gate
Prefer surgical edits, format, lint, run `topdown check <paths>`, fix every violation without unapproved `topdown-ignore`, and unit-test new pure logic. Diagnose with `topdown doctor`.
