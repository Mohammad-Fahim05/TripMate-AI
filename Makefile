# TripMate AI — Task Runner

.PHONY: help lint test build eval docker-up docker-down

help:
	@echo "TripMate AI Makefile"
	@echo "Targets: lint, test, build, eval (Phase 7), docker-up (Phase 8)"

lint:
	ruff check --config backend/pyproject.toml backend tests scripts
	mypy --config-file backend/pyproject.toml backend/app scripts
	cd frontend && npm run lint && npm run typecheck

test:
	pytest -c backend/pyproject.toml -v
	cd frontend && npm test

build:
	cd frontend && npm run build

eval:
	python scripts/run_evals.py --provider fake

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down
