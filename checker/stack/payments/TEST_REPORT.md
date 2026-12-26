# Отчёт проверок внешних платёжных адаптеров

Дата отчёта: 27.12.2026. Только синтетические данные. HTTP провайдеров
заменён httpx.MockTransport; реальные PostgreSQL и Redis — локальные
одноразовые экземпляры, не production.

## Выполненные команды (из корня checkout)

В окружении с тестовыми зависимостями (pgserver, redislite, stack requirements):
```bash
bash checker/stack/run_local_tests.sh
python -m unittest discover -s checker/tests -v
cd checker/stack/admin/frontend
npm run build
npm test
```

Итог финальных прогонов:
```text
No new upgrade operations detected.
Ran 67 tests in 38.423s
OK
RESTART_VERIFY recovered=1 completed=1 hold=0 ledger_mismatches=0 after actual PostgreSQL and Redis restart
BACKUP_RESTORE_OK fixture ledger, balance, task verified in separate disposable database
Ran 32 tests in 1.727s
OK
Test Files  1 passed (1)
Tests  4 passed (4)
Duration  1.76s
```
Frontend production build также выполнен успешно. Время — измеренное
тестовыми раннерами, без времени установки зависимостей.

## Покрытие

15 тестов payment-модуля (4 HTTP unit, 11 PostgreSQL integration) входят
в 67 backend-тестов. Проверены:
- создание счета и status/health обоих API;
- точные исходящие байты Heleket, MD5/base64, защита от изменения тела и
  дублированных ключей JSON; Crypto Pay HMAC;
- корректный и неверный webhook, корректная подпись с авторитетным API-статусом;
- 10 параллельных webhook одного счета для каждого провайдера: один receipt;
- истёкшие счета обоих провайдеров не зачислены;
- неполная оплата (промежуточная и финальная), переплата и несовпадение суммы;
- неизвестный счёт, отключённый провайдер, отсутствующий ключ, конфликт заказа;
- неоднозначное создание не повторяется;
- сверка paid/refund, scope testnet, отчётность, точное Decimal-представление;
- отдельно: доступ к финансовой админке, CSRF/роли ручной сверки, UI.

Ни один сценарий не пополняет QA-кошелёк реальными средствами.
Денежный receipt не является расходуемым балансом.

## Не проверено

- Crypto Pay и Heleket реальные API: **не запускалось (нет ключей)**.
- Реальные webhook, TLS/публичный ingress, деньги, комиссии и возвраты:
  не проверены на стороне настоящих мерчантов.
- Docker Compose: не проверялось, Docker отсутствует.
- Браузерная доставка production-сборки по HTTPS не тестировалась в этом прогоне.
- Реальные платежные ссылки внутри fixture Telegram-бота, уведомления
  покупателей и пополнение его QA-баланса не реализованы; для продажи
  цифровых услуг в Telegram требуется Stars.
