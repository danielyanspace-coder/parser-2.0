# PostgreSQL + Redis fixture integration lab

> Новое: [закрытый Telegram-транспорт и runtime-настройки](NOTIFICATIONS_AND_SETTINGS.md) — миграция, конфигурация, ограничения и фактический тест-отчёт.

> **Текущая конфигурация VPS:** см. [инструкцию DEPLOYMENT.md](../DEPLOYMENT.md). `docker-compose.yml` является основным файлом, `compose.yml` — совместимая ссылка. Nginx доступен только на loopback:8443 через SSH-туннель, `/admin-ui/` обслуживается отдельным frontend. Старые описания Compose и результаты тестирования ниже относятся к предыдущей конфигурации; Docker-сборка новой не проверялась.

This is the same closed synthetic QA application, **not a public production service**. PostgreSQL constrains acceptable fixtures to the five built-in IDs; accounts remain test-only, balances are non-monetary. Telegram mode retains the existing maximum of ten explicitly allowlisted testers; no external provider, payments, CAPTCHA, arbitrary data or public API have been added. SQLite version remains for backwards-compatible local demonstrations. No transfer of existing SQLite balances/history is performed.

## Implementation

- `models.py`: SQLAlchemy 2 Core typed model metadata. `migrations/versions/0001_fixtures.py`: explicit Alembic DDL (accounts, batches, tasks, ledger, settings, outbox, sequence, constraints, indexes). Async asyncpg pooling: 10 base connections + 5 overflow, pre-ping.
- `db.py`: admission and hold within a single PostgreSQL transaction, serialize competing submissions, integer test credits, idempotency, ledger reconciliation, queue cap 100. Per-user claim cap 1, round-robin using global monotonically increasing dispatch sequence, task lease fencing. Retry max three attempts, then terminal UNAVAILABLE/release and dead-letter outbox event. Normal UNAVAILABLE is not retried. Price snapshot read directly from DB at submit; account-scoped result and history.
- `streams.py`: PostgreSQL outbox written atomically with the reservation. Separate worker relays events into Redis Stream; acknowledges and removes processed wake events. Consumer group, XAUTOCLAIM abandoned pending events, at-least-once delivery. A Redis wake event is not the authoritative task assignment; PostgreSQL fair selection chooses a fixture and polls on idle to recover dropped notifications. No task can be charged twice due to duplicate notification. Two async workers in the fixture worker process. Redis DLQ contains only IDs; durable terminal records remain in DB. Simple per-worker breaker on three exceptions, one-second cooldown. Graceful shutdown drains in-flight action; abrupt stop recovered by lease expiration. Redis outages cause worker process failure; compose restart policy restarts it. Redis streams are not a source of financial truth.
- `settings.py`: Redis atomic fixed-window per-user (bot submission) and per-IP (internal API) limit; settings lookups cached for two seconds; update helper invalidates cache. Direct DB changes become visible to display after TTL; acceptance always reads DB. No public admin update endpoint. IP is directly observed connection peer, no trusted forwarded headers.
- `service.py`: PG implementation of private Telegram controller service interface; uses no SQLite. `runtime.py`: separate bot (optional) and fixture worker processes; existing Telegram allowlist and fixed catalogue preserved.
- `api.py`: FastAPI skeleton with internal `/health` and `/metrics`; no admin operations or public ports. Metrics count queued/running/done, unavailable, retries, DLQ and task latency percentiles from DB; Redis group pending/stream size. Error counters are test events, not a time-series monitoring stack.

## Docker Compose (private integration environment only)

Docker was **not present** in the execution environment; only YAML parsing and tests against local real PostgreSQL/Redis binaries were performed. From repository root, copy example env locally; use a random hex PostgreSQL password, not a real credential committed to Git. `--env-file` is required with these commands:

```sh
cp checker/stack/.env.example checker/stack/.env
chmod 600 checker/stack/.env
# Fill CHECKER_PG_PASSWORD, e.g. generated using: python -c 'import secrets; print(secrets.token_hex(24))'
docker compose --env-file checker/stack/.env -f checker/stack/compose.yml config
docker compose --env-file checker/stack/.env -f checker/stack/compose.yml up -d --build postgres redis migrate worker api
```

Optional Telegram profile requires the same test bot configuration as [the SQLite bot](../telegram/README.md), no real payments. Do not run that bot simultaneously with this profile using the same token. For the disposable database profile:

```sh
docker compose --env-file checker/stack/.env -f checker/stack/compose.yml --profile test run --rm tests
```

The tests explicitly require the database named `checker_test` and CHECKER_RUN_DESTRUCTIVE_TESTS=1 because they migrate down/up and truncate tables. Never point them at a database containing wanted data. No service publishes a host port. No external API or provider is wired.

## Local integration test alternative (Linux)

Python 3.12.16 used in this environment. With the locked stack requirements and dev-only wheel binaries `pgserver==0.1.4` and `redislite==6.2.912183`:

```sh
python -m pip install -r checker/stack/requirements.txt pgserver==0.1.4 redislite==6.2.912183
bash checker/stack/run_local_tests.sh
```

Runner creates temporary PostgreSQL 16.2 and Redis 6.2.14 loopback servers, runs migrations + tests, performs actual restart of both processes in a separate probe and removes temporary storage. Ports 55439/56389 must be free. These wheel binaries are only for test, not the Compose images or recommended production installations.

## Known limitations

This stack is explicitly constrained to fixture QA, not hardened for public production. There is no real provider, production data migration, true public admin, payment integration, public infrastructure monitoring/alerts, TLS/secret rotation/backups, HA, distributed global breaker, long-term outbox cleanup or DLQ replay UI. Compose and live Telegram polling were not exercised. Redis local test restarted with persistence disabled to verify DB-authoritative recovery; Compose AOF behavior was not verified. Global admission and claim locks deliberately limit throughput. Task latency is DB acceptance-to-finish; the load submits 100 synthetic jobs then uses 2 local async workers, not 100 simultaneous calls to an external provider. Pending jobs survive outages through PostgreSQL; final bot message recovery is still via history. No arbitrary payloads accepted.

### Offline invoice-state QA

[invoice_lab/README.md](invoice_lab/README.md) — локальная проверка инвойсоподобных состояний, повторов и сверки на disposable `checker_test`, с MockTransport и тестовыми единицами. Не используется ботом, рабочим API или воркерами; реальные платёжные интеграции отсутствуют.

### Закрытая веб-консоль

[admin/README.md](admin/README.md) — React/TS/Vite + FastAPI для QA-ядра, TOTP/RBAC, настройки, тестовый ledger и аудит. Реальные интеграции отсутствуют. [Фактические тесты](admin/TEST_REPORT.md), включая браузерный E2E.

### Мониторинг и privacy

[SAFETY_REPORT.md](SAFETY_REPORT.md) — локальные alerts, heartbeat, метрики, TTL, маскирование и аварийная остановка QA-очереди.

### Ограничительные настройки QA и аккаунты

Добавлены блокировка/разблокировка, ограничение размера пакета, maintenance, ограничение running (не более 2), пагинация и аудит. Проверка восстановления disposable DB через pg_dump/pg_restore. 40 backend, 32 core, 2 frontend tests OK, Playwright E2E OK. [Отчёт и ограничения](ACCOUNT_CONTROLS_REPORT.md).


## Внешние платежные адаптеры

Опциональный изолированный merchant-модуль: [payments/README.md](payments/README.md). Не связан с QA-балансом; по умолчанию отключён.
