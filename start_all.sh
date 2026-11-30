#!/usr/bin/env bash
# Start everything the host workflow needs, in order: the Python virtual
# environment, PostgreSQL, debugging Chrome with the saved searches, and the
# Job Library. A component that is already running is left as it is.
# The container equivalent is ./start_container.sh worker up.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
python="venv/bin/python"
cdp_url="http://127.0.0.1:9222"
web_port="${JOB_WEB_PORT:-8765}"
web_url="http://127.0.0.1:${web_port}"
web_log="local/web-host.log"
pg_host=""
pg_port=""

say() { printf '%s\n' "$@"; }

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

usage() {
  say "Usage: ./start_all.sh [start|status|stop] [--no-open]" \
    "" \
    "  start      Prepare the virtual environment, then start PostgreSQL, debugging" \
    "             Chrome and the Job Library, and open the Job Library. Default." \
    "  status     Report each component without starting or stopping anything." \
    "  stop       Stop the Job Library. PostgreSQL, Chrome and the scheduler keep running." \
    "  --no-open  Do not open the Job Library in the default browser." \
    "" \
    "Set JOB_WEB_PORT to use a Job Library port other than 8765." \
    "Run the pipeline afterwards with ./start_job.sh."
}

wait_for() {
  local description="$1"
  shift
  local attempt
  for ((attempt = 0; attempt < 30; attempt++)); do
    if "$@"; then
      return 0
    fi
    sleep 1
  done
  fail "$description did not become ready."
}

# Virtual environment

venv_ready() {
  [[ -x "$python" ]] && "$python" -c 'import psycopg, playwright, docx' 2>/dev/null
}

ensure_venv() {
  if venv_ready; then
    say "Virtual environment: ready (venv/)."
    return
  fi
  if [[ ! -x "$python" ]]; then
    command -v python3 >/dev/null || fail "python3 is missing from PATH. Install Python 3.12 or later."
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
      fail "Python 3.12 or later is required. Found $(python3 --version 2>&1)."
    say "Virtual environment: creating venv/."
    python3 -m venv venv
  fi
  say "Virtual environment: installing requirements.txt."
  "$python" -m pip install --quiet --disable-pip-version-check -r requirements.txt
  venv_ready || fail "The virtual environment is missing required packages after installation."
  say "Virtual environment: ready (venv/)."
}

# PostgreSQL

database_option() {
  "$python" -c 'import sys; from storage.postgres import database_options; print(database_options()[sys.argv[1]])' "$1"
}

load_database_target() {
  pg_host="$(database_option host)"
  pg_port="$(database_option port)"
}

postgres_ready() {
  pg_isready -q -t 1 -h "$pg_host" -p "$pg_port"
}

database_summary() {
  "$python" -c 'from storage.postgres import connect, database_options
with connect() as conn:
    count = conn.execute("SELECT count(*) FROM public.linkedin_job_captures").fetchone()[0]
print("database %s, %s captures" % (database_options()["dbname"], count))' 2>/dev/null
}

ensure_postgres() {
  command -v pg_isready >/dev/null || fail "pg_isready is missing from PATH. Add the PostgreSQL tools to PATH."
  load_database_target
  if ! postgres_ready; then
    case "$pg_host" in
      localhost|127.0.0.1|::1) ;;
      *) fail "PostgreSQL at $pg_host:$pg_port is unavailable. Start it on its host and try again." ;;
    esac
    if [[ "$pg_port" == "5432" ]]; then
      command -v brew >/dev/null || fail "Homebrew is required to start the local PostgreSQL service."
      say "PostgreSQL: starting postgresql@17 with Homebrew."
      brew services start postgresql@17 >/dev/null
    else
      say "PostgreSQL: starting the container database."
      bash deployment/local/compose.sh up
    fi
    wait_for "PostgreSQL at $pg_host:$pg_port" postgres_ready
  fi
  local summary
  summary="$(database_summary)" ||
    fail "PostgreSQL is running at $pg_host:$pg_port, but the Job Library schema could not be read. See the host setup section in README.md."
  say "PostgreSQL: ready at $pg_host:$pg_port ($summary)."
}

# Debugging Chrome

chrome_ready() {
  curl --noproxy '*' -fsS --max-time 1 "$cdp_url/json/version" 2>/dev/null |
    "$python" -c 'import json, sys; sys.exit(not json.load(sys.stdin).get("webSocketDebuggerUrl"))' 2>/dev/null
}

ensure_chrome() {
  if chrome_ready; then
    say "Debugging Chrome: already running on port 9222. Open tabs were left unchanged."
    return
  fi
  say "Debugging Chrome: starting and opening the saved searches."
  bash collector/start_collection.sh --browser-only
  say "Debugging Chrome: ready on port 9222. Sign in to each job board if prompted."
}

# Job Library

web_ready() {
  curl --noproxy '*' -fsS --max-time 2 "$web_url/healthz" >/dev/null 2>&1
}

web_pid() {
  lsof -nP -tiTCP:"$web_port" -sTCP:LISTEN 2>/dev/null | head -n 1 || true
}

is_job_library() {
  case "$(ps -o command= -p "$1" 2>/dev/null)" in
    *jobs_web.py*|*web.app*) return 0 ;;
    *) return 1 ;;
  esac
}

ensure_web() {
  if web_ready; then
    say "Job Library: already running at $web_url."
    return
  fi
  local pid
  pid="$(web_pid)"
  if [[ -n "$pid" ]]; then
    if is_job_library "$pid"; then
      fail "The Job Library is running (pid $pid) but its health check fails. See $web_log."
    fi
    fail "Port $web_port is in use by another program (pid $pid). Stop it or set JOB_WEB_PORT."
  fi
  mkdir -p "$(dirname "$web_log")"
  nohup "$python" -u jobs_web.py --port "$web_port" >>"$web_log" 2>&1 </dev/null &
  disown 2>/dev/null || true
  local attempt
  for ((attempt = 0; attempt < 30; attempt++)); do
    if web_ready; then
      say "Job Library: started at $web_url. Log: $web_log."
      return
    fi
    sleep 1
  done
  printf '%s\n' "The Job Library did not become ready. Last log lines:" >&2
  tail -n 5 "$web_log" >&2 || true
  exit 1
}

stop_web() {
  local pid
  pid="$(web_pid)"
  if [[ -z "$pid" ]]; then
    say "Job Library: not running."
    return
  fi
  is_job_library "$pid" || fail "Port $web_port belongs to another program (pid $pid). Nothing was stopped."
  kill "$pid"
  local attempt
  for ((attempt = 0; attempt < 10; attempt++)); do
    if [[ -z "$(web_pid)" ]]; then
      say "Job Library: stopped."
      return
    fi
    sleep 1
  done
  fail "The Job Library (pid $pid) did not stop."
}

# Scheduler and model CLI are reported only. Neither is started here.

scheduler_status() {
  command -v launchctl >/dev/null && command -v plutil >/dev/null || return 0
  local plist contents label
  for plist in "$HOME"/Library/LaunchAgents/*.plist; do
    [[ -f "$plist" ]] || continue
    contents="$(plutil -p "$plist" 2>/dev/null || true)"
    case "$contents" in
      *workflow.scheduler*) ;;
      *) continue ;;
    esac
    case "$contents" in
      *"$root"*) ;;
      *) continue ;;
    esac
    label="$(plutil -extract Label raw -o - "$plist" 2>/dev/null || true)"
    if launchctl print "gui/$(id -u)/$label" 2>/dev/null | grep -q 'state = running'; then
      say "Scheduler: running (launchd agent $label)."
    else
      say "Scheduler: installed but not running. Load it with: launchctl bootstrap gui/$(id -u) \"$plist\""
    fi
    return 0
  done
  say "Scheduler: no launchd agent is installed. Scheduled runs are optional."
}

codex_status() {
  if ! command -v codex >/dev/null; then
    say "Codex CLI: not on PATH in this shell. Company review, scoring and documents need it."
  elif codex login status >/dev/null 2>&1; then
    say "Codex CLI: signed in."
  else
    say "Codex CLI: installed but not signed in. Run: codex login"
  fi
}

claude_status() {
  local claude
  claude="${JOB_CLAUDE_EXECUTABLE:-$(command -v claude || true)}"
  [ -n "$claude" ] || { [ -x "$HOME/.local/bin/claude" ] && claude="$HOME/.local/bin/claude"; }
  if [ -z "$claude" ]; then
    say "Claude Code CLI: not installed. Company review, scoring and documents need it."
  elif "$claude" auth status 2>/dev/null | grep -q '"loggedIn": *true'; then
    say "Claude Code CLI: signed in."
  else
    say "Claude Code CLI: installed but not signed in. Run: claude auth login"
  fi
}

# Report the assistants that the model settings actually use.
model_status() {
  local providers
  providers="$("$python" -c 'from core.model import TASKS, provider_for; print(" ".join(sorted({provider_for(task) for task in TASKS})))' 2>/dev/null || echo codex)"
  say "Model provider: $providers (config/workflow.toml, or JOB_MODEL_PROVIDER for one run)."
  case " $providers " in *" codex "*) codex_status ;; esac
  case " $providers " in *" claude "*) claude_status ;; esac
}

status() {
  if ! venv_ready; then
    say "Virtual environment: missing or incomplete. Run ./start_all.sh to prepare it."
    return
  fi
  say "Virtual environment: ready (venv/)."
  load_database_target
  if command -v pg_isready >/dev/null && postgres_ready; then
    say "PostgreSQL: ready at $pg_host:$pg_port ($(database_summary || printf '%s' 'schema could not be read'))."
  else
    say "PostgreSQL: not running at $pg_host:$pg_port."
  fi
  if chrome_ready; then
    say "Debugging Chrome: running on port 9222."
  else
    say "Debugging Chrome: not running."
  fi
  if web_ready; then
    say "Job Library: running at $web_url."
  else
    say "Job Library: not running."
  fi
  scheduler_status
  model_status
}

action="start"
open_browser=true
while (($#)); do
  case "$1" in
    start|status|stop) action="$1" ;;
    --no-open) open_browser=false ;;
    -h|--help)
      usage
      exit 0
      ;;
    *) fail "Unknown option: $1. Use ./start_all.sh --help." ;;
  esac
  shift
done

case "$action" in
  status)
    status
    ;;
  stop)
    stop_web
    say "PostgreSQL, debugging Chrome and the scheduler were left running."
    ;;
  start)
    ensure_venv
    ensure_postgres
    ensure_chrome
    ensure_web
    scheduler_status
    model_status
    say "" "Everything is ready. Run the pipeline with ./start_job.sh."
    if "$open_browser"; then
      if command -v open >/dev/null; then
        open "$web_url"
      else
        say "Open $web_url in a browser."
      fi
    fi
    ;;
esac
