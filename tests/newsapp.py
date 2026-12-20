"""Shared helpers for the news tests: import the app's modules and pin the clock.

Every test passes its own "now" to the code under test, so nothing depends on
the wall clock or on the machine's time zone. Temporary files go under /tmp
only: CI mounts the repo read-only.
"""

import copy
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(REPO, "stacks", "news", "app")
FIXTURES = os.path.join(REPO, "tests", "fixtures")
sys.path.insert(0, APP_DIR)

import build  # noqa: E402
import scheduler  # noqa: E402

NEW_YORK = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
# 04:30 EST on 19 Dec 2026: the first build slot, ten minutes after the 04:20 status run.
NOW = dt.datetime(2026, 12, 19, 4, 30, tzinfo=NEW_YORK)
TMP_ROOT = "/tmp"


def paper(**homelab_overrides):
    """The real paper.yaml (so the thresholds are the real ones), with My Day's homelab settings overridden."""
    p = copy.deepcopy(build.load_paper(os.path.join(REPO, "stacks", "news", "paper.yaml")))
    p["my_day"]["homelab"].update(homelab_overrides)
    return p


def status():
    """A fresh copy of the made-up status.json, in the format homelab-status.py writes."""
    with open(os.path.join(FIXTURES, "status.json"), encoding="utf-8") as f:
        return json.load(f)


__all__ = ["build", "scheduler", "NEW_YORK", "UTC", "NOW", "TMP_ROOT", "paper", "status"]
