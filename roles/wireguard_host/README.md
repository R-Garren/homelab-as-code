# Role: wireguard_host

Writes the WireGuard server's config for the VPN stack in [`stacks/vpn/`](../../stacks/vpn/compose.yaml): the server's private key from Ansible Vault, one `[Peer]` per phone from `vars.yml`, and the NAT rule that lets phones reach the LAN. It also makes sure the host's kernel has the `wireguard` module the container needs. The stack itself is deployed by Portainer from Git, not by this role ([ADR 0003](../../docs/adr/0003-ansible-owns-host-portainer-owns-apps.md)). Why the keys, image and network are set up this way is in [ADR 0009](../../docs/adr/0009-wireguard-remote-access.md); adding and revoking a phone is in the [WireGuard runbook](../../docs/runbooks/wireguard.md).

## Requirements

- Ubuntu Server 26.04 LTS on the managed host (the kernel ships the `wireguard` module).
- ansible-core 2.21 or later on the control node, with the `community.general` and `community.docker` collections (see `requirements.yml`).
- Privilege escalation: apply the role with `become: true`.
- Docker installed by the `docker` role, and the Docker SDK for Python it installs (the peer sync uses `community.docker`).
- Apply it before `portainer_stacks`, so `wg0.conf` exists before the `vpn` stack mounts its folder. A stack started without the file would run with no `wg0` and fail its healthcheck.

## What it does

All tasks are in `tasks/main.yml`, in this order. The Compare task is in `tasks/compare_peers.yml`, imported statically at its place, so [`tests/wireguard_compare.yml`](../../tests/wireguard_compare.yml) runs the same task against 11 cases in CI:

| Task | What it does |
| --- | --- |
| Check the WireGuard settings | `assert`: both keys are 44 characters, and every peer has a unique `public_key`, a unique `address` and a `/32`. Stops the run before a typo reaches the server. The failure message names the condition, never a key. |
| Load the wireguard kernel module now and at boot | `community.general.modprobe` with `persistent: present`: loads `wireguard` and writes `/etc/modules-load.d/wireguard.conf`. The container creates `wg0` with the host's kernel. |
| Create the WireGuard config folder | `wireguard_host_config_dir`, root-owned, mode `0700`. |
| Template wg0.conf | `wg0.conf` from `templates/wg0.conf.j2`, root-owned, mode `0600`. `diff: false`, so `--check --diff` never prints the private key. Registers whether it changed. |
| Look up the WireGuard container | `docker_container_info` on `wireguard_host_container_name`. |
| Read the live peers from the running tunnel | `wg show wg0 allowed-ips` inside the container: public keys and addresses only. `changed_when: false` and `check_mode: false` (read-only, so it runs in `--check` too). Skipped when the container doesn't exist or isn't running. |
| Compare the live peers with the inventory | `set_fact`: a sync is needed when the container is running **and** either `wg0.conf` changed or the live list differs from the inventory. Both sides are sorted `public_key address` pairs, so order never counts as drift; a live peer with no allowed IPs (`(none)`) is a mismatch, not an error. |
| Apply wg0.conf to the running tunnel | `wg syncconf wg0 <(wg-quick strip wg0)` inside the container, only when a sync is needed. Peers that were added, removed or changed take effect at once, and phones already connected stay connected. Reports `changed` only when it runs. Not run in `--check`. |
| Report that --check would apply wg0.conf to the running tunnel | In `--check` only: a `debug` line reported as `changed` where the real run would sync. |

**Why there's no handler.** Until 19 Dec 2026 a handler (`Reload WireGuard peers`) ran the sync. Ansible drops a host's pending handlers when a later task fails, so a revoke followed by a failure in `portainer_stacks` left the removed peer live, and the next run found `wg0.conf` already correct and reloaded nothing. Now the sync runs inside this role, before any later role, and the live comparison also repairs drift from any earlier lost reload: a normal `site.yml` run brings the tunnel back in line and reports `changed`. A second run with nothing to do reports `changed=0`.

**From zero:** when the `vpn` stack doesn't exist yet (it's created later in the same run by `portainer_stacks`), the read and the sync are skipped; the container reads `wg0.conf` when it starts.

### The config file

`wg0.conf` has:

- `[Interface]`: `Address` (`wireguard_host_address`), `ListenPort`, and `PrivateKey` from Vault. A comment at the top shows the server's **public** key, the one typed into each phone.
- Three `PostUp` lines that create an nftables table `wg_nat` with one rule, masquerading traffic from `wireguard_host_subnet` that leaves on any interface but `wg0`. Phones reach the LAN as the container's address (`172.21.0.2`), so nothing on the host or the LAN needs a route back to the tunnel. `PostDown` deletes the table.
- One `[Peer]` per entry in `wireguard_host_peers`, with the entry's `name` as a comment and its `address` as `AllowedIPs`.

There's no `SaveConfig`: the file is Ansible's, and the stack mounts the folder read-only. Only `wg0.conf` may be in the folder, because the image brings up every `.conf` file it finds there.

## Variables

All are in `defaults/main.yml` and can be overridden from `group_vars` or `host_vars`.

| Variable | Default | What it sets |
| --- | --- | --- |
| `wireguard_host_config_dir` | `/opt/homelab/wireguard` | Folder for `wg0.conf`. `stacks/vpn/compose.yaml` mounts it at `/etc/wireguard` by this absolute path. |
| `wireguard_host_container_name` | `wireguard` | Container the peer read and sync run in. Must match `container_name` in `stacks/vpn/compose.yaml`. |
| `wireguard_host_subnet` | `10.13.13.0/24` | Tunnel network, masqueraded by the NAT rule. Reserved in [`docs/network/ip-plan.md`](../../docs/network/ip-plan.md). |
| `wireguard_host_address` | `10.13.13.1/24` | The server's address in the tunnel. |
| `wireguard_host_listen_port` | `51820` | UDP port inside the container. Must match the port published in the compose file and forwarded by the router. |
| `wireguard_host_private_key` | `""` | Set per inventory to `"{{ vault_wg_server_private_key }}"`. The only WireGuard secret. |
| `wireguard_host_public_key` | `""` | The server's public key, set per inventory in plain `vars.yml`. Written into the file as a comment and pasted into each phone. |
| `wireguard_host_peers` | `[]` | One entry per phone: `name`, `public_key` (the phone's public key) and `address` (a fixed `/32` in `wireguard_host_subnet`, written out so removing one phone never renumbers the others). |

## Example

```yaml
# inventories/prod/group_vars/all/vars.yml
wireguard_host_private_key: "{{ vault_wg_server_private_key }}"
wireguard_host_public_key: "<server public key>"
wireguard_host_peers:
  - name: phone
    public_key: "<phone public key>"
    address: 10.13.13.2/32
```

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

## Notes

- **Making the server key:** `wg genkey` on the control node, straight into the inventory's `vault.yml` without printing it. The commands are in [Getting started](../../docs/getting-started.md#remote-access-wireguard). Test and prod each have their own key.
- **The sync only covers peers and keys.** A change to `Address` or the `PostUp`/`PostDown` lines needs the `vpn` stack restarted from Portainer, because those are applied by `wg-quick` when the tunnel comes up. A new listen port also needs the compose file and the router's forward changed.
- **Unlike Unbound's `pi-hole.conf`,** which is mounted as a single file, this folder mount lets the running container see each new `wg0.conf` Ansible writes. That's what makes the sync possible.
- **The published port bypasses UFW,** like every Docker-published port ([security baseline](../../docs/security-baseline.md#docker-bypasses-ufw)). The router's single forward decides what the internet reaches, and WireGuard's keys decide who gets in.
- **Nothing to back up.** The file is rebuilt from Vault and `vars.yml` on every run, and the container keeps no state.

## License

MIT
