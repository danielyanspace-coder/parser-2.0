# Checker-2 — закрытые уведомления Telegram и runtime-настройки

## Область

Только существующий синтетический fixture QA (пять фиксированных сценариев, тестовые кредиты). Не добавлены платежи, внешние источники проверок или CAPTCHA. Новый исходящий транспорт передаёт только фиксированные предупреждения и сводные агрегаты в один явно настроенный приватный админский чат. Публичный входящий endpoint не добавлен.

## Включение

В защищённом `checker/stack/.env` задайте:

```dotenv
TELEGRAM_ADMIN_BOT_TOKEN=
TELEGRAM_ADMIN_CHAT_ID=
```

Заполнять только локально: отдельный Telegram-бот, числовой chat ID закрытого чата (личный или группа). Добавьте бота в чат и разрешите отправку сообщений; для личного чата сначала начните диалог с ботом. Токен не коммитить, не передавать через UI и не выводить в логи. Не требуется профиль `telegram` для основного тестового бота: транспорт работает в monitor, не использует polling. Если хотя бы одна переменная отсутствует либо ключ/ID некорректны при создании клиента — локальный журнал без падения. Изменение **секретов окружения** требует пересоздания monitor; настройки из БД перезапуска не требуют.

После обновления кода:

```bash
cd /opt/parser-2.0/checker/stack
bash update.sh             # если тестовый бот не используется
# bash update.sh --telegram  # если включён отдельный fixture-бот
docker compose --env-file .env -f docker-compose.yml ps -a
docker compose --env-file .env -f docker-compose.yml logs --tail=100 monitor
```

Скрипт делает бэкап, затем применяет Alembic upgrade head. В новый checkout после заполнения .env достаточно start.sh. При изменении только транспортных секретов после установки миграции:

```bash
docker compose --env-file .env -f docker-compose.yml up -d --force-recreate --no-deps monitor
```

Admin UI > Уведомления показывает состояние monitor (configured/local/unknown), локальный журнал и числа pending/sending/sent/dead/local/suppressed. Configured не доказывает авторизацию Telegram. Проверка состояния без вывода секретов:

```bash
docker compose --env-file .env -f docker-compose.yml exec -T postgres psql -U fixture -d fixture -c "SELECT state,count(*) FROM notification_outbox GROUP BY state;"
```

При DLQ изучите code/last_error/attempts, не публикуйте содержимое и не повторяйте отправку вслепую. Автоматического replay DLQ нет.

## Outbox

Alembic revision `0006_notification_settings` добавляет `notification_outbox` и `tasks.available_at`, сохраняет прежний outbox задач без изменения его назначения. Новые поля: уникальный dedupe_key, код, уровень, сообщение (до 2000 символов), состояние, число попыток, время следующей попытки, lease/fencing, время создания/завершения, нормализованный код ошибки. Отправка через Aiogram `Bot.send_message` в фиксированный CHAT_ID, без HTML parse mode.

- Monitor записывает включённые уведомления в PostgreSQL и сохраняет локальный Redis-журнал. Без транспорта строка имеет состояние local, не будет автоматически доставлена после настройки ключа.
- Dispatcher забирает готовые записи через FOR UPDATE SKIP LOCKED, фиксирует попытку и lease до сетевого I/O, отправляет вне транзакции. Просроченный lease (60 с) восстанавливается после остановки процесса; старый lease не может завершить новую попытку.
- Ошибка: pending с задержкой min(cap, base × 2^(attempt−1)); TelegramRetryAfter соблюдается даже если превышает локальный cap для одной записи. После N попыток state=dead; N включает исходную попытку. Таймаут отправки 15 секунд; цикл не более одной попытки примерно за три секунды. Не логируются строки исключений, token или chat ID.
- Гарантия **at-least-once**, не exactly-once: если сообщение дошло до Telegram, но подтверждение/запись sent потеряны, оно может быть отправлено повторно. Telegram sendMessage не предоставляет приложению ключ идемпотентности.
- При недоступной БД сохраняется локальный Redis-журнал (при отказе Redis — безопасная строка лога). Включённый транспорт дополнительно держит до 100 отложенных событий в памяти monitor и переносит в outbox при восстановлении PostgreSQL; при рестарте до восстановления буфер теряется. Когда два хранилища недоступны, гарантированной доставки нет. Локальный fallback при неизвестном состоянии БД может содержать предупреждение отключённого типа; отправка через Telegram при этом не обходится, при восстановлении применяется политика БД.
- Ежедневный агрегат с 09:00 UTC, один ключ daily:YYYY-MM-DD в БД; при перезапуске/дублированном monitor не создаётся вторая строка на тот же день. Отчёт охватывает последние 24 часа на момент формирования, не финансовый отчёт. При отсутствии транспорта/БД локальный режим best effort; пропущенный день целиком не восполняется, исторический backfill отсутствует.
- Сохранены 9 базовых типов + retention_error и daily_qa_report (11 переключателей). Отключение блокирует новые записи и переводит ещё не отправленные pending/просроченные sending в suppressed; уже начавшееся сетевое действие не отменяется. Если ключи перестали быть заданы, старые pending остаются в БД до возврата транспорта; новые события local.
- Завершённые sent/local/suppressed очищаются вместе с дневной очисткой по CHECKER_RETENTION_DAYS (минимум 2 дня для dedupe); dead остаются для разбирательства. Требуются наблюдение за размером DLQ и отдельная политика архивации.

## Настройки

Хранятся строками в существующей PostgreSQL settings. GET /admin/api/settings возвращает значения; PATCH принимает частичные изменения и reason. Существующая авторизация, RBAC, CSRF, аудит before→after в той же транзакции; неверные пары min/max отвергаются без частичного применения. Viewer только читает, admin меняет настройки; superadmin сохраняет эксклюзивные права корректировок и аварийной остановки. Все ключи имеют строгие диапазоны.

| Ключ | По умолчанию | Применение |
|---|---:|---|
| credit_min / credit_max | 1 / 100000 | Новые тестовые начисления и положительные ручные корректировки (прежний абсолютный лимит корректировки 100 сохраняется). Приветственные кредиты и идемпотентные повторы не являются новым пополнением |
| per_user_running | 1 | Лимит running-задач на аккаунт (1–2), также действует глобальный max_running ≤ 2 |
| provider_timeout_ms | 2000 | Async timeout вызова только встроенного fixture provider и admin fixture test |
| task_timeout_ms | 30000 | Срок lease задачи; просрочка вызывает recover и retry/settlement |
| captcha_timeout_ms | 10000 | Резервный параметр в БД, UI и аудите; CAPTCHA не подключена, фактического применения нет |
| task_retry_attempts | 3 | Максимум попыток задачи (1–5); после исчерпания UNAVAILABLE и освобождение резерва, dead wake event |
| task_retry_base_ms / task_retry_max_ms | 1000 / 30000 | Экспоненциальная задержка задачи между выдачами, включая восстановление lease |
| notify_retry_attempts | 5 | Максимум попыток Telegram (1–10) |
| notify_retry_base_ms / notify_retry_max_ms | 5000 / 300000 | Экспоненциальная задержка отправки |
| notify_<code> | 1 | Вкл/выкл фиксированного типа, включая ежедневный отчёт |

Пары credit_min ≤ credit_max, provider_timeout_ms ≤ task_timeout_ms, base ≤ max валидируются вместе. Offline invoice lab остаётся отдельной disposable симуляцией фиксированных сумм; никакая реальная платёжная функция не внедрена.

Redis-кэш настроек имеет TTL 2 с; после успешного PATCH generation+DEL атомарно инвалидацируют кэш. Generation защищает от повторной записи устаревшего снимка после инвалидации; при недоступном Redis чтение идёт в PostgreSQL. Критичные admission/claim/retry/notification gates читают PostgreSQL непосредственно, включая при отказе кэша. Новые операции используют новую конфигурацию, уже выданные lease/зарезервированная цена и запущенные отправки не пересчитываются задним числом.

## Фактический тест-отчёт (27.12.2026)

Python 3.12.16; установлены зависимости из stack/requirements.txt, pgserver 0.1.4 и redislite 6.2.912183 в временный локальный каталог. Запускались только одноразовые PostgreSQL/Redis на loopback и mock Telegram API, без реальных токенов.

| Команда | Факт |
|---|---|
| bash checker/stack/run_local_tests.sh | 51 tests, OK, 32.643 s; включая 10 тестов notification и новый тест hot-reload/audit |
| Alembic upgrade/downgrade/upgrade/check (в suite) | No new upgrade operations detected |
| Реальный restart временных PostgreSQL/Redis (runner) | recovered=1, completed=1, hold=0, ledger_mismatches=0 |
| pg_dump/pg_restore (runner) | BACKUP_RESTORE_OK; отдельная disposable БД, проверены ledger, balance, task |
| python -m unittest discover -s checker/tests -v | 32 tests, OK, 1.987 s |
| npm run build (frontend) | TypeScript/Vite успешно |
| npm test (frontend) | 3 passed; включая PATCH чисел и отключение типа уведомления |

Новые тесты: mock send_message (chat ID/текст), отсутствие/некорректность credentials, ошибка outbox и отсутствие секрета в логах, буфер при отказе БД, PG claim/send/ack, exponential retry и TelegramRetryAfter, DLQ после N, восстановление lease/fencing, локальная запись, дневная дедупликация между экземплярами Monitor, блокировка выключенного типа и отмена pending. Новый admin integration test: PATCH, cache invalidation, reject некорректных пар/типов, credit limits, два running одного аккаунта, lease timeout, provider timeout, task retry/release, audit actor и before→after. Старые регрессионные тесты также пройдены.

**Не проверено:** реальные sendMessage, авторизация бота, наличие доступа к реальному чату, реальный Telegram rate limit/сеть. Не предоставлены ключи, сетевые вызовы Telegram не выполнялись. Docker отсутствует — Compose build/up и реальная VPS установка не проверялись. CAPTCHA timeout не исполняется, поскольку внешнего CAPTCHA-коннектора нет. Browser E2E новой формы не запускался; выполнены TypeScript build и Vitest (jsdom). Временные тестовые DB/Redis удалены runner.
