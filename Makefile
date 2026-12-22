.PHONY: dead-code dead-code-python dead-code-web dead-code-full

dead-code: dead-code-python dead-code-web

dead-code-python:
	uv run --locked ruff check .
	uv run --locked deptry src
	uv run --locked vulture src packaging --min-confidence 80

dead-code-web:
	npm run lint
	./node_modules/.bin/knip

dead-code-full: dead-code
	# Vulture exits 3 for findings. Lower-confidence candidates need human review.
	uv run --locked vulture src packaging || test $$? -eq 3
