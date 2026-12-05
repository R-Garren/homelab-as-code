# WireGuard runbook

How to look after the remote-access tunnel from [ADR 0009](../adr/0009-wireguard-remote-access.md). Adding and revoking a phone are added here once the `wireguard_host` role and the `vpn` stack are built.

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
| Packets reach the server | `ssh -t homelab-prod 'sudo tcpdump -ni enp5s0 udp port 51820 -c 5'`, then turn the tunnel off and on. Packets listed = they arrive | None arriving: the forward or the phone's network. Arriving but no handshake: the keys don't match (phone's public key in `wireguard_host_peers`, server's public key in the app) |
| The server knows the phone | `ssh -t homelab-prod 'docker exec wireguard wg show wg0'` lists the phone's public key as a peer | Add it to `wireguard_host_peers` and rerun the playbook |

**Why the address changes.** AT&T gives the gateway its public address with DHCP. It often stays the same for months, but can change after the gateway reboots, after a firmware update, or after an outage. After any of those, check step 2 before you need the tunnel.

## Moving house, or a new ISP or router

Nothing in the repo changes for a new public address. Before relying on the tunnel at the new place:

1. **Check for carrier-grade NAT.** Compare the router's own WAN (internet) address with `curl -4 -s https://api.ipify.org`. If they differ, or the WAN address starts with `100.64`–`100.127`, `10.`, `172.16`–`172.31` or `192.168.`, the ISP shares one public address between customers and **port forwarding can't work**. Ask the ISP for a public IPv4 address, or fall back to a coordination-server VPN like Tailscale (option F in ADR 0009; that needs a new ADR).
2. **Avoid double NAT.** With the ISP's modem-router plus your own router, put the ISP's box in bridge or IP passthrough mode, or forward the port on both.
3. **Recreate the port forward:** UDP 51820 → the server's LAN address.
4. **Update the Endpoint on each phone** to the new public address (step 3 above).
5. **If the LAN subnet changes** (it's `192.168.77.0/24` now), that *is* a repo change: the IP plan, the inventories, and each phone's `AllowedIPs` and `DNS`. Pick a new subnet that doesn't overlap `10.13.13.0/24`.
