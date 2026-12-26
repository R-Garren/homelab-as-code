# Pocket News runbook

How to look after the daily paper from [ADR 0010](../adr/0010-pocket-news.md) (and its My Day page, [ADR 0011](../adr/0011-homelab-status-file.md)): changing the paper, building an issue by hand, and finding out why one is missing. Everything runs in the `news` container (`stacks/news/`); the paper itself is defined in [`stacks/news/paper.yaml`](../../stacks/news/paper.yaml).

| | |
| --- | --- |
| Catalog (OPDS) | `http://news.home.arpa/opds` |
| Web page | `http://news.home.arpa` |
| Built | 04:30 America/New_York, with a second try at 05:00 |
| Kept | The newest 7 issues. Not backed up |

## Add or change a feed

1. Edit `stacks/news/paper.yaml` on a branch. A feed needs `name`, `url` and `outlet`. A Politics feed also needs `allsides` and `adfontes`, each with the `source` URL and the date you `checked` it:

   ```yaml
   - name: Christian Science Monitor USA
     url: https://rss.csmonitor.com/feeds/usa
     outlet: Christian Science Monitor
     allsides: {rating: Center, source: "https://www.allsides.com/news-source/christian-science-monitor-media-bias", checked: 2026-12-17}
     adfontes: {reliability: 44.23, bias: -2.52, source: "https://adfontesmedia.com/christian-science-monitor-bias-and-reliability/", checked: 2026-12-17}
   ```

   Read the ratings on allsides.com and adfontesmedia.com yourself; don't copy them from anywhere else. Add `full_text: true` only for a feed whose items carry the whole article (MIT News AI).

   A feed can also set (since 21 Dec 2026; `check` validates each one):

   | Setting | What it does | Example in `paper.yaml` |
   | --- | --- | --- |
   | `max_articles` | The most articles this feed gives its section. The section's feeds take turns, in the order listed | ABC News Business: 2 |
   | `max_age_hours` | The feed's own window instead of the paper's 36 hours, from 1 to 168. For feeds that publish about once a day or less | MIT News AI, IEEE Spectrum AI: 96 |
   | `filter.keep_titles` | Only headlines matching one of these regular expressions (case ignored) | ABC News Business: AP's market stories |
   | `filter.skip_titles` | Leaves out headlines matching one of these | The Hacker News: vendor advice, predictions, round-ups; ABC News Politics: AP's NFL stories |
   | `filter.skip_categories` | Leaves out items with one of these categories (exact match, case ignored). Look at the feed's real `<category>` values first | Tech Xplore: `Policy & Society`, `Business`, `Security` |
   | `page_user_agent` | `pocket-news`: the article pages are fetched with the build's own `PocketNews/1.0` agent, not Calibre's browser agent. Only for a site that serves it but puts a browser check (HTTP 403, "Just a moment…") in front of browsers; never to get round a site that refuses both. Default `browser` | Tech Xplore |
   | `note` | A line in the glossary, for an outlet with no rating | Decrypt, Cointelegraph, MIT News |

   The paper's `skip` rules (opinion, sponsored, video and the rest) still apply to every feed, before its own filter.

   A pattern that must match its capital letters only goes in `(?-i:…)`: ABC News Politics leaves out `Bears` and `Jets`, but not "bears the cost" or "fighter jets". Test a new filter against the feed's whole item list (`plan`) and add the real headlines to `tests/test_build_feeds.py`.
2. A new section is a new item under `sections:` with `name`, `max_articles` and `feeds`. Sections print in the order they're listed.
3. Check the file and see what tomorrow's paper would hold, without Calibre (on the control node: `python3 -m venv ~/pn-venv && ~/pn-venv/bin/pip install pyyaml feedparser pillow lxml` once):

   ```bash
   ~/pn-venv/bin/python stacks/news/app/build.py check
   ~/pn-venv/bin/python stacks/news/app/build.py plan
   ```

   `plan` prints every section, the Politics balance, every item left out with the reason (a skip rule, `filter: …`, or `printed on YYYY-MM-DD`), and any feed that failed. On the control node there's no `state.json`, so it doesn't leave out what earlier issues printed; in the container (`docker exec news python3 /app/build.py plan`) it does.
4. Open a pull request. CI runs `build.py check` (and `py_compile` and `pyflakes` on the scripts) in the image's own Debian base; merge only when it's green. After the merge, Portainer rebuilds the image within 5 minutes; the next morning's paper uses it.

### Section divider pictures

Each section's divider is drawn by `make_divider_page` in `build.py`: one 480×800 grayscale JPEG with the masthead, the section's name (bold capitals, 48 px, smaller only if a name doesn't fit) and the two pictures `divider_art` names, in gray:

```yaml
  - name: Politics
    divider_art: [politics-1.png, politics-2.png]    # top, bottom
```

- The pictures live in `stacks/news/art/`: black on white, square (they're scaled to 300 px). A new one needs its credit and license in [`art/CREDITS.md`](../../stacks/news/art/CREDITS.md), and in `ART_CREDIT` (the glossary's last line) if it's by someone new.
- `check` refuses a file that isn't in that folder, or a path. Leave `divider_art` out and the divider has the masthead and name only.
- A picture that can't be read in a build logs `WARNING: divider picture … can't be read`, and the divider prints without it.
- To look at the dividers without a build: `python3 -c "import sys; sys.path.insert(0, 'stacks/news/app'); import build; open('/tmp/d.jpg','wb').write(build.make_divider_page({'name': 'Pocket News'}, 'Politics', ['politics-1.png', 'politics-2.png'])[0])"` (needs Pillow).

## Build an issue by hand

On the server (or the test VM):

```bash
docker exec news python3 /app/build.py build                  # today's issue, if it isn't in the library yet
docker exec news python3 /app/build.py build --force          # rebuild today's issue in place (same number)
docker exec news python3 /app/build.py build --no-library --out /tmp/pocket-news   # a test build only
docker cp news:/tmp/pocket-news/Pocket-News-$(date +%F).epub .
docker exec news python3 /app/build.py verify /tmp/pocket-news/Pocket-News-$(date +%F).epub
```

A build takes a few minutes. Its log ends with `done: 2026-12-19 Saturday, N articles, N failed feed(s), N skipped`. `verify` prints the title, series and issue number, the table of contents, the Politics counts, the summary's entries (`N entries, N linked, N with a summary`), the divider pages, the decks and one line per image (`baseline, 1 component(s), 480x320`).

**The paper always publishes** (ADR 0010). `verify` has two groups:

| Group | Checks | When one fails |
| --- | --- | --- |
| X4-safety | A readable EPUB (mimetype first and stored, every manifest file present, spine items in the manifest, well-formed pages); every image a baseline, grayscale JPEG no larger than 480×800; no font files, fonts in the manifest or `@font-face` | The build repairs it (drops the bad image with its `<img>`, removes the font or the rule), verifies again, and stops only if a problem survives: `VERIFY FAILED after repair`. `verify` exits 1 |
| Content | Skip patterns (opinion, sponsored) in the book; Politics balance; the front page against the book (entries and count); each front-page entry links once to an article page in the book with the same headline, no two entries share a target, and no href is longer than CrossInk's 95 bytes; the glossary counts; section pages are dividers: one 480×800 picture in `div.pn-divider` and nothing else (no text, no article list, no links), the stylesheet carries the `.pn-divider` rule, and each is followed by its articles and nests them in the chapter menu; the cover image in the OPF metadata; the book ends with the glossary, with no `linear="no"` page, no Calibre title page and no guide reference to a missing file; the front page's layout (no `<h1>`, no ratings, no link outside the entries); the section name not repeated; source links (href equals the text without spaces); one deck at most, never repeating the first paragraph; one `###` end mark before the source line; My Day is page 2, and present when `paper.yaml` has `my_day` | A `VERIFY WARNING` line in the log; the paper still goes to the library. `verify` prints `WARN` and exits 0 |

### No story twice

`state.json` (in the library volume, `/library/.pocket-news/`) keeps, under `printed`, the addresses and headline keys of each issue's articles for 8 days, the lead story included. A build leaves out anything an earlier day printed; the log says `memory: leaving out articles printed on N earlier day(s), first to last`. `build --force` rebuilds today's issue with today's own articles. Only a library build writes it: a `--no-library` test build reads it and leaves the file as it was.

To print a story again, or after a bad issue, remove that day's entry from `printed` (or the whole key; an old `state.json` without it is fine):

```bash
docker exec news python3 -c "import json; s=json.load(open('/library/.pocket-news/state.json')); print(sorted(s.get('printed', {})))"
```

### Reading the build log

```bash
docker logs news --since 24h | grep -E "memory:|pass [0-9]|Failed to download article|balance:|weather|homelab status|X4-SAFETY|repair:|VERIFY|done:|build failed"
```

- **`pass N: … could not be downloaded`:** the build chooses replacements and runs Calibre again, up to 3 passes. Under each `Failed to download article` line is Calibre's traceback: an `HTTP Error 403` in `pn_download` means the site refused the page; an error in `pn_article` is a recipe bug.
- **`WARNING: pass N: Calibre crashed (SIGABRT)`** (or `failed (exit code 1)`, or `failed (no EPUB)`): `ebook-convert` broke off. The lines after it, `pass N: ebook-convert: …`, are the end of its own error output. Then one of these:
  - `pass 1: trying once more`: pass 1 gets one more try, and it doesn't use up pass 2 or 3.
  - `pass 1: no second try, less than 2 minutes left`: the build fails, and the 05:00 retry runs.
  - `pass 2: publishing pass 1 without its missing article(s)` (or pass 3 and pass 2): the paper is the last good pass. A few articles may be missing, and Politics is balanced again.

  `last_result` in `state.json` says it too, until the next build: `ok: 24 articles, 0 warning(s); Calibre crashed in pass 2 (SIGABRT), published pass 1`, or `…; Calibre crashed in pass 1 (SIGABRT), second try worked`. Nothing to do that morning. If it happens often, look at Calibre's version.
- **`balance: Politics was {...} after the last pass; trimmed to N per group by dropping …`:** an article failed on the last pass, so the larger groups were cut to match (from the bottom). The trimmed articles are left out of the book, the front page and the glossary.
- **`balance: … a group is empty`:** no article from one group could be downloaded. Politics prints as it is, with an italic note under it on the front page ("Politics is unbalanced today: no … article could be downloaded").
- **`X4-SAFETY` and `repair:`:** an image or font that the X4 can't take was dropped. The article keeps its text.
- **`VERIFY WARNING`:** a content check that didn't hold; the paper published anyway. Look into it during the day.
- **`WARNING: weather unavailable this morning: …` / `WARNING: homelab status unavailable: …`:** My Day printed the "unavailable" line instead (see [My Day](#my-day)).

To see the scheduler's next runs: `docker exec news python3 /app/scheduler.py next`.

## The paper is missing

Work down the list; each step rules out one layer.

1. **Did the build run?** `docker logs news --since 24h | grep -E "scheduler|done:|failed"`. Expect `starting the build` at 04:30 and `done:` a few minutes later.
   - `build failed: …` at 04:30 and again at 05:00: the reason is on the line before. Fix it and build by hand. Content problems no longer stop the paper, so a failed build means no articles at all, Calibre failing twice in pass 1 (`pass 1: Calibre crashed (…)` or `pass 1: Calibre failed (…)`; once, if no time was left for a second try), `pass 1: ebook-convert was stopped after N s`, an X4-safety problem that survived the repair, or the 25-minute limit.
   - **The time limits** (`build.py`, `BUILD_LIMIT` and the lines under it): a Calibre pass normally takes under a minute. One pass may take 10 minutes; a second or third pass that runs out of time (`pass N: ebook-convert was stopped after …` or `pass N: not started, less than 2 minutes left`) publishes the previous pass's book without its missing articles. The second try after a crash in pass 1 keeps to the same limits. At 25 minutes the scheduler logs `build stopped after 25 minutes; stopping its processes`, stops the build's whole process group (`build.py`, `ebook-convert` and Calibre's worker), and deletes its work folder in `/tmp/pocket-news`. The next build also deletes any `build-*` folder left there.
   - The 05:00 retry runs whenever the 04:30 build didn't succeed, whatever the reason: the scheduler ignores the exit code and checks only whether `state.json`'s `last_success` is today. A 05:00 failure isn't retried; yesterday's issue stays.
   - Nothing at 04:30: was the container up? `docker ps --filter name=news` and `docker inspect news --format '{{.State.StartedAt}}'`. A restart after 05:00 waits for the next morning; build by hand.
2. **What did the last build say?** `docker exec news cat /library/.pocket-news/state.json` shows `last_success`, `last_result` (articles, the number of `verify` warnings, and a Calibre crash the build got past) and the feeds that failed.
3. **One feed failing** doesn't stop the paper: it's named at the end of Today's Reading. Test it with `build.py plan`. A feed that keeps failing gets replaced in `paper.yaml` (with a rating check, for Politics).
4. **Every feed failing** means the container can't reach the internet: `docker exec news python3 -c "import urllib.request; print(urllib.request.urlopen('https://feeds.bbci.co.uk/news/world/rss.xml', timeout=10).status)"`.
5. **`pass 1: Calibre failed (…)`** with a disk error in the `pass 1: ebook-convert: …` lines: `/tmp` in the container is full (512 MB). A disk that fills up while `ebook-convert` runs probably shows up this way, as Calibre failing; one that fills up in `build.py`'s own steps stops the build with its own error. **With a Qt or library error** after an image change: the Dockerfile's package list is missing something Calibre needs. Roll back the change.
6. **The issue is in the library but the reader doesn't see it:**
   - `curl -s http://news.home.arpa/opds | head` from another machine should return XML. If it doesn't, check the NPM proxy host (below) and `dig news.home.arpa @192.168.77.10`.
   - Reopen the catalog on the X4; CrossInk doesn't refresh it on its own.

## Nginx Proxy Manager proxy host (once per server)

NPM's hosts aren't in Git ([ADR 0005](../adr/0005-private-ca.md)); this one is restored by NPM's nightly backup. In `https://npm.home.arpa` → Hosts → Proxy Hosts → Add Proxy Host:

| Field | Value |
| --- | --- |
| Domain Names | `news.home.arpa` |
| Scheme / Forward Hostname / Port | `http` / `news` / `8080` |
| Block Common Exploits | on |
| Websockets Support | off |
| SSL tab | **None**: no certificate and no Force SSL. The X4 can't use HTTPS with the private CA |

The name itself comes from Pi-hole (`news.home.arpa` in `FTLCONF_dns_hosts`, `stacks/dns/compose.yaml`).

## Read it on the X4

The X4 runs **CrossInk 2.0.0** (stable), updated from 1.4.0.1-tiny on 19 Dec 2026. The paper renders slightly differently on 2.0.0 than on 1.4.0.1 (most likely the newer renderer); it looks good and nothing was changed for it.

### The OPDS server (once)

1. **OPDS Servers → add a server.** Name `Pocket News`, URL `http://news.home.arpa/opds`, no username or password, **Filename: Title - Author**, **Use Server Filename: OFF**. If the X4 won't resolve the name, it isn't using Pi-hole for DNS; check that it got its address from Pi-hole's DHCP.
   - **Where:** on 1.4.0.1 the list was Settings → System → OPDS Servers. Where 2.0.0 keeps it is unverified; the setting itself (OPDS Servers → Pocket News → Filename) is "Title - Author" on my X4.
   - **Why "Title - Author":** the issue's title is its date and weekday (`2026-12-19 Saturday`), so CrossInk saves it as `2026-12-19 Saturday - Pocket News.epub` (confirmed 19 Dec on an OPDS download). The X4's file list shows only the first few words of a name, and these sort by date. With "Author - Title" every issue starts "Pocket News - …" and they look the same.
   - **How CrossInk builds the name** (read in `uxjulia/CrossInk`'s source, 19 Dec 2026, before 2.0.0): `title + " - " + author`, then it trims spaces and dots at the ends, replaces `/ \ : * ? " < > |` with `_`, drops control characters, cuts at 150 bytes and adds `.epub`. The title has none of those characters, so nothing is replaced. The build's own `Pocket-News-YYYY-MM-DD.epub` and calibre-server's download name aren't used.
   - **"Use Server Filename" stays OFF.** It's a per-server option new in 2.0.0 (1.4.0.1 showed only Server Name, URL, Username, Password and Filename). Turned on, it would save calibre-server's name (`… - Pocket News_N.epub`) instead of the date-first one. OFF on my X4 (confirmed 19 Dec).

### Every morning

2. **File Transfer → OPDS → Pocket News.** On 2.0.0 the OPDS browser is under File Transfer (the exact label of its entry there is unverified). Open the newest issue (newest first under "By date", or under the `Pocket News` series) and download the EPUB. It saves as `YYYY-MM-DD Weekday - Pocket News.epub`.
3. Open it. The cover is the front page and shows while the X4 sleeps (confirmed 18 Dec; since 19 Dec the title page is removed, and the cover comes only from the OPF metadata, `<meta name="cover">`, which CrossInk reads first). The book opens on Today's Reading and ends with the glossary.
   - **No hidden pages:** CrossInk ignores `linear="no"` and shows such pages in spine order, so Calibre's title page, master index and one-entry section menus are removed from the book (spine, manifest, NCX and guide), not parked at the end. (Read in the source before 2.0.0; whether 2.0.0 reads `linear` is unverified, and it doesn't matter while the pages are removed.)
4. A finished issue moves to the Read folder (a reader setting, below).

### Reader settings that matter for the paper

| Setting | Value | Why |
| --- | --- | --- |
| Embedded Style | on | The paper's own CSS: banners, italic decks, My Day's layout |
| Paragraph Alignment | Left | |
| Force Paragraph Indents | off | |
| Font | Alegreya, 10 pt | The `###` and symbol checks below were made against Bitter and Lexend Deca; Alegreya's coverage is unverified |
| Finished books | move to the Read folder | |
| Long-press Action | Chapter Skip | Moves between the paper's chapters (Today's Reading, My Day, the sections, the glossary) |

### Updating the firmware

The on-device updater failed from 1.4.0.1 ("Check for Updates" said "Update Failed"), so 2.0.0 went on by the **SD card route**:

1. Download the X4 firmware (`firmware-….bin`) with Inky's download option for the X4.
2. Upload it through the X4's web File Manager.
3. On the X4: **Settings → System → SD Card Firmware Update.**
4. Afterwards check the OPDS server's Filename and **Use Server Filename (OFF)**, download the day's issue once, and check its file name and that it ends at the glossary.

What the paper looks like on the X4, and why:

- **Today's Reading:** every article: its headline as a link, its outlet, and its summary under it, cut to `summary_max_chars` (160 characters) at a sentence or word end. CrossInk lists the headlines under **Footnotes**; opening one jumps to the article, and **Back** returns to Today's Reading (checked on the X4, 21 Dec). The Footnotes menu shows only the first 31 bytes of each headline (CrossInk's limit, read in its source).
- **Section dividers:** each section opens with a full-page picture: the masthead, the section's name, and two gray pictures (below). The chapter menu still nests the section's articles under it.
- **My Day:** the weather and the homelab's health, about a page (below).
- **Each article:** headline, an italic deck (the feed's description, left out when it repeats the first paragraph), the byline, the text, `###`, then the source.
- **`###` and no symbols:** the paper embeds no fonts, and CrossInk's built-in reading fonts (Bitter, Lexend Deca) have no ■ or ∎. Check any new symbol against them first.
- **Source links show spaces** (`https:// www. npr. org/ …`): CrossInk only breaks lines at spaces and dashes, so a long link would run off the screen. The real address, in the link itself, has no spaces.

## My Day

A short page right after Today's Reading, with its own banner: **the weather** for Kingston, TN, and **the homelab's health**. Both are set in the `my_day` block of `paper.yaml`; taking the block out prints the paper without the page. Today's Reading doesn't mention it: My Day has its own banner and chapter (its one-line pointer was removed on 19 Dec).

### Weather

From the National Weather Service API (`api.weather.gov`): free, no key, a User-Agent that names the app. Each build looks up the point (`/points/35.88,-84.51`: office **MRX**, grid **50,46** on 18 Dec 2026; the point lookup is repeated daily because NWS can move a grid), then the forecast (`?units=us`) and the active alerts for the point.

- **Today** (high), **Tonight** (low) and **one line for tomorrow**, each with the short forecast and the chance of rain or snow; then every active alert's headline, or "No active alerts."
- Periods are chosen by date and time, so a pre-dawn "Overnight" period at 04:30 is skipped.
- **The repo is public:** `paper.yaml` holds the town and its center rounded to 2 decimals. `build.py check` refuses more decimals.
- **NWS down or slow:** 5 s per request, 10 s for all three. Past that, or on any error, the page says **"Weather unavailable this morning"**, the log has `WARNING: weather unavailable this morning: <reason>`, and the paper goes on. If only the alerts fail, the forecast still prints with "Weather alerts unavailable."

Check it from the control node:

```bash
curl -s -A "PocketNews/1.0 (+https://github.com/R-Garren/homelab-as-code)" https://api.weather.gov/points/35.88,-84.51 | python3 -m json.tool | grep -E '"(gridId|gridX|gridY|forecast)"'
```

### Homelab health

Written at 04:20 by the `homelab_status` role ([README](../../roles/homelab_status/README.md)) to `/opt/homelab/status/status.json`, which the `news` stack mounts **read-only** at `/status`. The container gets no Docker socket and no secret ([ADR 0011](../adr/0011-homelab-status-file.md)).

One line per area, OK or CHECK; only a CHECK line gets details under it:

| Line | CHECK when (limits in `paper.yaml`) |
| --- | --- |
| Containers: N of M healthy | any container not running, not healthy, or with restarts > 0 |
| Last boot …, up … | never (shown for the 04:00 reboot) |
| Updates: N pending (N security), … | a reboot is pending, or security updates are waiting |
| Disk: / N% used | a disk at 85 % or more |
| Backup: ran HH:MM …, N of M volumes | the backup isn't `ok`, or is more than 26 h old |
| Failed units: N | any |
| Pi-hole: N queries, N% blocked (24 h) | no queries at all |
| WireGuard: phone 3 h ago (or never) | a live peer that isn't in the inventory |
| Certificate: N days left (date) | fewer than 30 days. Left off the page where `homelab_status_cert_host` is empty (the test VM) |

A section the script couldn't check is a CHECK with its error under it. **"Homelab status unavailable"** means the file was missing, unreadable, another schema, or more than 2 hours old; the log says which (`WARNING: homelab status unavailable: …`). Work it out on the server, no `sudo` needed:

```bash
systemctl list-timers homelab-status.timer
journalctl -u homelab-status.service -n 5
ls -l /opt/homelab/status/status.json
docker exec news ls -l /status/status.json      # the same file, seen through the mount
```

Write it again now: `sudo systemctl start homelab-status.service`.

### Changing My Day's look

- **Every class needs its own CSS rule, and no two rules may come out identical.** Calibre renames a class with no rule, and it also **merges classes whose final styles are the same**: on 18 Dec `div.pn-myday { margin: 0 }` came out as `div.pn-summary`, and `verify` lost track of the page. Make each new rule differ from every other one (by element, too).
- My Day must stay free of the article and summary classes (`pn-headline`, `pn-source*`, `pn-edition`, `pn-summary-list`, `pn-byline`), or the front-page checks will count it.
- Symbols: `°` and `·` passed the font check against CrossInk's Bitter and Lexend Deca; arrows (`→ ↑ ↓`) are missing from Lexend Deca. Status words are plain OK and CHECK.

### Rolling it out to production

One server change per day; the test VM first.

1. **Merge** the pull request in the daytime, away from 04:30. Portainer's Git poll redeploys `news` with the new mount within about 5 minutes. The role isn't on the server yet, so Docker creates the empty `/opt/homelab/status` (root, `0755`), and My Day says "Homelab status unavailable" (the weather works at once).
2. **On a later day than the formatting merge** (unless you decide otherwise, as on 18 Dec), run `ansible-playbook -i inventories/prod playbooks/site.yml` yourself. Since Week 13 (A5), a Docker upgrade during the run no longer needs a manual Portainer restart: the `portainer` role restarts Portainer when its Docker socket is stale. After a Docker upgrade **by hand**, run `docker restart portainer` or `site.yml`. The role installs the script, its settings and the timer, and its handler writes `status.json` straight away.
3. **The next morning,** open My Day on the X4: every line should be OK, with the certificate at about 369 days. Then check from outside: `systemctl list-timers homelab-status.timer` ran at 04:20, and `docker logs news --since 12h | grep "homelab status"` shows `all OK` (or the CHECKs).
