.PHONY: up down logs migrate dev-backend dev-worker dev-frontend test lint ui-check fixtures eval seed run-daily fetch-embeddings

up:
	@if [ ! -f .env ]; then cp .env.example .env; fi
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	cd backend && uv run alembic upgrade head

dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --loop app.core.loop:selector_loop_factory --host 127.0.0.1 --port 8000

dev-worker:
	cd backend && uv run python -m app.scheduler.worker

dev-frontend:
	cd frontend && npm run dev

test:
	cd backend && uv run pytest -v
	cd frontend && npm test

lint:
	cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests
	cd frontend && npm run lint && npm run typecheck

ui-check: fixtures
	cd frontend && npm run test:ui && npm run audit:lighthouse

fixtures:
	cd backend && uv run python -m tests.fixtures.resume_builders --out ../frontend/tests/.fixtures

eval:
	cd backend && uv run python -m evals.run_eval --mode synthetic --split all

seed:
	@echo "Demo seed command added in M5/M7"

run-daily:
	cd backend && uv run python -m app.cli run-daily

fetch-embeddings:
	cd backend && uv run python -m app.cli fetch-embedding-model
