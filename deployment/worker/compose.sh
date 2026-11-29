#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd -- "$root"
source deployment/local/worker_guard.sh
export LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)"
compose() { docker compose --project-directory "$root" --profile pipeline -f "$root/compose.yaml" "$@"; }
prepare() { python3 deployment/local/setup.py; python3 deployment/worker/setup.py; }
case "${1:-help}" in
  setup)
    python3 deployment/local/setup.py
    venv/bin/python deployment/worker/setup.py "${@:2}"
    ;;
  build) compose build worker ;;
  up) guard_no_worker; prepare; compose up -d --build --wait db migrate web browser scheduler ;;
  down) guard_no_worker; compose stop scheduler browser ;;
  status) compose ps -a ;;
  save-searches) compose exec -T browser python -m collector.save_searches ;;
  login) guard_no_worker; prepare; compose run --rm --no-deps worker codex-login ;;
  check|selftest|run|resume|document-check)
    guard_no_worker
    prepare
    compose up -d --wait db migrate web browser
    compose run --rm -T --no-deps worker "$@"
    ;;
  help|--help|-h)
    printf '%s\n' 'Usage: ./start_container.sh worker {setup [--from-host]|build|up|down|status|save-searches|login|check|selftest [--model] [--documents]|run [pipeline arguments]|resume --run-id ID --date YYYY-MM-DD}' \
      'Browser login UI: http://localhost:7900/vnc.html' \
      'Run without --limit-per-source for a complete collection. Scheduler runs daily at 08:30 and 15:30 Australia/Sydney.'
    ;;
  *) printf '%s\n' 'Unknown worker action. Use ./start_container.sh worker help.' >&2; exit 1 ;;
esac
