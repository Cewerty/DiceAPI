# DiceAPI — SPEC

REST API поверх библиотеки [`dicing`](https://github.com/Cewerty/dicing) (парсинг dice notation и броски для НРИ).
Документ — итог дизайн-сессии; реализация ведётся строго по нему. Архитектурные решения — в `docs/adr/0001`–`0007`.

**Статус:** Accepted, готов к реализации. Код по этому документу ещё не написан.

---

## 1. Цель и Non-Goals

**Цель:** показать, что `dicing` можно чисто, безопасно и предсказуемо использовать в production-подобном сервисе. Витрина библиотеки и качества HTTP-контракта.

**Non-Goals (жёстко):**
- WebSockets, игровые комнаты, realtime-шаринг бросков, листы персонажей.
- RBAC, роли, админки, микросервисы.
- Свой слой БД поверх SQLAlchemy 2.x.
- Расширение грамматики `dicing`: exploding dice, `4dF`-синтаксис, WoD-нотация (ADR-0001).
- Пользовательские WoD/Fate-шаблоны (только системные префабы этих механик, ADR-0002).
- Подтверждение email, восстановление пароля, смена email.
- Prometheus-метрики, OpenTelemetry-трейсинг, `/health/startup`, авто-retry БД на старте, HTTPS в приложении.
- Полнотекстовый поиск по истории, произвольные поля сортировки, агрегации/статистика, экспорт CSV.

**Принятые изменения скоупа в ходе дизайна:**
- Фильтрация и сортировка истории — приняты как базовая эргономика публичного list-эндпоинта (Q11/Q17, ADR-0006).
- Целевой Python — 3.14 (Q18, см. §12).

## 2. Стек и зависимости

- Python **3.14** (при недоступности колёс asyncpg/pydantic-core — fallback 3.13, фиксируется коммитом в `pyproject.toml`), **uv**, src-layout.
- FastAPI + **Dishka** (официальный FastAPI-плагин) для DI (ADR-0007).
- **SQLAlchemy 2.x** async (`Mapped`; lock — 2.1) + **asyncpg** + **Alembic**. SQLModel не используется (ADR-0007).
- **Pydantic v2** DTO на границе; **pydantic-settings** для конфигурации (fail fast на старте).
- **cashews** + Redis: кэш и rate limiting.
- **joserfc** (преемник `authlib.jose`) для JWT, **argon2-cffi** для паролей — за портами (ADR-0004). fastapi-users не используется.
- **structlog** — структурированные логи (ADR-0005).
- `dicing>=0.5.0,<0.6` **с PyPI**, pinned в `uv.lock`. Релиз 0.5.0 (лимиты парсера + `DiceLimitError`) — предварительный шаг, см. §5. Локальный путь к библиотеке в зависимостях запрещён.
- Тесты: pytest, pytest-asyncio, httpx, testcontainers (Postgres, Redis), schemathesis, polyfactory, hypothesis (property-тест детерминизма seed).
- Тулчейн качества: Ruff (`select = ["ALL"]` + осознанный ignore-список), **ty** (строгие правила по образцу `dicing`, `error-on-warning = true`), **just**, pre-commit (§13).

## 3. Архитектура

Модульный монолит, lightweight layered, Pragmatic DDD (Rich Models, VO, модули = DDD Module), порты и адаптеры, 12 Factor App.

```
src/dice_api/
  main.py, config.py
  shared/    # db, redis, security, errors, logging, DI-провайдеры
  rolls/     # api.py, service.py, models.py, schemas.py, repository.py
  prefabs/   # registry.py (системные), api.py, service.py, models.py
  audit/     # repository.py, schemas.py (чтение истории)
  auth/      # api.py, service.py, ports.py, adapters/ (argon2, jwt)
docs/adr/
```

- Направление зависимостей: `api → service → ports`; адаптеры реализуют порты снаружи.
- `dicing` импортируется **только** в service-слое `rolls` и `prefabs`.
- Исключения `dicing` транслируются в иерархию `AppError` в одном месте на границе сервиса (ADR-0005).
- Нотация и шаблоны — Value Objects (`DiceNotation`, `NotationTemplate`, лимиты) с валидацией внутри (ADR-0002).
- RNG — провайдер Dishka; в тестах подменяется детерминированной стратегией. Все броски выполняются через `SeededRandomStrategy(seed)` (ADR-0003).
- Процессы stateless: идемпотентность и блокировки — только через БД/Redis, горизонтальное масштабирование без общего состояния (12 Factor: Processes, Concurrency).

## 4. HTTP API: общее

- Префикс **`/api/v1`** (health — вне префикса, §10).
- Все ошибки под `/api/v1` — `application/problem+json`, RFC 9457 (ADR-0005). Поля: `type` (URN `urn:dice:error:<slug>`), `title`, `status`, `detail` (публичный текст, без внутренностей и введённых значений), `request_id`, `instance: urn:uuid:<request_id>`, расширения по каталогу.
- `X-Request-Id`: принимается от клиента или генерируется UUID; возвращается заголовком в каждом ответе.
- Auth: `Authorization: Bearer <access_token>`.
- Успешные ответы — JSON, camelCase не вводим: поля `snake_case` повсеместно.
- OpenAPI включён (`/docs`, `/openapi.json`); схемы ошибок описаны отдельно от успешных ответов — основа для schemathesis.

## 5. Граница `dicing` и лимиты (ADR-0001)

**Предварительный шаг — релиз `dicing` 0.5.0** (уже в ROADMAP библиотеки):
- Параметры парсера: `max_dice_per_group`, `max_total_dice`, `max_sides`, `max_groups`, `max_modifier_abs`.
- Доменное исключение `DiceLimitError(ValueError)` + ADR-0002 в репозитории библиотеки + тест `1000000000d6`.
- Добавить Python 3.14 в CI-матрицу и classifiers.

**Лимиты в API (часть публичного контракта, документируются в OpenAPI):**

| Лимит | Значение | Слой |
|---|---|---|
| Длина строки нотации | 128 символов | API, до вызова Lark |
| Длина числового литерала | ≤ 9 цифр (regex pre-scan) | API, до вызова Lark |
| Кубиков в группе | 100 | dicing 0.5.0 |
| Кубиков суммарно | 200 | dicing 0.5.0 |
| Граней у кубика | 1000 | dicing 0.5.0 |
| Групп в выражении | 20 | dicing 0.5.0 |
| \|Модификатор\| | 1 000 000 | dicing 0.5.0 |

Обоснование двух слоёв: пост-валидация `ParsedRoll` не спасает — пул из `count` кубиков строится ещё в трансформере Lark. Лимиты в библиотеке дают защиту всем потребителям; лимиты в API делают ограничения явной частью HTTP-контракта.

Нарушение любого лимита → `422 urn:dice:error:dice-limit-exceeded` с расширениями `limit`, `actual`.

## 6. Эндпоинты

### 6.1 Auth (ADR-0004)

| Метод | Путь | Доступ | Ответ |
|---|---|---|---|
| POST | `/api/v1/auth/register` | аноним | 201 `{id, email, created_at}` |
| POST | `/api/v1/auth/login` | аноним | 200 `{access_token, refresh_token, token_type: "bearer", expires_in: 1800}` |
| POST | `/api/v1/auth/refresh` | аноним (refresh в теле) | 200 новая пара токенов (rotation) |
| POST | `/api/v1/auth/logout` | refresh в теле | 204 |
| GET | `/api/v1/users/me` | JWT | 200 `{id, email, created_at}` |

- Регистрация: `{email, password}`; пароль 8–128 символов; email unique case-insensitive; занятый email → `409 email-already-exists`.
- Логин: неверные креды → `401 invalid-credentials` (одинаковый ответ для «нет пользователя» и «неверный пароль»).
- Refresh: невалидный/просроченный → `401 invalid-refresh-token`; повторное использование старого refresh → `401 refresh-token-reused` + отзыв **всех** refresh пользователя + `security_event=true` в логе.

### 6.2 Броски

**`POST /api/v1/rolls`** — анонимно или с JWT. Тело содержит **ровно один** источник броска:

```jsonc
// вариант А: сырая нотация
{ "notation": "4d6kh3+2", "seed": 12345 }        // seed опционален
// вариант Б: префаб (системный slug или UUID пользовательского)
{ "prefab": "dnd.attack", "params": {"advantage": "adv", "modifier": 5}, "seed": null }
```

- `seed`: unsigned int ≤ 2⁶³−1; если не передан — сервер генерирует `secrets.randbits(63)`. **Все** броски идут через `SeededRandomStrategy(seed)` → любой бросок воспроизводим.
- **С JWT:** заголовок `Idempotency-Key` обязателен (§7). Новый бросок → **201 Created**, `Location: /api/v1/rolls/{id}`, запись в аудит. Replay → **200** + `Idempotency-Replayed: true` + сохранённый ответ.
- **Анонимно:** без аудита и без `Idempotency-Key`; ответ **200**, `id = null`. Доступны нотация и системные префабы; пользовательские префабы — только владельцу.
- Ответ:

```jsonc
{
  "id": 1024,                       // null у анонимного броска
  "source": "notation",             // notation | prefab
  "notation": "4d6kh3+2",           // исходная строка (вариант А)
  "resolved_expression": "1d20kh1+5", // что реально бросили
  "prefab_slug": null,
  "params": {},
  "seed": 12345,
  "result_payload": {
    "schema_version": 1,
    "dicing_version": "0.5.0",
    "result": {                     // dicing RollResult.to_dict()
      "groups": [{"label": "4d6kh3", "sign": 1, "rolls": [6,1,1,6], "kept": [6,6,1], "dropped": [1], "subtotal": 13}],
      "modifier": 2,
      "total": 15
    },
    "extras": null                  // системные добавки префабов: successes/ones/botch для WoD и т.п.
  },
  "created_at": "2026-12-09T12:00:00Z"
}
```

Для `wod.pool`: `result.total` = число успехов, детали в `extras` (семантика `total` определяется префабом и документируется в его описании).

**`GET /api/v1/rolls`** (JWT, только своя история) — см. §8.

**`GET /api/v1/rolls/{id}`** (JWT) — полная запись. Чужая или несуществующая → `404 not-found` (без раскрытия существования).

### 6.3 Префабы (ADR-0002)

| Метод | Путь | Доступ | Назначение |
|---|---|---|---|
| GET | `/api/v1/prefabs?system=&kind=` | публично | системные всем; + свои custom при JWT |
| POST | `/api/v1/prefabs` | JWT | создать custom-префаб → 201 |
| GET | `/api/v1/prefabs/{slug_or_uuid}` | системный — публично; custom — владелец | описание + схема параметров |
| PATCH | `/api/v1/prefabs/{uuid}` | владелец | правка; инкремент `revision` |
| DELETE | `/api/v1/prefabs/{uuid}` | владелец | 204; история сохраняется за счёт снимков |

Поля префаба: `kind: system|custom`, `system: dnd|wod|fate|generic`, `slug` (системные) / `id` UUID (custom), `name`, `description`, `params_schema`, `revision`.

**Системные префабы v1** (кодовый реестр `prefabs/registry.py`, версионируются релизом, без сидирования БД):

| slug | Механика | Параметры |
|---|---|---|
| `dnd.ability-score` | `4d6kh3` | — |
| `dnd.attack` | бросок атаки d20 | `advantage: none|adv|dis` (→ `1d20` / `2d20kh1` / `2d20kl1`), `modifier: int` |
| `wod.pool` | пул d10, подсчёт успехов в service-слое поверх `DicePool.roll_each()` | `dice: int 1..50`, `difficulty: int 2..10 = 6`; `extras`: `successes` (≥ difficulty), `ones`, `botch` (0 успехов и есть единицы). Без exploding |
| `fate.4df` | 4 × `create_dice(-1, 1)` | `modifier: int = 0`; `extras`: `faces` |

**Custom-префабы:** `name`, `template` (`"{count}d6kh{keep}+{mod}"`), объявленные параметры — **только int** с `min`/`max`/`default`.
- Валидация **на записи**: подстановка default и граничных значений + полный parse через `dicing` с лимитами.
- **На броске**: валидация параметров → подстановка только целых чисел (инъекция невозможна по типу) → re-parse с лимитами → бросок.
- Строковой интерполяции произвольных значений нет нигде; шаблон и нотация — VO.

### 6.4 Health

`GET /health/live` — без зависимостей, 200, JSON `{"status":"ok"}`.
`GET /health/ready` — `SELECT 1` к Postgres + `PING` к Redis, таймаут 0.5 с на каждую.
Успех: 200 `{"status":"ok"}`. Деградация: 503 `{"status":"error","failed":["postgres"|"redis"]}`.
Оба ответа — `application/json` (health вне `/api/v1`, problem+json не применяется).

## 7. Идемпотентность (ADR-0003)

- Обязательный `Idempotency-Key` для авторизованного `POST /rolls`; отсутствует/невалиден → `400 invalid-idempotency-key`.
- Таблица `idempotency_keys(user_id, key, request_hash, roll_id NULL, response JSONB NULL, created_at)`, `UNIQUE(user_id, key)`; `request_hash` = SHA-256 канонического JSON тела.
- Тот же ключ + тот же hash → 200 + сохранённый ответ + `Idempotency-Replayed: true`.
- Тот же ключ + другой hash → **409 `idempotency-payload-mismatch`**.
- Гонка: ключ резервируется отдельной транзакцией (нужно наблюдаемое in-flight), аудит и заполнение `response` — одной транзакцией. Unique-конфликт → читаем существующую запись и отдаём её ответ, бросок повторно не выполняется. Запись есть, ответ ещё не заполнен (in-flight) → **409 `idempotency-in-progress`** + `Retry-After`, клиент ретраит.
- Протухший in-flight (краш после резерва) переиспользуется после `IDEMPOTENCY_INFLIGHT_TTL` (60 с), а не висит 24 ч.
- В аудит пишутся **только успешные броски**. Ошибки парсинга/валидации/лимитов ключ не резервируют — исправленный запрос можно повторить с тем же ключом. При 5xx транзакция откатывается, ключ свободен.
- TTL завершённых ключей 24 ч, очистка — периодическая asyncio-задача в lifespan.
- Сам `Idempotency-Key` не логируется.

## 8. История: аудит, курсор, фильтры (ADR-0003, ADR-0006)

**Таблица `rolls`** (append-only: в коде нет UPDATE/DELETE; в БД стоит trigger, запрещающий UPDATE/DELETE):
`id BIGSERIAL PK`, `user_id FK`, `source`, `notation`, `resolved_expression`, `prefab_slug NULL`, `prefab_revision NULL`, `params JSONB`, `seed BIGINT`, `result_payload JSONB`, `created_at`.
Индекс `(user_id, id DESC)`. Снимок префаба (`resolved_expression` + `prefab_slug` + `prefab_revision`) делает историю независимой от правок и удаления префабов.

**Таблица `refresh_tokens`** (нужна для rotation/reuse-detection): `jti UUID PK`, `user_id FK`, `expires_at`, `revoked_at NULL`, `created_at`; индекс `user_id`. В БД хранится `jti` refresh-токена, а не сам токен.

**Версионирование `result_payload`:** `schema_version` внутри payload + `dicing_version`. Additive-изменения — без бампа; ломающее → `schema_version: 2`, старые записи не мигрируются, читатели смотрят на версию. HTTP-контракт версионируется независимо (`/api/v1`).

**`GET /api/v1/rolls`:**
- Курсорная пагинация: `ORDER BY id` в направлении сортировки, курсор = opaque base64url, `limit` default 20 / max 100, ответ `{items, next_cursor}`. Offset нет.
- Фильтры (AND, все опциональны): `source`, `prefab_slug`, `created_from`, `created_to` (ISO 8601 UTC). Отдельных индексов под фильтры в v1 нет — `id` монотонно коррелирует с `created_at`.
- Сортировка: только `sort=-created_at` (default) | `created_at`. Другие поля → 422.
- Курсор содержит fingerprint фильтров+сортировки: курсор с другим набором параметров → `400 invalid-cursor`.

## 9. Кэш и rate limiting (cashews/Redis)

**Кэш — только неизменное/детерминированное:**
- `GET /rolls/{id}` — TTL 1 ч (запись неизменна, инвалидация не нужна).
- Анонимные броски **с явным seed** — ключ = хэш(источник + нотация/префаб + params + seed), TTL 10 мин.
- Броски без seed и историю `GET /rolls` **не кэшируем**.

**Rate limit:**
| Бакет | Лимит | Ключ |
|---|---|---|
| Анонимный `POST /rolls` | 20/мин | IP |
| Авторизованный `POST /rolls` | 120/мин | user_id |
| Чтение | 300/мин | IP или user_id |
| Auth (`register/login/refresh/logout`) | 30/мин | IP |
| Запись префабов (`POST/PATCH/DELETE`) | 30/мин | user_id |

Превышение → `429 rate-limit-exceeded` + `Retry-After`, событие `rate_limited` (WARNING).

**Redis недоступен:** кэш и rate limit — fail-open + `redis_unavailable` (WARNING). Осознанный trade-off (ADR-0005/фиксация в SPEC): защита парсера не ослабевает, т.к. лимиты сложности живут в коде, а не в Redis.

## 10. Prod-readiness

- Graceful shutdown через lifespan: стоп приёма → drain in-flight → закрытие engine/Redis; `stop_grace_period: 10s` в compose.
- pydantic-settings, валидация конфига на старте (fail fast); при `APP_ENV=prod` `JWT_SECRET` обязан быть ≥32 символов и не dev-default.
- Миграции — отдельная команда `alembic upgrade head` при деплое (one-shot в compose), **не** в lifespan.
- CORS выключен по умолчанию; HTTPS — слой прокси.
- Метрики и трейсинг — non-goals v1.

**Ключевые env (12 Factor):** `APP_ENV`, `LOG_FORMAT` (`json|text`, независимая ось), `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`, `JWT_ACCESS_TTL=1800`, `JWT_REFRESH_TTL=1209600`, `IDEMPOTENCY_TTL=86400`, `RATE_LIMIT_*`, `DICE_MAX_*` (значения §5).

## 11. Логирование (ADR-0005, house style: PyBot ADR-0009/0016, sreda ADR-0019)

- structlog; compose/prod — JSON в stdout, ручной `just dev` допускает `text` (`LOG_FORMAT` не зависит от `APP_ENV`).
- Ядро событий (фиксировано, feature/debug-логи его не меняют): `app_started`, `graceful_shutdown`, `request_finished`, `roll_executed`, `idempotency_replayed`, `idempotency_conflict`, `rate_limited`, `redis_unavailable`, `readiness_failed`.
- `request_finished` — ровно одно на запрос: `request_id`, `method`, `path_template`, `status`, `elapsed_ms`, `problem_type?`.
- `roll_executed`: `source`, `prefab_slug?`, `notation_length`, `dice_count`. Сырая нотация не логируется (только длина + хэш) — защита от log injection.
- Не логируются: пароли, токены, `Idempotency-Key`, seed, email и прочие PII. Traceback — только имена функций и номера строк.
- Уровни: клиентские 4xx — INFO; конфликты, 429, auth-отказы — WARNING; 5xx и недоступность зависимостей — ERROR. Каждый problem-ответ даёт один `request_finished` с `problem_type`.

## 12. Тестовая матрица

- **Unit** (без БД/Redis): транслятор исключений, VO нотации/шаблонов, билдеры системных префабов, идемпотентность, лимиты, фильтры/курсор. RNG подменяется через Dishka. Property-тест (hypothesis): один seed → идентичный `result_payload`.
- **Integration** (testcontainers Postgres + Redis, миграции Alembic на контейнер, `httpx.AsyncClient` поверх ASGI): гонка идемпотентности (два параллельных запроса, один ключ → один бросок), 409 на другой payload, in-flight, replay, чужая история/префаб → 404, refresh-rotation и reuse-detection, фильтры+курсор (включая `invalid-cursor`).
- **Contract:** schemathesis `--checks all` против живого OpenAPI, отдельный CI-джоб с поднятым стеком; негативные кейсы по каталогу ошибок.
- Фикстуры/DTO — polyfactory. Покрытие измеряется, фетиша 100% нет.

## 13. Quality gate и CI

`just` — единая точка входа, локально и в CI выполняется одно и то же:

- `just gate` = `ruff format --check` → `ruff check` → `ty check` → `pytest -m "not integration"` (стоп на первой ошибке).
- `just gate-full` = `gate` + integration + schemathesis (нужен Docker).
- pre-commit: ruff format + ruff check; commit-msg — Conventional Commits (commitizen, как в `dicing`); **pre-push — `just gate`**. Второй менеджер хуков (Lefthook) не вводим.
- Ruff: `select = ["ALL"]`, line-length 120, осознанный ignore-список по образцу `dicing`, per-file-ignores для тестов (`S101`, `ANN`, `D`).
- `ty`: строгие правила из `dicing/pyproject.toml` (`unsound-assignment`, `unused-awaitable` и др. = error), `error-on-warning = true`.
- CI-порядок: `just gate` → integration → schemathesis.

## 14. Docker

docker-compose: `app` (uvicorn), `db` (Postgres), `redis`, one-shot `migrate` (`alembic upgrade head`). Локальный canonical runtime — compose с `LOG_FORMAT=json`; `just dev` — ручной debug-path.

## 15. ADR

| № | Решение |
|---|---|
| 0001 | Граница `dicing` и HTTP API: без расширения грамматики, двухслойные лимиты |
| 0002 | Префабы: системный реестр в коде, custom int-шаблоны, VO |
| 0003 | Идемпотентность (`Idempotency-Key` + `request_hash`) и append-only аудит, серверный seed |
| 0004 | Authn/authz: joserfc + argon2 за портами, Bearer access/refresh с rotation, анонимная песочница |
| 0005 | Ошибки RFC 9457 и контракт логирования (house style) |
| 0006 | История: версионирование `result_payload`, курсор, фильтры, сортировка |
| 0007 | Модульный монолит: слои, Dishka, SQLAlchemy 2.x без SQLModel |

## 16. Критерии готовности (Definition of Done)

1. Все эндпоинты §6 реализованы, OpenAPI соответствует SPEC, schemathesis зелёный.
2. `1000000000d6` и строка > 128 символов → 422 `dice-limit-exceeded` без деградации сервиса (есть нагрузочный smoke-тест).
3. Сценарии идемпотентности §7 покрыты integration-тестами, включая реальную гонку.
4. Детерминизм: повторный бросок с тем же seed даёт тот же `result_payload` (property-тест).
5. Все ошибки — `application/problem+json` по каталогу ADR-0005; ни один 4xx/5xx не утекает стектрейсом или введёнными значениями.
6. `just gate` зелёный локально и в CI; pre-push hook вызывает тот же gate.
7. `/health/live` и `/health/ready` работают, включая деградацию БД/Redis; graceful shutdown проверен `docker stop`.
8. README: примеры `curl` (анонимный бросок, регистрация, бросок с идемпотентностью, история с фильтрами), ссылка на `dicing` и ADR.
