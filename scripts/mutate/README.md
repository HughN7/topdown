# Mutation smoke run

Plants one small bug at a time in a scratch copy of the repo and checks that a test notices.
The working tree is never touched.

```bash
python scripts/mutate/mutate.py --jobs 4                 # table
python scripts/mutate/mutate.py --jobs 4 --json          # {"mutants": [{id, status, killers, killer_count}]}
python scripts/mutate/mutate.py --only arity-off-by-one,nesting-max-off-by-one
python scripts/mutate/mutate.py --check                  # only check each snippet occurs once
python scripts/mutate/mutate.py --jobs 4 --require-killers 2   # exit 1 if any mutant has < 2 killers
```

A report run always exits 0. `--require-killers N` exits 1 when any mutant has fewer than N
killers (a stale or errored mutant always counts as fewer). `--timeout` is seconds per run.

## Statuses

- `killed`: a test that passes on the unmutated copy now fails or errors. `killers` lists those tests.
- `survived`: no test noticed. A real coverage hole.
- `timeout`: the run hit the timeout (counted as killed, reported on its own).
- `stale`: the `file` is missing or `original` does not occur exactly once. Fix the table.

## Adding a mutant

Each mutant is one file, `mutants/<id>.toml`, so two branches that each add a mutant never touch
the same file and git merges them cleanly. The file name must equal the `id` (a file named
`order-direction-from-disk.toml` must set `id = "order-direction-from-disk"`). Two files may not
share an id. A bad file stops the run with a message that names it. Files load sorted by id.

```toml
id = "order-direction-from-disk"
file = "topdown/shell/hook_basis.py"                 # under topdown/
original = '''replace(basis.current, order=basis.baseline.order)'''    # exact, occurs once
replacement = '''replace(basis.current, order=basis.current.order)'''
description = "The edit hook reads the order direction from the on-disk config, not the approved base"
tests = ["tests/unit/test_order_*.py", "tests/unit/test_hook_basis.py"]  # modules, path globs, or ["all"]
```

Keep the `tests` list short so runs stay fast. Run `--check` first.

Each run also executes the unmutated copy with the same test list; failures there are never
counted as kills. `baseline.json` is the committed result for 0.12.0 (f6a65ff).
