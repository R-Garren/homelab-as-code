# Tests

Small tests for the code the server runs unattended. CI runs all of them on every pull request and every push to `main` ([`lint.yml`](../.github/workflows/lint.yml)), and both jobs are required checks on `main`.

| File | What it tests | CI job |
| --- | --- | --- |
| [`test_scheduler.py`](test_scheduler.py) | `scheduler.next_slot` across both daylight-saving changes (2026 and 2027), and that `paper.yaml`'s times are never skipped or repeated by one. `scheduler.run_build` with a fake build (`sh` starting a `sleep` child): a stuck build is stopped with its whole process group, even a child that ignores SIGTERM, and its work folders are removed; the time limits agree | news code and stacks |
| [`test_build_check.py`](test_build_check.py) | `build.check_paper` and `build.py check`: a `max_articles` or `keep_issues` that isn't a whole number is an `ERROR` line and exit 1, never a traceback | news code and stacks |
| [`test_build_issue.py`](test_build_issue.py) | One build: the time each Calibre pass gets (`pass_timeout`), the same-day match (`same_day_issues`, exact title only), stale work folders (`remove_work_folders`), and the cover drawn from the final article list (`make_cover` without a lead that failed, `replace_cover`) | news code and stacks |
| [`test_build_crash.py`](test_build_crash.py) | A Calibre crash (B14): the real `cmd_build` with a fake `ebook-convert` that really dies with SIGABRT, in pass 1 once and twice, with no time left for a second try, in pass 2 and in pass 3; an ordinary error, a missing EPUB and a timeout; another error still stops the build. The published book, its front page and the `printed` memory name the same articles, Politics is even, the crashed pass's folder is gone before the paper is finished and the published one is still there, and every crash line names its pass | news code and stacks |
| [`test_build_feeds.py`](test_build_feeds.py) | Feeds and selection: `check` on each feed's `filter`, `max_age_hours` and `page_user_agent`, and on `summary_max_chars`; `filter_reason` and `paper.yaml`'s real filters against real headlines (ABC's market stories, ABC News Politics' NFL stories (the whole feed of 21 Dec), The Hacker News, Help Net Security, IEEE Spectrum AI's policy filter, MIT's startup profiles); `to_items` with a feed's own window; feed times read as UTC with `TZ=America/New_York` (`published_at`); the memory of printed articles (`printed_before`, `remember_printed`: an old `state.json`, `build --force` on the same day, pruning after 8 days) and `make_plan` with it: yesterday's articles and lead stay out, Politics stays 3/3/3 | news code and stacks |
| [`test_build_status.py`](test_build_status.py) | My Day: `build.read_status` (missing, broken, wrong schema, no time zone, too old, from the future) and `build.homelab_lines` with a made-up [`status.json`](fixtures/status.json) (missing, `error` and turned-off sections, and every CHECK threshold) | news code and stacks |
| [`test_build_front_page.py`](test_build_front_page.py) | Today's Reading and the section pages (C2): `summary_text` (a summary that fits, whole sentences, "U.N." and "Jan. 3", a word cut with "…", the limit kept); `summary_page` (every summary, none without one); a small Calibre-shaped EPUB through the real `postprocess_epub`: every headline links to its article, hrefs within CrossInk's 95 bytes, section pages become dividers with their chapter entries, a one-article section, a trimmed article, an article lost on the last pass, an empty section; `verify_layout` clean on the result, and warning on a dead link, two entries with one target, a missing link, a long href, a section page with its list, text on a divider, a small divider picture, a missing `.pn-divider` rule, a chapter entry that lost its article; `make_divider_page` (480×800 baseline grayscale, gray art and a white band, every section name at 48 px, a long name made smaller, no art, a missing or unreadable art file) and `check` on `divider_art` (a missing file, paths outside the art folder) | news code and stacks |
| [`test_clean_url.py`](test_clean_url.py) | `build.clean_url`: tracking parameters and fragments removed | news code and stacks |
| [`wireguard_compare.yml`](wireguard_compare.yml) | `wireguard_host`'s real "Compare the live peers with the inventory" task ([`compare_peers.yml`](../roles/wireguard_host/tasks/compare_peers.yml)) against 11 cases | ansible-lint |
| [`portainer_stacks_report.yml`](portainer_stacks_report.yml) | `portainer_stacks`' real report tasks ([`report.yml`](../roles/portainer_stacks/tasks/report.yml)) against 14 cases of made-up stacks: which ones fail the run, a redeploy request that failed, and that no env value, password or token is printed | ansible-lint |

The Python tests use the standard library's `unittest` and the news image's own Debian packages: PyYAML, and for the cover, front-page and crash tests Pillow and lxml (`python3-pil`, `python3-lxml`). In CI they run in the news image's own Debian base, with those packages. Without Pillow or lxml, the cover, front-page EPUB and crash tests are skipped (in WSL, for example); CI sets `PN_TESTS_REQUIRE_IMAGING=1`, so there they fail instead.

## Rules for the tests

- **No wall clock, no machine time zone.** Every test passes its own "now" (`NOW` in [`newsapp.py`](newsapp.py), 04:30 EST on 19 Dec 2026) and uses `ZoneInfo("America/New_York")`. They pass with any `TZ`.
- **Temporary files only under `/tmp`** (`tempfile`). CI mounts the repo read-only.
- **No network, no Calibre, no server, no secret.** The WireGuard keys and the status file are made up. The fake builds are `sh` and `sleep`, stopped within seconds, and the fake `ebook-convert` is a small Python script.

## Running them locally

From the repo's root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
ansible-playbook -i localhost, tests/wireguard_compare.yml
ansible-playbook -i localhost, tests/portainer_stacks_report.yml
```

`PYTHONDONTWRITEBYTECODE=1` keeps `__pycache__` folders out of the repo (they're ignored by Git anyway). `-i localhost,` keeps the playbook off the test inventory: it runs on your own machine with `connection: local`.
