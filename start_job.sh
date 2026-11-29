#!/usr/bin/env bash
# Run the pipeline on this machine with the project virtual environment.
# Prepare the machine first with ./start_all.sh.
# Container commands live in ./start_container.sh.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
case "${1:-}" in
  worker|services)
    printf '%s\n' "Container commands moved to ./start_container.sh. Run: ./start_container.sh $*" >&2
    exit 1
    ;;
  host)
    # Accepted for older commands; the host is now the only mode of this script.
    shift
    ;;
esac
if [[ ! -x venv/bin/python ]]; then
  printf '%s\n' "The virtual environment is missing. Run ./start_all.sh to create it." >&2
  exit 1
fi
exec venv/bin/python -u -m workflow.daily_pipeline "$@"
