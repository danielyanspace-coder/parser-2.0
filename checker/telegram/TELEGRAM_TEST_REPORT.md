# Отчёт о разработке Telegram QA-интерфейса

Реализация закрытого тестового бота, а не коммерческого сервиса с реальными операциями. Шесть кнопок меню, автосоздание тестового аккаунта, HMAC-псевдоним, однократное синтетическое начисление, проверка и резервирование через Store, ограниченный каталог, дубли, идемпотентность сообщения, независимые исходы, ordered report, last4 каталога, предупреждение, редактируемое сообщение, история и детали с пагинацией. Polling, локальная очередь с фоновым sweep. Из ядра добавлен только read-only Store.history. Цена в Store.settings; ограничения времени/пакета в env. Нет прямого SQL в Telegram-слое.

## Проверки

Среда Python 3.12.16; Aiogram 3.34.0 установлен фактически. Команда `python -m compileall -q checker` завершилась успешно. Команда `python -m unittest discover -s checker/tests -v`:

```text
test_abrupt_process_exit (test_core.CoreTests.test_abrupt_process_exit) ... ok
test_account_boundary (test_core.CoreTests.test_account_boundary) ... ok
test_batch_5_one_unavailable (test_core.CoreTests.test_batch_5_one_unavailable) ... ok
test_captcha_disabled (test_core.CoreTests.test_captcha_disabled) ... ok
test_closed_catalogue (test_core.CoreTests.test_closed_catalogue) ... ok
test_concurrent_holds (test_core.CoreTests.test_concurrent_holds) ... ok
test_duplicate_batch (test_core.CoreTests.test_duplicate_batch) ... ok
test_duplicate_credit (test_core.CoreTests.test_duplicate_credit) ... ok
test_duplicate_fixture_rejected (test_core.CoreTests.test_duplicate_fixture_rejected) ... ok
test_exhausted_lease_releases (test_core.CoreTests.test_exhausted_lease_releases) ... ok
test_money_float_rejected (test_core.CoreTests.test_money_float_rejected) ... ok
test_not_external_provider (test_core.CoreTests.test_not_external_provider) ... ok
test_pause (test_core.CoreTests.test_pause) ... ok
test_price_snapshot (test_core.CoreTests.test_price_snapshot) ... ok
test_recovery_restart_and_stale_lease (test_core.CoreTests.test_recovery_restart_and_stale_lease) ... ok
test_stub_and_browser_stub_release (test_core.CoreTests.test_stub_and_browser_stub_release) ... ok
test_timeout_and_exception_release (test_core.CoreTests.test_timeout_and_exception_release) ... ok
test_menu_and_mocked_service (test_telegram.ControllerTests.test_menu_and_mocked_service) ... ok
test_one_progress_and_final_same_message (test_telegram.ControllerTests.test_one_progress_and_final_same_message) ... ok
test_rejected_batch_no_report (test_telegram.ControllerTests.test_rejected_batch_no_report) ... ok
test_timeout_keeps_batch_in_queue (test_telegram.ControllerTests.test_timeout_keeps_batch_in_queue) ... ok
test_access_and_idempotent_account (test_telegram.ServiceTests.test_access_and_idempotent_account) ... ok
test_dynamic_price (test_telegram.ServiceTests.test_dynamic_price) ... ok
test_five_fixture_batch_and_order (test_telegram.ServiceTests.test_five_fixture_batch_and_order) ... ok
test_history_isolation_and_pagination (test_telegram.ServiceTests.test_history_isolation_and_pagination) ... ok
test_message_idempotency (test_telegram.ServiceTests.test_message_idempotency) ... ok
test_normalize_dedup_validation (test_telegram.ServiceTests.test_normalize_dedup_validation) ... ok
test_two_concurrent_batches (test_telegram.ServiceTests.test_two_concurrent_batches) ... ok
test_unavailable_release (test_telegram.ServiceTests.test_unavailable_release) ... ok
test_history_and_detail_callback (test_telegram_transport.TransportTests.test_history_and_detail_callback) ... ok
test_start_check_submit_real_routing (test_telegram_transport.TransportTests.test_start_check_submit_real_routing) ... ok
test_unauthorized_and_group_ignored (test_telegram_transport.TransportTests.test_unauthorized_and_group_ignored) ... ok

----------------------------------------------------------------------
Ran 32 tests in 0.666s

OK
```

32 теста: 17 прежних, 4 новых unit-теста контроллера, 8 интеграционных тестов сервиса, 3 теста маршрутизации Aiogram с fake Bot API. Действительно проверены: пакет из пяти сценариев (4 оплачены тестовыми кредитами, 1 освобождён), одновременные пакеты, UNAVAILABLE, нормализация, дубли, сохранённый порядок, повтор message_id, изоляция истории, пагинация, динамическая цена, отказ неразрешённым пользователям и группам, отправка и редактирование одного progress message, callbacks истории. Независимые исключения и таймауты также тестировались ранее в test_core.

## Не выполнено / ограничения

- Боевой polling с Telegram API не запускался (нет токена); проверен transport на fake session, не live Bot API.
- Бот принимает только фиксированные синтетические значения, ни произвольные реквизиты, ни денежные операции. Вместо $0.20 — динамическая цена в тестовых кредитах. Реальное пополнение не реализовано, кнопка содержит пояснение. Поддержка — инструкция связаться с администратором, который выдал доступ.
- Redis/PostgreSQL, постоянное FSM, гарантированная доставка финального сообщения после сбоя, постоянное хранилище статуса Telegram-сообщений, rate limits production, webhooks, реальные провайдеры отсутствуют. Лимит ожидания ведёт в историю; результаты не удаляются с рестартом. При повторном Telegram обновлении ledger идемпотентен, но возможно повторное сообщение.
- Инструкция локального запуска в README; зависимость закреплена в requirements.txt. Никаких реальных платёжных запросов, CAPTCHA или внешних проверок.
