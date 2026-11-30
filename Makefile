PYTHON ?= .venv/bin/python
API_ROOT ?= ../pin-api
PORTFOLIO_DB_PORT ?= 55439
LAB_ENV = DB_HOST=127.0.0.1 DB_PORT=$(PORTFOLIO_DB_PORT) DB_USER=postgres DB_PASSWORD=portfolio-test DB_NAME=pin_test_portfolio

.PHONY: setup check test lab-up lab-down integration benchmark
setup:
	python3 -m venv .venv
	$(PYTHON) -m pip install -r requirements-dev.txt
check:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	$(PYTHON) -m mypy
test:
	$(PYTHON) -m coverage run -m unittest discover -s tests -v
	$(PYTHON) -m coverage report
lab-up:
	PORTFOLIO_DB_PORT=$(PORTFOLIO_DB_PORT) docker compose -p feedback-portfolio -f compose.test.yaml up -d --wait
lab-down:
	docker compose -p feedback-portfolio -f compose.test.yaml down
integration: lab-up
	$(LAB_ENV) $(PYTHON) -m scripts.verify_recovery --api-root $(API_ROOT)
benchmark: lab-up
	$(LAB_ENV) $(PYTHON) -m scripts.benchmark --api-root $(API_ROOT)
