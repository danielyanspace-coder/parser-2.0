# Фактический отчёт веб-консоли QA

Python 3.12.16; реальные PostgreSQL 16.2 и Redis 6.2.14 в disposable тестовой среде. Node 24.24.0, Vite 6.3.5, Vitest 3.2.4, Python Playwright 1.62.0, Chromium из временного @sparticuz/chromium (пакет только для тестирования, не dependency проекта). Никаких внешних проверок и денежных средств.

## Backend

```sh
python -m compileall -q checker
bash checker/stack/run_local_tests.sh
python -m unittest discover -s checker/tests -v
```

Первый прогон обнаружил PostgreSQL syntax error alias day в dashboard, исправлено `AS "day"`, повторный прогон успешен. Итоговый вывод:

```text
/home/agent/.local/lib/python3.12/site-packages/platformdirs/api.py:443: RuntimeDirWarning: XDG_RUNTIME_DIR /home/agent/.local/run has mode 0755, not 0700, falling back to /tmp/runtime-1000
  return Path(self.user_runtime_dir)
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
test_adjustment_history_export_and_idempotency (test_admin.AdminTests.test_adjustment_history_export_and_idempotency) ... Executing <Task finished name='Task-1' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.377 seconds
ok
test_admin_cannot_adjust_and_disabled_config (test_admin.AdminTests.test_admin_cannot_adjust_and_disabled_config) ... Executing <Task finished name='Task-29' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.376 seconds
ok
test_admin_setting_csrf_origin_cache_and_audit (test_admin.AdminTests.test_admin_setting_csrf_origin_cache_and_audit) ... Executing <Task finished name='Task-44' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.406 seconds
ok
test_login_2fa_and_replay_logout (test_admin.AdminTests.test_login_2fa_and_replay_logout) ... Executing <Task finished name='Task-74' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.393 seconds
ok
test_login_rate_limit (test_admin.AdminTests.test_login_rate_limit) ... Executing <Task finished name='Task-91' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.316 seconds
ok
test_viewer_read_settings_denied_write (test_admin.AdminTests.test_viewer_read_settings_denied_write) ... Executing <Task finished name='Task-121' coro=<AdminTests.asyncSetUp() done, defined at /workspace/scratch/f9172791ab88/checker/stack/tests/test_admin.py:24> result=None created at /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/asyncio/runners.py:100> took 0.332 seconds
ok
test_admin_disabled_by_default (test_admin.AuthUnit.test_admin_disabled_by_default) ... ok
test_password_hash (test_admin.AuthUnit.test_password_hash) ... ok
test_rfc_totp_vector (test_admin.AuthUnit.test_rfc_totp_vector) ... ok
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
test_100_synthetic_jobs (test_stack.StackTests.test_100_synthetic_jobs) ... BENCHMARK completed=100 workers=2 elapsed_s=4.604 tasks_s=21.719 p50_ms=2063 p95_ms=2814 p99_ms=2916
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
Ran 31 tests in 22.284s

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

Прежний SQLite/Aiogram suite:

```text
test_unauthorized_and_group_ignored (test_telegram_transport.TransportTests.test_unauthorized_and_group_ignored) ... ok

----------------------------------------------------------------------
Ran 32 tests in 0.653s

OK
```

63 Python-теста пройдено (31 PG/Redis+unit, 32 SQLite/Aiogram); 9 новых admin тестов (3 unit + 6 integration), 54 предыдущих. Проверены RFC TOTP-вектор, scrypt, fail-closed config, login с 2FA и replay, rate limit, RBAC, CSRF/Origin, logout, headers, dashboard, user list/detail/history, test ledger adjustment и idempotency, finance filter/export, formula injection, settings cache invalidation и audit, статусы provider/CAPTCHA/notifications, fixed-fixture test, migrations up/down/check. Прежний реальный restart probe PG/Redis также прошёл. Полное независимое тестирование безопасности не проводилось.

## Frontend

Команда `cd checker/stack/admin/frontend && npm run build && npm test`. TypeScript + Vite build успешно (`30 modules transformed`, build 1.26s); Vitest:

```text
npm warn Unknown env config "http-proxy". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> checker-fixture-admin@0.1.0 test
> vitest run


 RUN  v3.2.4 /workspace/scratch/f9172791ab88/checker/stack/admin/frontend

 ✓ src/App.test.tsx (2 tests) 238ms

 Test Files  1 passed (1)
      Tests  2 passed (2)
   Start at  21:06:31
   Duration  2.22s (transform 150ms, setup 0ms, collect 363ms, tests 238ms, environment 980ms, prepare 161ms)

```

2 smoke-теста: rendering dashboard с данными, login форма и передача TOTP.

## Playwright: фактически пройден

Системный launcher `/usr/bin/chromium` оказался неполным (нет `/usr/lib/chromium/chromium`). Установлен временный bundled test Chromium через npm, реальный браузер запущен. При первоначальном прогоне локальный HTTP health probe ошибся из-за SOCKS proxy; исправлено `trust_env=False`. Затем locator был неоднозначным (два совпадения); исправлен `exact=True`. Итоговая команда:

```sh
CHECKER_BROWSER_ONLY=1 CHECKER_BROWSER_EXECUTABLE=/tmp/chromium CHECKER_BROWSER_EXTRA_ARGS='["--no-zygote","--single-process","--disable-gpu"]' CHECKER_SCREENSHOT_PATH=/tmp/checker-admin-screen.png bash checker/stack/run_local_tests.sh
```

```text
/home/agent/.local/lib/python3.12/site-packages/platformdirs/api.py:443: RuntimeDirWarning: XDG_RUNTIME_DIR /home/agent/.local/run has mode 0755, not 0700, falling back to /tmp/runtime-1000
  return Path(self.user_runtime_dir)
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
PLAYWRIGHT E2E OK: login + 2FA, dashboard, settings, test adjustment, history, audit, logout
```

Пройдён вход с 2FA, загрузка dashboard, изменение цены с причиной, поиск тестового аккаунта, корректировка test balance, проверка истории, audit и logout. Screenshot desktop 1366px проверен визуально: [dashboard.png](screenshots/dashboard.png). Отдельный tablet visual/E2E test не запускался; CSS breakpoints реализованы.

## Не проверено / не реализовано

Docker CLI отсутствует; Compose YAML разобран (9 сервисов), Dockerfile multi-stage не собирался. Live Telegram/real provider/real payment/CAPTCHA API отсутствуют, не проверены (нет интеграций и ключей). TLS reverse proxy, real production deployment, attacker load, внешний аудит безопасности, многопользовательский public endpoint не проверены. См. README для полного списка ограничений исходного ТЗ.

### Final frontend rerun

After improving idempotent retry of the test balance-adjustment form (same request ID reused when identical input fails), final build, smoke tests and Playwright were repeated:

```text
npm warn Unknown env config "http-proxy". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> checker-fixture-admin@0.1.0 build
> tsc --noEmit && vite build

vite v6.3.5 building for production...
transforming...
✓ 30 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.43 kB │ gzip:  0.30 kB
dist/assets/index-BAD41w5k.css    5.72 kB │ gzip:  1.93 kB
dist/assets/index-ChFBTJap.js   204.69 kB │ gzip: 64.30 kB
✓ built in 1.15s
npm warn Unknown env config "http-proxy". This will stop working in the next major version of npm. See `npm help npmrc` for supported config options.

> checker-fixture-admin@0.1.0 test
> vitest run


 RUN  v3.2.4 /workspace/scratch/f9172791ab88/checker/stack/admin/frontend

 ✓ src/App.test.tsx (2 tests) 244ms

 Test Files  1 passed (1)
      Tests  2 passed (2)
   Start at  21:13:19
   Duration  1.38s (transform 156ms, setup 0ms, collect 328ms, tests 244ms, environment 413ms, prepare 97ms)

/home/agent/.local/lib/python3.12/site-packages/platformdirs/api.py:443: RuntimeDirWarning: XDG_RUNTIME_DIR /home/agent/.local/run has mode 0755, not 0700, falling back to /tmp/runtime-1000
  return Path(self.user_runtime_dir)
127.0.0.1:55439 - no response
127.0.0.1:55439 - accepting connections
PLAYWRIGHT E2E OK: login + 2FA, dashboard, settings, test adjustment, history, audit, logout

```

Мониторинг, privacy, emergency stop/reset, local alerts: новый E2E OK; подробный [SAFETY_REPORT.md](../SAFETY_REPORT.md).
