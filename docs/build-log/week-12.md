# Week 12: Pocket News, a daily newspaper for the e-reader

**Date:** 17 Dec 2026 · **Status:** in progress: tested on the test VM from the `week-12` branch; production rollout under way (17 Dec, evening); the X4 check and the first unattended firing haven't happened yet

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

### Production rollout (17 Dec, in progress)

Decided on the evening of 17 Dec: merge and roll out to production tonight, then test the X4 against production instead of the test VM. The first unattended 04:30 firing is checked on production on 18 Dec, not on the VM. The order: merge (Portainer redeploys `dns` with the new host entry), `site.yml` against prod (creates the `news` stack), the NPM proxy host, then issue No. 1 built by hand. Results go here once they're in.

### Wiring

- `news` added to `portainer_stacks_list` in both inventories.
- `news.home.arpa` added to Pi-hole's `FTLCONF_dns_hosts` in `stacks/dns/compose.yaml`. Merging it restarts Pi-hole: a few seconds without DNS.
- Not backed up: `backup_volumes` is unchanged.
- Docs: ADR 0010, the [Pocket News runbook](../runbooks/pocket-news.md), the security baseline, getting started and the README.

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
- [ ] The scheduler actually fires at 04:30 (first chance: 18 Dec, checked on production)
- [x] A second `site.yml` run reports `changed=0` (`ok=57 changed=0`)
- [ ] Production: `news` stack created, `news.home.arpa` resolves and is proxied, issue No. 1 built
- [ ] On the X4 (mine), against production: OPDS server added, issue downloaded, cover shown while asleep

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

## Notes for later

- Recheck the AllSides ratings on allsides.com by hand, and every rating every few months.
- The download's file name comes from calibre-server (`Pocket News — Thursday, 17 Dec - Pocket News_1.epub`), not `Pocket-News-YYYY-MM-DD.epub`, which is the name the build gives it.
- Mount `/var/run` (or restart Portainer after a Docker upgrade) so a Docker upgrade can't leave Portainer without its socket.
- Optional HTTPS for `news.home.arpa`: a `pki.yml` SAN change and a re-upload to NPM.
