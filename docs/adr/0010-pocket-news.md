# ADR 0010: Pocket News, a daily EPUB newspaper built by Calibre and served over OPDS

**Status:** Accepted · **Date:** 17 Dec 2026 · **Amended:** 18 Dec 2026 (formatting round 1: the paper always publishes, balance after the last pass); 21 Dec 2026 (C1: Financial and Technology refocused, Science removed, per-feed filters and windows, a memory of printed articles); 21 Dec 2026 (C2: summaries and links on Today's Reading, section pages as dividers); 26 Dec 2026 (B14: a Calibre crash doesn't lose a finished pass)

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
| Selection | `stacks/news/app/build.py` | Reads `paper.yaml`, fetches every feed, drops opinion and sponsored items, items a feed's own `filter` leaves out, items older than the feed's window (36 hours unless the feed sets its own, at most 168) and stories printed in this issue or in the last 8 days' issues, then picks each section's articles (Politics balanced, below). A feed that fails is skipped and named in the summary. |
| Download | `stacks/news/app/pocket_news.recipe` (Calibre news recipe) | Downloads each chosen article, keeps the article text with Calibre's readability extractor, and adds the headline, byline (outlet, and the AllSides rating in Politics) and a closing source line with the link. Pages come through Calibre's browser, which sends a common browser's user agent; a feed with `page_user_agent: pocket-news` (Tech Xplore, since 21 Dec 2026) has its pages fetched with the build's own `PocketNews/1.0` agent instead, because the site puts a browser check in front of browser agents but serves that one. |
| Book | `ebook-convert` | EPUB 2 with the title `2026-12-19 Saturday` (ISO date and weekday, since 19 Dec 2026; before that `Pocket News — Friday, 18 December 2026`), author and series `Pocket News`, series index = issue number, the generated cover, and no date stamp of its own (`timefmt = ''`). |
| Post-processing | `build.py` | Every image to a grayscale baseline JPEG no larger than 480×800; images under 100 px dropped; at most 2 per article; fonts and `@font-face` removed; Calibre's navigation bars and section headings removed; its SVG title page, master index and one-entry section menus removed from the book (CrossInk shows `linear="no"` pages, so parking them after the glossary didn't work; changed 19 Dec 2026), the cover kept in the OPF metadata; the summary first; a masthead banner at the top of Today's Reading, My Day, the lead story and the glossary; each section's own page replaced by a full-page divider picture (since 21 Dec 2026); Politics balanced again after the last pass; the summary and glossary set to the articles in the book; each headline on the summary made a link to its article page, matched by headline (since 21 Dec 2026). |
| Verify | `build.py verify` | **X4-safety checks:** a readable EPUB, each JPEG's frame header (SOF0 = baseline, 1 component = grayscale, at most 480×800), no fonts. A failure is repaired (the image or font dropped) and checked again; only one that survives stops the build. **Content checks** (skip patterns, Politics balance, counts, the summary and glossary against the book, layout) are warnings in the log: the paper always publishes. |
| Library | `calibredb` through `calibre-server` | Adds the issue, then deletes all but the newest 7. |

Calibre is GPLv3, the fonts are OFL, and the Python libraries are Debian's packages: everything in the image is open source.

**Order of the paper:** cover (masthead, date, `Vol. I · No. N` and one lead headline) → Today's Reading (every headline, as a link to its article, with its outlet and the feed's summary under it) → My Day → the lead story → Politics → Financial → Technology → Play → Glossary of Sources (Science removed 21 Dec 2026). Each section opens with a divider: one full-page picture. Sections print in the order they're listed in `paper.yaml`. A section with no usable articles is left out; the build fails only if there are no articles at all, or the file isn't safe for the X4 even after repair.

**Changed 21 Dec 2026 (C2): the headlines are listed once.** Until then they were listed twice: on Today's Reading (headline and outlet) and again on each section's first page (Calibre's menu, with summaries and links). Now:

- **Today's Reading** has, under each section name, every article's headline as a link to the article, its outlet, and its summary below. CrossInk 2.0.0 collects internal links per screen page (at most 16) and lists them under Footnotes, with Back returning to the page. Summaries are cut to `summary_max_chars` (160) at a sentence end, or at a word end with "…"; an article with no summary gets its headline and outlet only.
- **Section pages** are dividers: one 480×800 grayscale picture drawn by `make_divider_page` (style B, chosen 21 Dec): the masthead, the section's name in spaced bold capitals between double rules on a white band, and two pictures from `stacks/news/art/` in gray behind it (`divider_art` in `paper.yaml`; game-icons.net, CC BY 3.0, credited in `art/CREDITS.md` and at the end of the glossary). It's one image rather than text and CSS, so the reader's font size can't move anything; its class has no margins, and CrossInk fits an image without a CSS size to the page. A picture that can't be read is a warning and the divider prints without it. The page keeps its place in the reading order and its chapter entry, with the articles nested under it. A section left with no article leaves the book. A first version on 21 Dec kept only the 116-px banner at the top of the page; it was too empty.
- **Why this partly reverses 18 Dec's formatting round 1:** round 1 removed the summaries because Today's Reading ran to 9 X4 pages, and left out links because the chapter menu did that job. The limit keeps it shorter (on 21 Dec's 25 entries, 5,663 characters at 160 against 6,391 at the feeds' own 220-character cut), and links put the jump right next to the summary.
- **The links are made after Calibre,** in `postprocess_epub`, because article file names exist only then. They come from the book itself (each article page's headline), after a replaced article, a trimmed Politics or a failed last pass, so there are no dead links and no links to removed articles. `verify` checks each one.

**My Day** (added 18 Dec 2026, on branch `news-my-day`): a page between Today's Reading and the lead story, with the local weather and the homelab's health. How the health reaches the paper is [ADR 0011](0011-homelab-status-file.md).

**Changed 18 Dec 2026:** until then any failed `verify` check stopped the build. On 18 Dec a test build lost a Hill article on its last pass, Politics came out 3/2/3, and the whole paper was refused. Content checks are now warnings, and only X4-safety problems, after a repair, can stop a paper.

**30 articles:** the lead story, then Politics 9, Financial 7, Technology 8 and Play 5 (since 21 Dec 2026; until then Financial 5, Technology 5, Science 5). A section that can't be filled prints short; it's never padded with general news.

### 2. Source selection

Feeds were proposed by Claude, checked live and approved by me on 17 Dec 2026. Each one had to: answer with current items; have articles readable without an account (no paywall or meter); and, for the lead story and Politics, have a rating I could look up.

| Where | Rule |
| --- | --- |
| Lead story (and the cover) | Outlets Ad Fontes Media rates **Reliable, Analysis/Fact Reporting** with **Middle** bias: BBC News World (43.39 / −1.27), NPR (42.67 / −4.38), Christian Science Monitor (44.23 / −2.52) and the UPI wire (45.32 / −1.11). BBC World comes first because its feed is ordered by its editors, not by time (its items aren't in date order). AP (feed 403) and Reuters (feed 401) have no usable public feed. |
| Politics | Equal article counts from the three AllSides groups: Left/Lean Left (NPR, ABC News), Center (Christian Science Monitor, The Hill), Lean Right/Right (Fox News, Washington Examiner). Within each group, the outlets with the highest Ad Fontes reliability that are free to read. |
| Financial (since 21 Dec 2026) | Stocks, crypto, and policy news that moves markets (fact reporting only; the skip rules apply as everywhere). In order, with each feed's cap: ABC News Business, AP's wire stories, **2**, keeping only market headlines (`stock indexes fared`, `Wall Street`, `stock market`, `stocks`); Decrypt **1** (its AI stories left out); Cointelegraph **1**; BBC Business **3**; the Federal Reserve's press releases **1** (a primary source; U.S. government works are public domain). At most two crypto stories a day. A full day is ABC 2, Decrypt 1, Cointelegraph 1, BBC 2, Fed 1; on weekends and holidays, with no market story or Fed release, it's BBC 3 and crypto 2. ABC News reuses its Politics ratings. Decrypt and Cointelegraph are crypto trade press covering their own industry; no AllSides or Ad Fontes rating was found (searched 21 Dec 2026), and the glossary says so. Until 21 Dec: NPR Business, BBC Business, CBS News MoneyWatch and the Fed, which read like more Politics. |
| Technology (since 21 Dec 2026) | Security, AI and new products: a full day is 3, 3 and 2. In order, with caps: Help Net Security **2** (vendor press releases, book reviews, the weekly round-ups and job lists left out); The Hacker News **1** (vendor advice posts, predictions, webinars and its own round-ups left out, by headline: the feed has no categories); New Atlas Technology **2** (reviews left out); MIT News AI **1** (96-hour window; startup profiles left out; its own news office, and the glossary says so); Tech Xplore machine learning and AI **2** (policy, business and security stories left out, so its slots stay AI); IEEE Spectrum AI **1** (96-hour window; policy stories left out by category and headline). Until 21 Dec: Ars Technica, TechCrunch, IEEE Spectrum, Engadget and Wired, general feeds that read like more Politics. |
| Play | Specialist outlets that are free to read. No rating is required; the opinion filter still applies. |
| Science | Removed 21 Dec 2026 (NASA, Quanta Magazine, Ars Technica Science, BBC Science). |

**Rating sources.** AllSides (allsides.com) rates the political lean of online news on five steps, from blind surveys and editorial reviews. Ad Fontes Media (adfontesmedia.com) scores each outlet's reliability (0–64; above 40 is fact reporting) and bias (−42 to +42) from samples rated by analysts from the left, center and right. Ad Fontes scores were read from each outlet's page on 17 Dec 2026. AllSides refuses automated page requests (HTTP 403), so its ratings were taken from allsides.com search results on the same day and are marked for a manual recheck. Every rating in `paper.yaml` carries its source URL and the date it was checked, and the glossary prints them.

**A known imbalance.** The free right-leaning outlets score about 34 on Ad Fontes reliability ("Generally Reliable/Analysis OR Other Issues"); the other groups score 41–44. The Dispatch (Lean Right, 41.08) would close the gap, but much of it is for members only. The counts are equal; the reliability isn't, and the glossary shows it.

**What was left out (21 Dec 2026, for Financial and Technology):** NPR Business and CBS News MoneyWatch (general policy news); CNBC's markets feed (mostly stock picks, some of it CNBC Pro); CoinDesk; Sherwood News (its feed stopped in August); The Decoder (refuses automated requests); TechCrunch's AI feed (mostly business, policy and celebrity items); BleepingComputer (its article pages put a browser check in front of browser user agents); SecurityWeek and Dark Reading (article pages 403); The Register's security feed (nothing new over a weekend); IEEE Spectrum Robotics (its recent items were mostly the Video Friday round-up).

**What was left out (17 Dec 2026):** The Verge (metered paywall), MarketWatch (articles 401), CNBC, Yahoo Finance, Investopedia, Marketplace and Fox Business (feeds blocked), USA Today (402), the Guardian (403), Axios (403), PBS NewsHour from the lead story (Ad Fontes "Skews Left"), and Reason from the right-leaning group (AllSides moved it to Center in Sept. 2024).

### 3. Neutrality rules in code

All configurable in `paper.yaml` under `skip`:

- **URL paths:** `/opinion/`, `/editorial/`, `/analysis/`, `/commentary/`, `/column/`, `/op-ed/`, `/perspective/`, `/letters/`, `/sponsored/`, `/paid-post/`, `/partner-content/`, `/brandvoice/`, plus podcasts, videos, live blogs, deals and reviews, which don't make sense on paper.
- **Feed categories:** the same words, matched against each item's `<category>`.
- **Headlines:** `Opinion:`, `Analysis:`, `Commentary:`, `Sponsored`, `Watch:`.
- **Politics balance:** `select_balanced()` takes `max_articles / 3` per group, round-robin across that group's feeds in order of Ad Fontes reliability, then cuts every group to the smallest group's count, so a failed feed can't tip the balance. Articles alternate Left, Center, Right. **After the last download pass** (amended 18 Dec), an article that still failed can leave the groups uneven: they're trimmed again to the smallest group (3/2/3 → 2/2/2, from the bottom), and the trimmed articles leave the book. If a group has no article at all, Politics prints as it is, with a note under it on the front page saying which group is missing; a paper with an honest note beats no paper.
- **Per-feed filters** (added 21 Dec 2026): a feed in `paper.yaml` can add a `filter` on top of the skip rules: `keep_titles` (only headlines that match), `skip_titles` (regular expressions, case ignored) and `skip_categories` (an exact category, case ignored). `build.py check` validates them, and `plan` lists every item left out with the reason. A feed can also set its own `max_age_hours` (at most 168).
- **No story twice** (added 21 Dec 2026): `state.json` keeps the addresses and headline keys of the last 8 days' issues, the lead included (8 days outlasts the longest window, a week). A build leaves out what an earlier day printed, but not its own day's articles, so `build --force` rebuilds an issue as it was. Only a successful library build writes it; a `--no-library` test build reads it and writes nothing. With it, the lead moves to the next story when the editors' top story is unchanged from yesterday.
- **Feed times are UTC** (fixed 21 Dec 2026): feedparser gives UTC times, and they were read as local time in the New York container, so every article looked 5 hours newer (4 in summer) and the 36-hour window was really 41.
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

**Schedule:** 04:30 America/New_York, and at 05:00 a second try if the first didn't produce today's issue. Times are wall-clock times computed with `zoneinfo`, so they stay at 04:30 local across daylight-saving changes (which happen at 02:00 and never skip or repeat 04:30). Nothing is held in memory: after a restart the next slot is worked out again, and the 05:00 slot checks the library's state file. A build is stopped after 25 minutes so it can't run into the retry: the scheduler stops its whole process group (`ebook-convert` included) and deletes its work folder. Inside that limit the build keeps its own time (since Week 13, A7): each Calibre pass may take 10 minutes, no pass starts with under 2 minutes left, passes end 3 minutes before the limit, and a later pass that runs out of time leaves the previous pass's book to publish. **If Calibre crashes** (amended 26 Dec 2026, B14; an ordinary `ebook-convert` error or a missing EPUB counts too): in pass 2 or 3, the previous pass's book is published without its missing articles, as after a timeout; in pass 1, it gets one more try inside the same limits, and only if that fails too does the build fail and leave it to 05:00. Other errors still stop the build. The 04:00 automatic reboot and the 02:30 backup both finish well before 04:30.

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
