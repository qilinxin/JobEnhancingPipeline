# Refuse a lifecycle change that could interrupt an active pipeline container.
guard_no_worker() {
  if [[ -n "$(docker ps -q --filter label=com.docker.compose.project=jobenhancingpipeline --filter label=com.docker.compose.service=worker)" ]]; then
    printf '%s\n' 'A worker is active. Wait for completion before changing services or launching another worker.' >&2
    return 1
  fi
}
