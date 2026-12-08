.PHONY: help dev backend frontend clean install lint lint-rules lint-arch typecheck typecheck-backend test-backend test-backend-fast test-frontend test-frontend-build aeo-audit

help:
	@echo "Available targets:"
	@echo "  make dev       - Start both backend and frontend in parallel"
	@echo "  make backend   - Start only the backend (Flask)"
	@echo "  make frontend  - Start only the frontend (Vite)"
	@echo "  make clean     - Remove all generated files and caches"
	@echo "  make install   - Install all dependencies"
	@echo "  make lint               - Run backend ruff + frontend eslint"
	@echo "  make lint-rules         - Run custom semgrep rules (.semgrep.yml)"
	@echo "  make lint-arch          - Enforce backend layer boundaries (import-linter)"
	@echo "  make typecheck          - Typecheck frontend (tsc --noEmit)"
	@echo "  make typecheck-backend  - Typecheck backend (mypy; currently advisory)"
	@echo "  make test-backend       - Run backend pytest suite"
	@echo "  make test-backend-fast  - Run backend pytest suite (stop on first failure)"
	@echo "  make test-frontend      - Run frontend vitest suite"
	@echo "  make test-frontend-build - Run frontend production build"
	@echo "  make aeo-audit          - Audit llms.txt, skill.md, robots, and token budgets"

dev:
	@echo "Starting backend and frontend..."
	@(cd backend && ./run.sh) & \
	(cd frontend && pnpm run dev)

backend:
	@echo "Starting Flask backend on http://localhost:5001"
	@cd backend && ./run.sh

frontend:
	@echo "Starting Vite frontend on http://localhost:5173"
	@cd frontend && pnpm run dev

install:
	@echo "Installing backend dependencies..."
	@cd backend && uv sync
	@echo "Installing frontend dependencies..."
	@cd frontend && pnpm install
	@echo "✓ All dependencies installed"

lint:
	@echo "Linting backend..."
	@cd backend && uv run ruff check app/
	@echo "Linting frontend..."
	@cd frontend && pnpm run lint

lint-rules:
	@echo "Running custom lint rules (semgrep)..."
	@uvx semgrep --config .semgrep.yml --severity ERROR --error --quiet
	@echo "✓ No blocking rule violations (warnings: uvx semgrep --config .semgrep.yml)"

lint-arch:
	@echo "Checking backend architecture contracts..."
	@cd backend && uv run lint-imports

typecheck:
	@cd frontend && pnpm exec tsc --noEmit

typecheck-backend:
	@echo "mypy is advisory: it has a known baseline. Ratchet modules to zero, then gate CI."
	@cd backend && uv run mypy app/

test-backend:
	@echo "Running backend tests..."
	@cd backend && uv run python -m pytest tests/

test-backend-fast:
	@echo "Running backend tests (fast fail)..."
	@cd backend && uv run python -m pytest -x tests/

test-frontend:
	@echo "Running frontend tests..."
	@cd frontend && pnpm run test:run

test-frontend-build:
	@echo "Running frontend build..."
	@cd frontend && pnpm run build

aeo-audit:
	@python3 scripts/aeo_audit.py

clean:
	@echo "Cleaning build artifacts and caches..."
	@rm -rf backend/.venv backend/__pycache__ backend/**/__pycache__
	@rm -rf backend/htmlcov backend/.pytest_cache backend/.ruff_cache backend/.coverage
	@rm -rf frontend/node_modules frontend/dist frontend/.vite frontend/coverage frontend/.ruff_cache
	@rm -rf .ruff_cache
	@echo "✓ Cleaned"

