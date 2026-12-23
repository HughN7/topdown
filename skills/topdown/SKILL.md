---
name: topdown
description: Enforce Topdown's consistent call order, pure-core/I/O-shell separation, explicit boundary types, and load-calibrated Pre-Code Gate when planning, writing, or refactoring multi-function code in a Topdown repository.
---

# Topdown Architecture & Coding Workflow

Use progressive disclosure: load only the rule packs matching the files you are touching (`./references/` is bundled beside this skill, or print packs via `topdown rules <pack>`).

1. **Pre-Code Gate ([core/base.md](./references/core/base.md)):**
   - Question whether new code or abstractions can be skipped or deleted.
   - Reuse existing helpers and stdlib/existing deps first; when changing behavior, make the smallest complete change across all callers and entry points.
   - Keep code flat and load-calibrated — require concrete repo or prompt evidence of load/scale before adding caches, worker pools, or plugin layers.
2. **Load Applicable Packs:**
   - Core invariants: [`./references/core/base.md`](./references/core/base.md)
   - Language pack: `./references/languages/<lang>.md` (`python`, `typescript`, `rust`, `swift`)
   - Zone override (only if matching): `./references/zones/<zone>.md` (`frontend-ui`, `svelte-state`, `systems-hotpath`, `security-critical`, `prototype`)
   - Or inspect from CLI: `topdown rules --list` and `topdown rules <pack> ...`.
3. **Inspect Module Layout Before Adding Helpers:**
   - Run `topdown --outline <path>` to inspect existing functions and their outer-layer tags, and avoid `LLM-08` duplicate leaves or out-of-order helpers.
4. **Async, Stateful, or Teardown-Sensitive Changes:**
   - Run `topdown --xray <path>` to inspect `[io]` imports, `await_lines`, `error_sites`, and `unknown_edges`.
   - Walk through [`./references/guides/refactor-preflight.md`](./references/guides/refactor-preflight.md) (5-item boundary inventory, 5 adversarial triggers, pure-logic edits before I/O edits).
5. **Verify on the Matching Surface:**
   - Run `topdown --changed <path>` (legacy repos) or `topdown <path>` on touched scopes.
   - Run `topdown --receipt <path>` and match your proof to the **`Verification Surface`** row: pure unit tests for pure code; unmocked executable runs for `[entry]`, I/O or UI files (never claim compile-only checks or mocked `[entry]` tests prove `[entry]` or UI behavior).
6. **Taste rulings (checked, warn level):**
   - **No single-letter names** (x/y/z/w/u/v in math-shaped code excepted). `LLM-03/single-char`
   - **Early returns and guard clauses** over wrapping ifs and else-after-return. `CANON-05/guard-clause`
   - **Ternary chains of 2 conditions at most.** `CANON-05/nested-ternary`
   - **Avoid recursion**: a loop with an explicit stack; a depth or limit param documents the bound. `CANON-05/recursion`
   - **Avoid complex comprehensions** and iterator chains of 5+ adapters. `CANON-05/complex-comprehension`
   - **No tiny fragments** of 3 lines or fewer; name steps of 4+ lines. `LLM-01/single-use-tiny`
   - **No vague names** (data, info, result, item, ...) for anything living past 15 lines. `LLM-03/vague-name`
7. **Order direction (block rule):** read `order` in the project's `topdown.toml` (`callers-first` when absent; `callees-first` puts helpers on top). The managed AGENTS.md block states it.
