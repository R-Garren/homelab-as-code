# ADR 0009: WireGuard remote access with phone-made keys and a plain config-runner image

**Status:** Accepted · **Date:** 5 Dec 2026 · **Amended:** 19 Dec 2026 (the peer reload is a task in the role with a live-peer check, not a handler)

## Context

Since the cutover on 28 Nov 2026 the ThinkPad (`homelab-prod`, 192.168.77.10) is the home's DNS and DHCP server. Away from home, my phone gets no ad blocking and can't reach `pihole.home.arpa`, `npm.home.arpa` or `portainer.home.arpa`. Week 11 adds a VPN so the phone can, from any network:

- reach the home LAN through an encrypted tunnel, and
- use Pi-hole for DNS, so ads stay blocked away from home.

The internet should see exactly one open port, and no private key should ever be in Git, not even encrypted, if it doesn't have to be. v1 ran WireGuard too (`linuxserver/wireguard`, a DuckDNS updater, UDP 51820 forwarded). Nobody used it, and its port forward was deleted on 16 Nov 2026 ([migration runbook](../network/migration-runbook.md)). v1's keys sat on a disk that has since been wiped and in old backups, so none of them are reused.

WireGuard itself is the obvious protocol: it's in the Linux kernel, has one UDP port, and a small config. The decisions are about where the keys come from, which container runs it, and how the phone finds the house.

## Decisions

### 1. Image: `procustodibus/wireguard`, pinned by tag and digest

| Option | How it works | Downside |
| --- | --- | --- |
| **A. `procustodibus/wireguard`** | Alpine with `wireguard-tools`, `nftables` and OpenRC. Runs `wg-quick` on every `.conf` mounted at `/etc/wireguard`. No web page, no environment variables that build config, no key generation | Small maintainer. Runs an init system as the main process. Reports "started" even when `wg-quick up` fails, and ships no healthcheck |
| B. `linuxserver/wireguard` | With `PEERS` set it generates the server config, keys and phone configs itself; without it, it runs files you supply | Its main feature (generating keys) works against Vault. As a plain config runner it carries setup scripts and a DNS forwarder I wouldn't use |
| C. `wg-easy` v15 | Web admin page; peers and keys in its own SQLite database | Keys live in the database, not in Vault. Adds a login page to protect and a volume to back up |
| D. `wg-portal` v2 | Web admin page with users and an API | Same as C, and a lot of software for two phones |
| E. `wireguard-ui` | Web admin page | The image hasn't been updated in about two years |
| F. Tailscale (or Headscale, NetBird) | Mesh VPN built on WireGuard; a coordination server hands out keys; no port forward | Keys are managed by a service outside the house. I don't learn to write a WireGuard config. Kept as the fallback if a future ISP puts me behind carrier-grade NAT |
| G. WireGuard on the host (`wg-quick@wg0`, no container) | systemd runs the tunnel directly | Breaks [ADR 0003](0003-ansible-owns-host-portainer-owns-apps.md)'s split (Portainer owns the apps) and is the only service not in a stack |

**Option A.** It does one job: Ansible writes the file, the container runs it. The image line pins both the version tag and the digest, as for Unbound ([ADR 0004](0004-unbound-image.md)):

```yaml
image: procustodibus/wireguard:v1.0.20260223-i261128@sha256:b81259aa3a6e308c11f9285b6b4dadded0c7ab5082e489861f5b08625c37e3c7
```

The digest is required, not optional: the image is rebuilt every few weeks from `alpine:latest` with an `apk upgrade`, so the same version tag points at a different image after each build. The `-iYYMMDD` part is the build date. Bumping it is its own change, on its own day, like every other pin.

Three rules come from reading the image's start script:

- **A healthcheck is required.** The OpenRC service ends with success even when `wg-quick up` fails (a typo in `wg0.conf`), so Docker and Portainer would show the container as "Up" with no tunnel. `wg show wg0` fails when the interface doesn't exist, so it's the healthcheck.
- **Only the server's config goes in the mounted folder.** The image brings up every `.conf` it finds. A phone config there would become a second interface.
- **No `SaveConfig = true`.** The folder is mounted read-only, and the file is Ansible's, not WireGuard's.

### 2. Keys: each phone makes its own key pair

| Option | Where each private key lives | Getting the phone set up | Downside |
| --- | --- | --- | --- |
| **a. The phone makes its own** | Server key: Vault. Phone key: only on the phone | The WireGuard app generates the key pair; I copy the phone's **public** key into `vars.yml` and type the server's public key and the endpoint into the app | A few fields typed on the phone, once per phone |
| b. Ansible makes them, Vault stores them | Server and phone keys in Vault, so in the public repo, encrypted | A config file or QR code per phone, generated on the control node and moved to the phone | The phone's key also exists in Vault, on the control node and wherever the QR code or file passed through (Downloads, OneDrive, a screenshot, a chat). Anyone with the vault password could pretend to be my phone. More code: key generation, a phone config template, `qrencode`, clean-up |

**Option a.** A private key works like a password, so the fewer copies the better: the phone's key is created on the phone and never leaves it. Vault holds **one** WireGuard secret, the server's private key (`vault_wg_server_private_key`), one per inventory. Everything else is public by design and goes in plain `vars.yml`:

| Variable | Holds | Secret? |
| --- | --- | --- |
| `vault_wg_server_private_key` (Vault) | The server's private key | **Yes** |
| `wireguard_host_public_key` | The server's public key, typed into each phone | No |
| `wireguard_host_peers` | One entry per phone: `name`, `public_key`, `address` (a fixed `/32`) | No |

Each peer's address is written out, not worked out from its place in the list, so removing one phone never renumbers the others. A preshared key (an extra symmetric secret per peer) was considered and left out for now: it would be a second secret that has to reach the phone, which is exactly what option a avoids.

The test VM and prod each have their own server key. While testing, the phone has a separate "homelab-test" tunnel with its own key pair, deleted after the move to prod.

### 3. Endpoint: the raw public IPv4 address, not dynamic DNS

| Option | How the phone finds the house | Downside |
| --- | --- | --- |
| **Raw public IP** | `Endpoint = <public IPv4>:51820` in the phone app | AT&T can change the address (gateway reboot, firmware update, outage). The tunnel then stops connecting until I update each phone |
| DuckDNS name | An updater on the server reports the current IP every few minutes; the phone dials `<name>.duckdns.org` | Another container or timer to run, a DuckDNS token to keep in Vault, and a free outside service the tunnel depends on. The name is public and points straight at the house |

**Raw public IP.** One phone and a rarely changing address don't justify another service and another secret. A hijacked DuckDNS name couldn't intercept traffic (the phone checks the server's key), but it is one more account and one more moving part. How to notice and fix an address change is in the [WireGuard runbook](../runbooks/wireguard.md#the-tunnel-wont-connect-has-the-public-ip-changed).

The address is not in the repo. With option a it lives only in the phone app; the server's config doesn't need it, because phones always dial in.

### 4. Tunnel subnet and split tunnel

- **Subnet `10.13.13.0/24`,** reserved in the [IP plan](../network/ip-plan.md) since Week 0. It overlaps nothing in use: the LAN (192.168.77.0/24), Docker (172.17, 172.18 and 172.20) and WSL (172.30.64.0/20). Server `10.13.13.1`, phones from `.2` up.
- **Split tunnel.** The phone sends only `192.168.77.0/24` and `10.13.13.0/24` through the tunnel (`AllowedIPs`), with `DNS = 192.168.77.10`. Because the DNS server is inside `AllowedIPs`, every lookup goes home, so ads are blocked away from home, while ordinary browsing goes straight out. Less load on the ThinkPad, and the phone's internet doesn't depend on my server.
- **No `PersistentKeepalive`.** The phone always starts the conversation, and the server never needs to reach a sleeping phone, so keepalives would only cost battery.

### 5. Build: Ansible writes the config, Portainer runs the stack

Following [ADR 0003](0003-ansible-owns-host-portainer-owns-apps.md):

- **Role `wireguard_host`** templates `/opt/homelab/wireguard/wg0.conf` from Vault and `vars.yml` (folder `0700`, file `0600`, root), like `dns_host` does for Unbound.
- **Stack `vpn`** (`stacks/vpn/compose.yaml`), added to `portainer_stacks_list`: the pinned image, `cap_add: NET_ADMIN`, `sysctls: net.ipv4.ip_forward=1`, `51820/udp` published, the folder bind-mounted read-only at `/etc/wireguard`, the healthcheck above, `restart: unless-stopped`.
- **NAT inside the container.** `PostUp`/`PostDown` in `wg0.conf` add and remove an nftables masquerade rule, so traffic from phones leaves the container with the container's address. The host and the LAN have no route back to `10.13.13.0/24` without it.
- **One port forward** on the BGW320: UDP 51820 → the server. It points at the test VM (.50) while testing and at the ThinkPad (.10) for prod. The gateway's saved "*WireGuard" service definition from v1 is reused.

## Consequences

- **The internet sees one UDP port, and it looks closed.** WireGuard doesn't answer packets that aren't signed by a known key, so a port scan gets no reply.
- **One WireGuard secret in Git, encrypted.** Phone private keys never leave the phones, and `git log -p` contains no private key in any form.
- **Nothing new to back up.** The config is rebuilt from Vault and `vars.yml`; the container keeps no state. `backup_volumes` doesn't change ([ADR 0008](0008-backups.md)). The image's declared `/sys/fs/cgroup` volume shows up in `docker volume ls` as an unnamed volume, and holds nothing worth keeping.
- **A lost or replaced phone means a new key pair,** not a restore: delete its entry from `wireguard_host_peers`, rerun the playbook, and set the new phone up like the first. Revoking is the same edit.
- **A peer change needs the running tunnel to re-read the file.** Ansible owns the file, Portainer owns the container, the same gap as Unbound's `pi-hole.conf`. The role reloads it; the exact command is settled on the test VM. *Amended 19 Dec 2026:* the reload was a handler until then, and Ansible drops pending handlers when a later task fails, so a revoked peer could stay live. It now runs as a task inside `wireguard_host`, when `wg0.conf` changed or the live peers (public keys and addresses) differ from the inventory.
- **Pi-hole sees every VPN phone as the container's address,** because of the masquerade rule. VPN phones can't be told apart in the Query Log. Acceptable for one or two phones.
- **If the public IP changes, the tunnel stops until I update the phone.** Noticing it is manual, and the runbook says how.
- **Moving house or ISP changes no code.** It means a new port forward, a check that the new connection has a real public IPv4 address, and a new endpoint on each phone. If the new ISP uses carrier-grade NAT, port forwarding can't work, and option F (Tailscale) is the fallback; that would be a new ADR.
- **If the server is down, the phone loses DNS while the tunnel is on,** because every lookup goes home. Turn the tunnel off to get the phone's normal DNS back.
- **Docker-published ports bypass UFW.** 51820/udp is reachable on the LAN whatever UFW says; the gateway's single port forward decides what the internet can reach, and WireGuard's keys decide who gets in.

## Confirmed on the test VM (5 Dec 2026)

- **Pi-hole sees VPN clients as `172.21.0.2`,** the container's fixed address on the `vpn_default` network (172.21.0.0/24). Pi-hole's listening mode is `LOCAL` on both servers, which accepts it because that network is directly connected to the host, and UFW already allows 53 from anywhere.
- **`docker stop` is clean:** `wg-quick down` removes `wg0` and the `wg_nat` table, both of which only ever existed inside the container. Portainer's **Pull and redeploy** brings them back.
- **The reload command is `wg syncconf wg0 <(wg-quick strip wg0)`.** It works because the stack mounts the **folder**, so the container sees each new `wg0.conf` Ansible writes. Unbound's `pi-hole.conf` is mounted as a single file, so it keeps showing the old copy after Ansible replaces the file, and still needs a container restart.
