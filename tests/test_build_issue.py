"""One build: the time each Calibre pass gets, the same-day match, stale work folders, and
the cover drawn from the final article list."""

import datetime as dt
import importlib.util
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from newsapp import TMP_ROOT, build

HAVE_IMAGING = all(importlib.util.find_spec(m) for m in ("PIL", "lxml"))   # in the image and in CI
# CI sets this, so a missing package fails the cover tests there instead of skipping them.
REQUIRE_IMAGING = os.environ.get("PN_TESTS_REQUIRE_IMAGING") == "1"


class PassTimeout(unittest.TestCase):
    def test_a_normal_morning(self):
        # At the start, a pass gets PASS_LIMIT (10 min), not everything that's left.
        self.assertEqual(build.pass_timeout(deadline=1000 + 22 * 60, now=1000), build.PASS_LIMIT)

    def test_less_left_than_a_pass_limit(self):
        self.assertEqual(build.pass_timeout(deadline=1000 + 300, now=1000), 300)

    def test_too_little_left_to_start(self):
        self.assertIsNone(build.pass_timeout(deadline=1000 + build.MIN_PASS - 1, now=1000))
        self.assertIsNone(build.pass_timeout(deadline=1000, now=1500))      # past the deadline
        self.assertEqual(build.pass_timeout(deadline=1000 + build.MIN_PASS, now=1000), build.MIN_PASS)

    def test_three_slow_passes_fit_in_the_build_limit(self):
        # The old limits didn't: 3 x 20 min passes in a 25 min build. Now every pass that
        # starts ends before the deadline, and the deadline leaves FINISH_RESERVE to finish.
        start = 0.0
        deadline = start + build.BUILD_LIMIT - build.FINISH_RESERVE
        now, passes = start, 0
        while passes < 3:
            t = build.pass_timeout(deadline, now)
            if t is None:
                break
            now += t                    # each pass runs until it's stopped
            passes += 1
        self.assertLessEqual(now, deadline)
        self.assertLessEqual(now + build.FINISH_RESERVE, build.BUILD_LIMIT)
        self.assertGreaterEqual(passes, 2)


class SameDayIssues(unittest.TestCase):
    TITLE = "2026-12-19 Saturday"

    def test_only_the_exact_title_matches(self):
        existing = [
            {"id": 4, "title": "2026-12-19 Saturday", "series_index": 3.0},
            {"id": 3, "title": "2026-12-18 Friday", "series_index": 2.0},
            # The title before 19 Dec 2026 (legacy_issue_title, removed): no longer matched.
            {"id": 2, "title": "Pocket News — Saturday, 19 December 2026", "series_index": 1.0},
            {"id": 9, "series_index": 9.0},
        ]
        self.assertEqual([b["id"] for b in build.same_day_issues(existing, self.TITLE)], [4])

    def test_none(self):
        self.assertEqual(build.same_day_issues([], self.TITLE), [])

    def test_the_title_is_the_date_and_weekday(self):
        self.assertEqual(build.issue_title({"name": "Pocket News"}, dt.date(2026, 12, 19)), self.TITLE)
        self.assertFalse(hasattr(build, "legacy_issue_title"))


class RemoveWorkFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.root = os.path.join(self.tmp.name, "pocket-news")

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_build_folders_go(self):
        for d in ("build-a1/pass1/calibre-tmp", "build-b2", "keep-me"):
            os.makedirs(os.path.join(self.root, d))
        open(os.path.join(self.root, "build.lock"), "w").close()
        self.assertEqual(build.remove_work_folders(self.root), ["build-a1", "build-b2"])
        self.assertEqual(sorted(os.listdir(self.root)), ["build.lock", "keep-me"])

    def test_no_folder_yet(self):
        self.assertEqual(build.remove_work_folders(self.root), [])


def plan(lead=True):
    p = {
        "date": "2026-12-19",
        "edition": "Vol. I · No. 3",
        "lead_section": "Lead Story",
        "lead": {"url": "https://example.org/lead", "title": "Lead headline that failed",
                 "outlet": "Example Wire"} if lead else None,
        "sections": [{"name": "Politics", "articles": [
            {"url": "https://example.org/p1", "title": "A politics story", "outlet": "Example News"}]},
            {"name": "Play", "articles": [
                {"url": "https://example.org/g1", "title": "A games story", "outlet": "Example Games"}]}],
    }
    p["article_count"] = (1 if lead else 0) + 2
    return p


@unittest.skipUnless(HAVE_IMAGING or REQUIRE_IMAGING, "needs python3-pil and python3-lxml (the image's packages)")
class Cover(unittest.TestCase):
    PAPER = {"name": "Pocket News"}

    def drawn_text(self, the_plan):
        texts = []
        real = build._centered

        def record(draw, y, text, font, width):
            texts.append(text)
            return real(draw, y, text, font, width)

        with mock.patch.object(build, "_centered", record):
            jpeg = build.make_cover(self.PAPER, the_plan)
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        return texts

    def test_the_lead_is_on_the_cover(self):
        texts = self.drawn_text(plan())
        self.assertIn("Lead headline that failed", " ".join(texts))
        self.assertIn("EXAMPLE WIRE", texts)

    def test_a_lead_that_failed_on_the_last_pass_leaves_the_cover(self):
        final = build.drop_missing(plan(), {"https://example.org/lead"})
        texts = self.drawn_text(final)
        self.assertNotIn("Lead headline", " ".join(texts))
        self.assertNotIn("EXAMPLE WIRE", texts)
        self.assertIn("Pocket News", texts)                   # the masthead stays
        self.assertIn("Politics · Play", texts)               # and the sections' footer (wrapped)

    def test_a_section_that_emptied_leaves_the_footer(self):
        final = build.drop_missing(plan(), {"https://example.org/g1"})
        self.assertIn("Politics", self.drawn_text(final))

    def test_replace_cover(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "t.epub")
        write_epub(path, with_cover=True)
        book = build.Epub(path)
        self.assertTrue(build.replace_cover(book, b"\xff\xd8new"))
        book.save(path)
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.read("OEBPS/cover.jpeg"), b"\xff\xd8new")
            self.assertEqual(z.read("OEBPS/other.jpg"), b"\xff\xd8other")

    def test_replace_cover_without_one(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "t.epub")
        write_epub(path, with_cover=False)
        self.assertFalse(build.replace_cover(build.Epub(path), b"\xff\xd8new"))


def write_epub(path, with_cover):
    """A minimal EPUB 2: one page, a cover image named in the OPF metadata, and another image."""
    meta = '<meta name="cover" content="cover"/>' if with_cover else ""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>t</dc:title>{meta}</metadata>
  <manifest>
    <item id="p1" href="p1.xhtml" media-type="application/xhtml+xml"/>
    <item id="cover" href="cover.jpeg" media-type="image/jpeg"/>
    <item id="other" href="other.jpg" media-type="image/jpeg"/>
  </manifest>
  <spine><itemref idref="p1"/></spine>
</package>"""
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    page = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>x</p></body></html>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/p1.xhtml", page)
        z.writestr("OEBPS/cover.jpeg", b"\xff\xd8old")
        z.writestr("OEBPS/other.jpg", b"\xff\xd8other")


if __name__ == "__main__":
    unittest.main()
