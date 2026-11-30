.PHONY: up down logs migrate test lint ui-check eval seed run-daily

up:
	@if [ ! -f .env ]; then cp .env.example .env; fi
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	docker compose exec backend alembic upgrade head

test:
	cd backend && uv run pytest -v
	cd frontend && npm test

lint:
	cd backend && uv run ruff check app tests && uv run mypy app tests
	cd frontend && npm run lint && npm run typecheck

ui-check:
	cd frontend && npm run test:ui

eval:
	@echo "Evaluation harness added in M3/M6/M7"

seed:
	@echo "Demo seed command added in M5/M7"

run-daily:
	@echo "Daily pipeline CLI added in M8"
