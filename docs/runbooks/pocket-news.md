# Pocket News runbook

How to look after the daily paper from [ADR 0010](../adr/0010-pocket-news.md): changing the paper, building an issue by hand, and finding out why one is missing. Everything runs in the `news` container (`stacks/news/`); the paper itself is defined in [`stacks/news/paper.yaml`](../../stacks/news/paper.yaml).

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

   Read the ratings on allsides.com and adfontesmedia.com yourself; don't copy them from anywhere else. Add `full_text: true` only for a feed whose items carry the whole article and whose site refuses automated requests (Ars Technica).
2. A new section is a new item under `sections:` with `name`, `max_articles` and `feeds`. Sections print in the order they're listed.
3. Check the file and see what tomorrow's paper would hold, without Calibre (on the control node: `python3 -m venv ~/pn-venv && ~/pn-venv/bin/pip install pyyaml feedparser pillow lxml` once):

   ```bash
   ~/pn-venv/bin/python stacks/news/app/build.py check
   ~/pn-venv/bin/python stacks/news/app/build.py plan
   ```

   `plan` prints every section, the Politics balance, what was skipped as opinion or sponsored and why, and any feed that failed.
4. Open a pull request. After the merge, Portainer rebuilds the image within 5 minutes; the next morning's paper uses it.

## Build an issue by hand

On the server (or the test VM):

```bash
docker exec news python3 /app/build.py build                  # today's issue, if it isn't in the library yet
docker exec news python3 /app/build.py build --force          # rebuild today's issue in place (same number)
docker exec news python3 /app/build.py build --no-library --out /tmp/pocket-news   # a test build only
docker cp news:/tmp/pocket-news/Pocket-News-$(date +%F).epub .
docker exec news python3 /app/build.py verify /tmp/pocket-news/Pocket-News-$(date +%F).epub
```

A build takes a few minutes. Its log ends with `done: Pocket News — …, N articles, N failed feed(s), N skipped`. `verify` prints the title, series and issue number, the table of contents, the Politics counts, the summary's entries, the decks and one line per image (`baseline, 1 component(s), 480x320`).

**The paper always publishes** (ADR 0010). `verify` has two groups:

| Group | Checks | When one fails |
| --- | --- | --- |
| X4-safety | A readable EPUB (mimetype first and stored, every manifest file present, spine items in the manifest, well-formed pages); every image a baseline, grayscale JPEG no larger than 480×800; no font files, fonts in the manifest or `@font-face` | The build repairs it (drops the bad image with its `<img>`, removes the font or the rule), verifies again, and stops only if a problem survives: `VERIFY FAILED after repair`. `verify` exits 1 |
| Content | Skip patterns (opinion, sponsored) in the book; Politics balance; the front page against the book (entries and count); the glossary counts; empty sections; the title page out of the reading order and the cover in the metadata and guide; the front page's layout (no `<h1>`, links or ratings, one description); the section name not repeated; source links (href equals the text without spaces); one deck at most, never repeating the first paragraph; one `###` end mark before the source line | A `VERIFY WARNING` line in the log; the paper still goes to the library. `verify` prints `WARN` and exits 0 |

### Reading the build log

```bash
docker logs news --since 24h | grep -E "pass [0-9]|Failed to download article|balance:|X4-SAFETY|repair:|VERIFY|done:|build failed"
```

- **`pass N: … could not be downloaded`:** the build chooses replacements and runs Calibre again, up to 3 passes. Under each `Failed to download article` line is Calibre's traceback: an `HTTP Error 403` in `pn_download` means the site refused the page; an error in `pn_article` is a recipe bug.
- **`balance: Politics was {...} after the last pass; trimmed to N per group by dropping …`:** an article failed on the last pass, so the larger groups were cut to match (from the bottom). The trimmed articles are left out of the book, the front page and the glossary.
- **`balance: … a group is empty`:** no article from one group could be downloaded. Politics prints as it is, with an italic note under it on the front page ("Politics is unbalanced today: no … article could be downloaded").
- **`X4-SAFETY` and `repair:`:** an image or font that the X4 can't take was dropped. The article keeps its text.
- **`VERIFY WARNING`:** a content check that didn't hold; the paper published anyway. Look into it during the day.

To see the scheduler's next runs: `docker exec news python3 /app/scheduler.py next`.

## The paper is missing

Work down the list; each step rules out one layer.

1. **Did the build run?** `docker logs news --since 24h | grep -E "scheduler|done:|failed"`. Expect `starting the build` at 04:30 and `done:` a few minutes later.
   - `build failed: …` at 04:30 and again at 05:00: the reason is on the line before. Fix it and build by hand. Content problems no longer stop the paper, so a failed build means no articles at all, `ebook-convert` failing, an X4-safety problem that survived the repair, or the 25-minute limit.
   - The 05:00 retry runs whenever the 04:30 build didn't succeed, whatever the reason: the scheduler ignores the exit code and checks only whether `state.json`'s `last_success` is today. A 05:00 failure isn't retried; yesterday's issue stays.
   - Nothing at 04:30: was the container up? `docker ps --filter name=news` and `docker inspect news --format '{{.State.StartedAt}}'`. A restart after 05:00 waits for the next morning; build by hand.
2. **What did the last build say?** `docker exec news cat /library/.pocket-news/state.json` shows `last_success`, `last_result` (articles and the number of `verify` warnings) and the feeds that failed.
3. **One feed failing** doesn't stop the paper: it's named at the end of Today's Reading. Test it with `build.py plan`. A feed that keeps failing gets replaced in `paper.yaml` (with a rating check, for Politics).
4. **Every feed failing** means the container can't reach the internet: `docker exec news python3 -c "import urllib.request; print(urllib.request.urlopen('https://feeds.bbci.co.uk/news/world/rss.xml', timeout=10).status)"`.
5. **`ebook-convert failed`** with a Qt or library error after an image change: the Dockerfile's package list is missing something Calibre needs. Roll back the change.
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

1. **Settings → System → OPDS Servers → add a server.** Name `Pocket News`, URL `http://news.home.arpa/opds`, no username or password. If the X4 won't resolve the name, it isn't using Pi-hole for DNS; check that it got its address from Pi-hole's DHCP.
2. **File Transfer → OPDS → Pocket News.** Open the newest issue (newest first under "By date", or under the `Pocket News` series) and download the EPUB.
3. Open it. The cover is the front page and shows while the X4 sleeps (confirmed 18 Dec). Calibre's title page is out of the reading order, so the book opens on Today's Reading.

What the paper looks like on the X4, and why:

- **Today's Reading:** one line per article (headline and outlet), the lead story with its description. The chapter menu is the way to jump; there are no links.
- **Each article:** headline, an italic deck (the feed's description, left out when it repeats the first paragraph), the byline, the text, `###`, then the source.
- **`###` and no symbols:** the paper embeds no fonts, and CrossInk's built-in reading fonts (Bitter, Lexend Deca) have no ■ or ∎. Check any new symbol against them first.
- **Source links show spaces** (`https:// www. npr. org/ …`): CrossInk only breaks lines at spaces and dashes, so a long link would run off the screen. The real address, in the link itself, has no spaces.
