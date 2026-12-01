# Topdown Language Pack: Swift (macOS / iOS)

## 1. Idiom Mapping

| Rule | Swift 5.9+ / 6 Idiom |
|---|---|
| `CANON-01` | Format first with `swift-format`, then measure the function size: target 60 body lines, 80 is the cap. |
| `CANON-02` | Keep I/O (`URLSession`, `FileManager`, `UserDefaults`, `Date.now`, SwiftData) in `L0` or thin adapters; keep `L1`/`L2`/`L3` pure (`Sendable` value types in -> out). |
| `CANON-03` / `LLM-04` | Ban `[String: Any]`, `Any`, and parallel lifecycle `Bool` properties (`isLoading` + `isError`); use `struct`s and `enum`s with associated values. Swift's labeled parameters cover 4–6 named args natively without one-off DTO structs. Exempt (the API dictates the type): a parameter passed straight to `SecItem*` or `userInfo:`, and an `NSEvent` monitor token. |
| `CANON-04` | Prefer `struct` value types and `let` properties; avoid `inout` and mutating `class` state outside `zones/systems-hotpath.md`. |
| `CANON-05` | Use `guard ... else { return }` early exits and exhaustive `switch`; ban nested `func` declarations; cap ternary chains at 2 conditions (a third flags `CANON-05/nested-ternary`). *(For SwiftUI `View` closures, apply `zones/frontend-ui.md` to `Views/` while keeping `Domain/` strict.)* |
| `LLM-02` | Ban force-unwrapping (`!`), `try!`, and silent `try?` / `catch {}` error swallowing in non-test code. |
| `LLM-06` | Catch unused declarations with `periphery scan`. |
| `LLM-08` | Inspect module layout with `topdown check --outline src/` before adding helpers; reuse existing 6+ line `L3` leaf primitives. |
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

Pair `swiftlint --strict`, `swift-format`, and [`topdown-escape-hatch.yml`](../.github/workflows/topdown-escape-hatch.yml). For full AST checks (`CANON-01` order/depth/lines/`[L0..L3]` tier tags, `CANON-03` nested generic/wide-tuple types, `CANON-05` nesting, `LLM-05`, `LLM-08` duplicate leaf primitives, `CANON-08`) and pre-edit `--outline` X-Ray (auto-appended by `topdown hook` on `CANON-01`/`LLM-08` failures), run `topdown check [--outline] src/`. TCA `Reduce`/`.run` closures restart nesting; SwiftUI action closures count.

## 4. Members: Order Direction And Tiers

- **Order direction.** `order = "callers-first"` (default: entry points on top, helpers below) or `order = "callees-first"` (helpers on top, the orchestrator at the bottom). Set it once in the project's own `topdown.toml`; `topdown init` measures the code and proposes one. It is not inherited from a `[workspace]` root and cannot be set in `[[overrides]]`.
- **Property reads.** Reading a computed property, or calling a zero-argument method of 3 lines or fewer, creates no order edge. Lines are code lines: blank and comment lines do not count; the closing brace does.
- **Tiers on members.** Methods carry `// [L0]`..`// [L3]` tags; `CANON-01/call-depth` follows `self.` and bare sibling calls within the type only (Swift implicit self). An `[L0]` method whose direct callers are all `[L0]` (or none) is valid at any height. Exempt: protocol requirements and delegate methods, `body` and members returning `some View`, and accessors of 3 lines or fewer. Fix a deep chain by calling the steps from one orchestrator instead of chaining them.
