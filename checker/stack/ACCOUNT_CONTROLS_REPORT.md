# Ограничения аккаунтов и настройки закрытого QA-стенда

Область изменений: пять синтетических fixture-ID, существующие тестовые кредиты и закрытая административная консоль. Внешние провайдеры, реальные платежи и CAPTCHA остаются отключены; allowlist и верхние границы не расширены.

## Реализовано
- Alembic 0005: `accounts.blocked` (false по умолчанию), `accounts.batch_limit` (nullable, 1–5); settings maintenance, max_batch (1–5), max_running (1–2).
- `PGStore.submit` проверяет блокировку и глобальные/индивидуальные ограничения внутри существующей транзакции до резерва. Повтор существующего request key возвращает ранее принятый пакет; блокировка не прерывает уже принятые задачи. История и остаток не блокируются.
- `PGStore.claim` ограничивает число running в пределах 1–2; сохраняется прежний потолок 1 на аккаунт. Снижение глобального потолка не отменяет running, а приостанавливает следующие claim, пока число running не снизится.
- Maintenance прекращает приём новых пакетов, но не мешает завершению ранее принятых; pause и emergency сохраняют прежнюю семантику.
- `PATCH /admin/api/users/{account}/controls`: admin/superadmin, CSRF, обязательная причина; блокировка/разблокировка и индивидуальный предел размера пакета (null = наследовать общий, иначе 1–5). Изменение и запись аудита в одной транзакции. Не хранит дополнительные идентификаторы.
- `GET /admin/api/users/{account}?ledger_page=...&history_page=...`: отдельная пагинация 50 операций и 5 пакетов за страницу, до 1000 страниц индекса включительно. Настоящие результаты только из текущего аккаунта; просроченные пакеты, удалённые TTL, не восстанавливаются. Offset-пагинация может сместиться при новых вставках.
- `PATCH /admin/api/settings`: новые поля maintenance/max_batch/max_running, существующая RBAC/CSRF, в одной PG транзакции с аудитом старого и нового значения для каждого поля. После commit Redis settings invalidation. Приём/claim проверяют DB напрямую, чтобы масштаб или ограничения не зависели от 2-секундного TTL кэша. При гонке Redis может временно отдать старое отображение; авторитетные ограничения не ослабляются.
- React: управление ограничениями аккаунта, причина, статус блокировки, независимые кнопки истории, новые поля settings.
- `run_local_tests.sh`: проба pg_dump/pg_restore с одноразовой loopback DB и новым checker_restore_test (не боевой backup). Проверяет восстановленный аккаунт, balance, ledger и завершённый fixture. Временный архив удаляется вместе со стендом.

## Что не реализовано и почему
- Полный production-deploy (отдельные Dockerfile, публичный Nginx/TLS, VPS, cron, рабочие start/stop/update/backup scripts) не выполнен. Не разворачиваем этот закрытый стенд как публичный сервис. В окружении docker, podman и nginx отсутствуют; compose up не запускался. Проба backup/restore проверяет только одноразовую БД, не production backup policy.
- Реальный Telegram-транспорт предупреждений, отдельный transport outbox/retry/DLQ, TELEGRAM_ADMIN_CHAT_ID/BOT_TOKEN: не подключены. Сохраняются существующие локальный Redis-журнал, ежедневный отчёт, mock sink и лог-fallback. Реальный Telegram API не запускался. Гарантированная доставка внешнему получателю не заявляется.
- min/max денежных пополнений, внешние provider/task/CAPTCHA таймауты и retry-конфигурация, полное управление типами уведомлений не добавлены. Внешние интеграции отсутствуют; тестовое поведение не подменяется фиктивными полями конфигурации. Per-user concurrency остаётся равной 1; индивидуальный лимит — только размер пакета.
- Поиск по реальным TG ID и username не добавлен: хранение дополнительных Telegram-идентификаторов не расширено, остаётся поиск по существующим псевдонимам. Нет поиска по реальным пользовательским данным.
- Административные изменения аудируются; каждое чтение страниц не записывается отдельным событием. Полная пагинация ограничена индексом 0–1000, не бесконечная. Не проведён независимый пентест и production-load тест.

## Фактические проверки 26.12.2026
- `CHECKER_RUN_BROWSER=1 CHECKER_BROWSER_EXECUTABLE=/tmp/chromium CHECKER_BROWSER_EXTRA_ARGS='["--no-zygote","--single-process","--disable-gpu"]' bash checker/stack/run_local_tests.sh`: 40 tests in 28.963s, OK; 43.073s wall включая запуск/перезапуск, backup/restore и E2E. PostgreSQL 16.2, Redis 6.2.14. Alembic upgrade/downgrade/upgrade/check: No new upgrade operations detected.
- Сценарии: RBAC запрет viewer; блокировка; повтор принятого ключа; завершение ранее принятого; снятие блокировки; индивидуальный лимит; обе страницы истории; аудит; maintenance; кэш после изменения; предел running; отклонение увеличения сверх QA-потолка.
- `RESTART_VERIFY recovered=1 completed=1 hold=0 ledger_mismatches=0 after actual PostgreSQL and Redis restart`.
- `BACKUP_RESTORE_OK fixture ledger, balance, task verified in separate disposable database`. Настоящие pg_dump custom-format и pg_restore, проверен восстановленный ledger; не cron/боевой backup.
- `PLAYWRIGHT E2E OK: login + 2FA, dashboard, settings, account suspension/release, test adjustment, history, audit, emergency stop/reset, local notifications, logout`.
- `python -m unittest discover -s checker/tests -v`: 32 tests in 0.723s, OK.
- `cd checker/stack/admin/frontend && npm run build && npm test`: build OK (6.015s wall), 2 tests passed (1.90s runner, 2.906s wall).
- `bash -n checker/stack/run_local_tests.sh`, compileall stack: OK.
- Повторный локальный benchmark: 100 completed, 2 workers, 5.056s, 19.778 tasks/s, p50 2357ms, p95 3264ms, p99 3342ms; синтетический workload, не внешний provider.
