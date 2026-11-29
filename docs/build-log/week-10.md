# Week 10: Production cutover (v2.0.0)

**Date:** 27–29 Nov 2026 · **Status:** done

## Goal

Replace v1 on the ThinkPad 11e with v2, built from this repo, and make it the home network's DNS and DHCP server again, without taking the household's internet down. Measure the real recovery time on the real hardware. Release v2.0.0.

**Result:** the ThinkPad runs v2 since 28 Nov 2026. The cutover took 1 h 14 m, and the internet stayed up throughout. DNS with the household's blocklists was back **24 m 13 s** after the build started, against a 10-minute target: missed, because of two manual steps, both fixed in the runbook. The automated part was on time: DNS answered 5 m 29 s after the clock started. The first night in production ran clean: the 02:30 backup, the weekly list update and the automatic updates all ran, and 52 of 53 checks passed the next morning.

| Measure | Target | Result |
| --- | --- | --- |
| Household internet during the cutover | Stays up | Stayed up: two short Wi-Fi drops when the eeros restarted |
| Ubuntu install on the ThinkPad | | 19 m 06 s (not counted in the RTO) |
| `site.yml` on the ThinkPad | | 3 m 29.7 s, `ok=63 changed=39`; second run `changed=0` |
| DNS answering at all (empty lists) | | 5 m 29 s |
| **RTO**: bare Ubuntu to DNS answering with the household's lists | 10 minutes | **24 m 13 s** |
| **RPO** | 24 hours | Nothing lost |
| Checks the morning after | All pass | 52 of 53 (the failure is a test domain too slow for Unbound; DNSSEC itself works) |

## Decided before starting

- **One DHCP server at a time, and never none for long.** The gateway takes over DHCP before v1 goes off, and gives it up just before `site.yml` runs, because Pi-hole's DHCP turns on the moment Portainer creates the `dns` stack. The gap with no DHCP server at all was about 3½ minutes (16:14:00 to 16:17:29); devices with a lease didn't notice.
- **Merge before the cutover.** Portainer deploys the stacks from `main`, so everything production needed had to be on `main` first. The week's prep was squash-merged as f591142 on the morning of the cutover.
- **What comes across, and what must not.** v1's lists by Teleporter. NPM's proxy hosts and certificate from a test VM backup. **Never** the test VM's `portainer_data`: it holds the test VM's stack settings (`HOMELAB_IP` .50, DHCP off), which would have been wrong in production.
- **Keep v1 only as long as it's useful.** Its audit (Part A) found nothing worth keeping beyond the lists and DHCP reservations, so the installer was allowed to wipe its disk.
- **The RTO is measured on the same rule as the Week 9 drill:** from a fresh install with the SSH key to DNS answering with the household's lists. The Ubuntu install is timed but not counted.

## What I did

### Pre-cutover prep (27–28 Nov, PR #2, merged as f591142)

Each code change was tested on the test VM, in place and then from the `01-fresh-install` checkpoint, with the stacks taken from the `week-10` branch (`-e portainer_stacks_git_ref=refs/heads/week-10`).

**Part A: v1's data.** A Teleporter export of v1's Pi-hole, kept in WSL (`0600`, in a `0700` folder). v1's DHCP settings matched `inventories/prod`: range .100–.249, gateway .1, one-day leases. The one difference was "advertise DNS server multiple times", on in v1 and not set in v2. The five DHCP reservations went into a private notes file, because they hold MAC addresses. Everything else on v1 was audited and dropped: an unused WireGuard setup, `.env` files, a DuckDNS updater, fail2ban, a Wazuh agent, Samba with no shares.

**Part B: the lid switch.** A laptop suspends when its lid closes. The new `base_laptop_server` setting (off by default, on in prod) writes `/etc/systemd/logind.conf.d/10-lid-switch.conf` with `HandleLidSwitch=ignore`, and removes it when the setting is off. From zero: 2 m 43 s, `ok=61 changed=35`, then `changed=0`.

**Part C: versions and two settings.**
- **Portainer 2.45.4.** Before bumping, I read the source diff from 2.45.3 for every API call `portainer_stacks` makes (admin init, auth, endpoints, Git sources, stack creation). None changed.
- **Nginx Proxy Manager 2.17.1**, pinned by tag and digest. Its source diff from 2.17.0 has no database migrations. From zero: 2 m 15.9 s.
- **The `home.arpa` domain.** The compose file never set Pi-hole's domain, so DHCP clients would have got Pi-hole's default, `lan` (read from FTL's `config.c`), not the `home.arpa` the IP plan says. Fixed with `FTLCONF_dns_domain_name: "home.arpa"`.
- **Docker live restore.** With `"live-restore": true`, a Docker restart leaves the containers running. Measured on the VM, the restart dropped from 5.3 s with every container restarted to about 1 s with none. It doesn't make the restart invisible, though: Docker 29 still replaces the processes behind published ports, so 2–3 of about 160 lookups to Unbound were refused. That's documented as a known gap.

**Part D: the runbook.** [`docs/runbooks/cutover.md`](../runbooks/cutover.md): pre-flight, seven phases with two go/no-go gates, rollback by phase, and a `mark` function that timestamps every step into a log.

**Part E: the day before.**
- **The USB stick:** Ubuntu Server 26.04.1, `SHA256SUMS` checked against Ubuntu's signing key and the ISO against `SHA256SUMS`, written with Rufus in DD mode.
- **Secure Boot was off on v1.** The ThinkPad's firmware dates from 2017 and has only Microsoft's 2011 UEFI CA, which expired in June 2026. Before turning Secure Boot on, I checked that the 26.04.1 boot loader (shim) is still signed by that CA, so the firmware would accept it. It did: the stick booted to the installer with Secure Boot on, and v1 kept booting too.
- A fresh test VM backup (`2026-11-28_1059`) with NPM's three proxy hosts, pulled to WSL. The SSH alias `homelab-prod`. The installer password checked against the prod vault.
- Phase 3 of the runbook checked against the real installer's screens, one step per screen.

### The cutover (28 Nov, 15:36–16:50)

The full log is in the runbook's [Execution log](../runbooks/cutover.md#execution-log). In short:

1. **Pre-flight:** `main` clean at f591142, lint and CI green, test VM off. Noted v1's numbers: 6 lists, and `amplitude.life360.com` blocked.
2. **Phase 1:** v1's DHCP off, the gateway's on, eeros restarted. The desktop took a gateway lease; v1's query log went quiet. Gate 1 passed.
3. **Phases 2 and 3:** v1 powered off. Ubuntu Server installed in 19 minutes: static .10, the gateway as name server, LVM grown to the whole disk, user `homelab`.
4. **Phase 4:** clock started, gateway DHCP off, `site.yml` (3 m 29.7 s, `ok=63 changed=39 failed=0`; the second run `changed=0`). All four containers were up and DNS answered at 5 m 29 s.
5. **Phase 5:** NPM restored from the test VM backup; the desktop moved onto Pi-hole; v1's lists imported. RTO stop at 24 m 13 s.
6. **Phase 6:** every check passed (DNS, DNSSEC, the three names, HTTPS, firewall, failed units, backup timer, live restore, lid closed, password login refused). Gate 2 passed.
7. **Phase 7:** eeros restarted, and the household moved onto Pi-hole.

### The first day in production (29 Nov)

A read-only check script ran from WSL and on the server at 12:01: 52 of 53 checks passed.

- **Overnight:** the 02:30 backup wrote four archives, all valid. Pi-hole's weekly gravity update ran at 03:35, and all 6 lists updated. Unattended upgrades ran at 06:28 and removed old kernels; no reboot was needed, so the 04:00 automatic reboot hasn't been seen on the ThinkPad yet.
- **Server:** 0 failed units, clock synchronised, the lid setting active, the root filesystem 231 GB (5 % used), password login and root login off in the effective SSH settings, UFW as in the baseline.
- **Containers:** all four up with 0 restarts, Pi-hole healthy, live restore on, `nginx -t` passes, NPM's three proxy hosts present and Online.
- **Pi-hole:** DHCP on with the IP plan's scope and `home.arpa`, the five reservations, 23 current leases (the eeros and the printer on their reserved addresses), and 69,506 queries from 25 clients in 24 hours, 36 % blocked.
- **Portainer:** `dns` and `proxy` on `refs/heads/main` at f591142, full control, 2.45.4 LTS.
- **The gateway:** after **Clear and Rescan for Devices**, no device is on a gateway lease.

## Checks

- [x] Gate 1: devices on gateway leases, with the gateway as DNS, before v1 went off
- [x] `site.yml` against prod: 3 m 29.7 s, `ok=63 changed=39 failed=0`; second run `changed=0`. All four containers up; Pi-hole healthy and the DHCP server
- [x] The desktop leased from Pi-hole: DNS .10 only, suffix `home.arpa`
- [x] DNS answers, `dnssec-failed.org` returns `SERVFAIL`, a listed domain returns `0.0.0.0`
- [x] `npm.home.arpa`, `pihole.home.arpa` and `portainer.home.arpa` resolve to .10 and load over HTTPS with the private CA
- [x] NPM's three proxy hosts kept their creation date of 25 Nov: restored, not created again
- [x] UFW: 53, 67/udp, 22 limited, and 8081 only from `172.20.0.0/24`. Password login refused
- [x] The ThinkPad answers with its lid closed
- [x] Gate 2, then the household moved onto Pi-hole
- [x] The first nightly backup ran in production, four valid archives
- [x] The CI badge is green on `main`
- [x] The RTO is written down and compared with the target: [disaster-recovery.md](../runbooks/disaster-recovery.md#the-production-cutover-2026-11-28)
- [ ] The 04:00 automatic reboot seen on the ThinkPad (none needed yet)

## What broke and how I fixed it

1. **The hosts-file edit emptied the hosts file.** Step 5.2 removes the line that sent the `home.arpa` names to the test VM. It ran in a PowerShell that wasn't elevated: `Set-Content` failed with "Stream was not readable", after it had already truncated the file. Notepad then couldn't save, because the failed window still held the file. I closed the window and rebuilt the file from the backup copy without that line (24 lines → 23). The runbook now says how to recognize an elevated prompt, builds the new file from the copy (so a failed write can just be repeated), and checks the line count.
2. **The Teleporter import brought v1's settings, not only its lists.** Every box on the import page starts ticked, and I imported them all. Settings the compose file locks with `FTLCONF_` variables kept v2's values (Pi-hole logged 7 `TELEPORTER_SKIPPED` messages). The rest took v1's values, including two wrong for v2: `dns.interface` = `enp5s0` and `webserver.domain` = `pihole.lan`, both set back by hand and confirmed the next day. Useful side effects: the five DHCP reservations came along, and so did "advertise DNS server multiple times". That setting is only in Pi-hole's live config, not in the compose file, so it's on the list for later. The runbook now marks the boxes to untick and lists what to fix if they weren't.
3. **The list check compared numbers that can't match.** v1's dashboard showed 2,064,291 domains, v2's 1,315,032, with the same 6 lists. v1's number came from an older gravity run on an older Pi-hole, and the dashboard counts a domain on several lists once (1,444,372 added up list by list). The check is now list by list.
4. **The RTO missed its target by more than double.** The two steps above cost about 13 minutes. Even without them, the Teleporter path (import, then download every list again) is slower than the volume restore the drill used. A future recovery of production restores its own backups and needs neither step, so the target stays; the reasoning is in [disaster-recovery.md](../runbooks/disaster-recovery.md#the-production-cutover-2026-11-28).
5. **`gh pr edit` mangled PR #2's description.** gh 2.45 (Ubuntu's package) hit GitHub's retired Projects (classic) API and left the body without its markdown or checklist. Setting it with `gh api -X PATCH repos/R-Garren/homelab-as-code/pulls/2 -F body=@pr2-body.md` worked. I don't use `gh pr edit` with that version.
6. **I nearly committed a claim before measuring it.** The first draft of the live-restore commit message said DNS keeps answering through a Docker restart. A test script with three lookup loops showed it doesn't, quite: published ports close for up to 0.7 s. The message and the docs give the measured numbers instead.
7. **`fail01.dnssec.works` got no answer from Unbound,** even after 20 seconds, so the morning check counted it as a failure. DNSSEC itself was fine: asked directly, Unbound rejected `dnssec-failed.org` with `SERVFAIL` in 237 ms, and `dnssec.works` came back with the `ad` flag. The test domain is slow: with validation off (`+cd`), Unbound needed 1.8 s for it, and a `+trace` from the server showed its name servers answering from this connection. Validation adds lookups on top of that, and since 1.21 Unbound gives no reply at all to a client whose lookup runs past about 1.9 s (`discard-timeout`), while it keeps working in the background. The DNSSEC check uses `dnssec-failed.org` from now on.

## Evidence

The cutover log (`~/cutover-2026-11-28.log`):

```text
15:36:12 START pre-flight
15:37:15 pre-flight 1-3,7 ok: household told, main f591142 clean, lint + CI green, test VM off
15:43:01 pre-flight done: v1 2,064,291 domains, amplitude.life360.com blocked; gateway Off .100-.249 1h
15:43:46 1.2 gateway DHCP on
15:48:34 Phase 1 done: gateway DHCP on, Gate 1 pass
15:49:32 Phase 2 done: v1 off
15:52:06 Phase 3: installer booting
15:57:39 Phase 3: disk erase confirmed
16:11:12 Phase 3 done: Ubuntu installed
16:13:23 RTO START
16:14:00 4.3 gateway DHCP off
16:17:58 site.yml done
16:18:52 containers up, DNS answering (empty lists)
16:21:16 NPM restored
16:29:13 desktop leased from Pi-hole
16:37:36 RTO STOP: DNS answering with v1's lists (6/6 lists status 1, sum 1,444,372, unique 1,315,032; v1 showed 2,064,291 from an older gravity run)
16:37:43 5.4 reservations present (came with the Teleporter config import)
16:43:55 Phase 6 checks done
16:47:51 7.1 eero restart
16:50:25 Phase 7 done: household on Pi-hole
```

The morning after (excerpt from the check script's log, 29 Nov):

```text
PASS  DNSSEC: dnssec-failed.org (SERVFAIL)
PASS  blocking: amplitude.life360.com (0.0.0.0)
PASS  https://pihole.home.arpa/admin/ with the private CA (302)
PASS  password login refused
PASS  failed units (0)
PASS  HandleLidSwitch (ignore)
PASS  sshd passwordauthentication (no)
PASS  8081 only from 172.20.0.0/24
PASS  live-restore (true)
PASS  pihole: running, health healthy, restarts 0, started 2026-11-29T07:30:19, image pihole/pihole:2026.11.0
PASS  dns.domain.name (home.arpa)
PASS  lists enabled and updated (status 1 or 2) (6)
INFO  queries in the last 24 h (total|clients|blocked): 69506|25|25226
PASS  nightly backup ran today (Backup finished: 2026-11-29_0230)
PASS  archives from today (4)
FAIL  Unbound rejects broken DNSSEC (fail01.dnssec.works): expected 'SERVFAIL', got ''

== Summary: 52 PASS, 1 FAIL
```

Docker reports start times in UTC: 07:30:19 is the 02:30 backup restarting the containers.

## Notes for later weeks

- **Tidy up:** remove `Host homelab-v1` and the v1 key `ansible_homelab` from WSL; pull the first production backup (`backup-pull.yml -i inventories/prod`); rebuild the test VM from `01-fresh-install` so its stacks follow `main`; watch for the first 04:00 reboot.
- **Week 11 (WireGuard, v2.1.0):** ADR 0009. If its container keeps state, add the volume to `backup_volumes`.
- **Later, each on its own day:**
  - `FTLCONF_dhcp_multiDNS: "true"` in the `dns` stack, so v1's setting survives a rebuild.
  - `systemd-networkd-wait-online` times out whenever the apt timers run, probably waiting for the unconfigured Wi-Fi adapter.
  - Rename NPM's certificate from `test-homelab`.
  - Add Microsoft's 2023 UEFI CA to the ThinkPad's firmware, or find a newer Lenovo BIOS, before Ubuntu's boot loader needs it. Remove the stale boot entries from old installs.
  - Time an in-place restore on production ([disaster-recovery.md](../runbooks/disaster-recovery.md), open items).
