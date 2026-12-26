#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/scripts/common.sh"
[[ $# -eq 0 ]] || die "Использование: $0"
require_docker
require_command flock
backup_dir="${CHECKER_BACKUP_DIR:-$STACK_DIR/backups}"
retention="${CHECKER_BACKUP_RETENTION_DAYS:-14}"
[[ "$retention" =~ ^[1-9][0-9]{0,3}$ ]] || die "Некорректный срок хранения (1–9999 дней)."
mkdir -p -- "$backup_dir"
chmod 700 -- "$backup_dir"
exec 9>"$backup_dir/.backup.lock"
flock -n 9 || die "Уже выполняется резервное копирование."
compose exec -T postgres sh -ec 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null || die "PostgreSQL недоступен."
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$backup_dir/checker-postgres-$stamp.dump"
[[ ! -e "$target" ]] || die "Файл бэкапа уже существует."
tmp="$(mktemp "$backup_dir/.checker-postgres-$stamp.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
log "Создаю PostgreSQL dump (custom format)..."
compose exec -T postgres sh -ec 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$tmp" || die "pg_dump завершился с ошибкой."
[[ -s "$tmp" ]] || die "Пустой архив."
compose exec -T postgres pg_restore --list < "$tmp" >/dev/null || die "Архив не читается pg_restore."
mv -- "$tmp" "$target"
find "$backup_dir" -maxdepth 1 -type f -name 'checker-postgres-????????T??????Z.dump' -mtime "+$retention" -delete
log "Бэкап сохранён: $target"
