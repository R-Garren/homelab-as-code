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

A build takes a few minutes. Its log ends with `done: Pocket News — …, N articles, N failed feed(s), N skipped`. `verify` prints the title, series and issue number, the table of contents, the Politics counts and one line per image (`baseline, 1 component(s), 480x320`), and fails if anything breaks the rules. A build that fails `verify` never reaches the library.

To see the scheduler's next runs: `docker exec news python3 /app/scheduler.py next`.

## The paper is missing

Work down the list; each step rules out one layer.

1. **Did the build run?** `docker logs news --since 24h | grep -E "scheduler|done:|failed"`. Expect `starting the build` at 04:30 and `done:` a few minutes later.
   - `build failed: …` at 04:30 and again at 05:00: the reason is on the line before. Fix it and build by hand.
   - Nothing at 04:30: was the container up? `docker ps --filter name=news` and `docker inspect news --format '{{.State.StartedAt}}'`. A restart after 05:00 waits for the next morning; build by hand.
2. **What did the last build say?** `docker exec news cat /library/.pocket-news/state.json` shows `last_success`, `last_result` and the feeds that failed.
3. **One feed failing** doesn't stop the paper: it's named at the end of Today's Reading. Test it with `build.py plan`. A feed that keeps failing gets replaced in `paper.yaml` (with a rating check, for Politics).
4. **Every feed failing** means the container can't reach the internet: `docker exec news python3 -c "import urllib.request; print(urllib.request.urlopen('https://feeds.bbci.co.uk/news/world/rss.xml', timeout=10).status)"`.
5. **`ebook-convert failed`** with a Qt or library error after an image change: the Dockerfile's package list is missing something Calibre needs. Roll back the change.
6. **The issue is in the library but the reader doesn't see it:**
   - `curl -s http://news.home.arpa/opds | head` from another machine should return XML. If it doesn't, check the NPM proxy host (below) and `dig news.home.arpa @192.168.77.10`.
   - Pull down to refresh the catalog in the reader; CrossInk and Readest don't refresh on their own.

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

## Read it on the devices

### Xteink X4 (CrossInk)

1. **Settings → System → OPDS Servers → add a server.** Name `Pocket News`, URL `http://news.home.arpa/opds`, no username or password. If the X4 won't resolve the name, it isn't using Pi-hole for DNS; check that it got its address from Pi-hole's DHCP.
2. **File Transfer → OPDS → Pocket News.** Open the newest issue (newest first under "By date", or under the `Pocket News` series) and download the EPUB.
3. Open it. The cover is the front page and shows while the X4 sleeps.

### iPhone, in Safari (at home, or away with the WireGuard tunnel on)

1. Away from home, turn on the `homelab` tunnel in the WireGuard app first.
2. Open `http://news.home.arpa` in Safari (type the `http://`).
3. Tap the newest issue, then **Download** → **EPUB**.
4. Tap the download, then **Share → Books**. It opens in Apple Books.

### iPhone, in Readest

1. Install **Readest – eBook Reader** (Bilingify LLC, free) from the App Store.
2. Library → **OPDS** → add a catalog: name `Pocket News`, URL `http://news.home.arpa/opds`, no login.
3. Open the catalog, choose the newest issue and download it. To get each issue without asking, subscribe to the catalog (auto-download, in Readest's code since mid-2026). When it checks for new entries is unverified; expect it to be when the app is opened, since iOS rarely lets apps run in the background.
4. Away from home, turn the WireGuard tunnel on before opening Readest.

If Readest can't load `http://` on the iPhone, the fallback is the HTTPS route in ADR 0010, decision 6.
