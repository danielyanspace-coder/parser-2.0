# Внешние платежные адаптеры (опциональный merchant-модуль)

Crypto Pay и Heleket реализованы независимо от QA-симуляции `stack/invoice_lab`.
По умолчанию отключены. Реальные средства не превращаются в тестовые кредиты,
не увеличивают баланс Checker и не запускают проверки. Продажа цифровых услуг
в Telegram требует Telegram Stars; текущий fixture-бот не содержит криптоcheckout
или рассылки реальных платежных ссылок. Для отдельного разрешённого merchant-продукта
необходимы собственные checkout, авторизация покупателя, бухгалтерский учёт и
уведомления покупателя. Модуль сам по себе не является готовым финансовым шлюзом.

## Официальные контракты

- Crypto Pay: https://help.send.tg/en/articles/10279948-crypto-pay-api
- Heleket: https://doc.heleket.com/ (Payment API, Creating invoice, Webhooks).
- Telegram Stars: https://core.telegram.org/bots/payments-stars

Crypto Pay подписывает оригинальные байты webhook HMAC-SHA256 с ключом
SHA256(API token), а не произвольным независимо назначенным secret. Если
`CRYPTOBOT_WEBHOOK_SECRET` указан, он обязан совпасть с токеном.
`getInvoices` получает CSV `invoice_ids`. Документированный webhook —
`invoice_paid`; истечение срока обнаруживается при сверке.
Heleket: исходящая подпись MD5(base64(точные байты JSON) + payment API key).
Для webhook извлекается поле sign, затем сериализуется оставшийся объект
компактным PHP-совместимым JSON с экранированными слэшами; подпись проверяется
через compare_digest. Произвольный отдельный secret не поддерживается.
После подписи статус считывается напрямую у провайдера, у обоих провайдеров.

## Конфигурация отдельного merchant-развёртывания

1. Создать приложение Crypto Pay через @CryptoBot → Crypto Pay → Create App
   (для тестов отдельно @CryptoTestnetBot). Сохранить API token. Для Heleket
   зарегистрировать и подтвердить merchant в личном кабинете, получить UUID
   мерчанта и payment API key (не payout key).
2. Подготовить отдельный HTTPS ingress с доступом только к webhook маршрутам.
   Существующий nginx Checker по умолчанию привязан к loopback, публичный ingress
   не создан. Не выставлять QA API/админку в интернет. Установить действующий
   TLS-сертификат и ограничить размер запросов.
3. Для одобренного отдельного merchant-развёртывания в закрытом .env задать:
   ```dotenv
   PAYMENT_PROVIDER=cryptobot
   PAYMENT_EXTERNAL_ENABLED=1
   PAYMENT_IDENTITY_KEY=<stable-random-secret-at-least-32-bytes>
   PAYMENT_CURRENCY=USDT
   PAYMENT_MIN_AMOUNT=1
   PAYMENT_MAX_AMOUNT=1000
   CRYPTOBOT_API_TOKEN=<app-token>
   CRYPTOBOT_NETWORK=testnet
   # для Heleket или both:
   HELEKET_MERCHANT_UUID=<merchant-uuid>
   HELEKET_API_KEY=<payment-api-key>
   HELEKET_CALLBACK_URL=https://merchant.example/payments/heleket/webhook
   HELEKET_API_BASE=https://api.heleket.hk
   ```
   Не хранить секреты в Git, логах или URL. Использовать стабильный ключ
   идентификации (смена требует отдельной процедуры). Значения
   `PAYMENT_PROVIDER`: disabled, cryptobot, heleket, both. Для both обязательны
   оба набора ключей. Для Crypto Pay mainnet и testnet отдельные токены.
   Для Heleket актуальная документация использует api.heleket.hk; поддержан
   также legacy api.heleket.com при явной конфигурации.
   Опциональные TTL, сеть и флаги перечислены в .env.example.
4. В настройках приложения Crypto Pay задать HTTPS URL
   `https://merchant.example/payments/cryptobot/webhook`. Для Heleket URL
   передаётся при создании каждого счета. Проверить настройку в отдельной
   контролируемой тестовой среде до использования реальных средств.
5. Миграция `0007_payment_receipts` через штатный Alembic/migrate. После
   изменения env требуется рестарт api и monitor. Если ключи не указаны,
   конфигурация закрывается безопасно; QA-часть остаётся доступной.

## Поведение и эксплуатация

`PaymentService.create_invoice(provider, authenticated_user_id, Decimal(...),
currency, unique_order_id)` — внутренний программный интерфейс отдельного
merchant-продукта, не публичный маршрут. Проверяет диапазон, валюту, владельца
и неизменность заказа. Не повторяет создание при неоднозначном ответе сети:
счет переводится в ручную проверку. Секреты и исходные webhook не сохраняются.

Таблицы `payment_invoices` и `payment_ledger` изолированы от QA ledger.
Подтверждённая сумма одного счета записывается один раз в общей транзакции
с изменением статуса; блокировка строки и уникальность защищают от гонок.
Учитывается только сумма счета в той же валюте. Частичный платёж не зачисляется;
окончательный недоплат, переплата, расхождения, поздняя оплата и возвраты
требуют ручной проверки. Переплата не увеличивает сумму receipt сверх номинала.
Возвраты отображаются, но не исполняются автоматически. Неизвестная комиссия
не считается нулём. Счета mainnet/testnet и разных credential scope не смешиваются.

Monitor регулярно сверяет due-счета, включая terminal для обнаружения
возвратов, с ограниченной пачкой, блокировкой/lease и задержкой при ошибках.
Админу поступают агрегированные предупреждения через существующий outbox
либо локальный Redis fallback; Telegram не вызывается, если не настроен.
Ручная сверка в приватной админке требует admin-роли, CSRF и аудируется.
CSV и статистика разделены по провайдеру/валюте/environment; суммы точные,
не агрегируются через разные валюты.

Дополнительный cron (из корня проекта в настроенном окружении; не нужен,
если monitor работает постоянно):
```cron
*/5 * * * * cd /opt/parser-2.0 && /opt/parser-2.0/.venv/bin/python -m checker.stack.payments.reconcile --limit 20
```
Передавать env через защищённую конфигурацию сервиса, не в crontab.
Программа выполняет один ограниченный цикл, не принимает внешние платежи сама.

## Известные ограничения

Нет публичного checkout, пополнения QA/Telegram-баланса реальными средствами,
автоматических возвратов, автоматической конвертации валют, уведомлений
покупателю либо электронной бухгалтерии. Reconciliation касается локальных
счетов; не импортирует произвольные чужие/потерянные счета провайдера.
Доступ с production-ключами, удалённая доставка webhook и реальный TLS
не проверены. См. [TEST_REPORT.md](TEST_REPORT.md).
