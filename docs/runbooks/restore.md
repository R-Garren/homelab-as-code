# Runbook: restore Docker volumes from a backup

How to put a backed-up Docker volume back on a server. Use it in two situations:

- **Undo a bad change** on a server that still works: restore one volume from last night's archive.
- **Disaster recovery**: after `site.yml` has rebuilt a server from zero, restore every volume (Part 2). The measured times are in [disaster-recovery.md](disaster-recovery.md).

| | |
|---|---|
| **Archives** | Made nightly at 02:30 by the `backup` role in `/var/backups/homelab/` on the server ([role README](../../roles/backup/README.md)). Copied to WSL by `playbooks/backup-pull.yml`, into `~/homelab-backups/<host>/` |
| **Downtime** | Each restored container is stopped for a few seconds. Restoring `dns_pihole_data` means a few seconds without DNS for the whole LAN |
| **Needs** | SSH to the server. The server user is in the `docker` group, so no `sudo` is needed: the restore runs in a throwaway container as root |
| **Status** | Tested 2026-11-26 on the test VM. Part 1: `proxy_npm_data` restored in place, undoing a disabled proxy host. Part 2: the disaster-recovery drill, RTO 5 m 13 s ([results](disaster-recovery.md)). File owners unchanged in both |

## What each archive holds

| Archive | Volume | Container to stop | Holds |
|---|---|---|---|
| `dns_pihole_data_<stamp>.tar.gz` | `dns_pihole_data` | `pihole` | Blocklists and allow/deny lists (`gravity.db`), settings (`pihole.toml`), query history, DHCP leases |
| `proxy_npm_data_<stamp>.tar.gz` | `proxy_npm_data` | `npm` | Proxy hosts, the uploaded custom certificate, NPM's admin account (`database.sqlite`) |
| `proxy_npm_letsencrypt_<stamp>.tar.gz` | `proxy_npm_letsencrypt` | `npm` | Empty: this lab uses a private CA, not Let's Encrypt. Restored for completeness |
| `portainer_data_<stamp>.tar.gz` | `portainer_data` | `portainer` | Portainer's database: users, settings, the Git source and the stacks |

`<stamp>` is the date and time of the run, for example `2026-11-26_1027`. Every archive from one run has the same stamp. **Restore archives from one run together**, never a mix of stamps.

**Portainer is optional.** Since Week 8, `site.yml` recreates Portainer's admin, Git source and stacks through the API ([ADR 0006](../adr/0006-portainer-admin-setup-token.md)). Restore `portainer_data` only if something was changed in Portainer by hand (a stack's environment variables, for example). The DR drill restores it anyway, to prove the archive works.

## Part 1: Restore one volume

Run from WSL. Replace the values in the first three lines.

### 1. Choose the archive

```bash
HOST=test-homelab                  # SSH alias of the server
STAMP=2026-11-26_1027              # from: ls ~/homelab-backups/$HOST/
VOLUME=proxy_npm_data              # see the table above
```

If the server still has its own archives, skip step 2 and set `SRC=/var/backups/homelab` in step 4 instead of `SRC=~/restore`.

### 2. Copy the archive to the server

```bash
ssh "$HOST" 'mkdir -p -m 700 ~/restore'
scp ~/homelab-backups/$HOST/${VOLUME}_${STAMP}.tar.gz "$HOST":restore/
```

`~/restore` is mode `0700` because the archives hold password hashes and private keys.

### 3. Record the current state (for comparison)

```bash
ssh "$HOST" "docker run --rm -v $VOLUME:/v:ro alpine:3.24.4 find /v -exec stat -c '%u:%g %n' {} +" | sort -k2 > /tmp/owners-before.txt
```

This lists every file in the volume with its numeric owner and group. After the restore, step 5 lists them again and compares (see Notes).

### 4. Restore

Stop the container that uses the volume, empty the volume, unpack the archive into it, start the container again. Use the container from the table (`npm` for `proxy_npm_data`):

```bash
CONTAINER=npm
SRC='~/restore'                    # or /var/backups/homelab, see step 1

ssh "$HOST" "docker stop $CONTAINER && \
  docker run --rm \
    -v $VOLUME:/target \
    -v $SRC:/restore:ro \
    alpine:3.24.4 \
    sh -c 'find /target -mindepth 1 -delete && tar -xzf /restore/${VOLUME}_${STAMP}.tar.gz -C /target' && \
  docker start $CONTAINER"
```

- `find /target -mindepth 1 -delete` empties the volume first, so files that weren't in the backup don't stay behind. It deletes the volume's contents, not the volume.
- If any step fails, `&&` stops the chain. **Check that the container is running again** (step 5) and run `docker start $CONTAINER` by hand if it isn't.
- To restore `dns_pihole_data`, use `CONTAINER=pihole`. DNS is down until it starts.

### 5. Check it worked

```bash
ssh "$HOST" docker ps --filter name=$CONTAINER        # Up, and (healthy) for pihole after about 30 s
ssh "$HOST" "docker run --rm -v $VOLUME:/v:ro alpine:3.24.4 find /v -exec stat -c '%u:%g %n' {} +" | sort -k2 > /tmp/owners-after.txt
diff /tmp/owners-before.txt /tmp/owners-after.txt    # see below
```

The `diff` should print nothing, or only lines that appear on one side: `<` for a file that is newer than the backup (a log file created since), `>` for a file the backup brought back (after a rebuild, every list and cache file Pi-hole didn't have yet). **A file listed on both sides with a different owner is a problem**: see Notes.

Then the check for that service:

| Volume | Check |
|---|---|
| `dns_pihole_data` | `dig @<server IP> example.com +short` answers. A blocked domain returns `0.0.0.0`. The Pi-hole UI (`https://pihole.home.arpa`) shows the lists you expect under Lists |
| `proxy_npm_data` | `https://npm.home.arpa`, `https://pihole.home.arpa` and `https://portainer.home.arpa` load with the private CA's certificate. NPM's UI (tunnel: `ssh -N -L 8181:127.0.0.1:81 <host>`, then `http://localhost:8181`) shows every proxy host |
| `portainer_data` | `https://portainer.home.arpa`: log in as `admin`; both stacks show **Full control** |

### 6. Clean up

Once every check passes, delete the copies on the server. Until then, keep them: you may need to run step 4 again.

```bash
ssh "$HOST" 'rm ~/restore/*.tar.gz'
```

## Part 2: Restore everything after a rebuild from zero

Used in the disaster-recovery drill and in a real disaster. Start a timer at step 1: the time to working DNS is the RTO.

1. **Rebuild the server:** fresh Ubuntu Server 26.04 install (in the drill: restore the Hyper-V checkpoint `01-fresh-install`), then from WSL:
   ```bash
   ansible-playbook playbooks/site.yml
   ```
   On a fresh install, unattended-upgrades often runs right after boot and holds the apt locks. Each apt task waits up to 10 minutes for them (`lock_timeout: 600` in `site.yml`) instead of failing, so this step can take that much longer, and that wait could push a real recovery past the 10-minute RTO target.

   Portainer's image, the backup's `alpine` image and Docker's GPG key are each tried up to 4 times, 10 s apart. If one still fails, the playbook stops with the error: fix it and run `site.yml` again.

   When it's done, `docker ps` shows six containers: `portainer`, `pihole`, `unbound`, `npm`, `wireguard` and `news`. At the end, the playbook waits for the stacks and prints a line for each one (`dns: deployed.`). It can take a few minutes: Portainer deploys one stack at a time, in no fixed order, and builds `news`'s image on the server. **Don't wait for the rest before step 2:** as soon as `pihole` is up, continue in a second terminal. Only `portainer_data` has to wait until the playbook has ended. The volumes exist now, but hold fresh, empty data.

   **If a stack didn't deploy,** for example on a Docker Hub timeout, the playbook fails at the end and prints Portainer's reason for each stack. Everything else is set up by then.
   - **"nothing is running":** fix the cause and run `site.yml` again. It redeploys the failed stacks and leaves the others alone.
   - **"the service is still up on its old version":** `site.yml` doesn't redeploy it, because Portainer stops a failed stack's containers before it redeploys. If the failure came from a new commit, Portainer tries again within 5 minutes, as long as its Git polling runs. To redeploy by hand (below), first make sure the cause is fixed: if the new deploy fails too, the service stays down. For `dns`, that's the whole LAN's DNS: about 5 seconds when it works and the images are already on the server (test VM, 22 Dec 2026), longer if they have to be pulled.

   | Missing | Stack |
   | --- | --- |
   | `pihole`, `unbound` | `dns` |
   | `npm` | `proxy` |
   | `wireguard` | `vpn` |
   | `news` | `news` |

   To redeploy one stack by hand in Portainer (tested on the test VM, 22 Dec 2026):

   1. On a rebuilt server `https://portainer.home.arpa` doesn't work yet. Open a tunnel and leave it running:
      ```bash
      IP=$(ssh "$HOST" "docker inspect -f '{{.NetworkSettings.Networks.proxy.IPAddress}}' portainer")
      ssh -N -L 9443:$IP:9443 "$HOST"
      ```
      Open `https://localhost:9443`, accept the warning about the self-signed certificate, and log in as `admin`.
   2. Open the environment (`primary` on a rebuilt server) → **Stacks** → the stack. The red **Deployment error** box at the top shows the reason. `docker logs --since 30m portainer` on the server has it too.
   3. Click **Pull and redeploy**, leave "Re-pull image and redeploy" off, then click **Update**.

      **Warning: "Stop this stack" and "Delete this stack" are in the same row as "Pull and redeploy". Don't click them.**
   4. Check `docker ps` on the server.

   **If every stack failed at first, restart Portainer once all six containers are up:**
   ```bash
   ssh "$HOST" docker restart portainer
   ```
   Until then Portainer doesn't poll Git, so a merge to `main` doesn't reach the server. The nightly backup's restart at 02:30 fixes it too. The stack's page shows "Polling: 5m" either way: that's only the setting (tested on the test VM, 22 Dec 2026).

   If `portainer` itself is missing, the playbook failed earlier: read its error and run `site.yml` again.

   **If Portainer can't resolve `github.com` while Pi-hole is down** (`lookup github.com on 127.0.0.11:53: server misbehaving`; `site.yml` fails at "Create each missing stack" with HTTP 500, or reports that a redeploy request failed), Portainer is using the server's own Pi-hole for DNS. Restart it, then run `site.yml` again:
   ```bash
   ssh "$HOST" 'docker cp portainer:/etc/resolv.conf - | tar -xO | grep ExtServers'   # host(127.0.0.1) means yes
   ssh "$HOST" docker restart portainer
   ```
   Seen on the test VM on 22 Dec 2026; the restart fixed it.
2. **Copy all four archives** from one run to the server:
   ```bash
   HOST=test-homelab
   STAMP=2026-11-26_1027
   ssh "$HOST" 'mkdir -p -m 700 ~/restore'
   scp ~/homelab-backups/$HOST/*_${STAMP}.tar.gz "$HOST":restore/
   ```
3. **Restore the volumes**, each with Part 1 step 4, in this order:
   1. `dns_pihole_data` (container `pihole`): DNS comes back with your lists. **Stop the RTO timer** when `dig` answers and a blocked domain returns `0.0.0.0`.
   2. `proxy_npm_data` (container `npm`)
   3. `proxy_npm_letsencrypt` (container `npm`)
   4. `portainer_data` (container `portainer`), optional, see above

   Steps 2–4 as one loop (same command as Part 1 step 4, once per volume; it prints each container name twice):
   ```bash
   SRC='~/restore'
   for pair in proxy_npm_data:npm proxy_npm_letsencrypt:npm portainer_data:portainer; do
     VOLUME=${pair%%:*}; CONTAINER=${pair##*:}
     ssh "$HOST" "docker stop $CONTAINER && docker run --rm -v $VOLUME:/target -v $SRC:/restore:ro alpine:3.24.4 sh -c 'find /target -mindepth 1 -delete && tar -xzf /restore/${VOLUME}_${STAMP}.tar.gz -C /target' && docker start $CONTAINER"
   done
   ```
4. **Check everything:** the Week 6 and Week 7 checklists from the build guide, and every check in Part 1 step 5.
5. **Write down** in [disaster-recovery.md](disaster-recovery.md): the RTO, the stamp you restored and how old it was (the RPO in practice), and anything that didn't go as written here. Fix this runbook if a step was wrong.

## Notes

- **No archive of `dns_pihole_data`?** [pihole-lists.md](pihole-lists.md) has production's blocklists and allowed domains, and the steps to add them by hand.
- **File owners.** The archives are made and unpacked by BusyBox `tar` in an Alpine container, while Pi-hole and NPM run on other images. Owners are stored as numbers, but a user name that exists in both images with a different number could be mapped wrongly. Step 3 and step 5 compare numeric owners for that reason. If they differ, add `--numeric-owner` to the `tar` command here and in the backup script.
- **Quote the whole remote command.** `ssh` joins its arguments into one line for the server's shell, so quotes inside an unquoted command are lost: `ssh host docker ps --format '{{.Names}}'` fails with "accepts no arguments". Write `ssh host "docker ps --format '{{.Names}}'"`: double quotes around the command, single quotes inside it.
- **Pi-hole's password** comes from the stack's `PIHOLE_PASSWORD` variable, not from the restored `pihole.toml`, so the password in Vault keeps working after a restore.
- **Mixing stamps:** restoring `proxy_npm_data` from one night and `proxy_npm_letsencrypt` from another is harmless today (the second is empty), but don't make it a habit.
- **Restoring on another server** (Week 10, test → production): the same steps work, because both servers get the same volume names from Portainer. Proxy hosts and the certificate come across; Pi-hole's DHCP leases from the test VM are meaningless in production, so restore `dns_pihole_data` there only if you want its lists and settings.
