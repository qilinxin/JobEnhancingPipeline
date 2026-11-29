#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd -- "$root"
source deployment/local/worker_guard.sh
export LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)"
compose() { docker compose --project-directory "$root" -f "$root/compose.yaml" "$@"; }
prepare() { python3 deployment/local/setup.py; }
backup() {
  local target="${1:-local/backups/container-$(date +%Y%m%d-%H%M%S).dump}"
  [[ ! -e "$target" ]] || { printf '%s\n' "Backup target already exists." >&2; exit 1; }
  umask 077
  local temporary
  temporary="$(mktemp "${target}.tmp.XXXXXX")"
  if compose exec -T db pg_dump -U postgres -d resume_db -Fc --no-owner --no-privileges > "$temporary" && ln "$temporary" "$target"; then
    rm -- "$temporary"
  else
    rm -f -- "$temporary"
    return 1
  fi
  printf 'Container database backup: %s\n' "$target"
}
case "${1:-help}" in
  init) prepare ;;
  up) guard_no_worker; prepare; compose up -d --build --wait ;;
  down) guard_no_worker; docker compose --project-directory "$root" --profile pipeline -f "$root/compose.yaml" down ;;
  status) compose ps -a ;;
  logs) compose logs --tail 100 "${@:2}" ;;
  backup) backup "${2:-}" ;;
  restore)
    guard_no_worker
    [[ ( $# == 3 || ( $# == 4 && "$4" == "--adopt-current-schema" ) ) && "$3" == "--replace" && -f "$2" ]] || {
      printf '%s\n' "Usage: ./start_container.sh services restore <dump-file> --replace [--adopt-current-schema]" >&2; exit 1;
    }
    prepare
    backup "local/backups/before-container-restore-$(date +%Y%m%d-%H%M%S).dump"
    compose stop web
    # Recreate the target so objects absent from the archive cannot retain stale
    # migration history. No --force: unexpected active clients stop the restore.
    compose exec -T db dropdb -U postgres resume_db
    compose exec -T db createdb -U postgres resume_db
    compose exec -T db pg_restore -U postgres -d resume_db --clean --if-exists --no-owner --no-privileges < "$2"
    if [[ "${4:-}" == "--adopt-current-schema" ]]; then
      compose run --rm -T migrate python -m storage.migrate --adopt-current-schema
    fi
    compose up -d --wait
    ;;
  help|--help|-h)
    printf '%s\n' "Usage: ./start_container.sh services {init|up|down|status|logs|backup [file]|restore file --replace}" \
      "Compose uses a separate database volume, web port 8768 and database port 55432." \
      "down preserves data. restore replaces only the container database after creating a backup."
    ;;
  *) printf '%s\n' "Unknown services command. Use ./start_container.sh services help." >&2; exit 1 ;;
esac
