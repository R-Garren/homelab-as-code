#!/usr/bin/env python3
"""Pocket News container entry point (ADR 0010).

Runs calibre-server (OPDS and the web reader, read-only for everyone but this
container) and builds the paper at the time set in paper.yaml, with one retry.

Times are wall-clock times in the paper's timezone, computed with zoneinfo, so
04:30 stays 04:30 across daylight-saving changes (which happen at 02:00 and
never skip or repeat 04:30). Nothing is kept in memory between runs: after a
restart the next slot is worked out again, and the retry slot checks the
library state, so a restart between the two slots can't lose the morning paper.
"""

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

import yaml

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
import build  # noqa: E402  (same folder)

PORT = os.environ.get("POCKET_NEWS_PORT", "8080")
STOP_GRACE = 10             # seconds between SIGTERM and SIGKILL for a stuck build


def log(msg):
    print(f"[scheduler] {msg}", flush=True)


def load_schedule():
    with open(build.PAPER, encoding="utf-8") as f:
        sched = yaml.safe_load(f)["schedule"]
    tz = ZoneInfo(sched["timezone"])
    first = dt.time.fromisoformat(sched["time"])
    retry = dt.time.fromisoformat(sched["retry"])
    return tz, first, retry


def next_slot(now, tz, first, retry):
    """The next (instant, kind) after `now`, kind being 'first' or 'retry'."""
    local = now.astimezone(tz)
    for days in (0, 1, 2):
        day = local.date() + dt.timedelta(days=days)
        for when, kind in ((first, "first"), (retry, "retry")):
            slot = dt.datetime.combine(day, when, tzinfo=tz)
            if slot > now:
                return slot, kind
    raise RuntimeError("no slot found")


def built_today(tz):
    try:
        with open(os.path.join(build.STATE_DIR, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    return state.get("last_success") == dt.datetime.now(tz).date().isoformat()


def stop_group(proc, grace=STOP_GRACE):
    """Stop a process and everything it started (its process group): SIGTERM, then SIGKILL.

    The build runs ebook-convert as a child; killing build.py alone would leave that running,
    holding on to /tmp and overlapping the retry."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:      # the whole group is gone
            break
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
    proc.wait()


def run_build(cmd=None, limit=build.BUILD_LIMIT, grace=STOP_GRACE, work_root=build.WORK_ROOT):
    """Run one build in its own process group; stop the group if it takes longer than `limit`
    seconds (the 04:30 build ends before the 05:00 retry). Returns the exit code, 1 if stopped."""
    cmd = cmd or [sys.executable, os.path.join(APP_DIR, "build.py"), "build"]
    log("starting the build")
    proc = subprocess.Popen(cmd, start_new_session=True)
    try:
        code = proc.wait(timeout=limit)
        log(f"build finished with exit code {code}")
        return code
    except subprocess.TimeoutExpired:
        log(f"build stopped after {limit / 60:g} minutes; stopping its processes")
        stop_group(proc, grace)
        removed = build.remove_work_folders(work_root)
        if removed:
            log(f"removed the stopped build's work folder(s): {', '.join(removed)}")
        return 1


def ensure_library():
    if not os.path.exists(os.path.join(build.LIBRARY_DIR, "metadata.db")):
        log(f"creating an empty Calibre library in {build.LIBRARY_DIR}")
        subprocess.run(["calibredb", "--with-library", build.LIBRARY_DIR, "list"],
                       check=True, capture_output=True)


def start_server():
    cmd = ["calibre-server", "--port", PORT, "--listen-on", "0.0.0.0",
           "--enable-local-write",       # only this container may add or delete books
           "--disable-use-bonjour", build.LIBRARY_DIR]
    log(f"starting {' '.join(cmd)}")
    server = subprocess.Popen(cmd)
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/opds", timeout=5)
            log("calibre-server is answering on /opds")
            return server
        except OSError:
            if server.poll() is not None:
                raise RuntimeError(f"calibre-server exited with {server.returncode}")
            time.sleep(2)
    raise RuntimeError("calibre-server did not answer within 2 minutes")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "next":     # print the next slots, for checking
        tz, first, retry = load_schedule()
        now = dt.datetime.now(dt.timezone.utc)
        for _ in range(4):
            slot, kind = next_slot(now, tz, first, retry)
            print(f"{kind:5}  {slot.isoformat()}  ({slot.astimezone(dt.timezone.utc):%Y-%m-%d %H:%M} UTC)")
            now = slot
        return 0

    ensure_library()
    server = start_server()

    def stop(signum, _frame):
        log(f"signal {signum}: stopping calibre-server")
        server.terminate()
        try:
            server.wait(timeout=20)
        except subprocess.TimeoutExpired:
            server.kill()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    while True:
        tz, first, retry = load_schedule()
        now = dt.datetime.now(dt.timezone.utc)
        slot, kind = next_slot(now, tz, first, retry)
        log(f"next: {kind} at {slot.isoformat()}")
        while dt.datetime.now(dt.timezone.utc) < slot:
            if server.poll() is not None:
                log(f"calibre-server exited with {server.returncode}; exiting so Docker restarts us")
                return 1
            remaining = (slot - dt.datetime.now(dt.timezone.utc)).total_seconds()
            time.sleep(max(0.5, min(30.0, remaining)))
        if kind == "first" or not built_today(tz):
            run_build()
        else:
            log("today's paper is already in the library; no retry needed")


if __name__ == "__main__":
    sys.exit(main())
