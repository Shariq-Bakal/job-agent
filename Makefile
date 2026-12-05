# make check   lint + format check + tests (run before every commit)
# make format  fix formatting in backend and frontend
BACKEND := backend
FRONTEND := frontend
PY := $(BACKEND)/.venv/bin

.PHONY: check lint test format

check: lint test

lint:
	cd $(BACKEND) && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd $(FRONTEND) && npm run --silent lint && npm run --silent format:check

test:
	cd $(BACKEND) && .venv/bin/python -m pytest -q

format:
	cd $(BACKEND) && .venv/bin/ruff format . && .venv/bin/ruff check --fix .
	cd $(FRONTEND) && npm run --silent format
