# Development

See [the design and implementation plan](design.md). Use Node.js 24, uv, and a running Docker daemon. Install the locked development dependencies and browsers from the repository root. The Python and Node Playwright packages can require different Chromium builds.

```sh
uv sync --locked
npm ci
uv run playwright install chromium
npx playwright install chromium
docker pull python:3.12-slim
```

Run the same quality checks as the pull request workflow.

```sh
uv run --locked pre-commit run --all-files
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
uv run pytest -q -rs --cov=reflexio_agent
npm run check
npm run coverage
```

The repository file check validates YAML, TOML, JSON, SVG, and the shell
installer. It also checks whitespace, final newlines, file sizes, and Python
debug statements. Install the optional Git hook with
`uv run --locked pre-commit install` to run these checks on staged files.

| Scope | Python | JavaScript and TypeScript |
| --- | --- | --- |
| Unit | `uv run pytest -m unit` | `npm run test:unit` |
| Integration | `uv run pytest -m integration` | `npm run test:integration` |
| End to end | `uv run pytest -m e2e` | `npm run test:e2e` |
| Agent behavior | `uv run pytest -m evaluation` | |

Tag new pytest cases with one test tier. Add the `evaluation` marker to offline behavioral scenarios such as profile personalization, tool selection, and nested-agent budgets. Evaluations also run in the full suite and use no provider credentials.

ESLint checks browser scripts (including inline HTML), Electron entry points, and test code. TypeScript uses strict type checking. Vitest exercises UI components and their interactions. Playwright drives the shared chat UI against a temporary offline agent.

The Python gate uses pytest-cov and coverage.py to measure statements and branches across the entire agent package, including service subprocesses. The minimum combined score is 91%. Use `uv run coverage html` to inspect the latest Python run.

The JavaScript gate uses Node 24 and Istanbul. It runs the browser suite against a temporary instrumented copy of the application and exercises the Electron entry point with a simulated Electron API. Mark new Playwright tests that exercise the application UI with `pytest.mark.browser` so they contribute to this report. It measures standalone and inline scripts under `src/` and `desktop/`, including files with zero hits. JavaScript and executable TypeScript each require at least 91% statements and 91% lines. The report is written to `coverage-js/coverage-final.json`.

[Back to the quickstart](../README.md)
