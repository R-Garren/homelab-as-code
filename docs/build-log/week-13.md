# Week 13: finish Pocket News, then the server cleanup

**Date:** 19 Dec 2026 · **Status:** in progress. A4 done: the WireGuard revoke fix (PR #13) is tested on the test VM and on production since 19 Dec. A5 and A6 (the Portainer socket gap and `portainer_stacks` in `--check`) are fixed (PR #15), tested on the test VM, and on production since 19 Dec. B1 (docs catch-up) merged (PR #16). B9 adds CI for the news code and the stacks (PR #17), no server change. B10 adds tests in `tests/` that CI runs, no server change. A7 (Pocket News small items, PR #19) is tested on the test VM, and on production since 20 Dec 08:50; its first morning build on 21 Dec passed. A8 releases `v2.3.0` and tags `week-13` (PR #20). B3 (apt `lock_timeout`) is tested on the test VM, including two runs from zero, and on production since 21 Dec. C1 (Pocket News: Financial and Technology refocused, Science removed) is tested on the test VM, and on production since 21 Dec (PR #22). C2 (Pocket News: summaries and links on Today's Reading, section pages as full-page divider pictures) is tested on the test VM, and on production since 21 Dec (PR #23); the first real issue with C1 and C2, 22 Dec, built with 28 articles and no failed feed. B12 (retries for the image pulls and Docker's GPG key) is tested on the test VM, including a run from zero, and on production since 22 Dec (PR #24). B13 (`site.yml` waits for the stacks and fails if one didn't deploy) is tested on the test VM, including a run from zero, and on production since 22 Dec (PR #25). B2 records Pi-hole's lists and allowed domains, and that Wazuh is dropped (docs only). B5 (`dhcp.multiDNS` in Git) is tested on the test VM, including a run from zero, and on production since 23 Dec (PR #27). B4 (Microsoft's 2023 UEFI certificate on the ThinkPad) is done on production, 23 Dec. B15 (Pi-hole `2026.12.0`, pinned by digest) is tested on the test VM, including a rollback and a run from zero, and on production since 23 Dec (PR #28). B14 (Pocket News keeps a finished paper when Calibre crashes) is tested on the test VM; production follows with the merge.

Part A finishes Pocket News (Week 12's open items); part B is the rest of the server cleanup, one change per day, test VM first. Pocket News' own Week 13 items so far (issue No. 3, the date-first title, the X4 on CrossInk 2.0.0) are recorded in the [Week 12 build log](week-12.md).

## A4: a revoked WireGuard peer could stay live

### The bug

Found 18 Dec on the test VM by My Day's status check (`unknown_peers: 1`), recorded as an open item in the [Week 12 build log](week-12.md#open-items).

- `wireguard_host` templated `wg0.conf` and notified a handler, `Reload WireGuard peers`, which ran `wg syncconf` in the running container. Nothing flushed that handler, and `site.yml` doesn't set `force_handlers`.
- Ansible drops a host's pending handlers when a later task fails. The Portainer socket gap after a Docker upgrade (A5) is a known way: "Create each missing stack" fails with HTTP 500.
- The next run finds `wg0.conf` already correct and notifies nothing. A peer deleted from the inventory stays live in the tunnel, and nothing in Ansible's output shows it.

### The fix

`wireguard_host` no longer has a handler. After "Template wg0.conf" (still `diff: false`), the role:

1. looks up the container (`docker_container_info`);
2. reads the live peers with `wg show wg0 allowed-ips`: public keys and addresses only, `changed_when: false`, `check_mode: false`, skipped when the container doesn't exist or isn't running;
3. compares sorted `public_key address` pairs with `wireguard_host_peers`, so order never counts as drift and a peer with no allowed IPs (`(none)`) is a mismatch, not an error;
4. runs `wg syncconf wg0 <(wg-quick strip wg0)` when `wg0.conf` changed or the lists differ, reporting `changed` only then. In `--check` a `debug` task reports "Would run wg syncconf" as `changed` instead.

So the peers reach the tunnel inside the role, before any later role can fail, and a normal run repairs drift left by any earlier lost reload. On a from-zero run the `vpn` container doesn't exist yet, so the read is skipped, the sync isn't needed, and the container reads `wg0.conf` when `portainer_stacks` creates it.

- **`force_handlers: true` not added.** WireGuard no longer depends on a handler, and it would change every role's behaviour after a failure (pending SSH, Docker, backup-timer and status restarts would run anyway). A decision of its own, if ever.
- **`homelab_status` unchanged.** `unknown_peers` already counts live keys the inventory doesn't have; it's what found the bug.

### Prod, read-only (19 Dec, one ssh call, before the fix)

`docker exec wireguard wg show wg0 peers` and `allowed-ips` on prod list one peer, `yzCc6dMT…J3wY=` at `10.13.13.2/32`. The prod inventory has one peer, `phone`, with the same key and address. **They match.** Compared with the inventory, not with prod's `wg0.conf` (not read: it needs sudo and holds the private key). Nothing was changed.

### Tests

- **Local:** the role's real "Compare" task, run against 11 made-up cases, gave the expected answer in all 11: equal lists in the same and in a different order, both empty, extra whitespace (no sync); a stale live peer, a peer missing live, an address change, `(none)`, `wg0.conf` changed with equal lists (sync); the container absent, with and without a changed file (no sync).
- **The test VM's stale peer from 18 Dec was already gone** when the VM came up on 19 Dec: `wg show wg0 allowed-ips` was empty, matching the test inventory (`[]`). The `wireguard` container had started at 09:37:44 EST (restart count 0), after I shut the VM down, and a starting container brings the tunnel up from `wg0.conf`, which had no peer. `uptime -s` (12:25:45) didn't fit that start time; that's the Hyper-V checkpoint quirk seen on 18 Dec, not investigated. So the bug was recreated on purpose, with a throwaway peer.
- **The throwaway peer:** public key `tXcRtN4l…7DY=`, address `10.13.13.99/32`, made inside the VM's container with `wg genkey | wg pubkey` (the private key only passed through the pipe and was never printed or kept). Passed with `-e`; no real peer was added or removed. The throwaway playbooks applied only `wireguard_host`, with an optional `fail` task in the same section as the role (in `post_tasks` the handlers would already have been flushed) and weren't committed. Every check was from outside, one ssh call each.

| Run | Code | Ansible | Live afterwards |
| --- | --- | --- | --- |
| a | `main`'s role, throwaway peer | `changed=2` (template, handler) | throwaway peer live |
| b | `main`'s role, no peer, then `fail` | `changed=1 failed=1`, no handler ran | `wg0.conf` 0 `PublicKey` lines, **tunnel still lists the peer: the bug** |
| c | branch, normal `site.yml`, no `-e` | `ok=67 changed=1` (only "Apply wg0.conf to the running tunnel") | tunnel empty |
| d | branch, `site.yml` again | `ok=66 changed=0`, Apply skipped | tunnel empty |
| 4c-1 | branch role, throwaway peer, then `fail` | `changed=2 failed=1`, Apply ran before the failure | peer live, 1 `PublicKey` line |
| 4c-2 | branch role, no peer, then `fail` | `changed=2 failed=1`, Apply ran before the failure | tunnel empty, 0 `PublicKey` lines |
| check | branch role, throwaway peer, `--check` | `changed=2`: template (predicted) and the "would run wg syncconf" report; Read ran, Apply skipped | tunnel empty, 0 `PublicKey` lines |

- The run logs have no line naming a private key; `wg0.conf` was never printed (the peer count came from `grep -c` through the container's read-only mount).
- **`status.json` on the VM afterwards:** I started `homelab-status.service` by hand (sudo, from my own terminal). Written 14:47:42 EST: `wireguard: {'peers': [], 'unknown_peers': 0}`, no section with an `error`.
- The runbook's new peer check (`diff` of live pairs against the inventory) printed nothing against the VM and against prod's saved step-1 output, and printed the stale line for a made-up stale peer.

### Docs

- [WireGuard runbook](../runbooks/wireguard.md): "Revoke a phone" and "Add a phone" expect the Apply task; a new "Check that the live peers match the inventory"; `docker restart wireguard` as the fallback where the fix isn't deployed (the tunnel drops for a few seconds).
- [Role README](../../roles/wireguard_host/README.md), [security baseline](../security-baseline.md) (the "revoked in one run" row says how it's enforced and records these tests; the known gap is closed), [ADR 0009](../adr/0009-wireguard-remote-access.md) (amended: a task with a live check, not a handler).

### Prod rollout (19 Dec, about 14:56)

PR #13 merged (`b9d09eb`). **My decision: a conscious exception to "one server change per day"**, since PR #11 had reached prod earlier the same day. Run by me; results as I reported them:

- **Docker** 29.10.2 before and after, so no Portainer restart was needed.
- **`site.yml`:** `ok=67 changed=0 unreachable=0 failed=0 skipped=7`. WireGuard: Template, Look up, Read and Compare all ok; Apply skipped, and the "--check would apply" report skipped. As expected, since prod's peers already matched its inventory.
- **The live-peer check** ([runbook](../runbooks/wireguard.md#check-that-the-live-peers-match-the-inventory)) printed nothing: the live peers match the inventory.
- **`status.json`** (generated 2026-12-19T04:20:08, the morning run, so from before the rollout): `{'peers': [{'name': 'phone', 'in_tunnel': True, 'last_handshake': None}], 'unknown_peers': 0}`. A status run after the rollout is unverified; the next is 20 Dec 04:20.

~~**Still to do: the prod rollout**~~ **done 19 Dec** (above). A revoke on prod no longer needs a manual check afterwards, though the runbook's live-peer check stays the way to confirm one.

## A5: the Portainer socket gap

### The bug

After a Docker upgrade, `portainer_stacks : Create each missing stack` failed with HTTP 500 until `docker restart portainer`. It was seen on the test VM on 17 and 18 Dec and on prod on 17 Dec ([Week 12 build log](week-12.md#what-broke-and-how-i-fixed-it), items 9 and 11), and it caused A4's lost handler.

### The cause

Checked in the source, then shown on the test VM:

1. **`docker-ce`'s postinst restarts the socket unit.** On an upgrade or a downgrade it runs `deb-systemd-invoke restart docker.service docker.socket` (read in the 29.10.2 package for resolute).
2. **The restarted socket unit makes a new socket file.** `docker.socket` has `ListenStream=/run/docker.sock` and `RemoveOnStop=no`. When it starts again and the path already exists, `bind()` gets `EADDRINUSE`, and systemd unlinks the path and binds a new socket with a new inode (`src/shared/socket-label.c`, systemd v255 and `main`). `dockerd -H fd://` then takes the new socket.
3. **Portainer keeps the old one.** The `portainer` role bind-mounted the socket *file*. Live restore keeps Portainer running across the daemon restart, and a file bind mount stays on the old, unlinked inode that nothing listens on. Every call Portainer makes to Docker fails with "Cannot connect to the Docker daemon" (HTTP 500). Its own API keeps answering.

The role's own "Restart Docker" handler (a `daemon.json` change) restarts only `docker.service`. The socket unit and its inode stay, so that path doesn't cause the gap (from the unit files; not tested).

**The gap is silent when no stack is missing.** "Create each missing stack" only sends requests for missing stacks. With all four stacks present, `site.yml` finishes green while Portainer can't reach Docker, and only Portainer's Git-poll redeploys fail. On 17 and 18 Dec it showed only because `news` was missing.

**Docker upgrades come only from `site.yml` or by hand.** unattended-upgrades allows only Ubuntu's own origins (`apt-config dump` on the test VM), so Docker isn't upgraded overnight. Checked on the test VM only; unverified on prod, which the same role configures.

### Options considered

| Option | What it would do | Why it wasn't chosen |
| --- | --- | --- |
| (a) Mount `/run` instead of the file | `/run:/var/run`, so a new socket shows up inside the container | Portainer runs as root, so it would also see everything else in `/run`: `containerd/containerd.sock` (container control that bypasses dockerd), `systemd/private` and `dbus/system_bus_socket` (start any unit), `snapd.socket`, `multipathd.socket`, `lxd-installer.socket`, the journal socket (it could write fake log entries), `credentials/` (systemd service credentials, which are secrets), the `sudo-rs` timestamps and `user/`. That's more paths to root than the one already accepted, outside Docker's API and its events. Rejected on least privilege. |
| (b) Restart Portainer when the docker-ce version changed during the run | `base` records the version before its apt upgrade, and a later role compares | Links `base` to Docker, and it misses an upgrade made by hand between runs: the next run sees no version change and still has a stale Portainer. |
| (c2) A socket folder just for Portainer | A systemd drop-in in the `docker` role adds a second `ListenStream=/run/docker-portainer/docker.sock` (`dockerd -H fd://` takes every socket it's given). Portainer mounts that folder at `/var/run`, so inside the container the path, and so Portainer's environment URL, stay the same. | It adds no privilege (the same `0660` root:docker socket and nothing else from `/run`), and it would close the gap for good, including Portainer's Git poll between runs. But it adds a drop-in on Docker's own unit, two socket paths to explain, a one-off restart of the socket unit and a Portainer recreate at rollout, and Portainer's internal compose using the new mount is untested. **Kept as the stronger option if the gap between runs ever matters.** |

### The fix: (c1), detect the stale socket

Before "Run the Portainer container", the `portainer` role now:

1. looks up the container (`docker_container_info`, `no_log`: the inspect output holds the setup token);
2. `stat`s the host's `/var/run/docker.sock`, and `/proc/<Portainer's pid>/root/var/run/docker.sock`, which is the copy Portainer sees in its own mount namespace. Both reads are skipped when the container doesn't exist or isn't running;
3. compares **both the device and the inode** (`st_dev` and `st_ino`);
4. runs "Restart Portainer: its Docker socket is stale" (`docker_container` with `restart: true`) only when they differ. In `--check` a `debug` task, "Report that --check would restart Portainer", reports `changed` instead, as WireGuard's report task does.

Portainer is then restarted before `portainer_stacks` runs, and that role's "Wait for Portainer to answer" already covers the few seconds Portainer takes to start. Containers and stacks keep running. The mount is unchanged, so nothing changes in the security baseline's socket row. A new default, `portainer_docker_socket` (`/var/run/docker.sock`), feeds both the mount and the check. It's the same string, so the container isn't recreated.

**What it doesn't cover:** between runs, after a Docker upgrade by hand, Portainer stays stale until `docker restart portainer` or the next `site.yml` ([README](../../README.md#maintenance)). *Found at the prod rollout:* the 02:30 backup's stop and start also clears it ([below](#found-during-the-rollout-the-nightly-backup-re-binds-portainers-socket)).

### Tests on the test VM (19 Dec, evening)

A throwaway probe playbook (not committed) printed the socket's device and inode on the host and inside Portainer, and the HTTP status of Portainer's Docker proxy (`GET /endpoints/<id>/docker/version`). Every task that held the token was `no_log`, and only status codes were printed. Before each downgrade, `apt-get install --simulate` (no sudo) planned only `docker-ce`, `docker-ce-cli` and `docker-ce-rootless-extras`, 29.10.2 → 29.10.1, with nothing removed or newly installed. I ran the downgrades with sudo from my own terminal.

| Step | Code | Ansible | Host socket | Portainer's socket | Docker through Portainer |
| --- | --- | --- | --- | --- | --- |
| Baseline (29.10.2) | — | probe only | dev 29, inode 1926 | dev 29, inode 1926 | 200 |
| After the downgrade to 29.10.1 | — | probe only | dev 29, inode 7954 | dev 29, inode 1926, `nlink=0` | **500** |
| `site.yml` from `main` (`5b00aad`), upgrade to 29.10.2 | `main` | `ok=66 changed=1 failed=0 skipped=8`: only the apt task changed; "Create each missing stack" skipped every item | dev 29, inode 8063 | dev 29, inode 1926, `nlink=0` | **500: green run, Portainer still stale** |
| Downgraded again, then `site.yml` from the branch (apt history: downgrade 20:38:32, upgrade 20:38:54 in the run) | branch | `ok=71 changed=2 failed=0 skipped=12`: the apt task and "Restart Portainer: its Docker socket is stale"; "Run the Portainer container" `ok` | dev 29, inode 8299 | dev 29, inode 8299, `nlink=1` | **200**, Portainer started 20:39:28 EST |
| `site.yml` from the branch again | branch | `ok=70 changed=0 failed=0 skipped=13`; the restart skipped | | | |

## A6: `portainer_stacks` in `--check`

**The bug:** `uri` doesn't support check mode, so in `--check` the admin check was skipped, and the next task's `when: portainer_stacks_admin_check.status == 404` failed. A dry run couldn't get past `portainer_stacks` ([Week 12 build log](week-12.md#what-broke-and-how-i-fixed-it), item 13).

**The fix:**

- `check_mode: false` on the six read tasks: Wait for Portainer (`GET /system/status`), Check whether an admin exists (`GET /users/admin/check`), Log in (`POST /auth`, which only issues a token), Wait for the Docker environment (`GET /endpoints`), List Git sources and List existing stacks.
- The three writes (admin, Git source, stacks) stay skipped in `--check`. A `debug` task reports "Would create stacks: …" as `changed` when stacks are missing.
- If there's no admin yet, or no Git source, `--check` reports what it would create and stops the role (`meta: end_role`). Without that, the login or "Save the Git source ID" would fail. Neither applies on prod or the test VM today.

**Test:** `site.yml --check --diff` from the branch against the test inventory: `ok=70 changed=1 failed=0 skipped=13`. Every read in `portainer_stacks` was `ok`, the three report tasks were skipped (nothing to create), and the play ran to the end through `backup` and `homelab_status`. The one `changed` is a false positive in `docker : Download Docker's GPG key` (below).

## Prod rollout of A5 and A6 (19 Dec, about 20:50)

PR #15 merged (`4e9be7a`). **My decision: a conscious exception to "one server change per day"**, the third server change on 19 Dec (after PR #11 and A4), because the dry run showed nothing would change. Run by me; results as I reported them:

- **Dry run** (about 20:50): `site.yml --check --diff` against prod, `ok=71 changed=1 unreachable=0 failed=0 skipped=12`. The only change was `docker : Download Docker's GPG key`, the check-mode false positive (below). No diffs. Every `portainer_stacks` read ran, and every report task was skipped. **Prod's first dry run to get through the whole play.**
- **No updates were waiting:** `apt list --upgradable | grep -i docker` printed nothing, and the apt upgrade task was `ok`.
- **Real run**, right after: `ok=71 changed=0 unreachable=0 failed=0 skipped=12`. "Restart Portainer: its Docker socket is stale" and its `--check` report were both skipped.
- **Afterwards** (one ssh call): Docker 29.10.2. Portainer `StartedAt` `2026-12-19T07:30:35Z`. The host's `/run/docker.sock` and Portainer's `/proc/<pid>/root/var/run/docker.sock` both `29 128104 1` (device, inode, link count): they match.

~~**Still to do: the prod rollout**~~ **done 19 Dec** (above).

### Found during the rollout: the nightly backup re-binds Portainer's socket

Portainer's `StartedAt` (07:30:35 UTC) is 02:30 EST: the nightly backup, which stops and starts Portainer (`docker stop` and `docker start` in `homelab-backup.sh`). A container start binds the socket file that's there at that moment, so a stale socket after a Docker upgrade by hand fixes itself by 02:30 the next night. That shortens the gap A5 leaves between runs to less than a day.

- **How sure:** shown in the source and by the restart test; a stop and start on a stale socket hasn't been run. The source is Moby's `master` branch, not the 29.10.2 tag. In `daemon/restart.go`, `containerRestart` calls the same internal `containerStop` and `containerStart` that `docker stop` and `docker start` use (`daemon/stop.go`, `daemon/start.go`). `containerStart` sets up the mounts (`setupMounts`) and builds a new runtime spec (`createSpec`) and containerd task on every start. The restart test is A5's on the test VM (above): after "Restart Portainer", Portainer's socket went from inode 1926 (`nlink=0`) to the host's 8299 (`nlink=1`), and Docker through Portainer answered 200.
- **Recorded in:** the [security baseline](../security-baseline.md#known-gaps) (the socket gap's "What's left") and the [portainer role README](../../roles/portainer/README.md).

## Open items from A5 and A6 (not fixed here)

- **`homelab_status : Enable and start the status timer` fails in `--check` on a host without the unit.** The template tasks don't write `homelab-status.timer` in check mode, and ansible-core's `fail_if_missing()` fails in check mode too: "Could not find the requested service homelab-status.timer: host" (read in the ansible-core 2.21.6 source). Prod and the test VM already have the unit, so their dry runs aren't affected. A real `--check` on a host without it is unverified.
- **`--check` on a new host stops early.** Check mode doesn't install Docker or create the Portainer container, so the `community.docker` tasks and `portainer_stacks : Build the Portainer API address` can't work there. A dry run is for a host that's already built.
- **`docker : Download Docker's GPG key` reports `changed` in `--check`.** In check mode `get_url` sends a HEAD request and compares its empty body with the key on disk (ansible-core source), so a key that hasn't changed still shows `changed`. The real run reports `ok`. Why download.docker.com answered the HEAD with something other than a 304 is unverified. A `checksum:` on the task would avoid it.
- **A My Day check for a stale Portainer socket:** compare the device and inode of the host's socket and Portainer's `/proc/<pid>/root/var/run/docker.sock`, as the role does, so a stale socket between runs shows as a CHECK in the paper. Not in this change. Lower priority since the rollout: the 02:30 backup re-binds the socket (above).

## B9: CI for the news code and the stacks

**Why:** CI ran only `ansible-lint`. About 2,600 lines of Python (`stacks/news/app/build.py` and `scheduler.py`, `roles/homelab_status/files/homelab-status.py`) and `paper.yaml` were never checked, and a push to `main` reaches the server within 5 minutes (Portainer's Git poll). A broken `paper.yaml` would stop the next morning's paper.

**What CI does now:** a second job in [`lint.yml`](../../.github/workflows/lint.yml), `news code and stacks`, runs alongside `ansible-lint`. It needs no secret and installs nothing from PyPI.

1. **In the news image's own base**, read from the `FROM` line of `stacks/news/Dockerfile` (`debian:trixie-…-slim`, pinned by digest), so a base bump in the Dockerfile moves CI with it. `apt-get` installs `python3`, `python3-yaml` and `python3-pyflakes` from Debian's signed archive. The repo is mounted read-only, and bytecode goes to `/tmp` (`PYTHONPYCACHEPREFIX`). Then:
   - `py_compile` on the three scripts;
   - `pyflakes` on the same three (undefined names, unused imports and the like): in the trixie package, 3.2.0-3;
   - `build.py check` on `paper.yaml`. It imports only PyYAML at the top, so it runs without Calibre, feedparser, lxml or Pillow.
2. **`py_compile` on `homelab-status.py` with Python 3.14**, the ThinkPad's version (`python3` 3.14.3 in Ubuntu 26.04), through `actions/setup-python`.
3. **`docker compose config -q` on all four stacks**, with the runner's own compose. `dns` gets dummy values for the two variables it requires: `PIHOLE_PASSWORD: ci-dummy` and `HOMELAB_IP: 192.0.2.1`, an address reserved for documentation.

**Options not chosen:**

- **`setup-python` 3.13 and `pip install PyYAML`:** faster, but the patch versions would only be close, and PyYAML would come from PyPI.
- **ruff:** one more tool from PyPI. pyflakes from Debian catches the undefined names that `py_compile` misses.

**Tests (PR #17):**

| Commit | What | `news code and stacks` |
| --- | --- | --- |
| `659f8ce` | The new job, on `main`'s code | **success** in 18 s: Python 3.13.5 in the base image, pyflakes 3.2.0 reported nothing, `paper.yaml OK: 5 sections, 27 feeds, up to 30 articles`; Python 3.14.11 for the status script; Docker Compose v5.1.3, all four stacks parse |
| `40bce66` | Throwaway: Politics `max_articles: nine` in `paper.yaml` | **failure** at `build.py check`, exit code 1 |
| `ea6be74` | Revert of `40bce66` (`stacks/` identical to `main` again) | **success** |

`ansible-lint` passed on all three. Pushing the branch deployed nothing: Portainer tracks only `main`, and the squash merge leaves the two test commits out of it. Locally, before the PR, the same checks passed on `main`, and a YAML syntax error in a copy of `paper.yaml` also made `build.py check` exit 1.

**Not covered:**

- ~~`main` has no branch protection, so a red CI doesn't block a merge.~~ **Since 19 Dec, after PR #17:** a GitHub ruleset on `main` requires both checks, `ansible-lint` and `news code and stacks` (my setting, as I reported it).
- CI on a push to `main` runs after the merge, so it can't stop a deploy that's already on its way. The PR's run is the gate.
- Whether the runner's compose parses files exactly as Portainer's does is unverified.
- The news image itself isn't built in CI (it downloads all of Calibre). A broken `Dockerfile` would still only show on the server.

### Open item from B9 (for A7)

- ~~**`build.py check` crashes on a non-integer `max_articles`.**~~ **Fixed in A7 (below).** With `max_articles: nine`, `check_paper` runs the Politics `% 3` check before the type check, and stops with a traceback (`TypeError: not all arguments converted during string formatting`) instead of an `ERROR` line. It still exits 1, so CI goes red (shown above), but the message doesn't say what's wrong. Check the type first.

## B10: tests in the repo

**Why:** the checks so far were throwaway scripts: A4's 11 WireGuard compare cases, Pocket News' "tested locally" runs and the DST slot check. Nothing re-ran them when the code changed.

**What's new:** a [`tests/`](../../tests/README.md) folder that CI runs in both required jobs. No server change.

| Test | What it covers | Job |
| --- | --- | --- |
| `test_scheduler.py` | `next_slot` around both DST changes in 2026 and 2027 (four slots each, local time and UTC offset), during the skipped and repeated hours, a slot at exactly "now", and that `paper.yaml`'s 04:30 and 05:00 exist exactly once on every day of 2026 and 2027 | news code and stacks |
| `test_build_status.py` | `read_status`: OK, not configured, missing, broken JSON, no `generated`, wrong schema, no time zone, 3 h old, exactly 2 h, written in UTC, 1 h in the future, 5 min ahead (tolerated). `homelab_lines`: the healthy sample gives the nine expected lines, plus missing, `error` and `checked: false` sections, an odd value, and each CHECK: containers, reboot and security updates, the disk at 85%, the backup at 26 and 27 h and failed or missing, failed units, Pi-hole with no queries, unknown peers, the certificate at 30 and 29 days | news code and stacks |
| `test_clean_url.py` | `clean_url`: the `utm_` and `at_` prefixes and the six exact names removed, `reference`, `sources` and `refresh` kept, fragment dropped, host lowercased, path case and blank values kept | news code and stacks |
| `wireguard_compare.yml` | `wireguard_host`'s real Compare task against A4's 11 cases, including `(none)` and the container absent with and without a changed `wg0.conf` | ansible-lint |

- **No wall clock and no machine time zone:** every test passes a fixed "now" (04:30 EST on 19 Dec 2026) with `ZoneInfo("America/New_York")`. All four functions already take `now` (or take no time), so no news code changed. Locally, the suite passed with `TZ` set to `America/New_York`, `UTC` and `Pacific/Kiritimati`.
- **Temporary files** (only `read_status`'s test files) go under `/tmp` through `tempfile`. CI mounts the repo read-only.
- **The status sample** ([`tests/fixtures/status.json`](../../tests/fixtures/status.json)) is made up, in the format `homelab-status.py` writes. No data comes from prod.
- **The framework:** stdlib `unittest`, so CI installs nothing new except `tzdata` (the Dockerfile installs it too; `zoneinfo` needs it).

**The wireguard_host change is a pure move:** "Compare the live peers with the inventory", with its comment, went word for word into `roles/wireguard_host/tasks/compare_peers.yml`, pulled in at the same place by a static `import_tasks` (named, as `ansible-lint`'s production profile requires). `site.yml --list-tasks` shows the same WireGuard task names in the same order as before. The test playbook imports the same file with made-up `wireguard_host_peers`, `wireguard_host_live` and `wireguard_host_conf`.

**`pocket_news.recipe` in CI:** it's Python but not a `.py` file, so B9's globs missed it. It's now named in the `py_compile` and `pyflakes` steps, and `pyflakes` also checks `tests/*.py`. On `main`'s recipe, pyflakes 3.2.0 (the trixie version, in a local venv) reported nothing.

**Local runs:** 41 unit tests OK (Python 3.12.3); the WireGuard playbook `ok=34 changed=0 failed=0`, all 11 cases as expected; `ansible-lint` production profile, 0 failures and 0 warnings in 85 files. Docker Desktop wasn't running, so the base-image step was first run in CI.

**Tests (PR #18):**

| Commit | What | `ansible-lint` | `news code and stacks` |
| --- | --- | --- | --- |
| `52e7b4f` | The change | success: 11 cases as expected, `ok=34 failed=0` | success: Python 3.13.5, pyflakes 3.2.0 reported nothing (recipe included), `paper.yaml OK`, **41 tests OK** |
| `83ab9ae` | Throwaway: an undefined name at the end of `pocket_news.recipe` | success | **failure** at pyflakes: `pocket_news.recipe:190:18: undefined name` |
| `467136e` | Revert | success | success |
| `573b2fa` | Throwaway: `ref$` taken out of `clean_url`'s regex | success | **failure**: 2 of 41 tests (`ref=x` kept; the two-feeds story no longer matches) |
| `9391440` | Revert | success | success |
| `92416c0` | Throwaway: the Compare task's live pairs no longer sorted | **failure**: "equal lists, different order: sync needed is True, expected False" | success |
| `66a6344` | Revert | success | success |

After each revert, the tree was identical to `52e7b4f`. Pushing the branch deployed nothing: Portainer tracks only `main`, and `site.yml` wasn't run. The squash merge leaves the throwaway commits out of `main`.

**Not covered:** `homelab-status.py`'s own section functions (they read the host: `/proc`, `docker`, `journalctl`, `openssl`), the EPUB build (needs Calibre), and the rest of `build.py`'s selection and post-processing. Candidates for later, not planned.

**Prod:** no rollout needed. The role change is a pure move, so the next `site.yml` on prod runs the same tasks. A read-only `--check --diff` against prod is the way to confirm it (step 7 of the B10 prompt, run by me; not yet run).

## A7: Pocket News small items

Branch `news-a7-small-items`, 20 Dec. News code only (`stacks/news/app/`), no change to `paper.yaml`. It reaches the server through Portainer's Git poll after the merge: merge in the daytime, away from 02:30, 04:00, 04:20 and 04:30, on a day with no other server change.

### A stuck build left a process behind

**The bug:** at 25 minutes `scheduler.py` stopped `build.py` (`subprocess.run(timeout=…)`), but not its children. On the test VM, a build's process tree is `build.py` → `ebook-convert` → `calibre-parallel --pipe-worker … safe_atexit` (`docker top`, 20 Dec). The Calibre processes kept running, the build lock was released (the lock file isn't inherited by the child), so the 05:00 retry could start beside them, and the work folder in the 512 MB `/tmp` was never deleted (the build's own clean-up runs in a `finally` that a kill skips).

**The fix:**

- The scheduler starts `build.py` in its own process group (`start_new_session=True`). At the limit it sends SIGTERM to the whole group, waits 10 s, sends SIGKILL to the group, and deletes the build's `build-*` folders in `/tmp/pocket-news`.
- `ebook-convert` gets `CALIBRE_TEMP_DIR` inside the build's work folder, so Calibre's temporary files leave with it instead of piling up in `/tmp`.
- `build.py` deletes any `build-*` folder left by a stopped build (or a container restart) right after it takes the build lock, so only when no other build runs.

### The timeouts didn't add up

**Before:** each Calibre pass could take 20 minutes (`run_calibre`), up to three passes, inside a 25-minute build. Three slow passes couldn't finish, and a second or third pass that hit the scheduler's limit lost the paper even though pass 1 had produced a book (each pass deleted the previous pass's EPUB).

**Now (option T1, approved):** one set of limits in `build.py`, which the scheduler imports: `BUILD_LIMIT` 25 min, passes end `FINISH_RESERVE` 3 min before it (post-processing, `verify` and the library), `PASS_LIMIT` 10 min per pass, and no pass starts with less than `MIN_PASS` 2 min left. Each pass has its own folder (`pass1/`, `pass2/`, …), so a later pass that can't start or finish in time publishes the last good pass without its missing articles, as pass 3 already did. Only a first pass that fails stops the paper. A normal pass takes 10–25 s (test VM, 20 Dec), so the limits only catch a hung pass. Option T2 (a fixed 7 minutes per pass) was simpler but still lost the paper on a late timeout.

### The cover kept a lead headline that failed

The cover was drawn before each pass. A lead that failed on pass 1 or 2 was replaced on the next pass, but one that failed on pass 3 left the book with its headline still on the cover. The build now draws the cover again from the final article list (after the last pass and the rebalance) and puts it in place of Calibre's cover image (`postprocess_epub(cover=…)`, report key `cover_redrawn`). A lead that failed leaves the cover with **no headline** (approved): the masthead, date, edition line and the section list only. The section list comes from the final list too, so a section that emptied leaves it.

### `build.py check` and bad numbers

From B9: `max_articles: nine` stopped `check` with a `TypeError` traceback. `keep_issues: seven` crashed the same way (`int("seven")`), and `true` passed as a number for both (a bool is an int in Python). Both must now be whole numbers, and a bad value gives one `ERROR` line and exit 1: `ERROR section Politics: max_articles must be a positive whole number`, `ERROR keep_issues must be a whole number, at least 1`. `keep_issues: "7"` (a quoted number) is now refused too; `paper.yaml` has `7`.

### `legacy_issue_title()` removed

Removed now, as decided 19 Dec, without waiting for 26 Dec. The same-day match is a small function, `same_day_issues`, that compares the exact title. The only effect: a `build --force --date` for a day before 19 Dec would add a second issue for that day instead of replacing it. Nobody does that, and the old-title issues (12–18 Dec) leave the 7-issue library on their own by the 25 Dec build. Nothing to delete by hand.

### Kotaku and The Hill

- **Kotaku: kept** (my decision, 20 Dec). Its pages refuse Calibre from the test VM: in test build (a) below, each of the three passes picked one Kotaku article and each failed (the feed itself was fine, 20 items), so the paper went out with 29 articles. A probe from WSL (not the build's user agents) also got 403 on three Kotaku pages. On prod, 19 Dec: two Kotaku pages failed and were replaced on the next pass ([Week 12 log](week-12.md)). 20 Dec 04:30 on prod (one read-only `ssh` call): one pass, no failed page, Kotaku's feed ok (20 items); whether a Kotaku article was in that paper is unverified. Prod's `docker logs` start at the container's last restart, so older mornings weren't in it. The WSL probe's alternatives (Eurogamer, PC Gamer) are noted for a later look. **21 Dec on prod:** one Kotaku page refused with HTTP 403 on pass 1 and was replaced ([below](#a7-on-production-20-and-21-dec)).
- **The Hill: still watching.** 20 Dec on prod: feed ok (15 items), no failed page; none on 18 or 19 Dec either (Week 12 log). **21 Dec on prod:** feed ok (15 items), two pages refused with HTTP 403 on pass 1, both replaced ([below](#a7-on-production-20-and-21-dec)).

### Tests

**Unit tests** (`tests/`, run by CI in the news image's Debian base): 70 in all, 29 new.

| File | New tests |
| --- | --- |
| `test_scheduler.py` | `run_build` with a fake build (`sh` starting a `sleep` child): a normal exit keeps its code; a stuck build returns 1, its child is gone and its `build-*` folder deleted; a child that ignores SIGTERM is killed; the build gets its own process group; the limits agree (passes end before the scheduler's limit, which ends before the 05:00 retry) |
| `test_build_check.py` (new) | `max_articles` as `"nine"`, `None`, `true`, `9.0`, a list, missing, `0`, `-3`, `10` in a balanced section; `keep_issues` as `"seven"`, `None`, `true`, `0`, `7.5`, `"7"`, missing; `build.py check` prints one `ERROR` line and exits 1; the real `paper.yaml` passes |
| `test_build_issue.py` (new) | `pass_timeout` (a normal morning, less left than a pass, too little to start, three slow passes fit); `same_day_issues` (an old-title issue on the same day doesn't match); `remove_work_folders` (only `build-*` folders go); the cover: the lead's headline and outlet are drawn, a lead dropped on the last pass leaves only the masthead and section list, an emptied section leaves the footer; `replace_cover` in a small EPUB, and a book with no cover |

- **CI installs `python3-pil` and `python3-lxml`** too, the image's own packages, for the cover tests, and sets `PN_TESTS_REQUIRE_IMAGING=1` so they fail there instead of being skipped. In WSL (no Pillow) they're skipped; they passed locally in a scratch venv with PyPI's Pillow and lxml.
- **Red checks, locally:** with `os.kill` in place of `os.killpg`, the two stuck-build tests failed; with the old `% 3` check back, five `check` tests failed (four with the traceback).

**On the test VM** (20 Dec, a throwaway image `pocket-news-test:news-a7` from this branch's commit, one-off containers with the stack's settings: read-only root, 512 MB tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, the status folder read-only; the `news` stack untouched):

- **(a) A normal test build** (`build --no-library --out`): exit 0 in 58 s; `ebook-convert` started 12 s in, passes of 23, 11 and 11 s (one Kotaku page failed on each). `verify`: "OK: every check passed", `2026-12-20 Sunday`, 29 articles, Politics 3/3/3, My Day page 2, a 480×800 baseline cover, no fonts. That the `post-processing` report said `cover_redrawn: True` wasn't seen (my log filter cut the line); the replacement is covered by the unit tests.
- **(b1) A stuck build:** `scheduler.run_build(..., limit=20)` stopped it during pass 2's `ebook-convert`. Two seconds later only `tini`, `sh` and the listing ran in the container (no `build.py`, `ebook-convert` or `calibre-parallel`), and `/tmp` held only `calibre-config` and `pocket-news/build.lock`.
- **(b2) A pass timeout** (`PASS_LIMIT` patched to 5 s): `build failed: ebook-convert was stopped after 5 s` (pass 1, so nothing to fall back to). `run_calibre` kills only `ebook-convert`; three seconds after the build ended, Calibre's `calibre-parallel` worker was gone too, so it exits on its own and `run_calibre` needs no group of its own.
- **Clean-up:** `/tmp/pn-test` and the images `pocket-news-test:news-a7` and `pocket-news-test:news-week13-checks` (a leftover from 19 Dec) deleted. No `site.yml` run, no change to the VM's stacks.

### A7 on production (20 and 21 Dec)

PR #19 merged 20 Dec (`244ce1c`). Portainer's Git poll redeployed the `news` stack on prod at 08:50; no `site.yml` run, no other server change that day.

**The 21 Dec 04:30 build**, the first real build on the new code (as I reported it, 09:33):

- `done: 2026-12-21 Monday, 30 articles, 0 failed feed(s), 10 skipped`, exit code 0.
- `cover_redrawn: True`, 17 images kept, 0 articles trimmed. No `X4-SAFETY`, `VERIFY` or `balance:` line.
- My Day on page 2 with 0 CHECK; homelab status from 04:20:08, all OK; weather 3 lines, 0 alerts.
- Pass 1: 3 article pages failed (The Hill 2, Kotaku 1); pass 2 replaced them, and no failure was logged after it. Both feeds ok (The Hill 15 items, Kotaku 20).
- **On the X4:** everything looks good.

**Why the pages failed** (one read-only `ssh` call, 21 Dec: `docker logs news` for the build, the traceback under each `Failed to download article` line): all three are `HTTP Error 403: Forbidden` in `pn_download` (line 113 of the recipe), so the sites refused the pages; none is a recipe error (`pn_article`).

| Outlet | Article | Error |
| --- | --- | --- |
| The Hill | Trump calls lame-duck period one of history's 'most productive Legislative Sessions' | HTTP 403 in `pn_download` |
| The Hill | GOP rep on potential US operations in Cuba: 'I'll leave that to Marco Rubio' | HTTP 403 in `pn_download` |
| Kotaku | Yakuza Boss Regrets How Recent Comments About Female Players Were Interpreted, … | HTTP 403 in `pn_download` |

**Unverified:** whether a Kotaku article was in the paper. `paper.yaml` unchanged: Kotaku and The Hill both kept and watched.

## A8: release v2.3.0

Branch `release-v2.3.0`, 21 Dec. Docs only, no server change.

- **Release `v2.3.0`** covers `v2.2.0..main`: PRs #9–#19 and this one (formatting round 1, My Day, the date-first title, A4, A5/A6, B1, B9, B10, A7). Tags `v2.3.0` and `week-13` go on this PR's merge commit, made by me after the merge, with the release notes on GitHub. `week-13` marks the release; Part B (B2–B8, B11) continues on this page.
- **README:** the "Release notes" link at the top pointed to v2.1.0; it now points to v2.3.0. The Roadmap gets v2.2.0 and v2.3.0 lines, and the week-by-week list a Week 13 line.
- **This page:** A7 on production (above).

## B3: apt `lock_timeout`

Branch `fix-apt-lock-timeout`, 21 Dec. Server change: `playbooks/site.yml`. Tested on the test VM; merged 21 Dec (PR #21, `c51b980`) and on production since 21 Dec, about 10:50 ([below](#b3-on-production-21-dec-about-1050)).

### The problem

Ansible's `apt` module waits 60 seconds for apt's locks by default, then fails. On a fresh install, the overdue apt timers start `unattended-upgrades` right after boot, and it holds the locks while it installs. That failed the first from-zero run in Week 11 ([Week 11 build log](week-11.md), item 4). By my report, it nearly happened again on 18 Dec. Which lock Week 11 failed on is **unverified**: the build log doesn't record the error message, and that task refreshes the cache (the lists lock) before it runs apt-get (the dpkg lock). The fix covers both.

### What `lock_timeout` does (ansible-core 2.21.6 source)

- **The retry loop.** `apt.py` sets a deadline of `lock_timeout` seconds and retries on `LockFailedException`. python-apt raises that when `cache.update()` can't take `/var/lib/apt/lists/lock`. So it applies only when a task refreshes the cache: always in the `docker` role's two `update_cache` tasks (they have no `cache_valid_time`), and in `base`'s upgrade task only when the cache is more than an hour old. The loop has no sleep.
- **`DPkg::Lock::Timeout`.** Every apt-get call the module makes gets `-o DPkg::Lock::Timeout=<lock_timeout>` (install, remove, dist-upgrade, autoremove). In apt's source (`debsystem.cc`, `main` branch) that covers the two dpkg locks, `lock-frontend` and `lock`, retried once a second. The archives lock (`/var/cache/apt/archives/lock`) is taken without waiting, but only after apt-get holds the dpkg locks.
- **The two waits are separate,** so one task can wait for the lists lock and then for the dpkg lock, longer than `lock_timeout` in total.
- **`apt-get dist-upgrade` always takes the dpkg lock,** even with nothing to upgrade (`OpenForInstall()` opens the cache with the lock). An install of a package that's already there never runs apt-get.
- **`deb822_repository` runs apt only** when `python3-debian` is missing and `install_python_debian` is true (default false). The `docker` role installs `python3-debian` in the task before it, so it needs no timeout.

### The fix

```yaml
module_defaults:
  ansible.builtin.apt:
    lock_timeout: 600
```

This is in the `site.yml` play. It covers all seven `ansible.builtin.apt` tasks (three in `base`, four in `docker`), and any added later.

- **Per-task `lock_timeout` not chosen.** It's visible on each task, but it's 7 copies, and an 8th apt task would quietly get 60 s. Play-level `module_defaults` reaches role tasks and `import_tasks` files: read in the source (an inherited field) and shown with a throwaway localhost playbook. A role run from another playbook gets 60 s; no other playbook uses apt today. Both role READMEs say so.
- **A wait on `fuser lock-frontend` before the play not chosen.** It races, and the apt timers can start partway through a run.
- **The cost:** a stuck dpkg makes a run wait up to 10 minutes before it fails, instead of 1. The first failing task stops the host, so this doesn't add up across the seven tasks. No ADR: small and easy to undo.

### Tests on the test VM: holding the lock on purpose

- **Before the tests:** `apt-daily-upgrade` had just run (10:05), so I waited until it finished. A prep run of `main`'s `site.yml --tags updates` with no lock held: `ok=5 changed=1`, 17.7 s (5 Kerberos libraries, 1.22.1-2ubuntu4.3 → 4.4; Docker stayed 29.10.2). After it, nothing was pending and the apt cache was fresh, so L1 and L2 measured only the lock.
- **The lock holder** (throwaway, not committed): run in the background as root through `ansible -b -B 180 -P 0`, a Python one-liner holds one lock file for 120 s with `fcntl.lockf(LOCK_EX|LOCK_NB)`. That's the same `fcntl` write lock apt takes (`F_SETLK`, `F_WRLCK`); `flock(1)` wouldn't conflict with it on Linux.
- **The probe** (as root, also throwaway): a non-blocking `lockf` on each of the four lock files, released at once. Before every run and after every holder exited, it showed all four free and no apt, dpkg or holder process left. No test package was installed.
- **Timing:** `time`, plus the `ansible.posix.profile_tasks` callback for each task.

| Run | Lock held, 120 s | Code | Task | Duration | Result |
| --- | --- | --- | --- | --- | --- |
| L1 | `/var/lib/dpkg/lock-frontend` | `main` (`c44a550`), `site.yml --tags updates` | `base : Update apt cache and upgrade all packages` | **60.76 s** | **failed:** `E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend)`, after `Waiting for cache lock: … held by process 7835 (python3)` |
| L2 | `/var/lib/dpkg/lock-frontend` | branch, same command | same | **118.52 s** | **passed**, `ok=5 changed=0` |
| L3 | `/var/lib/apt/lists/lock` | `main`, `site.yml --start-at-task "docker : Install packages needed to add Docker's repository"` | that task (`update_cache: true`) | **60.67 s** | **failed:** `Failed to lock apt for exclusive operation: … Could not get lock /var/lib/apt/lists/lock. It is held by process 9373 (python3)` |
| L4 | `/var/lib/apt/lists/lock` | branch, same command | same | **119.79 s** | **passed**; the rest of the play ran, `ok=57 changed=0 failed=0 skipped=10` |

L1 ran on `main` before the change was made on the branch.

### From zero: `01-fresh-install`, then `site.yml` straight away

Checkpoint `13-before-b3-zero` was taken first. The restored VM's clock showed UTC until `base` set the time zone; the times here are EST.

**Run 1: the lock wait worked, then an image pull timed out.**

- At boot, `apt-daily.service` was already running (`unattended-upgrade --download-only`).
- `base : Update apt cache and upgrade all packages` started at 10:22:39. `unattended-upgrade` started installing at about 10:23 a backlog of about 100 security packages on the November checkpoint, including `libc6`, `dpkg`, `sudo`, `openssl` and a new kernel. A check from outside at 10:28 showed Ansible's `apt-get … DPkg::Lock::Timeout=600 dist-upgrade` waiting behind it. "All upgrades installed" came at 10:28:31, and **the task passed after 431.65 s**. With `main`'s 60 s it would have failed at about 10:23:40.
- **Then `portainer : Run the Portainer container` failed after 30.76 s:** `ok=44 changed=27 failed=1`, 8 m 30 s in all. The task is `no_log`, so Ansible showed only "censored". Docker's journal had the cause: `fetch failed … Head "https://registry-1.docker.io/v2/portainer/portainer-ce/manifests/2.45.4": dial tcp 54.205.125.82:443: i/o timeout` at 10:31:06.
- It looked transient: 30 s later, `curl https://registry-1.docker.io/v2/` from the VM answered 401 (the normal answer without a login) three times in 0.2–0.6 s, from three other Docker Hub addresses. WSL answered the same, and DNS resolved the name. Why that address timed out is unverified. Not related to B3: no retry was added here (B12, below).

**Run 2: from zero again (`01-fresh-install` restored a second time).**

| Time | Event |
| --- | --- |
| 10:33:02–10:34:14 | `apt-daily.service`: the cache refresh and `unattended-upgrade --download-only` |
| 10:33:33 | `site.yml` reaches `base : Update apt cache and upgrade all packages` |
| 10:34:14–10:39:37 | `apt-daily-upgrade.service`; `unattended-upgrade` installed from 10:35:27 until "All upgrades installed" at 10:39:36 |
| 10:39:40–10:40:51 | Ansible's `apt-get … DPkg::Lock::Timeout=600 dist-upgrade` (apt history), as soon as the lock was free |

- **The first apt task: 440.29 s,** about 6 m 7 s of waiting and 71 s of its own work. Which lock it waited on before 10:34:14 (the lists lock during `apt-daily`, or the dpkg lock) isn't recorded.
- **The run:** `ok=78 changed=46 failed=0 skipped=13`, **8 m 34 s**. Every Ansible apt-get in the apt history has `DPkg::Lock::Timeout=600`.
- **The second run, right after:** `ok=70 changed=0 failed=0 skipped=13`, 44 s.

**What it means for recovery:** on an install image a month old, the first apt task waited 6–7 minutes for unattended-upgrades. Without the fix, the run would have failed instead. The 2026-11-26 drill took 2 m 20 s for `site.yml` and met the 10-minute RTO (5 m 13 s). Waiting for unattended-upgrades on an old install could push a real recovery past 10 minutes ([disaster-recovery.md](../runbooks/disaster-recovery.md#summary)).

### Docs

`playbooks/site.yml` (a comment with the setting); the [base](../../roles/base/README.md) and [docker](../../roles/docker/README.md) role READMEs; [restore.md](../runbooks/restore.md) Part 2 step 1; [disaster-recovery.md](../runbooks/disaster-recovery.md) (the measured wait); the [Week 11 build log](week-11.md)'s note, marked done.

### B3 on production (21 Dec, about 10:50)

Run by me; results as I reported them.

- **Dry run** (`site.yml --check --diff`): `ok=71 changed=1`, only the known false positive in `docker : Download Docker's GPG key`.
- **The real run:** `ok=71 changed=1 failed=0`, 1 m 16 s. The change was the package upgrade, which the dry run didn't show (a dry run doesn't refresh the apt cache): 5 Kerberos libraries, 1.22.1-2ubuntu4.3 → 4.4, at 10:50:29. The apt history shows `DPkg::Lock::Timeout=600`.
- **After:** Docker 29.10.2 (unchanged), six containers up, 0 failed units, no reboot needed.

### Open item from B3

- **B12: downloads without retries** (fixed 22 Dec, [below](#b12-retries-for-the-downloads)). `portainer : Run the Portainer container` pulls its image inside the task, with no retries, and its `no_log` (the container's env holds the setup token) hides a failed pull: run 1 above showed only "censored". The `backup` role's `alpine` pull and `docker : Download Docker's GPG key` have no retries either. Idea: a separate `docker_image` pull task before "Run the Portainer container", with `retries`/`until` and without `no_log` (an image pull holds no secret), and the same for the other two. Not in this change.

## C1: Financial and Technology refocused, Science removed

Branch `news-c1-sections`, 21 Dec. Server change: the `news` stack (`stacks/news/`), through Portainer's Git poll after the merge.

**My decision, 21 Dec 15:13: C1 and C2 both go to production today,** after B3 this morning, so the 22 Dec paper has them. A conscious exception to one server change per day. The rest of the rules stand: a test build on the test VM, my check on the X4, CI green, and I merge. Merge cutoff 22:00.

### The problem

Financial and Technology read like more Politics. Both took the newest items, round-robin, from general feeds (NPR, BBC, CBS, Wired and others), and nothing filtered by topic. I asked for Financial to be the stock market, crypto and a little policy where it touches markets, Technology to be security, AI and new products, and Science to go.

### The sections (approved 21 Dec)

30 articles: the lead 1, Politics 9 (unchanged), Financial 7, Technology 8, Play 5. The feeds, caps and filters are in [`paper.yaml`](../../stacks/news/paper.yaml) and [ADR 0010](../adr/0010-pocket-news.md#2-source-selection).

- **Financial:** ABC News Business 2 (AP's market stories only), Decrypt 1 (no AI stories), Cointelegraph 1, BBC Business 3, Federal Reserve 1. At most two crypto stories a day. Dropped: NPR Business, CBS News MoneyWatch.
- **Technology:** Help Net Security 2, The Hacker News 1, New Atlas Technology 2, MIT News AI 1, Tech Xplore AI 2, IEEE Spectrum AI 1. Dropped: Ars Technica, TechCrunch, IEEE Spectrum (all topics), Engadget, Wired.
- **Science:** removed (NASA, Quanta Magazine, Ars Technica Science, BBC Science).
- **A short section is fine** (decided 21 Dec): a morning that can't fill Financial or Technology prints fewer articles, never general news. Without an ABC market story or a Fed release (weekends, holidays), Financial is BBC 3 and crypto 2.

### Research (21 Dec, from WSL)

Every feed was fetched with the build's own code and user agent, and one article page from each was downloaded with `curl`, once with a Chrome user agent (what Calibre's browser sends) and once with the build's `PocketNews/1.0`.

- **All the approved feeds answered.** ABC's old `abcnews.go.com` address redirects to `abcnews.com`.
- **ABC's market stories:** 3 matching headlines in 5 days (Thu 17 and Fri 18 Dec), for example "How major US stock indexes fared Thursday 12/17/2026", published at 02:26 ET, in time for 04:30. No Friday market story was in the feed, so a Monday paper has none (Friday's would be outside 36 hours). I decided against a 72-hour window for ABC.
- **Tech Xplore:** its article pages answered a browser user agent with HTTP 403 and a Cloudflare "Checking your connection" page, and the build's agent with the full article. Approved: `page_user_agent: pocket-news` for that feed.
- **BleepingComputer** (my first choice for security): the same browser check on its article pages. I chose to replace it rather than work around a block, with **Help Net Security**, whose pages answered both agents. SecurityWeek and Dark Reading answered both with 403; The Register's security feed had nothing in the last 36 hours.
- **The Hacker News** answered both agents. Its feed has no categories, and its vendor posts are marked only on the article page ("a contributed piece from one of our valued partners"), so its filter goes by headline.
- **Filters checked on whole feeds** (any age), with the finished code:
  - **Help Net Security:** its "Industry news" (vendor press releases) and "Reviews" (book reviews) categories exist (their category feeds); "Product showcase", "Sponsored" and "Webinars" don't (404), so they're not in the filter. Its regular "Week in review", "New infosec products of the week/month" and "Cybersecurity jobs available right now" posts exist (found by search; none was in the live feed). On the main feed plus those two category feeds: 20 of 30 left out, all 10 press releases and all 10 reviews; all 10 main-feed items kept. Whether the main feed carries Industry news at all is unverified.
  - **IEEE Spectrum AI:** 3 of 30 left out: "The Top 6 Tech Policy Stories of 2026" and "Humans Have Rights. Machines Do Not." (category `Technology-policy`), and "California Compels Big Tech to Label Media to Reveal Deepfakes" (headline). `\blaws?\b` was left out of the headline patterns so "scaling laws" and "Moore's Law" stay (decided 21 Dec).
  - **MIT News AI:** 2 of 50 left out by its `Startups` category: two alumni company profiles, neither research.
  - **The Hacker News:** 5 of 50 left out: three vendor posts (advice and predictions) and its two weekly round-ups. "Rebuild the planet", a first-person essay, gets through; accepted.
- **Ratings:** no AllSides or Ad Fontes rating was found for Decrypt or Cointelegraph by web search; AllSides refuses automated requests, so a check on its site by hand is still to do. The glossary says "No AllSides or Ad Fontes rating found (searched 21 Dec 2026)".
- **Unverified at the time:** that the live feeds answer from the server's address (only checked from WSL and, in the test build, from the test VM).

### Code (`build.py`, the recipe, `paper.yaml`)

1. **Per-feed `filter`:** `keep_titles`, `skip_titles` (regular expressions, case ignored) and `skip_categories` (exact, case ignored), after the paper's skip rules. `check` refuses an unknown key, a bad pattern or anything but a list of strings. `plan` now lists every item left out, with the reason (`filter: …`, `printed on …`, or a skip rule).
2. **Per-feed `max_age_hours`,** from 1 to 168 (the paper's own setting is now checked too). 96 for MIT News AI and IEEE Spectrum AI, which publish about once a day or less.
3. **A memory of printed articles:** `state.json` keeps each issue's article addresses and headline keys under `printed`, for 8 days (longer than the longest window), the lead included. A build leaves out what an earlier day printed, never its own day's articles, so `build --force` rebuilds an issue as it was. Only a successful library build writes it; a `--no-library` test build reads it and leaves it alone; an old `state.json` without the key works. The build logs `memory: leaving out articles printed on N earlier day(s), …`.
4. **Feed times read as UTC:** `to_items` used `time.mktime` on feedparser's `published_parsed`, which is UTC. In the container (TZ America/New_York) every article looked 5 hours newer (4 in summer), so "36 hours" was really 41. It's `calendar.timegm` now (`published_at`). On 21 Dec it changed little: Fox News Politics went from 25 to 23 items in the window.
5. **`page_user_agent: pocket-news`:** the recipe fetches that feed's pages with a plain request and the build's user agent, not by changing Calibre's shared browser (articles download three at a time). Images still come through Calibre.

### Tests

`tests/test_build_feeds.py` (new, 34 tests): `check` on each new setting; `filter_reason`, and `paper.yaml`'s real filters against real headlines (ABC, The Hacker News, Help Net Security, IEEE Spectrum AI, MIT News AI); a feed's own window; feed times with `TZ=America/New_York`, winter and summer; the memory (an old `state.json`, malformed entries, `build --force` on the same day, a rebuild replacing the day, pruning, other keys kept); `make_plan` with fake feeds: yesterday's articles and lead stay out, the lead moves to the next story, a moved story is caught by its headline, Politics stays 3/3/3. All 104 tests pass. **Red check:** with `time.mktime` back, the three time zone tests failed (09:30 UTC read as 14:30).

### On the test VM (21 Dec, about 15:45 EST)

A throwaway image `pocket-news-test:news-c1-sections` from the branch's commit, and a one-off container with the stack's settings (read-only root, 512 MB tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, the status folder read-only); the `news` stack untouched. Its `/library` was a throwaway folder holding a made-up `state.json` that marked two of the day's real headlines as printed on 20 Dec: the lead ("Ukrainians in 'tormented city' see life upended by Russian strikes", BBC) and a Politics item (ABC).

- **`build --no-library --out`:** exit 0 in 75 s, three passes. The log: `memory: leaving out articles printed on 1 earlier day(s), 2026-12-20 to 2026-12-20`; `done: 2026-12-21 Monday, 25 articles, 0 failed feed(s), 29 skipped`.
- **The memory:** neither seeded headline is in the book; the lead moved to BBC World's next story. `state.json`'s checksum was the same after the build.
- **Pages:** every new outlet in the book came through in full (IEEE Spectrum AI and ABC News Business had no article that day): Help Net Security, The Hacker News, New Atlas, MIT News, Tech Xplore (two articles, 1,305 and 677 words, with images: `page_user_agent` works), Decrypt, Cointelegraph, BBC. One New Atlas page failed on pass 1 with an SSL handshake timeout (not a 403) and was replaced.
- **Why 25, not 30:** Financial had 5 (no ABC market story, no Fed release on a Monday); Politics was trimmed to 2/2/2 after a Hill page failed with HTTP 403 on the last pass (two Kotaku pages also failed with 403 and were replaced). Both are known behaviour, not C1.
- **`verify`:** "OK: every check passed": `2026-12-21 Monday`, Contents Today's Reading | My Day | Lead Story | Politics | Financial | Technology | Play | Glossary of Sources, 25 articles, Politics 2/2/2, no fonts.
- My Day said "homelab unavailable": the VM's `status.json` was 6 hours old (the VM had been off). Expected on the VM.
- **Seen, not changed:** ABC News Politics carried AP sports stories that day (the Chicago Bears, Jerry Jones' Cowboys, Sam Darnold), and one was printed in Politics. Politics wasn't part of C1.
- **On the X4 (as I reported it):** "The X4 works and looks good."

### Docs

[ADR 0010](../adr/0010-pocket-news.md) (amended: the order of the paper, the counts, the source table, what was left out, the per-feed filters, the memory, the time zone fix, `page_user_agent`); the [runbook](../runbooks/pocket-news.md) (the per-feed settings, "No story twice", the log filter); [`tests/README.md`](../../tests/README.md).

### Open items from C1

- **Recheck Decrypt and Cointelegraph on allsides.com and adfontesmedia.com by hand;** web search found no rating.
- ~~**ABC News Politics and sports stories** (above): watch it; a `skip_categories` or a headline filter could fix it in a later item.~~ **Fixed in C2** (below) with a headline filter: the feed gives its sports stories the same `Politics` category and `/Politics/` addresses.

### C1 on production (21 Dec)

PR #22 merged 21 Dec at 15:58 EST (`34144bc`). On production (as I reported it). No `site.yml` run. The first morning paper with it is 22 Dec 04:30, together with C2: it built with 28 articles ([below](#c2-on-production-21-dec-about-1700)).

## C2: summaries and links on Today's Reading, section pages as dividers

Branch `news-c2-front-page`, 21 Dec. Server change: the `news` stack, through Portainer's Git poll after the merge. Goes to production today with C1, by my decision of 21 Dec 15:13 (above, under C1): a conscious exception to one server change per day. Merge cutoff 22:00.

### The problem

The headlines were listed twice: on Today's Reading (headline and outlet), then again on each section's first page, Calibre's menu, with summaries and links. I want them once.

### What changed

- **Today's Reading:** under each section name, every article has its headline as a link to the article, its outlet, and its summary below, cut to `summary_max_chars` (new in `paper.yaml`, 160; `check` accepts 60 to 220) at the last sentence end that keeps at least half, otherwise at a word end with "…". "U.N." and "Jan. 3" don't end a sentence. An article with no summary gets its headline and outlet only. The lead story is listed the same way.
- **The links are made after Calibre** (`link_summary` in `postprocess_epub`), because the article files are only named then. Each headline is matched to the article page with the same headline in the book (headlines are unique in a paper: `make_plan` drops repeats), after trimming and page removal. An entry whose article isn't in the book is removed and the count corrected, so there's no dead link and no link to a removed article.
- **Section pages are dividers:** Calibre's article list is taken off, and the page becomes one full-page picture (below, "The divider pictures"). The page keeps its place in the reading order and its chapter entry, with the articles nested under it. A section with one article is a divider and that article; a section left with no article leaves the book with its chapter entry.
- **The glossary** now counts the articles in the book (their source lines), not the plan's list. A test showed the two could disagree if the plan ever listed an article the book lacks; in a normal build they're the same.
- **`verify`:** the old warnings "the summary has links" and "more than one description" are gone. New: each entry links once to an article page in the book with the same headline; no two entries share a target; no href is longer than 95 bytes; no link outside the entries; section pages have no article list or links; each divider is followed by its articles and its chapter entry nests them. The report says `Summary: N entries, N linked, N with a summary` and `Sections: N divider page(s)`.
- **ABC News Politics: AP's NFL stories left out** (decided 21 Dec, C1's open item). The feed gives them the `Politics` category and `/Politics/wireStory/` addresses, so only the headline tells them apart: `filter.skip_titles` with `NFL`, `playoffs`, `quarterback`, `Super Bowl`, `draft pick`, and 24 team names matched with their capital letter only (`(?-i:…)`). Bills, Chiefs, Giants, Patriots, Texans, Cardinals, Commanders and Saints are left out of the list because those words appear in politics. On the whole feed of 21 Dec (25 items) it left out all 12 NFL stories, including "Secondary injuries put the Chicago Bears in a tough spot", printed in Politics in C1's test build, and kept all 13 political ones; on 189 headlines from the other Politics feeds, ABC Top and Business, BBC World and UPI it left out none. Other sports (NBA, college) are unverified.

### Research (21 Dec)

- **CrossInk 2.0.0** (tag `v2.0.0`, read in the source): internal links (not `http…`) are underlined and collected per laid-out screen page, at most 16 (`EPUB_MAX_FOOTNOTES_PER_PAGE` in `FootnoteEntry.h`, `Page::addFootnote`), not per file, so about 30 links on one Today's Reading are within the limit. The href is kept up to 95 bytes (`FOOTNOTE_HREF_LEN 96`); ours are about 40 (the longest on the test build, 37). The Footnotes menu shows the first 31 bytes of the link text (`FOOTNOTE_NUMBER_LEN 32`).
- **Length of Today's Reading** (C1's test build, 25 entries): 6,391 characters with every summary at the old 220-character cut, 5,663 at 160, 5,027 at 120; about 2,440 for the page as it was (headlines, the lead's summary). The feeds' descriptions were already cut at 220, so 160 saves about 11%.

### Tests

`tests/test_build_front_page.py` (new): `summary_text`, `summary_page`, and a small Calibre-shaped EPUB through the real `postprocess_epub` and `verify_layout` (link targets, CrossInk's href limit, dividers with their chapter entries, a one-article section, a trimmed article, an article lost on the last pass, an empty section, and `verify` catching a dead link, a shared target, a missing link, a long href, a section page with its list, a chapter entry that lost its article). `tests/test_build_feeds.py`: `check` on `summary_max_chars`; the ABC filter on the feed's 25 real headlines of 21 Dec, plus a made-up one with "bears", "jets" and "lions" in lower case. 129 tests pass (in a scratch venv with PyPI's lxml and Pillow; Docker Desktop wasn't running, so the run in the image's Debian base was first done in CI). **Red check:** with `main`'s `build.py` and `paper.yaml`, 21 of the new tests failed.

**On C1's real EPUB** (a copy, locally): the new divider and link steps made 4 dividers and linked 25 of 25 entries against Calibre's real markup; `verify` clean.

### On the test VM (21 Dec, about 16:30 EST)

A throwaway image `pocket-news-test:news-c2-front-page` from the branch's commit, and a one-off container with the stack's settings (read-only root, 512 MB tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, the status folder read-only); the `news` stack untouched. Its `/library` was a new, empty folder (`/tmp/pn-test-c2/library`), not C1's with its made-up `state.json`.

- **`build --no-library --out`:** exit 0 in 64 s, three passes. Pass 1 lost one page and pass 2 two (a Hill story, two Kotaku pages refused with HTTP 403), all replaced. `done: 2026-12-21 Monday, 28 articles, 0 failed feed(s), 32 skipped`. No `memory:` line: the library was empty.
- **28 articles:** lead 1, Politics 9 (3/3/3), Financial 6, Technology 7, Play 5. No ABC story in Politics: its political stories were older than 36 hours, and the build log doesn't list what was skipped, so the filter on the VM is shown only by the result.
- **`post-processing`:** `dividers: 4`, `summary_linked: 28`, `empty_sections_removed: 0`, `cover_redrawn: True`.
- **`verify`:** "OK: every check passed": Contents Today's Reading | My Day | Lead Story | Politics | Financial | Technology | Play | Glossary of Sources; `Summary: 28 entries, 28 linked, 28 with a summary`; `Sections: 4 divider page(s)`; a 480×800 baseline cover; no fonts. Each divider page holds only its banner.
- **Today's Reading:** 6,507 characters at 160 (7 summaries cut with "…"). A second copy, the same EPUB with each summary cut again to 120 by the same function (17 cut with "…"), came to 5,799; `verify` clean too. For a full 30 articles that scales to about 6,970 and 6,210.
- My Day said "homelab unavailable": the VM's `status.json` was 6.7 hours old. Expected on the VM.
- **On the X4 (as I reported it):** "The X4 looks good." I chose 160. Footnotes, Back and the chapter menu: reported with the second test build (below).

### The divider pictures (asked 21 Dec, after the X4 check)

My request: the section dividers were too empty; make each one a full-page picture, style B of my mockup (gray, larger). This replaced my earlier divider instructions.

- **Layout** (480×800 grayscale baseline JPEG, my spec): "Pocket News" in UnifrakturMaguntia, 52 px, centered at y=46, a 1 px line at y=86 from x=32 to 448; the section name in bold Source Serif capitals, letter-spaced, 48 px on every page (smaller only if a name doesn't fit), centered at y=410, with lines at y=354 (1 px), 361 (3 px), 459 (3 px) and 466 (1 px); the art in gray 185, 300 px, centered at (165, 250) and (315, 600), with a white band behind the name from y=344 to 476.
- **Letter spacing:** 0.19 em (9 px at 48). At the first spacing tried, TECHNOLOGY came out at 46 px; with 9 px all four names are 48 px, and only a longer name is made smaller.
- **Code:** `make_divider_page`, separate from `make_banner`, which still draws Today's Reading, My Day, the Lead Story and the glossary. The 8 pictures are in `stacks/news/art/` (the Dockerfile copies the folder). Each section names two in `paper.yaml` (`divider_art`); `check` refuses a missing file or a path outside the art folder; a section without it gets the page without pictures. A picture that can't be read is a `WARNING` in the log, and the divider prints without it.
- **The page** holds only `div.pn-divider > img.pn-divider-art`, one image so the reader's font size can't move anything. Its no-margin rule is added to the book's stylesheet after Calibre, which drops rules for classes it didn't see (`.pn-banner` has none in the book either). No CSS size: CrossInk 2.0.0 fits an image without one to the page, keeping its shape (read in its source, `ChapterHtmlSlimParser.cpp`).
- **`verify`:** a divider holds its 480×800 picture and nothing else (no text, list or link), and the stylesheet has the `.pn-divider` rule.
- **License:** the pictures are from game-icons.net, CC BY 3.0. [`stacks/news/art/CREDITS.md`](../../stacks/news/art/CREDITS.md) has the license link, the note that they were converted to PNG and the bear mirrored, and the credits (Skoll: donkey, console-controller; Delapouite: elephant-head, charging-bull, rolling-dices; Lorc: processor, padlock; Cathelineau: polar-bear). The glossary ends with one credit line.
- **Tests:** the image's size and format, gray art and a white band, every section name at 48 px, a long name, a section without art, a missing and an unreadable art file, `check` on nine bad `divider_art` values, each divider page holding only its picture, and `verify` catching text on a divider, a small picture and a missing rule. 144 tests pass.
- **The four pictures** were put in my Downloads before the test build, and I OK'd them.

**Second test build** (21 Dec, about 16:50 EST, summaries at 160): a new throwaway image `pocket-news-test:news-c2-dividers` from commit `3cba180`, the same one-off container settings, a new empty library folder `/tmp/pn-test-c2b/library`.

- **`build --no-library --out`:** exit 0, three passes. One page failed on each: a Hill story on pass 1 (HTTP 403), a Kotaku page on pass 2 (HTTP 403), another Hill story on pass 3 (HTTP 403). After the last pass Politics was 3/2/3, so it was trimmed to 2/2/2: `articles_trimmed: 2`, `summary_entries_dropped: 3` (the two trimmed and the one lost), `summary_linked: 25`. So the links held after a trimmed Politics and a failed last pass on a real build. `done: 2026-12-21 Monday, 25 articles, 0 failed feed(s), 30 skipped`.
- **`verify`:** "OK: every check passed": `Summary: 25 entries, 25 linked, 25 with a summary`; `Sections: 4 divider page(s)`; four `pn-divider-*.jpg`, each baseline, 1 component, 480×800. Each divider page holds only its picture; the stylesheet has the `.pn-divider` rule; the glossary ends with the credit line.
- **The file:** `Pocket-News-TEST-2026-12-21-c2-dividers.epub`. **On the X4 (as I reported it):** "The X4 test build looks good." Footnotes, Back and the chapter menu all work.

### Docs

[ADR 0010](../adr/0010-pocket-news.md) (amended: the order of the paper, the post-processing step, what changed from 18 Dec and why, the divider pictures); the [runbook](../runbooks/pocket-news.md) (what the paper looks like, the `verify` table and report, the ABC filter and `(?-i:…)`, the divider pictures and `divider_art`); [`tests/README.md`](../../tests/README.md).

### C2 on production (21 Dec, about 17:00)

PR #23 merged 21 Dec at 17:00 EST (`d227498`). On production, as I reported it.

- **A test build on production** (about 17:05, `--no-library`): 24 articles, 24 linked, 4 dividers, 0 failed feeds.
- Five article pages failed with HTTP 403, and Politics was trimmed to 2/2/2.
- The first real issue with C1 and C2 is 22 Dec 04:30: below.

**The first real issue (22 Dec, 04:30 build on production):**

- `done: 2026-12-22 Tuesday, 28 articles, 0 failed feed(s), 33 skipped`.
- Homelab status from 04:20:01: all OK.
- The filtered log had no failed article pages, HTTP errors, `balance`, `VERIFY` or `build failed` lines. The Hill stays.
- **On the X4 (as I reported it at 09:21, while still reading):** everything looks good so far.

## B12: retries for the downloads

Branch `fix-download-retries`, 22 Dec. Server change: the `portainer`, `backup` and `docker` roles.

### The problem

On 21 Dec, a one-off Docker Hub timeout stopped a from-zero `site.yml` at `portainer : Run the Portainer container`, and its `no_log` hid the reason ([B3](#from-zero-01-fresh-install-then-siteyml-straight-away)). None of the roles' own downloads was retried: Portainer's image, the backup's `alpine` image, and Docker's GPG key.

### The fix

- **`portainer`:** a new task, "Pull the Portainer image", just before "Run the Portainer container". It has no `no_log`, because it never gets the setup token, so a failed pull shows its error. The run task keeps its `no_log`.
- **`backup` and `docker`:** the same retries on the `alpine` pull and on the GPG key.
- **`retries: 3`, `delay: 10`** (my choice): in ansible-core 2.21.6 that's 4 attempts (`task_executor.py`: one run plus the retries), though its failure output says `"attempts": 3`. `retries: 5` would ride out longer outages but take about 4 minutes of the 10-minute RTO.
- **Only a missing image is pulled:** `docker_image` with `source: pull` and no `force_source`.
- **Limits:** a wrong tag also gets 4 attempts. A pull that hangs without an error isn't cut off (the module sets no timeout on it).

### Tests (22 Dec)

1. **GPG key, on WSL:** the role's own task against a local server. Two 503 answers, then a 200: passed on attempt 3, 22 s. Always 503: failed after 4 attempts, 32 s, with "HTTP Error 503: Service Unavailable" shown.
2. **Docker Hub blocked, on the test VM** (checkpoint `14-before-b12` first; `registry-1.docker.io` pointed at 192.0.2.1 in `/etc/hosts`), with `site.yml` started at the pull task:
   - Both images present: both pull tasks `ok`, `ok=28 changed=0`, 14 s.
   - Portainer 2.45.6 requested: 4 attempts, 2 m 35 s, then `dial tcp 192.0.2.1:443: i/o timeout` in plain text. The play stopped before "Run the Portainer container"; Portainer stayed on 2.45.4 and wasn't restarted.
3. **Recovery, on the test VM:** `alpine` deleted and the block removed during the run: the first attempt failed, the first retry pulled it, `ok=12 changed=1`, 51 s. With the block gone and `alpine` deleted again: pulled on the first try, 9 s. Then `ok=28 changed=0`.
4. **From zero** (`01-fresh-install` restored, `site.yml` straight away): `ok=79 changed=47 failed=0`, 8 m 32 s; no download needed a retry. The second run right after: `ok=71 changed=0 failed=0`, 45 s. Less than 90 s after that, all six containers were up, with `news`, `pihole` and `wireguard` healthy; 0 failed units, Docker 29.10.2.

### Docs

The [portainer](../../roles/portainer/README.md), [backup](../../roles/backup/README.md), [docker](../../roles/docker/README.md) and [portainer_stacks](../../roles/portainer_stacks/README.md) role READMEs; [restore.md](../runbooks/restore.md) Part 2 step 1: all six containers, and what to do if one is missing.

### B12 on production (22 Dec, about 10:00)

PR #24 merged 22 Dec (`f4d628a`). Run by me; results as I reported them.

- **Dry run** (`site.yml --check --diff`): `ok=72 changed=2 failed=0`: package updates, and the known false positive on Docker's GPG key.
- **The real run:** `ok=72 changed=1 failed=0`. The change was the package updates only (kernel 7.0.0-56 and its tools). Both pull tasks were `ok`, Docker stayed on 29.10.2, and no container restarted.
- **After:** I rebooted by hand for the kernel. Up at 10:03:03 on `7.0.0-56-generic`, all six containers up (`news`, `pihole` and `wireguard` healthy), 0 failed units, no `reboot-required`.

### Open item from B12

- **B13: a stack that fails to deploy is silent** (fixed 22 Dec, [below](#b13-fail-when-a-stack-doesnt-deploy)). Read in Portainer 2.45.4's source, not tested: creating a stack answers 200 before any image is pulled. If a pull then fails, the stack gets the error status, but `site.yml` is already green, and running it again skips the stack because its name exists. The Git poll redeploys only after a new commit. Idea: wait for the stacks, then fail with Portainer's own error message. Its redeploy steps in `restore.md` are untested too.

## B13: fail when a stack doesn't deploy

Branch `fix-stack-deploy-check`, 22 Dec. Server change: the `portainer_stacks` role and `site.yml`.

### The problem

Portainer answers 200 when it has cloned the repo, before it pulls an image. If the pull then fails, the stack gets the error status, but `site.yml` has already moved on, and a second run skips the stack because its name exists.

### What Portainer does (2.45.4 source, 22 Dec)

- **`Status`** in `GET /stacks`: 1 active, 2 stopped by hand, 3 deploying, 4 failed. The reason is the last `DeploymentStatus` message. The answer also holds the stack's env, so every call keeps `no_log`.
- **A redeploy of a failed stack runs `compose down` first**, then deploys. Volumes are kept. The UI's "Pull and redeploy" does the same.
- **A failed stack can still be running.** When a Git-poll update fails on its pull, the old containers stay up. The poll tries that one again every 5 minutes.
- **One deploy at a time,** each with a 15-minute limit, **but not strictly in the order they were created** (seen in run 2, below). `dns` was first there; nothing guarantees it.
- **"Polling: 5m" on a stack's page is only the Git source's interval setting.** The page showed it on a stack whose first deploy had failed. What a poll really updates is the source's `lastSync` time.
- **The redeploy call keeps the stored env only if `Env` is left out:** `if payload.Env != nil { stack.Env = payload.Env }`, so an empty list would wipe it.
- **Git polling starts after the first stack that deploys on creation.** If every first deploy fails, a redeploy doesn't start it; Portainer's next restart does, at the latest the 02:30 backup's (confirmed in run 3). Documented in `restore.md`, not fixed in the role (my choice).

### The fix

- **A rerun redeploys a failed stack only if none of its containers runs** (my choice, over always redeploying and over never doing it). Otherwise the run fails and says that the service is still up on its old version. It never deletes a stack or a volume.
- **The wait is in `post_tasks`,** after every role and handler: a failure in the middle of the play would skip `backup` and `homelab_status` and lose pending handlers, such as `base`'s SSH restart. Up to 16 minutes, with a line for each stack.
- **The final check prints Portainer's reason,** with every env value, password and token masked. A reason about the env file isn't printed at all: Compose can quote part of a value in it.
- **409 (already deploying)** counts as deploying, so the run waits.
- **A failed redeploy request** (Portainer can't clone, for example) is recorded, and the final check reports it with its HTTP status. A failed *create* request still stops the play in the middle, as before.
- **A stack stopped by hand** gets a warning and doesn't fail the run.

### Tests on WSL (22 Dec)

- [`tests/portainer_stacks_report.yml`](../../tests/portainer_stacks_report.yml): the role's real report tasks against 14 made-up cases, now in CI.
- The whole role against a fake Portainer API, 11 scenarios (not in the repo): healthy, `--check`, from zero, recovery, 409, failing again, a 500 and no answer to the redeploy request, still running, `--check` with a failed stack, and the timeout. No made-up secret appeared in any output.

### Tests on the test VM (22 Dec)

Checkpoint `15-before-b13` first. A throwaway playbook removed the four stacks, their images and the build cache, kept every volume, and pointed Docker Hub at 192.0.2.1 in `/etc/hosts`.

**Run 1, `main`'s role: a different failure, and a loud one.** `portainer_stacks : Create each missing stack` failed with HTTP 500 for all four stacks (`ok=58 changed=1 failed=1`, 88 s; again `ok=58 changed=0 failed=1`, 34 s). The play stopped there, before `backup` and `homelab_status`. No stack was created and no image pull was tried. Portainer's stored Git error: `lookup github.com on 127.0.0.11:53: server misbehaving`. Its `resolv.conf` had `ExtServers: [host(127.0.0.1) host(::1)]`: it was using the host's own Pi-hole, which the setup had just removed.

**Run 1b, `main`'s role, after `docker restart portainer`: the silent failure.** The restart changed Portainer's DNS to `ExtServers: [host(192.168.77.10)]`, and it could clone again.

- First `site.yml`: green, `ok=71 changed=1 failed=0`, 43 s. About 4 minutes after it started, all four stacks had status 4 and only `portainer` was running.
- Second `site.yml`: green, `ok=70 changed=0 failed=0`, 40 s. Still four failed stacks and nothing running.
- `docker logs portainer` had the reason: `dial tcp 192.0.2.1:443: i/o timeout` for Pi-hole's, NPM's and WireGuard's images and for the `news` build's Debian base image.

**Run 2, the fix, Docker Hub still blocked** (Portainer's `ExtServers` checked first: 192.168.77.10).

- `--check --diff`: `ok=90 changed=2 failed=0`, 42 s: "Would redeploy failed stacks: dns, proxy, vpn, news", and the known false positive on Docker's GPG key.
- The real run: `ok=103 changed=1 failed=1`, 4 m 14 s. It redeployed all four stacks, finished every role (45 s), then waited and checked for 3 m 28 s. It printed `dns: FAILED` 22 s into the wait, and at the end each stack's reason (`dial tcp 192.0.2.1:443: i/o timeout`). `backup` and `homelab_status` finished before the wait. No handler was pending, so this run doesn't prove the handler part on the VM.
- `news` was already done when `vpn`'s wait ended: Portainer deploys one stack at a time, but not strictly in our order.
- Neither log contained a password, the setup token, the WireGuard key or a login token (yes/no check).

**`restore.md`'s redeploy steps, by hand in the UI** (done by me, about 10:45, Docker Hub unblocked, `proxy` only). The `proxy` page showed a red "Deployment error" box with the full reason, ending in `dial tcp 192.0.2.1:443: i/o timeout`, commit `f4d628a`, "Polling: 5m" and no containers. "Pull and redeploy" → "Update" worked: `npm Up 11 seconds`, `portainer Up 16 minutes`, nothing else. After "Update" and a page reload, the "Deployment error" box was gone and `npm` was listed as running, created 2026-12-22 10:46:14. Corrected in `restore.md`: the tunnel command, where the reason is, the button's names, and a warning about "Stop this stack" and "Delete this stack" in the same row.

**Run 3, the recovery** (Docker Hub unblocked, `ExtServers` 192.168.77.10; `dns`, `vpn` and `news` failed, `proxy` already redeployed by hand).

- **`site.yml`:** `ok=100 changed=1 failed=0`, 2 m 31 s: "Redeploying failed stacks: dns, vpn, news". Portainer marked `dns` deployed at 10:51:02, `vpn` at 10:51:05 and `news` at 10:52:50 (its image was built from nothing, 1 m 45 s).
- **`proxy` was left alone:** same `npm` container ID and start time.
- **Every volume was kept,** with its creation time, and the stored env of all four stacks was unchanged (salted fingerprints, yes/no only).
- **The second run:** `ok=88 changed=0 failed=0`, 43 s.
- **Git polling wasn't running:** 11 minutes without a change, and the Git source's `lastSync` stayed at 10:50:59, the time of the last redeploy. The interval is 5 minutes.

- **After `docker restart portainer`** (11:05), `lastSync` moved to 11:10:00, the first poll. `ExtServers` stayed 192.168.77.10.
- **All four stacks are polled:** Portainer was disconnected from the `proxy` network for 2.5 minutes, and the 11:15 poll logged "source poll: stack redeploy failed" once for each of the four stacks. No container was touched. After the reconnect: back on `proxy`, `ExtServers` 192.168.77.10, NPM got HTTP 200 from `https://portainer:9443`, and the 11:20 poll was healthy.
- **A third run:** `ok=88 changed=0 failed=0`, 41 s.
- **Noticed:** each time the `wireguard` container is recreated, an unnamed volume stays behind. Its image declares a volume at `/sys/fs/cgroup`; the old one (from 5 Dec) is now unused. Not caused by B13, and not cleaned up.

**Run 4, failed but still running.** Docker Hub blocked again, then a redeploy of the active `dns` stack with "Re-pull image" on: the pull failed, the stack got status 4, and `pihole` and `unbound` kept running. `vpn` was stopped through Portainer, and a comment was added to the VM's `10-hardening.conf`.

- **`--check --diff`** (39 s) and **the real run** (42 s, `ok=90 changed=2 failed=1`) both failed with "dns: the last deploy failed, but the service is still up on its old version (running: pihole, unbound). Not redeployed, because Portainer would stop it first." and Portainer's reason. Both printed "WARNING: vpn is stopped in Portainer (by hand). Left alone."
- **Nothing was touched:** same container IDs and start times for `pihole`, `unbound`, `npm` and `news`; `vpn` still stopped.
- **The pending handler ran although the play failed:** `ssh` started 2026-12-21 10:07:03 before and 2026-12-22 11:25:45 after, and the SSH file had its original checksum back, without the comment.
- **DNS, about one query a second from WSL for each of two names:** 2 of 286 queries got no answer, both for `example.com`, 48 s apart. Pi-hole never logged them, answered the other name within a second before and after each, and logged every query for `pihole.home.arpa`. With the VM idle, the same probe lost 1 of 240, so it may be loss between WSL and the VM, but the cause is unproven. The probe's first count was wrong (it took dig's timeout message for an answer); the numbers here come from Pi-hole's own query log and the corrected probe.
- **Recovery:** Docker Hub unblocked, `vpn` started, `dns` redeployed through the API call the UI button uses. **DNS was down for about 5 s** (Pi-hole's log: nothing between 11:26:22 and 11:26:27), with the images already on the server. Then `site.yml`: `ok=88 changed=0 failed=0`, 42 s. All four stacks active, same named volumes, same stored env, `ExtServers` 192.168.77.10.

**Run 5, the timeout and the cost of a normal run.**

- **Timeout:** build cache emptied, `news` redeploying, `portainer_stacks_wait_seconds=5`: failed after 52 s with "news: still deploying when the wait ended. It has not failed: look at the stack in Portainer, then run site.yml again."
- **Rerun with the normal wait, while `news` was still building:** waited for it and passed, `ok=92 changed=0 failed=0`, 57 s.
- **A healthy server:** `main` took 40 s and 41 s (`ok=71 changed=0`), the branch 42 s and 42 s (`ok=88 changed=0`).
- **Afterwards:** four stacks active, six containers up, 0 failed units, no Docker Hub block, no SSH comment.

**From zero** (`01-fresh-install` restored, `site.yml` from commit `19bb525` straight away, Docker Hub reachable).

- **First run:** `ok=109 changed=47 failed=0`, 6 m 17 s. The package upgrade took 3 m 7 s of it. No comparison with B12's 8 m 32 s: that run had no stack wait, and the upgrade and download times vary.

  | Time since the start | |
  |---|---|
  | 4 m 5 s | Portainer marked `dns` as deployed |
  | 4 m 9 s | Pi-hole answered its first query from the LAN |
  | 4 m 20 s | The roles and their handlers had finished (`backup` and `homelab_status` included); the final wait started |
  | 4 m 21 s | The play printed `dns: deployed.` |
  | 6 m 17 s | The play ended. The final wait took 1 m 56 s, of which 1 m 43 s was for `news` |

- **Order in this run:** `dns` 11:46:15, `proxy` 11:46:38, `vpn` 11:46:40, `news` 11:48:23.
- **DNS during the rest of the play:** 1 of 274 queries got no answer (`pihole.home.arpa`, 11:46:55). Cause unproven, as in run 4.
- **Second run right after:** `ok=88 changed=0 failed=0`, 42 s. No container was replaced, and the stored env stayed the same.
- **Afterwards:** four stacks active, six containers up (`news`, `pihole` and `wireguard` healthy), 0 failed units, Docker 29.10.2, `ExtServers` 192.168.77.10.
- **Git polling starts by itself on a healthy rebuild:** with no Portainer restart and nothing changed, `lastSync` moved from 11:46:14 to 11:51:15 and 11:56:15. The restart step in `restore.md` is only for a rebuild where every stack failed at first.
- The secret check was clean for both logs.

### B13 on production (22 Dec, about 12:15)

PR #25 merged 22 Dec (`fefe7bb`). Run by me; results as I reported them.

- **After the merge,** `news` restarted (started 12:13:36).
- **Dry run:** `ok=89 changed=1 failed=0`: the known false positive on Docker's GPG key.
- **The real run:** `ok=89 changed=0 failed=0`, 1 m 10 s. All four stacks were healthy, so there was nothing to wait for or redeploy.
- **Checks before and after were identical:** no container restarted, Docker 29.10.2, 0 failed units, no reboot needed, `ExtServers` 192.168.77.1 in `portainer`, `npm` and `news`.

### Open items from B13

- **Low priority: Portainer can end up using the host's own Pi-hole for DNS.** While Pi-hole is down it then can't resolve `github.com`, so it can't clone the repo to bring `dns` back. Seen on the test VM only, 22 Dec. Production doesn't have it: `ExtServers: [host(192.168.77.1)]`, the gateway, read 22 Dec 10:29 after the 10:03 reboot. Cause unverified: Docker's note in the file says it used its default name servers, so the host's `/etc/resolv.conf` probably had none when Portainer started.
  - **Not reproduced by one reboot of the test VM** (22 Dec 12:08, freshly built from zero): `ExtServers` was 192.168.77.10 in `portainer`, `npm` and `news` before and after, and the host's `/etc/resolv.conf` listed 192.168.77.10. Afterwards: four stacks active, six containers up, 0 failed units. The cause stays unverified, and the item stays open.
  - **Seen again on the test VM, 23 Dec, with a likely cause.** The VM woke up at 10:44:46, just after `eth0` had lost its DHCP lease. At that moment the missed nightly backup started, and it restarted `pihole`, `npm` and `portainer` between 10:44:53.5 and 10:44:54.2. The host's `resolv.conf` was last written at 10:44:54.6, after that. `portainer` and `npm` then had `host(127.0.0.1)`; `news`, which the backup didn't restart, still had 192.168.77.10. `docker restart portainer` fixed it. The timing fits, but it isn't proven. Production's address and DNS come from netplan, not from a DHCP lease, so this path shouldn't happen there. The item stays open.
  - **To check a server (read-only):** `docker cp <name>:/etc/resolv.conf - | tar -xO | grep ExtServers`.

## B2: Pi-hole's lists written down, Wazuh dropped

Branch `docs-b2-pihole-lists`, 22 Dec. Docs only: no server or VM change.

- **New page, [`pihole-lists.md`](../runbooks/pihole-lists.md):** the blocklists and allowed domains, read by me from production on 22 Dec at 12:19, the trade-off, the read-only command I used, and how to put them back by hand (untested).
- **The change it records:** Hagezi Pro++ off and Pro back on, because of Paramount+, around 13–14 Dec. The exact date is unverified.
- **Checked on 22 Dec, from WSL:** all seven list addresses download (HTTP 200), and each of the seven allowed entries is on at least one of the six enabled lists.
- **Found in Pi-hole's docs:** an allowed domain overrides every blocklist, Hagezi Tif (malware and phishing) included. It's in the [security baseline](../security-baseline.md#decisions-and-accepted-risks) as an accepted risk.
- **Not chosen:** applying the lists with Ansible through Pi-hole's API. It would keep Git and the server in step, but it's a server change that needs the admin password; a separate item, if ever.
- **Wazuh is dropped, not paused** (decided 20 Dec): the lab's hardware can't carry its overhead. The security baseline said "paused until after v2.x". The mentions of v1's Wazuh in the network docs and the Week 10 log stay, as history.

## The paper on 23 Dec, and a new open item (B14)

Reported by me from production's logs and from the X4.

- **The 04:30 build failed.** Pass 1 finished with 2 articles missing. In pass 2 Calibre crashed: `ebook-convert failed (-6): munmap_chunk(): invalid pointer` (SIGABRT). What triggered it is unknown.
- **The 05:00 retry worked:** `done: 2026-12-23 Wednesday, 24 articles, 1 failed feed(s), 33 skipped`. Pass 1 missed 2 articles, pass 2 missed 1, and pass 3 missed 2 and published without them.
- **The failed feed:** ABC News Business, an SSL handshake timeout, logged three times in the retry.
- **HTTP 403 pages** from The Hill and Kotaku in both builds. Politics was trimmed from 3/2/3 to 2 per group.
- **Homelab status,** 04:20:36: all OK.
- **On the X4:** the paper reads good. There are a few repeat articles, but I'm OK with that, so no action. Not checked: which articles, and whether they repeat within the issue or from an earlier day.

### Open item: B14, a Calibre crash throws away a finished pass

In `stacks/news/app/build.py`, a crash of `ebook-convert` in pass 2 or 3 raises `RuntimeError` and discards the last good pass. Only a timeout keeps it. On 23 Dec pass 1 had already produced an EPUB, and only the 05:00 retry saved the paper. Idea: publish the last good pass after a crash too, and retry pass 1 once if it crashes. Not fixed in B5. **Fixed in [B14](#b14-keep-a-finished-paper-when-calibre-crashes), 26 Dec.**

## B5: Pi-hole's `dhcp.multiDNS` in Git

Production had `dhcp.multiDNS` on only because of the v1 import, so a rebuild without a restore would have lost it. `stacks/dns/compose.yaml` now sets `FTLCONF_dhcp_multiDNS: "true"`.

### What it does

Read in the source of FTL v6.9, the version in the `2026.11.0` image.

- With DHCP on, FTL writes `dhcp-option=option:dns-server,0.0.0.0,0.0.0.0,0.0.0.0` to `dnsmasq.conf`. Each `0.0.0.0` stands for Pi-hole's own address, so clients get the same DNS server three times instead of once.
- **It's for networks with one DNS server,** like this one: some devices add a server of their own when they get only one. It doesn't stop a device with a hardcoded DNS server or DNS over HTTPS.
- **In the web UI** the checkbox is greyed out, with a padlock. `pihole-FTL --config` refuses to change it too.
- **A revert turns it off, not back to how it was.** FTL notes in `pihole.toml` which settings came from the environment, and resets them to their default when the variable is gone.

I ran the real FTL v6.9 binary in WSL, in a sandbox without network access: the generated line is the same whether the setting comes from `pihole.toml` or from the environment, and removing the variable reset it to `false`. A full DHCP lease in that sandbox didn't work, so that says nothing about what a client receives.

### Production before the change (23 Dec, about 10:40, read-only, run by me)

- `dhcp.multiDNS`: `true`, from the volume only.
- **Also only in the volume:** `dhcp.netmask` (255.255.255.0), `dhcp.hosts` (5 reservations), `webserver.api.pwhash` and `files.macvendor` (set by the image).
- `dns.interface` and `webserver.domain` are at their defaults, so the cleanup after the v1 import is done.

### Tests on the test VM (23 Dec)

From `16-b13-tested`, with DHCP off the whole time: `dhcp.active` false, no DHCP lines in `dnsmasq.conf` and nothing listening on UDP 67.

| Time | Step | `dhcp.multiDNS` |
|---|---|---|
| 10:47:09 | Set by hand, to copy production | `true`, volume only |
| 10:51:10 | `dns` stack switched to the branch | `true`, from the compose file |
| 10:55:03 | Stack switched back to `main`, like a revert | `false` |
| 10:56:10 | `pihole-FTL --config dhcp.multiDNS true` | `true`, volume only |

- **DNS was down for about 4 s** for each redeploy, with the images already on the server.
- **Portainer 2.45.4:** changing the reference under "Edit stack settings" and saving stored it, but didn't redeploy. "Pull and redeploy" did.
- **From zero** (`01-fresh-install`, stacks from the branch at `1bca9a6`): `ok=109 changed=47 failed=0`, 10 m 14 s. The setting was on and came from the compose file, all six containers were up, 0 failed units, and DNS answered.
- **Second run:** `ok=88 changed=0 failed=0`, 45 s. No container was replaced.
- **Lost queries again, as in B13:** in the first probe, 24 of 2,130 queries got no answer (the redeploy included), and the single losses came about every 14 s, starting before the redeploy. In the second probe, the only losses were during the redeploy (4 of 874). Cause unproven.

**Unproven until production:** the generated line there, a real client renewing its lease, and the 5 reservations after the redeploy. All three were checked there the same day (below).

**Rollback:** revert the commit. That leaves `dhcp.multiDNS` off, which is harmless. `docker exec pihole pihole-FTL --config dhcp.multiDNS true` puts it back, with a short DNS restart, so it can wait for a quiet time.

### B5 on production (23 Dec, 11:15)

PR #27 merged 23 Dec (`674d0be`). Results as I reported them.

- **Portainer recreated `pihole` at 11:15:41:** healthy, same image.
- **Before and after, only two things differ:** the creation time, and `dhcp.multiDNS`, which now comes from the compose file instead of only the volume.
- **Unchanged:** the `dns-server` line (three times `0.0.0.0`) and the 5 reservations. DNS answers, and Portainer's DNS is 192.168.77.1.
- **A real client:** `ipconfig /renew` on the Windows desktop worked. The lease expiry moved from 10:29:47 to 11:17:22 on 24 Dec ("Lease Obtained" stays the same on a renewal). It listed 192.168.77.10 three times before and after.

### Next, as planned on 23 Dec

Item 1 is [B15](#b15-pi-hole-2026120), moved to the same day by my decision.

1. **Pi-hole `2026.12.0`,** released 20 Dec. Its release notes list 21 security advisories, one of them a crash of DNS, DHCP and the web interface by anyone who can reach the web port, without logging in.
2. **B14** (above).
3. **B7.**

## B4: Microsoft's 2023 UEFI certificate on the ThinkPad

Production only, no repo change. Done by me on 23 Dec, 11:41 to 11:53; results as I reported them.

- **Before:** six containers up, 0 failed units, and backup `2026-12-23_1141` pulled to WSL and tested with `gzip -t`.
- **The update:** `sudo fwupdmgr update 5bc922b7bd1adb5b6f99592611404036bd9f42d0` (UEFI CA 2011 to 2023) installed without errors.
- **What changed in the firmware's list of allowed certificates (db):** only two were added, `Microsoft UEFI CA 2023` and `Microsoft Option ROM UEFI CA 2023`, both part of the same update. `Microsoft Corporation UEFI CA 2011` is still there.
- **After a restart by hand** (up 11:51:19): Secure Boot on, both UEFI CA certificates there, 0 failed units, six containers up (`news`, `pihole` and `wireguard` healthy). DNS answers, doubleclick.net is blocked, the desktop renewed its lease from 192.168.77.10, and the BGW320's DHCP is off.
- **No `shim-signed` hold** was set before or after.
- **Left out on purpose:** KEK CA 2023 and the dbx update. One firmware change at a time, and the new certificate doesn't need them.
- **Still open, optional:** the old boot entries 0000 (Windows), 0001 (debian) and 0002 (kali).

## B15: Pi-hole 2026.12.0

Branch `fix-pihole-2026.12.0`, 23 Dec. Server change: the `dns` stack, through Portainer's Git poll after the merge. It brings FTL 6.9 → 6.9.1, Core 6.6 → 6.7 and Web 6.6.1 → 6.6.2.

**Why now:** the release fixes 21 security advisories. One of them lets anyone who can reach the web port stop DNS, DHCP and the web interface without logging in.

**My decision:** production gets it on 23 Dec, after B5 and B4. That's a conscious exception to one server change per day. Downtime is fine. Merge cutoff 22:00, and no merge if the rollback test or the from-zero run hasn't passed by 21:00.

### What changed, read in the source of both releases

- **Settings:** no `FTLCONF_` setting was added or removed.
- **Databases:** FTL's version (22) and gravity's (21) are the same. FTL adds one row to its own: a fingerprint of the login credentials. Web sessions saved by an older version aren't restored, so everyone logs in again.
- **DHCP:** the code for the lease file and for the generated DHCP lines is unchanged.
- **DNS to Unbound:** FTL now uses connected UDP sockets.
- **Weekly gravity job:** it runs as `pihole` instead of starting as root, and a new `gravity.lock` stops two runs at once.
- **`homelab_status`:** the status numbers it counts are the same. Its blocked percentage may rise slightly, because blocked duplicate queries are now counted.
- **A new volume** gets the default blocklist straight into the database, no longer through `adlists.list`.

The image is now pinned by tag and digest, as Unbound's is (the Pi-hole half of B8's digest item).

### What Portainer does when a pull fails

Read in Portainer 2.45.4's source, not tested here:

- **The Git poll pulls first.** If a pull fails, it stops there and the old container keeps running.
- **It tries again at the next poll,** about 5 minutes later: the new commit is saved only after a successful deploy.
- **"Pull and redeploy" is the wrong button then.** Portainer takes a stack in the error state down before it redeploys it, so DNS would stop first. Use it only when the cause is fixed and the image is already on the server. [restore.md](../runbooks/restore.md) says the same.

### Tests on the test VM (23 Dec)

The VM started on `16-b13-tested`; at 12:00 its Git poll moved it to that day's `main`. DHCP was off the whole time, and nothing listened on UDP 67. The `dns` stack followed a throwaway branch, `test-b15`, and every change arrived through the Git poll, as on production.

| Time | Step | DNS down |
|---|---|---|
| 12:11 | 2026.11.0 → 2026.12.0 | about 4 s |
| 12:21 | Back to 2026.11.0, on the same volume | about 4 s |
| 12:31 | 2026.12.0 again | about 4 s |

- **Pull before stop, all three times,** in Docker's event log. Only `pihole` was recreated, never `unbound`.
- **The upgrade:** no new warnings in Pi-hole's log, all files in the volume still 1000:1000, settings unchanged, and the status job read the database.
- **The rollback works:** 2026.11.0 started without database errors. The query history, the domain count and all 167 settings were still there, and its own weekly gravity job ran.
- **The new weekly gravity job, run by hand** exactly as in the crontab: it ran as `pihole`, without errors, and every DNS query was answered and blocked as it should be meanwhile.
- **Domain count, 80,609 → 91,975:** the Steven Black list had grown since the VM's last update on 5 Dec. Both counts match the list's own files.
- **Web interface** (checked by me): login works on both versions, and on 2026.12.0 the DHCP page shows the server off and locked.
- **Lost queries again, as in B13 and B5:** outside the three redeploys, 19 of 4,487 queries got no answer. Cause still unproven.
- **From zero** (`01-fresh-install`, stacks from the branch at `7babfa1`): `ok=109 changed=47 failed=0`, 10 m 40 s. Pi-hole was 2026.12.0 with the pinned digest, six containers were up, with 0 failed units.
  - **The default blocklist is there:** Steven Black, enabled, 91,975 domains, and doubleclick.net is blocked.
  - **DHCP is off:** `dhcp.active` false, no DHCP lines in `dnsmasq.conf`, nothing listening on UDP 67.
  - **One `✗` in the first start's log is harmless:** "Migrating the list's cache directory" looks for an old cache folder, and a new volume has none. 2026.11.0 has the same code.
- **Second run:** `ok=88 changed=0 failed=0`, 46 s. No container was replaced.

**Not covered by the VM:** real DHCP leases, a database the size of production's, and a gravity run with production's six lists.

### Rollback

1. **A PR that changes only the image line back,** to `pihole/pihole:2026.11.0@sha256:66c798d79a95c2691f280329c3611dba1746117c61c9f331907ca35a06a52778`. Reverting the whole PR would remove the docs too.
2. **If the volume is damaged:** restore `dns_pihole_data` from the backup made right before the merge ([restore.md](../runbooks/restore.md)).

### B15 on production (23 Dec, 12:53)

PR #28 merged as `6f76bd5`. As I reported it, 12:54 and 12:56.

- **Before the merge:** backup `2026-12-23_1247`, pulled to WSL and tested with `gzip -t`. The new image was already on the server.
- **Portainer's Git poll recreated `pihole` at 12:53:30:** 2026.12.0 with the pinned digest, healthy; Core 6.7, Web 6.6.2, FTL 6.9.1.
- **Before and after:** only the creation time, the image, the versions and the query counts differ. DHCP is on, and its range, router and `dns-server` lines are unchanged, as are the 5 reservations (same hash), the 6 lists and the 7 allow/deny entries. Portainer still uses 192.168.77.1 for DNS.
- **DNS** answers, and doubleclick.net is blocked.
- **A real client:** `ipconfig /renew` on the Windows desktop finished without an error (192.168.77.228).
- **Web interface:** login works, and the footer shows the new versions.
- Six containers up; `news`, `pihole` and `wireguard` healthy.

### Open item from B15

- **Sunday 27 Dec, after 05:00:** check that production's first weekly gravity run as `pihole` worked. It starts between 03:00 and 05:00, at a minute picked when the container is created. Read-only:
  ```bash
  ssh homelab-prod 'docker exec pihole sh -c "stat -c \"%U %y\" /var/log/pihole/pihole_updateGravity.log; tail -n 25 /var/log/pihole/pihole_updateGravity.log"; docker exec pihole pihole-FTL sqlite3 -readonly /etc/pihole/gravity.db "SELECT * FROM info; SELECT id, enabled, status, number FROM adlist;"'
  ```
  Good: the log belongs to `pihole`, is from that morning, and ends with "Done". For the enabled lists, status 1 (updated) or 2 (unchanged) is fine; 3 or 4 means the download failed.
- **Until then, keep the 2026.11.0 image on the server.** Don't prune images.

## The paper on 26 Dec

Reported by me from production's logs, 10:02. A short holiday paper; that's fine with me.

- **The build:** `done: 2026-12-26 Saturday, 15 articles, 1 failed feed(s), 15 skipped`. No Calibre crash. Homelab status, 04:20:04: all OK.
- **All three passes were used.** HTTP 403 pages: The Hill refused one on each pass, Kotaku one on passes 1 and 2.
- **Politics** was printed with 1 left, 0 center and 1 right, with the note under it.
- **Why so few,** worked out from the code: Politics was picked at 1 per group in every pass, so the left or the right group had only one fresh story. Christian Science Monitor's feed had nothing newer than 23 Dec when it was read later that day, which left The Hill as the only Center source.
- **The failed feed:** Help Net Security, an HTTP 301 loop. The three log lines are one attempt, remembered for all three passes.
- **No change (my decision):** a third Center source and a second try for a failed feed were proposed as B16, and dropped. Short papers on quiet days are fine.
- **Not reported:** how it looked on the X4, and the papers of 24 and 25 Dec.

## B14: keep a finished paper when Calibre crashes

Branch `fix-calibre-crash-keeps-paper`, 26 Dec. Only `stacks/news/app/build.py` changes on the server. It fixes [what happened on 23 Dec](#open-item-b14-a-calibre-crash-throws-away-a-finished-pass).

### What changed

- **`CalibreError`,** a new exception that only `run_calibre` raises: `ebook-convert` was killed by a signal, ended with an error, or left no EPUB. Only this one is caught, so a bug in our own code still stops the build.
- **A crash in pass 2 or 3** publishes the last good pass without its missing articles, and Politics is balanced again. This is the path a timeout already took. There is no second try here, so the missing articles aren't replaced.
- **A crash in pass 1** gets one more try with the same articles, if at least `MIN_PASS` (2 min) is left before the passes must end. It doesn't use up pass 2 or 3. If it fails too, the build fails and the 05:00 retry runs, as before.
- **The crashed pass's folder is deleted at once,** in every pass, because the container's `/tmp` is only 512 MB. The last good pass's folder isn't touched.
- **A full disk:** if it fills up while `ebook-convert` runs, that probably ends as an ordinary error and counts as Calibre failing. Calibre's own words are in the log.
- **Unchanged:** the time limits, `scheduler.py`, `paper.yaml`, and a timeout in the first try of pass 1, which still fails the build.

What made Calibre crash on 23 Dec is still unknown.

### How a crash shows up (option A, approved)

| Option | What it adds | Why (not) |
|---|---|---|
| **A** | A log line and `last_result` in `state.json` | **Chosen.** The paper still arrives, and there's nothing to do that morning |
| B | A line on the next morning's My Day | A new `state.json` field and layout, for day-old news |
| C | A note on the same morning's Today's Reading | One more thing in the book to test on the X4 |

Every line about a crash has `pass N:` in it, Calibre's error output included, so the [runbook's](../runbooks/pocket-news.md#reading-the-build-log) `pass [0-9]` finds it:

```
WARNING: pass 2: Calibre crashed (SIGABRT)
pass 2: ebook-convert: munmap_chunk(): invalid pointer
pass 2: publishing pass 1 without its missing article(s)
```

### Tests in the repo

`tests/test_build_crash.py` (new, 14 tests) runs the real `cmd_build` with a fake `ebook-convert` that really dies with SIGABRT. All 158 tests pass in a scratch venv with PyPI's lxml and Pillow.

- **Red check:** with `main`'s `build.py`, 11 of the 14 fail: nine builds, and the two tests of `CalibreError` itself, which doesn't exist there. The other three pass because `main` already did the right thing: a normal morning, a timeout in pass 2, and another error in pass 2.
- **Sabotage check:** five deliberate mistakes in the new code were all caught: the crashed folder kept, every pass folder deleted, the time limit ignored, every error caught, and Calibre's error output not logged.

### On the test VM (26 Dec, about 10:15 EST)

A throwaway image `pocket-news-test:news-b14` from the branch's commit `b730ace`, and one container per run with the stack's settings (read-only root, 512 MB tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, the status folder read-only). Each had its own library, content server and copy of `state.json` in `/tmp/pn-test-b14`. A wrapper killed the real `ebook-convert` with SIGABRT after 6 s.

| | Run 1: crash in pass 1 | Run 2: crash in pass 2 |
|---|---|---|
| Exit code | 0 | 0 |
| `ebook-convert` calls | 4: the crash, the second try, passes 2 and 3 | 2: pass 1 and the crash. No pass 3 |
| `done:` | 20 articles, 0 failed feeds | 19 articles, 1 failed feed (Help Net Security) |
| `last_result` | `ok: 20 articles, 1 warning(s); Calibre crashed in pass 1 (SIGABRT), second try worked` | `ok: 19 articles, 1 warning(s); Calibre crashed in pass 2 (SIGABRT), published pass 1` |
| `verify` | OK for the X4, 1 warning | OK for the X4, 1 warning |

- **Run 2 published pass 1:** 23 articles planned, 19 downloaded, and the same 19 in the published book. One of the four missing was lost on purpose, so that there would be a pass 2.
- **Run 2's folders:** `pass2` was gone 0.3 s before the finishing steps first changed the book. Until then, pass 1's EPUB had the same checksum as before the crash.
- **Nothing was left behind** in either run: no process of the killed `ebook-convert`, and none of its files in `/tmp`. Calibre's own helper process was gone too.
- **The Hill refused nine pages in run 1** (HTTP 403), three on each pass, and five in run 2. Kotaku refused one page in each run. The crashed first try of run 1 isn't counted; it was refused some of the same pages.
- **Politics had no Center story** in either run (3/0/3, printed with the note; that's the one warning). So the trimming after a crash is shown only by the tests in the repo.
- **The real `news` container wasn't touched:** same `StartedAt`, restart count, image, `state.json` and library before and after each run. Shortly before run 1 Portainer had recreated `pihole` and `news`, most likely its Git poll catching up with `main` after the VM started.

A run from zero and a `changed=0` run don't apply: no role changed.

### Docs

[ADR 0010](../adr/0010-pocket-news.md) (amended: what happens when Calibre crashes), the [runbook](../runbooks/pocket-news.md) (the new log lines, `last_result`, what fails a build) and [`tests/README.md`](../../tests/README.md).

### Rollback

Revert the PR. `state.json` keeps its format.

### Open items

- **The first real build with it** is the morning after the merge. A real crash is rare, so the tests are the proof.
- **Still open from B15:** the gravity check on Sunday 27 Dec, after 05:00 ([command](#open-item-from-b15)).
