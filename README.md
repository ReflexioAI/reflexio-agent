# Reflexio MetaRSI

A private Python experiment agent using **mini-swe-agent** for coding execution and
a **MetaRSI-inspired controller** to improve its harness and improvement policies.

The core invariant: the agent cannot change the grading or promotion rules.
See [the design and limitations](docs/design.md).

For a visual introduction, open [the interactive architecture guide](docs/architecture.html)
in a browser. It works offline and explains the components, a coding attempt, and the
MetaRSI improvement loops through clickable diagrams and examples.

## Run the offline demo

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), and Docker on Linux.

```bash
uv sync --locked
docker pull python:3.12-slim
uv run metarsi demo --run-dir runs/demo
```

This runs frozen, fixed-sequence, and adaptive agents in real containers using scripted
model responses. No provider key or paid model call is needed. JSON on stdout reports
scores, request counts, and release decisions. **The scripted gain is a wiring check,
not evidence of learned self-improvement.**

## Run a live model experiment

```bash
# Export the key for your chosen LiteLLM provider; .env is not auto-loaded by this CLI.
export OPENAI_API_KEY='your-key'
uv run metarsi run --tasks examples/mean.json --model openai/gpt-4.1-mini \
  --run-dir runs/live --calls 120 --max-tokens 2048

# Give each comparison arm the same maximum request budget.
uv run metarsi compare --tasks examples/mean.json --model openai/gpt-4.1-mini \
  --run-dir runs/comparison --calls 120
```

All model-driven roles use the same chosen model. The shared request budget includes
coding, operator proposals, scheduler decisions, policy pilots, and meta proposals.
`--calls` is a request limit, not a dollar limit. Token/timeout limits apply to each
request. Provider keys stay on the host. mini-swe-agent itself may also read its global
configuration file; use a clean environment when comparing experiments.

The runtime is pinned to upstream commit `04d809ceab9df28f9adaed044884180159172930`
(mini-swe-agent 2.4.6); `uv.lock` pins transitive dependencies. The CLI resolves the Docker
tag to its local image ID and binds that identity into the run's configuration.

## Tasks and improvement surfaces

A task is a `solve.py` program that reads one JSON value from stdin and prints one JSON
value. The task file contains a JSON array with `id`, `instruction`, initial `source`,
and nonempty `probe`, `selection`, and `sealed` arrays. Each case has `input` and `expected`.
See [examples/mean.json](examples/mean.json). Partition inputs must be disjoint.

The agent sees only instructions and its initial source. Probe outcomes and traces feed
learning; selection scores decide candidate promotion; sealed cases decide final release.
The host retains expected answers throughout. Use fresh sealed cases for later terms.

- **Data:** distill verified probe input/output records; keep proposed lessons as hypotheses.
- **Harness:** update system prompt, memory, and skills as text instructions.
- **RSI²:** choose operators and propose operator-policy changes.
- **Meta:** propose scheduler-policy changes for future terms.

Policy changes must generate better successors in paired, equal-budget pilots to be
accepted. Promotion requires strict improvement with no per-task regression. Tools remain
mini-swe-agent's Bash execution surface; Pi-style extension registration is not implemented.
This implements a bounded harness route, not full MetaRSI reproduction or model training.

## Continue and inspect

Each run directory contains `ledger.jsonl`, content-addressed `artifacts/`,
`checkpoint.json`, and the accepted `released-state.json`.

```bash
# Resume using exactly the same task file, model, limits, initial state, and mode.
uv run metarsi run --tasks examples/mean.json --model openai/gpt-4.1-mini \
  --run-dir runs/live --calls 120 --max-tokens 2048 --resume

# Start a later term from its predecessor, with a new task file and fresh sealed cases.
uv run metarsi run --tasks next-term.json --model openai/gpt-4.1-mini \
  --initial runs/live/released-state.json --run-dir runs/next
```

An interrupted step restores its previous state while retaining spent request counts.
A completed run returns its saved result. Interrupted sealed evaluations cannot resume.
Use one process per run directory. Run artifacts can contain task data and model responses
and are excluded from git.

## Verify

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
nice -n 10 uv run pytest -q -rs
```

Tests exercise write-surface restrictions, evidence freshness/provenance, promotion and
rollback, budgets, ledger integrity, native tool calls, container isolation, and end-to-end
release. Docker tests fail when prerequisites are missing rather than silently skipping.

References: [MetaRSI / RSI²](https://arxiv.org/abs/2609.06396),
[mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent).

## Code map

| Module | Responsibility |
| --- | --- |
| [runtime.py](src/reflexio_metarsi/runtime.py) | Upstream agent execution and bounded Docker workspaces |
| [evaluation.py](src/reflexio_metarsi/evaluation.py) | Host grading and fixed promotion rules |
| [controller.py](src/reflexio_metarsi/controller.py) | Data/harness operators, policy pilots, and term release |
| [provider.py](src/reflexio_metarsi/provider.py) | Shared model, scripted fixture, request budgets |
| [models.py](src/reflexio_metarsi/models.py) | Task partitions, state, and typed proposal surfaces |
| [store.py](src/reflexio_metarsi/store.py) | Artifacts, ledger, and checkpoints |
| [cli.py](src/reflexio_metarsi/cli.py) | Run, compare, and demo commands |
