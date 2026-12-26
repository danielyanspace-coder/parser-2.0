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
