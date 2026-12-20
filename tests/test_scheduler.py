"""scheduler.next_slot: wall-clock slots in the paper's time zone, across both DST changes.
scheduler.run_build: a build that runs too long is stopped with everything it started."""

import contextlib
import datetime as dt
import io
import os
import sys
import tempfile
import time
import unittest

from newsapp import NEW_YORK, TMP_ROOT, UTC, paper, scheduler

FIRST = dt.time(4, 30)
RETRY = dt.time(5, 0)
EDT = dt.timedelta(hours=-4)
EST = dt.timedelta(hours=-5)

# America/New_York's changes, at 02:00 local time.
SPRING = [dt.date(2026, 3, 8), dt.date(2027, 3, 14)]
FALL = [dt.date(2026, 11, 1), dt.date(2027, 11, 7)]


def utc(*args):
    return dt.datetime(*args, tzinfo=UTC)


def slots(now, n):
    """The next n (local time, UTC offset, kind) after now, as the scheduler walks them."""
    out = []
    for _ in range(n):
        slot, kind = scheduler.next_slot(now, NEW_YORK, FIRST, RETRY)
        local = slot.astimezone(NEW_YORK)
        out.append((local.replace(tzinfo=None), local.utcoffset(), kind))
        now = slot
    return out


class NextSlot(unittest.TestCase):
    def test_spring_forward(self):
        for day in SPRING:
            with self.subTest(day=day):
                before = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(12), tzinfo=UTC)
                self.assertEqual(slots(before, 4), [
                    (dt.datetime.combine(day, FIRST), EDT, "first"),
                    (dt.datetime.combine(day, RETRY), EDT, "retry"),
                    (dt.datetime.combine(day + dt.timedelta(days=1), FIRST), EDT, "first"),
                    (dt.datetime.combine(day + dt.timedelta(days=1), RETRY), EDT, "retry"),
                ])

    def test_fall_back(self):
        for day in FALL:
            with self.subTest(day=day):
                before = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(12), tzinfo=UTC)
                self.assertEqual(slots(before, 4), [
                    (dt.datetime.combine(day, FIRST), EST, "first"),
                    (dt.datetime.combine(day, RETRY), EST, "retry"),
                    (dt.datetime.combine(day + dt.timedelta(days=1), FIRST), EST, "first"),
                    (dt.datetime.combine(day + dt.timedelta(days=1), RETRY), EST, "retry"),
                ])

    def test_utc_instants_around_the_changes(self):
        # The day before spring forward 04:30 is 09:30 UTC, on the day 08:30 UTC: 23 h apart.
        self.assertEqual(scheduler.next_slot(utc(2026, 3, 7, 10, 0), NEW_YORK, FIRST, RETRY)[0],
                         utc(2026, 3, 8, 8, 30))
        # Fall back: 08:30 UTC the day before, 09:30 UTC on the day, 25 h apart.
        self.assertEqual(scheduler.next_slot(utc(2026, 10, 31, 9, 0), NEW_YORK, FIRST, RETRY)[0],
                         utc(2026, 11, 1, 9, 30))

    def test_during_the_skipped_and_repeated_hours(self):
        # 02:30 doesn't exist on 8 Mar 2026; 01:30 happens twice on 1 Nov 2026. Both lead to that day's 04:30.
        self.assertEqual(scheduler.next_slot(utc(2026, 3, 8, 7, 30), NEW_YORK, FIRST, RETRY),
                         (dt.datetime(2026, 3, 8, 4, 30, tzinfo=NEW_YORK), "first"))
        for hour in (5, 6):      # 01:30 EDT, then 01:30 EST
            with self.subTest(hour=hour):
                self.assertEqual(scheduler.next_slot(utc(2026, 11, 1, hour, 30), NEW_YORK, FIRST, RETRY),
                                 (dt.datetime(2026, 11, 1, 4, 30, tzinfo=NEW_YORK), "first"))

    def test_a_slot_at_exactly_now_is_skipped(self):
        first = dt.datetime(2026, 12, 19, 4, 30, tzinfo=NEW_YORK)
        retry = dt.datetime(2026, 12, 19, 5, 0, tzinfo=NEW_YORK)
        self.assertEqual(scheduler.next_slot(first, NEW_YORK, FIRST, RETRY), (retry, "retry"))
        self.assertEqual(scheduler.next_slot(retry, NEW_YORK, FIRST, RETRY)[0],
                         dt.datetime(2026, 12, 20, 4, 30, tzinfo=NEW_YORK))

    def test_now_in_another_time_zone(self):
        # The scheduler passes UTC; the answer is the same instant whatever zone "now" is in.
        now = dt.datetime(2026, 12, 19, 3, 0, tzinfo=NEW_YORK)
        self.assertEqual(scheduler.next_slot(now, NEW_YORK, FIRST, RETRY),
                         scheduler.next_slot(now.astimezone(UTC), NEW_YORK, FIRST, RETRY))


class PaperSchedule(unittest.TestCase):
    """The docstring's promise: the configured times are never skipped or repeated by a DST change."""

    def test_configured_times_exist_exactly_once_every_day(self):
        sched = paper()["schedule"]
        tz = scheduler.ZoneInfo(sched["timezone"])
        for name in ("time", "retry"):
            t = dt.time.fromisoformat(sched[name])
            day = dt.date(2026, 1, 1)
            while day < dt.date(2028, 1, 1):
                local = dt.datetime.combine(day, t, tzinfo=tz)
                # Skipped: the time doesn't survive a round trip through UTC.
                # Repeated: fold=0 and fold=1 give different offsets.
                with self.subTest(name=name, day=day):
                    self.assertEqual(local.astimezone(UTC).astimezone(tz).replace(tzinfo=None),
                                     local.replace(tzinfo=None))
                    self.assertEqual(local.utcoffset(), local.replace(fold=1).utcoffset())
                day += dt.timedelta(days=1)


def alive(pid):
    """True while pid runs. A zombie counts as gone: in CI's container nothing reaps orphans."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as f:
            state = f.read().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state not in ("Z", "X")


def wait_gone(pid, seconds=5.0):
    end = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


class RunBuild(unittest.TestCase):
    """A fake build (sh) that starts a child (sleep), like build.py starting ebook-convert."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.pidfile = os.path.join(self.tmp.name, "child.pid")
        self.work_root = os.path.join(self.tmp.name, "pocket-news")
        os.makedirs(os.path.join(self.work_root, "build-abc123", "pass1"))
        open(os.path.join(self.work_root, "build.lock"), "w").close()

    def tearDown(self):
        self.tmp.cleanup()

    def run_build(self, script, limit, grace=1):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = scheduler.run_build(["sh", "-c", script], limit=limit, grace=grace,
                                       work_root=self.work_root)
        return code, out.getvalue()

    def child_pid(self):
        with open(self.pidfile, encoding="ascii") as f:
            return int(f.read())

    def test_a_build_that_finishes_keeps_its_exit_code(self):
        code, log = self.run_build("exit 3", limit=30)
        self.assertEqual(code, 3)
        self.assertIn("build finished with exit code 3", log)
        # Nothing is cleaned up after a build that ended on its own (it cleans up itself).
        self.assertTrue(os.path.isdir(os.path.join(self.work_root, "build-abc123")))

    def test_a_stuck_build_is_stopped_with_its_child(self):
        code, log = self.run_build(f"sleep 60 & echo $! > {self.pidfile}; wait", limit=1)
        self.assertEqual(code, 1)
        self.assertIn("build stopped after", log)
        self.assertTrue(wait_gone(self.child_pid()), "the child outlived the build")
        self.assertEqual(sorted(os.listdir(self.work_root)), ["build.lock"])
        self.assertIn("build-abc123", log)

    def test_a_child_that_ignores_sigterm_is_killed(self):
        # The child inherits the ignored SIGTERM, so only the SIGKILL to the group stops it.
        code, _ = self.run_build(f"trap '' TERM; sleep 60 & echo $! > {self.pidfile}; wait", limit=1)
        self.assertEqual(code, 1)
        self.assertTrue(wait_gone(self.child_pid()), "a child ignoring SIGTERM survived")

    def test_the_build_gets_its_own_process_group(self):
        # No ps in CI's Debian slim base: Python prints its process group (the same as sh's).
        code, _ = self.run_build(
            f"{sys.executable} -c 'import os; print(os.getpgrp())' > {self.pidfile}", limit=30)
        self.assertEqual(code, 0)
        self.assertNotEqual(self.child_pid(), os.getpgrp())

    def test_the_limits_agree(self):
        # The build's own passes end before the scheduler's limit, leaving time to finish.
        b = scheduler.build
        self.assertGreater(b.FINISH_RESERVE, 0)
        self.assertLess(b.PASS_LIMIT + b.MIN_PASS, b.BUILD_LIMIT - b.FINISH_RESERVE)
        # The 04:30 build is stopped before the 05:00 retry.
        sched = paper()["schedule"]
        gap = (dt.datetime.combine(dt.date(2026, 12, 19), dt.time.fromisoformat(sched["retry"]))
               - dt.datetime.combine(dt.date(2026, 12, 19), dt.time.fromisoformat(sched["time"])))
        self.assertLess(b.BUILD_LIMIT + scheduler.STOP_GRACE * 2, gap.total_seconds())


if __name__ == "__main__":
    unittest.main()
