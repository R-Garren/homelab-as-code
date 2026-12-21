"""Feeds and selection (C1): per-feed filters and windows, the time zone, the memory of printed articles."""

import contextlib
import copy
import datetime as dt
import io
import os
import time
import unittest

from newsapp import NOW, REPO, UTC, build

PAPER_YAML = os.path.join(REPO, "stacks", "news", "paper.yaml")
NOW_UTC = NOW.astimezone(UTC)


def real_paper():
    return copy.deepcopy(build.load_paper(PAPER_YAML))


def feed(paper, name):
    return next(f for _, f in build.all_feeds(paper) if f["name"] == name)


def entry(title, hours_old, url=None, tags=(), now=NOW_UTC):
    """A feed entry the way feedparser gives it: published_parsed is a UTC struct_time."""
    published = now - dt.timedelta(hours=hours_old)
    return {"title": title, "link": url or "https://example.com/" + build.title_key(title).replace(" ", "-"),
            "published_parsed": published.utctimetuple(), "summary": "", "tags": [{"term": t} for t in tags]}


def item(title, categories=()):
    return {"title": title, "url": "https://example.com/a", "categories": list(categories)}


class CheckFeedSettings(unittest.TestCase):
    def errors_with(self, **settings):
        p = real_paper()
        feed(p, "Polygon").update(settings)
        return build.check_paper(p)

    def test_the_real_paper_passes(self):
        self.assertEqual(build.check_paper(real_paper()), [])

    def test_a_good_filter(self):
        self.assertEqual(self.errors_with(filter={"keep_titles": ["a"], "skip_titles": ["b"],
                                                  "skip_categories": ["Deals"]}), [])

    def test_bad_filters(self):
        cases = {
            "not a mapping": (["x"], "filter must be a mapping"),
            "empty": ({}, "filter must be a mapping"),
            "unknown key": ({"skip_authors": ["x"]}, "unknown key 'skip_authors'"),
            "not a list": ({"skip_titles": "review"}, "filter.skip_titles must be a list"),
            "empty list": ({"skip_categories": []}, "filter.skip_categories must be a list"),
            "empty string": ({"keep_titles": [" "]}, "filter.keep_titles must be a list"),
            "a number": ({"skip_categories": [3]}, "filter.skip_categories must be a list"),
            "bad pattern": ({"skip_titles": ["(unclosed"]}, "filter.skip_titles: bad pattern '(unclosed'"),
        }
        for name, (value, message) in cases.items():
            with self.subTest(name):
                errors = self.errors_with(filter=value)
                self.assertEqual(len(errors), 1, errors)
                self.assertTrue(errors[0].startswith("Play / Polygon: "), errors)
                self.assertIn(message, errors[0])

    def test_max_age_hours(self):
        for good in (1, 36, 96, 168, 12.5):
            with self.subTest(good=good):
                self.assertEqual(self.errors_with(max_age_hours=good), [])
        for bad in (0, -1, 169, "96", None, True):
            with self.subTest(bad=bad):
                self.assertEqual(self.errors_with(max_age_hours=bad),
                                 ["Play / Polygon: max_age_hours must be a number of hours from 1 to 168"])

    def test_the_papers_max_age_hours(self):
        p = real_paper()
        p["max_age_hours"] = 200
        self.assertEqual(build.check_paper(p), ["max_age_hours must be a number of hours from 1 to 168"])

    def test_the_memory_outlasts_the_longest_window(self):
        self.assertGreater(build.PRINTED_KEEP_DAYS * 24, build.MAX_AGE_LIMIT_HOURS)

    def test_summary_max_chars(self):
        p = real_paper()
        self.assertEqual(p["summary_max_chars"], 160)
        for good in (60, 160, 220):
            p["summary_max_chars"] = good
            self.assertEqual(build.check_paper(p), [], good)
        for bad in (59, 221, 160.0, "160", True, None):
            p["summary_max_chars"] = bad
            with self.subTest(value=bad):
                self.assertIn("summary_max_chars must be a whole number from 60 to 220", build.check_paper(p))
        del p["summary_max_chars"]                       # the default: 160
        self.assertEqual(build.check_paper(p), [])

    def test_page_user_agent(self):
        for good in ("browser", "pocket-news"):
            self.assertEqual(self.errors_with(page_user_agent=good), [])
        self.assertEqual(self.errors_with(page_user_agent="chrome"),
                         ["Play / Polygon: page_user_agent must be one of browser, pocket-news"])


class FilterReason(unittest.TestCase):
    def test_no_filter(self):
        self.assertIsNone(build.filter_reason(item("Anything"), None))
        self.assertIsNone(build.filter_reason(item("Anything"), {}))

    def test_keep_titles(self):
        flt = {"keep_titles": ["Wall Street"]}
        self.assertIsNone(build.filter_reason(item("Stocks slip on wall street"), flt))
        self.assertEqual(build.filter_reason(item("Copper mine spill"), flt),
                         "filter: title matches none of keep_titles")

    def test_skip_categories_match_exactly_case_ignored(self):
        flt = {"skip_categories": ["Policy & Society"]}
        self.assertEqual(build.filter_reason(item("x", [" policy & society "]), flt), "filter: category Policy & Society")
        self.assertIsNone(build.filter_reason(item("x", ["Policy"]), flt))

    def test_skip_titles(self):
        flt = {"skip_titles": [r"\breview\b"]}
        self.assertEqual(build.filter_reason(item("Gadget Review: a phone"), flt), r"filter: title matches \breview\b")
        self.assertIsNone(build.filter_reason(item("Reviewers praise a phone"), flt))


class RealFilters(unittest.TestCase):
    """paper.yaml's own filters against real headlines from 21 Dec 2026."""

    def check(self, name, dropped, kept, categories=None):
        flt = feed(real_paper(), name)["filter"]
        for title in dropped:
            with self.subTest(feed=name, drop=title):
                self.assertIsNotNone(build.filter_reason(item(title, (categories or {}).get(title, ())), flt))
        for title in kept:
            with self.subTest(feed=name, keep=title):
                self.assertIsNone(build.filter_reason(item(title, (categories or {}).get(title, ())), flt))

    def test_abc_keeps_market_stories_only(self):
        self.check("ABC News Business",
                   dropped=["Capital One Financial buying Cars.com in deal valued at $993 million",
                            "A copper mine is still spilling contaminated water into a Chilean river, official says"],
                   kept=["How major US stock indexes fared Thursday 12/17/2026",
                         "Nvidia and other AI stocks lead Wall Street higher again",
                         "Asian benchmarks mostly rise after an AI stock rally sent Wall Street higher"])

    def test_the_hacker_news(self):
        self.check("The Hacker News",
                   dropped=["Your Post-Quantum Migration Needs Five Deadlines",
                            "How to Prove Your AI Guardrails Stop Real Attacks",
                            "When Attackers Move at Machine Speed: 7 Predictions for Cybersecurity in 2027",
                            "⚡ Recap: WeChat 0-Click, Microsoft 365 Spoofing, Redis Hack",
                            "ThreatsDay: 18-Second Account Hijack, AI-Powered Bank Hacks",
                            "Join our webinar on AI agents"],
                   kept=["Ivanti Takes Cloud ITSM Offline After Attackers Use Stolen Credentials",
                         "Researcher Chains RCS Attachment Flaw to Zero-Click Code Execution in Google Messages",
                         "To Me, My PHP Admins! Get Ready for a Critical Security Release Coming December 17"])

    def test_help_net_security(self):
        cats = {"Persona introduces spoken authorization": ["Industry news"],
                "Review: Practical Purple Teaming": ["News", "Reviews"],
                "China-linked attackers used AI agents to target nearly 300 organizations": ["News", "Hot stuff"]}
        self.check("Help Net Security",
                   dropped=["Persona introduces spoken authorization", "Review: Practical Purple Teaming",
                            "Week in review: Microsoft rushes fix for new IIS flaw under attack",
                            "New infosec products of the week: February 13, 2026",
                            "New infosec products of the month: April 2026",
                            "Cybersecurity jobs available right now: February 24, 2026"],
                   kept=["China-linked attackers used AI agents to target nearly 300 organizations",
                         "Your browser tabs can spy on each other through the GPU"],
                   categories=cats)

    def test_ieee_ai_drops_policy_but_not_laws_of_nature(self):
        cats = {"The Top 6 Tech Policy Stories of 2026": ["Technology-policy", "Artificial-intelligence"],
                "Humans Have Rights. Machines Do Not.": ["Technology-policy"]}
        self.check("IEEE Spectrum AI",
                   dropped=["The Top 6 Tech Policy Stories of 2026", "Humans Have Rights. Machines Do Not.",
                            "California Compels Big Tech to Label Media to Reveal Deepfakes",
                            "New regulations for AI chips", "Congress weighs AI legislation"],
                   kept=["Do Scaling Laws Still Hold for Frontier Models?", "Moore's Law Gets an AI Assist",
                         "Could Hardwired Hardware Pause Frontier AI Development?",
                         "Regulators' favorite chip"],
                   categories=cats)

    def test_abc_politics_drops_sports(self):
        """The whole ABC News Politics feed of 21 Dec 2026: 12 NFL stories, 13 political ones."""
        self.check("ABC News Politics",
                   dropped=["Jerry Jones' next move will be the subject of rampant speculation as Cowboys miss playoffs again",
                            "Secondary injuries put the Chicago Bears in a tough spot",
                            "Sam Darnold has been a big reason for the Seahawks' winning streak to push for the playoffs",
                            "Questions about the Eagles' future arise after getting eliminated from playoff contention",
                            "Joe Brady has carried over the Bills success as first-year coach with playoffs looming",
                            "Rams lose another key starter to injury with season teetering on failure",
                            "Browns could opt for backfield-by-committee approach after success against Falcons",
                            "Ravens keep finding new ways to lose in the same fashion",
                            "Burrow, Bengals look to continue momentum from win over Chiefs",
                            "Dolphins now alone in last place in the NFL, and the No. 1 draft pick could be their reward",
                            "Glenn again defends Jets' all-out blitz call but understands criticism of the failed play",
                            "Saints focusing on consistency with the playoffs again out of reach"],
                   kept=["Judge dubious of timing of Dec. 31 commission hearing on Trump's DC projects",
                         "Rebuke of Trump's Epstein veto is a preview how his influence may wane as a lame duck",
                         "Vance is taking center stage at the Turning Point conference as he considers a run for president",
                         "A look inside the Rhode Island factory that creates the White House ornament",
                         "Former intelligence official Tulsi Gabbard breaks with Trump over his veto of Epstein files",
                         "Judicial council reprimands judge and says her conduct may warrant impeachment",
                         "Donors pull $100M from billion-dollar charitable funds that froze Southern Poverty Law Center gifts",
                         "Raffensperger, who stood up to Trump after 2020 election, will work to recruit conservative leaders",
                         "The next Congress inherits a looming Social Security crisis. And the clock is ticking",
                         "Former Arkansas court official expected to plead not guilty in bar exam scandal",
                         "Alaska officials close investigation into US Senate race, find no criminal laws broken",
                         "McConnell's official portrait unveiled in a final Senate farewell",
                         "National Park Service allows visitors to carry guns in visitor centers, other public building areas",
                         # made up: the team names need their capital letter
                         "Senator bears the cost of a failed bill as fighter jets and lions stay off the agenda"],
                   categories={})

    def test_mit_drops_startup_profiles(self):
        self.check("MIT News AI",
                   dropped=["Concerto Biosciences is tapping into the power of microbial communities"],
                   kept=["To adapt an AI model to a small device, keep its training notes concise"],
                   categories={"Concerto Biosciences is tapping into the power of microbial communities":
                               ["Startups", "Machine learning"],
                               "To adapt an AI model to a small device, keep its training notes concise":
                               ["Research", "Artificial intelligence"]})


class ToItems(unittest.TestCase):
    def setUp(self):
        self.paper = real_paper()

    def items(self, entries, feed_cfg, now=NOW_UTC):
        f = {"name": "Test feed", "outlet": "Test", "url": "https://example.com/feed"}
        f.update(feed_cfg)
        return build.to_items(entries, f, "Technology", self.paper, now)

    def titles(self, entries, feed_cfg):
        return [i["title"] for i in self.items(entries, feed_cfg)[0]]

    def test_the_papers_window(self):
        self.assertEqual(self.titles([entry("Fresh story", 35), entry("Old story", 37)], {}), ["Fresh story"])

    def test_a_feeds_own_window(self):
        entries = [entry("Fresh story", 35), entry("Three days", 72), entry("Five days", 120)]
        self.assertEqual(self.titles(entries, {"max_age_hours": 96}), ["Fresh story", "Three days"])

    def test_filtered_items_are_reported_with_the_reason(self):
        items, skipped = self.items([entry("Phone Review", 1), entry("A new chip", 1)],
                                    {"filter": {"skip_titles": [r"\breview\b"]}})
        self.assertEqual([i["title"] for i in items], ["A new chip"])
        self.assertEqual([(i["title"], r) for i, r in skipped], [("Phone Review", r"filter: title matches \breview\b")])

    def test_the_papers_skip_rules_come_first(self):
        _, skipped = self.items([entry("Opinion: robots", 1)], {"filter": {"skip_titles": ["robots"]}})
        self.assertTrue(skipped[0][1].startswith("title matches "), skipped)

    def test_page_user_agent(self):
        items, _ = self.items([entry("A", 1)], {"page_user_agent": "pocket-news"})
        self.assertEqual(items[0]["page_user_agent"], build.USER_AGENT)
        for cfg in ({}, {"page_user_agent": "browser"}):
            items, _ = self.items([entry("A", 1)], cfg)
            self.assertNotIn("page_user_agent", items[0])


class TimeZone(unittest.TestCase):
    """feedparser's times are UTC; the container runs in New York. mktime read them as local time."""

    def setUp(self):
        self.old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "America/New_York"
        time.tzset()

    def tearDown(self):
        if self.old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.old_tz
        time.tzset()

    def test_published_at_is_utc(self):
        stamp = dt.datetime(2026, 12, 19, 9, 30, tzinfo=UTC).utctimetuple()
        self.assertEqual(build.published_at(stamp), dt.datetime(2026, 12, 19, 9, 30, tzinfo=UTC))
        self.assertIsNone(build.published_at(None))

    def test_summer_too(self):
        stamp = dt.datetime(2027, 7, 1, 12, 0, tzinfo=UTC).utctimetuple()
        self.assertEqual(build.published_at(stamp), dt.datetime(2027, 7, 1, 12, 0, tzinfo=UTC))

    def test_a_40_hour_old_story_is_outside_36_hours(self):
        # With mktime in New York it looked 35 hours old and was printed.
        items, _ = build.to_items([entry("Forty hours", 40), entry("Thirty-five hours", 35)],
                                  {"name": "F", "outlet": "O"}, "Politics", real_paper(), NOW_UTC)
        self.assertEqual([i["title"] for i in items], ["Thirty-five hours"])
        self.assertEqual(items[0]["published"], (NOW_UTC - dt.timedelta(hours=35)).isoformat())


D = dt.date(2026, 12, 22)


class PrintedMemory(unittest.TestCase):
    def plan(self, lead=None, titles=()):
        art = lambda t: {"title": t, "url": "https://example.com/" + build.title_key(t).replace(" ", "-")}  # noqa: E731
        return {"lead": art(lead) if lead else None,
                "sections": [{"name": "Technology", "articles": [art(t) for t in titles]}]}

    def test_an_old_state_without_the_key(self):
        self.assertEqual(build.printed_before({"last_issue": 5}, D), {})

    def test_malformed_entries_are_ignored(self):
        state = {"printed": {"not a date": ["x"], "2026-12-21": "not a list", "2026-12-20": ["ok", 3, ""]}}
        self.assertEqual(build.printed_before(state, D), {"ok": "2026-12-20"})
        self.assertEqual(build.printed_before({"printed": ["x"]}, D), {})

    def test_remember_and_recall(self):
        state = build.remember_printed({}, self.plan("Lead story", ["Chip news"]), dt.date(2026, 12, 21))
        before = build.printed_before(state, D)
        self.assertEqual(before, {"https://example.com/lead-story": "2026-12-21", "lead story": "2026-12-21",
                                  "https://example.com/chip-news": "2026-12-21", "chip news": "2026-12-21"})

    def test_the_day_itself_is_not_excluded(self):
        # build --force rebuilds today's issue with today's own articles.
        state = build.remember_printed({}, self.plan(titles=["Chip news"]), D)
        self.assertEqual(build.printed_before(state, D), {})

    def test_a_rebuild_replaces_the_days_articles(self):
        state = build.remember_printed({}, self.plan(titles=["First try"]), D)
        state = build.remember_printed(state, self.plan(titles=["Second try"]), D)
        self.assertEqual(state["printed"], {"2026-12-22": ["https://example.com/second-try", "second try"]})

    def test_the_window_and_pruning(self):
        state = {}
        for day in range(10, 23):
            state = build.remember_printed(state, self.plan(titles=[f"Story of the {day}th"]), dt.date(2026, 12, day))
        kept = sorted(state["printed"])
        self.assertEqual(kept[0], "2026-12-14")        # 8 days before the newest (22nd)
        self.assertEqual(kept[-1], "2026-12-22")
        recalled = set(build.printed_before(state, dt.date(2026, 12, 23)).values())
        self.assertEqual(min(recalled), "2026-12-15")  # 8 days before the 23rd
        self.assertEqual(max(recalled), "2026-12-22")

    def test_other_state_is_kept(self):
        state = build.remember_printed({"last_issue": 7, "last_success": "2026-12-21"}, self.plan(titles=["A"]), D)
        self.assertEqual((state["last_issue"], state["last_success"]), (7, "2026-12-21"))


class MakePlanWithMemory(unittest.TestCase):
    """make_plan with fake feeds: printed articles stay out, the lead included, and Politics stays balanced."""

    def setUp(self):
        p = real_paper()
        p["lead"]["feeds"] = p["lead"]["feeds"][:1]
        politics = next(s for s in p["sections"] if s["name"] == "Politics")
        p["sections"] = [politics]
        p.pop("my_day", None)
        self.paper = p
        self.feeds = {f["url"]: [entry(f"{f['name']} story {n}", 1 + n) for n in range(6)]
                      for _, f in build.all_feeds(p)}

    def fetch(self, url):
        return self.feeds[url]

    def make(self, printed=None):
        with contextlib.redirect_stdout(io.StringIO()):   # the "feed ok" log lines
            return build.make_plan(self.paper, D, 1, now=NOW_UTC, fetch=self.fetch, printed=printed)

    def test_without_memory(self):
        plan = self.make()
        self.assertEqual(plan["lead"]["title"], "BBC News World story 0")
        self.assertEqual(plan["balance"]["Politics"], {"left": 3, "center": 3, "right": 3})

    def test_yesterdays_articles_stay_out(self):
        yesterday = self.make()
        state = build.remember_printed({}, yesterday, D - dt.timedelta(days=1))
        today = self.make(printed=build.printed_before(state, D))
        old = {a["url"] for s in yesterday["sections"] for a in s["articles"]} | {yesterday["lead"]["url"]}
        new = {a["url"] for s in today["sections"] for a in s["articles"]} | {today["lead"]["url"]}
        self.assertFalse(old & new)
        self.assertEqual(today["lead"]["title"], "BBC News World story 1")   # the next story leads
        self.assertEqual(today["balance"]["Politics"], {"left": 3, "center": 3, "right": 3})
        reasons = {s["reason"] for s in today["skipped"]}
        self.assertEqual(reasons, {"printed on 2026-12-21"})

    def test_the_same_story_under_a_new_address(self):
        state = build.remember_printed({}, {"lead": None, "sections": [{"articles": [
            {"title": "BBC News World story 0", "url": "https://elsewhere.example/moved"}]}]}, D - dt.timedelta(days=1))
        plan = self.make(printed=build.printed_before(state, D))
        self.assertEqual(plan["lead"]["title"], "BBC News World story 1")


if __name__ == "__main__":
    unittest.main()
