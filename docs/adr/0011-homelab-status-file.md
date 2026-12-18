# ADR 0011: The homelab's health reaches Pocket News as a read-only status file

**Status:** Accepted · **Date:** 18 Dec 2026

## Context

Pocket News ([ADR 0010](0010-pocket-news.md)) gets a short section called **My Day**, right after Today's Reading: the local weather and the homelab's health, so I see both on the X4 each morning without opening an admin page. The health part reports nine things:

1. each container up and healthy, with its restart count
2. uptime and the last boot (so the 04:00 automatic reboot shows)
3. a pending reboot, and the pending package updates
4. disk use of `/` (and `/var/lib/docker` if it's a separate filesystem)
5. last night's 02:30 backup: when it ran and whether it worked
6. failed systemd units
7. Pi-hole over 24 hours: queries and % blocked
8. each WireGuard peer's last handshake, by name
9. days until the certificate NPM serves expires

Most of these are answered only by the Docker daemon, systemd, the journal and root-owned files. The paper is built inside the `news` container, which runs as an unprivileged user with a read-only root filesystem, no capabilities and no published port ([security baseline](../security-baseline.md)). The question is how the facts get from the host into the paper without weakening that container.

## Decisions

### 1. A root timer on the host writes a file; the container only reads it

| Option | How it works | Downside |
| --- | --- | --- |
| **A. Status file** | An Ansible role installs a script and a systemd timer. The script runs as root at 04:20, writes `/opt/homelab/status/status.json`, and the `news` stack mounts that folder **read-only** | One more role and a timer. The paper's facts are up to 10 minutes old |
| B. Docker socket in `news` | Mount `/var/run/docker.sock` and ask Docker directly | The socket is effectively root on the host: anything that can talk to it can start a container that mounts `/`. A newspaper that downloads pages from 27 websites every morning is the last container that should hold it. It also covers only item 1 |
| C. A socket proxy (e.g. `tecnativa/docker-socket-proxy`) | A second container exposes a filtered, read-only slice of the Docker API | Another image to pin and trust, still a path to the daemon, and still only item 1. Systemd, the journal, apt, the backup folder and NPM's certificate stay out of reach |
| D. The Pi-hole API, the host's `/proc`, and so on, each from the container | Give the container each credential or mount it needs | Pi-hole v6's API needs a password (a new secret in the container); the journal, the backup folder and apt need host mounts; WireGuard needs `docker exec`. The container would end up with much of the host |
| E. A monitoring stack (Prometheus, node exporter, cAdvisor) | Exporters on the host, the paper queries Prometheus | Several new long-running services, published ports or networks, and storage, for one page a day |

**Option A.** The part that needs privilege runs once a day as a short root job that Ansible owns and that writes one file; the part that faces the internet (the paper) stays unprivileged and only reads it. The `news` container gets **no Docker socket, no Pi-hole password and no other secret**, and the mount is `:ro`, so the paper can't change the file or anything else in the folder.

### 2. No secrets in the file

`status.json` holds names, counts, times and dates: container names and states, package names, disk percentages, the backup's time and result, unit names, Pi-hole totals, WireGuard **peer names** (not even their public keys) and the certificate's subject and expiry. It's `0644`, so the container's user can read it. The EPUB is served only on the LAN and over WireGuard (ADR 0010), and nothing in the file helps an attacker more than the paper's own My Day page already shows.

The script's settings (`/etc/homelab-status.json`) hold the container names, the certificate host, the backup folder and volumes, and the WireGuard peers' names and **public** keys, which the template takes from `wireguard_host_peers` and strips of everything else. Public keys are public by design ([ADR 0009](0009-wireguard-remote-access.md)).

### 3. How each item is read, without a password

| Item | Source |
| --- | --- |
| Containers | `docker ps -aq` and `docker inspect`: state, health, `RestartCount` |
| Uptime, last boot | `/proc/uptime` |
| Reboot and updates | `/var/run/reboot-required(.pkgs)`; `/usr/lib/update-notifier/apt-check` (falls back to counting `Inst` lines from `apt-get -s dist-upgrade`, a simulation) |
| Disk | `statvfs` on `/`, and `/var/lib/docker` only if it's on another device |
| Backup | The newest archive stamp in `/var/backups/homelab` and how many of the expected volumes have it (archives survive the 04:00 reboot; `systemctl show` doesn't), plus the journal's `Backup finished` or `Failed with result` line from the last 30 h |
| Failed units | `systemctl list-units --state=failed` |
| Pi-hole | `docker exec pihole pihole-FTL sqlite3 -readonly /etc/pihole/pihole-FTL.db` with one `SELECT` over the last 86 400 s |
| WireGuard | `docker exec wireguard wg show wg0 latest-handshakes`, matched to the inventory's names by public key; a key that isn't in the inventory is counted as unknown |
| Certificate | `openssl s_client -connect 127.0.0.1:443 -servername npm.home.arpa`, then `openssl x509 -enddate`: what NPM actually serves, not a copy on disk |

**Pi-hole without a password.** Read from Pi-hole v6's source (18 Dec 2026): `pihole-FTL` has SQLite's shell built in (`src/args.c`), and its long-term database has a `queries` view; the statuses counted as blocked are the ones FTL's own `is_blocked()` lists (`src/datastructure.c`). The other ways were refused: `pihole api` logs in with the session password in `/etc/pihole/cli_pw`; `pihole -c` ("Chronometer") is gone in v6; turning off `webserver.api.localAPIAuth` would weaken Pi-hole for every local client. FTL writes the database every 60 s by default, so the totals lag by up to a minute.

### 4. Each check stands alone, and the paper never waits for it

- A check that fails is written as `{"error": "..."}` for its section; the other eight are still written. The script exits 0 unless it can't write the file.
- The file is written to a temporary name and renamed, so the paper never reads half of it. The **folder** is mounted, not the file, so the rename shows inside the container.
- The paper reads the file once per build. If it's missing, unreadable, another schema, or more than 2 hours old, My Day says **"Homelab status unavailable"** and the build log has a warning. It's never an error: the paper always publishes (ADR 0010).
- On the page, each area is one line with **OK** or **CHECK**, and only CHECK lines get details. The limits are in `paper.yaml`: a disk at 85 %, a certificate under 30 days, a backup over 26 hours old or not `ok`, any container restart. A section the script couldn't check is a CHECK.
- An empty `homelab_status_cert_host` turns the certificate check off; My Day leaves that line out. The test VM's NPM has no HTTPS hosts, so the test inventory uses it; prod keeps the check.

### 5. When: 04:20, between the reboot and the paper

The timer runs at 04:20 with `Persistent=true`: after the 04:00 automatic reboot and before the 04:30 build, with the 2-hour freshness window covering the 05:00 retry. The role also runs the service once from a handler whenever the script, its settings or a unit changes, so `status.json` is current right after `site.yml` (and a run with no changes doesn't trigger it).

### 6. Root, with light hardening

The service needs root: the Docker socket, the journal, the root-only backup folder. It runs with `ProtectSystem=full` (`/usr`, `/boot` and `/etc` read-only), `PrivateTmp=yes` and `NoNewPrivileges=yes`. `ProtectSystem=strict` was not used: `apt-check` and the Docker CLI need parts of `/var`, and listing every writable path would be fragile. All nine checks passed under these settings on the test VM, so none was removed. The script is standard-library Python, installed by Ansible, `0755` root, and nothing it runs comes from pip.

## Consequences

- The internet-facing container stays as it was: unprivileged, read-only, no socket, no secrets. Its one bind mount is the status folder, read-only.
- A short root job runs daily. It can only be changed through the repo (Ansible owns the script, its settings and the units).
- The facts are about 10 minutes old when the paper is built, and up to 40 minutes at the 05:00 retry.
- After a merge, Portainer redeploys `news` with the mount before the role exists on the server. Docker creates the empty folder, and My Day says "unavailable" until `site.yml` installs the role. The order is in the [runbook](../runbooks/pocket-news.md#my-day).
- My Day makes problems visible that nothing else surfaced: on its first run it found a WireGuard peer still live on the test VM after it had been removed from the inventory (Week 12 build log, open items).

## Confirmed on the test VM (18 Dec 2026)

- `site.yml` (test inventory, stacks on `main`): first run `changed=8`, all in `homelab_status`; second run `changed=0`.
- The timer is enabled, next run 04:20; the handler's run exited 0 in about 1 s, under all three hardening settings.
- `status.json`: `0644 root:root`, all nine sections. The only error was the certificate ("no certificate on 127.0.0.1:443"): the VM's NPM refuses the TLS handshake for any name. Prod's NPM presents `CN = npm.home.arpa`, issued by `Homelab Root CA`, until 23 Dec 2027 (read-only handshake from the control node).
- A test build with the folder mounted read-only showed the weather, 8 status lines (the certificate turned off for the test inventory) and 2 CHECKs, both real: a pending reboot and the unknown WireGuard peer. `verify` passed. On the X4 (as I reported it): "It looks good on the X4."
