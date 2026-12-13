"""Run the configured pipeline at Sydney wall-clock times."""
from datetime import datetime, time
import os
from pathlib import Path
import subprocess
import sys
from time import sleep
from zoneinfo import ZoneInfo

SYDNEY = ZoneInfo("Australia/Sydney")
SCHEDULED_SOURCES = ("linkedin", "seek", "indeed", "yeeyi", "freeoz", "oursteps", "sydneytoday", "careers", "linkedinposts")


def claim_slot(directory, now, times):
    slot = now.strftime("%H:%M")
    if slot not in times:
        return False
    marker = directory / now.strftime("%Y-%m-%d-%H%M")
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        return False
    return True


def main():
    os.umask(0o077)
    times = {time.fromisoformat(value.strip()).strftime("%H:%M")
             for value in os.environ.get("JOB_SCHEDULE_TIMES", "07:00,13:30").split(",")}
    directory = Path(os.environ["JOB_RUN_DIR"]) / "schedule"
    directory.mkdir(parents=True, exist_ok=True)
    print(f"Scheduler ready (Australia/Sydney): {', '.join(sorted(times))}", flush=True)
    while True:
        now = datetime.now(SYDNEY)
        if claim_slot(directory, now, times):
            print(f"Scheduled run starting at {now.isoformat()}", flush=True)
            command = ([sys.executable, "-u", "-m", "workflow.daily_pipeline"]
                       if os.environ.get("JOB_SCHEDULE_RUNTIME") == "host"
                       else [sys.executable, "-m", "workflow.worker", "run"])
            result = subprocess.run([
                *command,
                *(argument for source in SCHEDULED_SOURCES for argument in ("--source", source)),
            ], check=False, env={**os.environ, "JOB_RUN_TRIGGER": "scheduled", "JOB_RUN_SLOT": now.strftime("%H:%M")})
            print(f"Scheduled run finished with exit code {result.returncode}", flush=True)
        sleep(5)


if __name__ == "__main__":
    main()
