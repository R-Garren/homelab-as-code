"""scheduler.next_slot: wall-clock slots in the paper's time zone, across both DST changes."""

import datetime as dt
import unittest

from newsapp import NEW_YORK, UTC, paper, scheduler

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


if __name__ == "__main__":
    unittest.main()
