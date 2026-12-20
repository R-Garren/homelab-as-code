"""build.clean_url: the same story with different tracking links is printed once."""

import unittest

from newsapp import build


class CleanUrl(unittest.TestCase):
    def check(self, url, expected):
        with self.subTest(url=url):
            self.assertEqual(build.clean_url(url), expected)

    def test_tracking_prefixes_are_removed(self):
        self.check("https://example.com/a?utm_source=rss&utm_medium=feed&id=5", "https://example.com/a?id=5")
        self.check("https://example.com/a?at_medium=RSS&at_campaign=x", "https://example.com/a")
        self.check("https://example.com/a?UTM_Campaign=x&id=5", "https://example.com/a?id=5")

    def test_exact_names_are_removed_and_longer_names_kept(self):
        for name in ("icid", "cmpid", "ref", "source", "ftag", "taid"):
            self.check(f"https://example.com/a?{name}=x&id=5", "https://example.com/a?id=5")
        self.check("https://example.com/a?reference=1&sources=2&refresh=3",
                   "https://example.com/a?reference=1&sources=2&refresh=3")

    def test_fragment_dropped_host_lowercased_path_kept(self):
        self.check("https://Example.COM/News/Story-1#comments", "https://example.com/News/Story-1")

    def test_blank_values_and_order_kept(self):
        self.check("https://example.com/a?b=2&q=&a=1", "https://example.com/a?b=2&q=&a=1")

    def test_whitespace_around_the_link(self):
        self.check("  https://example.com/a?id=5\n", "https://example.com/a?id=5")

    def test_two_feeds_one_story(self):
        a = build.clean_url("https://www.example.com/2026/12/19/story/?utm_source=feed1#top")
        b = build.clean_url("https://WWW.example.com/2026/12/19/story/?cmpid=rss&ref=home")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
