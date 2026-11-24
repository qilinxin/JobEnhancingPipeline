#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ "${1:-}" == "worker" ]]; then
  shift
  exec bash deployment/worker/compose.sh "$@"
fi
if [[ "${1:-}" == "services" ]]; then
  shift
  exec bash deployment/local/compose.sh "$@"
fi
if [[ "${1:-}" == "host" ]]; then
  shift
  if [[ ! -x venv/bin/python ]]; then
    printf '%s\n' "The host virtual environment is missing." >&2
    exit 1
  fi
  exec venv/bin/python -u -m workflow.daily_pipeline "$@"
fi
exec bash deployment/worker/compose.sh run "$@"
