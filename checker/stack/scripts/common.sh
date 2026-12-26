#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
STACK_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$STACK_DIR"
log() { printf '[checker] %s\n' "$*"; }
die() { printf '[checker] ERROR: %s\n' "$*" >&2; exit 1; }
trap 'printf "[checker] ERROR: команда завершилась с кодом %s (строка %s).\n" "$?" "$LINENO" >&2' ERR
require_command() { command -v "$1" >/dev/null 2>&1 || die "Не найдена команда: $1"; }
require_docker() {
  require_command docker
  docker compose version >/dev/null 2>&1 || die "Требуется Docker Compose v2 plugin."
  docker info >/dev/null 2>&1 || die "Docker daemon недоступен либо нет прав."
  [[ -f .env ]] || die "Создайте .env из .env.example и заполните настройки."
  compose config --quiet || die "Некорректная конфигурация Compose."
}
compose() { docker compose --env-file "$STACK_DIR/.env" -f "$STACK_DIR/docker-compose.yml" "$@"; }
parse_start_args() {
  start_services=(postgres redis migrate worker api monitor frontend nginx)
  case "${1:-}" in
    "") [[ $# -eq 0 ]] || die "Использование: $0 [--telegram]" ;;
    --telegram) [[ $# -eq 1 ]] || die "Использование: $0 [--telegram]"; start_services+=(bot) ;;
    *) die "Использование: $0 [--telegram]" ;;
  esac
}
