# Фактический отчёт PostgreSQL / Redis

Дата: 26.12.2026. Только синтетическая QA-симуляция, без внешнего источника, реальных пользователей для проверок или денежных средств. Python 3.12.16, SQLAlchemy 2.1.10, Alembic 1.20.1, asyncpg 0.32.0, redis-py 7.4.1. PostgreSQL 16.2 и Redis 6.2.14 — реальные локальные тестовые серверы (бинарники из pgserver и redislite). Сначала запуск через Unix socket оказался недоступен из-за PermissionError; запуск TCP loopback в едином процессе-раннере успешен.

## Команды и результаты

```sh
python -m compileall -q checker
python -m unittest discover -s checker/tests -v
bash checker/stack/run_local_tests.sh
```

Существующий SQLite/Telegram suite: `Ran 32 tests in 0.671s` / `OK`. Импорт FastAPI успешен, маршруты `/health`, `/metrics`. Миграции upgrade/downgrade/upgrade + Alembic check реально выполнены на тестовой БД. Ниже финальный вывод интеграционного прогона:

```text
/home/agent/.local/lib/python3.12/site-packages/platformdirs/api.py:443: RuntimeDirWarning: XDG_RUNTIME_DIR /home/agent/.local/run has mode 0755, not 0700, falling back to /tmp/runtime-1000
  return Path(self.user_runtime_dir)
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
No new upgrade operations detected.
test_100_synthetic_jobs (test_stack.StackTests.test_100_synthetic_jobs) ... BENCHMARK completed=100 workers=2 elapsed_s=4.212 tasks_s=23.743 p50_ms=1986 p95_ms=2609 p99_ms=2643
ok
test_concurrent_holds (test_stack.StackTests.test_concurrent_holds) ... ok
test_crash_reclaim_and_restart (test_stack.StackTests.test_crash_reclaim_and_restart) ... ok
test_graceful_stop (test_stack.StackTests.test_graceful_stop) ... ok
test_migrations_and_ledger_success (test_stack.StackTests.test_migrations_and_ledger_success) ... ok
test_outbox_duplicate_after_redis_publish_failure (test_stack.StackTests.test_outbox_duplicate_after_redis_publish_failure) ... ok
test_pg_bot_service_contract (test_stack.StackTests.test_pg_bot_service_contract) ... ok
test_rate_settings_cache (test_stack.StackTests.test_rate_settings_cache) ... ok
test_retry_dead_and_release (test_stack.StackTests.test_retry_dead_and_release) ... ok
test_round_robin_cap (test_stack.StackTests.test_round_robin_cap) ... ok

----------------------------------------------------------------------
Ran 10 tests in 11.074s

OK
TRUNCATE TABLE
UPDATE 2
RESTART_PREPARE hold=20 pending=1
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
RESTART_VERIFY recovered=1 completed=1 hold=0 ledger_mismatches=0 after actual PostgreSQL and Redis restart
```

10 интеграционных тестов: миграции, конкурентные hold, idempotency через PG service, ACK, retry, dead-letter, recovery после реального `os._exit(17)` дочернего процесса, XAUTOCLAIM, раздельный перезапуск PGStore/engine, round-robin и per-user cap, graceful stop, Redis rate limit, cache hot reload, outbox при неопределённом результате публикации, capacity 100, нагрузочный прогон. Отдельный probe после suite действительно остановил и перезапустил PostgreSQL и Redis. Redis запускался без persistence для проверки восстановления из PG; Compose AOF не проверялся. Ledger и резервы после benchmark и restart сверены, расхождений 0.

## Нагрузка

| Параметр | Фактический последний прогон |
|---|---:|
| Конкурентно подано синтетических задач | 100 |
| Завершено | 100 |
| Async workers | 2 |
| Общее время подачи + обработки, включая завершение воркеров | 4.212 s |
| Throughput | 23.743 задач/s |
| p50 acceptance-to-finish | 1986 ms |
| p95 acceptance-to-finish | 2609 ms |
| p99 acceptance-to-finish | 2643 ms |

Две предыдущие итерации во время разработки: 23.659 и 28.010 задач/s, не усреднялись с финальной. Отдельные 100 аккаунтов заранее засеяны искусственными credits вне таймера. Одновременная подача через asyncio.gather, затем два async-воркера. Перцентили nearest-rank по PostgreSQL timestamps `tasks.finished-batches.created`, включая ожидание; не задержка отдельного провайдера и не от начала HTTP-запроса. 100 параллельных внешних вызовов не выполнялись. Единственный финальный замер не гарантирует SLA. Реальный VPS не проверялся.

## Не запускалось

- Docker Compose: Docker CLI/daemon отсутствуют. YAML разобран PyYAML; список 9 сервисов подтверждён, но Compose runtime и образ не проверены.
- Live Telegram polling: токен не предоставлен. Прежние Aiogram transport tests с fake session пройдены, новый PG-адаптер протестирован интеграционно.
- Redis 7 и PostgreSQL 16 Docker images, перезапуск Docker, backup/restore, production TLS/auth/monitoring: не тестировались. Тестовые реальные локальные серверы версий 16.2/6.2.14 не равнозначны Compose runtime.
- Внешний провайдер и реальные платежи отсутствуют. Весь модуль остаётся ограниченным фиксированными fixture-ID и искусственными кредитами.

### Мониторинг и защита (26.12.2026)

38 stack tests OK, 32 core/bot tests OK, 2 frontend smoke tests OK, Playwright E2E OK; подробные команды, замеры, повтор целевого unit и ограничения — [SAFETY_REPORT.md](SAFETY_REPORT.md).

### Ограничительные настройки QA и аккаунты

Добавлены блокировка/разблокировка, ограничение размера пакета, maintenance, ограничение running (не более 2), пагинация и аудит. Проверка восстановления disposable DB через pg_dump/pg_restore. 40 backend, 32 core, 2 frontend tests OK, Playwright E2E OK. [Отчёт и ограничения](ACCOUNT_CONTROLS_REPORT.md).

## Внешние платёжные адаптеры

Новый отдельный отчёт: [payments/TEST_REPORT.md](payments/TEST_REPORT.md). Реальные API не запускались (нет ключей).
