#!/usr/bin/env bash
# Run the pipeline and its services in Docker Compose.
# The host equivalent is ./start_job.sh.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
case "${1:-}" in
  worker)
    shift
    exec bash deployment/worker/compose.sh "$@"
    ;;
  services)
    shift
    exec bash deployment/local/compose.sh "$@"
    ;;
  help|-h|--help)
    printf '%s\n' "Usage: ./start_container.sh [pipeline arguments]" \
      "       ./start_container.sh worker <action>" \
      "       ./start_container.sh services <action>" \
      "" \
      "Without worker or services, the pipeline runs once in a Compose worker." \
      "See ./start_container.sh worker help and ./start_container.sh services help."
    exit 0
    ;;
esac
exec bash deployment/worker/compose.sh run "$@"
