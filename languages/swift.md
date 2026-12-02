# Topdown Language Pack: Swift (macOS, iOS)

## 1. Idiom Mapping

| Rule | Swift 5.9+ / 6 Idiom |
|---|---|
| `CANON-01` | Run `swift-format`; target 60 body lines, 80 is the cap. |
| `CANON-02` | Keep I/O (`URLSession`, `FileManager`, `UserDefaults`, `Date.now`, SwiftData) in `[L0]` functions or thin adapters; keep the rest pure (`Sendable` value types in -> out). |
| `CANON-03` / `LLM-04` | Ban `[String: Any]`, `Any`, and parallel lifecycle `Bool` properties (`isLoading` + `isError`); use `struct`s and `enum`s with associated values. Labeled parameters cover 4–6 args; skip one-off DTO structs. Exempt API-dictated types: a parameter passed straight to `SecItem*` or `userInfo:`, and an `NSEvent` monitor token. |
| `CANON-04` | Prefer `struct` value types and `let` properties; avoid `inout` and mutating `class` state outside `zones/systems-hotpath.md`. |
| `CANON-05` | Use `guard ... else { return }` early exits and exhaustive `switch`; ban nested `func` declarations; cap ternary chains at 2 conditions (a third flags `CANON-05/nested-ternary`). *(SwiftUI `View` closures in `Views/` follow `zones/frontend-ui.md`; `Domain/` stays strict.)* |
| `LLM-02` | Ban force-unwrapping (`!`), forced casts (`as!`), `try!`, and silent `try?` / `catch {}` swallowing in non-test code. |
| `LLM-06` | Catch unused declarations with `periphery scan`. |
| `LLM-08` | Inspect module layout with `topdown check --outline src/` before adding helpers; reuse existing 6+ line leaf functions. |
| `CANON-08` | `// topdown-ignore(CANON-05, reason="...")` on the `func` line, preceding line, or target line. |

## 2. Standard Linter Config (`.swiftlint.yml` — SwiftLint)

```yaml
opt_in_rules:
  - force_unwrapping

function_body_length:
  warning: 60
  error: 80

cyclomatic_complexity:
  warning: 8
  error: 10

nesting:
  type_level: 1
  function_level: 2

function_parameter_count:
  warning: 4
  error: 6

force_try: error
force_cast: error
```

## 3. Structural Checker

Pair `swiftlint --strict`, `swift-format`, and [`topdown-escape-hatch.yml`](../.github/workflows/topdown-escape-hatch.yml). For full AST checks (`CANON-01` order/depth/lines/optional `[L0]` tags, `CANON-03` nested generic/wide-tuple types, `CANON-05` nesting, `LLM-05`, `LLM-08` duplicate leaf primitives, `CANON-08`) and pre-edit `--outline` X-Ray, run `topdown check [--outline] src/`. TCA `Reduce`/`.run` closures restart nesting only in files that import `ComposableArchitecture` (or in its own source folder); SwiftUI action closures count.

## 4. Members: Order Direction And Tags

- **Order direction.** `order = "callers-first"` (default: entry points on top, helpers below) or `order = "callees-first"` (helpers on top, orchestrator at the bottom). Set it once in `topdown.toml`; `topdown init` proposes one. A `[workspace]` root does not pass it on; `[[overrides]]` cannot set it.
- **Property reads.** Reading a computed property, or a zero-argument method of 3 lines or fewer, creates no order edge. Only code lines count: blank and comment lines do not; the closing brace does.
- **Tags on members.** Optional `// [L0]` = outer layer: an entry point, or called only by `[L0]`s in its type. `CANON-01/call-depth` follows `self.` and bare sibling calls in the type only. An `[L0]` with only `[L0]` callers is valid at any height. Exempt: protocol requirements and delegate methods, `body` and members returning `some View`, and accessors of 3 lines or fewer. Fix a deep chain by calling the steps from one orchestrator instead of chaining them.

## 5. Known Limits

- **Any receiver.** `.task` and `.async` restart nesting by name. The human audit judges them.
