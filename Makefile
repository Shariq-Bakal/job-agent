# make check   lint + format check + tests (run before every commit)
# make format  fix formatting in backend and frontend
# make docs    rebuild docs/LEARN_3_DAYS.md and the PDF from scripts/docs (see its README)
BACKEND := backend
FRONTEND := frontend
PY := $(BACKEND)/.venv/bin

.PHONY: check lint test format docs
DOCS := scripts/docs

check: lint test

lint:
	cd $(BACKEND) && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd $(DOCS) && ../../$(PY)/ruff check . && ../../$(PY)/ruff format --check .
	cd $(FRONTEND) && npm run --silent lint && npm run --silent format:check

test:
	cd $(BACKEND) && .venv/bin/python -m pytest -q

format:
	cd $(BACKEND) && .venv/bin/ruff format . && .venv/bin/ruff check --fix .
	cd $(FRONTEND) && npm run --silent format

docs:
	cd $(DOCS) && npm install --silent
	python3 $(DOCS)/fill_snippets.py $(DOCS)/LEARN_3_DAYS.template.md . docs/LEARN_3_DAYS.md
	$(PY)/python $(DOCS)/build_pdf.py docs/LEARN_3_DAYS.md docs/Job-Agent-3-Day-Plan.pdf
