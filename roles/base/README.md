# Role: base

The hardened starting point for every homelab server: patches the OS and keeps it patched, installs base packages, sets the timezone and hostname, hardens SSH, turns on a deny-by-default firewall and, on a laptop used as a server, keeps it running with the lid closed. Each control is listed in [`docs/security-baseline.md`](../../docs/security-baseline.md).

## Requirements

- Ubuntu Server 26.04 LTS on the managed host.
- ansible-core 2.21 or later on the control node.
- The `community.general` collection (`ansible-galaxy collection install -r requirements.yml`), for the `ufw` and `timezone` modules.
- Privilege escalation: apply the role with `become: true`.
- **apt lock wait:** `playbooks/site.yml` gives every `ansible.builtin.apt` task `lock_timeout: 600` through `module_defaults`, so a task waits up to 10 minutes for the apt and dpkg locks instead of the default 60 s (unattended-upgrades holds them right after a fresh install boots). Run the role from another playbook and it gets 60 s unless that playbook sets the same.

## What it does

| Tag | Task file | What it does |
| --- | --- | --- |
| `updates` | `tasks/updates.yml` | Updates the apt cache, upgrades all packages, installs and configures `unattended-upgrades` (daily security updates, weekly cache cleanup, automatic reboots). |
| `packages` | `tasks/packages.yml` | Installs `base_packages`. |
| `system` | `tasks/system.yml` | Sets the timezone and sets the hostname from `inventory_hostname`. |
| `ssh` | `tasks/ssh.yml` | Writes `/etc/ssh/sshd_config.d/10-hardening.conf`, tested with `sshd -t` before it's put in place, and restarts SSH only if the file changed. |
| `firewall` | `tasks/firewall.yml` | Allows SSH with rate limiting, opens the ports in `base_ufw_allowed`, sets deny incoming and allow outgoing, then enables UFW. |
| `laptop` | `tasks/laptop.yml` | When `base_laptop_server` is true, writes `/etc/systemd/logind.conf.d/10-lid-switch.conf` so closing the lid does nothing, and restarts `systemd-logind`. When it's false, removes that file again. |

## Variables

All are in `defaults/main.yml` and can be overridden from `group_vars` or `host_vars`.

| Variable | Default | What it sets |
| --- | --- | --- |
| `base_packages` | `git`, `curl`, `wget`, `vim`, `htop`, `dnsutils`, `ufw` | Packages installed on every server. |
| `base_timezone` | `Etc/UTC` | System timezone. The test inventory sets `America/New_York`. |
| `base_ssh_password_authentication` | `"no"` | sshd `PasswordAuthentication`. |
| `base_ssh_kbd_interactive_authentication` | `"no"` | sshd `KbdInteractiveAuthentication`. |
| `base_ssh_permit_root_login` | `"no"` | sshd `PermitRootLogin`. |
| `base_ssh_pubkey_authentication` | `"yes"` | sshd `PubkeyAuthentication`. |
| `base_ssh_max_auth_tries` | `3` | sshd `MaxAuthTries`. |
| `base_ufw_allowed` | `[]` | Extra ports to allow. Each entry: `{ port: "53", proto: udp, comment: DNS }`; `proto` defaults to `tcp`. SSH is always allowed separately. |
| `base_auto_upgrades_update_package_lists` | `1` | Refresh package lists every N days (`0` turns it off). |
| `base_auto_upgrades_unattended_upgrade` | `1` | Run unattended upgrades every N days (`0` turns it off). |
| `base_auto_upgrades_autoclean_interval` | `7` | Clear the downloaded package cache every N days. |
| `base_auto_upgrades_reboot` | `true` | Reboot automatically when an update needs it. |
| `base_auto_upgrades_reboot_time` | `"04:00"` | When that reboot happens. Keep it quoted: unquoted, YAML reads `04:00` as the number `240`. |
| `base_laptop_server` | `false` | Ignore the lid switch (`HandleLidSwitch`, `HandleLidSwitchExternalPower` and `HandleLidSwitchDocked` set to `ignore`). Only `inventories/prod` sets it to `true`, for the ThinkPad. |

The sshd values are quoted strings on purpose: unquoted, YAML reads `no` as `false` and the template would write `False`.

## Example

```yaml
- name: Apply base role to homelab servers
  hosts: homelab
  become: true
  roles:
    - base
```

## Notes

- Removing an entry from `base_ufw_allowed` doesn't close the port: Ansible only adds UFW rules.
- The VM has no lid, so test `base_laptop_server` by its setting, not its behaviour: `busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandleLidSwitch` shows `s "ignore"` when it's on and `s "suspend"` when it's off.
- Ports that Docker publishes for containers bypass UFW. See [Docker bypasses UFW](../../docs/security-baseline.md#docker-bypasses-ufw) in the security baseline.

## License

MIT
