# ADR 0010: Pocket News, a daily EPUB newspaper built by Calibre and served over OPDS

**Status:** Accepted · **Date:** 17 Dec 2026 · **Amended:** 18 Dec 2026 (formatting round 1: the paper always publishes, balance after the last pass)

## Context

I want to read the news instead of watching it: one short paper each morning, made of fact-reporting articles from outlets across the political spectrum, with opinion left out. I read it on an Xteink X4 (CrossInk firmware), and only there.

The X4 shapes most of the design:

- An ESP32-C3 with very little RAM and a 480×800 grayscale screen. It **can't decode progressive JPEGs**, and large or embedded fonts waste its memory.
- CrossInk has an OPDS browser (File Transfer), with servers saved under Settings → System → OPDS Servers (CrossInk 1.4.0.1; the X4 runs 2.0.0 since 19 Dec 2026, see the [runbook](../runbooks/pocket-news.md#read-it-on-the-x4)). It **won't trust my private CA**, so the catalog has to be plain HTTP.
- CrossInk shows the open book's cover while the X4 sleeps (unverified; to be checked on the device), so the cover is the paper's front page.

An iPhone reader was in the first plan and was dropped on 17 Dec 2026 to keep the project small: the X4 is the only device it's built and tested for.

## Decisions

### 1. Pipeline: feeds → selection → Calibre → post-processing → library

| Step | Done by | What it does |
| --- | --- | --- |
| Selection | `stacks/news/app/build.py` | Reads `paper.yaml`, fetches every feed, drops opinion and sponsored items, items older than 36 hours and stories already printed, then picks each section's articles (Politics balanced, below). A feed that fails is skipped and named in the summary. |
| Download | `stacks/news/app/pocket_news.recipe` (Calibre news recipe) | Downloads each chosen article, keeps the article text with Calibre's readability extractor, and adds the headline, byline (outlet, and the AllSides rating in Politics) and a closing source line with the link. |
| Book | `ebook-convert` | EPUB 2 with the title `2026-12-19 Saturday` (ISO date and weekday, since 19 Dec 2026; before that `Pocket News — Friday, 18 December 2026`), author and series `Pocket News`, series index = issue number, the generated cover, and no date stamp of its own (`timefmt = ''`). |
| Post-processing | `build.py` | Every image to a grayscale baseline JPEG no larger than 480×800; images under 100 px dropped; at most 2 per article; fonts and `@font-face` removed; Calibre's navigation bars and section headings removed; its SVG title page, master index and one-entry section menus removed from the book (CrossInk shows `linear="no"` pages, so parking them after the glossary didn't work; changed 19 Dec 2026), the cover kept in the OPF metadata; the summary first; a masthead banner at the top of each section; Politics balanced again after the last pass; the summary and glossary set to the articles in the book. |
| Verify | `build.py verify` | **X4-safety checks:** a readable EPUB, each JPEG's frame header (SOF0 = baseline, 1 component = grayscale, at most 480×800), no fonts. A failure is repaired (the image or font dropped) and checked again; only one that survives stops the build. **Content checks** (skip patterns, Politics balance, counts, the summary and glossary against the book, layout) are warnings in the log: the paper always publishes. |
| Library | `calibredb` through `calibre-server` | Adds the issue, then deletes all but the newest 7. |

Calibre is GPLv3, the fonts are OFL, and the Python libraries are Debian's packages: everything in the image is open source.

**Order of the paper:** cover (masthead, date, `Vol. I · No. N` and one lead headline) → Today's Reading (every headline with its outlet; only the lead keeps its one-line description) → the lead story → Politics → Financial → Technology → Science → Play → Glossary of Sources. Sections print in the order they're listed in `paper.yaml`. A section with no usable articles is left out; the build fails only if there are no articles at all, or the file isn't safe for the X4 even after repair.

**My Day** (added 18 Dec 2026, on branch `news-my-day`): a page between Today's Reading and the lead story, with the local weather and the homelab's health. How the health reaches the paper is [ADR 0011](0011-homelab-status-file.md).

**Changed 18 Dec 2026:** until then any failed `verify` check stopped the build. On 18 Dec a test build lost a Hill article on its last pass, Politics came out 3/2/3, and the whole paper was refused. Content checks are now warnings, and only X4-safety problems, after a repair, can stop a paper.

**30 articles:** the lead story, then Politics 9, Financial 5, Technology 5, Science 5 and Play 5.

### 2. Source selection

Feeds were proposed by Claude, checked live and approved by me on 17 Dec 2026. Each one had to: answer with current items; have articles readable without an account (no paywall or meter); and, for the lead story and Politics, have a rating I could look up.

| Where | Rule |
| --- | --- |
| Lead story (and the cover) | Outlets Ad Fontes Media rates **Reliable, Analysis/Fact Reporting** with **Middle** bias: BBC News World (43.39 / −1.27), NPR (42.67 / −4.38), Christian Science Monitor (44.23 / −2.52) and the UPI wire (45.32 / −1.11). BBC World comes first because its feed is ordered by its editors, not by time (its items aren't in date order). AP (feed 403) and Reuters (feed 401) have no usable public feed. |
| Politics | Equal article counts from the three AllSides groups: Left/Lean Left (NPR, ABC News), Center (Christian Science Monitor, The Hill), Lean Right/Right (Fox News, Washington Examiner). Within each group, the outlets with the highest Ad Fontes reliability that are free to read. |
| Financial | NPR Business, BBC Business, CBS News MoneyWatch, and the Federal Reserve's press releases (a primary source; U.S. government works are public domain). |
| Technology, Science, Play | Specialist outlets that are free to read. No rating is required; the opinion filter still applies. |

**Rating sources.** AllSides (allsides.com) rates the political lean of online news on five steps, from blind surveys and editorial reviews. Ad Fontes Media (adfontesmedia.com) scores each outlet's reliability (0–64; above 40 is fact reporting) and bias (−42 to +42) from samples rated by analysts from the left, center and right. Ad Fontes scores were read from each outlet's page on 17 Dec 2026. AllSides refuses automated page requests (HTTP 403), so its ratings were taken from allsides.com search results on the same day and are marked for a manual recheck. Every rating in `paper.yaml` carries its source URL and the date it was checked, and the glossary prints them.

**A known imbalance.** The free right-leaning outlets score about 34 on Ad Fontes reliability ("Generally Reliable/Analysis OR Other Issues"); the other groups score 41–44. The Dispatch (Lean Right, 41.08) would close the gap, but much of it is for members only. The counts are equal; the reliability isn't, and the glossary shows it.

**What was left out:** The Verge (metered paywall), MarketWatch (articles 401), CNBC, Yahoo Finance, Investopedia, Marketplace and Fox Business (feeds blocked), USA Today (402), the Guardian (403), Axios (403), PBS NewsHour from the lead story (Ad Fontes "Skews Left"), and Reason from the right-leaning group (AllSides moved it to Center in Sept. 2024).

### 3. Neutrality rules in code

All configurable in `paper.yaml` under `skip`:

- **URL paths:** `/opinion/`, `/editorial/`, `/analysis/`, `/commentary/`, `/column/`, `/op-ed/`, `/perspective/`, `/letters/`, `/sponsored/`, `/paid-post/`, `/partner-content/`, `/brandvoice/`, plus podcasts, videos, live blogs, deals and reviews, which don't make sense on paper.
- **Feed categories:** the same words, matched against each item's `<category>`.
- **Headlines:** `Opinion:`, `Analysis:`, `Commentary:`, `Sponsored`, `Watch:`.
- **Politics balance:** `select_balanced()` takes `max_articles / 3` per group, round-robin across that group's feeds in order of Ad Fontes reliability, then cuts every group to the smallest group's count, so a failed feed can't tip the balance. Articles alternate Left, Center, Right. **After the last download pass** (amended 18 Dec), an article that still failed can leave the groups uneven: they're trimmed again to the smallest group (3/2/3 → 2/2/2, from the bottom), and the trimmed articles leave the book. If a group has no article at all, Politics prints as it is, with a note under it on the front page saying which group is missing; a paper with an honest note beats no paper.
- **Attribution:** every article starts with its outlet (and in Politics its AllSides rating) and ends with `Source: <outlet>` and the link.

### 4. Image: built by Portainer from the repo

The image needs Calibre, the scripts and `paper.yaml`. [ADR 0003](0003-ansible-owns-host-portainer-owns-apps.md) rules out relative bind mounts for Git stacks, and its pattern for app files is Ansible writing them to `/opt/homelab/<stack>/`. Here the files *are* the app, so they go into the image instead, with `build: .` in `stacks/news/compose.yaml`. Compose sends the build context from Portainer's copy of the repo to the Docker daemon, so the relative path problem with bind mounts doesn't apply.

| Option | Why not (or why) |
| --- | --- |
| **A. `build:` in the Git stack** | Keeps everything in Git and in Portainer (ADR 0003). **To confirm on the test VM:** Portainer's FAQ page on building from Git stacks now returns 404, and third-party write-ups describe the feature as incomplete. `pull_policy: build` makes every deploy rebuild, so a `paper.yaml` change reaches the image (Docker's layer cache keeps that quick). |
| B. A pre-built image on a registry | Needs a CI workflow to build and push it. `.github/` is out of scope for this change. The fallback if A fails. |
| C. Ansible copies the files to `/opt/homelab/news/` | Works, but the build script, recipe and fonts would live outside the stack, and changing the paper would need a playbook run instead of a push. |

The base is `debian:trixie-20261123-slim` pinned by digest; Calibre 9.20.0 is the official Linux build, pinned by version and checked against the SHA-512 Calibre publishes. The container runs as an unprivileged user (uid 10001) with a read-only root filesystem, `/tmp` as tmpfs, no capabilities and `no-new-privileges`.

### 5. One container: `calibre-server` and the scheduler

`scheduler.py` starts `calibre-server` and then sleeps until the next slot. `calibredb` adds and deletes books **through** the running server (`--with-library http://127.0.0.1:8080/#library`), so the server never works from a stale database. `--enable-local-write` lets only connections from inside the container change the library; everything else, NPM included, is read-only. There is no login: the OPDS catalog and the web reader are open to the LAN (and to a phone on the WireGuard tunnel, though no phone is set up to read it).

**Schedule:** 04:30 America/New_York, and at 05:00 a second try if the first didn't produce today's issue. Times are wall-clock times computed with `zoneinfo`, so they stay at 04:30 local across daylight-saving changes (which happen at 02:00 and never skip or repeat 04:30). Nothing is held in memory: after a restart the next slot is worked out again, and the 05:00 slot checks the library's state file. A build is stopped after 25 minutes so it can't run into the retry: the scheduler stops its whole process group (`ebook-convert` included) and deletes its work folder. Inside that limit the build keeps its own time (since Week 13, A7): each Calibre pass may take 10 minutes, no pass starts with under 2 minutes left, passes end 3 minutes before the limit, and a later pass that runs out of time leaves the previous pass's book to publish. The 04:00 automatic reboot and the 02:30 backup both finish well before 04:30.

### 6. Serving: `news.home.arpa` through Nginx Proxy Manager on port 80

| Option | Chosen? |
| --- | --- |
| **A. NPM proxy host `news.home.arpa` → `http://news:8080`, no Force SSL; Pi-hole local DNS entry** | **Yes.** No new published port: the container is only on the `proxy` network. Port 80 already reaches the LAN; it now serves one plain-HTTP site instead of only redirecting. |
| B. Publish a port (say 8083) from the container | A second LAN-facing port that bypasses UFW (see the [security baseline](../security-baseline.md#docker-bypasses-ufw)), for no gain. |

NPM's proxy hosts are clicked in, not coded (ADR 0005), so the host is added by hand and is restored from NPM's nightly backup. The name comes from Pi-hole's `FTLCONF_dns_hosts` in `stacks/dns/compose.yaml`. **HTTPS is optional and not set up:** the same proxy host could also answer on 443 if the server certificate gained `news.home.arpa` (a `pki.yml` change and a re-upload), but the X4, the only reader, needs HTTP anyway.

### 7. Not backed up

The `news_library` volume holds the last 7 issues and nothing else. Every issue can be rebuilt from the feeds while they last, and a lost library is back to a full paper the next morning, so it isn't in `backup_volumes` and the backup doesn't stop the container. The issue numbers restart at 1 if the volume is lost.

## Consequences

- One more container on the Celeron, idle except for a few minutes each morning. The build is gentle on the sites: 3 downloads at a time, about 30 articles a day.
- A push to `main` that changes `stacks/news/` rebuilds the image within 5 minutes and restarts `news`. The next morning's paper uses it. A content problem is a warning in the log, not a missing paper; only a file the X4 can't safely open, after repair, keeps an issue out of the library, and then yesterday's issue stays.
- The opinion filter is a list of patterns, so it can miss an opinion piece with a plain URL and no category. Missed patterns go into `paper.yaml`.
- Ratings go stale. They're dated in `paper.yaml` and the glossary; recheck them every few months.
- The X4 download and CrossInk's sleep cover are tested by me on the device.
