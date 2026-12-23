# Runbook: production cutover from v1 to v2

Week 10. Replaces the v1 server on the ThinkPad 11e with v2, built from this repo, and moves the household's DNS and DHCP back onto Pi-hole.

| | |
|---|---|
| **Goal** | The ThinkPad (192.168.77.10) runs v2: fresh Ubuntu Server 26.04.1, `site.yml`, the household's blocklists, NPM's proxy hosts. Pi-hole is the only DHCP server again |
| **Session length** | About 2 hours: pre-flight 15 minutes, install 20–30 minutes, build and data 15 minutes, checks and household 30 minutes |
| **Where** | At the desk, with the desktop and the ThinkPad both in reach, the phone for the eero app, and the Ubuntu USB stick |
| **Household impact** | About an hour without ad-blocking; the internet stays up. Wi-Fi drops for a few minutes twice, when the eeros restart (Phases 1 and 7) |
| **Status** | **Done 2026-11-28, 15:36–16:50.** RTO 24 m 13 s against a 10-minute target: missed, because of two manual steps (5.2 and 5.3), both corrected below. See the [Execution log](#execution-log) |
| **Built from** | `main` at f591142 (`feat: Week 10 pre-cutover prep (#2)`) |
| **Related** | [restore.md](restore.md) · [disaster-recovery.md](disaster-recovery.md) · [ip-plan.md](../network/ip-plan.md) · [migration-runbook.md](../network/migration-runbook.md) (same gateway and eero steps, used on 2026-11-17) |

Device MAC addresses and v1's DHCP settings are in `private/v1-dhcp-facts.md`, not in this file.

### Values used on 2026-11-28

| What | Value |
|---|---|
| Server | ThinkPad 11e 4th Gen, BIOS R0LET22W (1.07), one disk: `sda`, 238.5 GB SanDisk SD8TN8U2 SSD |
| Network adapters | Wired `enp5s0` (use this), Wi-Fi `wlp3s0` (ignore) |
| Boot menu key | **F12** at the Lenovo logo (Fn+F12 if the F-keys act as media keys). Fallback from a running OS: `sudo efibootmgr -n 001A && sudo reboot` |
| Install image | `ubuntu-26.04.1-live-server-amd64.iso`, signature and SHA256 checked, written in DD mode |
| Test VM backup to restore NPM from | `STAMP=2026-11-28_1059` in WSL `~/homelab-backups/test-homelab/` |
| v1 Teleporter export | `pi-hole_11elenovo_teleporter_2026-11-27_10-04-32_EST.zip` in WSL `~/v1-export/` and in the desktop's Downloads (sha256 `b7cd1f6d…d368`) |
| Pi-hole's lists | v1's lists, through the Teleporter import (5.3) |
| Installer password for `homelab` | The prod become password in Bitwarden (`vault_ansible_become_password` in `inventories/prod`) |
| Pi-hole web password (prod) | `vault_pihole_password` in `inventories/prod`, also in Bitwarden (32 characters) |
| Portainer `admin` password (prod) | `vault_portainer_admin_password` in `inventories/prod`. If it isn't in Bitwarden, read it with `ansible-vault view inventories/prod/group_vars/all/vault.yml` |
| SSH aliases in WSL | `homelab-v1` (v1, until Phase 2) · `homelab-prod` (v2, from Phase 4) · `test-homelab` (test VM, shut down today) |
| Gateway | http://192.168.77.1, Device Access Code on the sticker |

### Timeline

| Planned | Actual (2026-11-28) | Part | Planned minutes | Actual minutes |
|---|---|---|---|---|
| 13:30 | 15:36 | Part 1: Pre-flight | 15 | 7 |
| 13:45 | 15:43 | Phase 1: Hand DHCP to the gateway (Wi-Fi drop no. 1) | 15 | 6 |
| 14:00 | 15:49 | Phase 2: Shut down v1 | 5 | 1 |
| 14:05 | 15:52 | Phase 3: Install Ubuntu Server | 20–30 | 19 |
| 14:35 | 16:13 | Phase 4: Build v2 (**RTO clock starts at 4.3**) | 5–10 | 6 |
| 14:45 | 16:19 | Phase 5: Bring the data across (**RTO clock stops at 5.3**) | 10 | 19 |
| 14:55 | 16:38 | Phase 6: Checks | 15 | 6 |
| 15:10 | 16:44 | Phase 7: Household onto Pi-hole (Wi-Fi drop no. 2) | 15 | 6 |
| 15:25 | 16:50 | Done; tell the household | | |

The start was two hours late; the session itself took 1 h 14 m against about 2 hours planned. Phase 5 took twice its time because of the hosts file (5.2) and the Teleporter import (5.3).

---

## How it stays safe

**One DHCP server at a time.** The AT&T gateway (BGW320) hands out addresses while the server is rebuilt, so the internet keeps working whatever happens to the ThinkPad. The order of the DHCP switches matters:

- **The gateway's DHCP goes on before v1 goes off** (Phase 1), and every device is made to reconnect. Devices then use the gateway as their DNS server, so they don't notice v1 shutting down.
- **The gateway's DHCP goes off just before `site.yml` runs** (Phase 4). Pi-hole's DHCP turns on by itself the moment Portainer deploys the `dns` stack: `PIHOLE_DHCP_ACTIVE: "true"` is set when the stack is created, and `portainer_stacks` only creates stacks, it never changes them. Turning the gateway off first means the two never run at the same time. The cost is 3–5 minutes with no DHCP server at all, which only affects a device joining in those minutes; devices with a lease keep it.
- **Only the desktop moves onto Pi-hole before the checks** (Phase 5). The gateway's leases last 1 hour, so everyone else stays on the gateway's DNS until Phase 7 makes them reconnect, after the checks have passed.
- **But the household starts moving on its own about 50 minutes after Phase 1.** A device renews a 1-hour lease with the server that gave it after 30 minutes; with the gateway's DHCP off, nothing answers. After about 52 minutes it asks any DHCP server, and Pi-hole answers. So if Gate 2 comes later than about 50 minutes after Phase 1, some devices are already on Pi-hole. That's harmless while Pi-hole works, but if Gate 2 fails, roll back without waiting. On 2026-11-28, Phase 1 to Gate 2 took an hour (15:44 to 16:44).

**The point of no return is the installer's "Confirm destructive action"** (Phase 3, step 3.9). Until then, v1 can be started again. After it, the fallback is the gateway's DHCP: working internet without ad-blocking, while v2 is fixed on the test VM. See [Rollback](#rollback).

**One terminal all day.** Do every WSL step in the same terminal window, in `~/code/homelab-as-code`. The `mark` function from Part 1 only exists in that window. If you open another one, paste the `mark` line again; the log file carries on.

---

## Part 0: Before the day

**Status: complete (2026-11-28).** From the build guide's "Before Week 10: Pre-cutover prep", Part E.

- ☑ **Ubuntu Server 26.04.1 USB stick** written, and its SHA256 checksum matches the one on ubuntu.com. `SHA256SUMS` checked against its signature (Ubuntu CD Image Automatic Signing Key, fingerprint `8439 38DF 228D 22F7 B374 2BC0 D94A A3F0 EFE2 1092`), then `sha256sum -c` OK. Written with Rufus in DD Image mode.
- ☑ **ThinkPad BIOS checked:** USB boots first (or you know the one-time boot menu key), and Secure Boot is on, with Microsoft's UEFI CA allowed. Secure Boot was **off** on v1 and was turned on (2026-11-28); v1 boots fine with it. The firmware's db has the factory keys, including Microsoft Corporation UEFI CA 2011, and the stick's shim is signed by that CA. Boot key **F12** tested: the stick reached the installer with Secure Boot on. UEFI only, no legacy boot.
- ☑ **WSL `~/.ssh/config`** has a `Host homelab-prod` entry: `HostName 192.168.77.10`, `User homelab`, `IdentityFile ~/.ssh/homelab_v2`, `IdentitiesOnly yes`. Checked with `ssh -G homelab-prod`. Not connected yet, because .10 is still v1.
- ☑ **Fresh backup of the test VM, pulled to WSL.** NPM's three proxy hosts were present first. Stamp: `STAMP=2026-11-28_1059`. Four archives, all pass `gzip -t`. The NPM archive has `database.sqlite`, `proxy_host/1–3.conf` and the private CA certificate (`custom_ssl/npm-1/`). `proxy_npm_letsencrypt` is an empty 87-byte archive, as in every backup: no Let's Encrypt certificates are used.
- ☑ **v1 Teleporter export** in WSL `~/v1-export/` (Part A, 2026-11-27), copied to the desktop's Downloads folder; both copies have the same sha256. If v1's lists change before the cutover, export again.
- ☑ **Prod become password** in Bitwarden: the installer's password must be the same as `vault_ansible_become_password` in `inventories/prod/group_vars/all/vault.yml`. Read from the vault and confirmed (2026-11-28). `inventories/prod/group_vars/all/vars.yml` sets `ansible_become_password: "{{ vault_ansible_become_password }}"`.
- ☑ **`private/v1-dhcp-facts.md`** has the five DHCP reservations to recreate in Phase 5 (`MAC,IP,hostname`): the eeros at .2–.4, the test VM at .50, the printer at .52.
- ☑ **Decided how Pi-hole's lists come across:** v1's lists through the Teleporter import (2026-11-28).
- ☑ **This runbook saved offline** on the phone, as a PDF.
- ☑ **Date set and household told:** 2026-11-28, about 13:30–15:30.

---

## Part 1: Pre-flight on the day (about 15 minutes)

**Don't start Phase 1 until every box is ticked.**

**1. Send the household message** if you haven't yet: about an hour without ad-blocking, the internet stays up, Wi-Fi drops for a few minutes twice.

**2. In WSL, start the log.** Every `mark` adds a timestamped line to `~/cutover-<date>.log`:
```bash
cd ~/code/homelab-as-code
mark() { echo "$(date +%T) $*" | tee -a ~/cutover-$(date +%F).log; }
mark "START pre-flight"
```

**3. The repo is on `main`, up to date, and lint-clean.** Prod is built from `main`, because Portainer deploys the stacks from `main`.
```bash
git switch main && git pull
git status -sb                         # ## main...origin/main, nothing else
git log --oneline -1                   # f591142 (or newer) feat: Week 10 pre-cutover prep (#2)
ansible-lint                           # Passed: 0 failure(s), 0 warning(s)
gh run list --branch main --limit 1    # ✓ Lint on the same commit
```
- ☐ On `main`, clean, lint passes, CI green

**4. Note v1's numbers for the checks in Phase 5.** Open v1's Pi-hole admin page the way you open it today. Don't use `pihole.home.arpa`: the desktop's hosts file sends that name to the test VM.
- **Lists:** how many lists, and each list's domain count (a screenshot of the **Lists** page is easiest): `__________`
- Dashboard → the **Domains on lists** box, for the record only (5.3 explains why the total isn't compared): `__________`
- Query Log → find a row with status **Blocked (gravity)**, meaning blocked by a list, not by a manual deny entry. Domain: `__________`

Check that v1 really blocks it (in WSL):
```bash
dig @192.168.77.10 <that domain> +short        # 0.0.0.0
```
- ☐ Both written down, and the domain returns `0.0.0.0` on v1

**5. Check the gateway, but don't change DHCP yet.** http://192.168.77.1 → **Home Network** → **Subnets & DHCP** (it asks for the Device Access Code):
- DHCP Server Enable: **Off**
- DHCPv4 Start Address **192.168.77.100**, End Address **192.168.77.249**
- DHCP Lease Time **0 : 1 : 0 : 0** (1 hour)

If the range or lease differ, fix them now and **Save**, but leave DHCP **Off**.
- ☐ Range and lease right, DHCP still Off

**6. Things to hand:**
- ☐ The gateway's Device Access Code (sticker)
- ☐ The phone, with the eero app signed in and this runbook available offline
- ☐ The USB stick
- ☐ Bitwarden open on the desktop (prod become password, prod Pi-hole password)
- ☐ `private/v1-dhcp-facts.md` open on the desktop

**7. The test VM is shut down.** It's not needed today, and its Pi-hole must not answer anything. In PowerShell (as administrator):
```powershell
Get-VM test-homelab | Format-List Name, State      # State : Off
```
If it's running: `Stop-VM test-homelab`.
- ☐ Test VM Off

```bash
mark "pre-flight done"
```

---

## Phase 1: Hand DHCP to the gateway (about 15 minutes)

v1 keeps running in this phase, so its DNS still answers devices that haven't moved yet.

**1.1 Turn off v1's DHCP.**
v1's Pi-hole → **Settings** → **DHCP** → untick **DHCP server enabled** → **Save & Apply**.
- *Expected:* nothing visible. Devices keep their v1 leases.

**1.2 Turn on the gateway's DHCP.**
Gateway → **Home Network** → **Subnets & DHCP** → DHCP Server Enable **On** → **Save**. Check again that the range is still .100–.249 and the lease is 1 hour.
```bash
mark "1.2 gateway DHCP on"
```

**1.3 Make every device reconnect,** so each takes a gateway lease, with the gateway as its DNS server:
- **Wi-Fi:** eero app → **Settings** → **Advanced networking** → **Restart network**. Wi-Fi drops for 2–5 minutes.
- **Desktop:** in Command Prompt, `ipconfig /release`, then `ipconfig /renew`. (If it says the operation requires elevation, use a Command Prompt run as administrator.)
- **PS5 and other wired devices:** restart them, or unplug and replug the cable.
- **Wait 5 minutes**, then look at the gateway's **Device** → **Device List**: devices appear with 192.168.77.1xx addresses.

**1.4 Phase 1 checks.**
- ☐ On the desktop, in Command Prompt:
  ```
  ipconfig /all | findstr /i /c:"IPv4 Address" /c:"Default Gateway" /c:"DHCP Server" /c:"DNS Servers"
  ```
  IPv4 192.168.77.1xx, Default Gateway **192.168.77.1**, DHCP Server **192.168.77.1**, DNS Servers **192.168.77.1**
- ☐ The phone (on Wi-Fi) shows router 192.168.77.1 in its Wi-Fi details and loads websites
- ☐ v1's Pi-hole Query Log goes quiet: devices are asking the gateway now. A few queries from devices that haven't reconnected yet are fine

```bash
mark "Phase 1 done: gateway DHCP on"
```

### 🚦 Gate 1

| Phase 1 checks pass? | Action |
|---|---|
| **Yes** | Continue to Phase 2 |
| **No**, after power-cycling and 10 more minutes | Gateway DHCP **Off**, v1's DHCP back **on**, eero **Restart network**, desktop `ipconfig /renew`. Stop for the day |

---

## Phase 2: Shut down v1 (5 minutes)

**2.1 Power v1 off,** from WSL. The `-t` gives `sudo` a terminal to ask for v1's password:
```bash
ssh -t homelab-v1 'sudo poweroff'
```
Wait until the ThinkPad's power light goes off (about 30 seconds).

**2.2 Checks.**
```bash
ping -c 3 192.168.77.10          # 100% packet loss: v1 is off
```
- ☐ The phone and the desktop still load websites, through the gateway's DNS

```bash
mark "Phase 2 done: v1 off"
```

v1 can still be started again from here: power on, then reverse Phase 1.

---

## Phase 3: Install Ubuntu Server (about 20–30 minutes, not counted in the RTO)

At the ThinkPad, with its own screen and keyboard. Keyboard: `Tab`/arrow keys move, `Space` ticks a box, `Enter` selects.

**3.1 Boot the stick.** Plug the USB stick into the ThinkPad, power on, and tap **F12** at the Lenovo logo. In the **Boot Menu**, choose the stick (listed as `USB HDD: …`). In the GRUB menu, choose **Try or Install Ubuntu Server**.
- *If the stick isn't listed:* power off, move it to the other USB port, try again.
- *If you see "Secure Boot Violation" or "Image failed to verify":* this passed in Part 0, so try again first. If it persists, BIOS (Enter, then F1) → Security → Secure Boot → **Disabled** for the install, and note it for afterwards. v1's disk is still intact at this point.

```bash
mark "Phase 3: installer booting"
```

**3.2 Language:** **English**.

**3.3 Installer update:** if it offers one, choose **Continue without updating**. These steps were checked against the installer on the stick, and `site.yml` updates the packages afterwards.

**3.4 Keyboard:** **English (US)**, layout and variant. The password in 3.10 then types the same as on the desktop.

**3.5 Type of install:** **Ubuntu Server** (not the minimized version). Leave **Search for third-party drivers** unticked.

**3.6 Network:** choose the wired adapter **`enp5s0`** (ignore the Wi-Fi adapter `wlp3s0`, shown as not connected) → **Edit IPv4** → IPv4 Method **Manual**:

| Field | Value |
|---|---|
| Subnet | 192.168.77.0/24 |
| Address | 192.168.77.10 |
| Gateway | 192.168.77.1 |
| Name servers | **192.168.77.1** (the gateway, not the server itself) |
| Search domains | leave empty |

**Save**, check that `enp5s0` shows `static 192.168.77.10/24`, then **Done**.

The server must not use itself for DNS: Pi-hole doesn't exist yet when `site.yml` installs packages, and later the server would lose DNS every time Pi-hole restarts.

**3.7 Proxy:** leave it empty → **Done**. **Mirror:** keep the suggested mirror → **Done** once its test passes. If the mirror test fails, the network settings in 3.6 are wrong: go **Back** and check them.

**3.8 Storage:**
1. **Use an entire disk**: the **238.5 GB SanDisk SD8TN8U2** (`sda`). If the USB stick is also listed, don't pick it.
2. **Set up this disk as an LVM group**: ticked. **Encrypt the LVM group with LUKS**: unticked.
3. **Done.** On the **Storage configuration** summary, under USED DEVICES, select `ubuntu-lv` → **Edit**. The Size field shows the maximum next to it (`max …G`); type that maximum, then **Save**. The installer's default uses only part of the disk; the test VM needed `lvextend` afterwards.
4. Check the summary: `ubuntu-lv` mounted at `/`, about 235 GB; `/boot` and `/boot/efi` partitions on `sda`.
5. **Done.**

**3.9 Confirm destructive action → Continue. ⚠️ This is the point of no return:** v1's disk is erased.
```bash
mark "Phase 3: disk erase confirmed"
```

**3.10 Profile** (the install runs in the background from here):

| Field | Value |
|---|---|
| Your name | homelab |
| Your server's name | homelab-prod |
| Pick a username | homelab |
| Choose a password | the prod become password from Bitwarden |
| Confirm your password | the same |

Type the password carefully; it's typed twice and isn't shown.

**3.11 Ubuntu Pro:** **Skip for now** → **Continue**.

**3.12 SSH:** **Install OpenSSH server: on.** **Allow password authentication over SSH: on** for now, because `ssh-copy-id` needs it once; the `base` role turns it off. Import SSH key: **No**. → **Done**.

**3.13 Featured server snaps:** tick none → **Done**.

**3.14 Let the install finish.** After installing, it downloads and installs security updates, which can take several minutes. If that runs past about 10 minutes, **Cancel update and reboot** is safe, because `site.yml` upgrades the packages. When it says **Reboot now**, select it. At **Please remove the installation medium, then press ENTER**, remove the USB stick and press Enter.

**3.15 Check the fresh install at the ThinkPad's console,** before Ansible touches it. Log in as `homelab` with the password from 3.10:
```bash
hostnamectl | grep -i hostname                  # Static hostname: homelab-prod
ip -br a                                        # enp5s0  UP  192.168.77.10/24
df -h /                                         # about 230 GB size, not about half that
resolvectl status enp5s0                        # Current DNS Server: 192.168.77.1
timedatectl                                     # System clock synchronized: yes
systemctl --failed                              # 0 loaded units listed
mokutil --sb-state                              # SecureBoot enabled
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub   # write down this fingerprint
```
- If `df` shows about half the disk: `sudo lvextend -r -l +100%FREE /dev/ubuntu-vg/ubuntu-lv`, then `df -h /` again.
- If the clock isn't synchronized yet, wait a minute and run `timedatectl` again.
- Write the fingerprint (`SHA256:…`) somewhere you can see it from the desk: you compare it in 4.1.

```bash
mark "Phase 3 done: Ubuntu installed"
```

---

## Phase 4: Build v2 (about 5–10 minutes; the RTO clock starts at 4.3)

All from WSL, in the repo.

**4.1 Put the SSH key on the server.** v1's host key for this address is still in `known_hosts`, so remove it first:
```bash
ssh-keygen -R 192.168.77.10
ssh-copy-id -i ~/.ssh/homelab_v2.pub homelab@192.168.77.10
```
1. It shows `ED25519 key fingerprint is SHA256:…`. Compare it with the one from 3.15, and type `yes` **only if they match**.
2. It asks for `homelab@192.168.77.10's password:`. That's the password from 3.10.
3. *Expected:* `Number of key(s) added: 1`.

Then check the key works on its own:
```bash
ssh homelab-prod hostname        # homelab-prod, with no password prompt
```

**4.2 Dry run** (not counted in the RTO, the same as in the drill):
```bash
ansible-playbook -i inventories/prod playbooks/site.yml --check --diff
```
It fails partway, because later tasks need Docker, which a check run doesn't really install. Read the output for anything *unexpected*:
- the wrong host (it must say `homelab-prod`)
- a Vault error
- a `become` error. A `Missing sudo password` or `Incorrect sudo password` means the installer's password doesn't match the vault. Fix it on the server with `ssh -t homelab-prod 'passwd'`, setting it to the vault's value, then run the dry run again.

**4.3 Start the clock, then turn off the gateway's DHCP.**
```bash
mark "RTO START"
```
Gateway → **Home Network** → **Subnets & DHCP** → DHCP Server Enable **Off** → **Save**. From now on, devices keep their gateway leases (DNS 192.168.77.1) until Phase 7.
```bash
mark "4.3 gateway DHCP off"
```

**4.4 Build:**
```bash
time ansible-playbook -i inventories/prod playbooks/site.yml
mark "site.yml done"
```
- *Expected:* `failed=0`, about 3 minutes (2 m 15 s – 2 m 56 s on the test VM; `ok=61 changed=35`). Write down the time and the `ok` and `changed` counts in the Execution log.
- **If it fails:** gateway DHCP back **On** first, then read the error and fix it. Running the playbook again is safe.

**4.5 Wait for the stacks.** Portainer deploys them in the background for a minute or two. This waits until Pi-hole is healthy (press Ctrl-C if it's still waiting after 5 minutes, and look at `docker ps`):
```bash
until ssh homelab-prod "docker ps --format '{{.Names}} {{.Status}}'" | grep -q '^pihole .*(healthy)'; do sleep 10; done
ssh homelab-prod "docker ps --format '{{.Names}}\t{{.Status}}'"
```
- ☐ `pihole` (healthy), `unbound`, `npm` and `portainer` are all **Up**

```bash
ssh homelab-prod "docker exec pihole pihole-FTL --config dhcp.active"    # true: Pi-hole is now the DHCP server
dig @192.168.77.10 example.com +short                                    # answers
mark "containers up, DNS answering (empty lists)"
```

**4.6 Second run:**
```bash
ansible-playbook -i inventories/prod playbooks/site.yml
```
- *Expected:* `changed=0`.

---

## Phase 5: Bring the data across (about 10 minutes)

Three kinds of data come across, and two must **not**:

| Data | From | How |
|---|---|---|
| NPM proxy hosts and the certificate | Test VM backup `2026-11-28_1059` | Volume restore (5.1) |
| Pi-hole lists, allow and deny entries, groups | v1 | Teleporter import (5.3) |
| DHCP reservations | `private/v1-dhcp-facts.md` | Typed in (5.4) |
| ~~`portainer_data`~~ | — | **Don't restore it from the test VM.** It holds the test VM's stack settings (`HOMELAB_IP` 192.168.77.50, DHCP off). Prod's Portainer was just built with the right ones |
| ~~v1's Pi-hole settings and leases~~ | — | Not imported: v2's settings come from the compose file, and v1's leases are stale |

**5.1 Restore NPM from the test VM's backup.**
This is the same command as [restore.md](restore.md) Part 1 step 4, with the archives from the test VM and the server set to prod. Paste it as one block:
```bash
HOST=homelab-prod
STAMP=2026-11-28_1059                    # the test VM backup from Part 0
ssh "$HOST" 'mkdir -p -m 700 ~/restore'
scp ~/homelab-backups/test-homelab/proxy_npm_*_${STAMP}.tar.gz "$HOST":restore/
SRC='~/restore'
for pair in proxy_npm_data:npm proxy_npm_letsencrypt:npm; do
  VOLUME=${pair%%:*}; CONTAINER=${pair##*:}
  ssh "$HOST" "docker stop $CONTAINER && docker run --rm -v $VOLUME:/target -v $SRC:/restore:ro alpine:3.24.4 sh -c 'find /target -mindepth 1 -delete && tar -xzf /restore/${VOLUME}_${STAMP}.tar.gz -C /target' && docker start $CONTAINER"
done
ssh "$HOST" "docker ps --filter name=npm --format '{{.Names}}\t{{.Status}}'"
ssh "$HOST" "docker exec npm sh -c 'grep -h server_name /data/nginx/proxy_host/*.conf'"
mark "NPM restored"
```
- *Expected:* `npm` Up, and three `server_name` lines: `npm.home.arpa`, `pihole.home.arpa`, `portainer.home.arpa`.

The proxy hosts point at container names and the Docker gateway (`172.20.0.1`), not at the test VM's address, so they work unchanged on prod.

**5.2 Move only the desktop onto Pi-hole.** This is the first real test of Pi-hole's DHCP, and it lets the desktop resolve the `home.arpa` names. Everyone else stays on the gateway until Phase 7.

1. **Remove the test VM line from the desktop's hosts file.** It still sends the three names to 192.168.77.50.
   - Close every PowerShell and Notepad window that might have the hosts file open.
   - Start → type `PowerShell` → **Run as administrator**. The prompt must read `PS C:\WINDOWS\system32>`; if it shows your home folder, it isn't elevated, and the write below fails.
   - Paste, one line at a time:
   ```powershell
   $h = "$env:SystemRoot\System32\drivers\etc\hosts"
   Copy-Item $h "$h.before-cutover"
   (Get-Content "$h.before-cutover").Count                            # lines before
   Select-String -Path "$h.before-cutover" -Pattern 'home\.arpa'      # the line to remove
   Get-Content "$h.before-cutover" | Where-Object { $_ -notmatch '^\s*192\.168\.77\.50\s.*home\.arpa' } | Set-Content -Encoding ascii $h
   (Get-Content $h).Count                                             # exactly one less
   Select-String -Path $h -Pattern 'home\.arpa'                       # nothing left
   ```
   The new file is built from the copy, not from itself. On 2026-11-28, in a PowerShell that wasn't elevated, `Set-Content` failed with "Stream was not readable" but had already emptied the hosts file; Notepad then said the file was in use, because the failed window still held it. Built from the copy, a failed write can simply be run again. Keep `hosts.before-cutover` until the 48-hour watch is over.
2. **WSL keeps its own copy** of the hosts file from when it started. Remove the line there too:
   ```bash
   grep home.arpa /etc/hosts && sudo sed -i '/^192\.168\.77\.50\s.*home\.arpa/d' /etc/hosts
   grep home.arpa /etc/hosts                              # nothing
   ```
3. **Renew the desktop's lease,** in Command Prompt: `ipconfig /release`, `ipconfig /renew`, `ipconfig /flushdns`.
4. ☐ Check:
   ```
   ipconfig /all | findstr /i /c:"IPv4 Address" /c:"Default Gateway" /c:"DHCP Server" /c:"DNS Servers" /c:"DNS Suffix"
   ```
   192.168.77.1xx, Default Gateway 192.168.77.1, **DHCP Server 192.168.77.10**, **DNS Servers 192.168.77.10** only, and Connection-specific DNS Suffix **home.arpa**.

```bash
mark "desktop leased from Pi-hole"
```

If the desktop gets no address from Pi-hole within a minute: that's a Gate 2 problem. See [Rollback](#rollback), row "4.3 to Gate 2".

**5.3 Import v1's lists.**
1. In the browser, open **https://pihole.home.arpa/admin/** and log in with the prod Pi-hole password from Bitwarden. (Port 8081 itself only accepts connections from NPM's Docker network, so always go through the name.)
2. **Settings** → **Teleporter** → **Import**: choose `pi-hole_11elenovo_teleporter_2026-11-27_10-04-32_EST.zip` from Downloads.
3. Before importing, **tick only the list items** (groups, lists, domains, clients). **⚠️ Untick the configuration** (`pihole.toml`) **and the DHCP leases.** Every box starts ticked. If the page names them differently, the rule is: lists yes, settings no, leases no.
4. **Import**, then **Tools** → **Update Gravity** → **Update**, and wait until it says it's done.
5. ☐ Check from WSL:
   ```bash
   dig @192.168.77.10 <v1's blocked domain from Part 1> +short    # 0.0.0.0
   ```
6. ☐ **Compare list by list, not the dashboard total.** **Lists**: the same lists as v1, each enabled with a green status (updated or unchanged), and each list's domain count close to v1's (lists change upstream). The dashboard's **Domains on lists** isn't comparable: on 2026-11-28 v1 showed 2,064,291 from an older gravity run on an older Pi-hole, and v2 showed 1,315,032 with the same 6 lists (1,444,372 added up list by list; the dashboard counts a domain on several lists once).

**If the configuration was imported anyway** (as on 2026-11-28): the settings the compose file sets with `FTLCONF_` variables are locked and keep v2's values. Pi-hole logs a `TELEPORTER_SKIPPED` message for each; on 2026-11-28 there were 7: `dns.hosts`, `dns.domain.name`, `dhcp.leaseTime`, three `ntp` settings, `webserver.port`. Everything else takes v1's value:
- the five DHCP reservations, so 5.4 is already done (check them instead)
- `dhcp.multiDNS` (on, as on v1) and `dhcp.netmask`: fine to keep, and `dhcp.multiDNS` has been in the compose file since Week 13 (B5), so it's locked now too
- **`dns.interface` = `enp5s0` and `webserver.domain` = `pihole.lan`: set these back** to empty and `pi.hole` (**Settings** → **All settings**, Expert mode), then **Save & Apply**
- v1's DHCP leases, which are harmless and expire

Pi-hole keeps the configuration from before the import in `/etc/pihole/config_backups/`. Afterwards, log in to the web UI again with the prod password from Bitwarden to confirm it still works.

```bash
mark "RTO STOP: DNS answering with v1's lists"
```

**5.4 Recreate the five DHCP reservations.** If the configuration was imported in 5.3, they're already there: check the five lines and skip to the `mark`.
Pi-hole → **Settings** → **DHCP** → **Static DHCP leases** (if the box isn't shown, switch the settings page from Basic to **Expert** at the top right). One line per device, in the form `MAC,IP,hostname`, copied from `private/v1-dhcp-facts.md`:
- the three eeros: `.2` eero-gateway, `.3` eero-dining-room, `.4` eero-office
- `.50` test-homelab
- `.52` brother-printer

**Save & Apply.**
- ☐ All five lines saved

```bash
mark "reservations entered"
```

---

## Phase 6: Checks (about 15 minutes)

All from the desktop, which is on Pi-hole since 5.2. WSL commands in the same terminal; Windows commands in Command Prompt.

**6.1 DNS (Week 6 checklist), in WSL:**
```bash
dig @192.168.77.10 example.com +short                      # answers
dig @192.168.77.10 dnssec-failed.org | grep status         # status: SERVFAIL (DNSSEC validation works)
dig @192.168.77.10 <v1's blocked domain> +short            # 0.0.0.0
```
- ☐ All three as expected

**6.2 Names (Week 7 checklist), in Command Prompt:**
```
nslookup npm.home.arpa
nslookup pihole.home.arpa
nslookup portainer.home.arpa
```
- ☐ Each answers **192.168.77.10**, from server 192.168.77.10

**6.3 HTTPS, in the browser:**
- ☐ `https://npm.home.arpa`, `https://pihole.home.arpa` and `https://portainer.home.arpa` load with no certificate warning (the private CA's certificate)
- ☐ NPM: log in; **Hosts** → **Proxy Hosts** shows the three hosts with their original creation dates (they came from the backup), all **Online**
- ☐ Portainer: log in as `admin`; stacks `dns` and `proxy` show **full control**; the footer says **2.45.4 LTS**

**6.4 The server, from WSL:**
```bash
ssh -t homelab-prod "sudo ufw status"                       # 53/tcp, 53/udp, 67/udp, 8081 only from 172.20.0.0/24
ssh homelab-prod "systemctl --failed"                       # 0 loaded units listed
ssh homelab-prod "systemctl list-timers homelab-backup.timer"   # NEXT: tomorrow 02:30
ssh homelab-prod "docker info --format '{{.LiveRestoreEnabled}}'"   # true
```
- ☐ All as expected

**6.5 Lid test:** close the ThinkPad's lid, wait a minute, then from WSL:
```bash
ping -c 10 192.168.77.10                                    # 10 received
```
- ☐ Still answers with the lid closed

**6.6 Password login is off:**
```bash
ssh -o PasswordAuthentication=yes -o PubkeyAuthentication=no homelab-prod
```
- ☐ Refused: `Permission denied (publickey)`

```bash
mark "Phase 6 checks done"
```

### 🚦 Gate 2

| Phase 6 checks pass? | Action |
|---|---|
| **Yes** | Continue to Phase 7 |
| **A cosmetic problem** (a missing proxy host, a list count off by a little) | Note it, fix it after Phase 7 |
| **DNS, DHCP or the build is broken** and you can't fix it within 20 minutes | [Roll back](#rollback) to the gateway |

---

## Phase 7: Move the household onto Pi-hole (about 15 minutes)

**7.1 Make every other device reconnect,** as in 1.3:
- **Wi-Fi:** eero app → **Settings** → **Advanced networking** → **Restart network**. Wi-Fi drops for 2–5 minutes.
- **Wired devices** (PS5 and others): restart them, or unplug and replug the cable.
- **Printer:** power-cycle it, so it picks up its .52 reservation.

(The desktop moved in 5.2.)
```bash
mark "7.1 eero restart"
```

**7.2 Checks after 5 minutes.**
- ☐ Pi-hole → **Settings** → **DHCP** → **Currently active DHCP leases**: the eeros on .2–.4, the printer on .52, and the rest of the household filling in
- ☐ Pi-hole's **Query Log** shows many individual clients
- ☐ The phone (on Wi-Fi) shows router **192.168.77.1** and DNS **192.168.77.10**, loads websites, and ads are blocked on a test page
- ☐ The doorbell works, a TV streams, and a test page prints
- ☐ The gateway's **Device List**: no device still shows a gateway-only lease. Power-cycle any straggler

```bash
mark "Phase 7 done: household on Pi-hole"
```

**7.3 Tell the household it's done.** Anyone with trouble should turn Wi-Fi off and on again on that device.

---

## Rollback

What to do depends on how far you got:

| Reached | Rollback |
|---|---|
| Phase 1 or 2 | Power v1 on if it's off. Gateway DHCP **Off**, v1's DHCP back **on**, eero **Restart network**, desktop `ipconfig /renew`. Everything is back as it was |
| Phase 3 after 3.9, up to 4.3 | v1 is gone. Leave the gateway's DHCP **on** and stop: the household has working internet without ad-blocking. Fix the problem on the test VM, and continue from Phase 3 or 4 another day |
| 4.3 to Gate 2 | Stop Pi-hole first, so there is only ever one DHCP server: `ssh homelab-prod "docker stop pihole"`. Then gateway DHCP **On**, and `ipconfig /release` + `ipconfig /renew` on the desktop (it moved in 5.2). Everyone else is still on gateway leases, so nothing else changes. Fix it, then `docker start pihole`, gateway DHCP **Off**, and carry on from Phase 5 or 6 |
| After Phase 7 | The [Pi-hole is down](../network/ip-plan.md#runbooks) runbook: `docker stop pihole`, gateway DHCP **On**, eero **Restart network** |

Stopped containers stay stopped (`restart: unless-stopped`), and Portainer only redeploys a stack when `main` changes, so a stopped Pi-hole doesn't come back on its own.

Whatever you roll back to, `mark "ROLLBACK: <what and why>"` first, so the log shows it.

---

## After the cutover

**The next 48 hours** (checked 2026-11-29 at 12:01 with a scripted check from WSL and on the server: 52 of 53 checks passed; the one failure was a slow test domain, not the server, explained in the [build log](../build-log/week-10.md#what-broke-and-how-i-fixed-it))
- ☑ Watch Pi-hole's Query Log and dashboard, and `ssh homelab-prod "docker ps"`, a few times a day. *2026-11-29: 4 containers up, 0 restarts, Pi-hole healthy, 0 failed units; 69,506 queries from 25 clients in 24 hours, 36 % blocked.*
- ☑ The morning after: the first nightly backup ran. `ssh homelab-prod "systemctl list-timers homelab-backup.timer"` shows a `LAST` time of 02:30, and `ssh -t homelab-prod "sudo ls -l /var/backups/homelab/"` shows four archives. *2026-11-29: `Backup finished: 2026-11-29_0230`, four archives, all pass `gzip -t`.*
- ☐ Pull it: `ansible-playbook -i inventories/prod playbooks/backup-pull.yml`.
- ☑ The automatic reboot at 04:00 (when updates need one) didn't leave anything down. *The first one was on 2026-12-11: logind announced the 04:00 reboot from 03:50, and the server was back at 04:02:18. Every container was up on 2026-12-18; whether anything was down on the morning of the 11th is unverified.*
- ☑ The gateway's Device List: no device still on a gateway lease. Power-cycle any straggler. *2026-11-29: after **Clear and Rescan for Devices**, every device that's on shows Allocation `static` (an address the gateway didn't give out); none needed power-cycling.*

**Tidy up**
- ☐ Remove `Host homelab-v1` from WSL's `~/.ssh/config`. Retire the v1 key `ansible_homelab` (move it out of `~/.ssh/`, or delete it).
- ☑ Delete the copy of the v1 Teleporter export from the desktop's Downloads folder. It holds v1's settings and password hash as well as the lists.
- ☐ Rebuild the test VM so its stacks follow `main`. Until now they track `refs/heads/week-10`, which the squash-merge deleted. Apply the `01-fresh-install` checkpoint, run `ansible-playbook playbooks/site.yml` without `-e portainer_stacks_git_ref` (the stacks then come from `main`), and restore `dns_pihole_data`, `proxy_npm_data` and `proxy_npm_letsencrypt` from the Part 0 backup ([restore.md](restore.md) Part 1). Don't restore `portainer_data`: it would put the stacks back on `week-10`. Check that Portainer shows `dns` and `proxy` on `refs/heads/main`, then take a new checkpoint.
- ☑ Write the measured RTO and the timeline from `~/cutover-<date>.log` into [disaster-recovery.md](disaster-recovery.md): install time, `site.yml` time, RTO, and what went differently from this runbook. Compare the RTO with the 10-minute target.
- ☑ Update this runbook's Status line, and fix any step that was wrong (5.2, 5.3, 5.4, Part 1 step 4, and the note on leases in [How it stays safe](#how-it-stays-safe)).
- ☐ Tag the milestone and the release, after the merge: `week-10` and `v2.0.0`.

**Later, each on its own day**
- ☑ `FTLCONF_dhcp_multiDNS: "true"` in `stacks/dns/compose.yaml`, so v1's "advertise DNS multiple times" survives a rebuild. *Added in Week 13 (B5, [build log](../build-log/week-13.md)). Before that, production had it only from the Teleporter import.*
- **`systemd-networkd-wait-online` times out** each time the apt timers run (00:05, 06:27 and 11:36 on 2026-11-29); updates still run. Probably the Wi-Fi adapter `wlp3s0`, which the installer didn't configure. Check with `networkctl` and, if so, limit wait-online to `enp5s0`.
- NPM's custom certificate is still named `test-homelab`, the server it was uploaded on. Rename it to something like `home.arpa (private CA)`.
- ☑ The ThinkPad's firmware had only Microsoft's 2011 UEFI CA, and Ubuntu's boot loader updates will need the 2023 one. *Added with `fwupdmgr` on 23 Dec 2026 (Week 13, B4, [build log](../build-log/week-13.md#b4-microsofts-2023-uefi-certificate-on-the-thinkpad)). The 2011 CA is still there.*
- **Still open, optional:** remove the stale boot entries from old installs, 0000 (Windows), 0001 (debian) and 0002 (kali): `sudo efibootmgr -b 0000 -B`, and the same for `0001` and `0002` (check the numbers with `efibootmgr` first; they may change after the install).

---

## Execution log

From `~/cutover-2026-11-28.log`, with the results noted during the day.

| Time | Step | Result / notes |
|---|---|---|
| 15:36:12 | START pre-flight | Two hours later than planned |
| 15:37:15 | Pre-flight 1–3 and 7 | Household told; `main` at f591142, clean; `ansible-lint` and CI green; test VM Off |
| 15:43:01 | Pre-flight done | v1 (Pi-hole 2026.10.0): 6 lists, Domains on lists 2,064,291; blocked domain `amplitude.life360.com` → `0.0.0.0`. Gateway DHCP Off, .100–.249, 1 hour |
| 15:43:46 | 1.2 gateway DHCP on | |
| 15:48:34 | Phase 1 done: gateway DHCP on | Desktop on .100 with gateway, DHCP server and DNS all .1; phone fine; v1's Query Log quiet. **Gate 1 passed** |
| 15:49:32 | Phase 2 done: v1 off | |
| 15:52:06 | Phase 3: installer booting | From the stick, Secure Boot on |
| 15:57:39 | Phase 3: disk erase confirmed | Point of no return |
| 16:11:12 | Phase 3 done: Ubuntu installed | |
| 16:13:23 | **RTO START** | |
| 16:14:00 | 4.3 gateway DHCP off | |
| 16:17:58 | site.yml done | **3 m 29.7 s**, `ok=63 changed=39 failed=0 skipped=2`. Portainer created `unbound` and `pihole` at 16:17:28–29 and `npm` at 16:17:58. Second run (4.6): `ok=54 changed=0 skipped=5` |
| 16:18:52 | Containers up, DNS answering (empty lists) | 5 m 29 s into the RTO |
| 16:21:16 | NPM restored | From the test VM backup `2026-11-28_1059` |
| 16:29:13 | Desktop leased from Pi-hole | DHCP server and DNS .10, suffix `home.arpa`. About 6 minutes lost to the hosts file (see below) |
| 16:37:36 | **RTO STOP: DNS answering with v1's lists** | 6 of 6 lists updated, 1,444,372 domains list by list, 1,315,032 on the dashboard; `amplitude.life360.com` → `0.0.0.0`. About 7 minutes went on checking what the full Teleporter import had changed |
| 16:37:43 | 5.4 reservations present | All five, from the Teleporter configuration import |
| 16:43:55 | Phase 6 checks done | All passed. **Gate 2 passed** |
| 16:47:51 | 7.1 eero restart | |
| 16:50:25 | Phase 7 done: household on Pi-hole | **Cutover complete** |

**Measured:** install 19 m 06 s (booting the stick to installed) · `site.yml` 3 m 29.7 s (`ok=63 changed=39`; second run `changed=0`) · DNS answering at 5 m 29 s · **RTO 24 m 13 s** (target 10 minutes: missed) · whole session 1 h 14 m

**Devices that needed manual help:** none. The next day the gateway's Device List showed no device on a gateway lease.

**What went differently from this runbook** (the steps above are already corrected):
1. **5.2, the hosts file.** The first attempt ran in a PowerShell that wasn't elevated. `Set-Content` failed with "Stream was not readable" but had already emptied the file, and Notepad then reported it in use, held by that window. Fixed by closing the window and rebuilding the file from `hosts.before-cutover` without the .50 line (24 lines → 23). About 6 minutes.
2. **5.3, the Teleporter import, ran with every box ticked,** so v1's configuration and leases came across with the lists. The locked `FTLCONF_` settings kept v2's values; `dns.interface` and `webserver.domain` had to be set back by hand. About 7 minutes went on finding out what had changed. The reservations came with it, so 5.4 had nothing to do.
3. **5.3's count check compared the wrong numbers.** v1's dashboard total (2,064,291) came from an older gravity run, and v2's dashboard counts each domain once. Compared list by list, all 6 lists were there and updated.
4. **The RTO missed its target.** The automated part was on time: DNS answered 5 m 29 s after the clock started. The two manual steps above added about 13 minutes. [disaster-recovery.md](disaster-recovery.md) has the breakdown and what it means for a future recovery.
