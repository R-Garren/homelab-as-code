<div align="center">

# homelab-as-code

**My home network's DNS, ad-blocking, HTTPS and VPN, rebuilt from a bare Ubuntu install with one Ansible command.**

[![Lint](https://github.com/R-Garren/homelab-as-code/actions/workflows/lint.yml/badge.svg)](https://github.com/R-Garren/homelab-as-code/actions/workflows/lint.yml)
[![Release](https://img.shields.io/github/v/release/R-Garren/homelab-as-code)](https://github.com/R-Garren/homelab-as-code/releases/latest)
[![License](https://img.shields.io/github/license/R-Garren/homelab-as-code)](LICENSE)
![Ubuntu Server 26.04 LTS](https://img.shields.io/badge/Ubuntu_Server-26.04_LTS-E95420?logo=ubuntu&logoColor=white)
![Ansible](https://img.shields.io/badge/Ansible-core_2.21-EE0000?logo=ansible&logoColor=white)

[Quick start](#quick-start) · [Architecture](#architecture) · [Maintenance](#maintenance) · [Documentation](#documentation) · [Release notes](https://github.com/R-Garren/homelab-as-code/releases/tag/v2.3.0)

</div>

---

**In production since 28 Nov 2026.** A ThinkPad 11e runs this repo as the only DNS and DHCP server for my home network: about 25 devices, blocking around a third of their lookups. Since 5 Dec 2026 a WireGuard tunnel brings my phone home from any network, so the ad-blocking and the admin pages come along. Every change is tested on a Hyper-V VM first, and the whole server can be wiped and rebuilt from code and nightly backups.

## By the numbers

| | |
| --- | --- |
| **~3 min** | Bare Ubuntu to every service running: one `ansible-playbook` run, no clicks (2 m 20 s on the test VM with all five on 5 Dec, 3 m 30 s on the ThinkPad at the cutover) |
| **5 m 13 s** | Disaster-recovery drill: server wiped, then DNS back with the restored blocklists (target 10 min) |
| **74 min** | Production cutover from v1 to v2 with the household's internet up throughout: the gateway handed out addresses while the server was rebuilt |
| **1 port** | Open to the internet: WireGuard on UDP 51820, which a port scan can't tell from a closed one |
| **4 volumes** | Backed up every night at 02:30, kept for 7 days, restore tested |
| **0 warnings** | `ansible-lint` with the strictest (`production`) profile, on every push and pull request. The news code, `paper.yaml` and every stack's compose file are checked too |

## What it runs

| Service | Version | Job |
| --- | --- | --- |
| [Pi-hole](https://pi-hole.net/) | 2026.12.0 | DNS filtering and DHCP for the home LAN |
| [Unbound](https://nlnetlabs.nl/projects/unbound/about/) | 1.26.2 | Recursive resolver behind Pi-hole that validates DNSSEC. No third-party DNS provider |
| [Nginx Proxy Manager](https://nginxproxymanager.com/) | 2.17.1 | HTTPS for every admin page, with certificates from a private CA |
| [Portainer CE](https://www.portainer.io/) | 2.45.4 LTS | Deploys the app stacks from this repo and redeploys them when `main` changes |
| [WireGuard](https://www.wireguard.com/) | `procustodibus/wireguard` v1.0.20260223 | Remote access: my phone reaches the LAN and uses Pi-hole from any network |
| [Calibre](https://calibre-ebook.com/) (Pocket News) | 9.20.0, image built from [`stacks/news/`](stacks/news/) | A daily newspaper: builds one EPUB from RSS feeds at 04:30 and serves it over OPDS to my Xteink X4 e-reader |

Images are pinned by version, and Pi-hole, Unbound, Nginx Proxy Manager and WireGuard also by digest. The news image is built from a Debian base pinned by digest, with Calibre checked against its published SHA-512.

## Highlights

- **One command builds the server.** Eight Ansible roles take a fresh Ubuntu Server to a hardened host with Docker, Portainer and all its app stacks: `base`, `docker`, `dns_host`, `wireguard_host`, `portainer`, `portainer_stacks`, `backup`, `homelab_status`. Running it a second time changes nothing.
- **GitOps for the apps.** Ansible owns the host; Portainer owns the apps and deploys them as Git-repository stacks. A push to `main` reaches the server within 5 minutes ([ADR 0003](docs/adr/0003-ansible-owns-host-portainer-owns-apps.md)).
- **Zero clicks in Portainer.** Ansible creates its admin account, Git source and stacks through Portainer's API, with secrets from Ansible Vault ([ADR 0006](docs/adr/0006-portainer-admin-setup-token.md)).
- **Remote access through one port.** A WireGuard tunnel for my phone, with split tunneling and Pi-hole as its DNS. Each phone makes its own key pair, so its private key never leaves it, and Git holds only public keys ([ADR 0009](docs/adr/0009-wireguard-remote-access.md)).
- **Recoverable, and proven.** Nightly backups of every volume that holds state, a tested restore runbook, and a timed disaster-recovery drill ([disaster recovery](docs/runbooks/disaster-recovery.md)).
- **Tested before production.** Every change runs on a Hyper-V VM, from zero, before it touches the real server ([ADR 0007](docs/adr/0007-test-vm-on-hyper-v.md)).
- **Written down.** A build log for every week, eleven architecture decision records, runbooks for the cutover, restore, disaster recovery, WireGuard and Pocket News, and a security baseline that says how to verify each control.

## Architecture

```mermaid
flowchart LR
    subgraph lan["Home LAN · 192.168.77.0/24"]
        devices["Phones, TVs, laptops"]
        desktop["Desktop<br/>WSL control node"]
    end
    phone["Phone, away from home"]
    subgraph server["ThinkPad 11e · Ubuntu Server 26.04 · 192.168.77.10"]
        host["Host: SSH, UFW, updates,<br/>Docker, nightly backup"]
        pihole["Pi-hole<br/>DNS and DHCP"]
        unbound["Unbound<br/>DNSSEC resolver"]
        npm["Nginx Proxy Manager<br/>HTTPS"]
        portainer["Portainer CE"]
        wireguard["WireGuard<br/>VPN"]
        news["Pocket News<br/>Calibre, OPDS"]
    end
    reader["Xteink X4<br/>e-reader"]
    feeds(["RSS feeds"])
    github[("GitHub<br/>this repo")]
    internet(["Root and TLD<br/>name servers"])

    devices -- "DNS + DHCP" --> pihole
    pihole --> unbound --> internet
    desktop -- "https://*.home.arpa" --> npm
    npm --> pihole
    npm --> portainer
    desktop -- "Ansible over SSH" --> host
    portainer -- "pulls main every 5 min" --> github
    phone -- "WireGuard, UDP 51820" --> wireguard
    wireguard -- "DNS" --> pihole
    reader -- "http://news.home.arpa/opds" --> npm
    npm --> news
    news -- "04:30 daily" --> feeds
```

Ansible configures everything on the host: packages, SSH, the firewall, Docker and Portainer itself. Portainer deploys four stacks from [`stacks/`](stacks/): `dns` (Pi-hole + Unbound), `proxy` (Nginx Proxy Manager), `vpn` (WireGuard) and `news` (Pocket News, built from its own Dockerfile). The admin pages are reached only through Nginx Proxy Manager, at `https://<name>.home.arpa`; the news catalog is the one site on plain HTTP, `http://news.home.arpa`, because the e-reader can't use the private CA.

<table>
<tr>
<td width="50%"><img src="docs/img/v2-portainer-dns-stack.png" alt="Portainer: the dns stack deployed from refs/heads/main, with Pi-hole healthy and Unbound running"></td>
<td width="50%"><img src="docs/img/v2-npm-proxy-hosts.png" alt="Nginx Proxy Manager: three proxy hosts on home.arpa names, all online, with a custom certificate"></td>
</tr>
<tr>
<td align="center"><sub>Portainer deploys the <code>dns</code> stack straight from <code>main</code></sub></td>
<td align="center"><sub>Nginx Proxy Manager serves the admin pages over HTTPS</sub></td>
</tr>
</table>

## Quick start

Needs a control node with ansible-core 2.21.6 (ansible 14.6.0), and a fresh Ubuntu Server 26.04 LTS host reachable over SSH with a key.

```bash
ansible-galaxy collection install -r requirements.yml
git config core.hooksPath scripts/hooks          # refuse to commit an unencrypted vault file
ansible-playbook playbooks/site.yml              # test inventory; prod needs -i inventories/prod
```

The full setup is in **[Getting started](docs/getting-started.md)**: the five Vault secrets, what Portainer gets from Ansible, the private CA and HTTPS, remote access, backups and CI.

## Maintenance

Backups run on their own; restoring is a runbook away. Commands are run from the control node, in this repo.

| Task | When | How |
| --- | --- | --- |
| **Back up** | Automatic, every night at 02:30 | The `backup` role archives the four Docker volumes that hold state (Pi-hole, Nginx Proxy Manager, Portainer) to `/var/backups/homelab/` on the server and keeps 7 days ([role README](roles/backup/README.md)) |
| **Copy the backups off the server** | After any change you want to keep | `ansible-playbook -i inventories/prod playbooks/backup-pull.yml` copies the newest run to `~/homelab-backups/homelab-prod/` |
| **Restore one service** | To undo a bad change | [Restore runbook, Part 1](docs/runbooks/restore.md#part-1-restore-one-volume): stop the container, unpack last night's archive, start it again |
| **Rebuild the whole server** | After losing the disk | Reinstall Ubuntu, run `site.yml`, then [Restore runbook, Part 2](docs/runbooks/restore.md#part-2-restore-everything-after-a-rebuild-from-zero). Targets and drill results: [disaster recovery](docs/runbooks/disaster-recovery.md) |
| **Add or revoke a phone** | A new, lost or replaced phone | Edit `wireguard_host_peers` and run `site.yml`; the change is applied with `wg syncconf`, without restarting the container ([WireGuard runbook](docs/runbooks/wireguard.md#add-a-phone)) |
| **Security updates** | Automatic, daily, with a reboot at 04:00 when one is needed | `unattended-upgrades`, set up by the `base` role |
| **Upgrade Docker by hand** | Only if it can't wait for the next `site.yml` (unattended-upgrades leaves Docker alone) | Afterwards, run `docker restart portainer` on the server, or `site.yml`. The upgrade gives Docker a new socket that Portainer can't see until it restarts; `site.yml`'s `portainer` role does that restart itself ([security baseline](docs/security-baseline.md#known-gaps)) |
| **Check the server** | After any of the above | `ssh homelab-prod "docker ps; systemctl --failed; systemctl list-timers homelab-backup.timer"`: six containers up (`news` included), no failed units, the next backup at 02:30 |

More on how backups work and what they hold: [Getting started](docs/getting-started.md#backups-and-recovery) and [ADR 0008](docs/adr/0008-backups.md).

## Security

- **Hardened host:** SSH with keys only and no root login, a deny-by-default UFW firewall, and automatic security updates with a 04:00 reboot.
- **Secrets never in plain text:** encrypted with Ansible Vault. A `pre-commit` hook refuses unencrypted vault files, and CI lints against dummy stubs, never the real vault password.
- **Admin pages behind HTTPS only:** certificates come from a private CA that can only sign `home.arpa` names. Portainer publishes no ports, and Pi-hole's web page only accepts the proxy.
- **One port open to the internet:** WireGuard on UDP 51820, which answers only phones whose keys it knows. Phone private keys never leave the phones.
- **DNS that checks its answers:** Unbound validates DNSSEC and listens on localhost only.
- **Backups treated as secrets:** root-only on the server, never in the repo, and not copied off-site until they're encrypted.

Every control, how to check it on a running server, and the risks accepted along the way: **[security baseline](docs/security-baseline.md)**.

## Documentation

| | |
| --- | --- |
| [Getting started](docs/getting-started.md) | Install, secrets, HTTPS, remote access, backups and CI in detail |
| [Security baseline](docs/security-baseline.md) | Controls, how to verify them, accepted risks and known gaps |
| [Runbooks](docs/runbooks/) | [Cutover](docs/runbooks/cutover.md) · [Restore](docs/runbooks/restore.md) · [Disaster recovery](docs/runbooks/disaster-recovery.md) · [WireGuard](docs/runbooks/wireguard.md) · [Pi-hole's lists](docs/runbooks/pihole-lists.md) · [Pocket News](docs/runbooks/pocket-news.md) |
| [Architecture decisions](docs/adr/) | Eleven ADRs, from keeping `sudo-rs` to the Pocket News daily paper and its status file |
| [Build logs](docs/build-log/) | What I did each week, what broke and how I fixed it |
| [Network](docs/network/) | [IP plan](docs/network/ip-plan.md) · [Topology](docs/network/current-topology.md) · [Migration runbook](docs/network/migration-runbook.md) |

## Roadmap

- [x] **v2.0.0**: Pi-hole, Unbound, Nginx Proxy Manager and Portainer, built by Ansible, in production on 28 Nov 2026 ([release notes](https://github.com/R-Garren/homelab-as-code/releases/tag/v2.0.0))
- [x] **v2.1.0**: WireGuard remote access, in production on 5 Dec 2026 ([release notes](https://github.com/R-Garren/homelab-as-code/releases/tag/v2.1.0))
- [x] **v2.2.0**: Pocket News, a daily EPUB newspaper from balanced, fact-reporting RSS feeds, served over OPDS to an e-reader, in production on 17 Dec 2026 ([release notes](https://github.com/R-Garren/homelab-as-code/releases/tag/v2.2.0), [build log](docs/build-log/week-12.md), [ADR 0010](docs/adr/0010-pocket-news.md))
- [x] **v2.3.0**: Pocket News' My Day page and formatting, the WireGuard revoke and Portainer socket fixes, a dry run that works on production, CI for the news code and `tests/` ([release notes](https://github.com/R-Garren/homelab-as-code/releases/tag/v2.3.0), [build log](docs/build-log/week-13.md), [ADR 0011](docs/adr/0011-homelab-status-file.md))
- [ ] **Later:** network segmentation with VLANs as a separate project ([segmentation plan](docs/network/segmentation-plan.md))

<details>
<summary>The build, week by week</summary>

- [x] Week 0: Map the home network, re-address the LAN, remove double NAT ([docs](docs/network/))
- [x] Week 1: Foundations: control node, test VM, repo ([build log](docs/build-log/week-01.md))
- [x] Week 2: Ansible fundamentals: inventory, `ansible.cfg` and an idempotent bootstrap playbook ([build log](docs/build-log/week-02.md))
- [x] Week 3: Base host role: SSH hardening, UFW firewall, automatic security updates ([build log](docs/build-log/week-03.md))
- [x] Week 4: Secrets with Ansible Vault + Docker Engine ([build log](docs/build-log/week-04.md), [ADR 0002](docs/adr/0002-secrets-with-ansible-vault.md))
- [x] Week 5: Portainer, deployed by Ansible ([build log](docs/build-log/week-05.md), [ADR 0003](docs/adr/0003-ansible-owns-host-portainer-owns-apps.md))
- [x] Week 6: DNS stack: Pi-hole + Unbound deployed from Git by Portainer, DNSSEC validated ([build log](docs/build-log/week-06.md), [ADR 0004](docs/adr/0004-unbound-image.md))
- [x] Week 7: Nginx Proxy Manager, local names and HTTPS from a private CA ([build log](docs/build-log/week-07.md), [ADR 0005](docs/adr/0005-private-ca.md))
- [x] Week 8: Portainer automated through its API: admin, Git source and stacks with no clicks ([build log](docs/build-log/week-08.md), [ADR 0006](docs/adr/0006-portainer-admin-setup-token.md))
- [x] Week 9: Nightly backups, `ansible-lint` in CI and a disaster-recovery drill: RTO 5 m 13 s ([build log](docs/build-log/week-09.md), [ADR 0008](docs/adr/0008-backups.md))
- [x] Week 10: Production cutover and v2.0.0 ([build log](docs/build-log/week-10.md), [cutover runbook](docs/runbooks/cutover.md))
- [x] Week 11: WireGuard remote access and v2.1.0 ([build log](docs/build-log/week-11.md), [ADR 0009](docs/adr/0009-wireguard-remote-access.md))
- [x] Week 12: Pocket News and v2.2.0 ([build log](docs/build-log/week-12.md), [ADR 0010](docs/adr/0010-pocket-news.md))
- [ ] Week 13 (in progress): Pocket News finished, server fixes, CI and tests, and v2.3.0; the rest of the server cleanup continues ([build log](docs/build-log/week-13.md), [ADR 0011](docs/adr/0011-homelab-status-file.md))

</details>

## Repository layout

```text
homelab-as-code/
├── playbooks/      site.yml (builds the server), pki.yml (private CA), backup-pull.yml
├── roles/          base · docker · dns_host · wireguard_host · portainer · portainer_stacks · backup · homelab_status
├── stacks/         Compose files Portainer deploys: dns, proxy, vpn, news
├── inventories/    test (Hyper-V VM) and prod (ThinkPad), each with its own Vault
├── docs/           ADRs, runbooks, build logs, network docs, security baseline
├── scripts/hooks/  pre-commit check for unencrypted vault files
├── tests/          unit tests for the news code, and the WireGuard peer comparison
└── .github/        CI: ansible-lint, plus the news code, paper.yaml, the stacks and tests/
```

## v1 → v2

v1 ran the same services on the same ThinkPad, but much of it was set up by hand, and Ansible controlled only part of the host. v2 started over so that code owns everything, every change is tested on a VM first, and the server can be rebuilt with one command. v2 replaced v1 on 28 Nov 2026; v1's repo is archived as `homelab-iac-v1`.

## License

[MIT](LICENSE)
