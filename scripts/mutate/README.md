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

Add a `[[mutant]]` to `mutants.toml`: `id`, `file` (under `topdown/`), `original` (exact, once),
`replacement`, `description`, and `tests`, a short list of module names, path globs under the repo
root (`tests/unit/test_hook_*.py`) or `["all"]`. Keep the list short so runs stay fast. Run
`--check` first.

Each run also executes the unmutated copy with the same test list; failures there are never
counted as kills. `baseline.json` is the committed result on the Wave 9 branch.
