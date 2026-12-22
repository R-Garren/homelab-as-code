# Disaster recovery: targets and drill results

What happens if the server is lost, how long recovery takes, and how much data can be lost. The numbers come from a drill on the test VM, in which the server was wiped and rebuilt from code and backups, and from the production cutover on 2026-11-28, the first real rebuild on the ThinkPad. The procedure itself is in [restore.md](restore.md), Part 2.

## Summary

| | Target | Drill on the test VM (2026-11-26) | Production cutover (2026-11-28) |
|---|---|---|---|
| **RTO** (time to working DNS with your data) | 10 minutes, from a freshly installed Ubuntu | **5 m 13 s** | **24 m 13 s: missed**, [below](#the-production-cutover-2026-11-28) |
| DNS answering at all (empty lists) | | 3 m 56 s | 5 m 29 s |
| **RPO** (data you can lose) | 24 hours (one backup a night, at 02:30) | 3 minutes: the restored backup was taken 3 minutes before the server was lost. No changes were made in between, so nothing was lost | Nothing lost: v1's lists came from an export of 2026-11-27, and they hadn't changed since |
| Data restored | Pi-hole lists and settings, NPM proxy hosts and certificate, Portainer | All of it, checked below | Pi-hole's lists from v1 (Teleporter), NPM from a test VM backup. Portainer was built fresh |

**Why 10 minutes:** about twice the drill's time, which leaves room for a slower machine (the ThinkPad 11e is slower than the desktop running the VM), a package mirror that's slow that day, and following the runbook under pressure. If a real recovery or a later drill goes over 10 minutes, the cause is a finding to fix, not a reason to raise the target. The reasons for backing up this way are in [ADR 0008](../adr/0008-backups.md).

**What RTO includes here:** the clock starts with a bare Ubuntu Server install that already has the SSH key, and stops when Pi-hole answers DNS with the restored blocklists. Installing Ubuntu itself isn't included: in the drill, the Hyper-V checkpoint `01-fresh-install` stands in for it. On the ThinkPad, the install took 19 m 06 s from booting the USB stick, so a recovery from bare hardware is about 20 minutes plus the RTO.

**Waiting for apt on an old install image (measured 2026-12-21):** right after a fresh install boots, unattended-upgrades installs the security updates released since the image was made, and `site.yml`'s apt tasks wait up to 10 minutes for it (`lock_timeout: 600`) instead of failing. On the test VM's `01-fresh-install` checkpoint from November, the first apt task took about 7 minutes (431.65 s and 440.29 s in two runs), and `site.yml` took 8 m 34 s instead of the drill's 2 m 20 s. So a recovery from an old install image can go past 10 minutes ([Week 13 build log](../build-log/week-13.md#b3-apt-lock_timeout)).

## The drill

### Scenario

The test VM (`test-homelab`, 192.168.77.50) was running Pi-hole, Unbound, Nginx Proxy Manager and Portainer, with two changes made that morning that exist only in the containers' data, not in Git:

- **Pi-hole:** a second blocklist (HaGeZi Light, `DR drill`), bringing the total to 163,522 domains, and an exact deny entry for `drill-test.example.com`.
- **NPM:** a fourth proxy host, `drill.home.arpa` → `http://172.20.0.1:8081`, HTTP only.

A manual backup ran at 11:09 (stamp `2026-11-26_1109`) and `backup-pull.yml` copied it to WSL. Then the server was "lost": the VM was rolled back to the checkpoint `01-fresh-install` (bare Ubuntu, no Docker, no data). The state before the drill was kept as checkpoint `03-before-dr-drill`, as a safety net.

### Timeline

Each step was logged with a timestamp from WSL. Times are from the start of the drill.

| Clock | Elapsed | Step |
|---|---|---|
| 11:12:10 | 0:00 | Server lost (checkpoint `01-fresh-install` applied). Checked bare: `docker: command not found`, DNS connection refused |
| 11:12:40 | 0:30 | `ansible-playbook playbooks/site.yml` started |
| 11:15:00 | 2:50 | `site.yml` finished: `ok=60 changed=35 failed=0` (2 m 20 s) |
| 11:15:51 | 3:41 | All four containers up (Portainer deploys the stacks in the background) |
| 11:16:06 | 3:56 | DNS answering, but with empty lists: `drill-test.example.com` not blocked |
| 11:17:23 | **5:13** | **Pi-hole volume restored, DNS answering with the restored lists** (`drill-test.example.com` → `0.0.0.0`). **RTO stop** |
| 11:17:41 | 5:31 | NPM and Portainer volumes restored |
| 11:19:53 | 7:43 | Every check below passed |

`site.yml` took 2 m 20 s, close to the 2 m 05 s from-zero run in [ADR 0007](../adr/0007-test-vm-on-hyper-v.md); the difference is the new `backup` role and a day's worth of package updates.

### Checks after the restore

| Check | Result |
|---|---|
| `dig @192.168.77.50 example.com` | Answers |
| `dig @192.168.77.50 drill-test.example.com` | `0.0.0.0`: the deny entry is back |
| Pi-hole dashboard | 2 lists, 163,522 domains on lists, 1 deny entry: the same as before the drill |
| NPM proxy hosts | All four online, including `drill.home.arpa`. The three original hosts still show their creation date of 2026-11-25, so they came from the backup, not from being created again |
| `curl -sI -H 'Host: drill.home.arpa' http://192.168.77.50/admin/` | `302 Found` from NPM (`openresty`) to Pi-hole's login page |
| `https://npm.home.arpa`, `https://pihole.home.arpa`, `https://portainer.home.arpa` | Load with the private CA's certificate |
| Portainer | Log in as `admin` works; stacks `dns` and `proxy` are Git-managed (`refs/heads/main`, commit `f5b90f2`) with full control |
| File owners in `dns_pihole_data` | Unchanged (`1000:1000`); the only differences were files the backup brought back |
| `systemctl list-timers homelab-backup.timer` | The backup timer is back, next run 02:30 |
| `systemctl --failed` | 0 units |
| Week 6 and Week 7 checklists | Passed |

### What the drill showed

- **The backups are complete.** Everything that isn't in Git came back: Pi-hole's lists and deny entries, NPM's proxy hosts and uploaded certificate, Portainer's database. NPM's proxy hosts still aren't in Git ([ADR 0005](../adr/0005-private-ca.md)), but they are now recoverable.
- **Code and backups split the work as designed.** `site.yml` rebuilt everything Ansible owns, and the backups only had to carry state. DNS was already answering at 3:56, before any restore; the restore added the data 1 m 17 s later.
- **Restoring `portainer_data` was safe** on top of the stacks `site.yml` had just created: the IDs and names matched, and Portainer kept full control of both stacks.
- **Two runbook mistakes were found and fixed** in [restore.md](restore.md): `ssh host docker ps --format '…'` loses its quotes on the way to the server (the whole remote command must be quoted), and the explanation of the owner `diff` only covered files newer than the backup, not files the backup brings back.

## The production cutover (2026-11-28)

The cutover replaced v1 on the ThinkPad with v2 ([runbook and execution log](cutover.md#execution-log)). It wasn't a recovery from v2's own backups: Pi-hole's lists came from v1 through a Teleporter import, and NPM's proxy hosts from the test VM's backup. The clock ran on the same rule as the drill: from a fresh install with the SSH key (step 4.3) to Pi-hole answering with the household's lists (step 5.3).

| Clock | Elapsed | Step |
|---|---|---|
| 16:13:23 | 0:00 | RTO start |
| 16:14:00 | 0:37 | Gateway's DHCP off, just before `site.yml` |
| 16:17:58 | 4:35 | `site.yml` finished: `ok=63 changed=39 failed=0` (3 m 29.7 s) |
| 16:18:52 | 5:29 | All four containers up, DNS answering with empty lists |
| 16:21:16 | 7:53 | NPM's volumes restored |
| 16:29:13 | 15:50 | The desktop leased from Pi-hole. About 6 minutes lost to the hosts file |
| 16:37:36 | **24:13** | **Lists imported from v1 and gravity updated, DNS answering with them. RTO stop.** About 7 minutes lost checking what a full Teleporter import had changed |

**Why it missed.** The automated part ran as in the drill: DNS answered 5 m 29 s after the clock started, against 3 m 56 s on the faster desktop running the VM. `site.yml` took 3 m 29.7 s, against 2 m 20 s in the drill; the ThinkPad is slower, and production runs a few more tasks (the lid switch, the DHCP firewall rule). The time went on manual steps that the drill didn't have:
- **Moving the desktop onto Pi-hole**, including removing the hosts-file line that sent the `home.arpa` names to the test VM. A PowerShell that wasn't elevated emptied the hosts file instead.
- **Importing v1's lists by Teleporter and downloading them again** (gravity), instead of restoring a volume. The import also brought v1's settings, which had to be checked.

Without the two snags (about 13 minutes) it would have been about 11 minutes: still over the target, because the Teleporter path itself is slower than a volume restore.

**What this means for a real recovery.** Neither slow step is part of [restore.md](restore.md) Part 2. The hosts-file line is gone for good, and production's own nightly backup of `dns_pihole_data` carries the lists already downloaded, so a restore doesn't need Teleporter or a gravity update. A recovery of production should look like the drill: `site.yml`, then three volume restores. On the ThinkPad, that estimates to about 7–8 minutes, but it hasn't been measured there, so the 10-minute target stays, and a timed restore on production is an open item below. Following the rule above, the miss is a finding, not a reason to raise the target: both slow steps are fixed in the cutover runbook.

## What recovery depends on

The drill proved recovery works while the desktop (the control node) is fine. These are the things that must survive for it to work, and where each one lives today:

| Needed | Where it is | Backed up? |
|---|---|---|
| The code | GitHub, `R-Garren/homelab-as-code` | Yes (GitHub, plus the WSL clone) |
| Vault password (`~/.ansible/vault_pass.txt`) | WSL | Yes, in Bitwarden |
| SSH key for the server (`homelab_v2`) | WSL | If it's lost, make a new key and add it during the Ubuntu install |
| The archives | `/var/backups/homelab/` on the server, `~/homelab-backups/<host>/` on WSL | Two copies on two machines since the cutover (the ThinkPad and the desktop), both in the same house |
| The private CA (`~/.homelab-pki/`) | WSL | **No.** NPM's volume carries the server certificate and its key, so a restore doesn't need the CA. A new certificate would: losing the CA means building a new one and importing its `ca.crt` on every device again |

## Open items

- **Off-site copy (the last "1" of 3-2-1).** In production, the server and WSL are separate machines, which gives two copies on two devices. A third, off-site copy (OneDrive, for example) needs the archives encrypted first, because they hold password hashes and NPM's private key.
- **Back up `~/.homelab-pki/`** the same way, encrypted, so losing the desktop doesn't mean a new CA.
- **Time a restore on production.** The cutover measured the install (19 m 06 s) and a migration from v1 (24 m 13 s), not a restore from production's own backups. Restoring one volume in place ([restore.md](restore.md) Part 1) in a quiet hour would time the step that dominates a recovery without rebuilding the server.

## The wait for the stacks (B13, 22 Dec 2026)

`site.yml` now ends by waiting for every stack, so it finishes later than in the drill above, mostly because of `news`'s image build. The RTO doesn't depend on that wait: start the Pi-hole restore in a second terminal as soon as `pihole` is up ([restore.md](restore.md), Part 2).

## Running the drill again

1. Make a change that exists only in data (a Pi-hole list, an NPM proxy host), then run a backup (`sudo systemctl start homelab-backup.service` on the server) and `ansible-playbook playbooks/backup-pull.yml`.
2. In Hyper-V Manager, apply the checkpoint `01-fresh-install` with **Create Checkpoint and Apply**.
3. Log each step with a timestamp from WSL:
   ```bash
   mark() { echo "$(date +%T) $*" | tee -a ~/dr-drill-$(date +%F).log; }
   mark "START: server lost"
   ```
4. Follow [restore.md](restore.md), Part 2, with a `mark` when `pihole` is up, when `site.yml` ends, after the Pi-hole restore (RTO stop) and after the last check.
5. Add the results to this file.
