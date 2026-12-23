# Runbook: Pi-hole's lists

Which blocklists and allowed domains production's Pi-hole uses, what the allowed domains cost, and how to put everything back by hand.

**Lists read from production: 22 Dec 2026, 12:19.**

**Update this page, the date included, whenever a list or domain changes in Pi-hole.** Nothing applies these lists from Git: they live only in the `dns_pihole_data` volume (`gravity.db`) and its [nightly backups](restore.md).

| | |
|---|---|
| **Tested** | The [read-only command](#read-the-lists-read-only), on production, 22 Dec 2026 |
| **Untested** | [Putting the lists back by hand](#put-the-lists-back-by-hand). The menu names come from the source of Pi-hole's web interface v6.6.1; v6.6.2, the version in the `2026.12.0` image, didn't change them |

## Blocklists

| On | Comment in Pi-hole | Address |
|---|---|---|
| Yes | Hagezi Tif | `https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/tif.txt` |
| Yes | Hagezi Pro | `https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/pro.txt` |
| Yes | Steven Black | `https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts` |
| Yes | Adaway | `https://adaway.org/hosts.txt` |
| Yes | Easylist | `https://v.firebog.net/hosts/Easylist.txt` |
| Yes | AdguardDNS | `https://v.firebog.net/hosts/AdguardDNS.txt` |
| **No** | Hagezi Pro++ | `https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/pro.plus.txt` |

**Pro++ is off because of Paramount+.** It was turned off, and Pro turned back on, around 13–14 Dec 2026. The exact date is unverified.

## Allowed domains

All enabled, all for Paramount+.

Exact:

```text
cbsinteractive.data.adobedc.net
saa.paramountplus.com
imasdk.googleapis.com
pubads.g.doubleclick.net
tags.tiqcdn.com
conduit.redfast.com
```

Regex:

```text
(^|\.)cws\.conviva\.com$
```

There are no denied domains.

Pro alone doesn't replace these entries. On 22 Dec 2026, each of the seven was on at least one of the six enabled lists, and Pro itself covered `cbsinteractive.data.adobedc.net`, `conviva.com` and `g.doubleclick.net` with their subdomains.

## The trade-off

- **An allowed domain overrides every blocklist, Hagezi Tif included.** Tif is the list against malware and phishing. Pi-hole checks allowed domains before any list ([Pi-hole's priorities](https://docs.pi-hole.net/database/domain-database/#priorities)), so if one of these domains is ever added to Tif, Pi-hole still answers for it.
- **Two of them are ad domains.** `pubads.g.doubleclick.net` and `imasdk.googleapis.com` belong to Google's ad services. They're allowed for every device, in every app and on every site, not only for Paramount+, so some ads elsewhere can get through.
- **Possible later step:** a Pi-hole group could limit the allowed domains to the devices that play Paramount+. Not set up.

Allow as little as possible: one exact domain rather than a wildcard, with a comment that says why.

## Read the lists (read-only)

From WSL. Tested on production, 22 Dec 2026, 12:19:

```bash
ssh homelab-prod 'docker exec pihole pihole-FTL sqlite3 -readonly /etc/pihole/gravity.db "select enabled, address, comment from adlist; select type, enabled, domain, comment from domainlist;"'
```

The columns are separated by `|`:

- **Lists first:** enabled (`1` on, `0` off), address, comment.
- **Then the domains:** type, enabled, domain, comment.

| Type | Meaning |
|---|---|
| `0` | Exact allow |
| `1` | Exact deny |
| `2` | Regex allow |
| `3` | Regex deny |

## Put the lists back by hand

**Only if there's no backup.** An archive of `dns_pihole_data` brings back the lists, the domains and the settings together: use the [restore runbook](restore.md#part-1-restore-one-volume).

**These steps are untested.** They assume `site.yml` has run and `pihole` is up.

1. **Open Pi-hole:** `https://pihole.home.arpa/admin/`. If Nginx Proxy Manager isn't set up yet, open a tunnel, leave it running, and use `http://localhost:8081/admin/`:
   ```bash
   ssh -N -L 8081:127.0.0.1:8081 homelab-prod
   ```
2. **Lists:** under **Group Management → Lists**, paste one address from [Blocklists](#blocklists), type its comment, and click **Add blocklist**. Do the same for the other enabled lists. A new Pi-hole may already have Steven Black's. Leave Pro++ out: it's off.
3. **Exact domains:** under **Group Management → Domains**, tab **Domain**, add each one with the comment `Paramount+`. Leave "Add domain as wildcard" off. Click **Add to allowed domains**, not "Add to denied domains".
4. **The regex:** same page, tab **RegEx filter**, then **Add to allowed domains**.
5. **Download the lists:** **Tools → Update Gravity → Update**. Wait until it says it's done.
6. **Check:** run the [read-only command](#read-the-lists-read-only) and compare it with this page. Then, from WSL:
   ```bash
   dig @192.168.77.10 doubleclick.net +short            # 0.0.0.0: blocked
   dig @192.168.77.10 pubads.g.doubleclick.net +short   # a real address: allowed
   ```
   Last, play something on Paramount+.

This brings back only the lists and domains. The DHCP reservations are in the same volume and, because they hold MAC addresses, not in this repo ([ADR 0008](../adr/0008-backups.md)).
