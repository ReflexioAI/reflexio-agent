# Reflexio MetaRSI

This private research prototype uses mini-swe-agent as its coding runtime.
Read README.md and docs/design.md before making changes.

- Plan changes and state assumptions before implementation.
- Keep the model, operator-policy, scheduler-policy, and evaluator write surfaces distinct.
- Models may propose; protected code alone grades and promotes.
- Only probe evidence may enter model context. Keep selection and sealed cases on the host.
- Never forward provider keys or mount the project, run artifacts, or Docker socket into task containers.
- Every actual model request, including retries and failed parsing, must charge the shared budget.
- Pin the upstream runtime and commit uv.lock. Extend adapters instead of forking the agent loop.
- Use `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright --threads 4`,
  and `nice -n 10 uv run pytest -q -rs`. Docker tests must fail when prerequisites are absent.
- Run one heavy command at a time. Sandbox containers are limited to one CPU and 256 MiB.
- Use feature branches; never push to main or merge without human approval.
- Do not describe scripted demonstrations or mocked-provider tests as measured LLM improvement.
