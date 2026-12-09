set windows-shell := ["powershell", "-NoProfile", "-Command"]

default: gate

sync:
    uv sync

dev:
    uv run uvicorn dice_api.main:app --reload --no-access-log

gate:
    uv run ruff format --check .
    uv run ruff check .
    uv run ty check
    uv run pytest -m "not integration"

migrate:
    uv run alembic upgrade head

cov:
    uv run pytest --cov=dice_api --cov-report=term-missing --cov-fail-under=80

gate-full: gate
    uv run pytest -m integration
    just schemathesis

# Requires a running app on :8000. Excluded checks are intentional:
# positive_data_acceptance = prefab business validation not expressible in OpenAPI;
# unsupported_method = 405 for undeclared methods (correct HTTP).
schemathesis:
    uv run schemathesis run http://127.0.0.1:8000/openapi.json --checks all --exclude-checks positive_data_acceptance,unsupported_method --suppress-health-check=all --warnings off

hooks:
    uv run pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push
