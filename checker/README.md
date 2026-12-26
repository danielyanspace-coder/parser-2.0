# Checker — локальный QA-модуль

Этот каталог независим от существующего Android-кода репозитория. Он демонстрирует обработку **только пяти заранее заданных синтетических сценариев**, без сети, реальных идентификаторов, денежных операций и внешних проверок. OK/RISK не являются оценками реального риска. Единица расчёта — тестовый кредит, не USD.

## Запуск (Python 3.12, без зависимостей)

Из корня репозитория:

```sh
python3.12 -m checker --mode stub
python3.12 -m checker --mode mock
python3.12 -m unittest discover -s checker/tests -v
python3.12 -m checker.benchmark
```

Демонстрация создаёт временную SQLite БД и удаляет её при завершении. Нет сетевого сервиса, API-ключей или публичного доступа. `stub` возвращает UNAVAILABLE, `mock` возвращает фиксированные тестовые результаты. Оба режима не работают с внешними данными.

См. [ARCHITECTURE.md](ARCHITECTURE.md), [TEST_REPORT.md](TEST_REPORT.md), [FINANCIAL_AUDIT.md](FINANCIAL_AUDIT.md), [FINAL_REPORT.md](FINAL_REPORT.md).

## Закрытый Telegram-интерфейс

Для ручной локальной демонстрации на Aiogram с явно разрешёнными тестерами см. [telegram/README.md](telegram/README.md). Он использует то же синтетическое ядро и тестовые кредиты. Реальные идентификаторы для проверок и денежные операции не принимаются.

## PostgreSQL / Redis

[stack/README.md](stack/README.md) — независимый интеграционный стек для того же закрытого QA-каталога. Содержит Alembic, asyncpg, Redis Streams/outbox, отдельный fixture worker, минимальный API и Compose для тестовых сервисов. Фактические тесты: [stack/TEST_REPORT.md](stack/TEST_REPORT.md). SQLite-демо остаётся доступным; перенос реальных данных и публичный production не выполнены.

## Локальный Playwright fixture

[browser_lab/README.md](browser_lab/README.md): opt-in проверка контракта на собственной статической HTML, с отключёнными сетевыми запросами и отказом при challenge. Не подключается к runtime. [Фактические тесты](browser_lab/TEST_REPORT.md).
