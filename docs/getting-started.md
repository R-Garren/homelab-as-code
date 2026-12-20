# Getting started

How to run this repo against your own server: the control node, the secrets, HTTPS, backups and CI. The [README](../README.md) has the overview; this page has the details.

## Install and run

Tested with ansible-core 2.21.6 (ansible 14.6.0, which bundles community.docker 5.4.0) against Ubuntu Server 26.04 LTS. Older ansible-core versions can hang on Ubuntu's sudo-rs ([ADR 0001](adr/0001-keep-sudo-rs.md)).

```bash
ansible-galaxy collection install -r requirements.yml
git config core.hooksPath scripts/hooks
ansible-playbook playbooks/site.yml
```

- The sudo password comes from the encrypted `inventories/test/group_vars/all/vault.yml`, so no `-K` is needed ([ADR 0002](adr/0002-secrets-with-ansible-vault.md)).
- Ansible reads the vault password from `~/.ansible/vault_pass.txt` (set in `ansible.cfg`, mode `600`, never in the repo). Without that file, every run fails.
- `git config core.hooksPath scripts/hooks` turns on a `pre-commit` hook that refuses to commit a `vault.yml` that isn't encrypted. Run it once in every clone.

Hosts and variables live in `inventories/test/` (the default in `ansible.cfg`) and `inventories/prod/`, which is used only when named: `ansible-playbook -i inventories/prod playbooks/site.yml`. The two differ only in variables: the address, the user, DHCP and the secrets. Each role's settings and their defaults are in [`roles/base/`](../roles/base/README.md), [`roles/docker/`](../roles/docker/README.md), [`roles/dns_host/`](../roles/dns_host/README.md), [`roles/wireguard_host/`](../roles/wireguard_host/README.md), [`roles/portainer/`](../roles/portainer/README.md), [`roles/portainer_stacks/`](../roles/portainer_stacks/README.md), [`roles/backup/`](../roles/backup/README.md) and [`roles/homelab_status/`](../roles/homelab_status/README.md). `playbooks/site.yml` is one play that applies all eight roles in that order. The order matters: `dns_host` must run before `portainer` (see its README).

Each inventory's vault file needs five secrets, with different values in test and prod: `vault_ansible_become_password`, `vault_portainer_setup_token` (a long random value, for example from `openssl rand -hex 32`), `vault_portainer_admin_password` (at least 12 characters), `vault_pihole_password` and `vault_wg_server_private_key` (the WireGuard server's private key; see [Remote access](#remote-access-wireguard)).

Run one part of the `base` role with tags: `updates`, `packages`, `system`, `ssh` or `firewall`. For example, `ansible-playbook playbooks/site.yml --tags firewall`. Preview any run with `--check --diff`.

### What Portainer gets from Ansible

The `portainer_stacks` role ([ADR 0006](adr/0006-portainer-admin-setup-token.md)) creates, only where they're missing:

1. **The admin account** (`admin`), with the setup token and password from Vault, seconds after Portainer's first start.
2. **The Git source** for this repo, polling `main` every 5 minutes.
3. **The stacks** in `portainer_stacks_list`: `dns` (`stacks/dns/compose.yaml`, with `PIHOLE_PASSWORD` from Vault and `HOMELAB_IP` from the inventory's `ansible_host`), `proxy` (`stacks/proxy/compose.yaml`) and `vpn` (`stacks/vpn/compose.yaml`). In production the `dns` stack also gets `PIHOLE_DHCP_ACTIVE: "true"` and the DHCP scope (`PIHOLE_DHCP_START`, `PIHOLE_DHCP_END`, `PIHOLE_DHCP_ROUTER`, `PIHOLE_DHCP_LEASE_TIME`). They're unset on the test VM, so DHCP stays off there.

After that, a push to `main` that changes a compose file is redeployed by Portainer on its next poll. Pi-hole answers `npm.home.arpa`, `pihole.home.arpa` and `portainer.home.arpa` with `HOMELAB_IP`. The role never updates a stack that already exists, so changing a stack's environment variables is still done in Portainer.

### Set up HTTPS (private CA + Nginx Proxy Manager)

1. **Build the CA and the server certificate** on the control node: `ansible-playbook playbooks/pki.yml`. Keys go to `~/.homelab-pki/`, outside the repo; the CA key's passphrase comes from the encrypted `playbooks/vars/pki/vault.yml` ([ADR 0005](adr/0005-private-ca.md)). Import `ca.crt` into each device that should trust the sites.
2. **The proxy stack** is created by `site.yml` (above).
3. **Open NPM's admin UI** through a tunnel (`ssh -N -L 8181:127.0.0.1:81 <host>`, then `http://localhost:8181`) and create the admin account.
4. **Upload the certificate** (Certificates → Custom: `server.key` and `server.crt`) and add the proxy hosts below, each with that certificate, Force SSL and HTTP/2 on:

   | Name | Forward to |
   | --- | --- |
   | `npm.home.arpa` | `http://127.0.0.1:81` |
   | `pihole.home.arpa` | `http://172.20.0.1:8081` (`docker_proxy_gateway`) |
   | `portainer.home.arpa` | `https://portainer:9443`, websockets on |

   Since Week 12, one more host **without** a certificate or Force SSL: `news.home.arpa` → `http://news:8080`, for the Pocket News catalog, which the e-reader reads over plain HTTP ([runbook](runbooks/pocket-news.md#nginx-proxy-manager-proxy-host-once-per-server)).

NPM's proxy hosts live in its own database, not in this repo; that gap is explained in ADR 0005. Since Week 9 they're in the nightly backup, so a rebuild can restore them instead of clicking them in again.

### Remote access (WireGuard)

A phone reaches the LAN and uses Pi-hole from anywhere through a WireGuard tunnel ([ADR 0009](adr/0009-wireguard-remote-access.md)). The `wireguard_host` role writes `/opt/homelab/wireguard/wg0.conf` from Vault and `vars.yml`; the `vpn` stack runs it.

1. **Make the server key** on the control node (`sudo apt install --no-install-recommends wireguard-tools`) and add it to the inventory's vault file as `vault_wg_server_private_key`, without printing it:

   ```bash
   V=inventories/<env>/group_vars/all/vault.yml; K=/dev/shm/wg-server.key
   (umask 077; wg genkey > "$K"); wg pubkey < "$K"
   { ansible-vault view "$V" | sed -e '$a\'; printf 'vault_wg_server_private_key: "%s"\n' "$(cat "$K")"; } | ansible-vault encrypt --output "$V.new"
   ansible-vault view "$V.new" | grep -o '^vault_[a-z_]*'   # five names, no values
   mv -f "$V.new" "$V"; shred -u "$K"
   ```

2. **Set the public values** in the inventory's `vars.yml`: `wireguard_host_private_key: "{{ vault_wg_server_private_key }}"`, `wireguard_host_public_key` (printed by `wg pubkey` above) and `wireguard_host_peers` (one entry per phone).
3. **Forward UDP 51820** on the router to the server. That's the only port open to the internet.
4. **Add each phone** with the [WireGuard runbook](runbooks/wireguard.md#add-a-phone). The phone makes its own key pair; only its public key goes in `vars.yml`.

### Backups and recovery

The `backup` role ([ADR 0008](adr/0008-backups.md)) backs up state, not config: only the four Docker volumes that `site.yml` and Git can't recreate (Pi-hole, NPM's data and certificates, Portainer). The Pocket News library (`news_library`) is left out on purpose: it holds only the last 7 issues, which the feeds rebuild ([ADR 0010](adr/0010-pocket-news.md)).

- **Nightly at 02:30**, from a systemd timer. Pi-hole, NPM and Portainer stop for about 6 seconds so their databases are copied in a consistent state.
- **Archives** go to `/var/backups/homelab/` on the server, root-only, kept for 7 days. They hold password hashes and private keys.
- **`ansible-playbook playbooks/backup-pull.yml`** copies the newest run to `~/homelab-backups/<host>/` on the control node, outside the repo.
- **Restore** one volume, or everything after a rebuild: [restore runbook](runbooks/restore.md). Targets and drill results: [disaster recovery](runbooks/disaster-recovery.md) (RTO 10 minutes, RPO 24 hours).

### CI

[`.github/workflows/lint.yml`](../.github/workflows/lint.yml) runs `ansible-lint` with the `production` profile on every push to `main` and every pull request, with the same Ansible and ansible-lint versions as the control node. The real vault password never reaches GitHub: on the runner, each `vault.yml` is replaced by a stub encrypted with a dummy password, so the playbooks can still be syntax-checked.

A second job, `news code and stacks`, checks what Portainer deploys from Git, since a push to `main` reaches the server within 5 minutes. In the news image's own Debian base (read from the Dockerfile's `FROM` line), with Debian's `python3-yaml`, `python3-pyflakes` and `tzdata`, it runs `py_compile` and `pyflakes` on the Pocket News scripts (`pocket_news.recipe` included) and `homelab-status.py`, then `build.py check` on `paper.yaml`, then the unit tests in [`tests/`](../tests/README.md). It also compiles `homelab-status.py` with Python 3.14, the server's version, and runs `docker compose config -q` on every stack (`dns` with dummy `PIHOLE_PASSWORD` and `HOMELAB_IP`). It needs no secret and nothing from PyPI. The `ansible-lint` job also runs [`tests/wireguard_compare.yml`](../tests/wireguard_compare.yml) on the runner, which tests `wireguard_host`'s live-peer comparison. Both jobs are required checks on `main` (a GitHub ruleset), so a pull request can't be merged while either is red.
