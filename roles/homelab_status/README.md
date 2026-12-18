# Role: homelab_status

Writes the homelab's health to `/opt/homelab/status/status.json` once a day, for the **My Day** page of Pocket News. A systemd timer runs a small standard-library Python script as root at 04:20; the `news` container reads the file through a read-only mount and holds no Docker socket and no secret ([ADR 0011](../../docs/adr/0011-homelab-status-file.md)).

## Requirements

- Ubuntu Server 26.04 LTS on the managed host, with `python3` and `openssl` (both in the base install).
- ansible-core 2.21 or later on the control node.
- Privilege escalation: apply the role with `become: true`.
- Docker installed by the `docker` role. Apply it after `backup` in `site.yml`: it reads the backup's archives and journal, and the containers it checks come from the stacks.

## What it does

All tasks are in `tasks/main.yml`, in this order:

| Task | What it does |
| --- | --- |
| Create the status directory | `homelab_status_dir`, root-owned, mode `0755`: the `news` container's user reads it. |
| Install the status script | `/usr/local/bin/homelab-status` from `files/homelab-status.py`, mode `0755`, syntax-checked before it's put in place. Notifies `Run homelab status once`. |
| Install the status script's settings | `homelab_status_config` (`/etc/homelab-status.json`) from `templates/homelab-status.json.j2`, mode `0644`, checked as JSON. Notifies `Run homelab status once`. |
| Install the status service unit | `/etc/systemd/system/homelab-status.service`: `oneshot`, root, `TimeoutStartSec=180`, with the hardening below. Notifies `Reload systemd for homelab status` and `Run homelab status once`. |
| Install the status timer unit | `/etc/systemd/system/homelab-status.timer`: `OnCalendar=homelab_status_schedule`, `Persistent=true`. Notifies all three handlers. |
| Apply pending handlers now | `meta: flush_handlers`, so systemd knows the units and the service has run before the timer is enabled. |
| Enable and start the status timer | Enables and starts the **timer**. The service is never enabled: the timer starts it. |

Handlers, in the order they run: `Reload systemd for homelab status` (`daemon-reload`), `Restart homelab status timer`, then `Run homelab status once` (`systemctl start` on the oneshot service, which waits for it to finish). The last one runs only when the script, its settings or a unit changed, so `status.json` is current right after `site.yml`, and a run with no changes doesn't touch it.

### What the script checks

Each check stands alone: one that fails is written as `{"error": "..."}` and the others are still written. The file is written to a temporary name and renamed, `0644`.

| Section | Source |
| --- | --- |
| `containers` | `docker ps -aq`, `docker inspect`: name, state, health, restart count, start time |
| `uptime` | `/proc/uptime`: boot time and seconds up |
| `updates` | `/var/run/reboot-required(.pkgs)`; `apt-check` for pending and security updates (or `apt-get -s dist-upgrade` if it's missing) |
| `disks` | `/`, and `/var/lib/docker` if it's another filesystem: % used, GB free |
| `backup` | The newest archive stamp in the backup folder, how many of the expected volumes have it, and the journal's last `Backup finished` or `Failed with result` line (30 h). `result` is `ok`, `failed` (a journal failure or a partial set) or `missing` |
| `failed_units` | `systemctl list-units --state=failed` |
| `pihole` | `docker exec pihole pihole-FTL sqlite3 -readonly …` over the last 24 h: queries, blocked, % blocked. No password |
| `wireguard` | `docker exec wireguard wg show wg0 latest-handshakes`, named from the inventory; `unknown_peers` counts live keys the inventory doesn't have |
| `certificate` | `openssl s_client` to `127.0.0.1:443` with the host name as SNI, then `openssl x509`: subject, expiry, days left. `{"checked": false}` when `homelab_status_cert_host` is empty |

The file's format (`"schema": 1`) is read by `stacks/news/app/build.py`; change both together.

### Hardening

The service runs as root, because it needs the Docker socket, the journal and the root-only backup folder. It has `ProtectSystem=full` (`/usr`, `/boot` and `/etc` read-only), `PrivateTmp=yes` and `NoNewPrivileges=yes`. All nine checks passed under these on the test VM (18 Dec 2026), so none was removed. `ProtectSystem=strict` isn't used: `apt-check` and the Docker CLI need parts of `/var`, and listing them would be fragile.

## Variables

All are in `defaults/main.yml` and can be overridden from `group_vars` or `host_vars`.

| Variable | Default | What it sets |
| --- | --- | --- |
| `homelab_status_dir` | `/opt/homelab/status` | Where `status.json` is written. The `news` stack mounts it at `/status`, read-only. |
| `homelab_status_config` | `/etc/homelab-status.json` | The script's settings. |
| `homelab_status_schedule` | `"*-*-* 04:20:00"` | `OnCalendar=` value: after the 04:00 automatic reboot, before the 04:30 paper. Test a new value with `systemd-analyze calendar "<value>"`. |
| `homelab_status_pihole_container` | `pihole` | Container that runs `pihole-FTL`. |
| `homelab_status_pihole_db` | `/etc/pihole/pihole-FTL.db` | FTL's long-term database, inside that container. |
| `homelab_status_wireguard_container` | `wireguard` | Container that runs the tunnel. |
| `homelab_status_wireguard_interface` | `wg0` | Interface to read. |
| `homelab_status_wireguard_peers` | `wireguard_host_peers` | Peers to name. Only `name` and `public_key` are written to the settings; `address` is dropped. |
| `homelab_status_cert_host` | `npm.home.arpa` | SNI name for the certificate check. **Empty turns the check off** (the test inventory: its NPM has no HTTPS hosts). |
| `homelab_status_cert_port` | `443` | Port on `127.0.0.1`. |
| `homelab_status_backup_dir` | `backup_dir`, or `/var/backups/homelab` | Where the backup role writes archives. |
| `homelab_status_backup_volumes` | `backup_volumes`, or the backup role's four volumes | Volumes a complete backup has. |
| `homelab_status_backup_unit` | `homelab-backup.service` | Unit whose journal is read. |

## Example

```yaml
# playbooks/site.yml
- name: Configure homelab servers
  hosts: homelab
  become: true
  roles:
    - base
    - docker
    - dns_host
    - wireguard_host
    - portainer
    - portainer_stacks
    - backup
    - homelab_status
```

Write the file now, outside the schedule:

```bash
ssh -t test-homelab 'sudo systemctl start homelab-status.service'
```

## Checking it

No `sudo` needed:

```bash
systemctl list-timers homelab-status.timer          # next run at 04:20
systemctl show homelab-status.service -p Result,ExecMainStatus,ExecMainExitTimestamp
journalctl -u homelab-status.service -n 5            # "status.json written: 9 of 9 checks"
ls -l /opt/homelab/status/status.json                # -rw-r--r-- root root
python3 -m json.tool /opt/homelab/status/status.json
```

A line like `pihole: RuntimeError: …` in the journal names a check that failed; that section of the file has the same `error`.

## Notes

- The script uses only Python's standard library; nothing comes from pip.
- `status.json` holds no secrets and no keys: names, counts, times and dates. The settings file holds WireGuard **public** keys, which are public by design ([ADR 0009](../../docs/adr/0009-wireguard-remote-access.md)).
- If the role is removed, delete the timer, service, script, settings and `/opt/homelab/status`; My Day then says "Homelab status unavailable" until the `my_day.homelab` block is taken out of `paper.yaml`.

## License

MIT
