.PHONY: test-pg migrate setup-backend setup-frontend backend frontend test test-backend test-frontend lint evals evals-live agent-cli

setup-backend:
	cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
setup-frontend:
	cd frontend && npm install

backend:
	cd backend && . .venv/bin/activate && uvicorn novabank.main:app --reload --port 8000
frontend:
	cd frontend && npm run dev

test: test-backend test-frontend
test-backend:
	cd backend && . .venv/bin/activate && pytest
test-frontend:
	cd frontend && npm test
lint:
	cd backend && . .venv/bin/activate && ruff check . && ruff format --check . && mypy

evals:
	cd backend && . .venv/bin/activate && python -m evals.runner && python -m evals.runner --gateway db
evals-live:
	cd backend && . .venv/bin/activate && python -m evals.runner --mode live
agent-cli:
	cd backend && . .venv/bin/activate && python -m novabank.agent.cli --offline --trace

# Whole backend suite on a real Postgres: make test-pg TEST_DATABASE_URL=postgresql://user@localhost:5432/novabank_test
test-pg:
	cd backend && . .venv/bin/activate && TEST_DATABASE_URL="$(TEST_DATABASE_URL)" pytest
migrate:
	cd backend && . .venv/bin/activate && python -m novabank.migrate
