# Task: <name>

## Seed

Which seed repository this task runs against (see `evals/seeds/README.md`).

## Prompt

The exact user request given to the agent.

## Hidden acceptance tests

Tests the agent never sees. They decide whether the task passed.

## Turn cap

Maximum number of agent turns before the run stops.

## Metrics collected

The Topdown-independent metrics recorded for this task (see `evals/README.md`).

## Held out (release only): yes/no

Answer yes or no. A held-out task is used only at release and never during tuning runs.
