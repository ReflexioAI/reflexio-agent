# Development

See [the design and implementation plan](design.md). Use Node.js 24, uv, and a running Docker daemon. Install the locked development dependencies and Chromium from the repository root.

```sh
uv sync --locked
npm ci
uv run playwright install chromium
docker pull python:3.12-slim
```

**CI Fast** runs on pull requests and pushes to `main`. It checks file
hygiene, lint, types, Python unit tests, offline agent evaluations, the chat HTTP
API, and web unit and integration tests.

**CI Full** runs daily at 06:23 UTC. Before deploying, run **CI Full** from the
Actions tab on the branch or tag you plan to deploy and wait for it to pass.
Apply the `ci-full` label when a pull request needs the full suite. CI Full
includes Docker, browser, macOS notification, and coverage checks.

Run the quality and coverage checks locally with these commands.

```sh
uv run --locked pre-commit run --all-files
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
uv run pytest -q -rs --cov=reflexio_agent --cov-report=term --cov-report=json
uv run --locked python tests/check_python_coverage.py coverage.json
npm run check
npm run coverage
```

The repository file check validates YAML, TOML, JSON, SVG, and the shell
installer. It also checks whitespace, final newlines, file sizes, and Python
debug statements. Install the optional Git hook with
`uv run --locked pre-commit install` to run these checks on staged files.

| Scope | Python | JavaScript |
| --- | --- | --- |
| Unit | `uv run pytest -m unit` | `npm run test:unit` |
| Integration | `uv run pytest -m integration` | `npm run test:integration` |
| End to end | `uv run pytest -m e2e` | |
| Agent behavior | `uv run pytest -m evaluation` | |

Tag new pytest cases with one test tier. Add the `evaluation` marker to offline behavioral scenarios such as profile personalization, tool selection, and nested-agent budgets. Evaluations also run in the full suite and use no provider credentials.

ESLint checks browser scripts (including inline HTML), Electron entry points, and test code. Node's test runner exercises UI components with jsdom. The Python Playwright suite drives the shared chat UI against a temporary offline agent. `npm run test:e2e` runs its chat smoke tests.

The Python gate uses pytest-cov and coverage.py to measure statements and branches across the entire agent package, including service subprocesses. The combined score must be above 90% in each executable source file and at least 91% across the package. Use `uv run coverage html` to inspect the latest Python run.

The JavaScript gate uses Node 24 and Istanbul. It runs the browser suite against a temporary instrumented copy of the application and exercises the Electron entry point with a simulated Electron API. Mark new Playwright tests that exercise the application UI with `pytest.mark.browser` so they contribute to this report. It measures standalone and inline scripts under `src/`, including files with zero hits. Each executable file or inline script must exceed 90% statement and line coverage. JavaScript and TypeScript each retain a 91% aggregate minimum for both metrics. The report is written to `coverage-js/coverage-final.json`.

[Back to the quickstart](../README.md)

## Interface locales

Add a UTF-8 JSON catalog in `src/reflexio_agent/interfaces/assets/locales/` with
a canonical BCP 47 filename such as `fr.json` or `zh-Hant.json`. Set `label`
to the language's native name and copy the message keys from `es.json`. Use
the original English strings as keys and preserve named placeholders such as
`{title}`. Both the chat and desktop connection screens build their locale
lists from these files. Missing messages fall back to the English source text.

Use `localize(englishMessage)` for labels created in JavaScript. Static labels
and accessibility attributes are bound before conversation content is loaded.
Reuse the `settings-choice` class for single-choice settings with a label and
a control, and keep linked hints outside the row so they can wrap naturally.
