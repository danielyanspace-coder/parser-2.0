# Локальный Python API

`Store(path)` — создание или повторное открытие локальной тестовой БД.
`credit(account, amount, key)` — синтетические кредиты (integer).
`submit(account, key, fixtures)` — пакет уникальных fixture-ID.
`balance(account)` — available и held.
`report(account, batch)` — результаты в исходном порядке.
`settings(price=..., paused=...)` — локальные настройки.
`audit()` — число расхождений.
`drain(store, provider, concurrency=4)` — конечный локальный прогон.

HTTP API и внешние интеграции отсутствуют. Все идентификаторы и результаты — искусственные.
