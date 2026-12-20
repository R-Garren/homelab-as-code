# WireGuard runbook

How to look after the remote-access tunnel from [ADR 0009](../adr/0009-wireguard-remote-access.md): adding and revoking a phone, and finding out why a tunnel won't connect. The server side is the `wireguard_host` role (writes `wg0.conf`) and the `vpn` stack (runs it).

The phone reaches the house at the home's public IPv4 address, UDP port 51820. That address isn't in this repo; it lives only in the WireGuard app on each phone.

## The tunnel won't connect: has the public IP changed?

WireGuard has no "connection" to drop, so the app can show the tunnel as **Active** while nothing gets through. The sign of a real problem is the handshake.

**1. Check the handshake on the phone.** In the WireGuard app, tap the tunnel and look under **Peer**:

| What the app shows | Meaning |
| --- | --- |
| **Latest handshake** a few seconds or minutes ago, **Data received** growing | The tunnel works. The problem is elsewhere (DNS, the site itself) |
| No **Latest handshake** line, or one that stopped updating, and **Data received** stuck | The phone's packets aren't reaching the server, or its replies aren't coming back. Go on to step 2 |

Turn the tunnel off and on once first: a handshake happens when the phone has something to send, so a fresh one should appear within a few seconds.

**2. Find the home's current public IP.** From home (WSL on the desktop):

```bash
curl -4 -s https://api.ipify.org; echo
```

This asks an outside service which IPv4 address your requests come from, which is the gateway's public address. The BGW320 shows the same address at `http://192.168.77.1` → **Broadband** → **Status** (Broadband IPv4 Address).

**3. Compare it with the phone.** In the app: tunnel → **Edit** → **Peer** → **Endpoint**. If the address before `:51820` is different, that's the cause:

1. Change the Endpoint to `<new IP>:51820`.
2. Save, turn the tunnel off and on, and check for a fresh **Latest handshake** (step 1).
3. Do the same on every other phone.

**4. If the address hasn't changed,** check each link from the outside in:

| Check | How | Fix |
| --- | --- | --- |
| The phone's network allows UDP | Try on cellular data with Wi-Fi off. Some hotel, school and work Wi-Fi blocks VPNs | Use cellular, or another network |
| The port forward still exists | BGW320 → **Firewall** → **NAT/Gaming**: one entry, "*WireGuard", UDP 51820 → the server | Recreate it. A gateway factory reset or replacement loses it |
| The container is healthy | `ssh homelab-prod 'docker ps --filter name=wireguard --format "{{.Names}} {{.Status}}"'` shows `(healthy)` | Portainer → stack `vpn` → logs, then redeploy |
| Packets reach the server | `ssh -t homelab-prod 'sudo tcpdump -ni enp5s0 udp port 51820 -c 5'`, then turn the tunnel off and on. Packets listed = they arrive | None arriving: the forward or the phone's network. **148-byte packets every 5 seconds with no reply**: the phone's handshake reaches the server but the keys don't match. Compare both keys on the phone character by character (`l` and `I`, `O` and `0` look alike): Interface public key = its entry in `wireguard_host_peers`, Peer public key = `wireguard_host_public_key` |
| The server knows the phone | `ssh -t homelab-prod 'docker exec wireguard wg show wg0'` lists the phone's public key as a peer | Add it to `wireguard_host_peers` and rerun the playbook |

**Why the address changes.** AT&T gives the gateway its public address with DHCP. It often stays the same for months, but can change after the gateway reboots, after a firmware update, or after an outage. After any of those, check step 2 before you need the tunnel.

## Add a phone

Each phone makes its own key pair; only its **public** key leaves the phone ([ADR 0009](../adr/0009-wireguard-remote-access.md#2-keys-each-phone-makes-its-own-key-pair)).

**Paste keys, don't type them.** A typed key with one wrong character (a lower-case `l` for a capital `I` in Week 11) is accepted by the app but never shakes hands. Both public keys can travel by any channel (a note or an email to yourself), because they aren't secret. Never copy the phone's **private** key anywhere.

1. **Pick the address:** the next free `10.13.13.N/32` in `wireguard_host_peers` in `inventories/prod/group_vars/all/vars.yml` (`.1` is the server).
2. **Make the tunnel on the phone:** WireGuard app → **+** → **Create from scratch**:

   | Field | Value |
   | --- | --- |
   | Name | `homelab` |
   | Keys | **Generate** a new pair |
   | Addresses | `10.13.13.N/32` from step 1 |
   | DNS servers | `192.168.77.10` |
   | Peer → Public key | `wireguard_host_public_key` from the prod `vars.yml` (pasted) |
   | Peer → Endpoint | `<home public IPv4>:51820` (step 2 of the section above) |
   | Peer → Allowed IPs | `192.168.77.0/24, 10.13.13.0/24` |
   | Listen port, MTU, preshared key, persistent keepalive | blank |

3. **Add the phone to the server.** Copy the phone's **Interface → Public key** to the desktop and add an entry:

   ```yaml
   wireguard_host_peers:
     - name: <phone name>
       public_key: "<phone's public key>"
       address: 10.13.13.N/32
   ```

4. **Apply it:** `ansible-lint`, then `ansible-playbook -i inventories/prod playbooks/site.yml`. Expect `Template wg0.conf` and `Apply wg0.conf to the running tunnel` as `changed`. Phones already connected stay connected.
5. **Check:** [the live peers match the inventory](#check-that-the-live-peers-match-the-inventory). On the phone, with Wi-Fi off, turn the tunnel on: **Latest handshake** appears within seconds, and `ssh homelab-prod 'docker exec pihole grep "from 172.21.0.2" /var/log/pihole/pihole.log | tail -3'` shows its lookups.
6. **Commit** `vars.yml` (public keys only).

## Revoke a phone

For a lost, stolen, replaced or unused phone:

1. Delete its entry from `wireguard_host_peers`.
2. `ansible-playbook -i inventories/prod playbooks/site.yml`. Expect `Template wg0.conf` and `Apply wg0.conf to the running tunnel` as `changed`: the role removes the peer from the running tunnel at once, before any later role runs, so a failure further on in the play can't undo it. Other phones aren't affected.
3. [Check that the live peers match the inventory](#check-that-the-live-peers-match-the-inventory) (the revoked key is gone), then commit.

That's all: the phone's private key only ever worked with this server, so nothing else needs rotating. Its address can be given to the next phone. A replacement phone is set up with **Add a phone**, with a new key pair.

**Replace the server key** only if the server's private key may have leaked (the vault password, or a copy of `vault.yml` with it). Generate a new one into the inventory's `vault.yml` the same way as the first (never printed), update `wireguard_host_public_key` and rerun the playbook. The role's `wg syncconf` applies the new key; every phone loses the tunnel until the new public key is pasted into it.

## Check that the live peers match the inventory

After any peer change, and whenever My Day shows WireGuard unknown peers. From the repo on the desktop (read-only, one ssh call):

```bash
diff <(ssh homelab-prod 'docker exec wireguard wg show wg0 allowed-ips' | awk '{print $1, $2}' | sort) \
     <(python3 -c 'import yaml; [print(p["public_key"], p["address"]) for p in yaml.safe_load(open("inventories/prod/group_vars/all/vars.yml"))["wireguard_host_peers"]]' | sort)
```

No output means they match: the same public keys with the same `/32`s. Only public keys and addresses are compared; `wg0.conf` and the private key are never read. A line starting `<` is live but not in the inventory; `>` is in the inventory but not live.

**If they don't match,** run `site.yml`: since 19 Dec 2026 `wireguard_host` compares the live peers with the inventory on every run, and `Apply wg0.conf to the running tunnel` reports `changed` when it brings them back in line, even if `wg0.conf` itself didn't change.

**Fallback, for a server that doesn't have that fix** (the test VM and prod both have it, prod since 19 Dec 2026 about 14:56): `ssh homelab-prod 'docker restart wireguard'`. The container brings the tunnel up again from `wg0.conf`, which drops any stale peer; connected phones lose the tunnel for a few seconds. That's how the test VM's stale peer from 18 Dec disappeared on 19 Dec: the container restarted at 09:37 after a VM shutdown and re-read `wg0.conf`.

## Moving house, or a new ISP or router

Nothing in the repo changes for a new public address. Before relying on the tunnel at the new place:

1. **Check for carrier-grade NAT.** Compare the router's own WAN (internet) address with `curl -4 -s https://api.ipify.org`. If they differ, or the WAN address starts with `100.64`–`100.127`, `10.`, `172.16`–`172.31` or `192.168.`, the ISP shares one public address between customers and **port forwarding can't work**. Ask the ISP for a public IPv4 address, or fall back to a coordination-server VPN like Tailscale (option F in ADR 0009; that needs a new ADR).
2. **Avoid double NAT.** With the ISP's modem-router plus your own router, put the ISP's box in bridge or IP passthrough mode, or forward the port on both.
3. **Recreate the port forward:** UDP 51820 → the server's LAN address.
4. **Update the Endpoint on each phone** to the new public address (step 3 above).
5. **If the LAN subnet changes** (it's `192.168.77.0/24` now), that *is* a repo change: the IP plan, the inventories, and each phone's `AllowedIPs` and `DNS`. Pick a new subnet that doesn't overlap `10.13.13.0/24`.
