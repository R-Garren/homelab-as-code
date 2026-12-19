# Week 13: finish Pocket News, then the server cleanup

**Date:** 19 Dec 2026 · **Status:** in progress. A4 done: the WireGuard revoke fix (PR #13) is tested on the test VM and on production since 19 Dec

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
