"""My Day's homelab lines: build.read_status and build.homelab_lines, with a made-up status.json.

"now" is always passed in (NOW, 04:30 EST on 19 Dec 2026), so the results don't
depend on the wall clock or on the machine's time zone.
"""

import datetime as dt
import json
import os
import tempfile
import unittest

from newsapp import NEW_YORK, NOW, TMP_ROOT, UTC, build, paper, status

HEALTHY = [
    (True, "Containers: 3 of 3 healthy", []),
    (True, "Last boot 04:00 today, up 20 min", []),
    (True, "Updates: 0 pending (0 security), no reboot needed", []),
    (True, "Disk: / 41% used", []),
    (True, "Backup: ran 02:30 today, 4 of 4 volumes", []),
    (True, "Failed units: 0", []),
    (True, "Pi-hole: 12,345 queries, 10.0% blocked (24 h)", []),
    (True, "WireGuard: phone 1 h ago", []),
    (True, "Certificate: 369 days left (23 Dec 2027)", []),
]


class ReadStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.path = os.path.join(self.tmp.name, "status.json")
        self.paper = paper(status_file=self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def generated_at(self, when):
        s = status()
        s["generated"] = when.isoformat()
        self.write(s)

    def test_ok(self):
        self.write(status())
        got, reason = build.read_status(self.paper, now=NOW)
        self.assertIsNone(reason)
        self.assertEqual(got, status())

    def test_not_configured(self):
        p = paper()
        del p["my_day"]["homelab"]
        self.assertEqual(build.read_status(p, now=NOW), (None, "not configured"))

    def test_missing(self):
        self.assertEqual(build.read_status(self.paper, now=NOW), (None, f"{self.path} is missing"))

    def test_broken_json(self):
        self.write('{"schema": 1, "generated": ')
        got, reason = build.read_status(self.paper, now=NOW)
        self.assertIsNone(got)
        self.assertTrue(reason.startswith(f"{self.path} is unreadable: JSONDecodeError"), reason)

    def test_no_generated_time(self):
        s = status()
        del s["generated"]
        self.write(s)
        got, reason = build.read_status(self.paper, now=NOW)
        self.assertIsNone(got)
        self.assertTrue(reason.startswith(f"{self.path} is unreadable: KeyError"), reason)

    def test_wrong_schema(self):
        s = status()
        s["schema"] = 2
        self.write(s)
        self.assertEqual(build.read_status(self.paper, now=NOW), (None, "schema 2, not 1"))
        self.write("[]")
        self.assertEqual(build.read_status(self.paper, now=NOW), (None, "schema ?, not 1"))

    def test_no_time_zone(self):
        self.generated_at(dt.datetime(2026, 12, 19, 4, 20))
        self.assertEqual(build.read_status(self.paper, now=NOW), (None, "the generated time has no time zone"))

    def test_too_old(self):
        self.assertEqual(float(self.paper["my_day"]["homelab"]["max_age_hours"]), 2)
        self.generated_at(NOW - dt.timedelta(hours=3))
        got, reason = build.read_status(self.paper, now=NOW)
        self.assertIsNone(got)
        self.assertEqual(reason, "status.json is 3.0 h old (written 2026-12-19T01:30:00-05:00)")

    def test_exactly_max_age_is_fresh(self):
        self.generated_at(NOW - dt.timedelta(hours=2))
        self.assertIsNone(build.read_status(self.paper, now=NOW)[1])

    def test_written_in_utc_read_in_new_york(self):
        self.generated_at((NOW - dt.timedelta(minutes=10)).astimezone(UTC))
        self.assertIsNone(build.read_status(self.paper, now=NOW)[1])

    def test_in_the_future(self):
        self.generated_at(NOW + dt.timedelta(hours=1))
        self.assertEqual(build.read_status(self.paper, now=NOW),
                         (None, "status.json is dated in the future (2026-12-19T05:30:00-05:00)"))

    def test_slightly_ahead_is_tolerated(self):
        # Up to 6 minutes of clock skew between the host and the container.
        self.generated_at(NOW + dt.timedelta(minutes=5))
        self.assertIsNone(build.read_status(self.paper, now=NOW)[1])


class HomelabLines(unittest.TestCase):
    def setUp(self):
        self.paper = paper()
        self.status = status()

    def lines(self, now=NOW):
        return build.homelab_lines(self.paper, self.status, now=now)

    def line(self, prefix):
        found = [ln for ln in self.lines() if ln[1].startswith(prefix)]
        self.assertEqual(len(found), 1, f"one line starting {prefix!r} in {self.lines()}")
        return found[0]

    def test_healthy(self):
        self.assertEqual(self.lines(), HEALTHY)

    def test_now_in_utc_gives_the_same_lines(self):
        self.assertEqual(self.lines(now=NOW.astimezone(UTC)), HEALTHY)

    def test_times_are_shown_in_the_papers_time_zone(self):
        self.status["backup"]["ran"] = "2026-12-19T07:30:00+00:00"
        self.assertEqual(self.line("Backup")[1], "Backup: ran 02:30 today, 4 of 4 volumes")

    def test_missing_section(self):
        del self.status["pihole"]
        self.assertEqual(self.line("Pi-hole"), (False, "Pi-hole: not in the status file", []))

    def test_error_section(self):
        self.status["certificate"] = {"error": "RuntimeError: no certificate on 127.0.0.1:443 \u2014 for npm"}
        self.assertEqual(self.line("Certificate"), (
            False, "Certificate: could not be checked",
            ["RuntimeError: no certificate on 127.0.0.1:443 ? for npm"]))

    def test_check_turned_off(self):
        self.status["certificate"] = {"checked": False}
        self.assertEqual(self.lines(), HEALTHY[:-1])

    def test_odd_value_is_a_check_not_a_crash(self):
        self.status["uptime"] = "bogus"
        ok, text, details = self.line("Uptime")
        self.assertEqual((ok, text), (False, "Uptime: could not be read"))
        self.assertTrue(details[0].startswith("TypeError"), details)

    def test_containers(self):
        self.status["containers"] += [
            {"name": "news", "state": "exited", "health": None, "restarts": 0},
            {"name": "npm", "state": "running", "health": "unhealthy", "restarts": 2},
        ]
        self.assertEqual(self.line("Containers"), (
            False, "Containers: 3 of 5 healthy", ["news: exited", "npm: unhealthy, 2 restarts"]))

    def test_updates_reboot_and_security(self):
        self.status["updates"].update(reboot_required=True, pending=9, security=1,
                                      reboot_packages=["dbus", "libc6", "linux-base", "linux-image",
                                                       "pkg-e", "pkg-f", "pkg-g"])
        self.assertEqual(self.line("Updates"), (
            False, "Updates: 9 pending (1 security), reboot needed",
            ["Reboot needed for: dbus, libc6, linux-base, linux-image, pkg-e and 2 more",
             "1 security update waiting"]))

    def test_disk_threshold(self):
        self.assertEqual(float(self.paper["my_day"]["homelab"]["disk_check_pct"]), 85)
        self.status["disks"] = [{"path": "/", "used_pct": 84.9, "free_gb": 12.0}]
        self.assertTrue(self.line("Disk")[0])
        self.status["disks"] = [{"path": "/", "used_pct": 85.0, "free_gb": 11.9},
                                {"path": "/var/lib/docker", "used_pct": 20.0, "free_gb": 300.0}]
        self.assertEqual(self.line("Disk"), (
            False, "Disk: / 85%, /var/lib/docker 20% used", ["/: 85.0% used, 11.9 GB free"]))

    def test_backup_age(self):
        self.assertEqual(float(self.paper["my_day"]["homelab"]["backup_max_age_hours"]), 26)
        self.status["backup"]["ran"] = (NOW - dt.timedelta(hours=26)).isoformat()
        self.assertEqual(self.line("Backup"), (True, "Backup: ran 02:30 yesterday, 4 of 4 volumes", []))
        self.status["backup"]["ran"] = (NOW - dt.timedelta(hours=27)).isoformat()
        self.assertEqual(self.line("Backup"), (
            False, "Backup: ran 01:30 yesterday, 4 of 4 volumes", ["The last backup is 27 h old"]))
        self.status["backup"]["ran"] = dt.datetime(2026, 12, 15, 2, 30, tzinfo=NEW_YORK).isoformat()
        self.assertEqual(self.line("Backup")[1], "Backup: ran 02:30 15 Dec, 4 of 4 volumes")

    def test_backup_failed_or_missing(self):
        self.status["backup"].update(result="failed", journal="failed", archives=3)
        self.assertEqual(self.line("Backup"), (
            False, "Backup: ran 02:30 today, 3 of 4 volumes", ["Result: failed (journal: failed)"]))
        self.status["backup"].update(ran=None, archives=0, result="missing", journal="none")
        self.assertEqual(self.line("Backup"), (False, "Backup: no archives found", ["result: missing"]))

    def test_failed_units(self):
        self.status["failed_units"] = ["homelab-backup.service"]
        self.assertEqual(self.line("Failed units"), (False, "Failed units: 1", ["homelab-backup.service"]))

    def test_pihole_no_queries(self):
        self.status["pihole"] = {"queries": 0, "blocked": 0, "blocked_pct": 0.0}
        self.assertEqual(self.line("Pi-hole"), (
            False, "Pi-hole: 0 queries, 0.0% blocked (24 h)", ["No queries in 24 h: is anything using it?"]))

    def test_wireguard(self):
        self.status["wireguard"] = {"peers": [{"name": "phone", "in_tunnel": False, "last_handshake": None}],
                                    "unknown_peers": 1}
        self.assertEqual(self.line("WireGuard"), (
            False, "WireGuard: phone never", ["1 peer(s) in wg0 not in the inventory"]))
        self.status["wireguard"] = {"peers": [], "unknown_peers": 0}
        self.assertEqual(self.line("WireGuard"), (True, "WireGuard: no peers configured", []))

    def test_certificate_threshold(self):
        self.assertEqual(float(self.paper["my_day"]["homelab"]["cert_check_days"]), 30)
        self.status["certificate"].update(days_left=30)
        self.assertTrue(self.line("Certificate")[0])
        self.status["certificate"].update(days_left=29, not_after="2027-01-17")
        self.assertEqual(self.line("Certificate"), (
            False, "Certificate: 29 days left (17 Jan 2027)", ["Renew it: npm.example.test on 443"]))


if __name__ == "__main__":
    unittest.main()
