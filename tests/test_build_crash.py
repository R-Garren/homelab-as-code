"""A Calibre crash doesn't lose a finished paper (B14, 26 Dec 2026).

The real cmd_build, run_calibre and post-processing, with a fake `ebook-convert` first on
the PATH. The fake follows a list of steps, one per call: it writes a Calibre-shaped book,
really dies with SIGABRT (as Calibre did on 23 Dec), ends with an error, or hangs. Feeds and
the library are made up too: no network, no Calibre."""

import argparse
import contextlib
import copy
import errno
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from newsapp import TMP_ROOT, build, paper

HAVE_IMAGING = all(importlib.util.find_spec(m) for m in ("PIL", "lxml"))   # in the image and in CI
REQUIRE_IMAGING = os.environ.get("PN_TESTS_REQUIRE_IMAGING") == "1"
TESTS = os.path.dirname(os.path.abspath(__file__))
STDERR = "munmap_chunk(): invalid pointer"

# Runs as `ebook-convert RECIPE OUT …`. Its folder holds steps.json and, after each call, calls.
FAKE = f"""#!{sys.executable}
import json, os, resource, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, {TESTS!r})
with open(os.path.join(here, "calls"), "a+") as f:
    f.write(sys.argv[2] + "\\n")
    f.seek(0)
    call = len(f.readlines())
with open(os.path.join(here, "steps.json")) as f:
    step = json.load(f)[call - 1]
out = sys.argv[2]
if step == "hang":
    time.sleep(60)
if step == "no book":
    sys.exit(0)
if step in ("crash", "error"):
    # What a dying Calibre can leave behind: half a book and its temporary files.
    for path in (out, os.path.join(os.environ["CALIBRE_TEMP_DIR"], "leftover")):
        with open(path, "wb") as f:
            f.write(b"PK half a book")
    print("a first line", file=sys.stderr)
    print({STDERR!r}, file=sys.stderr, flush=True)
    if step == "error":
        sys.exit(1)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.abort()
from test_build_front_page import write_book
with open(os.environ["POCKET_NEWS_PLAN"], encoding="utf-8") as f:
    sections = json.load(f)["sections"]
lead = next(s for s in sections if s["name"] == "Lead Story")
rest = [s for s in sections if not s["single"]]
write_book(out, {{"date": "2026-12-23", "edition": "", "lead_section": "Lead Story",
                 "lead": lead["articles"][0], "sections": rest, "failed_feeds": [],
                 "article_count": 1 + sum(len(s["articles"]) for s in rest)}}, missing=step)
"""


def small_paper():
    """The real paper.yaml with two sections, no My Day (no weather request)."""
    p = copy.deepcopy(paper())
    del p["my_day"]
    p["glossary_title"] = "Glossary"            # write_book's name for it
    p["sections"] = [s for s in p["sections"] if s["name"] in ("Politics", "Play")]
    return p


def url(feed, n):
    return f"https://example.org/{build.title_key(feed).replace(' ', '-')}-{n}"


@unittest.skipUnless(HAVE_IMAGING or REQUIRE_IMAGING, "needs python3-pil and python3-lxml (the image's packages)")
class CalibreCrash(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.bin = os.path.join(self.dir, "bin")
        self.state_dir = os.path.join(self.dir, "state")
        self.work_root = os.path.join(self.dir, "work")
        os.makedirs(self.bin)
        os.makedirs(self.state_dir)
        fake = os.path.join(self.bin, "ebook-convert")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        self.old_state = {"last_issue": 7, "last_success": "2026-12-22", "last_result": "ok: yesterday"}
        with open(os.path.join(self.state_dir, "state.json"), "w", encoding="utf-8") as f:
            json.dump(self.old_state, f)
        self.paper = small_paper()
        self.feeds = {f["url"]: f["name"] for _, f in build.all_feeds(self.paper)}
        # One feed of each Politics group, so a missing article is easy to choose.
        politics = next(s for s in self.paper["sections"] if s["name"] == "Politics")
        self.center = [f["name"] for f in politics["feeds"]
                       if build.ALLSIDES[f["allsides"]["rating"]] == "center"]
        self.added = []            # books added to the library
        self.at_finish = None      # the work folder when post-processing starts

    def entries(self, feed_url):
        name = self.feeds[feed_url]
        return [{"link": url(name, n), "title": f"{name} item {n}", "summary": f"About item {n}."}
                for n in range(1, 7)]

    def calibredb(self, *args, **_kw):
        if args[0] == "add":
            self.assertTrue(os.path.exists(args[-1]))
            self.added.append(shutil.copy2(args[-1], os.path.join(self.dir, "added.epub")))
        return ""

    def run_build(self, steps, **patches):
        """Run `build.py build` with the fake following `steps`. Returns (exit code, log)."""
        with open(os.path.join(self.bin, "steps.json"), "w", encoding="utf-8") as f:
            json.dump(steps, f)
        real_postprocess = build.postprocess_epub

        def postprocess(path, *args, **kw):
            passes = os.path.dirname(os.path.dirname(path))
            self.at_finish = (os.path.basename(os.path.dirname(path)), sorted(os.listdir(passes)))
            return real_postprocess(path, *args, **kw)

        fakes = dict(load_paper=lambda _path: self.paper, fetch_entries=self.entries,
                     library_issues=lambda _series: [], calibredb=self.calibredb,
                     remove_work_folders=lambda: [], postprocess_epub=postprocess,
                     STATE_DIR=self.state_dir, WORK_ROOT=self.work_root)
        fakes.update(patches)
        env = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"}
        args = argparse.Namespace(paper="", date="2026-12-23", force=False, out=None, library=True)
        out = io.StringIO()
        with mock.patch.multiple(build, **fakes), mock.patch.dict(os.environ, env), \
                contextlib.redirect_stdout(out):
            code = build.cmd_build(args)
        self.assertEqual(os.listdir(self.work_root), ["build.lock"])      # the build's folder is gone
        return code, out.getvalue()

    def calls(self):
        """The folder of each ebook-convert call, in order."""
        with open(os.path.join(self.bin, "calls"), encoding="utf-8") as f:
            return [os.path.basename(os.path.dirname(line.strip())) for line in f]

    def state(self):
        with open(os.path.join(self.state_dir, "state.json"), encoding="utf-8") as f:
            return json.load(f)

    def assert_failed(self, code, log):
        self.assertEqual(code, 1, log)
        self.assertEqual(self.added, [])
        state = self.state()
        self.assertEqual(state["last_success"], "2026-12-22")       # so the 05:00 retry runs
        self.assertEqual(state["last_issue"], 7)
        self.assertNotIn("printed", state)
        self.assertTrue(state["last_result"].startswith("failed: "), state)
        return state

    def assert_published(self, code, log, folder, folders):
        """Published from `folder`, with only `folders` left by then; the book, its front page
        and the memory of printed articles all name the same articles. Returns their URLs."""
        self.assertEqual(code, 0, log)
        self.assertEqual(self.at_finish, (folder, folders))
        self.assertEqual(len(self.added), 1)
        state = self.state()
        self.assertEqual((state["last_success"], state["last_issue"]), ("2026-12-23", 8))
        links = build.printed_links(self.added[0])
        self.assertEqual({k for k in state["printed"]["2026-12-23"] if k.startswith("https://")}, links)
        book = build.Epub(self.added[0])
        self.assertEqual(build.verify_layout(book)[0], [])
        _, root = build.summary_root(book)
        heads = root.xpath('//x:span[@class="pn-summary-head"]', namespaces=build.NS)
        self.assertEqual(len(heads), len(links))
        self.assertTrue(state["last_result"].startswith(f"ok: {len(links)} articles, "), state)
        return links

    def politics(self, links):
        """How many Politics articles of each group are among `links`."""
        section = next(s for s in self.paper["sections"] if s["name"] == "Politics")
        counts = dict.fromkeys(build.BUCKETS, 0)
        for f in section["feeds"]:
            counts[build.ALLSIDES[f["allsides"]["rating"]]] += len(links & {url(f["name"], n) for n in range(1, 7)})
        return counts

    def assert_crash_lines(self, log, attempt, times=1):
        """Every line about a crash names its pass, Calibre's own words included."""
        lines = [x for x in log.splitlines() if "crashed" in x or STDERR in x or "a first line" in x]
        self.assertGreaterEqual(len(lines), 3 * times, log)
        for line in lines:
            self.assertRegex(line, rf"\bpass {attempt}: ")
        self.assertEqual(log.count(f"pass {attempt}: ebook-convert: {STDERR}"), times, log)

    # Pass 1

    def test_pass_1_crashes_once(self):
        # The second try loses an article, and passes 2 and 3 are still there to replace it.
        lost = [url(self.center[0], 1)]
        lost_too = [url(self.center[0], 2)]
        code, log = self.run_build(["crash", lost, lost_too, []])
        self.assertEqual(self.calls(), ["pass1", "pass1-try2", "pass2", "pass3"])
        links = self.assert_published(code, log, "pass3", ["pass1-try2", "pass2", "pass3"])
        self.assertFalse(links & set(lost + lost_too))
        self.assertEqual(self.politics(links), {"left": 3, "center": 3, "right": 3})
        self.assert_crash_lines(log, 1)
        self.assertIn("pass 1: trying once more", log)
        self.assertTrue(self.state()["last_result"].endswith(
            "; Calibre crashed in pass 1 (SIGABRT), second try worked"), self.state())

    def test_pass_1_crashes_twice(self):
        code, log = self.run_build(["crash", "crash"])
        self.assertEqual(self.calls(), ["pass1", "pass1-try2"])
        state = self.assert_failed(code, log)
        self.assertEqual(state["last_result"], "failed: pass 1: Calibre crashed (SIGABRT)")
        self.assert_crash_lines(log, 1, times=2)

    def test_the_second_try_of_pass_1_hangs(self):
        limits = mock.Mock(side_effect=[600, 1])
        code, log = self.run_build(["crash", "hang"], pass_timeout=limits)
        self.assertEqual(self.calls(), ["pass1", "pass1-try2"])
        self.assertIn("pass 1: ebook-convert was stopped after 1 s", self.assert_failed(code, log)["last_result"])

    def test_no_time_left_for_a_second_try(self):
        limits = mock.Mock(side_effect=[600, None])
        code, log = self.run_build(["crash"], pass_timeout=limits)
        self.assertEqual(self.calls(), ["pass1"])
        self.assert_failed(code, log)
        self.assertIn("pass 1: no second try, less than 2 minutes left", log)

    def test_the_second_try_gets_only_the_time_that_is_left(self):
        # The real pass_timeout, on a clock that moves 14 of the 22 minutes during the first try.
        clock = [1000.0]
        limits = []

        def run_calibre(*_args, timeout):
            limits.append(timeout)
            clock[0] += 14 * 60
            raise build.CalibreError(-6, STDERR)

        with mock.patch.object(build.time, "monotonic", lambda: clock[0]):
            code, log = self.run_build([], run_calibre=run_calibre)
        self.assert_failed(code, log)
        self.assertEqual(limits, [build.PASS_LIMIT, 8 * 60])

    # Passes 2 and 3

    def test_pass_2_crashes(self):
        lost = [url(self.center[0], 1)]
        code, log = self.run_build([lost, "crash"])
        self.assertEqual(self.calls(), ["pass1", "pass2"])              # no second try, no pass 3
        links = self.assert_published(code, log, "pass1", ["pass1"])
        self.assertFalse(links & set(lost))
        self.assertEqual(self.politics(links), {"left": 2, "center": 2, "right": 2})
        self.assert_crash_lines(log, 2)
        self.assertIn("pass 2: publishing pass 1 without its missing article(s)", log)
        self.assertTrue(self.state()["last_result"].endswith(
            "; Calibre crashed in pass 2 (SIGABRT), published pass 1"), self.state())

    def test_pass_3_crashes(self):
        first, second = [url(self.center[0], 1)], [url(self.center[0], 2)]
        code, log = self.run_build([first, second, "crash"])
        self.assertEqual(self.calls(), ["pass1", "pass2", "pass3"])
        links = self.assert_published(code, log, "pass2", ["pass1", "pass2"])
        self.assertFalse(links & set(first + second))
        self.assertEqual(self.politics(links), {"left": 2, "center": 2, "right": 2})
        self.assert_crash_lines(log, 3)
        self.assertTrue(self.state()["last_result"].endswith(
            "; Calibre crashed in pass 3 (SIGABRT), published pass 2"), self.state())

    def test_a_lead_lost_in_pass_1_leaves_the_cover_when_pass_2_crashes(self):
        lead = url(self.paper["lead"]["feeds"][0]["name"], 1)
        real, plans = build.make_cover, []

        def make_cover(p, plan):
            plans.append(copy.deepcopy(plan))
            return real(p, plan)

        real_links = build.printed_links
        with mock.patch.object(build, "printed_links", lambda path: real_links(path) - {lead}):
            code, log = self.run_build([[], "crash"], make_cover=make_cover)
        self.assertEqual(code, 0, log)
        self.assertEqual(plans[0]["lead"]["url"], lead)
        self.assertNotEqual(plans[1]["lead"]["url"], lead)      # pass 2's lead, which crashed
        self.assertIsNone(plans[-1]["lead"])                    # the published cover has neither

    def test_an_ordinary_error_and_a_missing_book_count_too(self):
        for step, reason in (("error", "exit code 1"), ("no book", "no EPUB")):
            with self.subTest(step):
                self.setUp()
                code, log = self.run_build([[url(self.center[0], 1)], step])
                self.assert_published(code, log, "pass1", ["pass1"])
                self.assertIn(f"WARNING: pass 2: Calibre failed ({reason})", log)
                self.assertTrue(self.state()["last_result"].endswith(
                    f"; Calibre failed in pass 2 ({reason}), published pass 1"), self.state())

    def test_a_timeout_in_pass_2_still_publishes_pass_1(self):
        limits = mock.Mock(side_effect=[600, 1])
        code, log = self.run_build([[url(self.center[0], 1)], "hang"], pass_timeout=limits)
        self.assertEqual(code, 0, log)
        self.assertEqual(self.at_finish[0], "pass1")
        self.assertRegex(self.state()["last_result"], r"^ok: \d+ articles, \d+ warning\(s\)$")

    # Not Calibre's failure

    def test_another_error_in_pass_2_still_stops_the_build(self):
        real, drawn = build.make_cover, []

        def make_cover(p, plan):
            drawn.append(1)
            if len(drawn) == 2:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(p, plan)

        code, log = self.run_build([[url(self.center[0], 1)]], make_cover=make_cover)
        self.assertEqual(self.calls(), ["pass1"])
        self.assertIn("No space left on device", self.assert_failed(code, log)["last_result"])

    def test_a_normal_morning_says_nothing_about_calibre(self):
        code, log = self.run_build([[]])
        self.assert_published(code, log, "pass1", ["pass1"])
        self.assertIsNone(re.search("crash|WARNING: pass", log))
        self.assertRegex(self.state()["last_result"], r"^ok: \d+ articles, \d+ warning\(s\)$")


class CalibreErrorText(unittest.TestCase):
    def test_the_reason(self):
        for code, text in ((-6, "Calibre crashed (SIGABRT)"), (-11, "Calibre crashed (SIGSEGV)"),
                           (-99, "Calibre crashed (signal 99)"), (1, "Calibre failed (exit code 1)"),
                           (0, "Calibre failed (no EPUB)")):
            self.assertEqual(str(build.CalibreError(code)), text)

    def test_the_end_of_stderr_is_kept(self):
        self.assertEqual(build.CalibreError(1, "x" * 5000 + "the end\n").stderr[-7:], "the end")


if __name__ == "__main__":
    unittest.main()
