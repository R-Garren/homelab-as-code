#!/usr/bin/env python3
# Managed by Ansible (role: homelab_status). Local edits are overwritten.
"""Write the homelab's health to status.json for Pocket News's My Day page (ADR 0011).

Runs as root from homelab-status.timer, so the news container needs no Docker socket and
no secret: it only reads this file through a read-only mount. Standard library only.
Every section is checked on its own; one that fails becomes {"error": "..."} and the rest
are still written. The file holds no secrets: names, counts, times and public facts only.
"""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile

CONFIG = os.environ.get("HOMELAB_STATUS_CONFIG", "/etc/homelab-status.json")
SCHEMA = 1

# Pi-hole v6 (FTL src/datastructure.c, is_blocked()): the query statuses that count as blocked.
PIHOLE_BLOCKED = (1, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 18)


def now():
    return dt.datetime.now().astimezone()


def iso(t):
    return t.isoformat(timespec="seconds")


def run(cmd, timeout=30, stdin=None):
    """Run a command and return its stdout; raise with its stderr on failure."""
    res = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        msg = (res.stderr or res.stdout).strip().splitlines()
        raise RuntimeError(f"{cmd[0]} exited {res.returncode}: {msg[-1] if msg else ''}"[:200])
    return res.stdout


def containers(_cfg):
    ids = run(["docker", "ps", "-aq"]).split()
    if not ids:
        return []
    out = []
    for c in json.loads(run(["docker", "inspect", *ids])):
        state = c.get("State", {})
        out.append({
            "name": c.get("Name", "").lstrip("/"),
            "state": state.get("Status"),                               # running, exited, restarting...
            "health": (state.get("Health") or {}).get("Status"),        # healthy, unhealthy, starting, or None
            "restarts": c.get("RestartCount", 0),
            "started": state.get("StartedAt"),
        })
    return sorted(out, key=lambda c: c["name"])


def uptime(_cfg):
    with open("/proc/uptime", encoding="ascii") as f:
        seconds = int(float(f.read().split()[0]))
    return {"boot": iso(now() - dt.timedelta(seconds=seconds)), "seconds": seconds}


def updates(_cfg):
    out = {"reboot_required": os.path.exists("/var/run/reboot-required"), "reboot_packages": []}
    if os.path.exists("/var/run/reboot-required.pkgs"):
        with open("/var/run/reboot-required.pkgs", encoding="utf-8") as f:
            out["reboot_packages"] = sorted({line.strip() for line in f if line.strip()})
    apt_check = "/usr/lib/update-notifier/apt-check"
    if os.path.exists(apt_check):
        # apt-check prints "<updates>;<security updates>" on stderr
        res = subprocess.run([apt_check], capture_output=True, text=True, timeout=120)
        m = re.search(r"(\d+);(\d+)", res.stderr)
        if not m:
            raise RuntimeError(f"apt-check printed {res.stderr.strip()[:100]!r}")
        out.update(pending=int(m.group(1)), security=int(m.group(2)), source="apt-check")
    else:
        # Simulation only (-s): reads the package lists the apt timers keep up to date, changes nothing.
        sim = run(["apt-get", "-s", "-o", "Debug::NoLocking=1", "dist-upgrade"], timeout=120)
        inst = [line for line in sim.splitlines() if line.startswith("Inst ")]
        out.update(pending=len(inst), security=sum("-security" in line for line in inst), source="apt-get -s")
    return out


def disks(_cfg):
    out = []
    root_dev = os.stat("/").st_dev
    for path in ("/", "/var/lib/docker"):
        if path != "/" and (not os.path.isdir(path) or os.stat(path).st_dev == root_dev):
            continue          # on the root filesystem: already counted
        st = os.statvfs(path)
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        avail = st.f_bavail * st.f_frsize
        out.append({"path": path, "used_pct": round(100 * used / (used + avail), 1) if used + avail else 0.0,
                    "free_gb": round(avail / 1e9, 1)})
    return out


def backup(cfg):
    """Last night's backup, from its archives (they survive the 04:00 reboot) and from the journal."""
    stamps = {}
    pat = re.compile(r"^(?P<vol>.+)_(?P<stamp>\d{4}-\d{2}-\d{2}_\d{4})\.tar\.gz$")
    for name in os.listdir(cfg["backup_dir"]):
        m = pat.match(name)
        if m and m.group("vol") in cfg["backup_volumes"]:
            stamps.setdefault(m.group("stamp"), set()).add(m.group("vol"))
    out = {"expected": len(cfg["backup_volumes"])}
    if stamps:
        last = max(stamps)
        ran = dt.datetime.strptime(last, "%Y-%m-%d_%H%M").astimezone()
        out.update(ran=iso(ran), archives=len(stamps[last]))
    else:
        out.update(ran=None, archives=0)
    # The journal says whether the last run finished; systemd logs "Failed with result" when it didn't.
    journal, journal_error = "none", None
    try:
        lines = run(["journalctl", "-u", cfg["backup_unit"], "--since", "-30h", "-o", "cat", "--no-pager"]).splitlines()
        for line in lines:
            if line.startswith("Backup finished"):
                journal = "finished"
            elif "Failed with result" in line or "Failed to start" in line:
                journal = "failed"
    except Exception as e:  # noqa: BLE001 - the archives still tell most of it
        journal_error = str(e)[:200]
    out["journal"] = journal
    if journal_error:
        out["journal_error"] = journal_error
    if journal == "failed" or 0 < out["archives"] < out["expected"]:
        out["result"] = "failed"
    elif out["archives"] == 0:
        out["result"] = "missing"
    else:
        out["result"] = "ok"
    return out


def failed_units(_cfg):
    text = run(["systemctl", "list-units", "--state=failed", "--plain", "--no-legend", "--no-pager"])
    return sorted(line.split()[0] for line in text.splitlines() if line.strip())


def pihole(cfg):
    sql = ("SELECT COUNT(*), COALESCE(SUM(status IN (%s)), 0) FROM queries "
           "WHERE timestamp >= strftime('%%s','now') - 86400;" % ",".join(map(str, PIHOLE_BLOCKED)))
    text = run(["docker", "exec", cfg["pihole_container"], "pihole-FTL", "sqlite3", "-readonly",
                cfg["pihole_db"], sql]).strip()
    m = re.fullmatch(r"(\d+)\|(\d+)", text)
    if not m:
        raise RuntimeError(f"unexpected answer: {text[:100]!r}")
    queries, blocked = int(m.group(1)), int(m.group(2))
    return {"queries": queries, "blocked": blocked,
            "blocked_pct": round(100 * blocked / queries, 1) if queries else 0.0}


def wireguard(cfg):
    text = run(["docker", "exec", cfg["wireguard_container"], "wg", "show", cfg["wireguard_interface"],
                "latest-handshakes"])
    seen = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            seen[parts[0]] = int(parts[1])
    peers = []
    names = {p["public_key"]: p["name"] for p in cfg["wireguard_peers"]}
    for p in cfg["wireguard_peers"]:
        t = seen.get(p["public_key"])
        peers.append({"name": p["name"], "in_tunnel": t is not None,
                      "last_handshake": iso(dt.datetime.fromtimestamp(t).astimezone()) if t else None})
    unknown = sum(1 for key in seen if key not in names)
    return {"peers": peers, "unknown_peers": unknown}


def certificate(cfg):
    """What NPM actually serves on 443 for the host name, not a copy on disk.
    An empty cert_host turns the check off (the test VM's NPM has no HTTPS hosts)."""
    host, port = cfg.get("cert_host"), int(cfg["cert_port"])
    if not host:
        return {"checked": False}
    res = subprocess.run(["openssl", "s_client", "-connect", f"127.0.0.1:{port}", "-servername", host],
                         input="", capture_output=True, text=True, timeout=20)
    pem = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", res.stdout, re.S)
    if not pem:
        raise RuntimeError(f"no certificate on 127.0.0.1:{port} for {host}")
    text = run(["openssl", "x509", "-noout", "-enddate", "-subject"], stdin=pem.group(0))
    end = re.search(r"notAfter=(.+)", text).group(1).strip()
    not_after = dt.datetime.strptime(end, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=dt.timezone.utc)
    subject = re.search(r"subject=(.*)", text)
    return {"host": host, "subject": subject.group(1).strip() if subject else None,
            "not_after": not_after.date().isoformat(),
            "days_left": (not_after - now()).days}


SECTIONS = [("containers", containers), ("uptime", uptime), ("updates", updates), ("disks", disks),
            ("backup", backup), ("failed_units", failed_units), ("pihole", pihole),
            ("wireguard", wireguard), ("certificate", certificate)]


def main():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    status = {"schema": SCHEMA, "generated": iso(now())}
    for name, check in SECTIONS:
        try:
            status[name] = check(cfg)
        except Exception as e:  # noqa: BLE001 - one broken check must not hide the others
            status[name] = {"error": f"{type(e).__name__}: {e}"[:240]}
            print(f"{name}: {status[name]['error']}", file=sys.stderr)
    # Written to a temporary file and renamed, so the paper never reads half a file.
    # The folder is mounted (not the file), so the rename shows inside the container.
    os.makedirs(cfg["status_dir"], exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".status-", suffix=".json", dir=cfg["status_dir"])
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(cfg["status_dir"], "status.json"))
    errors = [n for n, _ in SECTIONS if isinstance(status[n], dict) and "error" in status[n]]
    print(f"status.json written: {len(SECTIONS) - len(errors)} of {len(SECTIONS)} checks"
          + (f", errors in: {', '.join(errors)}" if errors else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
