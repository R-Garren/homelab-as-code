"""build.check_paper: a bad number in paper.yaml is an ERROR line, never a traceback."""

import contextlib
import copy
import io
import os
import tempfile
import unittest

import yaml

from newsapp import REPO, TMP_ROOT, build

PAPER_YAML = os.path.join(REPO, "stacks", "news", "paper.yaml")


def real_paper():
    return copy.deepcopy(build.load_paper(PAPER_YAML))


def section(paper, name):
    return next(s for s in paper["sections"] if s["name"] == name)


class CheckPaper(unittest.TestCase):
    def test_the_real_paper_passes(self):
        self.assertEqual(build.check_paper(real_paper()), [])

    def test_max_articles_that_isnt_a_whole_number(self):
        # Politics is balanced by AllSides, so its count is also checked for "divides by 3".
        for name in ("Politics", "Play"):
            for value in ("nine", None, True, 9.0, [9]):
                with self.subTest(section=name, value=value):
                    p = real_paper()
                    section(p, name)["max_articles"] = value
                    errors = build.check_paper(p)
                    self.assertEqual(errors, [f"section {name}: max_articles must be a positive whole number"])

    def test_max_articles_missing(self):
        p = real_paper()
        del section(p, "Politics")["max_articles"]
        self.assertEqual(build.check_paper(p),
                         ["section Politics: max_articles must be a positive whole number"])

    def test_max_articles_zero_or_negative(self):
        for value in (0, -3):
            with self.subTest(value=value):
                p = real_paper()
                section(p, "Politics")["max_articles"] = value
                self.assertEqual(build.check_paper(p),
                                 ["section Politics: max_articles must be a positive whole number"])

    def test_a_balanced_section_must_divide_by_3(self):
        p = real_paper()
        section(p, "Politics")["max_articles"] = 10
        self.assertEqual(build.check_paper(p),
                         ["section Politics: max_articles must divide by 3 to balance it"])
        section(p, "Politics")["max_articles"] = 6
        self.assertEqual(build.check_paper(p), [])

    def test_keep_issues(self):
        for value, ok in (("seven", False), (None, False), (True, False), (0, False),
                          (7.5, False), ("7", False), (1, True), (7, True)):
            with self.subTest(value=value):
                p = real_paper()
                p["keep_issues"] = value
                expected = [] if ok else ["keep_issues must be a whole number, at least 1"]
                self.assertEqual(build.check_paper(p), expected)

    def test_keep_issues_missing(self):
        p = real_paper()
        del p["keep_issues"]
        self.assertEqual(build.check_paper(p), ["keep_issues must be a whole number, at least 1"])


class CmdCheck(unittest.TestCase):
    """`build.py check`, as CI runs it: exit 1 and an ERROR line (B9's open item)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="pn-tests-")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, paper):
        path = os.path.join(self.tmp.name, "paper.yaml")
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(paper, f, allow_unicode=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = build.main(["--paper", path, "check"])
        return code, out.getvalue()

    def test_max_articles_nine(self):
        p = real_paper()
        section(p, "Politics")["max_articles"] = "nine"
        code, out = self.check(p)
        self.assertEqual(code, 1)
        self.assertEqual(out, "ERROR section Politics: max_articles must be a positive whole number\n")

    def test_keep_issues_seven(self):
        p = real_paper()
        p["keep_issues"] = "seven"
        code, out = self.check(p)
        self.assertEqual(code, 1)
        self.assertEqual(out, "ERROR keep_issues must be a whole number, at least 1\n")

    def test_the_real_paper(self):
        code, out = self.check(real_paper())
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("paper.yaml OK: "), out)


if __name__ == "__main__":
    unittest.main()
