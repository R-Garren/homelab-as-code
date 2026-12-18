# Week 12: Pocket News, a daily newspaper for the e-reader

**Date:** 17 Dec 2026 · **Status:** in progress: code and docs on the `week-12` branch, not yet run on the test VM

## Goal

Read balanced, fact-based news instead of watching it. Every morning the server builds one EPUB from RSS feeds (a lead story and five sections, about 30 articles) and serves it over OPDS, so the Xteink X4 can download it, with my iPhone as the backup reader. Source choice and neutrality matter as much as the code.

| Measure | Target | Result so far |
| --- | --- | --- |
| Paper ready | By 05:00–05:15, built at 04:30, one retry at 05:00 | Schedule checked in code across both DST changes; not yet run on the VM |
| Articles | About 30: lead 1, Politics 9, Financial 5, Technology 5, Science 5, Play 5 | 30 in a live `plan` run on 17 Dec |
| Politics balance | Equal counts per AllSides group | 3 / 3 / 3 live; 1 / 1 / 1 when a feed was made to fail |
| Images | Grayscale baseline JPEG ≤480×800, ≤2 per article, no tiny ones | Passed on a test EPUB built to look like Calibre's (progressive, colour, PNG, WebP and 1×1 inputs) |
| Fonts in the EPUB | None | Removed and checked on the same test EPUB |
| New LAN-facing ports | None | None: served through NPM's port 80 |

## Decided before starting

All in [ADR 0010](../adr/0010-pocket-news.md):

- **Feeds, chosen with ratings.** Claude proposed feeds per section and checked each one live (current items, free to read). Ad Fontes scores were read from each outlet's page; AllSides refuses automated requests, so its ratings came from allsides.com search results and are marked for a recheck by hand. I approved the list, added a **Financial** section, kept the total at 30, and asked for the order: cover, summary, Politics, Financial, Technology, Science, Play, glossary.
- **The cover is the front page.** It shows while the X4 sleeps, so it carries one lead headline, not one per section. The lead story is printed in full after the summary.
- **Free and open source.** Every source reads without an account; everything in the image is open source (Calibre GPLv3, OFL fonts, Debian's Python packages). The recommended iPhone app, Readest, is AGPL-3.0.
- **Serving: option A.** `news.home.arpa` through Nginx Proxy Manager on port 80, plain HTTP, with a Pi-hole local DNS entry. No new published port.

## What I did

### Research (17 Dec)

- **Feeds:** 87 candidate feeds tested with `curl` (68 for the first five sections, 19 for Financial), then one article from most of them fetched to look for paywalls. AP (403) and Reuters (401) have no usable public feed; The Verge is metered (`isAccessibleForFree: false`); MarketWatch articles return 401. The approved list is in `paper.yaml`, and why each one is there is in the ADR.
- **The lead feed:** BBC World's items aren't in date order, so its feed follows the editors' ranking. It goes first.
- **Building from Git in Portainer:** Portainer's FAQ page on building images from Git stacks returns 404 now, and third-party write-ups call the feature incomplete. It's chosen anyway (ADR 0010, decision 4), with a test on the VM before the merge.
- **iPhone app:** Readest's App Store listing (0.12.26, 27 Nov 2026) and its source on GitHub: OPDS and Calibre support, OPDS subscriptions with auto-download, no App Transport Security exception in its iOS `Info.plist`, but OPDS requests through a Rust HTTP client that ATS doesn't govern.
- **The iPhone and the CA:** ADR 0005 and the Week 7 log say only the desktop trusts the private CA, so the phone uses plain HTTP too.

### The stack (`stacks/news/`)

- `Dockerfile`: Debian 13 slim by digest, Calibre 9.20.0 from the official tarball checked with `sha512sum -c`, Debian's `python3-yaml`, `-pil`, `-feedparser` and `-lxml`, and `tini`. Runs as uid 10001.
- `compose.yaml`: `build: .` with `pull_policy: build`, the `news_library` volume, only the `proxy` network, read-only root, `cap_drop: ALL`, a healthcheck on `/opds`.
- `paper.yaml`: name, edition line, schedule, skip patterns, the lead feeds and the sections with their feeds and ratings.
- `app/build.py`: `check`, `plan`, `build` and `verify`. `app/pocket_news.recipe`: the Calibre recipe. `app/scheduler.py`: runs `calibre-server` and the 04:30/05:00 builds.
- `style.css` and `fonts/` (UnifrakturMaguntia and Source Serif 4, both OFL, with their licenses). The fonts only draw the cover and banners; none goes into the EPUB.

### Wiring

- `news` added to `portainer_stacks_list` in both inventories.
- `news.home.arpa` added to Pi-hole's `FTLCONF_dns_hosts` in `stacks/dns/compose.yaml`. Merging it restarts Pi-hole: a few seconds without DNS.
- Not backed up: `backup_volumes` is unchanged.
- Docs: ADR 0010, the [Pocket News runbook](../runbooks/pocket-news.md), the security baseline, getting started and the README.

## Checks

- [x] `ansible-lint` (production profile): 0 failures, 0 warnings
- [x] `build.py check`: paper.yaml OK, 5 sections, 27 feeds, up to 30 articles
- [x] Live `plan`: 30 articles, Politics 3/3/3, 17 opinion/analysis/video/deals items skipped, 1 failed feed (Mashable, 403) skipped without stopping the plan
- [x] Failure test with fake feeds: three feeds down, opinion, `Analysis:` and sponsored items skipped, Politics cut to 1/1/1 to stay equal
- [x] Post-processing and `verify` on a test EPUB: every image baseline, 1 component, ≤480×800; 1×1 and third images dropped; fonts and `@font-face` removed; summary first; banners in
- [x] Scheduler: 04:30 local before and after both DST changes (08:30Z in summer, 09:30Z in winter); a restart at 04:45 still gets the 05:00 retry
- [ ] The image builds in Portainer from the `week-12` branch on the test VM
- [ ] A manual build on the VM: `Pocket-News-YYYY-MM-DD.epub` with every section, the cover, the right title, series and issue number; `verify` passes
- [ ] `http://news.home.arpa/opds` lists the issue from the desktop, and the web page downloads the EPUB
- [ ] The scheduler fires at 04:30 on the VM and again after `docker restart news`
- [ ] A second `site.yml` run reports `changed=0`
- [ ] On the devices (mine): X4 download and sleep cover, Safari to Books, Readest over HTTP, all at home and over WireGuard

## What broke and how I fixed it

1. **The image clean-up deleted the wrong thing first.** The reference scan counted the OPF manifest as a reference, so dropped images stayed in the zip. The manifest lists every file; only pages, the NCX, CSS and the OPF's guide count now.
2. **Mashable's feed returns 403** to the build's own user agent (an earlier test with a browser-like one got through). The build doesn't pretend to be a browser, so the feed is skipped and named in the summary. A replacement for Play is open.
3. **No Calibre on the control node.** Docker Desktop's WSL integration is off for this distro, and the test VM was off, so everything Calibre does (the recipe, `ebook-convert`, `calibre-server`) is first run on the VM.

## Notes for later

- Recheck the AllSides ratings on allsides.com by hand, and every rating every few months.
- Replace Mashable in Play, or find out why its feed refuses non-browser clients.
- Optional HTTPS for `news.home.arpa`: a `pki.yml` SAN change and a re-upload to NPM.
