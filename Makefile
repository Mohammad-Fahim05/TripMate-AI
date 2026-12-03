# TripMate AI — Task Runner

.PHONY: help lint test build eval validate-data docker-up docker-down

help:
	@echo "TripMate AI Makefile"
	@echo "Targets: lint, test, build, validate-data (Phase 2), eval (Phase 7), docker-up (Phase 8)"

lint:
	ruff check --config backend/pyproject.toml backend tests
	mypy --config-file backend/pyproject.toml backend/app tests
	cd frontend && npm run lint && npm run typecheck

test:
	pytest -c backend/pyproject.toml -v
	cd frontend && npm test

build:
	cd frontend && npm run build

validate-data:
	python scripts/validate_data.py

eval:
	python scripts/run_evals.py --mode deterministic

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down
