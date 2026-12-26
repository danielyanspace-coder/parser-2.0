#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/scripts/common.sh"
parse_start_args "$@"
require_docker
require_command git
git rev-parse --is-inside-work-tree >/dev/null || die "Нужен Git checkout."
[[ -z "$(git status --porcelain)" ]] || die "Рабочее дерево не чистое; сохраните изменения вручную."
[[ "$(git branch --show-current)" == Checker-2 ]] || die "Обновление разрешено только из ветки Checker-2."
git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' >/dev/null 2>&1 || die "Ветка не отслеживает upstream."
log "Резервная копия до обновления..."
bash "$STACK_DIR/backup.sh"
old="$(git rev-parse HEAD)"
log "Git pull --ff-only..."
git pull --ff-only
compose config --quiet
log "Подготавливаю образы до остановки приложений..."
compose pull --ignore-buildable postgres redis nginx
compose build --pull worker api monitor frontend migrate
if [[ "${1:-}" == --telegram ]]; then compose build --pull bot; fi
log "Останавливаю приложения перед миграциями..."
compose --profile telegram stop nginx frontend bot monitor worker api
compose rm -f migrate
log "Запуск новой версии. Предыдущий commit: $old"
if ! bash "$STACK_DIR/start.sh" "$@"; then
  die "Обновление не завершено. Бэкап сохранён; проверьте логи. Не откатывайте БД без проверки совместимости миграций."
fi
log "Обновление завершено."
