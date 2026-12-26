#!/usr/bin/env python3
"""Pocket News: one EPUB a day from the feeds in paper.yaml (ADR 0010).

Commands:
  check                     validate paper.yaml, fetch nothing
  plan [--date YYYY-MM-DD]  fetch the feeds and print what would be printed (no Calibre)
  build [--date YYYY-MM-DD] [--force] [--out DIR] [--no-library]
                            build today's issue and add it to the library
  verify FILE.epub          check images, fonts, skipped content and layout in an EPUB

The pipeline: feeds -> selection (this file) -> plan.json -> Calibre recipe
(pocket_news.recipe) -> ebook-convert -> post-processing (this file: images,
banners, page order) -> verify -> calibredb add -> delete old issues.
"""

import argparse
import calendar
import datetime as dt
import fcntl
import html
import io
import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from zoneinfo import ZoneInfo

import yaml

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _find(name):
    """Files sit next to this script in the image, and one folder up in the repo."""
    for d in (APP_DIR, os.path.dirname(APP_DIR)):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return os.path.join(APP_DIR, name)


PAPER = os.environ.get("POCKET_NEWS_PAPER", _find("paper.yaml"))
STYLE = os.environ.get("POCKET_NEWS_STYLE", _find("style.css"))
FONTS = os.environ.get("POCKET_NEWS_FONTS", _find("fonts"))
ART = os.environ.get("POCKET_NEWS_ART", _find("art"))   # the section dividers' pictures (art/CREDITS.md)
RECIPE = os.path.join(APP_DIR, "pocket_news.recipe")
LIBRARY_DIR = os.environ.get("POCKET_NEWS_LIBRARY", "/library")
LIBRARY_URL = os.environ.get("POCKET_NEWS_LIBRARY_URL", "http://127.0.0.1:8080/#library")
STATE_DIR = os.path.join(LIBRARY_DIR, ".pocket-news")
USER_AGENT = "PocketNews/1.0 (personal RSS reader; +https://github.com/R-Garren/homelab-as-code)"

ALLSIDES = {
    "Left": "left", "Lean Left": "left",
    "Center": "center",
    "Lean Right": "right", "Right": "right",
}
BUCKETS = ("left", "center", "right")

# Per-feed settings in paper.yaml (ADR 0010).
# filter: a feed's own rules, on top of the paper's skip rules. Titles are regular
# expressions (case ignored); categories must match a feed item's category exactly
# (case ignored).
FEED_FILTER_KEYS = ("keep_titles", "skip_titles", "skip_categories")
# max_age_hours, for the paper or one feed: at most a week, so the memory of printed
# articles (PRINTED_KEEP_DAYS) always outlasts the longest window.
MAX_AGE_LIMIT_HOURS = 7 * 24
PRINTED_KEEP_DAYS = 8
# page_user_agent: who downloads the feed's article pages. "browser" is Calibre's own
# browser (a common browser's user agent); "pocket-news" is a plain request with
# USER_AGENT, for sites that serve it but put a browser check in front of browsers.
PAGE_USER_AGENTS = ("browser", "pocket-news")
BUCKET_LABEL = {"left": "Left / Lean Left", "center": "Center", "right": "Lean Right / Right"}
# summary_max_chars: the longest summary under a headline on Today's Reading. Feed
# descriptions are already cut at 220 characters (plain_text), so more would change nothing.
SUMMARY_CHARS_DEFAULT = 160
SUMMARY_CHARS_RANGE = (60, 220)
# Section dividers (C2): a full-page picture per section, drawn by make_divider_page.
# Each section may name two pictures from ART (divider_art); the credit goes at the
# end of the glossary whenever any section uses one (CC BY 3.0, art/CREDITS.md).
DIVIDER_SIZE = (480, 800)
ART_CREDIT = ("Section pictures: game-icons.net, by Skoll, Delapouite, Lorc and Cathelineau, "
              "CC BY 3.0 (creativecommons.org/licenses/by/3.0). Converted to PNG; the bear mirrored.")
# Added to the book's stylesheet after Calibre, which drops rules for classes it didn't see.
# No margins and no size: CrossInk fits an image without a CSS size to the page.
DIVIDER_CSS = "\n.pn-divider {\n  margin: 0;\n  padding: 0;\n  text-align: center;\n}\n" \
              ".pn-divider-art {\n  display: block;\n  margin: 0 auto;\n}\n"
# CrossInk 2.0.0 keeps at most 95 bytes of an internal link's href (FOOTNOTE_HREF_LEN 96).
CROSSINK_HREF_MAX = 95

COVER_SIZE = (480, 800)
MIN_IMAGE_SIDE = 100   # smaller images are tracking pixels and icons
JPEG_QUALITY = 80
NWS_API = "https://api.weather.gov"

# Time limits. A normal Calibre pass takes under a minute; these only catch a hung one.
# The scheduler stops the whole build (its process group) after BUILD_LIMIT, before the
# 05:00 retry. The build keeps inside it on its own: passes end FINISH_RESERVE before the
# limit, so post-processing, verify and the library still have time.
BUILD_LIMIT = 25 * 60
FINISH_RESERVE = 3 * 60
PASS_LIMIT = 10 * 60      # one Calibre pass at most
MIN_PASS = 2 * 60         # no new pass is started with less time than this left
WORK_ROOT = "/tmp/pocket-news"


def log(msg):
    print(f"[pocket-news] {msg}", flush=True)


# --------------------------------------------------------------------------
# paper.yaml
# --------------------------------------------------------------------------

def load_paper(path=PAPER):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def all_feeds(paper):
    """(section name, feed) for the lead feeds and every section's feeds."""
    for feed in paper.get("lead", {}).get("feeds", []):
        yield paper["lead"].get("name", "Lead Story"), feed
    for section in paper.get("sections", []):
        for feed in section.get("feeds", []):
            yield section["name"], feed


def whole_number(v):
    """An int, but not a bool (YAML's true is an int in Python)."""
    return isinstance(v, int) and not isinstance(v, bool)


def age_ok(v):
    """A max_age_hours: a number (not a bool) from 1 hour to MAX_AGE_LIMIT_HOURS."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= v <= MAX_AGE_LIMIT_HOURS


def check_filter(flt):
    """Problems with one feed's `filter`; an empty list means it's usable."""
    if not isinstance(flt, dict) or not flt:
        return [f"filter must be a mapping with one or more of {', '.join(FEED_FILTER_KEYS)}"]
    errors = []
    for key, value in flt.items():
        if key not in FEED_FILTER_KEYS:
            errors.append(f"filter: unknown key {key!r} (use {', '.join(FEED_FILTER_KEYS)})")
            continue
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
            errors.append(f"filter.{key} must be a list of one or more non-empty strings")
            continue
        if key.endswith("_titles"):
            for pat in value:
                try:
                    re.compile(pat)
                except re.error as e:
                    errors.append(f"filter.{key}: bad pattern {pat!r}: {e}")
    return errors


def art_path(name):
    """The full path of a divider picture, or None if `name` isn't a plain file name in ART."""
    if not isinstance(name, str) or not name.strip() or os.path.basename(name) != name \
            or name in (".", ".."):
        return None
    root = os.path.realpath(ART)
    path = os.path.realpath(os.path.join(root, name))
    return path if os.path.dirname(path) == root else None


def check_divider_art(value):
    """Problems with a section's divider_art: two file names in the art folder."""
    if not isinstance(value, list) or len(value) != 2:
        return ["divider_art must be a list of two file names (in stacks/news/art/)"]
    errors = []
    for name in value:
        path = art_path(name)
        if path is None:
            errors.append(f"divider_art: {name!r} must be a file name in the art folder, not a path")
        elif not os.path.isfile(path):
            errors.append(f"divider_art: {name!r} is not in the art folder")
    return errors


def check_paper(paper):
    """Return a list of problems; empty means paper.yaml is usable."""
    errors = []

    def need(cond, msg):
        if not cond:
            errors.append(msg)

    need(isinstance(paper, dict), "paper.yaml must be a mapping")
    if errors:
        return errors
    need(paper.get("name"), "name is missing")
    need("{issue}" in str(paper.get("edition_line", "")), "edition_line must contain {issue}")
    sched = paper.get("schedule", {})
    try:
        ZoneInfo(sched.get("timezone", ""))
    except Exception:  # noqa: BLE001 - any failure means an unusable zone
        errors.append(f"schedule.timezone is not a valid zone: {sched.get('timezone')!r}")
    for key in ("time", "retry"):
        need(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(sched.get(key, ""))),
             f"schedule.{key} must be HH:MM")
    need(whole_number(paper.get("keep_issues")) and paper["keep_issues"] >= 1,
         "keep_issues must be a whole number, at least 1")
    need(age_ok(paper.get("max_age_hours", 36)),
         f"max_age_hours must be a number of hours from 1 to {MAX_AGE_LIMIT_HOURS}")
    low, high = SUMMARY_CHARS_RANGE
    v = paper.get("summary_max_chars", SUMMARY_CHARS_DEFAULT)
    need(whole_number(v) and low <= v <= high,
         f"summary_max_chars must be a whole number from {low} to {high}")
    for kind in ("url_patterns", "title_patterns"):
        for pat in paper.get("skip", {}).get(kind, []):
            try:
                re.compile(pat)
            except re.error as e:
                errors.append(f"skip.{kind}: bad pattern {pat!r}: {e}")
    need(paper.get("lead", {}).get("feeds"), "lead.feeds is empty")
    names = [s.get("name") for s in paper.get("sections", [])]
    need(names, "sections is empty")
    need(len(names) == len(set(names)), "section names must be unique")
    for s in paper.get("sections", []):
        count_ok = whole_number(s.get("max_articles")) and s["max_articles"] > 0
        need(count_ok, f"section {s.get('name')}: max_articles must be a positive whole number")
        need(s.get("feeds"), f"section {s.get('name')}: feeds is empty")
        if "divider_art" in s:
            errors.extend(f"section {s.get('name')}: {e}" for e in check_divider_art(s["divider_art"]))
        if s.get("balance_by_allsides"):
            # Only a number can be checked for this; anything else has its error above.
            need(not count_ok or s["max_articles"] % 3 == 0,
                 f"section {s.get('name')}: max_articles must divide by 3 to balance it")
            for feed in s.get("feeds", []):
                rating = feed.get("allsides", {}).get("rating")
                need(rating in ALLSIDES,
                     f"{s.get('name')} / {feed.get('name')}: needs an AllSides rating "
                     f"({', '.join(ALLSIDES)})")
                need(feed.get("adfontes", {}).get("reliability") is not None,
                     f"{s.get('name')} / {feed.get('name')}: needs an Ad Fontes reliability score")
    outlets = {}
    for section, feed in all_feeds(paper):
        where = f"{section} / {feed.get('name')}"
        need(feed.get("name"), f"{section}: a feed has no name")
        need(str(feed.get("url", "")).startswith(("http://", "https://")), f"{where}: url must be http(s)")
        need(feed.get("outlet"), f"{where}: outlet is missing")
        a, f_ = feed.get("allsides"), feed.get("adfontes")
        if a:
            need(a.get("rating") in ALLSIDES, f"{where}: unknown AllSides rating {a.get('rating')!r}")
            need(a.get("source") and a.get("checked"), f"{where}: AllSides rating needs source and checked")
        if f_:
            rel, bias = f_.get("reliability"), f_.get("bias")
            need(isinstance(rel, (int, float)) and 0 <= rel <= 64, f"{where}: Ad Fontes reliability must be 0-64")
            need(isinstance(bias, (int, float)) and -42 <= bias <= 42, f"{where}: Ad Fontes bias must be -42 to 42")
            need(f_.get("source") and f_.get("checked"), f"{where}: Ad Fontes score needs source and checked")
        if "max_age_hours" in feed:
            need(age_ok(feed["max_age_hours"]),
                 f"{where}: max_age_hours must be a number of hours from 1 to {MAX_AGE_LIMIT_HOURS}")
        if "page_user_agent" in feed:
            need(feed["page_user_agent"] in PAGE_USER_AGENTS,
                 f"{where}: page_user_agent must be one of {', '.join(PAGE_USER_AGENTS)}")
        if "filter" in feed:
            errors.extend(f"{where}: {e}" for e in check_filter(feed["filter"]))
        for kind, rating in (("AllSides", a), ("Ad Fontes", f_)):
            if not rating:
                continue
            key = (feed.get("outlet"), kind)
            value = json.dumps(rating, sort_keys=True, default=str)
            if outlets.setdefault(key, value) != value:
                errors.append(f"{where}: {kind} rating for {key[0]} differs from another feed of the same outlet")
    my_day = paper.get("my_day")
    if my_day is not None:
        need(isinstance(my_day, dict) and my_day.get("title"), "my_day.title is missing")
        weather = (my_day or {}).get("weather") if isinstance(my_day, dict) else None
        if weather is not None:
            need(weather.get("place"), "my_day.weather.place is missing")
            for key, low, high in (("lat", -90, 90), ("lon", -180, 180)):
                v = weather.get(key)
                ok = isinstance(v, (int, float)) and low <= v <= high
                need(ok, f"my_day.weather.{key} must be a number from {low} to {high}")
                # The repo is public: the town center only, never precise coordinates.
                need(not ok or abs(v * 100 - round(v * 100)) < 1e-6,
                     f"my_day.weather.{key} must have at most 2 decimals (the repo is public)")
            for key in ("timeout_seconds", "total_seconds"):
                v = weather.get(key)
                need(isinstance(v, (int, float)) and 0 < v <= 30,
                     f"my_day.weather.{key} must be a number of seconds from 1 to 30")
        homelab = (my_day or {}).get("homelab") if isinstance(my_day, dict) else None
        if homelab is not None:
            need(str(homelab.get("status_file", "")).startswith("/"), "my_day.homelab.status_file must be an absolute path")
            for key in ("max_age_hours", "disk_check_pct", "cert_check_days", "backup_max_age_hours"):
                v = homelab.get(key)
                need(isinstance(v, (int, float)) and v > 0, f"my_day.homelab.{key} must be a positive number")
    return errors


# --------------------------------------------------------------------------
# Feeds and selection
# --------------------------------------------------------------------------

def clean_url(url):
    """Drop tracking parameters and fragments, so the same story isn't printed twice."""
    parts = urllib.parse.urlsplit(url.strip())
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if not re.match(r"(utm_|at_|icid$|cmpid$|ref$|source$|ftag$|taid$)", k, re.I)]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(), parts.path,
                                    urllib.parse.urlencode(query), ""))


# Source links: the recipe puts a space after each run of / - . ? in the link's visible text,
# because CrossInk breaks lines only at spaces (not at U+200B or <wbr>). A URL can't hold a raw
# space, so the href is the text with all whitespace removed.
def link_from_text(text):
    return re.sub(r"\s+", "", text)


def title_key(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def plain_text(fragment, limit=220):
    text = re.sub(r"<[^>]+>", " ", fragment or "")
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
    return text


# A sentence ends at . ! or ? (and a closing quote or bracket) followed by a space and a
# capital letter. "U.N. gift" doesn't end one, and neither does "Jan. 3"; "the U.N. The"
# would, a rare cut that still reads as a whole sentence.
SENTENCE_END = re.compile(r"[.!?][\"'\u2019\u201d)]?(?=\s+[\"\u201c\u2018(]?[A-Z])")


def summary_text(text, limit):
    """A summary for Today's Reading: at most `limit` characters, the ellipsis included.

    Whole sentences if they fill at least half the limit; otherwise whole words and an
    ellipsis. A summary that fits is left as it is."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    ends = [m.end() for m in SENTENCE_END.finditer(text) if m.end() <= limit]
    if ends and ends[-1] >= limit // 2:
        return text[:ends[-1]]
    head = text[:limit - 1]
    if text[limit - 1] != " " and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,.;:\u2013\u2014-") + "\u2026"


def fetch_entries(url, timeout=30):
    import feedparser  # imported here so `check` works without it

    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(10_000_000)
    parsed = feedparser.parse(data)
    if not parsed.entries:
        raise ValueError(f"no items ({parsed.get('bozo_exception', 'empty feed')})")
    return parsed.entries


def skip_reason(item, rules):
    for pat in rules.get("url_patterns", []):
        if re.search(pat, item["url"], re.I):
            return f"url matches {pat}"
    cats = {c.strip().lower() for c in item.get("categories", [])}
    for cat in rules.get("categories", []):
        if str(cat).strip().lower() in cats:
            return f"category {cat}"
    for pat in rules.get("title_patterns", []):
        if re.search(pat, item["title"], re.I):
            return f"title matches {pat}"
    return None


def filter_reason(item, flt):
    """Why a feed's own `filter` leaves this item out, or None to keep it."""
    if not flt:
        return None
    keep = flt.get("keep_titles")
    if keep and not any(re.search(pat, item["title"], re.I) for pat in keep):
        return "filter: title matches none of keep_titles"
    cats = {c.strip().lower() for c in item.get("categories", [])}
    for cat in flt.get("skip_categories", []):
        if cat.strip().lower() in cats:
            return f"filter: category {cat}"
    for pat in flt.get("skip_titles", []):
        if re.search(pat, item["title"], re.I):
            return f"filter: title matches {pat}"
    return None


def published_at(stamp):
    """feedparser's published_parsed -> an aware UTC datetime, or None.

    feedparser gives the time in UTC as a struct_time. calendar.timegm reads it as UTC;
    time.mktime would read it as local time, and the container runs in New York, which
    made every article look 5 hours newer (4 in summer)."""
    if not stamp:
        return None
    return dt.datetime.fromtimestamp(calendar.timegm(stamp), dt.timezone.utc)


def to_items(entries, feed, section, paper, now):
    """Feed entries -> printable items, newest rules applied, skipped ones dropped."""
    hours = feed.get("max_age_hours", paper.get("max_age_hours", 36))
    max_age = dt.timedelta(hours=float(hours))
    rules = paper.get("skip", {})
    flt = feed.get("filter")
    page_agent = USER_AGENT if feed.get("page_user_agent") == "pocket-news" else None
    items, skipped = [], []
    for e in entries:
        url = e.get("link") or ""
        title = plain_text(e.get("title", ""), limit=300)
        if not url.startswith(("http://", "https://")) or not title:
            continue
        published = published_at(e.get("published_parsed") or e.get("updated_parsed"))
        content = ""
        if feed.get("full_text") and e.get("content"):
            content = e["content"][0].get("value", "")
            if len(plain_text(content, limit=10_000)) < 600:   # an excerpt, not the article
                content = ""
        item = {
            "title": title,
            "url": clean_url(url),
            "outlet": feed["outlet"],
            "feed": feed["name"],
            "section": section,
            "description": plain_text(e.get("summary", "")),
            "published": published.isoformat() if published else None,
            "categories": [t.get("term", "") for t in e.get("tags", []) if t.get("term")],
            "content": content,
            "allsides": (feed.get("allsides") or {}).get("rating"),
        }
        if page_agent:
            item["page_user_agent"] = page_agent    # the recipe downloads the page with it
        if published and now - published > max_age:
            continue
        reason = skip_reason(item, rules) or filter_reason(item, flt)
        if reason:
            skipped.append((item, reason))
            continue
        items.append(item)
    return items, skipped


def take_round_robin(queues, limit, seen, caps=None):
    """One item from each queue in turn, skipping stories already printed."""
    picked = []
    caps = caps or [None] * len(queues)
    counts = [0] * len(queues)
    queues = [list(q) for q in queues]
    while len(picked) < limit and any(queues):
        progressed = False
        for i, q in enumerate(queues):
            if len(picked) >= limit:
                break
            if caps[i] is not None and counts[i] >= caps[i]:
                q.clear()
                continue
            while q:
                item = q.pop(0)
                keys = (item["url"], title_key(item["title"]))
                if keys[0] in seen or keys[1] in seen:
                    continue
                seen.update(keys)
                picked.append(item)
                counts[i] += 1
                progressed = True
                break
        if not progressed:
            break
    return picked


def select_balanced(section, by_feed, seen):
    """Equal counts from each AllSides group; the most reliable outlets first in each group."""
    per_bucket = section["max_articles"] // 3
    picks = {}
    for bucket in BUCKETS:
        feeds = [f for f in section["feeds"] if ALLSIDES[f["allsides"]["rating"]] == bucket]
        feeds.sort(key=lambda f: -float(f["adfontes"]["reliability"]))
        picks[bucket] = take_round_robin([by_feed.get(f["name"], []) for f in feeds],
                                         per_bucket, seen, [f.get("max_articles") for f in feeds])
    n = min(len(p) for p in picks.values())
    for bucket in BUCKETS:
        for dropped in picks[bucket][n:]:          # give unprinted stories back
            seen.discard(dropped["url"])
            seen.discard(title_key(dropped["title"]))
        picks[bucket] = picks[bucket][:n]
    # Interleave so no group fills the top of the section: left, center, right, left, ...
    ordered = [picks[b][i] for i in range(n) for b in BUCKETS]
    for item in ordered:
        item["bucket"] = ALLSIDES[item["allsides"]]
    return ordered, {b: len(picks[b]) for b in BUCKETS}


def make_plan(paper, date, issue, now=None, fetch=fetch_entries, exclude=frozenset(), printed=None):
    """Fetch every feed and choose the day's articles. Never raises for one bad feed.

    `exclude` holds article URLs that couldn't be downloaded in an earlier pass.
    `printed` maps the URLs and title keys of earlier issues' articles to the day they
    were printed (printed_before); those are left out, the lead story included."""
    printed = printed or {}
    now = now or dt.datetime.now(dt.timezone.utc)
    seen, failed, skipped_total = set(), [], []
    entries = {}

    for section, feed in all_feeds(paper):
        try:
            entries[(section, feed["name"])] = fetch(feed["url"])
            log(f"feed ok    {section} / {feed['name']}: {len(entries[(section, feed['name'])])} items")
        except Exception as e:  # noqa: BLE001 - a bad feed is skipped, whatever the error
            failed.append({"section": section, "feed": feed["name"], "error": str(e)[:200]})
            log(f"feed FAIL  {section} / {feed['name']}: {e}")

    def items_for(section, feed):
        found = entries.get((section, feed["name"]))
        if found is None:
            return []
        items, skipped = to_items(found, feed, section, paper, now)
        items = [i for i in items if i["url"] not in exclude]
        fresh = []
        for i in items:
            day = printed.get(i["url"]) or printed.get(title_key(i["title"]))
            if day:
                skipped.append((i, f"printed on {day}"))
            else:
                fresh.append(i)
        items = fresh
        skipped_total.extend({"section": section, "title": i["title"], "url": i["url"], "reason": r}
                             for i, r in skipped)
        return items

    # Lead story: the first printable story of the first feed that works.
    lead_name = paper["lead"].get("name", "Lead Story")
    lead = None
    for feed in paper["lead"]["feeds"]:
        for item in items_for(lead_name, feed):
            lead = item
            break
        if lead:
            break
    if lead:
        seen.update((lead["url"], title_key(lead["title"])))

    sections, balance = [], {}
    for section in paper["sections"]:
        by_feed = {f["name"]: items_for(section["name"], f) for f in section["feeds"]}
        if section.get("balance_by_allsides"):
            chosen, counts = select_balanced(section, by_feed, seen)
            balance[section["name"]] = counts
        else:
            chosen = take_round_robin([by_feed[f["name"]] for f in section["feeds"]],
                                      section["max_articles"], seen,
                                      [f.get("max_articles") for f in section["feeds"]])
        if chosen:
            sections.append({"name": section["name"], "articles": chosen,
                             "show_ratings": bool(section.get("balance_by_allsides"))})
        else:
            log(f"section {section['name']} is empty today; printing without it")

    plan = {
        "paper": paper["name"],
        "date": date.isoformat(),
        "issue": issue,
        "title": issue_title(paper, date),
        "edition": edition_text(paper, date, issue),
        "lead_section": lead_name,
        "lead": lead,
        "sections": sections,
        "failed_feeds": failed,
        "skipped": skipped_total,
        "balance": balance,
    }
    plan["article_count"] = (1 if lead else 0) + sum(len(s["articles"]) for s in sections)
    return plan


def drop_missing(plan, missing):
    """Take articles that couldn't be downloaded on the last pass out of the plan (in place)."""
    if not missing:
        return plan
    if plan["lead"] and plan["lead"]["url"] in missing:
        plan["lead"] = None
    for s in plan["sections"]:
        s["articles"] = [a for a in s["articles"] if a["url"] not in missing]
    plan["sections"] = [s for s in plan["sections"] if s["articles"]]
    plan["article_count"] = (1 if plan["lead"] else 0) + sum(len(s["articles"]) for s in plan["sections"])
    return plan


BUCKET_PHRASE = {"left": "Left or Lean Left", "center": "Center", "right": "Lean Right or Right"}


def rebalance(paper, plan):
    """After the last pass, keep each balanced section even: trim, or print it with a note.

    If a group came up short, the larger groups are cut to its count, from the bottom.
    If a group has no article at all, trimming would empty the section, so it is printed
    as it is, with a note under it on the front page. Changes the plan in place and
    returns (trimmed articles, {section name: note})."""
    balanced = {s["name"] for s in paper.get("sections", []) if s.get("balance_by_allsides")}
    trimmed, notes = [], {}
    for s in plan["sections"]:
        if s["name"] not in balanced:
            continue
        groups = {b: [a for a in s["articles"] if a.get("bucket") == b] for b in BUCKETS}
        counts = {b: len(g) for b, g in groups.items()}
        if len(set(counts.values())) == 1:
            continue
        n = min(counts.values())
        if n == 0:
            empty = [BUCKET_PHRASE[b] for b in BUCKETS if not counts[b]]
            notes[s["name"]] = (f"{s['name']} is unbalanced today: no "
                                + " and no ".join(empty) + " article could be downloaded.")
            log(f"balance: {s['name']} is {counts}; a group is empty, so it is printed as it is, with a note")
            continue
        cut = [a for b in BUCKETS for a in groups[b][n:]]
        s["articles"] = [groups[b][i] for i in range(n) for b in BUCKETS]   # left, center, right, left, ...
        trimmed += cut
        log(f"balance: {s['name']} was {counts} after the last pass; trimmed to {n} per group by dropping "
            + "; ".join(f"{a['title'][:60]} [{a['outlet']}]" for a in cut))
    plan["article_count"] = (1 if plan["lead"] else 0) + sum(len(s["articles"]) for s in plan["sections"])
    return trimmed, notes


def issue_title(paper, date):
    """ISO date and weekday ("2026-12-19 Saturday"). The X4's file list shows only the first
    few words of a name, and with OPDS "Filename: Title - Author" CrossInk saves the issue as
    "2026-12-19 Saturday - Pocket News.epub": the newest is easy to spot, and names sort by date.
    The author, publisher and series stay paper["name"]."""
    return f"{date.isoformat()} {date.strftime('%A')}"


def edition_text(paper, date, issue):
    return paper["edition_line"].format(issue=issue)


def file_name(paper, date):
    return f"{re.sub(r'[^A-Za-z0-9]+', '-', paper['name']).strip('-')}-{date.isoformat()}.epub"


# --------------------------------------------------------------------------
# Pages written by the build: summary and glossary
# --------------------------------------------------------------------------

def _e(text):
    return html.escape(str(text), quote=True)


def summary_page(paper, plan):
    """Today's Reading: the edition line, then each section's articles: headline, outlet,
    and the feed's summary under it, cut to summary_max_chars.

    The banner above it already carries the title, so there's no <h1>. Ratings stay in the
    bylines and the glossary. The headlines become links to their articles in
    postprocess_epub (link_summary), once Calibre has named the article files."""
    date = dt.date.fromisoformat(plan["date"])
    limit = paper.get("summary_max_chars", SUMMARY_CHARS_DEFAULT)
    out = ['<div class="pn-summary">',
           f'<p class="pn-edition">{_e(date.strftime("%A"))}, {date.day} {_e(date.strftime("%B %Y"))}'
           f' · {_e(plan["edition"])} · {plan["article_count"]} articles</p>']
    groups = []
    if plan["lead"]:
        groups.append((plan["lead_section"], [plan["lead"]]))
    groups += [(s["name"], s["articles"]) for s in plan["sections"]]
    for name, articles in groups:
        out.append(f'<h2 class="pn-summary-section">{_e(name)}</h2><ul class="pn-summary-list">')
        for a in articles:
            text = summary_text(a.get("description", ""), limit)
            desc = f'<br/><span class="pn-summary-desc">{_e(text)}</span>' if text else ""
            out.append(f'<li><span class="pn-summary-head">{_e(a["title"])}</span>'
                       f' <span class="pn-summary-meta">· {_e(a["outlet"])}</span>{desc}</li>')
        out.append("</ul>")
    if plan["failed_feeds"]:
        names = ", ".join(_e(f["feed"]) for f in plan["failed_feeds"])
        out.append(f'<p class="pn-note">Feeds that could not be read this morning: {names}.</p>')
    out.append("</div>")
    return "".join(out)


def glossary_page(paper, plan):
    outlets = {}
    for section, feed in all_feeds(paper):
        o = outlets.setdefault(feed["outlet"], {"feeds": [], "allsides": None, "adfontes": None, "note": None})
        o["feeds"].append((feed["name"], section, feed["url"]))
        o["allsides"] = o["allsides"] or feed.get("allsides")
        o["adfontes"] = o["adfontes"] or feed.get("adfontes")
        o["note"] = o["note"] or feed.get("note")
    printed = {}
    for a in ([plan["lead"]] if plan["lead"] else []) + [a for s in plan["sections"] for a in s["articles"]]:
        printed[a["outlet"]] = printed.get(a["outlet"], 0) + 1

    def day(value):
        d = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))
        return f"{d.day} {d.strftime('%b %Y')}"

    out = [f'<div class="pn-glossary"><h1>{_e(paper.get("glossary_title", "Sources"))}</h1>']
    out += [f'<p class="pn-note">{_e(n)}</p>' for n in paper.get("rating_notes", [])]
    for name in sorted(outlets, key=str.lower):
        o = outlets[name]
        out.append(f'<h2 class="pn-glossary-outlet">{_e(name)}</h2>')
        n = printed.get(name, 0)
        out.append(f'<p class="pn-glossary-today">In today\'s issue: {n} article{"" if n == 1 else "s"}</p>')
        if o["allsides"]:
            a = o["allsides"]
            out.append(f'<p>AllSides: {_e(a["rating"])} (checked {day(a["checked"])})<br/>'
                       f'<a href="{_e(a["source"])}">{_e(a["source"])}</a></p>')
        if o["adfontes"]:
            f_ = o["adfontes"]
            out.append(f'<p>Ad Fontes Media: reliability {f_["reliability"]:.2f}, bias {f_["bias"]:+.2f}'
                       f' (checked {day(f_["checked"])})<br/><a href="{_e(f_["source"])}">{_e(f_["source"])}</a></p>')
        if o["note"]:
            out.append(f'<p>{_e(o["note"])}</p>')
        if not (o["allsides"] or o["adfontes"] or o["note"]):
            out.append("<p>Not rated: used outside Politics, where no rating is required.</p>")
        feeds = "".join(f'<li>{_e(fn)} ({_e(sec)})<br/><a href="{_e(u)}">{_e(u)}</a></li>'
                        for fn, sec, u in o["feeds"])
        out.append(f'<ul class="pn-glossary-feeds">{feeds}</ul>')
    if any(s.get("divider_art") for s in paper.get("sections", [])):
        out.append(f'<p class="pn-note">{_e(ART_CREDIT)}</p>')
    out.append("</div>")
    return "".join(out)


# --------------------------------------------------------------------------
# My Day: the weather (National Weather Service)
# --------------------------------------------------------------------------

def nws_get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _nws_temp(period):
    """'45°F' from a forecast period: temperature is a number, or (newer) a QuantitativeValue."""
    t, unit = period.get("temperature"), period.get("temperatureUnit", "F")
    if isinstance(t, dict):
        unit = "C" if "degC" in str(t.get("unitCode", "")) else "F"
        t = t.get("value")
    if not isinstance(t, (int, float)):
        return None
    if unit == "C":
        t = t * 9 / 5 + 32
    return f"{round(t)}°F"


def _nws_pop(period):
    v = period.get("probabilityOfPrecipitation")
    v = v.get("value") if isinstance(v, dict) else v
    return f"{round(v)}%" if isinstance(v, (int, float)) else None


def _sentence(text):
    """NWS writes 'Areas Of Fog then Mostly Sunny'; the paper prints 'Areas of fog then mostly sunny'."""
    text = (text or "").strip()
    return text[:1].upper() + text[1:].lower()


def weather_lines(periods, today):
    """(label, text) for today, tonight and tomorrow, chosen by date and time, not by position:
    at 04:30 the first period can be a short 'Overnight' that ends at 06:00."""
    def start(p):
        return dt.datetime.fromisoformat(p["startTime"])

    def find(day, daytime):
        for p in periods:
            s = start(p)
            if s.date() == day and bool(p.get("isDaytime")) == daytime and (daytime or s.hour >= 12):
                return p
        return None

    def part(word, p):
        bits = []
        if _nws_temp(p):
            bits.append(f"{word} {_nws_temp(p)}.")
        if p.get("shortForecast"):
            bits.append(f"{_sentence(p['shortForecast'])}.")
        if _nws_pop(p):
            bits.append(f"Rain or snow {_nws_pop(p)}.")
        return " ".join(bits)

    tomorrow = today + dt.timedelta(days=1)
    day, night, next_day, next_night = find(today, True), find(today, False), find(tomorrow, True), find(tomorrow, False)
    lines = []
    if day:
        lines.append(("Today", part("High", day)))
    if night:
        lines.append(("Tonight", part("Low", night)))
    if next_day:
        # One line for tomorrow: "High 46°F, low 25°F. Mostly sunny. Rain or snow 0%."
        hi, lo = _nws_temp(next_day), _nws_temp(next_night) if next_night else None
        temps = ", ".join(x for x in (hi and f"high {hi}", lo and f"low {lo}") if x)
        bits = [temps[:1].upper() + temps[1:] + "."] if temps else []
        if next_day.get("shortForecast"):
            bits.append(f"{_sentence(next_day['shortForecast'])}.")
        if _nws_pop(next_day):
            bits.append(f"Rain or snow {_nws_pop(next_day)}.")
        lines.append((tomorrow.strftime("%A"), " ".join(bits)))
    if not lines:
        raise ValueError(f"no forecast periods for {today.isoformat()} or the day after")
    return lines


def _fetch_weather(cfg, today, get):
    lat, lon = f"{float(cfg['lat']):.2f}", f"{float(cfg['lon']):.2f}"
    timeout = float(cfg.get("timeout_seconds", 5))
    point = get(f"{NWS_API}/points/{lat},{lon}", timeout)
    url = point["properties"]["forecast"]
    if not str(url).startswith(NWS_API + "/"):
        raise ValueError(f"unexpected forecast URL: {url!r}")
    forecast = get(f"{url}?units=us", timeout)
    lines = weather_lines(forecast["properties"]["periods"], today)
    try:
        alerts = get(f"{NWS_API}/alerts/active?point={lat},{lon}", timeout)
        heads = []
        for f in alerts.get("features", []):
            props = f.get("properties", {})
            h = (props.get("headline") or props.get("event") or "").strip()
            if h and h not in heads:
                heads.append(h)
    except Exception as e:  # noqa: BLE001 - alerts are optional; the forecast still prints
        log(f"WARNING: weather alerts unavailable: {e}")
        heads = None
    return {"lines": lines, "alerts": heads}


def fetch_weather(paper, today, get=nws_get):
    """The weather for My Day, or (None, reason). Never raises and never waits longer than
    my_day.weather.total_seconds: the weather must not stop or delay the paper."""
    cfg = (paper.get("my_day") or {}).get("weather")
    if not cfg:
        return None, "not configured"
    result = {}

    def work():
        try:
            result["weather"] = _fetch_weather(cfg, today, get)
        except Exception as e:  # noqa: BLE001 - any failure means "unavailable"
            result["error"] = f"{type(e).__name__}: {e}"

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(float(cfg.get("total_seconds", 10)))
    if t.is_alive():
        return None, f"no answer within {cfg.get('total_seconds', 10)} s"
    if "error" in result:
        return None, result["error"]
    return result["weather"], None


# --------------------------------------------------------------------------
# My Day: the homelab's health (status.json from the homelab_status role, ADR 0011)
# --------------------------------------------------------------------------

STATUS_SCHEMA = 1


def read_status(paper, now=None):
    """status.json, or (None, reason). Never raises: missing, old or broken means "unavailable"."""
    cfg = (paper.get("my_day") or {}).get("homelab")
    if not cfg:
        return None, "not configured"
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        with open(cfg["status_file"], encoding="utf-8") as f:
            status = json.load(f)
        if not isinstance(status, dict) or status.get("schema") != STATUS_SCHEMA:
            return None, f"schema {status.get('schema') if isinstance(status, dict) else '?'}, not {STATUS_SCHEMA}"
        generated = dt.datetime.fromisoformat(status["generated"])
        if generated.tzinfo is None:
            return None, "the generated time has no time zone"
    except FileNotFoundError:
        return None, f"{cfg['status_file']} is missing"
    except Exception as e:  # noqa: BLE001 - unreadable for any reason
        return None, f"{cfg['status_file']} is unreadable: {type(e).__name__}: {e}"
    age = (now - generated).total_seconds() / 3600
    if age > float(cfg.get("max_age_hours", 2)):
        return None, f"status.json is {age:.1f} h old (written {generated.isoformat()})"
    if age < -0.1:
        return None, f"status.json is dated in the future ({generated.isoformat()})"
    return status, None


def _ascii(text):
    """Error text from the server can hold anything; the X4's fonts can't."""
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in str(text))[:160]


def _ago(seconds):
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))} min"
    if seconds < 48 * 3600:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} days"


def homelab_lines(paper, status, now=None):
    """[(ok, text, [detail, ...])], one per area. A section the script couldn't check is a CHECK."""
    cfg = paper["my_day"]["homelab"]
    tz = ZoneInfo(paper["schedule"]["timezone"])
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(tz)

    def when(iso_time):
        t = dt.datetime.fromisoformat(iso_time).astimezone(tz)
        day = ("today" if t.date() == now.date() else
               "yesterday" if t.date() == now.date() - dt.timedelta(days=1) else f"{t.day} {t.strftime('%b')}")
        return t, f"{t:%H:%M} {day}"

    lines = []

    def area(label, key, fn):
        value = status.get(key)
        if isinstance(value, dict) and value.get("checked") is False:
            return              # turned off on this server (an empty homelab_status_cert_host)
        if value is None:
            lines.append((False, f"{label}: not in the status file", []))
        elif isinstance(value, dict) and "error" in value:
            lines.append((False, f"{label}: could not be checked", [_ascii(value["error"])]))
        else:
            try:
                lines.append(fn(value))
            except Exception as e:  # noqa: BLE001 - an odd value is a CHECK, never a failed paper
                lines.append((False, f"{label}: could not be read", [_ascii(f"{type(e).__name__}: {e}")]))

    def containers(cs):
        bad = []
        for c in cs:
            problems = []
            if c.get("state") != "running":
                problems.append(str(c.get("state")))
            elif c.get("health") not in (None, "healthy"):
                problems.append(str(c.get("health")))
            if c.get("restarts", 0):
                problems.append(f"{c['restarts']} restart{'s' if c['restarts'] != 1 else ''}")
            if problems:
                bad.append(f"{c.get('name')}: {', '.join(problems)}")
        healthy = sum(1 for c in cs if c.get("state") == "running" and c.get("health") in (None, "healthy"))
        return (not bad, f"Containers: {healthy} of {len(cs)} healthy", [_ascii(b) for b in bad])

    def uptime(u):
        _, boot = when(u["boot"])
        return (True, f"Last boot {boot}, up {_ago(u['seconds'])}", [])

    def updates(u):
        reboot = u.get("reboot_required")
        text = (f"Updates: {u['pending']} pending ({u['security']} security), "
                f"{'reboot needed' if reboot else 'no reboot needed'}")
        details = []
        if reboot and u.get("reboot_packages"):
            pk = u["reboot_packages"]
            details.append(_ascii(f"Reboot needed for: {', '.join(pk[:5])}" + (f" and {len(pk) - 5} more" if len(pk) > 5 else "")))
        if u["security"]:
            details.append(f"{u['security']} security update{'s' if u['security'] != 1 else ''} waiting")
        return (not reboot and not u["security"], text, details)

    def disks(ds):
        limit = float(cfg["disk_check_pct"])
        full = [d for d in ds if d["used_pct"] >= limit]
        text = "Disk: " + ", ".join(f"{d['path']} {round(d['used_pct'])}%" for d in ds) + " used"
        return (not full, _ascii(text), [_ascii(f"{d['path']}: {d['used_pct']}% used, {d['free_gb']} GB free") for d in full])

    def backup(b):
        if not b.get("ran"):
            return (False, "Backup: no archives found", [_ascii(f"result: {b.get('result')}")])
        t, ran = when(b["ran"])
        age = (now - t).total_seconds() / 3600
        ok = b.get("result") == "ok" and age <= float(cfg["backup_max_age_hours"])
        details = []
        if b.get("result") != "ok":
            details.append(_ascii(f"Result: {b.get('result')} (journal: {b.get('journal')})"))
        if age > float(cfg["backup_max_age_hours"]):
            details.append(f"The last backup is {round(age)} h old")
        return (ok, f"Backup: ran {ran}, {b.get('archives')} of {b.get('expected')} volumes", details)

    def failed(units):
        return (not units, f"Failed units: {len(units)}", [_ascii(u) for u in units[:8]])

    def pihole(p):
        ok = p["queries"] > 0
        return (ok, f"Pi-hole: {p['queries']:,} queries, {p['blocked_pct']:.1f}% blocked (24 h)",
                [] if ok else ["No queries in 24 h: is anything using it?"])

    def wireguard(w):
        parts = []
        for p in w.get("peers", []):
            if p.get("last_handshake"):
                t = dt.datetime.fromisoformat(p["last_handshake"])
                parts.append(f"{p['name']} {_ago((now - t).total_seconds())} ago")
            else:
                parts.append(f"{p['name']} never")
        text = "WireGuard: " + (", ".join(parts) if parts else "no peers configured")
        unknown = w.get("unknown_peers", 0)
        return (not unknown, _ascii(text), [f"{unknown} peer(s) in wg0 not in the inventory"] if unknown else [])

    def certificate(c):
        end = dt.date.fromisoformat(c["not_after"])
        ok = c["days_left"] >= float(cfg["cert_check_days"])
        return (ok, f"Certificate: {c['days_left']} days left ({end.day} {end.strftime('%b %Y')})",
                [] if ok else [_ascii(f"Renew it: {c.get('host')} on 443")])

    area("Containers", "containers", containers)
    area("Uptime", "uptime", uptime)
    area("Updates", "updates", updates)
    area("Disk", "disks", disks)
    area("Backup", "backup", backup)
    area("Failed units", "failed_units", failed)
    area("Pi-hole", "pihole", pihole)
    area("WireGuard", "wireguard", wireguard)
    area("Certificate", "certificate", certificate)
    return lines


def my_day_page(paper, weather, status=None, now=None):
    """My Day: the weather and the homelab, kept short. The banner above it carries the title, so
    there's no <h1>; and none of the article or summary classes, so the front-page checks don't count it."""
    cfg = paper["my_day"].get("weather") or {}
    out = ['<div class="pn-myday">']
    if cfg:
        out.append(f'<h2 class="pn-myday-head">Weather · {_e(cfg.get("place", ""))}</h2>')
        if weather is None:
            out.append('<p class="pn-myday-note">Weather unavailable this morning.</p>')
        else:
            for label, text in weather["lines"]:
                out.append(f'<p class="pn-myday-line"><span class="pn-myday-label">{_e(label)}:</span> {_e(text)}</p>')
            if weather["alerts"] is None:
                out.append('<p class="pn-myday-note">Weather alerts unavailable.</p>')
            elif not weather["alerts"]:
                out.append('<p class="pn-myday-line">No active alerts.</p>')
            for h in weather["alerts"] or []:
                out.append(f'<p class="pn-myday-alert">{_e(h)}</p>')
    if paper["my_day"].get("homelab"):
        out.append('<h2 class="pn-myday-head">Homelab</h2>')
        if status is None:
            out.append('<p class="pn-myday-note">Homelab status unavailable.</p>')
        else:
            for ok, text, details in homelab_lines(paper, status, now):
                word = '<span class="pn-myday-ok">OK</span>' if ok else '<span class="pn-myday-check">CHECK</span>'
                out.append(f'<p class="pn-myday-status">{word} {_e(text)}</p>')
                out += [f'<p class="pn-myday-detail">{_e(d)}</p>' for d in details]
            tz = ZoneInfo(paper["schedule"]["timezone"])
            out.append(f'<p class="pn-myday-note">Status from '
                       f'{dt.datetime.fromisoformat(status["generated"]).astimezone(tz):%H:%M}.</p>')
    out.append("</div>")
    return "".join(out)


def recipe_plan(paper, plan):
    """What the Calibre recipe needs, in reading order."""
    page = "https://pocket-news.invalid/"
    sections = [{"name": paper.get("summary_title", "Today"), "single": True, "articles": [
        {"title": paper.get("summary_title", "Today"), "url": page + "summary", "kind": "page",
         "content": summary_page(paper, plan), "description": ""}]}]
    if plan.get("my_day"):
        title = paper["my_day"]["title"]
        sections.append({"name": title, "single": True, "articles": [
            {"title": title, "url": page + "my-day", "kind": "page",
             "content": plan["my_day"], "description": ""}]})
    if plan["lead"]:
        sections.append({"name": plan["lead_section"], "single": True,
                         "articles": [dict(plan["lead"], kind="article")]})
    for s in plan["sections"]:
        sections.append({"name": s["name"], "single": False, "show_ratings": s["show_ratings"],
                         "articles": [dict(a, kind="article") for a in s["articles"]]})
    sections.append({"name": paper.get("glossary_title", "Sources"), "single": True, "articles": [
        {"title": paper.get("glossary_title", "Sources"), "url": page + "glossary", "kind": "page",
         "content": glossary_page(paper, plan), "description": ""}]})
    return {"title": plan["title"], "sections": sections}


# --------------------------------------------------------------------------
# Cover and section banners (Pillow, grayscale baseline JPEG)
# --------------------------------------------------------------------------

def _font(name, size, bold=False):
    from PIL import ImageFont

    font = ImageFont.truetype(os.path.join(FONTS, name), size)
    if bold:
        try:
            font.set_variation_by_name("Bold")
        except Exception:  # noqa: BLE001 - not a variable font; keep the default weight
            pass
    return font


def _wrap(draw, text, font, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def _centered(draw, y, text, font, width):
    w = draw.textlength(text, font=font)
    draw.text(((width - w) / 2, y), text, font=font, fill=0)


def save_jpeg(img):
    buf = io.BytesIO()
    img.convert("L").save(buf, "JPEG", quality=JPEG_QUALITY, progressive=False, optimize=False)
    return buf.getvalue()


def make_cover(paper, plan):
    from PIL import Image, ImageDraw

    W, H = COVER_SIZE
    margin = 26
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    inner = W - 2 * margin

    size = 96
    mast = _font("UnifrakturMaguntia-Book.ttf", size)
    while d.textlength(paper["name"], font=mast) > inner and size > 30:
        size -= 2
        mast = _font("UnifrakturMaguntia-Book.ttf", size)
    y = 34
    _centered(d, y, paper["name"], mast, W)
    y += int(size * 1.08)
    d.line((margin, y, W - margin, y), fill=0, width=1)
    y += 9
    date = dt.date.fromisoformat(plan["date"])
    small = _font("SourceSerif4-Variable.ttf", 17)
    line = f"{date.strftime('%A')}, {date.day} {date.strftime('%B %Y')}".upper()
    _centered(d, y, line, small, W)
    y += 25
    _centered(d, y, plan["edition"], small, W)
    y += 30
    d.line((margin, y, W - margin, y), fill=0, width=3)
    d.line((margin, y + 5, W - margin, y + 5), fill=0, width=1)
    y += 34

    footer_top = H - 74
    if plan["lead"]:
        headline = plan["lead"]["title"]
        size = 50
        while size >= 26:
            head = _font("SourceSerif4-Variable.ttf", size, bold=True)
            lines = _wrap(d, headline, head, inner)
            if len(lines) * size * 1.18 <= footer_top - y - 60:
                break
            size -= 2
        block = len(lines) * int(size * 1.18) + 46          # headline, rule and outlet
        y += max(0, (footer_top - y - block) // 2 - 10)     # centred between the rules
        for ln in lines:
            _centered(d, y, ln, head, W)
            y += int(size * 1.18)
        y += 14
        d.line((W / 2 - 40, y, W / 2 + 40, y), fill=0, width=1)
        y += 14
        _centered(d, y, plan["lead"]["outlet"].upper(), _font("SourceSerif4-Variable.ttf", 16), W)

    d.line((margin, footer_top, W - margin, footer_top), fill=0, width=1)
    names = [s["name"] for s in plan["sections"]]
    foot = _font("SourceSerif4-Variable.ttf", 16)
    for i, ln in enumerate(_wrap(d, "  ·  ".join(names), foot, inner)[:2]):
        _centered(d, footer_top + 14 + i * 22, ln, foot, W)
    return save_jpeg(img)


def make_banner(paper, section_name):
    from PIL import Image, ImageDraw

    W, H = 480, 116
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    _centered(d, 6, paper["name"], _font("UnifrakturMaguntia-Book.ttf", 38), W)
    d.line((24, 54, W - 24, 54), fill=0, width=1)
    label = " ".join(section_name.upper())
    size = 30
    font = _font("SourceSerif4-Variable.ttf", size, bold=True)
    while d.textlength(label, font=font) > W - 48 and size > 14:
        size -= 2
        font = _font("SourceSerif4-Variable.ttf", size, bold=True)
    _centered(d, 62, label, font, W)
    d.line((24, H - 10, W - 24, H - 10), fill=0, width=3)
    d.line((24, H - 4, W - 24, H - 4), fill=0, width=1)
    return save_jpeg(img)


def _spaced(draw, text, font, tracking):
    """Width of `text` drawn letter by letter with `tracking` pixels between letters."""
    return sum(draw.textlength(c, font=font) for c in text) + tracking * max(len(text) - 1, 0)


def divider_name_font(draw, name, width=416, size=48):
    """The section name's font and tracking: 48 px, smaller only if the name doesn't fit."""
    label = name.upper()
    while True:
        font = _font("SourceSerif4-Variable.ttf", size, bold=True)
        tracking = round(size * 0.19)                # 9 px at 48: TECHNOLOGY fits at 48
        if _spaced(draw, label, font, tracking) <= width or size <= 16:
            return font, tracking, size
        size -= 2


def make_divider_page(paper, section_name, art=()):
    """A section's divider: one 480x800 picture (style B, chosen 21 Dec 2026).

    The masthead and a rule at the top; the section name in spaced bold capitals between
    double rules, on a white band; up to two pictures from ART in gray 185, 300 px, behind
    it. Returns (JPEG bytes, warnings): a picture that can't be read is left out and named
    in a warning, never an error (the paper always publishes)."""
    from PIL import Image, ImageDraw, ImageOps

    W, H = DIVIDER_SIZE
    img = Image.new("L", (W, H), 255)
    warnings = []
    for name, (cx, cy) in zip(list(art or [])[:2], ((165, 250), (315, 600))):
        try:
            path = art_path(name)
            if path is None:
                raise ValueError("not a file name in the art folder")
            with Image.open(path) as src:
                src.load()
                if src.mode in ("RGBA", "LA", "P"):
                    src = src.convert("RGBA")
                    flat = Image.new("RGBA", src.size, (255, 255, 255, 255))
                    flat.alpha_composite(src)
                    src = flat
                pic = ImageOps.contain(src.convert("L"), (300, 300), Image.LANCZOS)
        except Exception as e:  # noqa: BLE001 - any unreadable picture: print the page without it
            warnings.append(f"divider picture {name!r} for {section_name} can't be read ({e}); left out")
            continue
        ink = ImageOps.invert(pic)                       # black art -> full ink
        gray = Image.new("L", pic.size, 185)
        img.paste(gray, (cx - pic.width // 2, cy - pic.height // 2), ink)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 344, W - 1, 476), fill=255)          # the band behind the name
    d.text((W / 2, 46), paper["name"], font=_font("UnifrakturMaguntia-Book.ttf", 52), fill=0, anchor="mm")
    d.line((32, 86, 448, 86), fill=0, width=1)
    for y, w in ((354, 1), (361, 3), (459, 3), (466, 1)):
        d.line((32, y, 448, y), fill=0, width=w)
    font, tracking, _ = divider_name_font(d, section_name)
    label = section_name.upper()
    x = (W - _spaced(d, label, font, tracking)) / 2
    _, top, _, bottom = d.textbbox((0, 0), label, font=font, anchor="ls")
    baseline = 410 - (top + bottom) / 2                  # the capitals centered on y=410
    for c in label:
        d.text((x, baseline), c, font=font, fill=0, anchor="ls")
        x += d.textlength(c, font=font) + tracking
    return save_jpeg(img), warnings


# --------------------------------------------------------------------------
# EPUB post-processing
# --------------------------------------------------------------------------

NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "x": "http://www.w3.org/1999/xhtml",
    "svg": "http://www.w3.org/2000/svg",
    "xlink": "http://www.w3.org/1999/xlink",
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
}
FONT_TYPES = ("font/", "application/font", "application/x-font", "application/vnd.ms-opentype")
FONT_EXT = (".ttf", ".otf", ".woff", ".woff2", ".eot")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".avif", ".tif", ".tiff")


class Epub:
    """Just enough of an EPUB 2 to rewrite: zip entries, the OPF and the NCX."""

    def __init__(self, path):
        from lxml import etree

        self.etree = etree
        with zipfile.ZipFile(path) as z:
            self.files = {n: z.read(n) for n in z.namelist()}
        container = etree.fromstring(self.files["META-INF/container.xml"])
        self.opf_path = container.find(".//c:rootfile", NS).get("full-path")
        self.opf_dir = posixpath.dirname(self.opf_path)
        self.opf = etree.fromstring(self.files[self.opf_path])
        self.manifest = self.opf.find("opf:manifest", NS)
        self.spine = self.opf.find("opf:spine", NS)
        ncx_item = self.item_by_id(self.spine.get("toc")) if self.spine.get("toc") else None
        self.ncx_path = self.full(ncx_item.get("href")) if ncx_item is not None else None
        self.ncx = etree.fromstring(self.files[self.ncx_path]) if self.ncx_path else None

    def full(self, href):
        return posixpath.normpath(posixpath.join(self.opf_dir, urllib.parse.unquote(href)))

    def rel(self, from_file, to_file):
        return posixpath.relpath(to_file, posixpath.dirname(from_file) or ".")

    def items(self):
        return list(self.manifest.findall("opf:item", NS))

    def item_by_id(self, item_id):
        for it in self.items():
            if it.get("id") == item_id:
                return it
        return None

    def item_by_path(self, path):
        for it in self.items():
            if self.full(it.get("href")) == path:
                return it
        return None

    def spine_paths(self):
        out = []
        for ref in self.spine.findall("opf:itemref", NS):
            it = self.item_by_id(ref.get("idref"))
            if it is not None:
                out.append((ref, self.full(it.get("href"))))
        return out

    def xml(self, path):
        parser = self.etree.XMLParser(resolve_entities=False, recover=True)
        return self.etree.fromstring(self.files[path], parser)

    def put_xml(self, path, root):
        self.files[path] = self.etree.tostring(root, xml_declaration=True, encoding="utf-8")

    def remove_file(self, path):
        self.files.pop(path, None)
        it = self.item_by_path(path)
        if it is not None:
            self.manifest.remove(it)

    def add_item(self, path, media_type, prefix):
        n = 1
        ids = {it.get("id") for it in self.items()}
        while f"{prefix}{n}" in ids:
            n += 1
        el = self.etree.SubElement(self.manifest, f"{{{NS['opf']}}}item")
        el.set("id", f"{prefix}{n}")
        el.set("href", posixpath.relpath(path, self.opf_dir or "."))
        el.set("media-type", media_type)
        return el

    def save(self, path):
        self.put_xml(self.opf_path, self.opf)
        if self.ncx is not None:
            self.put_xml(self.ncx_path, self.ncx)
        tmp = path + ".tmp"
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), self.files.get("mimetype", b"application/epub+zip"),
                       compress_type=zipfile.ZIP_STORED)
            for name, data in self.files.items():
                if name != "mimetype":
                    z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        os.replace(tmp, path)


def _is_xhtml(item):
    return item.get("media-type") in ("application/xhtml+xml", "text/html")


def _resolve(from_file, ref):
    ref = urllib.parse.unquote(ref.split("#", 1)[0])
    if not ref or re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I):
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(from_file), ref))


def _drop(el):
    """Remove an element, and wrappers it leaves empty (figure, a, div, p, span)."""
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail
    prev = el.getprevious()
    parent.remove(el)
    if tail and tail.strip():
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    local = parent.tag.split("}")[-1] if isinstance(parent.tag, str) else ""
    if (local in ("figure", "a", "div", "p", "span", "picture") and len(parent) == 0
            and not (parent.text or "").strip()):
        _drop(parent)


def convert_image(data, min_side=MIN_IMAGE_SIDE):
    """Any image -> grayscale baseline JPEG no larger than 480x800, or None if too small/unreadable."""
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
        img.seek(0)
        img.load()
    except Exception:  # noqa: BLE001 - unreadable images are dropped
        return None, None
    if img.width < min_side or img.height < min_side:
        return None, (img.width, img.height)
    if img.mode in ("RGBA", "LA", "P", "PA"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img)
    img = img.convert("L")
    img.thumbnail(COVER_SIZE, Image.LANCZOS)
    return save_jpeg(img), img.size


def remove_pages(book, paths):
    """Take pages out of the book entirely: spine, manifest, zip, NCX entries and guide. A link
    to a removed page from a page that stays is unwrapped (its text kept). Returns the count."""
    paths = {p for p in paths if p in book.files}
    for ref, p in book.spine_paths():
        if p in paths:
            book.spine.remove(ref)
    for p in paths:
        book.remove_file(p)
    if book.ncx is not None:
        for nav in list(book.ncx.iter(f"{{{NS['ncx']}}}navPoint")):
            content = nav.find("ncx:content", NS)
            if content is not None and book.full(content.get("src", "").split("#")[0]) in paths:
                nav.getparent().remove(nav)
        for i, nav in enumerate(book.ncx.iter(f"{{{NS['ncx']}}}navPoint"), start=1):
            nav.set("playOrder", str(i))
    guide = book.opf.find("opf:guide", NS)
    if guide is not None:
        for ref in list(guide):
            if book.full(ref.get("href", "").split("#")[0]) in paths:
                guide.remove(ref)
    for _, page in book.spine_paths():
        root = book.xml(page)
        links = [a for a in root.xpath("//x:a[@href]", namespaces=NS)
                 if not a.get("href").startswith(("http://", "https://", "#"))
                 and posixpath.normpath(posixpath.join(posixpath.dirname(page),
                                        urllib.parse.unquote(a.get("href").split("#")[0]))) in paths]
        for a in links:
            a.attrib.pop("href")
        if links:
            book.put_xml(page, root)
    return len(paths)


def cover_image_paths(book):
    """The cover image(s) the OPF metadata names (<meta name="cover">): the X4's sleep screen."""
    paths = set()
    for meta in book.opf.findall(".//opf:meta[@name='cover']", NS):
        it = book.item_by_id(meta.get("content"))
        if it is not None:
            paths.add(book.full(it.get("href")))
    return paths


def replace_cover(book, jpeg):
    """Put new JPEG bytes in place of the cover image. Returns False if the book has none."""
    paths = [p for p in cover_image_paths(book) if p in book.files]
    for p in paths:
        book.files[p] = jpeg
    return bool(paths)


def cover_pages(book):
    """The pages the guide names as cover or title page (Calibre's titlepage.xhtml)."""
    return {book.full(r.get("href", "").split("#")[0])
            for r in book.opf.findall(".//opf:guide/opf:reference", NS)
            if r.get("type") in ("cover", "titlepage")}


def summary_root(book):
    """(path, root) of the summary: the page with the edition line."""
    for _, p in book.spine_paths():
        root = book.xml(p)
        if root.xpath('//x:p[@class="pn-edition"]', namespaces=NS):
            return p, root
    return None, None


def trim_summary(book, printed_titles, notes=None):
    """Drop summary entries (and emptied sections) whose article isn't in the book, fix the count,
    and put any section note (an unbalanced section) under that section's list.

    The page is edited rather than written again, because Calibre has already turned its list
    styling into its own classes."""
    p, root = summary_root(book)
    if root is None:
        return 0
    keep = {title_key(t) for t in printed_titles}
    dropped = 0
    for h2 in root.xpath('//x:h2[@class="pn-summary-section"]', namespaces=NS):
        note = (notes or {}).get("".join(h2.itertext()).strip())
        ul = h2.getnext()
        if note and ul is not None:
            el = book.etree.Element(f"{{{NS['x']}}}p", {"class": "pn-note"})
            el.text = note
            el.tail = ul.tail
            ul.tail = None
            ul.addnext(el)
    for li in root.xpath('//x:ul[@class="pn-summary-list"]/x:li', namespaces=NS):
        head = "".join(li.xpath('.//x:span[@class="pn-summary-head"]//text()', namespaces=NS))
        if title_key(head) not in keep:
            li.getparent().remove(li)
            dropped += 1
    _tidy_summary(book, root, len(keep))
    book.put_xml(p, root)
    return dropped


def outlet_counts(book):
    """{outlet: articles in the book}, read from each article's source line."""
    counts = {}
    for _, p in book.spine_paths():
        for el in book.xml(p).xpath('//x:p[@class="pn-source-outlet"]', namespaces=NS):
            outlet = re.sub(r"^Source:\s*", "", "".join(el.itertext()).strip())
            counts[outlet] = counts.get(outlet, 0) + 1
    return counts


def trim_glossary(book, counts):
    """Set each outlet's "In today's issue" count to the articles that are in the book."""
    for _, p in book.spine_paths():
        root = book.xml(p)
        heads = root.xpath('//x:h2[@class="pn-glossary-outlet"]', namespaces=NS)
        if not heads:
            continue
        for h2 in heads:
            today = h2.getnext()
            if today is not None and today.get("class") == "pn-glossary-today":
                n = counts.get("".join(h2.itertext()).strip(), 0)
                today.text = f"In today's issue: {n} article{'' if n == 1 else 's'}"
                for child in list(today):
                    today.remove(child)
        book.put_xml(p, root)
        return


def remove_articles(book, urls):
    """Take whole articles out of the book: their folder (pages and images), spine, TOC and menu entries.

    Calibre keeps each article in its own folder (feed_N/article_M/); the article is found by
    its source link."""
    if not urls:
        return 0
    folders = set()
    for _, p in book.spine_paths():
        for a in book.xml(p).xpath('//x:p[@class="pn-source-link"]/x:a', namespaces=NS):
            if link_from_text("".join(a.itertext())) in urls:
                folders.add(posixpath.dirname(p) + "/")
    if not folders:
        return 0

    def inside(path):
        return path is not None and any(path.startswith(f) for f in folders)

    for ref, p in book.spine_paths():
        if inside(p):
            book.spine.remove(ref)
    for it in book.items():
        if inside(book.full(it.get("href"))):
            book.remove_file(book.full(it.get("href")))
    for name in [n for n in book.files if inside(n)]:
        book.files.pop(name)
    if book.ncx is not None:
        for nav in list(book.ncx.iter(f"{{{NS['ncx']}}}navPoint")):
            content = nav.find("ncx:content", NS)
            if content is not None and inside(book.full(content.get("src", "").split("#")[0])):
                nav.getparent().remove(nav)
    for _, p in book.spine_paths():          # the section menus' entries
        root = book.xml(p)
        gone = [li for li in root.xpath("//x:li", namespaces=NS)
                if any(inside(_resolve(p, a.get("href", ""))) for a in li.xpath(".//x:a", namespaces=NS))]
        for li in gone:
            li.getparent().remove(li)
        if gone:
            book.put_xml(p, root)
    return len(folders)


def _tidy_summary(book, root, count=None):
    """Drop emptied section lists (with their headings), and set the edition line's count."""
    for ul in root.xpath('//x:ul[@class="pn-summary-list"]', namespaces=NS):
        if len(ul) == 0:
            h2 = ul.getprevious()
            if h2 is not None and h2.get("class") == "pn-summary-section":
                h2.getparent().remove(h2)
            ul.getparent().remove(ul)
    if count is not None:
        for ed in root.xpath('//x:p[@class="pn-edition"]', namespaces=NS):
            ed.text = re.sub(r"\d+ articles", f"{count} articles", ed.text or "")


def article_pages(book):
    """{headline key: [page, ...]} for every article page in the reading order."""
    pages = {}
    for _, p in book.spine_paths():
        for h in book.xml(p).xpath('//x:h1[@class="pn-headline"]', namespaces=NS):
            pages.setdefault(title_key("".join(h.itertext())), []).append(p)
    return pages


def link_summary(book):
    """Make each headline on Today's Reading a link to its article page (matched by headline).

    An entry whose article isn't in the book is removed, so there's never a dead link.
    CrossInk collects these links under Footnotes. Returns (linked, dropped)."""
    p, root = summary_root(book)
    if root is None:
        return 0, 0
    pages = article_pages(book)
    used, linked, dropped = set(), 0, 0
    for li in root.xpath('//x:ul[@class="pn-summary-list"]/x:li', namespaces=NS):
        heads = li.xpath('.//x:span[@class="pn-summary-head"]', namespaces=NS)
        if not heads:
            continue
        head = heads[0]
        key = title_key("".join(head.itertext()))
        target = next((t for t in pages.get(key, []) if t not in used), None)
        if target is None:
            li.getparent().remove(li)
            dropped += 1
            continue
        used.add(target)
        a = book.etree.Element(f"{{{NS['x']}}}a", {"href": urllib.parse.quote(book.rel(p, target))})
        a.text, head.text = head.text, None
        for child in list(head):
            a.append(child)
        head.append(a)
        linked += 1
    _tidy_summary(book, root, linked if dropped else None)
    book.put_xml(p, root)
    return linked, dropped


def add_divider_css(book, page, root):
    """Append DIVIDER_CSS to the stylesheets the page links, once each. Calibre has already
    dropped the rules for classes it didn't see, so style.css can't carry it."""
    for link in root.xpath('//x:link[@rel="stylesheet"][@href]', namespaces=NS):
        css = _resolve(page, link.get("href"))
        if css in book.files and b".pn-divider {" not in book.files[css]:
            book.files[css] = book.files[css] + DIVIDER_CSS.encode("utf-8")


def make_divider(book, page):
    """Take Calibre's article list off a section's page, leaving a divider (the banner goes on
    in step 6). Returns True if the page changed."""
    if page not in book.files:
        return False
    root = book.xml(page)
    lists = root.xpath('//x:ul[@class="calibre_feed_list"]', namespaces=NS)
    for ul in lists:
        _drop(ul)
    if lists:
        book.put_xml(page, root)
    return bool(lists)


def postprocess_epub(path, banners, single_sections, max_images, final_plan=None,
                     remove_urls=frozenset(), notes=None, cover=None):
    """Images, fonts, page order and section banners. Returns a short report.

    final_plan is the article list after the last pass (and after balancing); remove_urls are
    articles that were downloaded but trimmed to keep a section balanced. cover (JPEG bytes),
    if given, replaces the cover image."""
    book = Epub(path)
    etree = book.etree
    report = {"images_kept": 0, "images_dropped_small": 0, "images_dropped_extra": 0,
              "images_dropped_unreadable": 0, "fonts_removed": 0, "pages_removed": 0}

    # 1. Fonts: none in the book, and no @font-face rules.
    for it in book.items():
        href = it.get("href", "").lower()
        if it.get("media-type", "").startswith(FONT_TYPES) or href.endswith(FONT_EXT):
            book.remove_file(book.full(it.get("href")))
            report["fonts_removed"] += 1
    for it in book.items():
        if it.get("media-type") == "text/css":
            p = book.full(it.get("href"))
            css = book.files[p].decode("utf-8", "replace")
            css = re.sub(r"@font-face\s*\{[^}]*\}", "", css, flags=re.I)
            book.files[p] = css.encode("utf-8")

    # 2. Calibre's navigation bars link every article to its menus; the paper has its own TOC.
    #    Its section heading repeats the banner above it (POLITICS), so it goes too.
    pages = [p for _, p in book.spine_paths()]
    for p in pages:
        root = book.xml(p)
        bars = root.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " calibre_navbar ")]')
        bars += root.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " calibre_feed_title ")]')
        for bar in bars:
            _drop(bar)
        # Calibre treats the link to the article's own page as a link to itself and rewrites
        # it to a local path; the text still holds the real address (with break spaces), so put it back.
        links = root.xpath('//x:p[@class="pn-source-link"]/x:a', namespaces=NS)
        for a in links:
            a.set("href", link_from_text("".join(a.itertext())))
        if bars or links:
            book.put_xml(p, root)

    # 2b. The book holds the final article list: trimmed articles leave it, and the summary
    #     and the glossary count only what's in it (after the last pass).
    if final_plan is not None:
        report["articles_trimmed"] = remove_articles(book, set(remove_urls))
        final = ([final_plan["lead"]] if final_plan["lead"] else []) + \
            [a for s in final_plan["sections"] for a in s["articles"]]
        report["summary_entries_dropped"] = trim_summary(book, [a["title"] for a in final], notes)
        # Counted in the book, by the articles' source lines (as verify counts them).
        trim_glossary(book, outlet_counts(book))
        pages = [p for _, p in book.spine_paths()]

    # 3. Article images: drop small ones, keep at most max_images per page.
    cover_paths = cover_image_paths(book)
    if cover is not None:
        report["cover_redrawn"] = replace_cover(book, cover)
    used = {}
    for p in pages:
        root = book.xml(p)
        changed = False
        kept = 0
        for img in root.xpath("//x:img", namespaces=NS):
            target = _resolve(p, img.get("src", ""))
            data = book.files.get(target) if target else None
            if data is None:
                _drop(img)
                changed = True
                report["images_dropped_unreadable"] += 1
                continue
            if target not in used:
                used[target] = convert_image(data)
            jpeg, _size = used[target]
            if jpeg is None:
                _drop(img)
                changed = True
                report["images_dropped_small" if _size else "images_dropped_unreadable"] += 1
                continue
            if kept >= max_images:
                _drop(img)
                changed = True
                report["images_dropped_extra"] += 1
                continue
            kept += 1
            report["images_kept"] += 1
            for attr in ("width", "height", "style", "srcset", "sizes"):
                img.attrib.pop(attr, None)
        if changed or kept:
            book.put_xml(p, root)

    # 4. Calibre's masthead image is for Kindle (MOBI) periodicals only: drop it.
    guide = book.opf.find("opf:guide", NS)
    for ref in list(guide if guide is not None else []):
        if ref.get("type") == "masthead":
            guide.remove(ref)
    for it in book.items():
        if it.get("id") == "masthead" or "masthead" in posixpath.basename(it.get("href", "")).lower():
            book.remove_file(book.full(it.get("href")))

    # 5. Re-encode every image still referenced; delete the rest.
    # (The OPF manifest lists every file, so it doesn't count as a reference; its guide does.)
    referenced = set(cover_paths)
    referenced.update(book.full(r.get("href", "")) for r in book.opf.findall(".//opf:guide/opf:reference", NS))
    for name, data in list(book.files.items()):
        if name.lower().endswith((".xhtml", ".html", ".htm", ".css", ".ncx")):
            text = data.decode("utf-8", "replace")
            for ref in re.findall(r'(?:src|href|xlink:href)\s*=\s*"([^"]+)"', text) + \
                    re.findall(r"url\(\s*['\"]?([^'\")]+)", text):
                target = _resolve(name, ref)
                if target:
                    referenced.add(target)
    renames = {}
    for it in book.items():
        p = book.full(it.get("href"))
        if not (it.get("media-type", "").startswith("image/") or p.lower().endswith(IMAGE_EXT)):
            continue
        if p not in referenced or p not in book.files:
            book.remove_file(p)
            continue
        jpeg, _ = used.get(p) or convert_image(book.files[p], min_side=0)   # the cover and other non-article images
        if jpeg is None:          # unreadable: verify will report it
            continue
        new = p if p.lower().endswith((".jpg", ".jpeg")) else re.sub(r"\.[^./]+$", "", p) + ".jpg"
        while new != p and new in book.files:
            new = re.sub(r"(\.jpg)$", r"_1\1", new)
        book.files.pop(p)
        book.files[new] = jpeg
        it.set("href", posixpath.relpath(new, book.opf_dir or "."))
        it.set("media-type", "image/jpeg")
        if new != p:
            renames[p] = new
    if renames:
        for name, data in list(book.files.items()):
            if not name.lower().endswith((".xhtml", ".html", ".htm", ".css", ".ncx")):
                continue
            text = data.decode("utf-8", "replace")

            def fix(m, name=name):
                target = _resolve(name, m.group(2))
                if target in renames:
                    return m.group(1) + book.rel(name, renames[target]) + m.group(3)
                return m.group(0)

            text = re.sub(r'((?:src|href|xlink:href)\s*=\s*")([^"]+)(")', fix, text)
            book.files[name] = text.encode("utf-8")
        for ref in book.opf.findall(".//opf:guide/opf:reference", NS):
            if book.full(ref.get("href", "")) in renames:
                ref.set("href", posixpath.relpath(renames[book.full(ref.get("href"))], book.opf_dir or "."))

    # 6. Page order: summary first, single-page sections without their one-line menu,
    #    and a banner at the top of each section.
    if book.ncx is not None:
        nav_map = book.ncx.find("ncx:navMap", NS)
        tops = nav_map.findall("ncx:navPoint", NS)
        if len(tops) == 1 and tops[0].findall("ncx:navPoint", NS):   # one root node above the sections
            tops = tops[0].findall("ncx:navPoint", NS)
        menus_to_park = []
        report["dividers"] = report["empty_sections_removed"] = 0
        for nav in tops:
            label = "".join(nav.find("ncx:navLabel/ncx:text", NS).itertext()).strip()
            content = nav.find("ncx:content", NS)
            children = nav.findall("ncx:navPoint", NS)
            if label in single_sections and len(children) == 1:
                menu = book.full(content.get("src").split("#")[0])
                content.set("src", children[0].find("ncx:content", NS).get("src"))
                nav.remove(children[0])
                menus_to_park.append(menu)
            elif label not in single_sections:
                # A section's own page is a divider (C2, 21 Dec): its banner only. Today's
                # Reading lists the articles; the chapter menu keeps them nested under it.
                menu = book.full(content.get("src").split("#")[0])
                if not children:          # every article left the book: so does the section
                    menus_to_park.append(menu)
                    report["empty_sections_removed"] += 1
                    continue
                if make_divider(book, menu):
                    report["dividers"] += 1
            if label in banners:
                target = book.full(content.get("src").split("#")[0])
                divider = label not in single_sections
                kind = "divider" if divider else "banner"
                img_path = posixpath.join(posixpath.dirname(book.opf_path),
                                          f"images/pn-{kind}-{len(book.items())}.jpg")
                book.files[img_path] = banners[label]
                book.add_item(img_path, "image/jpeg", f"pn{kind}")
                root = book.xml(target)
                body = root.find("x:body", NS)
                if body is not None:
                    if divider:            # the page is the picture alone: nothing else on it
                        for child in list(body):
                            body.remove(child)
                        body.text = None
                    div = etree.Element(f"{{{NS['x']}}}div", {"class": f"pn-{kind}"})
                    img = etree.SubElement(div, f"{{{NS['x']}}}img",
                                           {"src": book.rel(target, img_path), "alt": label})
                    if divider:
                        img.set("class", "pn-divider-art")
                        add_divider_css(book, target, root)
                    div.tail = body.text
                    body.text = None
                    body.insert(0, div)
                    book.put_xml(target, root)
        for i, nav in enumerate(book.ncx.iter(f"{{{NS['ncx']}}}navPoint"), start=1):
            nav.set("playOrder", str(i))

        # Calibre's master index, the one-entry menus and its title page leave the book. CrossInk
        # ignores linear="no" and showed them after the glossary (19 Dec), so the paper ends with
        # the glossary. The title page draws the cover as SVG, which the X4 can't show; the cover
        # image stays in the OPF metadata (<meta name="cover">), which CrossInk reads first.
        toc_targets = {book.full(c.get("src").split("#")[0])
                       for c in book.ncx.iter(f"{{{NS['ncx']}}}content")}
        title_pages = cover_pages(book)
        refs = book.spine_paths()
        first_toc = next((i for i, (_, p) in enumerate(refs) if p in toc_targets), 0)
        drop = [p for _, p in refs[:first_toc] if p not in cover_paths and p not in title_pages]
        drop += [p for _, p in refs if p in menus_to_park or p in title_pages]
        report["pages_removed"] = remove_pages(book, set(drop))
        guide = book.opf.find("opf:guide", NS)
        if guide is not None:
            for ref in list(guide):
                # Also any reference to a file that isn't in the book (Calibre's masthead image).
                if (ref.get("type") in ("toc", "masthead")
                        or book.full(ref.get("href", "").split("#")[0]) not in book.files):
                    guide.remove(ref)
            if len(guide) == 0:      # OPF 2.0 wants at least one reference in a guide
                book.opf.remove(guide)

    # 7. Today's Reading: each headline links to its article, now that every page that
    #    leaves the book has left it.
    report["summary_linked"], dropped = link_summary(book)
    if dropped:
        report["summary_entries_dropped"] = report.get("summary_entries_dropped", 0) + dropped

    book.save(path)
    return report


# --------------------------------------------------------------------------
# Verify
# --------------------------------------------------------------------------

def jpeg_info(data):
    """Read the frame header straight from the JPEG markers: SOF0 is baseline, SOF2 progressive."""
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker in (0xD9, 0xDA):
            return None
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return {"sof": marker,
                    "height": int.from_bytes(data[i + 5:i + 7], "big"),
                    "width": int.from_bytes(data[i + 7:i + 9], "big"),
                    "components": data[i + 9]}
        i += 2 + length
    return None


END_MARK = "###"   # plain ASCII: the X4's built-in fonts have no ■ or ∎ (see the runbook)


# The recipe has its own copies of these two (Calibre runs it on its own); keep them in step.
def deck_repeats(deck, paragraph):
    """True if the deck says nothing the first paragraph doesn't (normalized, either one a prefix)."""
    d, p = title_key(deck), title_key(paragraph)
    return not d or (bool(p) and (p.startswith(d) or d.startswith(p)))


def first_paragraph(paragraphs):
    """The first paragraph of article text: not ours (pn-*), not a caption, at least 20 characters."""
    for p in paragraphs:
        if (p.get("class") or "").startswith("pn-"):
            continue
        if any(a.tag.split("}")[-1] in ("figure", "figcaption") for a in p.iterancestors()):
            continue
        text = " ".join("".join(p.itertext()).split())
        if len(title_key(text)) >= 20:
            return text
    return ""


def summary_link_problems(book, page, root, entries, problems):
    """Each entry links once to an article page in the book with the same headline, no two
    entries share a target, and CrossInk keeps the whole href. Returns the linked count."""
    headlines = {}
    for _, p in book.spine_paths():
        for h in book.xml(p).xpath('//x:h1[@class="pn-headline"]', namespaces=NS):
            headlines.setdefault(p, title_key("".join(h.itertext())))
    targets, linked = {}, 0
    for li in entries:
        head = "".join(li.xpath('.//x:span[@class="pn-summary-head"]//text()', namespaces=NS)).strip()
        links = li.xpath(".//x:a[@href]", namespaces=NS)
        if len(links) != 1:
            problems.append(f"the summary entry {head!r} has {len(links)} links, not 1")
            continue
        href = links[0].get("href")
        target = _resolve(page, href)
        if target is None:
            problems.append(f"the summary entry {head!r} links outside the book: {href!r}")
            continue
        if len(href.encode("utf-8")) > CROSSINK_HREF_MAX:
            problems.append(f"the summary entry {head!r} has an href longer than {CROSSINK_HREF_MAX} "
                            f"bytes (CrossInk cuts it): {href!r}")
        if target not in headlines:
            problems.append(f"the summary entry {head!r} links to {target}, which isn't an article in the book")
            continue
        if headlines[target] != title_key(head):
            problems.append(f"the summary entry {head!r} links to an article with another headline ({target})")
        if target in targets:
            problems.append(f"the summary entries {targets[target]!r} and {head!r} link to the same article")
        targets.setdefault(target, head)
        linked += 1
    extra = len(root.xpath("//x:a", namespaces=NS)) - sum(len(li.xpath(".//x:a", namespaces=NS)) for li in entries)
    if extra:
        problems.append(f"the summary has {extra} link(s) outside its entries")
    return linked


def divider_page_problems(book, p, root, problems):
    """A divider page holds its picture and nothing else: one 480x800 JPEG in div.pn-divider,
    no text, no list, no link, and the stylesheet carries its no-margin rule."""
    body = root.find("x:body", NS)
    imgs = root.xpath("//x:img", namespaces=NS)
    if root.xpath("//x:a | //x:li", namespaces=NS):
        problems.append(f"{p}: a section page with an article list or links (it should be a divider)")
    if "".join(body.itertext()).strip() if body is not None else False:
        problems.append(f"{p}: the divider page has text besides its picture")
    if len(imgs) != 1 or imgs[0].getparent().get("class") != "pn-divider" \
            or imgs[0].get("class") != "pn-divider-art" or body is None or len(body) != 1:
        problems.append(f"{p}: the divider page should hold only its picture (div.pn-divider > img.pn-divider-art)")
    elif (info := jpeg_info(book.files.get(_resolve(p, imgs[0].get("src", "")) or "", b""))) is None:
        problems.append(f"{p}: the divider picture is missing or not a JPEG")
    elif (info["width"], info["height"]) != DIVIDER_SIZE:
        problems.append(f"{p}: the divider picture is {info['width']}x{info['height']}, not "
                        f"{DIVIDER_SIZE[0]}x{DIVIDER_SIZE[1]}")
    css = b"".join(book.files.get(_resolve(p, link.get("href")) or "", b"")
                   for link in root.xpath('//x:link[@rel="stylesheet"][@href]', namespaces=NS))
    if b".pn-divider {" not in css:
        problems.append(f"{p}: the stylesheet has no .pn-divider rule (margins would move the picture)")


def divider_problems(book, linear, problems):
    """Section pages are dividers (C2): a banner, no article list, no links. Each is followed by
    its articles, which its chapter entry nests. Returns the number of dividers."""
    kinds = []
    for p in linear:
        root = book.xml(p)
        if root.xpath('//x:h1[@class="pn-headline"]', namespaces=NS):
            kinds.append("article")
        elif root.xpath('//x:p[@class="pn-edition"] | //x:div[@class="pn-myday"]'
                        ' | //x:h2[@class="pn-glossary-outlet"]', namespaces=NS):
            kinds.append("page")
        elif root.xpath('//x:div[@class="pn-divider"]', namespaces=NS):
            kinds.append("divider")
            divider_page_problems(book, p, root, problems)
        elif root.xpath('//x:div[@class="pn-banner"]', namespaces=NS):
            kinds.append("divider")
            problems.append(f"{p}: a section page with a banner, not a divider picture")
        else:
            kinds.append("other")
    nested = {}
    if book.ncx is not None:
        for nav in book.ncx.iter(f"{{{NS['ncx']}}}navPoint"):
            content = nav.find("ncx:content", NS)
            if content is None:
                continue
            kids = [book.full(k.find("ncx:content", NS).get("src", "").split("#")[0])
                    for k in nav.findall("ncx:navPoint", NS) if k.find("ncx:content", NS) is not None]
            nested.setdefault(book.full(content.get("src", "").split("#")[0]), kids)
    count = 0
    for i, (p, kind) in enumerate(zip(linear, kinds)):
        if kind != "divider":
            continue
        count += 1
        following = []
        for q, k in zip(linear[i + 1:], kinds[i + 1:]):
            if k in ("divider", "page"):
                break
            if k == "article":
                following.append(q)
        if not following:
            problems.append(f"{p}: a section divider with no article after it")
        if p not in nested:
            problems.append(f"{p}: a section divider without a chapter entry")
        elif nested[p] != following:
            problems.append(f"{p}: the chapter entry nests {len(nested[p])} article(s), "
                            f"the section has {len(following)}")
    return count


def verify_layout(book):
    """The summary, the end of the book, the decks and the end marks (formatting round 1)."""
    problems, lines = [], []
    linear = [(ref, p) for ref, p in book.spine_paths() if ref.get("linear", "yes") != "no"]

    # The cover stays in the metadata (the X4's sleep screen); Calibre's title page, master index
    # and one-entry menus are out of the book, because CrossInk shows linear="no" pages anyway.
    cover_meta = book.opf.find(".//opf:meta[@name='cover']", NS)
    cover_item = book.item_by_id(cover_meta.get("content")) if cover_meta is not None else None
    if cover_item is None or book.full(cover_item.get("href")) not in book.files:
        problems.append("no cover image in the OPF metadata")
    hidden = [p for ref, p in book.spine_paths() if ref.get("linear", "yes") == "no"]
    if hidden:
        problems.append(f"{len(hidden)} page(s) with linear=\"no\" (the X4 shows them): "
                        + ", ".join(posixpath.basename(p) for p in hidden[:3]))
    if any(posixpath.basename(p) == "titlepage.xhtml" for p in book.files):
        problems.append("Calibre's title page is still in the book")
    for ref in book.opf.findall(".//opf:guide/opf:reference", NS):
        if book.full(ref.get("href", "").split("#")[0]) not in book.files:
            problems.append(f"the guide's {ref.get('type')} reference points at a missing file: {ref.get('href')}")
    last = book.xml(linear[-1][1]) if linear else None
    # div.pn-glossary has no CSS rule, so Calibre renames it; the outlet headings keep theirs.
    if last is None or not last.xpath('//x:h2[@class="pn-glossary-outlet"]', namespaces=NS):
        problems.append("the last page in the reading order isn't the glossary")

    # The summary is the first page read: no <h1>, no ratings; each entry's headline links
    # to its own article (C2, 21 Dec), and CrossInk lists those links under Footnotes.
    first = book.xml(linear[0][1]) if linear else None
    if first is None or not first.xpath('//x:p[@class="pn-edition"]', namespaces=NS):
        problems.append("the first page in the reading order isn't the summary")
    else:
        if first.xpath("//x:h1", namespaces=NS):
            problems.append("the summary has an <h1>")
        if "AllSides" in "".join(first.itertext()):
            problems.append("the summary shows AllSides ratings")
        descs = first.xpath('//x:span[@class="pn-summary-desc"]', namespaces=NS)
        entries = first.xpath('//x:ul[@class="pn-summary-list"]/x:li', namespaces=NS)
        linked = summary_link_problems(book, linear[0][1], first, entries, problems)
        lines.append(f"Summary:  {len(entries)} entries, {linked} linked, {len(descs)} with a summary")
        # It lists exactly the articles in the book, and its count says so.
        listed = sorted(title_key("".join(li.xpath('.//x:span[@class="pn-summary-head"]//text()', namespaces=NS)))
                        for li in entries)
        printed = sorted(title_key("".join(h.itertext()))
                         for _, p in book.spine_paths()
                         for h in book.xml(p).xpath('//x:h1[@class="pn-headline"]', namespaces=NS))
        if listed != printed:
            problems.append(f"the summary lists {len(listed)} entries for {len(printed)} articles in the book"
                            + (f"; not in the book: {sorted(set(listed) - set(printed))[:3]}"
                               if set(listed) - set(printed) else ""))
        edition = "".join(first.xpath('//x:p[@class="pn-edition"]//text()', namespaces=NS))
        m = re.search(r"(\d+) articles", edition)
        if not m or int(m.group(1)) != len(printed):
            problems.append(f"the edition line's count doesn't match the {len(printed)} articles: {edition!r}")

    # Glossary: "In today's issue" counts the articles in the book, by their source lines.
    in_book = {}
    for _, p in book.spine_paths():
        for s in book.xml(p).xpath('//x:p[@class="pn-source-outlet"]', namespaces=NS):
            outlet = re.sub(r"^Source:\s*", "", "".join(s.itertext()).strip())
            in_book[outlet] = in_book.get(outlet, 0) + 1
    for _, p in book.spine_paths():
        root = book.xml(p)
        for h2 in root.xpath('//x:h2[@class="pn-glossary-outlet"]', namespaces=NS):
            name, today = "".join(h2.itertext()).strip(), h2.getnext()
            if today is None or today.get("class") != "pn-glossary-today":
                continue
            m = re.search(r"(\d+) article", "".join(today.itertext()))
            if not m or int(m.group(1)) != in_book.get(name, 0):
                problems.append(f"the glossary counts {m.group(1) if m else '?'} for {name}, "
                                f"the book has {in_book.get(name, 0)}")

    # Section pages: the banner names the section, so Calibre's heading under it is gone.
    for _, p in linear:
        root = book.xml(p)
        if root.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " calibre_feed_title ")]'):
            problems.append(f"{p}: the section name is repeated under the banner")
    dividers = divider_problems(book, [p for _, p in linear], problems)
    lines.append(f"Sections: {dividers} divider page(s)")

    # Source links: break spaces in the visible text only, never in the href.
    for _, p in book.spine_paths():
        for a in book.xml(p).xpath('//x:p[@class="pn-source-link"]/x:a', namespaces=NS):
            href, text = a.get("href", ""), "".join(a.itertext())
            if re.search(r"[\s\u00ad\u200b]", href) or href != link_from_text(text):
                problems.append(f"{p}: source link href {href!r} doesn't match its text {text!r}")
            elif not href.startswith(("http://", "https://")):
                problems.append(f"{p}: source link isn't a web address: {href!r}")

    # Each article: at most one deck, never a repeat of the first paragraph; one end mark before the source.
    decks = 0
    for _, p in book.spine_paths():
        root = book.xml(p)
        sources = root.xpath('//x:div[@class="pn-source"]', namespaces=NS)
        if not sources:
            continue
        for d in root.xpath('//x:p[@class="pn-deck"]', namespaces=NS)[1:]:
            problems.append(f"{p}: more than one deck")
        for d in root.xpath('//x:p[@class="pn-deck"]', namespaces=NS)[:1]:
            decks += 1
            if deck_repeats("".join(d.itertext()), first_paragraph(root.xpath("//x:p", namespaces=NS))):
                problems.append(f"{p}: the deck repeats the first paragraph")
        marks = root.xpath('//x:p[@class="pn-end"]', namespaces=NS)
        if len(marks) != 1:
            problems.append(f"{p}: {len(marks)} end marks, not 1")
        elif "".join(marks[0].itertext()).strip() != END_MARK:
            problems.append(f"{p}: the end mark isn't {END_MARK}")
        else:
            order = list(root.iter())
            if order.index(marks[0]) > order.index(sources[0]):
                problems.append(f"{p}: the end mark comes after the source line")
    lines.append(f"Decks:    {decks}")

    # My Day, when the paper has one: right after the summary, with no article markup.
    for i, (_, p) in enumerate(linear):
        root = book.xml(p)
        if not root.xpath('//x:div[@class="pn-myday"]', namespaces=NS):
            continue
        if i != 1:
            problems.append(f"My Day is page {i + 1} of the reading order, not page 2 (right after the summary)")
        text = "".join(root.itertext())
        weather = ("unavailable" if "Weather unavailable" in text
                   else "shown" if root.xpath('//x:p[@class="pn-myday-line"]', namespaces=NS) else "not configured")
        checks = len(root.xpath('//x:span[@class="pn-myday-check"]', namespaces=NS))
        if "Homelab status unavailable" in text:
            homelab = "unavailable"
        elif root.xpath('//x:p[@class="pn-myday-status"]', namespaces=NS):
            homelab = f"shown, {checks} CHECK"
        else:
            homelab = "not configured"
        lines.append(f"My Day:   page {i + 1}, weather {weather}, homelab {homelab}")
        break
    else:
        lines.append("My Day:   none")
    return problems, lines


def verify_safety(path):
    """The X4-safety checks: a readable EPUB, images the X4 can decode, no fonts.

    Returns (errors, lines, images, book); each error is (file or None, message), and book is
    None if the file can't be read at all. These protect the reader itself: the build repairs
    what it can and stops only if one is still there."""
    errors, lines, images = [], [], 0
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED \
                    or z.read("mimetype") != b"application/epub+zip":
                errors.append((None, "the mimetype entry isn't first, stored and 'application/epub+zip'"))
        book = Epub(path)
    except Exception as e:  # noqa: BLE001 - any failure here means the file can't be read as an EPUB
        return [(None, f"not a readable EPUB: {e}")], lines, images, None

    strict = book.etree.XMLParser(resolve_entities=False)
    for it in book.items():
        if book.full(it.get("href")) not in book.files:
            errors.append((None, f"manifest lists a missing file: {it.get('href')}"))
    ids = {it.get("id") for it in book.items()}
    refs = book.spine.findall("opf:itemref", NS)
    if not refs:
        errors.append((None, "the spine is empty"))
    for ref in refs:
        if ref.get("idref") not in ids:
            errors.append((None, f"spine item {ref.get('idref')} isn't in the manifest"))
    for _, p in book.spine_paths():
        if p in book.files:
            try:
                book.etree.fromstring(book.files[p], strict)
            except book.etree.XMLSyntaxError as e:
                errors.append((None, f"{p} isn't well-formed XHTML: {e}"))

    for name, data in sorted(book.files.items()):
        low = name.lower()
        if low.endswith(FONT_EXT):
            errors.append((name, f"font file in the book: {name}"))
        if low.endswith(IMAGE_EXT) or data[:2] == b"\xff\xd8" or data[:8] == b"\x89PNG\r\n\x1a\n":
            images += 1
            info = jpeg_info(data)
            if not info:
                errors.append((name, f"not a JPEG: {name}"))
                continue
            kind = {0xC0: "baseline", 0xC2: "progressive"}.get(info["sof"], f"SOF{info['sof'] - 0xC0}")
            lines.append(f"  {name}: {kind}, {info['components']} component(s), {info['width']}x{info['height']}")
            if info["sof"] != 0xC0:
                errors.append((name, f"{name}: {kind} JPEG, not baseline"))
            if info["components"] != 1:
                errors.append((name, f"{name}: {info['components']} colour components, not grayscale"))
            if info["width"] > 480 or info["height"] > 800:
                errors.append((name, f"{name}: {info['width']}x{info['height']} is larger than 480x800"))
        if low.endswith(".css") and re.search(rb"@font-face", data, re.I):
            errors.append((name, f"@font-face in {name}"))
    for it in book.items():
        if it.get("media-type", "").startswith(FONT_TYPES):
            errors.append((book.full(it.get("href")), f"font in the manifest: {it.get('href')}"))
    return errors, lines, images, book


def verify_content(book, paper):
    """The content checks: neutrality rules, balance, counts and layout. Warnings only:
    the paper always publishes (ADR 0010)."""
    warnings = []
    rules = paper.get("skip", {})
    buckets = {b: 0 for b in BUCKETS}
    articles = 0
    for _, p in book.spine_paths():
        root = book.xml(p)
        for a in root.xpath('//x:p[@class="pn-source-link"]/x:a', namespaces=NS):
            articles += 1
            url = a.get("href", "")
            for pat in rules.get("url_patterns", []):
                if re.search(pat, url, re.I):
                    warnings.append(f"skipped content in the book ({pat}): {url}")
        for h in root.xpath('//x:h1[@class="pn-headline"]', namespaces=NS):
            title = "".join(h.itertext())
            for pat in rules.get("title_patterns", []):
                if re.search(pat, title, re.I):
                    warnings.append(f"skipped headline in the book ({pat}): {title}")
        # Calibre renames classes it has no rule for, so read the rating from the byline text.
        for by in root.xpath('//x:p[@class="pn-byline"]', namespaces=NS):
            m = re.search(r"AllSides: (Lean Left|Lean Right|Left|Right|Center)", "".join(by.itertext()))
            if m:
                buckets[ALLSIDES[m.group(1)]] += 1
    if len(set(buckets.values())) > 1:
        warnings.append(f"Politics is unbalanced: {buckets}")
    layout_warnings, layout_lines = verify_layout(book)
    warnings += layout_warnings
    if paper.get("my_day") and "My Day:   none" in layout_lines:
        warnings.append("paper.yaml has my_day, but the book has no My Day page (div.pn-myday)")
    return warnings, articles, buckets, layout_lines


def verify_epub(path, paper):
    """Every rule, checked in the finished file. Returns (errors, warnings, report):
    errors are X4-safety problems (file, message); warnings are content problems."""
    errors, image_lines, images, book = verify_safety(path)
    if book is None:
        return errors, [], [f"File:     {os.path.basename(path)}", "Not a readable EPUB"]
    warnings, articles, buckets, layout_lines = verify_content(book, paper)

    title = book.opf.find(".//dc:title", NS)
    series = book.opf.find(".//opf:meta[@name='calibre:series']", NS)
    index = book.opf.find(".//opf:meta[@name='calibre:series_index']", NS)
    toc = []
    if book.ncx is not None:
        nav_map = book.ncx.find("ncx:navMap", NS)
        for nav in nav_map.findall("ncx:navPoint", NS):
            toc.append("".join(nav.find("ncx:navLabel/ncx:text", NS).itertext()).strip())
    report = [
        f"File:     {os.path.basename(path)}",
        f"Title:    {title.text if title is not None else '?'}",
        f"Series:   {series.get('content') if series is not None else '?'}"
        f" #{index.get('content') if index is not None else '?'}",
        f"Contents: {' | '.join(toc)}",
        f"Articles: {articles} with a source line; Politics by AllSides group: "
        f"{', '.join(f'{BUCKET_LABEL[b]} {n}' for b, n in buckets.items())}",
        *layout_lines,
        f"Images:   {images}",
        *image_lines,
        f"Fonts:    {'none' if not any('font' in m for _, m in errors) else 'FOUND'}",
    ]
    return errors, warnings, report


def drop_image(book, target):
    """Take one image out of the book, with every <img> or SVG <image> that shows it."""
    for name in [n for n in book.files if n.lower().endswith((".xhtml", ".html", ".htm"))]:
        root = book.xml(name)
        hits = [el for el in root.xpath("//x:img|//svg:image", namespaces=NS)
                if _resolve(name, el.get("src") or el.get(f"{{{NS['xlink']}}}href") or "") == target]
        for el in hits:
            _drop(el)
        if hits:
            book.put_xml(name, root)
    for meta in book.opf.findall(".//opf:meta[@name='cover']", NS):
        it = book.item_by_id(meta.get("content"))
        if it is not None and book.full(it.get("href")) == target:
            meta.getparent().remove(meta)
    book.remove_file(target)


def repair_epub(path, errors):
    """Fix the X4-safety errors that can be fixed: drop a bad image, remove fonts and @font-face.
    Returns what was done; problems with no file (a broken EPUB) can't be repaired here."""
    book = Epub(path)
    done = []
    for name in sorted({n for n, _ in errors if n}):
        if name not in book.files:
            continue
        low = name.lower()
        if low.endswith(".css"):
            css = book.files[name].decode("utf-8", "replace")
            book.files[name] = re.sub(r"@font-face\s*\{[^}]*\}", "", css, flags=re.I).encode("utf-8")
            done.append(f"removed @font-face from {name}")
        elif low.endswith(FONT_EXT) or (book.item_by_path(name) is not None and
                                        book.item_by_path(name).get("media-type", "").startswith(FONT_TYPES)):
            book.remove_file(name)
            done.append(f"removed font {name}")
        else:
            drop_image(book, name)
            done.append(f"dropped image {name}")
    if done:
        book.save(path)
    return done


# --------------------------------------------------------------------------
# Library (through the running calibre-server, so it never sees a stale database)
# --------------------------------------------------------------------------

def calibredb(*args, check=True):
    cmd = ["calibredb", "--with-library", LIBRARY_URL, *args]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])} {args[0]} failed: {res.stderr.strip()[-500:]}")
    return res.stdout


def library_issues(series):
    out = calibredb("list", "--fields", "title,series,series_index", "--for-machine",
                    "--search", f'series:"={series}"')
    return json.loads(out or "[]")


def read_state():
    try:
        with open(os.path.join(STATE_DIR, "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"last_issue": 0}


def _printed_days(state):
    """state["printed"] as {date: [keys]}, skipping anything malformed (an old or hand-edited file)."""
    days = {}
    raw = state.get("printed")
    if not isinstance(raw, dict):
        return days
    for day, keys in raw.items():
        try:
            d = dt.date.fromisoformat(str(day))
        except ValueError:
            continue
        if isinstance(keys, list):
            days[d] = [k for k in keys if isinstance(k, str) and k]
    return days


def printed_before(state, date, keep_days=PRINTED_KEEP_DAYS):
    """{URL or title key: "YYYY-MM-DD"} for the articles of the issues printed in the
    `keep_days` days before `date`. The day itself isn't included, so `build --force`
    rebuilds an issue with its own articles. A state without "printed" gives {}."""
    out = {}
    for d, keys in sorted(_printed_days(state).items(), reverse=True):   # newest day wins
        if date - dt.timedelta(days=keep_days) <= d < date:
            for k in keys:
                out.setdefault(k, d.isoformat())
    return out


def remember_printed(state, plan, date, keep_days=PRINTED_KEEP_DAYS):
    """Record this issue's articles (the lead too) under its date, replacing an earlier build
    of the same day, and forget days more than `keep_days` before the newest. In place."""
    keys = []
    for a in ([plan["lead"]] if plan.get("lead") else []) + [a for s in plan["sections"] for a in s["articles"]]:
        keys += [a["url"], title_key(a["title"])]
    days = _printed_days(state)
    days[date] = keys
    newest = max(days)
    state["printed"] = {d.isoformat(): k for d, k in sorted(days.items())
                        if d >= newest - dt.timedelta(days=keep_days)}
    return state


def write_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = os.path.join(STATE_DIR, "state.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, os.path.join(STATE_DIR, "state.json"))


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def today(paper):
    return dt.datetime.now(ZoneInfo(paper["schedule"]["timezone"])).date()


def calibre_failures(stdout, max_lines=40):
    """Calibre's lines about failed articles, each followed by its traceback.

    The traceback tells a refused page (an HTTP error in pn_download) from a recipe error
    (in pn_article). Downloads run in parallel, so the traceback is looked for in the next
    few lines; it ends at a blank line that doesn't start a chained exception."""
    lines, out = stdout.splitlines(), []
    for i, line in enumerate(lines):
        if not re.search(r"(?i)^(failed to download|aborted download|.*article download failed)", line):
            continue
        out.append(line)
        if not line.startswith("Failed to download article:"):
            continue
        start = next((j for j in range(i + 1, min(i + 10, len(lines)))
                      if lines[j].startswith("Traceback (most recent call last):")), None)
        if start is None:
            out.append("    (no traceback in Calibre's log)")
            continue
        end = start + 1
        while end < len(lines):
            if not lines[end].strip():
                nxt = next((x for x in lines[end + 1:end + 3] if x.strip()), "")
                if not nxt.startswith(("During handling", "The above exception", "Traceback")):
                    break
            end += 1
        tb = lines[start:end]
        if len(tb) > max_lines:
            tb = tb[:3] + [f"... ({len(tb) - max_lines + 3} lines cut)"] + tb[-(max_lines - 4):]
        out += ["    " + t for t in tb]
    return out


class CalibreError(RuntimeError):
    """ebook-convert crashed, ended with an error, or left no EPUB. Its message fits in one log
    line; `stderr` is the end of what ebook-convert printed."""

    def __init__(self, returncode, stderr=""):
        if returncode < 0:
            try:
                name = signal.Signals(-returncode).name
            except ValueError:
                name = f"signal {-returncode}"
            self.verb, self.reason = "crashed", name
        else:
            self.verb = "failed"
            self.reason = f"exit code {returncode}" if returncode else "no EPUB"
        self.stderr = stderr.strip()[-1500:]
        super().__init__(f"Calibre {self.verb} ({self.reason})")


def run_calibre(paper, plan, date, issue, title, work, timeout=PASS_LIMIT):
    """plan -> EPUB with ebook-convert and the recipe. Returns the EPUB's path.

    Each pass gets its own `work` folder, so an earlier pass's EPUB survives a later one.
    Calibre's temporary files go there too, and leave with the build's work folder.
    Raises CalibreError if ebook-convert fails, and subprocess.TimeoutExpired if it takes longer
    than `timeout` seconds. Any other error isn't Calibre's, and stops the build."""
    plan_path = os.path.join(work, "plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(recipe_plan(paper, plan), f)
    cover = os.path.join(work, "cover.jpg")
    with open(cover, "wb") as f:
        f.write(make_cover(paper, plan))
    out = os.path.join(work, file_name(paper, date))
    if os.path.exists(out):
        os.remove(out)
    calibre_tmp = os.path.join(work, "calibre-tmp")
    os.makedirs(calibre_tmp, exist_ok=True)
    env = dict(os.environ, POCKET_NEWS_PLAN=plan_path, POCKET_NEWS_STYLE=STYLE,
               CALIBRE_TEMP_DIR=calibre_tmp)
    cmd = ["ebook-convert", RECIPE, out,
           "--title", title, "--authors", paper["name"], "--publisher", paper["name"],
           "--series", paper["name"], "--series-index", str(issue),
           "--pubdate", date.isoformat(), "--language", "en",
           "--cover", cover, "--epub-version", "2", "--no-default-epub-cover",
           "--output-profile", "generic_eink",
           "--verbose"]   # Calibre logs each failed article's traceback at debug level only
    log("running ebook-convert")
    res = subprocess.run(cmd, env=env, timeout=timeout, capture_output=True, text=True)
    sys.stdout.write("".join(line + "\n" for line in calibre_failures(res.stdout))[-20000:])
    if res.returncode != 0 or not os.path.exists(out):
        raise CalibreError(res.returncode, res.stderr)
    return out


def calibre_pass(attempt, work, deadline, timeout, convert, tries=1):
    """Run one pass, `convert(folder, timeout)`, and return (EPUB path, the crash it recovered
    from or None). With `tries=2` a CalibreError gets a second try, if there's time for one.

    Each try has its own folder, and a failed one is deleted at once: /tmp is small, and a
    crashed ebook-convert may not have cleaned up. Every line it logs has "pass N:" in it."""
    crash = None
    for n in range(1, tries + 1):
        folder = os.path.join(work, f"pass{attempt}" + (f"-try{n}" if n > 1 else ""))
        os.makedirs(folder)
        try:
            return convert(folder, timeout), crash
        except CalibreError as e:
            crash = e
            log(f"WARNING: pass {attempt}: {e}")
            for line in e.stderr.splitlines():
                log(f"pass {attempt}: ebook-convert: {line}")
            shutil.rmtree(folder, ignore_errors=True)
        if n < tries:
            timeout = pass_timeout(deadline, time.monotonic())
            if timeout is None:
                log(f"pass {attempt}: no second try, less than {MIN_PASS // 60} minutes left")
                break
            log(f"pass {attempt}: trying once more")
    raise crash


def printed_links(path):
    """The article addresses that made it into the book (from each source line's text)."""
    book = Epub(path)
    links = set()
    for _, p in book.spine_paths():
        root = book.xml(p)
        for a in root.xpath('//x:p[contains(@class, "pn-source-link")]/x:a', namespaces=NS):
            links.add(link_from_text("".join(a.itertext())))
    return links


def pass_timeout(deadline, now):
    """Seconds the next Calibre pass may take, or None when there's no time to start one.
    `deadline` and `now` are time.monotonic() values."""
    left = deadline - now
    if left < MIN_PASS:
        return None
    return min(PASS_LIMIT, left)


def same_day_issues(existing, title):
    """The library's issues with this issue's title (the title is the date and weekday)."""
    return [b for b in existing if b.get("title") == title]


def remove_work_folders(root=WORK_ROOT):
    """Delete build work folders a stopped build left behind (a killed build skips its own
    clean-up). Only call it holding the build lock, or after the build's processes are gone."""
    try:
        names = sorted(n for n in os.listdir(root) if n.startswith("build-"))
    except FileNotFoundError:
        return []
    for name in names:
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)
    return names


def cmd_check(args):
    paper = load_paper(args.paper)
    errors = check_paper(paper)
    for e in errors:
        print(f"ERROR {e}")
    if not errors:
        total = 1 + sum(s["max_articles"] for s in paper["sections"])
        print(f"paper.yaml OK: {len(paper['sections'])} sections, "
              f"{sum(1 for _ in all_feeds(paper))} feeds, up to {total} articles")
    return 1 if errors else 0


def cmd_plan(args):
    paper = load_paper(args.paper)
    errors = check_paper(paper)
    if errors:
        for e in errors:
            print(f"ERROR {e}")
        return 1
    date = dt.date.fromisoformat(args.date) if args.date else today(paper)
    plan = make_plan(paper, date, issue=0, printed=printed_before(read_state(), date))
    print(f"\n{plan['title']}  ({plan['article_count']} articles)")
    if plan["lead"]:
        print(f"\n{plan['lead_section']}\n  {plan['lead']['title']}  [{plan['lead']['outlet']}]")
    for s in plan["sections"]:
        print(f"\n{s['name']}")
        for a in s["articles"]:
            extra = f" · AllSides {a['allsides']}" if s["show_ratings"] else ""
            print(f"  {a['title'][:90]}  [{a['outlet']}{extra}]")
    if plan["balance"]:
        print(f"\nBalance: {plan['balance']}")
    print(f"\nLeft out (skip rules, feed filters, printed before): {len(plan['skipped'])}")
    for s in plan["skipped"][:80]:
        print(f"  {s['section']}: {s['title'][:70]}  ({s['reason']})")
    if plan["failed_feeds"]:
        print(f"\nFailed feeds: {', '.join(f['feed'] for f in plan['failed_feeds'])}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=2)
    return 0


def cmd_build(args):
    paper = load_paper(args.paper)
    errors = check_paper(paper)
    if errors:
        for e in errors:
            log(f"ERROR {e}")
        return 1
    # Calibre passes stop here; the rest of BUILD_LIMIT is for finishing (see BUILD_LIMIT).
    deadline = time.monotonic() + BUILD_LIMIT - FINISH_RESERVE
    date = dt.date.fromisoformat(args.date) if args.date else today(paper)
    title = issue_title(paper, date)

    os.makedirs(WORK_ROOT, exist_ok=True)
    with open(os.path.join(WORK_ROOT, "build.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another build is running; not starting a second one")
            return 1
        stale = remove_work_folders()
        if stale:
            log(f"removed {len(stale)} work folder(s) left by a stopped build: {', '.join(stale)}")

        state = read_state()
        existing = library_issues(paper["name"]) if args.library else []
        same_day = same_day_issues(existing, title)
        if same_day and not args.force:
            log(f"{title} is already in the library; use --force to rebuild it")
            return 0
        if same_day:
            issue = int(float(same_day[0].get("series_index") or 0)) or state["last_issue"]
        else:
            issue = max([state.get("last_issue", 0)] +
                        [int(float(b.get("series_index") or 0)) for b in existing]) + 1

        printed = printed_before(state, date)
        log(f"building {title}, issue {issue}")
        if printed:
            days = sorted(set(printed.values()))
            log(f"memory: leaving out articles printed on {len(days)} earlier day(s), {days[0]} to {days[-1]}")
        state["last_attempt"] = dt.datetime.now(dt.timezone.utc).isoformat()
        work = tempfile.mkdtemp(prefix="build-", dir=WORK_ROOT)
        try:
            # Feeds are fetched once; each pass reuses them.
            cache = {}

            def cached_fetch(url):
                if url not in cache:
                    try:
                        cache[url] = (True, fetch_entries(url))
                    except Exception as e:  # noqa: BLE001 - remembered and raised again below
                        cache[url] = (False, e)
                ok, value = cache[url]
                if not ok:
                    raise value
                return value

            # My Day is made once, before the passes. Weather trouble is a line on the page
            # and a warning here, never a failure (ADR 0010: the paper always publishes).
            my_day = None
            if paper.get("my_day"):
                weather, reason = fetch_weather(paper, date)
                if reason:
                    log(f"WARNING: weather unavailable this morning: {reason}")
                else:
                    alerts = "unavailable" if weather["alerts"] is None else len(weather["alerts"])
                    log(f"weather: {len(weather['lines'])} forecast line(s), alerts: {alerts}")
                status = None
                if paper["my_day"].get("homelab"):
                    status, reason = read_status(paper)
                    if reason:
                        log(f"WARNING: homelab status unavailable: {reason}")
                    else:
                        checks = [t for ok, t, _ in homelab_lines(paper, status) if not ok]
                        log(f"homelab status from {status['generated']}: "
                            + (f"CHECK {'; '.join(checks)}" if checks else "all OK"))
                        off = [k for k, v in status.items() if isinstance(v, dict) and v.get("checked") is False]
                        if off:
                            log(f"homelab status: not checked on this server: {', '.join(off)}")
                my_day = my_day_page(paper, weather, status)

            # An article that can't be downloaded is replaced, and Politics rebalanced,
            # by choosing again without it and running Calibre again (up to 3 passes).
            # A later pass that can't start or finish in time leaves the last good pass to
            # publish, without its missing articles, and so does one in which Calibre crashes.
            # A crash in the first pass gets one more try; only a first pass that fails stops the paper.
            exclude = set()
            published, crashes = None, []       # crashes: for last_result in state.json
            plan = out = None
            for attempt in range(1, 4):
                timeout = pass_timeout(deadline, time.monotonic())
                if timeout is None and out is not None:
                    log(f"pass {attempt}: not started, less than {MIN_PASS // 60} minutes left; "
                        "publishing the last pass without the missing article(s)")
                    break
                new_plan = make_plan(paper, date, issue, fetch=cached_fetch, exclude=frozenset(exclude),
                                     printed=printed)
                new_plan["my_day"] = my_day
                if new_plan["article_count"] == 0:
                    raise RuntimeError("no articles at all; nothing to publish")

                def convert(folder, limit, new_plan=new_plan):
                    return run_calibre(paper, new_plan, date, issue, title, folder, timeout=limit)

                try:
                    new_out, crash = calibre_pass(attempt, work, deadline, timeout or MIN_PASS, convert,
                                                  tries=2 if out is None else 1)
                except CalibreError as e:
                    if out is None:
                        raise RuntimeError(f"pass {attempt}: {e}") from e
                    log(f"pass {attempt}: publishing pass {published} without its missing article(s)")
                    crashes.append(f"Calibre {e.verb} in pass {attempt} ({e.reason}), published pass {published}")
                    break
                except subprocess.TimeoutExpired as e:
                    if out is None:
                        raise RuntimeError(f"pass {attempt}: ebook-convert was stopped after "
                                           f"{e.timeout:.0f} s") from e
                    log(f"pass {attempt}: ebook-convert was stopped after {e.timeout:.0f} s; "
                        "publishing the last pass without the missing article(s)")
                    break
                if crash:
                    crashes.append(f"Calibre {crash.verb} in pass {attempt} ({crash.reason}), second try worked")
                plan, out, published = new_plan, new_out, attempt
                wanted = {a["url"] for a in ([plan["lead"]] if plan["lead"] else [])
                          + [a for s in plan["sections"] for a in s["articles"]]}
                missing = wanted - printed_links(out)
                if not missing:
                    break
                log(f"pass {attempt}: {len(missing)} article(s) could not be downloaded"
                    + ("; choosing replacements" if attempt < 3 else "; publishing without them"))
                exclude |= missing
                plan["failed_articles"] = sorted(missing)

            singles = {s["name"] for s in recipe_plan(paper, plan)["sections"] if s["single"]}
            # Banners for the one-page parts, a full-page divider picture for each section.
            art = {s["name"]: s.get("divider_art") for s in paper["sections"]}
            banners = {}
            for s in recipe_plan(paper, plan)["sections"]:
                if s["single"]:
                    banners[s["name"]] = make_banner(paper, s["name"])
                    continue
                banners[s["name"]], art_warnings = make_divider_page(paper, s["name"], art.get(s["name"]))
                for w in art_warnings:
                    log(f"WARNING: {w}")
            # The final article list: what was downloaded, then balanced (ADR 0010).
            drop_missing(plan, missing)
            trimmed, notes = rebalance(paper, plan)
            # The cover was drawn before the last pass; draw it again from the final article list,
            # so it never shows a lead story (or a section) that didn't make it into the book.
            pp = postprocess_epub(out, banners, singles, int(paper.get("max_images_per_article", 2)),
                                  final_plan=plan, remove_urls={a["url"] for a in trimmed}, notes=notes,
                                  cover=make_cover(paper, plan))
            log(f"post-processing: {pp}")
            # The paper always publishes: content problems are warnings. X4-safety problems are
            # repaired (a bad image dropped, fonts removed); only one that survives the repair stops it.
            errors, warnings, report = verify_epub(out, paper)
            for line in report:
                log(line)
            if errors:
                for _, msg in errors:
                    log(f"X4-SAFETY: {msg}")
                for done in repair_epub(out, errors):
                    log(f"repair: {done}")
                errors, warnings, report = verify_epub(out, paper)
                if errors:
                    for _, msg in errors:
                        log(f"VERIFY FAILED after repair: {msg}")
                    raise RuntimeError("the EPUB isn't safe for the X4, even after repair")
                log("repair: the EPUB passes the X4-safety checks now")
            for w in warnings:
                log(f"VERIFY WARNING: {w}")

            if args.out:
                os.makedirs(args.out, exist_ok=True)
                shutil.copy2(out, os.path.join(args.out, os.path.basename(out)))
                log(f"copied to {os.path.join(args.out, os.path.basename(out))}")
            if args.library:
                for b in same_day:
                    calibredb("remove", "--permanent", str(b["id"]))
                calibredb("add", "--title", title, "--authors", paper["name"],
                          "--series", paper["name"], "--series-index", str(issue),
                          "--languages", "eng", out)
                issues = sorted(library_issues(paper["name"]),
                                key=lambda b: float(b.get("series_index") or 0), reverse=True)
                old = [str(b["id"]) for b in issues[int(paper.get("keep_issues", 7)):]]
                if old:
                    calibredb("remove", "--permanent", ",".join(old))
                    log(f"deleted {len(old)} old issue(s)")
                state.update(last_issue=issue, last_success=date.isoformat(),
                             last_result="; ".join([f"ok: {plan['article_count']} articles, "
                                                    f"{len(warnings)} warning(s)"] + crashes),
                             failed_feeds=[f["feed"] for f in plan["failed_feeds"]])
                # Only a library build is remembered; a --no-library test build never is.
                remember_printed(state, plan, date)
                write_state(state)
            log(f"done: {title}, {plan['article_count']} articles, "
                f"{len(plan['failed_feeds'])} failed feed(s), {len(plan['skipped'])} skipped")
            return 0
        except Exception as e:  # noqa: BLE001 - logged and reported to the scheduler
            log(f"build failed: {e}")
            if args.library:
                state["last_result"] = f"failed: {e}"
                write_state(state)
            return 1
        finally:
            shutil.rmtree(work, ignore_errors=True)


def cmd_verify(args):
    paper = load_paper(args.paper)
    errors, warnings, report = verify_epub(args.epub, paper)
    print("\n".join(report))
    for w in warnings:
        print(f"WARN {w}")
    for _, msg in errors:
        print(f"FAIL {msg}")
    if errors:
        print(f"{len(errors)} X4-safety problem(s), {len(warnings)} warning(s)")
    elif warnings:
        print(f"OK for the X4, with {len(warnings)} content warning(s)")
    else:
        print("OK: every check passed")
    return 1 if errors else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paper", default=PAPER, help="path to paper.yaml")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    p = sub.add_parser("plan")
    p.add_argument("--date")
    p.add_argument("--json", help="also write the plan to this file")
    b = sub.add_parser("build")
    b.add_argument("--date")
    b.add_argument("--force", action="store_true", help="rebuild an issue that already exists")
    b.add_argument("--out", help="also copy the EPUB to this folder")
    b.add_argument("--no-library", dest="library", action="store_false",
                   help="don't add it to the library (a test build)")
    v = sub.add_parser("verify")
    v.add_argument("epub")
    args = ap.parse_args(argv)
    return {"check": cmd_check, "plan": cmd_plan, "build": cmd_build, "verify": cmd_verify}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
