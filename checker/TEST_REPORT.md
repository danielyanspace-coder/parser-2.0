# Фактические результаты тестов

Среда: Linux, Python 3.12.16; SQLite; тестовые fixture-ID, без сети. Docker и pytest не установлены. Использован стандартный unittest.

Команды:

```text
python -m compileall -q checker
python -m unittest discover -s checker/tests -v
Ran 17 tests in 0.251s
OK
python -m checker.benchmark
```

Тесты покрывают изоляцию аккаунтов, запрет произвольного ввода, дубли, конкурентные резервы/кредиты, снимок цены, pause, аренды, реальное аварийное завершение дочернего процесса, истечение попыток, timeout, исключение, заглушки, отключённую CAPTCHA. CLI mock и stub были запущены: 5/5 завершены; в mock расход 80 тестовых единиц, stub расход 0, сверка без расхождений.

## Замер локальной симуляции

100 задач поданы конкурентно от 100 синтетических аккаунтов, выполнение восемью локальными воркерами. Начальное начисление кредитов не входит в интервал. Измерена задержка приёма отдельной задачи, а не end-to-end каждого результата.

```json
{
  "synthetic_submissions": 100,
  "local_workers": 8,
  "completed": 100,
  "submit_ms": {
    "p50": 36.983,
    "p95": 81.002,
    "p99": 105.162
  },
  "submit_wall_ms": 116.201,
  "drain_wall_ms": 155.63,
  "total_wall_ms": 271.831,
  "throughput_tasks_s": 367.876,
  "audit": {
    "ledger_mismatches": 0,
    "hold_mismatches": 0
  }
}
```

Это единичный локальный замер, не доказательство производительности production-системы. 100 одновременных внешних запросов не проверялись. p50/p95/p99 end-to-end не измерялись.

## Не запускались

Telegram/React/PostgreSQL/Redis/ARQ/Docker/Nginx/e2e UI — отсутствует реализация или среда. Реальные Crypto Pay/Heleket/RuCaptcha/внешний провайдер — отсутствуют интеграции и ключи; намеренно отключены. BrowserProvider на HTML с CAPTCHA не реализован. Проверка боевой инфраструктуры и нагрузка на VPS не запускались.

## Дополнение: интеграционный PostgreSQL/Redis стек

Фактические результаты новой реализации и замеры в [stack/TEST_REPORT.md](stack/TEST_REPORT.md): 10 интеграционных тестов на реальных локальных PostgreSQL/Redis, 32 ранее существующих теста, отдельный успешный probe реального рестарта обоих серверов. Docker Compose не запускался (Docker отсутствует).

## Локальная QA-симуляция инвойсов

[stack/invoice_lab/TEST_REPORT.md](stack/invoice_lab/TEST_REPORT.md): 12 новых проверок mock HTTP + disposable PostgreSQL; ранее существующие 10 PG/Redis и 32 SQLite/Aiogram теста прошли. Реальные CryptoBot/Heleket не реализованы, не запускались (нет ключей). В рабочее приложение новые денежные маршруты не добавлены.

## QA веб-консоль

[stack/admin/TEST_REPORT.md](stack/admin/TEST_REPORT.md): 63 Python tests, 2 Vitest smoke, TypeScript/Vite build и реальный Playwright E2E прошли. Compose не запускался.

## Local Playwright fixture tests

[browser_lab/TEST_REPORT.md](browser_lab/TEST_REPORT.md): 8 новых тестов (2 реальные Chromium), 32 прежних SQLite/Aiogram пройдены. Внешний провайдер/CAPTCHA API не реализованы и не запускались. PG/Redis/админка не менялись на этом этапе.

### Мониторинг и защита (26.12.2026)

38 stack tests OK, 32 core/bot tests OK, 2 frontend smoke tests OK, Playwright E2E OK; подробные команды, замеры, повтор целевого unit и ограничения — [SAFETY_REPORT.md](stack/SAFETY_REPORT.md).

### Ограничительные настройки QA и аккаунты

Добавлены блокировка/разблокировка, ограничение размера пакета, maintenance, ограничение running (не более 2), пагинация и аудит. Проверка восстановления disposable DB через pg_dump/pg_restore. 40 backend, 32 core, 2 frontend tests OK, Playwright E2E OK. [Отчёт и ограничения](stack/ACCOUNT_CONTROLS_REPORT.md).
