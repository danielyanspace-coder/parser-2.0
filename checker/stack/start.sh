#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/scripts/common.sh"
parse_start_args "$@"
require_docker
require_command openssl
mkdir -p tls
if [[ ! -e tls/fullchain.pem && ! -e tls/privkey.pem ]]; then
  log "Создаю самоподписанный TLS-сертификат для localhost (365 дней)."
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 \
    -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
    -keyout tls/privkey.pem -out tls/fullchain.pem
fi
[[ -s tls/fullchain.pem && -s tls/privkey.pem ]] || die "Отсутствует полный комплект TLS-файлов."
chmod 600 tls/privkey.pem
openssl x509 -in tls/fullchain.pem -noout -checkend 86400 >/dev/null || die "TLS-сертификат недействителен или истекает в течение суток."
log "Сборка и запуск закрытого QA-стека..."
if ! compose up -d --build --wait --wait-timeout 240 "${start_services[@]}"; then
  compose ps -a >&2 || true
  die "Запуск не завершён: проверьте docker compose logs и статус миграции."
fi
compose ps -a
log "Стек готов. Web: https://localhost:8443/admin-ui/ (SSH-туннель)."
