# Week 11: WireGuard remote access (v2.1.0)

**Date:** 30 Nov and 5 Dec 2026 · **Status:** done

## Goal

Let my phone reach the home LAN and use Pi-hole from any network, through an encrypted tunnel, with exactly one port open to the internet and no private key in Git. Build it on the test VM, then in production. Release v2.1.0.

**Result:** since 5 Dec 2026 the phone connects to the ThinkPad over WireGuard from cellular data. Its lookups go to Pi-hole and ads stay blocked, the gateway page and the `home.arpa` names are reachable, and ordinary browsing goes straight out (split tunnel). The internet sees one UDP port, and a scan can't tell it from a closed one. Git holds four WireGuard public keys and no private key.

| Measure | Target | Result |
| --- | --- | --- |
| Ports open to the internet | One | One: UDP 51820, the gateway's only forward |
| Private keys in Git | None, not even encrypted where avoidable | Phone keys: none. One encrypted server key per inventory, in Vault |
| From zero on the test VM, `main` | Builds everything, second run changes nothing | 2 m 20.4 s, `ok=66 changed=38 skipped=4`; second run `ok=57 changed=0` |
| Handshake from cellular | Test VM, then production | Both |
| Revoking a phone | One edit, one run | Done twice on the test VM |

## Decided before starting

All in [ADR 0009](../adr/0009-wireguard-remote-access.md):

- **Image: `procustodibus/wireguard`, pinned by tag and digest.** It only runs the `wg0.conf` it's given: no web UI and no key generation, so Ansible and Vault stay in charge of the config. The digest is required because the same tag is rebuilt every few weeks.
- **Each phone makes its own key pair.** Vault holds one WireGuard secret per inventory, the server's private key. Phone public keys go in plain `vars.yml`. No preshared key for now.
- **The phone dials the raw public IP.** No DuckDNS: one phone and an address that rarely changes don't justify another service and another secret. The address lives only in the phone app, never in the repo. The runbook covers noticing a change.
- **Tunnel `10.13.13.0/24`, split tunnel.** Only `192.168.77.0/24` and the tunnel go through it, with Pi-hole as the phone's DNS. No keepalive.
- **Ansible writes the file, Portainer runs the stack** ([ADR 0003](../adr/0003-ansible-owns-host-portainer-owns-apps.md)), with the NAT rule inside the container.

## What I did

### Research (30 Nov)

Compared `procustodibus/wireguard`, `linuxserver/wireguard`, wg-easy, wg-portal, wireguard-ui, Tailscale and plain `wg-quick` on the host (the table is in the ADR). Pulled the procustodibus image on the test VM and checked `docker history` against its source: Alpine with `wireguard-tools`, nftables and OpenRC, about 27 MB. Its start script reports success even when `wg-quick up` fails, and it brings up every `.conf` file in `/etc/wireguard`. Both shaped the design: a healthcheck is required, and only `wg0.conf` may be in the folder.

### Part A: the decisions (5 Dec, c52eb03)

ADR 0009 and the first version of the [WireGuard runbook](../runbooks/wireguard.md): how to tell whether a dead tunnel comes from a changed public IP, and what to check when moving house or changing ISP. Committed on a `week-11` branch with a draft PR (#5).

### Part B: the build on the test VM

1. **The stack's network.** `vpn_default` is pinned to `172.21.0.0/24` in the compose file, with the container at `172.21.0.2`, so every VPN phone has one known address in Pi-hole. Production already had 172.17 (`bridge`), 172.18 (`dns_default`) and 172.20 (`proxy`). Recorded in the [IP plan](../network/ip-plan.md#docker-networks-on-the-server).
2. **The server key, never printed.** Installed `wireguard-tools` in WSL, generated the key into a RAM-only file (`/dev/shm`), and piped the decrypted `vault.yml` plus the new line straight back into `ansible-vault encrypt`. The check derived the public key from the vaulted private key and compared it with the one printed at the start. Then `shred` on the temporary file.
3. **Role `wireguard_host`** ([README](../../roles/wireguard_host/README.md)): an `assert` on the keys and peers, the `wireguard` kernel module loaded now and at boot, `/opt/homelab/wireguard` (`0700`) and `wg0.conf` (`0600`) with `diff: false`. Its handler runs `wg syncconf` inside the running container, and is skipped when the stack doesn't exist yet.
4. **Stack `vpn`** (`stacks/vpn/compose.yaml`): `NET_ADMIN`, IP forwarding inside the container only, `51820/udp`, the folder mounted read-only, and the `wg show wg0` healthcheck. Created on the VM from the branch (`-e portainer_stacks_git_ref=refs/heads/week-11`).

### Part C: the test phone

A separate `homelab-test` tunnel on the phone, with its own key pair and the test VM's Pi-hole (`.50`) as DNS, and the gateway's forward pointed at the VM. From cellular: handshake, Pi-hole logging the phone's lookups from `172.21.0.2` with ads blocked, the gateway page loading, and ipify showing the carrier's address. Then the checks below: a clean stop and Portainer redeploy, the port scan, revoking and re-adding the phone, and the key search in Git history.

### Part D: production (PR #5, merged as ce0c8fe)

Checked Pi-hole's listening mode on both servers first: `LOCAL`, which accepts the VPN's Docker network because it's directly connected. A mode that only accepts queries arriving on `enp5s0` would have dropped every VPN lookup without an error. A second server key in the prod vault, a new `homelab` tunnel and key pair on the phone with `192.168.77.10` as DNS, and the prod `vars.yml`. Merged, then ran `site.yml` against prod from `main`: the `vpn` stack was created, and the second run changed nothing. Moved the gateway's forward to `.10`. After fixing a mistyped key (below), the handshake came up at 12:24 and every check passed again on prod's Pi-hole. The test tunnel was deleted from the phone.

### Part E: wrap-up

Rebuilt the test VM from `01-fresh-install` on `main`, so its stacks follow `main` again, and deleted the `week-11` branch. Removed the test phone from the test inventory (its key went with the deleted tunnel), which also ran the revoke once more. Docs: add and revoke steps in the runbook, the ADR's open questions answered, the IP plan, the security baseline, getting started and this log.

## Checks

- [x] Handshake from cellular, on the test VM and in production
- [x] Pi-hole sees VPN lookups from `172.21.0.2` and blocks ads for them (test VM and production)
- [x] The LAN is reachable through the tunnel (the gateway page at `192.168.77.1`)
- [x] Split tunnel: ipify on the phone shows the carrier's address, not the home's
- [x] One port forward on the gateway: `*WireGuard`, UDP 51820
- [x] The port looks closed: `nmap -sU` shows 51820 and an unused port the same (`open|filtered`); `tcpdump` shows the probes arriving and nothing sent back
- [x] Revoke: removing the peer and running `site.yml` dropped it from the running tunnel (`wg show` peer count 0), and re-adding it brought it back (count 1)
- [x] `docker stop` removes `wg0` and the NAT table; Portainer's Pull and redeploy brings them back, healthy
- [x] No private key in `git log -p --all`: four public keys (test server, test phone, prod server, prod phone)
- [x] From zero on the test VM from `main`, and a second run with `changed=0`
- [x] `ansible-lint` (production profile) passes; CI green on PR #5

## What broke and how I fixed it

1. **ansible-lint rejected the variable names from the ADR draft.** The `production` profile wants every role variable to start with the role's name, so `wireguard_peers` and `wireguard_server_public_key` became `wireguard_host_peers` and `wireguard_host_public_key`, and the ADR and runbook were updated before the merge. The vault variable keeps its own name, mapped in `vars.yml` like the Portainer secrets.
2. **A placeholder reached a commit.** The first prod `vars.yml` commit still had `<prod server public key from 7b>` as the server's public key; a key search over Git history found three keys where four were expected. Fixed before the merge. If it had been deployed, the role's `assert` (44-character keys) would have stopped the run.
3. **The prod handshake never came.** `wg show` listed the phone with `latest handshake` 0. `tcpdump` on the ThinkPad showed 148-byte packets every 5 seconds arriving and nothing going back: WireGuard's handshake initiation, retried, and silently ignored because it wasn't made for this server's key. The server's public key had been typed into the phone with a lower-case `l` where it has a capital `I`. Fixed by correcting it; the runbook now says to paste keys, never type them, and the 148-byte pattern is in its troubleshooting table.
4. **The first from-zero run failed on the apt lock.** The `01-fresh-install` checkpoint is from November, so its update timers were overdue and `unattended-upgrades` started installing right after boot. Ansible's `apt` task waits 60 seconds for the lock by default, then fails. The updates had finished a minute later; the rerun passed. A real recovery onto a fresh install could hit the same thing, so a longer `lock_timeout` is on the list for later. Waiting for apt is best done on the lock itself (`fuser /var/lib/dpkg/lock-frontend`): a `pgrep` for `unattended-upgr` also matches the shutdown helper that runs all the time.
5. **The role's check caught an editing slip.** Removing the test peer from `vars.yml` also removed the line that maps the private key from Vault. The next run stopped at the `assert` (`wireguard_host_private_key | length == 44`) with nothing changed; the line went back.
6. **A background `ssh -t … &` stopped itself.** It needed the keyboard for the sudo password, which a background job can't have. Captures that need `sudo` run in their own terminal.

## Evidence

The prod handshake failing, then the cause (`tcpdump -ni enp5s0 "udp port 51820"` on the ThinkPad):

```text
12:20:45.157128 IP <carrier>.7664 > 192.168.77.10.51820: UDP, length 148
12:20:50.207532 IP <carrier>.7664 > 192.168.77.10.51820: UDP, length 148
12:20:55.241088 IP <carrier>.7664 > 192.168.77.10.51820: UDP, length 148
```

The port scan from the desktop, with `tcpdump` on the VM showing the two probes arriving and nothing sent back:

```text
PORT      STATE         SERVICE
51820/udp open|filtered unknown
51821/udp open|filtered unknown

12:00:48.299847 IP 192.168.77.228.56886 > 192.168.77.50.51820: UDP, length 40
12:00:48.397509 IP 192.168.77.228.56888 > 192.168.77.50.51820: UDP, length 40
2 packets captured
```

The test VM's Pi-hole answering the phone through the tunnel (`/var/log/pihole/pihole.log`):

```text
Dec  5 11:44:48 dnsmasq[52]: query[A] googleads.g.doubleclick.net from 172.21.0.2
Dec  5 11:44:48 dnsmasq[52]: gravity blocked googleads.g.doubleclick.net is 0.0.0.0
Dec  5 11:44:52 dnsmasq[52]: query[A] pagead2.googlesyndication.com from 172.21.0.2
Dec  5 11:44:52 dnsmasq[52]: gravity blocked pagead2.googlesyndication.com is 0.0.0.0
```

## Notes for later weeks

- **v2.1.0 follow-ups:** a WireGuard row in the GitHub profile README, and a short LinkedIn post.
- **Later, each on its own day:**
  - ~~`lock_timeout` on the `base` role's apt task, so a fresh install's first updates don't fail the run. Time a from-zero run on a fresh install afterwards.~~ **Done 21 Dec 2026 (B3):** `lock_timeout: 600` for every apt task, through `module_defaults` in `site.yml` ([Week 13 build log](week-13.md#b3-apt-lock_timeout)).
  - Limit what VPN phones reach: an nftables filter in the container (for example only the server's 53, 80 and 443) instead of the whole LAN.
  - Per-phone names in Pi-hole would need a route to `10.13.13.0/24` instead of NAT.
  - Bump the WireGuard image digest from time to time; the tag is rebuilt every few weeks.
  - Still open from Week 10: the first 04:00 automatic reboot on the ThinkPad, `FTLCONF_dhcp_multiDNS`, `systemd-networkd-wait-online` timeouts, NPM's certificate name, the 2023 UEFI CA, an in-place restore timed on production.
