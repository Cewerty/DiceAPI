# DiceAPI

REST API поверх библиотеки [`dicing`](https://github.com/Cewerty/dicing): парсинг dice notation, детерминированные броски, префабы DnD/WoD/Fate, история и идемпотентность.

- Контракт: [`SPEC.md`](SPEC.md), архитектурные решения: [`docs/adr/`](docs/adr/).
- Стек: Python 3.14, FastAPI, **Dishka** (DI), SQLAlchemy 2.0 + asyncpg + Alembic, Pydantic v2, cashews + Redis, structlog. Пароли и JWT — за Protocol-портами (`auth/ports.py`), подменяются в тестах через DI.
- Ошибки — RFC 9457 `application/problem+json` (`urn:dice:error:<slug>`).

## Быстрый старт (Docker Compose)

```bash
JWT_SECRET="$(openssl rand -hex 32)" docker compose up --build
```

Поднимаются `db`, `redis`, one-shot `migrate` (`alembic upgrade head`) и `app` на `http://localhost:8000`.
`JWT_SECRET` обязателен: при `APP_ENV=prod` конфиг не стартует с dev-default или секретом короче 32 символов.

```bash
curl http://localhost:8000/health/ready

# анонимный бросок
curl -X POST http://localhost:8000/api/v1/rolls \
  -H 'Content-Type: application/json' \
  -d '{"notation":"4d6kh3+2","seed":12345}'

# регистрация и логин
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"user@example.com","password":"password123"}'
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"user@example.com","password":"password123"}'
```

## Локальная разработка

Нужны PostgreSQL и Redis (или `REDIS_URL=mem://` для быстрой проверки без Redis).

```bash
cp .env.example .env
uv sync
just migrate   # alembic upgrade head
just dev
```

Если `uv` не находит стабильную 3.14, используйте системный интерпретатор:

```bash
uv sync --python /usr/bin/python3.14
```

`just gate` — ruff format/check, `ty`, unit-тесты. `just cov` — полный прогон с порогом покрытия 80%
(вызывается pre-commit-хуком; нужен Docker или `TEST_DATABASE_URL`/`TEST_REDIS_URL`). `just gate-full` дополнительно запускает integration
(Postgres + Redis поднимаются через testcontainers; `TEST_DATABASE_URL`/`TEST_REDIS_URL` — только fallback без Docker)
и `just schemathesis` (нужен запущенный app на `:8000`).

## Броски, идемпотентность и история

Авторизованный бросок требует `Idempotency-Key`; повтор с тем же телом возвращает сохранённый ответ.

```bash
TOKEN=... # access_token из логина
curl -X POST http://localhost:8000/api/v1/rolls \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Idempotency-Key: roll-1' \
  -H 'Content-Type: application/json' \
  -d '{"notation":"4d6kh3+2","seed":12345}'
# 201 + Location; повтор -> 200 + Idempotency-Replayed: true

curl "http://localhost:8000/api/v1/rolls?limit=20&sort=-created_at&source=notation" \
  -H "Authorization: Bearer $TOKEN"
curl http://localhost:8000/api/v1/rolls/1 -H "Authorization: Bearer $TOKEN"
```

История — только курсор (`next_cursor`), без offset; фильтры `source`, `prefab_slug`, `created_from`, `created_to`.

## Префабы

```bash
curl http://localhost:8000/api/v1/prefabs
curl -X POST http://localhost:8000/api/v1/rolls \
  -H 'Content-Type: application/json' \
  -d '{"prefab":"dnd.attack","params":{"advantage":"adv","modifier":5},"seed":1}'

# custom-префаб (JWT)
curl -X POST http://localhost:8000/api/v1/prefabs \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"My roll","template":"{count}d6kh{keep}+{mod}",
       "params":[{"name":"count","min":1,"max":10,"default":4},
                 {"name":"keep","min":1,"max":10,"default":3},
                 {"name":"mod","min":-10,"max":10,"default":2}]}'
```

Параметры custom-префабов — только целые числа; подстановка структурная, инъекция нотации невозможна.

## Эксплуатация

- `GET /health/live` — процесс жив; `GET /health/ready` — Postgres `SELECT 1` + Redis `PING`, 503 со списком упавших зависимостей.
- Redis недоступен: кэш и rate limit fail-open, лимиты парсера продолжают работать.
- Graceful shutdown: `stop_grace_period: 10s`, закрытие Redis/engine и periodic-задачи очистки ключей.
- Миграции — только `alembic upgrade head` при деплое, не в lifespan.

## Контрактные проверки

```bash
just schemathesis   # нужен запущенный app на :8000
```

Исключены проверки `positive_data_acceptance` (бизнес-валидация параметров префаба не выражена в OpenAPI)
и `unsupported_method` (405 на недекларированный метод — корректный HTTP-ответ).

## Переменные окружения

Смотрите `.env.example` и `src/dice_api/config.py`: `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`,
`JWT_ACCESS_TTL`, `JWT_REFRESH_TTL`, `IDEMPOTENCY_TTL`, `RATE_LIMIT_*`, `DICE_MAX_*`, `LOG_FORMAT`.
