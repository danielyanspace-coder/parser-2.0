# Local-only Playwright fixture tests

Это вспомогательный тестовый модуль, а не BrowserProvider для сторонних сайтов. Работает только с собственной HTML-страницей `fixture.html`, встроенным закрытым каталогом `fixture-alpha`…`fixture-epsilon` и явным `CHECKER_RUN_BROWSER_FIXTURES=1`. Не включён в выбор провайдера бота, очереди или FastAPI. `BrowserProviderStub` и `CaptchaSolverStub` остаются прежними и недоступными для внешних проверок. Ни реальных реквизитов, ни CAPTCHA-изображений, ни внешних сервисов, ни ключей не требуется.

## Что проверяется

- `FixtureBrowserLab.check()` соблюдает форму CheckResult (статус, подробности, duration_ms) на синтетической локальной странице.
- `OK`, `RISK`, `UNAVAILABLE` — только заранее заданные фиктивные значения; это не оценка риска реальных данных.
- Неизвестный ввод отклоняется до создания BrowserContext. Каждый прогон создаёт и закрывает собственный контекст, один за раз, без пула и изменения browser identity.
- Встроенная страница загружается исключительно через `set_content`; CSP запрещает внешние запросы и отправку форм, а Playwright route блокирует сетевые запросы контекста. Service workers и downloads отключены. Нет настройки URL, селекторов, сетевых маршрутов и внешней формы.
- Локальный маркер challenge приводит к UNAVAILABLE до submit, без распознавания/извлечения изображения и вызова solver. Фиксированные fault modes timeout/malformed проверяют ошибочные исходы. Нет обхода защит и повторного решения CAPTCHA.
- Измеряются длительность и счётчики завершённых локальных тестов, неизвестных входов, challenge, timeout, ошибок. `completed` включает корректно считанный статус UNAVAILABLE; это не количество платных задач. Расходы не измеряются: внешних вызовов нет. При shutdown браузер и Playwright закрываются.

## Запуск локальных тестов

```sh
python -m pip install -r checker/browser_lab/requirements.txt
python -m playwright install chromium
CHECKER_RUN_BROWSER_FIXTURES=1 python -m unittest discover -s checker/browser_lab/tests -v
```

Если в тестовой среде уже есть Chromium, можно указать его локальный путь `CHECKER_FIXTURE_BROWSER_EXECUTABLE`. В этом окружении использован установленный ранее bundled Chromium; однопроцессный режим оказался несовместим с последовательными BrowserContext, поэтому не поддерживается. Не запускайте тестовый браузер с внешними данными.

## Что не реализовано

Промышленный BrowserProvider, пул BrowserContext, прокси и ротация UA/fingerprint, внешний URL и поля, provider_config/горячее обновление селекторов, CAPTCHA-распознавание, RuCaptcha HTTP/polling, ключи, внешние расходные метрики, retry CAPTCHA, rate limiting/circuit breaker для внешних запросов. Нет конфигурации для сторонней формы; инструкции по её заполнению и получению CAPTCHA-сервисного ключа для автоматизированной обработки не предоставляются. Реальные сторонние API не запускались (нет ключей, интеграции отсутствуют). См. [TEST_REPORT.md](TEST_REPORT.md).
