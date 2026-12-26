# Checker — закрытая веб-консоль QA

Панель предназначена **только для существующего fixture-only ядра**. Не содержит подключений к внешним источникам, реальных платежей, банковских реквизитов или CAPTCHA. Данные и единицы ledger синтетические. Доступ отключён по умолчанию, если отсутствует `CHECKER_ADMIN_USERS_JSON`.

## Интерфейс

React 19 + TypeScript + Vite. Восьмираздельное меню, адаптивная раскладка desktop/tablet, светлая рабочая область, тёмная навигация. [Скриншот dashboard из Playwright](screenshots/dashboard.png) показывает настоящий тестовый аккаунт и задачу на disposable DB, не случайные демонстрационные цифры. Пустые или неизвестные метрики не подменяются нулями/прогнозами.

- **Обзор:** число тестовых аккаунтов, новые/активные (новые определяются по первой записи ledger; активные — по пакетам за 24 часа), все/успешные/UNAVAILABLE задачи, глубина PG-очереди, pending/dead-letter Redis, средняя задержка и p50/p95/p99, расходы тестовых кредитов, динамика задач за 7 дней UTC, состояние PG/Redis. Heartbeat воркеров отсутствует и явно помечен как неизвестный.
- **Пользователи:** поиск только по псевдонимному `test-` идентификатору, профиль, available/held, 50 недавних операций, недавние пакеты, корректировка искусственных кредитов на ±100 с обязательной причиной (superadmin). TG ID/username в текущем ядре не хранятся и не восстанавливаются.
- **Финансы:** тестовый ledger с фильтрами и пагинацией, сверка сумм, CSV до 5000 строк с защитой от распространённой spreadsheet formula injection. Денежных инвойсов, выручки, возвратов, прибыли, внешних расходов нет.
- **Настройки:** цены и pause/kill switch существующего fixture ядра. Изменение и запись аудита атомарны в PG; затем Redis cache invalidation; accepted task price snapshot сохраняется. Остальные не поддерживаемые ядром параметры не создаются фиктивно.
- **Провайдер:** текущий режим stub/mock и запуск фиксированного синтетического теста с причиной. Нет URL, селекторов, прокси, UA, browser-конфигурации или реального подключения.
- **CAPTCHA / Уведомления:** статус отключено/не подключено; нет вымышленных показателей и внешних вызовов.
- **Аудит:** входы/выходы/отказы аутентификации, изменения цены/паузы (old/new), корректировки, тест провайдера и CSV-экспорт; actor, role, target, reason, IP, outcome, timestamp. Не считается аудитом всех read-only запросов и всех отклонений доступа.

## Auth / RBAC

Роли: viewer — чтение основных разделов; admin — плюс настройки, локальный тест провайдера, CSV, аудит; superadmin — плюс корректировки test credits. Пароли хешируются scrypt (N=32768, r=8, p=3, случайная соль); TOTP HMAC-SHA1 RFC 6238, шаг 30 с, окно ±1, одноразовое использование шага через Redis SET NX. Непрозрачные серверные Redis-сессии с TTL 1 ч, HttpOnly/SameSite Strict cookie и Secure по умолчанию; CSRF header + Origin для mutations. Per-IP (12/мин) и per-name (5/мин) login limit. SQL параметры, React escaping, CSP, no-store, DENY framing, nosniff. IP берётся только из connection peer, forwarded headers не доверяются. Разрешены только 1–10 локальных админов из env; нет внешней регистрации.

## Локальный запуск

При наличии установленного и настроенного **закрытого** PG/Redis fixture-стека; команды из корня репозитория:

```sh
python -m pip install -r checker/stack/requirements.txt
python -m checker.stack.admin.bootstrap
```

Bootstrap запрашивает имя, роль, пароль и повтор пароля (14+ символов), выдаёт секрет для TOTP-приложения и строку `CHECKER_ADMIN_USERS_JSON`. Сохраните локально в защищённом `.env`, не коммитьте и не отправляйте другим. Введите TOTP-секрет в приложение-аутентификатор. Для нескольких разрешённых админов собирайте JSON список записей (максимум 10); это ручная локальная конфигурация без endpoint регистрации.

Укажите `CHECKER_PG_URL`, `CHECKER_REDIS_URL` от уже существующего fixture-стека. Для локального HTTP только loopback: `CHECKER_ADMIN_ORIGIN=http://127.0.0.1:8000` и `CHECKER_ADMIN_INSECURE_LOCAL=1`. Для HTTPS Secure cookie по умолчанию, explicit origin обязателен. Не публикуйте QA-консоль в интернете.

```sh
python -m alembic -c checker/stack/alembic.ini upgrade head
(cd checker/stack/admin/frontend && npm ci && npm run build)
# Если использовали локальный .env, загрузите его в окружение перед API.
uvicorn checker.stack.api:app --host 127.0.0.1 --port 8000
```

Откройте `http://127.0.0.1:8000/admin-ui/` и войдите с TOTP. Vite dev сервер также имеет локальный proxy `/admin/api` (для него origin 5173), но проверен built frontend. Dockerfile добавлен Node build stage; Compose передаёт переменные admin в приватный API. Docker не запускался. API по-прежнему не публикует порт в Compose.

## Тесты

```sh
bash checker/stack/run_local_tests.sh
(cd checker/stack/admin/frontend && npm test && npm run build)
```

Опциональный реальный браузерный тест: нужен Python Playwright, установленный Chromium (`python -m playwright install chromium` в обычной dev-среде) и предварительный `npm run build`. Только disposable PG/Redis:

```sh
CHECKER_BROWSER_ONLY=1 bash checker/stack/run_local_tests.sh
```

При отдельном Chromium можно задать `CHECKER_BROWSER_EXECUTABLE` (путь) и `CHECKER_BROWSER_EXTRA_ARGS` (JSON array). `CHECKER_SCREENSHOT_PATH` необязателен. Фактические результаты [TEST_REPORT.md](TEST_REPORT.md).

## Ограничения

Не production-ready общедоступная админка. Нет реальных платежей, CAPTCHA, внешних провайдеров, поиска по TG ID/username, расширенных индивидуальных лимитов аккаунтов, min/max денежных пополнений, редактируемых внешних timeout, графиков worker, реального канала уведомлений или управления администраторами через UI. Нет внешней security review, резервной копии и управляемой ротации credentials, Defender/WAF/HA, отдельной смены пароля и восстановления 2FA. Аудит хранится в БД, не неизменяемый внешний журнал. Сессии не имеют отдельного revocation UI и аннулируются по TTL/logout. Read-only data polling не автоматизирован, кнопка «Обновить» перезапрашивает данные. UI история пакетов и ledger теперь поддерживают отдельную ограниченную offset-пагинацию. Коммерческая эксплуатация не поддерживается.

Локальные heartbeat, журнал предупреждений и аварийная остановка/сброс с аудитом добавлены; описание и тесты: [SAFETY_REPORT.md](../SAFETY_REPORT.md).

### Ограничительные настройки QA и аккаунты

Добавлены блокировка/разблокировка, ограничение размера пакета, maintenance, ограничение running (не более 2), пагинация и аудит. Проверка восстановления disposable DB через pg_dump/pg_restore. 40 backend, 32 core, 2 frontend tests OK, Playwright E2E OK. [Отчёт и ограничения](../ACCOUNT_CONTROLS_REPORT.md).
