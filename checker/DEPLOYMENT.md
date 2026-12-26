# Checker-2 — закрытый QA-стенд на Ubuntu VPS

> Новое: [закрытый Telegram-транспорт и runtime-настройки](stack/NOTIFICATIONS_AND_SETTINGS.md) — миграция, конфигурация, ограничения и фактический тест-отчёт.

Стек предназначен только для пяти встроенных синтетических fixtures и тестовых кредитов, не для публичного сервиса. Внешние провайдеры не добавляются. Вход в веб-консоль — через SSH и TLS; PostgreSQL, Redis, API, frontend и метрики не публикуются наружу. Telegram включается отдельно для 1–10 разрешённых тестеров. Docker-сборка и запуск не проверялись, Docker отсутствует в среде подготовки конфигурации.

## 1. Ubuntu и Docker

Рекомендуется чистая Ubuntu 24.04 LTS, минимум 2 vCPU/4 GB RAM и достаточное место для Docker и резервных копий. Войдите по SSH под обычным пользователем с sudo. Установите Docker из официального apt-репозитория ([инструкция Docker](https://docs.docker.com/engine/install/ubuntu/)):

```bash
sudo apt update
sudo apt install -y ca-certificates curl git openssl cron util-linux
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<APT
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
APT
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker cron
sudo usermod -aG docker "$USER"
```

Переподключитесь к SSH. Группа docker эквивалентна root-доступу: добавляйте исключительно доверенного оператора. На VPS не открывайте входящие TCP-порты 443/8443/8000/5432/6379; в cloud firewall оставьте SSH только с доверенных IP. Docker-публикация ограничена loopback независимо от настроек UFW.

```bash
docker version
docker compose version
docker info
```

Нужен современный Compose v2 с `up --wait` и `--wait-timeout`.

## 2. Checkout и настройки

```bash
sudo install -d -o "$USER" -g "$(id -gn)" /opt/parser-2.0
git clone --branch Checker-2 --single-branch https://github.com/danielyanspace-coder/parser-2.0.git /opt/parser-2.0
cd /opt/parser-2.0/checker/stack
umask 077
cp .env.example .env
chmod 600 .env
openssl rand -hex 32
nano .env
```

Сохраните выведенный hex в `CHECKER_PG_PASSWORD`. Не используйте символы, требующие URL-escaping; пароль входит в DSN. PostgreSQL использует его только при первичном создании тома — смена .env не меняет пароль в существующей БД. `CHECKER_MODE=stub` (всегда UNAVAILABLE) или `mock` (фиксированные тестовые ответы). `CHECKER_ADMIN_ORIGIN=https://localhost:8443`; secure cookie принудительно включён. Не коммитьте .env, сертификаты/ключи и дампы.

Для закрытой веб-консоли создайте пользователя с 2FA:

```bash
docker compose --env-file .env -f docker-compose.yml build api
docker compose --env-file .env -f docker-compose.yml run --rm --no-deps api python -m checker.stack.admin.bootstrap
```

Введите логин, роль и пароль по подсказкам; добавьте TOTP-секрет в приложение-аутентификатор. Перенесите выведенную строку CHECKER_ADMIN_USERS_JSON целиком в .env, включая одинарные кавычки (предотвращают интерполяцию $ в хешах). Не отправляйте её в логи или чат. Без JSON административные API выключены. При необходимости локально получите Fernet-ключ:

```bash
docker compose --env-file .env -f docker-compose.yml run --rm --no-deps api python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Сохраните как CHECKER_AUDIT_FERNET_KEY в .env. Без него сохраняются только маски IP. Храните ключ отдельно от дампов.

**Опциональный бот:** заполните CHECKER_BOT_TOKEN (только закрытый тестовый бот), CHECKER_TEST_TELEGRAM_IDS (1–10 положительных ID через запятую) и CHECKER_IDENTITY_KEY (новый `openssl rand -hex 32`, не меняйте без плана смены идентичностей). Не запускайте одновременно другой polling с этим токеном. Бот по умолчанию не запускается.

## 3. Сборка, TLS и запуск

```bash
docker compose --env-file .env -f docker-compose.yml config --quiet
bash start.sh
# Или, если настроен закрытый тестовый Telegram:
# bash start.sh --telegram
```

Скрипт проверяет Docker и конфигурацию, при первом запуске создаёт self-signed сертификат с SAN localhost/127.0.0.1 и приватным ключом в `tls/` (365 дней), собирает образы, ждёт готовности. Если имеется свой доверенный сертификат для нужного внутреннего имени, в закрытом контуре можно заранее разместить его в `tls/fullchain.pem` и ключ в `tls/privkey.pem`; origin, имя туннеля и SAN должны совпадать. Публичный Certbot/HTTP challenge не требуется и не предусмотрен. Для ротации остановите стек, сохраните старую пару в защищённом месте, замените обе части и запустите снова. Проверка срока:

```bash
openssl x509 -in tls/fullchain.pem -noout -subject -dates -fingerprint -sha256
```

С рабочего компьютера поднимите туннель (замените USER и VPS_IP):

```bash
ssh -N -L 8443:127.0.0.1:8443 USER@VPS_IP
```

Откройте https://localhost:8443/admin-ui/. Самоподписанный сертификат нужно проверить по SHA256 fingerprint и явно доверить на рабочем компьютере; не отключайте проверку TLS для реальной работы. Скопируйте только публичный сертификат, не private key:

```bash
scp USER@VPS_IP:/opt/parser-2.0/checker/stack/tls/fullchain.pem ./checker-localhost.pem
curl --cacert ./checker-localhost.pem https://localhost:8443/health
```

Ожидается JSON с status ok и mode fixture-only. TLS-порт nginx слушает на VPS только 127.0.0.1:8443. Маршруты: /admin-ui/ (frontend), /admin/api/ и /health (API); /metrics и /metrics/json доступны только через внутренний API. Rate limiting API 10 запросов/сек, burst 20; login 5/мин, burst 5. Внутренние лимиты и RBAC/2FA не отключены. Клиенты SSH-туннеля могут делить один IP-лимит; доверие к внешним X-Forwarded-For не добавлено.

## 4. Health и диагностика

На VPS в checker/stack:

```bash
docker compose --env-file .env -f docker-compose.yml ps -a
docker compose --env-file .env -f docker-compose.yml logs --tail=100 migrate worker api monitor nginx frontend
docker compose --env-file .env -f docker-compose.yml exec nginx nginx -t
docker compose --env-file .env -f docker-compose.yml exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health').read().decode())"
docker compose --env-file .env -f docker-compose.yml exec api python -m checker.stack.deploy_health migrate
docker compose --env-file .env -f docker-compose.yml exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/metrics').read().decode())"
# Для включённого Telegram:
# docker compose --env-file .env -f docker-compose.yml --profile telegram logs --tail=100 bot
```

Ожидаемые состояния: postgres, redis, worker, api, monitor, frontend, nginx и опциональный bot — running/healthy; migrate — Exited (0). Test профиль не нужен. При ошибке не поднимайте сервисы вручную в обход миграции: изучите логи, свободное место и конфигурацию. Healthcheck migrate проверяет head пока контейнер выполняется, но завершение 0 — основной критерий одноразовой задачи. Для worker проверяются два Redis heartbeat с TTL, PG/Redis и PID 1; bot/monitor проверяют PID 1 и PG/Redis, не успешность Telegram polling или каждого monitor tick. Frontend проверяется загрузкой HTML, nginx — HTTPS запросами к обоим upstream. unhealthy не вызывает сам по себе автоматический restart в Docker: restart unless-stopped действует при завершении процесса, а не при провале healthcheck. Одноразовые migrate и tests имеют restart: "no".

## 5. Backup, cron и восстановление

```bash
bash backup.sh
ls -lh backups/
crontab -e
```

Вставьте активную строку из deploy/backup.cron.example (03:00 ежедневно по локальному времени VPS). При нестандартном checkout исправьте абсолютные пути.

```cron
0 3 * * * /bin/bash /opt/parser-2.0/checker/stack/backup.sh >> /opt/parser-2.0/checker/stack/backup.log 2>&1
```

Архив PostgreSQL в custom format сохраняется атомарно, проверяется через pg_restore --list, защищён правами 0600; каталог 0700. По умолчанию удаляются старые собственные dump-файлы после 14 суток (find округляет возраст до полных дней). CHECKER_BACKUP_DIR и CHECKER_BACKUP_RETENTION_DAYS можно передать как переменные окружения при запуске. Ротация backup.log и зашифрованная внехостовая копия — отдельно. Дамп не включает Redis AOF, .env, TLS-ключи, роли PostgreSQL; это не полный disaster recovery. Храните отдельно необходимые секреты и проверьте восстановление на отдельной БД, не на действующем стенде:

```bash
# Команды для отдельной пробной БД в PostgreSQL, не для fixture.
docker compose --env-file .env -f docker-compose.yml exec -T postgres createdb -U fixture fixture_restore_test
docker compose --env-file .env -f docker-compose.yml exec -T postgres pg_restore -U fixture --exit-on-error --no-owner -d fixture_restore_test < backups/ИМЯ_ДАМПА.dump
docker compose --env-file .env -f docker-compose.yml exec -T postgres psql -U fixture -d fixture_restore_test -c 'SELECT version_num FROM alembic_version;'
```

После проверки удалите только отдельную пробную БД; перед восстановлением реального стенда остановите приложения и согласуйте миграции и состояние Redis. pg_restore --list не доказывает полноценную восстановимость.

## 6. Остановка, обновление

```bash
bash stop.sh   # down без -v, сохраняет PG и Redis volumes
bash start.sh
# При работе с Telegram передавайте --telegram при каждом start/update.
bash update.sh
# bash update.sh --telegram
```

Обновление требует чистое рабочее дерево ветки Checker-2 с upstream, делает dump *до* git pull --ff-only, подготавливает образы, останавливает приложения на время повторной миграции, затем запускает и ждёт health. Возможен простой. Ошибка миграции не приводит к автоматическому откату: сначала диагностируйте и проверяйте совместимость предыдущей схемы и дампа. Не используйте `down -v` для нормальной остановки и не направляйте destructive test profile на рабочую БД.

Файлы Compose: основной docker-compose.yml, compose.yml — совместимая ссылка для старых команд. Прежние локальные Python/SQLite сценарии остаются в [README.md](README.md), запуск test-профиля — отдельно по [stack/README.md](stack/README.md). Этот документ заменяет прежнюю инструкцию локального развёртывания применительно к закрытому VPS.

## Опциональный merchant-модуль

См. [stack/payments/README.md](stack/payments/README.md). Публичный merchant-ingress не настроен; обычное развёртывание Checker не требует платежных ключей.
