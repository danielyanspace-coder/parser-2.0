#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/scripts/common.sh"
[[ $# -eq 0 ]] || die "Использование: $0"
require_docker
log "Останавливаю QA-стек; именованные тома сохраняются."
compose --profile telegram down --timeout 30
log "Сервисы остановлены."
