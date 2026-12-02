# Topdown Where-Code-Lives Guide

Use this when you decide where a new file or folder goes, or when one change spreads across many folders (see [`core/digest.md`](../core/digest.md) and [`core/base.md`](../core/base.md)). It is advice: no check fails because of folder names.

## Four habits

1. **Group by feature, not by kind.** Keep one feature's code under one top-level folder named after what it does, such as `billing/` or `accounts/`. Grouping by kind (`components/`, `services/`, `utils/`) spreads one feature over many folders.
2. **Keep each test beside the code it tests.** `invoice.py` and `test_invoice.py` sit in the same folder, so a move, rename or delete takes the test along.
3. **Inside a feature, keep pure logic apart from I/O.** Put logic that does no file, network or process work in `core/`, and the code that does I/O in `shell/`.
4. **Keep a small shared base that features import.** Code every feature may use lives in a shared folder such as `shared/`. The shared folder never imports a feature, so the arrow points one way.

## Example

```
shop/
  shared/
    money.py             # small base: features import it, it imports no feature
  billing/               # one feature, named after what it does
    core/
      invoice.py         # pure: totals, tax, due dates
      test_invoice.py    # test beside the code it tests
    shell/
      invoice_store.py   # I/O: reads and writes the database
  accounts/
    ...
```

Grouped by kind instead, the same invoice code would sit in `services/` and `utils/`, and a billing change would touch both.

## Why this shape

Plain-word evidence from public projects:

- **Angular's style guide** groups code by feature and keeps each spec (test) file next to its component.
- **Kent C. Dodds** argues for colocating tests with the code they test.
- **Next.js** leaves folder layout open and shows keeping files beside the route that uses them.
- **Go's official module layout** puts code other modules must not import under `internal/`, which the Go toolchain enforces. The common pattern below it is `internal/<domain>`.
- **ripgrep and Zed** split their code into crates (packages), and **IceCubes** keeps each feature in its own Swift package.
- **VS Code** stacks its source in layers (base, platform, editor, workbench), so lower layers never import higher ones.
- **Dependency tools** (import-linter, Nx, ArchUnit, dependency-cruiser) check only the direction you declare. None checks folder names, folder size, or feature versus kind.

## Folder rules are opt-in

Topdown does not yet check where code lives. The opt-in settings today are `pure_dirs` and `shell_dirs` in `topdown.toml`, which name the pure and I/O folders. A planned `layers` and `forbid` pair in `[boundaries]` would let a project declare which folders may import which. It is not shipped yet, and it will be off by default: a project turns it on by writing those settings itself.
