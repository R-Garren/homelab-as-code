# Week 12: Pocket News, a daily newspaper for the e-reader

**Date:** 17 Dec 2026 · **Status:** done: live on production since 17 Dec; the first unattended 04:30 build made issue No. 2 on 18 Dec, and the X4 downloaded it. On the X4, the sleep-screen cover works and the source links wrap (formatting round 1, test EPUB 2); the order of the paper and the outlet lines are still unverified. **My Day** (weather and homelab health) is on production since 18 Dec (PR #10); issue No. 3 on 19 Dec showed it on the X4 with nine OK lines. PR #11 (date-first title, no My Day line, the paper ends at the glossary) is on production since 19 Dec, and the X4 (now CrossInk 2.0.0) saves the issue as `2026-12-19 Saturday - Pocket News.epub`

## Goal

Read balanced, fact-based news instead of watching it. Every morning the server builds one EPUB from RSS feeds (a lead story and five sections, about 30 articles) and serves it over OPDS, so the Xteink X4 can download it. Source choice and neutrality matter as much as the code.

| Measure | Target | Result so far |
| --- | --- | --- |
| Paper ready | By 05:00–05:15, built at 04:30, one retry at 05:00 | A manual build on the VM took about 30 s per Calibre pass; the 04:30 run is scheduled and survives a restart |
| Articles | About 30: lead 1, Politics 9, Financial 5, Technology 5, Science 5, Play 5 | 30 in a live `plan` run on 17 Dec |
| Politics balance | Equal counts per AllSides group | 3 / 3 / 3 live; 1 / 1 / 1 when a feed was made to fail |
| Images | Grayscale baseline JPEG ≤480×800, ≤2 per article, no tiny ones | 26 images in the VM issue, every one `baseline, 1 component(s)`, none over 480×800; 25 extra and 2 tiny ones dropped |
| Fonts in the EPUB | None | None in the issue downloaded over OPDS: no font files, no `@font-face` |
| New LAN-facing ports | None | None: served through NPM's port 80 |

## Decided before starting

All in [ADR 0010](../adr/0010-pocket-news.md):

- **Feeds, chosen with ratings.** Claude proposed feeds per section and checked each one live (current items, free to read). Ad Fontes scores were read from each outlet's page; AllSides refuses automated requests, so its ratings came from allsides.com search results and are marked for a recheck by hand. I approved the list, added a **Financial** section, kept the total at 30, and asked for the order: cover, summary, Politics, Financial, Technology, Science, Play, glossary.
- **The cover is the front page.** It shows while the X4 sleeps, so it carries one lead headline, not one per section. The lead story is printed in full after the summary.
- **Free and open source.** Every source reads without an account; everything in the image is open source (Calibre GPLv3, OFL fonts, Debian's Python packages).
- **Serving: option A.** `news.home.arpa` through Nginx Proxy Manager on port 80, plain HTTP, with a Pi-hole local DNS entry. No new published port.

## What I did

### Research (17 Dec)

- **Feeds:** 87 candidate feeds tested with `curl` (68 for the first five sections, 19 for Financial), then one article from most of them fetched to look for paywalls. AP (403) and Reuters (401) have no usable public feed; The Verge is metered (`isAccessibleForFree: false`); MarketWatch articles return 401. The approved list is in `paper.yaml`, and why each one is there is in the ADR.
- **The lead feed:** BBC World's items aren't in date order, so its feed follows the editors' ranking. It goes first.
- **Building from Git in Portainer:** Portainer's FAQ page on building images from Git stacks returns 404 now, and third-party write-ups call the feature incomplete. It's chosen anyway (ADR 0010, decision 4), with a test on the VM before the merge.
- **iPhone dropped:** an iPhone reader (Safari, and Readest over OPDS) was researched, then dropped on 17 Dec to focus on the X4 alone.

### The stack (`stacks/news/`)

- `Dockerfile`: Debian 13 slim by digest, Calibre 9.20.0 from the official tarball checked with `sha512sum -c`, Debian's `python3-yaml`, `-pil`, `-feedparser` and `-lxml`, and `tini`. Runs as uid 10001.
- `compose.yaml`: `build: .` with `pull_policy: build`, the `news_library` volume, only the `proxy` network, read-only root, `cap_drop: ALL`, a healthcheck on `/opds`.
- `paper.yaml`: name, edition line, schedule, skip patterns, the lead feeds and the sections with their feeds and ratings.
- `app/build.py`: `check`, `plan`, `build` and `verify`. `app/pocket_news.recipe`: the Calibre recipe. `app/scheduler.py`: runs `calibre-server` and the 04:30/05:00 builds.
- `style.css` and `fonts/` (UnifrakturMaguntia and Source Serif 4, both OFL, with their licenses). The fonts only draw the cover and banners; none goes into the EPUB.

### On the test VM (17 Dec)

`site.yml` with `-e portainer_stacks_git_ref=refs/heads/week-12` created the `news` stack, and Portainer built the image from the branch. A later push was picked up, rebuilt and redeployed by Portainer on its own in about 3 minutes, so `build:` in a Git stack works on Portainer CE 2.45.4. The manual build put `Pocket News — Thursday, 17 December 2026` in the library as issue 1, and from the desktop, through the VM's NPM, the OPDS catalog listed it under "By Newest" and downloaded it (`application/epub+zip`, 599 KB).

### Production rollout (17 Dec, evening)

Decided on the evening of 17 Dec: merge and roll out to production tonight, then test the X4 against production instead of the test VM. The first unattended 04:30 firing is checked on production on 18 Dec, not on the VM.

- **Merge:** PR #7 squash-merged to `main` as `c8d6400`. Portainer's Git poll then redeployed `dns`, `proxy` and `vpn` (each "Updated" 22:30:40–43). Only Pi-hole restarted, and it came back healthy; `npm`, `unbound` and `wireguard` didn't restart.
- **`site.yml`, first run:** Docker was 29.10.1. `base : Update apt cache and upgrade all packages` moved it to 29.10.2, and `portainer_stacks : Create each missing stack` then failed with HTTP 500 on `news` (the other three stacks were skipped as existing). Recap `ok=52 changed=1 failed=1`: the Portainer socket gap, now seen on production.
- **`docker restart portainer`,** then **`site.yml`, second run:** the apt task `ok`, "Create each missing stack" changed one item (`news`). Recap `ok=59 changed=1 failed=0`. Docker stayed at 29.10.2.
- **The `news` stack:** created in Portainer at 22:39:17. Portainer built `homelab/pocket-news:1.0.0` in the background (Calibre's checksum `OK`, layer export 74 s), and logged `Volume news_library Created`, `Container news Started` and `Stack deployment successful` at 22:41. The build took about 2 minutes on the ThinkPad; the container was `Up (healthy)`.
- **DNS:** `nslookup news.home.arpa 192.168.77.10` returns `192.168.77.10`.
- **NPM:** proxy host `news.home.arpa` → `http://news:8080`, added by hand at 22:44:59; NPM shows it HTTP Only, Public, Online. `curl --resolve news.home.arpa:80:192.168.77.10 http://news.home.arpa/opds` returns the calibre OPDS catalog with "By Newest".
- **Issue No. 1, built by hand:** `scheduler.py next` gave 2026-12-18 04:30 −05:00 with the retry at 05:00. `build.py build` built "Pocket News — Thursday, 17 December 2026", issue 1, with all 27 feeds ok. One article (The Hill) failed to download on pass 1, and pass 2 chose a replacement. Result: `Pocket-News-2026-12-17.epub`, series "Pocket News" #1, 30 articles with source lines, Politics 3 / 3 / 3, 26 images (cover 480×800), no fonts; `done: … 30 articles, 0 failed feed(s), 17 skipped`. Post-processing: 17 images kept, 2 small and 25 extra dropped, 0 unreadable, 5 pages moved. `calibredb list`: id 1, series_index 1.0.
- **Read-only checks afterwards:** `build.py verify` on the production EPUB passes (26 images, all `baseline, 1 component(s)`, ≤480×800; no fonts; Politics 3 / 3 / 3). `docker logs news` shows no errors. `state.json` records `last_issue: 1`, `last_success: 2026-12-17`, no failed feeds.
- **The X4:** the issue loaded on the X4. The order of the paper and the banners, the outlet lines and source links, and the cover on the sleep screen are unverified so far.

### First unattended issue (18 Dec, morning)

Read-only checks on production over SSH.

- **Reboot:** none this morning (`uptime -s` 2026-12-11 04:02:17). The first 04:00 automatic reboot happened on 11 Dec: the previous boot's journal has logind announcing "The system will reboot at Fri 2026-12-11 04:00:00 EST" from 03:50, and it ended at 04:00:33.
- **`news`:** `Up 10 hours (healthy)`, restart count 0.
- **The 04:30 run:** `starting the build` at 04:30:00, all 27 feeds ok (The Hill and Kotaku included), one Calibre pass, so no article failed and none was replaced. `done: Pocket News — Friday, 18 December 2026, 30 articles, 0 failed feed(s), 17 skipped` at 04:30:22. At 05:00: "today's paper is already in the library; no retry needed".
- **Library:** `calibredb list` (through the content server, `--with-library http://localhost:8080`) shows id 2, "Pocket News — Friday, 18 December 2026", series_index 2.0, next to id 1. `state.json`: `last_issue: 2`, `last_success: 2026-12-18`, `last_result: "ok: 30 articles"`, no failed feeds.
- **`build.py verify`** on No. 2's EPUB in the library: every check passed (series #2, 30 articles with source lines, Politics 3 / 3 / 3, 26 images all `baseline, 1 component(s)`, cover 480×800, no fonts).
- **Backup:** the timer's last run was 02:30:08, and the service logged `Backup finished: 2026-12-18_0230`. The `news` container had been running since 22:41 the night before.
- **The X4:** No. 2 showed up, and I downloaded it.

### Wiring

- `news` added to `portainer_stacks_list` in both inventories.
- `news.home.arpa` added to Pi-hole's `FTLCONF_dns_hosts` in `stacks/dns/compose.yaml`. Merging it restarts Pi-hole: a few seconds without DNS.
- Not backed up: `backup_volumes` is unchanged.
- Docs: ADR 0010, the [Pocket News runbook](../runbooks/pocket-news.md), the security baseline, getting started and the README.

### Formatting round 1 (18 Dec, branch `news-formatting`)

After reading No. 2 on the X4. The sleep-screen cover and the nested chapters stay exactly as they are; no feed, section or `max_articles` changes.

**The look:**

- **Today's Reading:** each headline with its outlet in small caps; only the lead keeps its description; no ratings, no `<h1>` (the banner has the title), no links. It lists only the articles in the book, and its count matches.
- **The blank page before the front page** was Calibre's `titlepage.xhtml`: the cover inside an `<svg>`, which the X4 can't draw, first in the spine and absent from the TOC (so the X4 called it "Unnamed"). It's now last, with `linear="no"`; the cover stays in the OPF metadata and the guide.
- **Decks:** the feed's description in italics under the headline, unless it's empty or repeats the first paragraph.
- **End mark:** `###` after each article. CrossInk's built-in reading fonts (Bitter, Lexend Deca) leave out the Geometric Shapes block, so no ■, and neither has ∎.
- **Section pages:** Calibre's heading under the banner is gone; the article list stays.
- **Source links wrap:** CrossInk breaks lines only at spaces, dashes and CJK boundaries (U+200B and `<wbr>` don't break), so the link's visible text gets a plain space after each run of `/ - . ?`. The href is the text with the spaces removed.

**The rules:**

- **Balance after the last pass:** an uneven Politics (say 3/2/3) is trimmed to the smallest group (2/2/2) from the bottom of the larger groups; the trimmed articles leave the book, the front page and the glossary, and the log says why. If a group has none at all, Politics prints as it is with an italic note under it on the front page.
- **The paper always publishes.** `verify` has two groups. X4-safety checks (a readable EPUB, baseline grayscale JPEGs no larger than 480×800, no fonts) are repaired first (the bad image or font is dropped) and stop the build only if one survives. Content checks (skip patterns, balance, counts, the front page and glossary against the book, empty sections, the layout) are warnings in the log.
- **The glossary** counts only the articles in the book.
- **The build log** keeps Calibre's traceback for each failed article, so a refused page (HTTP 403 in `pn_download`) can be told from a recipe error (`pn_article`).

**Testing:**

- **Test EPUB 1** (test VM, one-off container from a throwaway image; the `news` stack untouched): `verify` passed with 29 articles; every Kotaku article failed to download (3 passes in a row).
- **A/B with `main`'s image** (`homelab/pocket-news:1.0.0`, same VM): Kotaku failed there too. Kotaku failed from the VM today with main's image as well, cause unverified (possibly rate limiting after repeated test runs); it worked on prod at 04:30 today. The same run lost a Hill article on pass 3, which left Politics 3/2/3, and the old `verify` refused the whole paper: the reason for the balance and always-publish rules.
- **On the X4, test EPUB 1 (as I reported it):** the front page is good; the `###` end mark looks good; images load; the section name appeared twice on section pages; some source links got cut off at the right edge.
- **Test EPUB 2** (30 articles in one pass, Politics 3/3/3, 24 decks; `verify` passed). **On the X4 (as I reported it):** the repeated section titles are gone, the italic decks look good, the source links wrap, the blank page is gone, and the sleep-screen cover works.
- **The balance, always-publish and glossary changes** were tested locally with made-up failures (3/2/3 → 2/2/2, a group at 0 printed with its note, a bad image and a font repaired, a broken page still stopping the build) and with the new `verify` on both test EPUBs. No new VM build: they change nothing on a normal day. Their first real run is a morning with a failed download, unverified so far.

### My Day (18 Dec, branch `news-my-day`)

A short page right after Today's Reading, with a "MY DAY" banner: the local weather and the homelab's health, about a page ([ADR 0011](../adr/0011-homelab-status-file.md), [runbook](../runbooks/pocket-news.md#my-day)). The cover is unchanged; Today's Reading gets one bold line.

**Weather:**

- **Source:** the National Weather Service API (`api.weather.gov`), checked against its docs on 18 Dec. The point lookup for the town center (35.88, -84.51) gives office **MRX**, grid **50,46**, zone TNZ067, "Kingston, TN, 0 m away".
- **On the page:** Today (high), Tonight (low), one line for tomorrow, each with the short forecast and the chance of rain or snow; active alert headlines, or "No active alerts."
- **Never in the way:** 5 s per request, 10 s overall; then "Weather unavailable this morning" and a log warning. `paper.yaml` holds only the town and 2-decimal coordinates; `check` refuses more.

**Homelab health:**

- **New role `homelab_status`:** a standard-library Python script and a systemd timer at 04:20 (`Persistent=true`) write `/opt/homelab/status/status.json` as root. The `news` stack mounts the folder read-only at `/status`. The container gets no Docker socket, no Pi-hole password and no other secret.
- **Nine areas,** one line each, OK or CHECK, details only under a CHECK: containers, last boot, updates and pending reboot, disk, last night's backup, failed units, Pi-hole over 24 h, WireGuard handshakes by name, and the certificate's days left.
- **Pi-hole without a password:** read from Pi-hole v6's source; `pihole-FTL sqlite3 -readonly` on FTL's long-term database, counting the statuses FTL's `is_blocked()` counts.
- **The certificate** is what NPM actually serves on 443 for `npm.home.arpa`. Prod's NPM presents `CN = npm.home.arpa`, issued by `Homelab Root CA`, until 23 Dec 2027 (a read-only handshake from WSL, 18 Dec). The VM's NPM has no HTTPS hosts, so the test inventory turns the check off (`homelab_status_cert_host: ""`) and My Day leaves that line out.
- **Hardening:** `ProtectSystem=full`, `PrivateTmp=yes`, `NoNewPrivileges=yes`. No check broke under them, so all three stay.
- **Missing, old (over 2 h) or broken file:** "Homelab status unavailable" and a log warning; the paper goes on.

**Prod rollout: 18 Dec, the same day as the formatting merge.** My decision: a conscious exception to "one server change per day", so My Day is in the 19 Dec paper. The order is in the [runbook](../runbooks/pocket-news.md#rolling-it-out-to-production); Docker's version is recorded before and after `site.yml`, because an upgrade brings back the Portainer socket gap.

**Symbols:** checked with a small stdlib `cmap` reader against CrossInk's Bitter and Lexend Deca TTFs and its font ranges. `° · – — ’ … %` pass; `→ ↑ ↓` are missing from Lexend Deca; ■ and ∎ fail again. The page uses only `°` and `·`, and the words OK and CHECK.

**Testing:**

- **Locally** (scratchpad, not in the repo): the weather against NWS replies saved on 18 Dec and made-up failures (an "Overnight" first period, °C values, an evening build, alerts down alone, HTTP 500, connection refused, bad JSON, a slow NWS stopped at the limit); the status script with faked commands (a partial or failed backup, an unreadable journal, an unknown WireGuard key, one check failing while the rest are written); the paper with all-OK, all-bad, stale, missing, broken and wrong-schema files; and a check that no two My Day CSS rules come out identical.
- **Test EPUB myday-1** (test VM, one-off container, the `news` stack untouched): weather only. The first build passed `verify` but showed Calibre merging two My Day classes into summary classes (see What broke, 12); fixed and rebuilt: My Day page 2, weather shown, every check passed. **On the X4 (as I reported it):** "The My Day Page works and looks good, it has the three weather postings and it says No active alerts".
- **`site.yml` on the test VM** (stacks on `main`, no `-e`): first run `ok=66 changed=8 failed=0`, all in `homelab_status`; second run `ok=63 changed=0`; a third run applied the test inventory's empty certificate host (`changed=3`). The timer is enabled with its next run at 04:20; the handler's run exited 0; `status.json` is `0644 root:root` with all nine sections. journald keeps logs across reboots, `wg` is in the vpn image, `apt-check` is installed, and FTL's shell takes `-readonly`.
- **Test EPUB myday-2** (the status folder mounted read-only): 29 articles (five article pages failed across the three passes; outlets unverified), Politics 3/3/3, My Day page 2 with the weather and 8 status lines, 2 CHECKs, both real: a pending reboot (dbus, libc6, linux-base, linux-image) and a WireGuard peer that isn't in the inventory (open items). `verify` passed. **On the X4 (as I reported it):** "It looks good on the X4."
- **Read-only check:** the test VM's four stacks track `refs/heads/main` (Open items, test VM cleanup).

### Issue No. 3: the first unattended issue with My Day (19 Dec, morning)

The first real paper with formatting round 1 and My Day. Read-only checks on production over SSH (one call), then my X4 report.

- **Reboot:** none this morning (`uptime -s` 2026-12-11 04:02:17); `status.json` shows no reboot pending, so none was due.
- **Status job:** the timer's first scheduled run started 04:20:08 and ended 04:20:10, `Result=success`, exit 0. Journal: `status.json written: 9 of 9 checks`. Next run Sun 20 Dec 04:20.
- **`status.json`:** no section has an `error`, and no value would show CHECK: 6 of 6 containers running with 0 restarts; 0 updates pending, no reboot pending; `/` 6.6 % used; the 02:30 backup `ok`, 4 of 4 archives; 0 failed units; Pi-hole 72,217 queries, 36.0 % blocked; WireGuard `unknown_peers: 0`; certificate 369 days (to 2027-12-23).
- **The 04:30 run:** weather `3 forecast line(s), alerts: 0`; `homelab status from 2026-12-19T04:20:08-05:00: all OK`. Three article pages failed: on pass 1 an NPR Planet Money article and a Kotaku article, on pass 2 another Kotaku article; replacements were chosen each time. Nothing was trimmed (`articles_trimmed: 0`, no `balance:` line), and the log has no `VERIFY`, `X4-SAFETY` or `repair:` line. `My Day: page 2, weather shown, homelab shown, 0 CHECK`. `done: Pocket News — Saturday, 19 December 2026, 30 articles, 0 failed feed(s), 13 skipped`, exit 0. At 05:00: "today's paper is already in the library; no retry needed".
- **Library:** `calibredb list` shows id 4, "Pocket News — Saturday, 19 December 2026", series_index 3.0, added 04:30:50, next to ids 1 and 3. No. 2 is now id 3 (added 18 Dec 11:37; it was id 2 that morning), so it was added again after the morning build; why is unverified.
- **On the X4 (as I reported it):** My Day showed the weather, which looked good, and all nine homelab lines said OK. "This page looks good."
- **What looked wrong on the X4 (as I reported it):**
  1. Today's Reading has an extra "My Day: …" line that should go.
  2. After the glossary come a few mostly blank pages with footnote-like text. The paper should end with the last page of the glossary.
  3. The biggest one: the file name. The X4 shows only the first few words of a name, and every issue starts with "Pocket News - Pocket News", so the newest can't be told apart.
- **Unverified:** the rest of the paper (front page, sections, decks, end marks, source links, images, the sleep-screen cover); I made no separate notes on it.

### Fixes after No. 3 (19 Dec, branch `news-week13-checks`)

The three problems from my X4 report, one commit each.

- **a) The title is the date:** `2026-12-19 Saturday`; author, publisher and series stay "Pocket News". CrossInk builds the download name itself as `title + " - " + author` (read in `uxjulia/CrossInk`'s source), so with the X4's OPDS Filename on "Title - Author" an issue saves as `2026-12-19 Saturday - Pocket News.epub`. CrossInk 1.4.0.1 has no "use server filename" option (2.0.0 adds "Use Server Filename"; it stays OFF, below). A `--force` rebuild also matches the same day's old-style title, so the switch-over day keeps its number (tested locally: No. 3 stays No. 3).
- **b) No "My Day: …" line** on Today's Reading; My Day keeps its banner and chapter.
- **c) The paper ends with the glossary.** The pages after it were Calibre's master index, the one-entry menus (Today's Reading, My Day, Lead Story, Glossary) and its SVG title page, parked with `linear="no"`; CrossInk's source never reads `linear`, so it showed them. They're now removed from the book, along with guide references to missing files (Calibre's masthead). The cover stays in `<meta name="cover">`. `verify` warns if the last page isn't the glossary or any page has `linear="no"`.
- **Testing:** locally on a copy of No. 3 (6 pages removed, `verify` clean) and one test build on the VM (throwaway image, `--no-library --out`, status folder read-only, the `news` stack untouched): 30 articles, `pages_removed: 6`, `verify` passed. Weather timed out from the VM and the VM's `status.json` was 25.5 h old, so My Day printed both "unavailable" lines.
- **On the X4, the test EPUB (as I reported it):** all three look good: Today's Reading without the My Day line, the paper ending at the glossary, and the sleep-screen cover.
- ~~**Unverified until after the merge:** the file name, on an OPDS download with "Title - Author".~~ **Checked 19 Dec** after the merge (below).

### After the merge of PR #11 (19 Dec, afternoon)

All as I reported it; nothing here was rechecked from the repo side.

- **Merged:** PR #11 (`b700d95`) at about 12:40, and Portainer redeployed `news`.
- **Today's issue rebuilt** with `build.py build --force`: it replaced the old-style No. 3, kept number 3, and has the new title `2026-12-19 Saturday`.
- **The X4's OPDS setting:** OPDS Servers → Pocket News → Filename is now "Title - Author".
- **The file name is confirmed:** today's issue, downloaded through OPDS, saved as `2026-12-19 Saturday - Pocket News.epub`. The My Day line on Today's Reading and the pages after the glossary are gone. In my words: "the paper is perfect."
- **X4 firmware: CrossInk 1.4.0.1-tiny → 2.0.0** (stable), at about 13:00.
  - The device's own "Check for Updates" said "Update Failed", so it went on by the SD card route: Inky's download option for the X4 (`firmware-….bin`), uploaded through the X4's web File Manager, then Settings → System → SD Card Firmware Update. The steps are in the [Pocket News runbook](../runbooks/pocket-news.md#updating-the-firmware).
  - The paper renders slightly differently (most likely the newer renderer). It looks good; no changes wanted for now.
  - The OPDS browser is now under File Transfer.
  - The new per-server option **"Use Server Filename" is OFF** (confirmed 19 Dec). On, it would save calibre-server's name instead of the date-first one.
  - Reader settings: Embedded Style on, Paragraph Alignment Left, Force Paragraph Indents off, Alegreya 10 pt, finished books move to the Read folder, Long-press Action = Chapter Skip.
  - Unverified: whether the download above was before or after the update, and Alegreya's coverage of the paper's symbols (the font checks used Bitter and Lexend Deca).
- **The test VM's 09:35 status run** ended with SIGTERM because I shut the VM down; the VM isn't on all the time. Closed, no investigation needed.

## Checks

- [x] `ansible-lint` (production profile): 0 failures, 0 warnings
- [x] `build.py check`: paper.yaml OK, 5 sections, 27 feeds, up to 30 articles
- [x] Live `plan`: 30 articles, Politics 3/3/3, 17 opinion/analysis/video/deals items skipped, 1 failed feed (Mashable, 403) skipped without stopping the plan; Mashable then replaced by Kotaku
- [x] Failure test with fake feeds: three feeds down, opinion, `Analysis:` and sponsored items skipped, Politics cut to 1/1/1 to stay equal
- [x] Post-processing and `verify` on a test EPUB: every image baseline, 1 component, ≤480×800; 1×1 and third images dropped; fonts and `@font-face` removed; summary first; banners in
- [x] Scheduler: 04:30 local before and after both DST changes (08:30Z in summer, 09:30Z in winter); a restart at 04:45 still gets the 05:00 retry
- [x] The image builds in Portainer from the `week-12` branch on the test VM, and a push redeploys it
- [x] A manual build on the VM: `Pocket-News-2026-12-17.epub`, title `Pocket News — Thursday, 17 December 2026`, series `Pocket News` #1, contents Today's Reading | Lead Story | Politics | Financial | Technology | Science | Play | Glossary of Sources, 30 articles, Politics 3/3/3; `verify` passes
- [x] `http://news.home.arpa/opds` (through the VM's NPM, `curl --resolve`) lists the issue from the desktop and downloads the EPUB, which passes `verify` again on the desktop
- [x] After `docker restart news` the library is still there and the next run is 04:30 EST
- [x] The scheduler actually fires at 04:30: on production on 18 Dec, issue No. 2 built at 04:30 with no retry needed
- [x] A second `site.yml` run reports `changed=0` (`ok=57 changed=0`)
- [x] Production: `news` stack created (on the second `site.yml` run, `failed=0`), `news.home.arpa` resolves and is proxied, issue No. 1 built by hand; `verify` passes on it
- [x] On the X4 (mine), against production: issue No. 1 loaded, and No. 2 showed up and downloaded on 18 Dec
- [ ] On the X4: the order of the paper and the banners (unverified)
- [ ] On the X4: each article's outlet line (unverified); source links wrap (test EPUB 2, 18 Dec)
- [x] On the X4: the cover shown while asleep (test EPUB 2 of formatting round 1, 18 Dec)
- [x] My Day: `build.py check`, the local tests and `ansible-lint` (production, 79 files) pass; `verify` passes on both test EPUBs with My Day on page 2
- [x] `homelab_status` on the test VM: `changed=8`, then `changed=0`; timer at 04:20; `status.json` with all nine sections
- [x] On the X4 (mine): My Day with the weather (myday-1) and with the homelab's health (myday-2)
- [x] My Day on production: issue No. 3 (19 Dec), on page 2 with the weather and nine OK lines, checked on the X4 (mine)
- [x] The OPDS download name on production: `2026-12-19 Saturday - Pocket News.epub`, no My Day line on Today's Reading, the paper ends at the glossary (19 Dec, after PR #11, on the X4, mine)

## What broke and how I fixed it

1. **The image clean-up deleted the wrong thing first.** The reference scan counted the OPF manifest as a reference, so dropped images stayed in the zip. The manifest lists every file; only pages, the NCX, CSS and the OPF's guide count now.
2. **Mashable's feed returns 403** to the build's own user agent (an earlier test with a browser-like one got through). The build doesn't pretend to be a browser, so Mashable was replaced in Play by Kotaku, the tested backup (feed 200, 20 current items, full article pages).
3. **Debian already has a `news` user** (uid 9), so `useradd news` failed the first image build. The container user is `pocketnews`.
4. **`lxml.html` has no `SubElement`.** Every article download failed in the recipe; `lxml.etree.SubElement` works on HTML elements too.
5. **Calibre adds a Kindle masthead image** (600×60, colour) to news EPUBs. `verify` caught it; post-processing now drops it, and converts every non-article image whatever its size.
6. **Calibre rewrites a link to the article's own page** into a broken local path, and renames classes that have no CSS rule. The source link's address is restored from its text, and `verify` reads the AllSides rating from the byline text.
7. **One failed download failed the whole paper.** Politics was balanced before downloading, so a Center article that didn't download left 3/2/3 and `verify` refused it. The build now checks which articles reached the EPUB, chooses again without the missing ones and runs Calibre again (up to 3 passes). The next build replaced a Kotaku article this way.
8. **Kotaku's article pages refuse Calibre** (HTTP 403), though its feed works. Its articles are now replaced by the second pass each day; a better Play feed is an open question.
9. **Portainer lost the Docker socket after `site.yml` upgraded Docker** (29.10.1 → 29.10.2). Live restore kept Portainer running, but it bind-mounts the socket *file*, and the restarted daemon made a new one, so stack creation failed with HTTP 500 "Cannot connect to the Docker daemon". `docker restart portainer` fixed it. Not caused by this stack: any Docker upgrade does it (see the security baseline's known gaps).
10. **No Calibre on the control node.** Docker Desktop's WSL integration is off for this distro, and the test VM was off, so everything Calibre does (the recipe, `ebook-convert`, `calibre-server`) is first run on the VM.
11. **The socket gap again, on production.** The first prod `site.yml` run upgraded Docker to 29.10.2 and "Create each missing stack" failed with HTTP 500 on `news`. `docker restart portainer` and a second run created the stack.
12. **Calibre merges classes whose styles come out identical** (My Day, 18 Dec). `div.pn-myday { margin: 0 }` matched `div.pn-summary`, and `span.pn-myday-label { font-weight: bold }` matched `span.pn-summary-head`, so Calibre wrote the summary's class names on the My Day page and `verify` silently skipped its My Day check. Each My Day rule now differs from every other rule, a local test compares them, and `verify` warns when `paper.yaml` has `my_day` but the book has no My Day page.
13. **The dry run (`site.yml --check`) failed** in `portainer_stacks`, before reaching the new role: the admin check uses `uri`, which check mode skips. Not fixed on this branch (open items); the real run plus a second run were used instead, with the VM's checkpoint as the way back.

## Open items

- ~~**Removed peers stay live: the revoke path needs a fix before any peer is revoked on prod.**~~ **Fixed 19 Dec (PR #13), tested on the test VM, and on production since 19 Dec.** The fix, the tests and prod's read-only peer check are in the [Week 13 build log](week-13.md#a4-a-revoked-wireguard-peer-could-stay-live). Found 18 Dec on the test VM by My Day's status check (branch `news-my-day`); not fixed on that branch.
  - **Evidence:** the test inventory has `wireguard_host_peers: []`. Read with `sudo` by me on the VM: `/opt/homelab/wireguard/wg0.conf` has no `PublicKey` line, but `docker exec wireguard wg show wg0 peers` lists one peer (`1Xvgxc…S9BKgXc=`). `status.json` reports `unknown_peers: 1`. The `wireguard` container has run since 5 Dec.
  - **Likely cause (unverified):** the revoke depends on a handler (`Reload WireGuard peers`: `wg syncconf`), and `wireguard_host` doesn't flush it. Ansible drops a host's pending handlers when a later task fails, and nothing sets `force_handlers`. This morning's first `site.yml` run after the checkpoint restore changed `wg0.conf` (the "why" above), then failed at "Create each missing stack" (the socket gap). So the handler never ran, and the second run found the file already correct and notified nothing. That the checkpoint's `wg0.conf` still listed the old test peer is an inference.
  - **Prod isn't affected today:** prod has never removed a peer (as I reported it), so no revoke has run there to be lost. Its live peers against its `wg0.conf` are unverified. The risk is the next revoke: any run that removes a peer and then fails later in the play (a Docker upgrade followed by the socket gap is a known way) leaves the peer live with no sign in Ansible's output. Until it's fixed, revoke nothing on prod, or check `docker exec wireguard wg show wg0 peers` against the file afterwards.
- **Formatting changes:** round 1 done on `news-formatting` (above).
- ~~**The cover keeps a lead headline that failed:**~~ **fixed 20 Dec (Week 13, A7):** the cover is drawn again from the final article list after the last pass; a lead that failed leaves the cover with no headline ([Week 13 build log](week-13.md#a7-pocket-news-small-items)).
- **The Hill:** still watching (Week 13, A7: no failure on prod on 18, 19 or 20 Dec). One article page failed on pass 1 of the first production build, and the replacement worked. Watch it alongside Kotaku (whose pages refuse Calibre; it didn't fail that night). On 18 Dec Kotaku failed from the test VM with `main`'s image as well (cause unverified, possibly rate limiting after repeated test runs), and worked on prod at 04:30. **21 Dec on prod:** two Hill pages failed on pass 1 with HTTP 403 in `pn_download` (the site refused them) and were replaced on pass 2 ([Week 13 build log](week-13.md#a7-on-production-20-and-21-dec)).
- ~~**A Kotaku replacement** for Play~~ **decided 20 Dec (Week 13, A7): Kotaku is kept.** The evidence is in the [Week 13 build log](week-13.md#a7-pocket-news-small-items).
- ~~**Download file name**~~ **fixed 19 Dec (PR #11) and confirmed after the merge:** CrossInk builds the name itself from the OPDS title and author, so the issue title is now `2026-12-19 Saturday` and the X4's OPDS Filename setting is "Title - Author" (with "Use Server Filename" OFF on CrossInk 2.0.0). Today's issue, downloaded through OPDS, saved as `2026-12-19 Saturday - Pocket News.epub`.
- ~~**The sleep-screen cover without the title page**~~ **checked 19 Dec** on the X4 with the test EPUB: the cover still shows on the sleep screen (from `<meta name="cover">` alone).
- ~~**Remove `legacy_issue_title()`**~~ **removed 20 Dec (Week 13, A7)**, without waiting for 26 Dec (decided 19 Dec). It let a `--force` rebuild during the switch-over week replace a same-day issue that still had the old title. Now only the exact title matches, so a `build --force --date` for a day before 19 Dec would add a second issue for that day instead; nobody does that. The old-title issues (12–18 Dec) leave the 7-issue library on their own by the 25 Dec build.
- ~~**Portainer socket gap:**~~ **fixed 19 Dec (PR #15), tested on the test VM, and on production since 19 Dec.** The `portainer` role now restarts Portainer when its view of the Docker socket (device and inode) differs from the host's. The cause, the options and the tests are in the [Week 13 build log](week-13.md#a5-the-portainer-socket-gap).
- ~~**`portainer_stacks` can't run in `--check`**~~ **fixed 19 Dec on `fix-portainer-socket`:** the read-only API calls run in check mode, and a `--check --diff` against the test VM gets through the whole play ([Week 13 build log](week-13.md#a6-portainer_stacks-in---check)). The remaining `--check` blockers are recorded there.
- **Portainer 2.45.6:** a patch release on the 2.45 LTS line. Calendar upkeep, on its own day: test VM first, after reading the upstream changes.
- ~~**Test VM cleanup**~~ **done 18 Dec.**
  - **Checkpoint:** restored `10-v2.1.0-main`. That state had no `news` container and Docker 29.10.1.
  - **`site.yml` from `main`, with no `-e`:**
    - The first run upgraded Docker to 29.10.2, and "Create each missing stack" failed with HTTP 500, the socket gap again.
    - After `docker restart portainer`, the second run created `news` (`ok=58 changed=1 failed=0`), and the container came up healthy.
  - **Checked afterwards:** the VM's Pi-hole answers `news.home.arpa`, and `systemctl --failed` lists 0 units.
  - **New checkpoint:** `11-week-12-main`, taken after these checks.
  - **Deleted:** the `week-12` branch, remote and local (it was at `49eb763`; its tree was identical to `main`).
  - **Unverified:**
    - Each stack's Git ref before the restore: the VM was unreachable.
    - ~~The refs now: expected `refs/heads/main`.~~ **Checked 18 Dec:** all four stacks (dns, proxy, vpn, news) track `refs/heads/main`. Read-only, in one ssh call: `docker cp portainer:/data/portainer.db -` piped through `tar -xO` and `grep -ao 'refs/heads/[A-Za-z0-9._-]*'` found only `refs/heads/main`, and the stack records name dns, proxy, vpn and news. (`sudo` on the VM asks for a password, so the clones under `/data/compose` weren't read.)
    - A further `site.yml` run reporting `changed=0`: not run.
    - Why the first run changed `wg0.conf`.
  - **Not re-added:** the VM's NPM host for `news.home.arpa`, which the checkpoint predates. The VM doesn't serve the X4.
- **Backups:** `news_library` stays out of `backup_volumes` for now (decided 17 Dec, as ADR 0010 says); revisit another day.

## Notes for later

- Recheck the AllSides ratings on allsides.com by hand, and every rating every few months.
- Optional HTTPS for `news.home.arpa`: a `pki.yml` SAN change and a re-upload to NPM.
