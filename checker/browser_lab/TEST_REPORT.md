# Фактический отчёт local fixture Playwright

Python 3.12.16; Playwright 1.62.0; локальный bundled Chromium в `/tmp/chromium` (тестовый бинарник ранее был установлен для admin E2E, не включается в репозиторий). Все значения синтетические; сеть для контекста блокируется. Ни CAPTCHA-решений, ни внешних API-запросов.

Команда:

```sh
CHECKER_RUN_BROWSER_FIXTURES=1 CHECKER_FIXTURE_BROWSER_EXECUTABLE=/tmp/chromium python -m unittest discover -s checker/browser_lab/tests -v
```

Первый exploratory прогон в single-process режиме обнаружил ошибку повторного создания BrowserContext (7/8). Второй прогон в обычном режиме успешен; флаг single-process удалён, итоговый повтор:

```text
test_real_browser_all_three_statuses_and_shutdown (test_lab.BrowserTests.test_real_browser_all_three_statuses_and_shutdown) ... FIXTURE fixture-alpha status=OK duration_ms=306
FIXTURE fixture-beta status=RISK duration_ms=195
FIXTURE fixture-gamma status=UNAVAILABLE duration_ms=248
ok
test_real_browser_challenge_timeout_malformed (test_lab.BrowserTests.test_real_browser_challenge_timeout_malformed) ... FIXTURE fault=challenge status=UNAVAILABLE duration_ms=174
FIXTURE fault=timeout status=UNAVAILABLE duration_ms=863
FIXTURE fault=malformed status=UNAVAILABLE duration_ms=244
ok
test_explicit_opt_in (test_lab.GuardTests.test_explicit_opt_in) ... ok
test_challenge_stops_without_submit_or_solving (test_lab.MockTests.test_challenge_stops_without_submit_or_solving) ... ok
test_production_stubs_still_disabled (test_lab.MockTests.test_production_stubs_still_disabled) ... ok
test_reject_unknown_payload_before_browser (test_lab.MockTests.test_reject_unknown_payload_before_browser) ... ok
test_three_contract_statuses_and_block_network (test_lab.MockTests.test_three_contract_statuses_and_block_network) ... ok
test_timeout_and_invalid_result (test_lab.MockTests.test_timeout_and_invalid_result) ... ok

----------------------------------------------------------------------
Ran 8 tests in 4.724s

OK
```

8 тестов: 1 opt-in guard, 5 mock/contract тестов, 2 реальных Chromium теста. Проверены три статуса, маркер challenge с отказом до отправки и без вызова solver, таймаут, malformed output, отклонение неизвестного ввода, вызов abort для mock route, закрытие контекстов и browser, disabled production stubs. Времена выше — один локальный прогон, не метрики production.

Регрессия существующего ядра и Telegram:

```text
test_unauthorized_and_group_ignored (test_telegram_transport.TransportTests.test_unauthorized_and_group_ignored) ... ok

----------------------------------------------------------------------
Ran 32 tests in 0.711s

OK
```

32 прежних SQLite/Aiogram теста пройдены. PostgreSQL/Redis/админка повторно не запускались на данном этапе: код их не менялся.

## Не запускалось

- Реальный RuCaptcha API — не запускалось (нет ключа; промышленный адаптер не реализован). Тесты ошибок официального RuCaptcha HTTP API не добавлены, так как внешней реализации нет.
- Реальный BrowserProvider / внешний сайт — не запускался (нет интеграции). Пул, прокси, fingerprint, внешний rate limiting/circuit breaker, provider_config отсутствуют. Тесты фиксированной локальной страницы не доказывают работу с внешним провайдером.

Документ описывает локальную проверку интерфейса и fail-closed поведения, не готовность промышленной системы.
