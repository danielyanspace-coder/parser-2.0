# Фактические результаты локальной QA-симуляции инвойсов

Среда Python 3.12.16; PostgreSQL 16.2, Redis 6.2.14 — реальные локальные тестовые серверы; HTTP исключительно MockTransport и ASGITransport. Временный 32-байтовый ключ создаётся для каждого теста, реальных платёжных ключей нет.

## Команды

```sh
python -m compileall -q checker
bash checker/stack/run_local_tests.sh
python -m unittest discover -s checker/tests -v
```

Фактический вывод первого набора (12 новых тестов + 10 предыдущих интеграционных):

```text
/home/agent/.local/lib/python3.12/site-packages/platformdirs/api.py:443: RuntimeDirWarning: XDG_RUNTIME_DIR /home/agent/.local/run has mode 0755, not 0700, falling back to /tmp/runtime-1000
  return Path(self.user_runtime_dir)
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
test_changed_event_id_payload_rejected (test_invoice_lab.InvoiceLabTests.test_changed_event_id_payload_rejected) ... ok
test_complete_wrong_amount_and_overage (test_invoice_lab.InvoiceLabTests.test_complete_wrong_amount_and_overage) ... ok
test_create_idempotent_fixed_amount (test_invoice_lab.InvoiceLabTests.test_create_idempotent_fixed_amount) ... ok
test_expired_no_credit_even_late_complete (test_invoice_lab.InvoiceLabTests.test_expired_no_credit_even_late_complete) ... ok
test_invalid_signature_rejected (test_invoice_lab.InvoiceLabTests.test_invalid_signature_rejected) ... ok
test_lab_guard (test_invoice_lab.InvoiceLabTests.test_lab_guard) ... ok
test_partial_then_poll_complete (test_invoice_lab.InvoiceLabTests.test_partial_then_poll_complete) ... ok
test_reconcile_missing_ledger_entry (test_invoice_lab.InvoiceLabTests.test_reconcile_missing_ledger_entry) ... ok
test_reconciliation_alert_once_no_auto_credit (test_invoice_lab.InvoiceLabTests.test_reconciliation_alert_once_no_auto_credit) ... ok
test_ten_signed_events_one_credit_and_notice (test_invoice_lab.InvoiceLabTests.test_ten_signed_events_one_credit_and_notice) ... ok
test_missing_lab_key (test_invoice_lab.SourceTests.test_missing_lab_key) ... ok
test_mock_http_cannot_call_external (test_invoice_lab.SourceTests.test_mock_http_cannot_call_external) ... ok
No new upgrade operations detected.
test_100_synthetic_jobs (test_stack.StackTests.test_100_synthetic_jobs) ... BENCHMARK completed=100 workers=2 elapsed_s=3.869 tasks_s=25.845 p50_ms=1836 p95_ms=2469 p99_ms=2522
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
Ran 22 tests in 12.100s

OK
NOTICE:  truncate cascades to table "lab_invoices"
NOTICE:  truncate cascades to table "lab_events"
NOTICE:  truncate cascades to table "lab_notices"
TRUNCATE TABLE
UPDATE 2
RESTART_PREPARE hold=20 pending=1
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
RESTART_VERIFY recovered=1 completed=1 hold=0 ledger_mismatches=0 after actual PostgreSQL and Redis restart
```

Прежние 32 SQLite/Aiogram теста:

```text
test_unauthorized_and_group_ignored (test_telegram_transport.TransportTests.test_unauthorized_and_group_ignored) ... ok

----------------------------------------------------------------------
Ran 32 tests in 0.666s

OK
```

Всего 54 пройденных теста в двух наборах. Проверены mock HTTP create/poll, десять конкурентных подписанных событий -> одна запись начисления тестовых единиц, дополнительный event ID -> без повторного начисления, неверная локальная подпись -> 401, изменённый payload того же event ID -> 409, просроченный и поздний complete, частичное состояние (без начисления), правильное дозавершение через polling, неправильная сумма и переполучение, расхождение mock source/ledger и отсутствие автоматической коррекции, локальный notice, отсутствие локального ключа, недоступность внешнего URL, отказ на недиспозабельной БД. Миграции up/down/up и сравнение metadata прошли (`No new upgrade operations detected`). Прежний локальный restart probe PostgreSQL/Redis также прошёл.

## Реальные интеграции

- CryptoBot / Crypto Pay API: **не запускалось (нет ключей)**; интеграция не реализована.
- Heleket: **не запускалось (нет ключей)**; интеграция не реализована.
- Реальные webhook, подпись провайдера, внешние ссылки, денежные зачисления, Telegram notifications: не реализованы и не запускались. Не является тестом официальных протоколов.
- Docker Compose: не запускался (нет Docker). Тесты работали на настоящих локальных серверах, mock HTTP не выходил в сеть.

Это отчёт исключительно о QA-модели, не аттестация платёжного или коммерческого сервиса.
