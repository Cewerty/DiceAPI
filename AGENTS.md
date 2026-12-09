# AGENTS.md

## Repo state
- **Spec-first.** Read `SPEC.md` in full before writing code: it is the accepted contract, and ADRs/tests reference its § numbers. All SPEC endpoints are implemented (rolls, auth, history, prefabs, health), plus Redis cache/rate-limit and compose.
- Docs are in Russian. Keep Russian for new or edited SPEC/ADR text.
- SPEC §1 Non-Goals are hard: no WebSockets/realtime, RBAC, metrics/tracing, email flows, extra DB layer over SQLAlchemy, or `dicing` grammar extensions. Don't add them.
- A new ADR = copy `docs/adr/0000-template.md`, next number, status `Accepted`, update the ADR table in SPEC §15.

## Toolchain (SPEC §13)
- Python 3.14, **uv**, src-layout `src/dice_api/`. `dicing>=0.5.0,<0.6` from PyPI only — a local path dependency is explicitly forbidden. 0.5.0 is already released, so the "preliminary step" in SPEC §5 is done; use its parser limits.
- `just` is the only entrypoint, locally and in CI:
  - `just gate` = `ruff format --check` → `ruff check` → `ty check` → `pytest -m "not integration"`, stopping at the first failure. Pre-push hook must run exactly this.
  - `just gate-full` = `gate` + integration tests + `just schemathesis` (the last one needs an app running on `:8000`). `just cov` runs the full suite with an 80% coverage floor; the pre-commit hook calls it.
  - `just dev` = manual debug run (`LOG_FORMAT=text` allowed there only).
- Ruff `select = ["ALL"]`, line-length 120, per-file ignores for tests (`S101`, `ANN`, `D`). `ty` mirrors `dicing`'s strict rules with `error-on-warning = true`.
- Alembic migrations are a separate one-shot `alembic upgrade head` at deploy; never run them in app lifespan.

## Architecture rules that are enforced by review, not tooling
- Modules by feature: `shared/` (infra only), `rolls/`, `prefabs/`, `audit/`, `auth/`. Inside a module: `api → service → repository/db`. Dependencies are wired with **Dishka** providers (`shared/providers.py`, `auth/providers.py`); argon2/JWT are behind Protocols in `auth/ports.py` and can be substituted in tests via `create_app(..., providers=(...))`. Cross-module calls: `prefabs` → `rolls.service` for dice execution, endpoints → their own service.
- `dicing` is imported only in domain/service layers (`rolls/service.py`, `prefabs/registry.py`), never in api/repository/schemas. Its exceptions are translated to `AppError` at the service boundary.
- System prefabs live in a code registry (`prefabs/registry.py`), never seeded into the DB. Custom prefabs are notation templates with **int-only** params; no string interpolation of user values anywhere.
- Every roll uses `SeededRandomStrategy`; the API generates/validates the seed, and WoD/Fate pools derive one strategy per die from it. `rolls` table is append-only; idempotency lives in its own table.
- API responses use `snake_case` everywhere — do not add camelCase aliases.

## HTTP contract gotchas
- All `/api/v1` errors are `application/problem+json` (RFC 9457, `urn:dice:error:<slug>`) from the catalog in ADR 0005; one exception handler. Never leak tracebacks, input values, or DB diagnostics in `detail`.
- `POST /api/v1/rolls`: anonymous → 200 with `id: null`, no `Idempotency-Key`; authenticated → `Idempotency-Key` required, 201 on new, 200 + `Idempotency-Replayed` on replay, 409 on hash mismatch/in-flight. Only successful rolls are audited; parse/validation errors free the key.
- History is cursor-only (`limit` 20/max 100, opaque base64url cursor with filters+sorter fingerprint); no offset and no arbitrary sort fields.
- Redis is fail-open for cache/rate-limit only; parser limits must stay in code so DoS protection never depends on Redis.
- Never log passwords, tokens, `Idempotency-Key`, seed, email, or raw notation (log length + hash).

## Testing
- Unit tests must not need Postgres/Redis; integration tests use testcontainers (Postgres + Redis, Alembic per container), with `TEST_DATABASE_URL` / `TEST_REDIS_URL` as explicit fallbacks when Docker is unavailable.
- Contract tests: `just schemathesis` against a live app; it excludes `positive_data_acceptance` and `unsupported_method` intentionally.
- Security: `.github/workflows/secrets.yml` (gitleaks, full history) and `dependency-review.yml` (dependency review + OSV, non-blocking).
- `dicing` determinism is covered by seed-based tests: same seed ⇒ identical `result_payload`.
