# ADR 0005: Ошибки RFC 9457 и контракт логирования (house style)

## Статус: Accepted

## Контекст

Исключения `dicing` разнородны (`LarkError`, `ValueError`-наследники, `TypeError` для программных ошибок), общего базового доменного исключения в 0.4.0 нет. Контракт требует RFC 9457, а ревьюеру — предсказуемые логи. В других проектах автора уже выработан house style: PyBot ADR-0009 (минимальное ядро событий, запрет PII), PyBot ADR-0016 (`LOG_FORMAT` — независимая ось), sreda ADR-0019 (URN-типы, `request_id`/`instance`, один `request_finished` с `problem_type`). Переиспользование этих решений важнее локального изобретения.

## Решение

Принято решение: единый каталог ошибок **`application/problem+json`** с URN `urn:dice:error:<slug>`, трансляция исключений `dicing` в иерархию **`AppError` в одном месте** на границе сервиса, один exception handler; логирование structlog с **фиксированным ядром событий** по house style.

### Детали реализации

1. Поля problem details: `type`, `title`, `status`, `detail` (публичный текст без введённых значений и диагностики БД), `request_id`, `instance: urn:uuid:<request_id>`; расширения — только по каталогу (SPEC §4, таблица ниже).
2. Каталог (статусы и слаги):

| Источник | HTTP | slug | Расширения/заголовки |
|---|---|---|---|
| Повреждённое JSON-тело | 400 | `malformed-request` | — |
| Отсутствует/невалиден `Idempotency-Key` | 400 | `invalid-idempotency-key` | — |
| Курсор не соответствует фильтрам | 400 | `invalid-cursor` | — |
| Нет/просрочен access | 401 | `authentication-required` / `token-expired` | `WWW-Authenticate` |
| Неверные креды / refresh | 401 | `invalid-credentials` / `invalid-refresh-token` / `refresh-token-reused` | — |
| Ресурс отсутствует или чужой | 404 | `not-found` | — |
| Метод запрещён | 405 | `method-not-allowed` | `Allow` |
| Ключ + другой `request_hash` | 409 | `idempotency-payload-mismatch` | — |
| In-flight идемпотентность | 409 | `idempotency-in-progress` | `Retry-After` |
| Email занят | 409 | `email-already-exists` | — |
| `LarkError`/`UnexpectedInput` | 422 | `dice-notation-invalid` | `position` (если есть) |
| `DiceInvalidSidesError`, `DiceInvalidAmountError`, `ValueError` парсера | 422 | `dice-expression-invalid` | — |
| `DiceLimitError` + лимиты API | 422 | `dice-limit-exceeded` | `limit`, `actual` |
| `RequestValidationError` | 422 | `validation-failed` | `errors: [{loc, msg, code}]`, `loc` от части запроса (`["body", ...]`) |
| Rate limit | 429 | `rate-limit-exceeded` | `Retry-After` |
| Непредвиденное | 500 | `internal-error` | `detail` без внутренностей, стек только в лог |
| Зависимость недоступна | 503 | `service-unavailable` | `Retry-After` |

3. structlog: JSON в compose/prod, `text` допускается в ручном `just dev`; `LOG_FORMAT` не зависит от `APP_ENV`.
4. Ядро событий: `app_started`, `graceful_shutdown`, `request_finished` (одно на запрос: `request_id`, `method`, `path_template`, `status`, `elapsed_ms`, `problem_type?`), `roll_executed`, `idempotency_replayed`, `idempotency_conflict`, `rate_limited`, `redis_unavailable`, `readiness_failed`.
5. Не логируются: пароли, токены, `Idempotency-Key`, seed, email, сырая нотация (только `notation_length` + хэш). Traceback — имена функций и номера строк.
6. Уровни: клиентские 4xx — INFO; конфликты/429/auth-отказы — WARNING; 5xx и недоступность зависимостей — ERROR.
7. Redis недоступен: кэш и rate limit fail-open + `redis_unavailable` (WARNING); лимиты парсера от этого не зависят.

## Альтернативы

* **Оставить стандартные ответы FastAPI (`{"detail": ...}`):**
  * *Плюсы:* ноль кода.
  * *Минусы:* нет стабильных машиночитаемых типов, слабая витрина контракта, несоответствие цели проекта.

* **Маппить исключения `dicing` напрямую в роутерах:**
  * *Плюсы:* меньше слоёв.
  * *Минусы:* размазывание трансляции по эндпоинтам, рассинхрон каталога; `TypeError` программных ошибок рискует утечь как 422 вместо 500.

* **Свой формат логов вместо house style:**
  * *Плюсы:* можно заточить под API.
  * *Минусы:* фрагментация между проектами, повторное изобретение уже принятых решений.

## Последствия

### Положительные

* [+] Клиент различает ошибки по `type`; поддержка идёт по `request_id`.
* [+] Один каталог = основа schemathesis-проверок и негативных тестов.
* [+] Логи предсказуемы между проектами автора, онбординг ревьюера дешевле.

### Отрицательные

* [-] Каталог нужно поддерживать синхронно с OpenAPI и тестами.
* [-] Ядро событий ограничивает свободу feature-логов.

## Ссылки

* SPEC §4, §9, §11; ADR-0001, ADR-0003 (источники ошибок)
* PyBot ADR-0009, ADR-0016; sreda ADR-0018, ADR-0019; RFC 9457 §3
