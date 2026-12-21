"""Today's Reading with summaries and links, and section pages as dividers (C2, 21 Dec 2026).

The EPUB tests use a small book shaped like Calibre's output (feed_N/index.html menus,
feed_N/article_M/index.html pages, an NCX with the articles nested under their sections),
put through the real postprocess_epub and verify_layout."""

import importlib.util
import os
import re
import tempfile
import unittest
import zipfile

from newsapp import TMP_ROOT, build

HAVE_IMAGING = all(importlib.util.find_spec(m) for m in ("PIL", "lxml"))   # in the image and in CI
REQUIRE_IMAGING = os.environ.get("PN_TESTS_REQUIRE_IMAGING") == "1"
NS = build.NS


class SummaryText(unittest.TestCase):
    def test_a_short_summary_is_kept_whole(self):
        self.assertEqual(build.summary_text("  A short   one. ", 160), "A short one.")

    def test_whole_sentences_when_they_fill_half(self):
        text = ("Even busy diplomats grappling with the world's most serious challenges need to bring "
                "something home for the holidays. The U.N. gift shop has something for them, and you.")
        self.assertEqual(build.summary_text(text, 160),
                         "Even busy diplomats grappling with the world's most serious challenges need to bring "
                         "something home for the holidays.")

    def test_abbreviations_dont_end_a_sentence(self):
        text = ("Many new members being sworn into Congress on Jan. 3 featured more bipartisan messaging in "
                "their campaigns, which could help moderate the political tone in Washington.")
        cut = build.summary_text(text, 120)
        self.assertEqual(cut, "Many new members being sworn into Congress on Jan. 3 featured more bipartisan "
                              "messaging in their campaigns, which could\u2026")
        self.assertEqual(build.summary_text("The U.N. gift shop is open. More " + "x" * 200, 40),
                         "The U.N. gift shop is open.")

    def test_a_word_cut_has_an_ellipsis_and_keeps_the_limit(self):
        text = "word " * 100
        for limit in (60, 120, 160, 220):
            cut = build.summary_text(text, limit)
            self.assertLessEqual(len(cut), limit)
            self.assertTrue(cut.endswith("word\u2026"), cut)

    def test_a_short_first_sentence_is_not_enough(self):
        text = "Yes. " + "This second sentence runs on and on without ever stopping " * 4
        cut = build.summary_text(text, 160)
        self.assertTrue(cut.startswith("Yes. This second") and cut.endswith("\u2026"), cut)

    def test_no_summary(self):
        self.assertEqual(build.summary_text("", 160), "")
        self.assertEqual(build.summary_text(None, 160), "")


def article(title, outlet, n, description=""):
    return {"title": title, "outlet": outlet, "url": f"https://example.org/story-{n}",
            "description": description}


def make_plan():
    lead = article("The lead story", "Example Wire", 0, "The lead's summary.")
    politics = [article("First politics story", "Example News", 1, "A politics summary. " * 12),
                article("Second politics story", "Other News", 2, ""),
                article("Third politics story", "Example News", 3, "Short one.")]
    play = [article("The only games story", "Example Games", 4, "A games summary.")]
    money = [article("A money story", "Example Money", 5, "A money summary.")]
    sections = [{"name": "Politics", "show_ratings": False, "articles": politics},
                {"name": "Play", "show_ratings": False, "articles": play},
                {"name": "Financial", "show_ratings": False, "articles": money}]
    return {"date": "2026-12-21", "edition": "Vol. I · No. 6", "lead_section": "Lead Story", "lead": lead,
            "sections": sections, "failed_feeds": [], "article_count": 6}


class SummaryPage(unittest.TestCase):
    def test_every_entry_has_its_summary_cut_to_the_limit(self):
        page = build.summary_page({"summary_max_chars": 60}, make_plan())
        descs = re.findall(r'<span class="pn-summary-desc">(.*?)</span>', page)
        # Five of the six articles have a summary; the lead's is one of them.
        self.assertEqual(len(descs), 5)
        self.assertIn("The lead&#x27;s summary.", descs)
        self.assertTrue(all(len(d.replace("&#x27;", "'")) <= 60 for d in descs), descs)
        self.assertNotIn("<a ", page)          # the links come after Calibre, in postprocess_epub

    def test_no_summary_means_headline_and_outlet_only(self):
        page = build.summary_page({}, make_plan())
        entry = re.search(r"<li>[^<]*<span class=\"pn-summary-head\">Second politics story</span>.*?</li>", page).group(0)
        self.assertIn("· Other News", entry)
        self.assertNotIn("pn-summary-desc", entry)

    def test_the_default_limit_is_160(self):
        page = build.summary_page({}, make_plan())
        first = re.search(r'First politics story.*?pn-summary-desc">(.*?)</span>', page).group(1)
        self.assertLessEqual(len(first), 160)
        self.assertGreater(len(first), 120)


# --------------------------------------------------------------------------
# A Calibre-shaped book
# --------------------------------------------------------------------------

XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">'
         '<head><title>{title}</title></head><body>{body}</body></html>')


def article_html(a):
    return (f'<h1 class="pn-headline">{a["title"]}</h1><p class="pn-byline"><span class="pn-outlet">'
            f'{a["outlet"]}</span></p><p>Some article text that is long enough to be a paragraph.</p>'
            f'<p class="pn-end">###</p><div class="pn-source"><p class="pn-source-outlet">Source: {a["outlet"]}</p>'
            f'<p class="pn-source-link"><a href="index.html">{re.sub(r"([/.-]+)(?=[^ ])", r"\1 ", a["url"])}</a></p></div>')


def menu_html(articles):
    items = "".join(f'<li id="article_{i}"><a href="article_{i}/index.html" class="article">{a["title"]}</a>'
                    f'<div class="article_description">{a["description"]}</div></li>'
                    for i, a in enumerate(articles))
    return f'<div class="calibre2"><ul class="calibre_feed_list">{items}</ul></div>'


def write_book(path, plan, missing=()):
    """The book Calibre would make from `plan`: Today's Reading, the lead, the sections, the
    glossary. Articles whose url is in `missing` failed to download: no page, no entry."""
    sections = [("Today's Reading", True, [("page", "Today's Reading", build.summary_page({}, plan))]),
                ("Lead Story", True, [("article", plan["lead"])])]
    for s in plan["sections"]:
        sections.append((s["name"], False, [("article", a) for a in s["articles"] if a["url"] not in missing]))
    outlets = sorted({a["outlet"] for s in plan["sections"] for a in s["articles"]} | {plan["lead"]["outlet"]})
    glossary = '<div class="pn-glossary"><h1>Glossary</h1>' + "".join(
        f'<h2 class="pn-glossary-outlet">{o}</h2><p class="pn-glossary-today">In today\'s issue: 9 articles</p>'
        for o in outlets) + "</div>"
    sections.append(("Glossary", True, [("page", "Glossary", glossary)]))

    files, spine, navs = {}, ["index.html"], []
    files["index.html"] = XHTML.format(title="Index", body="<p>master index</p>")
    for f, (name, _single, entries) in enumerate(sections):
        menu = f"feed_{f}/index.html"
        arts = [e[1] if e[0] == "article" else {"title": e[1], "description": ""} for e in entries]
        files[menu] = XHTML.format(title=name, body=menu_html(arts))
        spine.append(menu)
        kids = []
        for m, e in enumerate(entries):
            page = f"feed_{f}/article_{m}/index.html"
            body = article_html(e[1]) if e[0] == "article" else e[2]
            files[page] = XHTML.format(title=arts[m]["title"], body=body)
            spine.append(page)
            kids.append((arts[m]["title"], page))
        navs.append((name, menu, kids))

    def nav(label, src, inner=""):
        return (f'<navPoint id="n{abs(hash(src))}" playOrder="0"><navLabel><text>{label}</text></navLabel>'
                f'<content src="{src}"/>{inner}</navPoint>')

    ncx = ('<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           '<head/><docTitle><text>t</text></docTitle><navMap>'
           + "".join(nav(n, m, "".join(nav(t, p) for t, p in kids)) for n, m, kids in navs)
           + "</navMap></ncx>")
    items = "".join(f'<item id="p{i}" href="{p}" media-type="application/xhtml+xml"/>' for i, p in enumerate(spine))
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
           'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>t</dc:title>'
           '<meta name="cover" content="cover"/></metadata><manifest>' + items
           + '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
           '<item id="cover" href="cover.jpg" media-type="image/jpeg"/></manifest><spine toc="ncx">'
           + "".join(f'<itemref idref="p{i}"/>' for i in range(len(spine))) + "</spine></package>")
    container = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles></container>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", container)
        z.writestr("content.opf", opf)
        z.writestr("toc.ncx", ncx)
        z.writestr("cover.jpg", build.make_banner({"name": "Pocket News"}, "Cover"))
        for name, data in files.items():
            z.writestr(name, data)


@unittest.skipUnless(HAVE_IMAGING or REQUIRE_IMAGING, "needs python3-pil and python3-lxml (the image's packages)")
class FrontPageBook(unittest.TestCase):
    PAPER = {"name": "Pocket News"}

    def build_book(self, final_plan=None, remove_urls=(), missing=()):
        """Write the book, post-process it the way cmd_build does, and return (path, report)."""
        plan = make_plan()
        tmp = tempfile.mkdtemp(dir=TMP_ROOT)
        self.addCleanup(lambda: [os.remove(os.path.join(tmp, f)) for f in os.listdir(tmp)] and os.rmdir(tmp))
        path = os.path.join(tmp, "paper.epub")
        write_book(path, plan, missing)
        names = ["Today's Reading", "Lead Story", "Politics", "Play", "Financial", "Glossary"]
        banners = {n: build.make_banner(self.PAPER, n) for n in names}
        singles = {"Today's Reading", "Lead Story", "Glossary"}
        report = build.postprocess_epub(path, banners, singles, 2, final_plan=final_plan or plan,
                                        remove_urls=set(remove_urls))
        return path, report

    def summary(self, book):
        p, root = build.summary_root(book)
        entries = {}
        for li in root.xpath('//x:ul[@class="pn-summary-list"]/x:li', namespaces=NS):
            head = "".join(li.xpath('.//x:span[@class="pn-summary-head"]//text()', namespaces=NS))
            entries[head] = [build._resolve(p, a.get("href")) for a in li.xpath(".//x:a", namespaces=NS)]
        edition = "".join(root.xpath('//x:p[@class="pn-edition"]//text()', namespaces=NS))
        return p, entries, edition

    def headline(self, book, page):
        return "".join(book.xml(page).xpath('//x:h1[@class="pn-headline"]//text()', namespaces=NS))

    def assert_clean(self, path):
        problems, lines = build.verify_layout(build.Epub(path))
        self.assertEqual(problems, [])
        return lines

    def test_every_headline_links_to_its_article(self):
        path, report = self.build_book()
        book = build.Epub(path)
        _, entries, edition = self.summary(book)
        self.assertEqual(len(entries), 6)
        self.assertEqual(report["summary_linked"], 6)
        spine = [p for _, p in book.spine_paths()]
        for head, targets in entries.items():
            self.assertEqual(len(targets), 1, head)
            self.assertIn(targets[0], spine)
            self.assertEqual(self.headline(book, targets[0]), head)
        self.assertIn("6 articles", edition)
        lines = self.assert_clean(path)
        self.assertIn("Summary:  6 entries, 6 linked, 5 with a summary", lines)
        self.assertIn("Sections: 3 divider page(s)", lines)

    def test_links_are_short_enough_for_crossink(self):
        path, _ = self.build_book()
        _, root = build.summary_root(build.Epub(path))
        hrefs = [a.get("href") for a in root.xpath("//x:a", namespaces=NS)]
        self.assertEqual(len(hrefs), 6)
        self.assertTrue(all(len(h.encode()) <= build.CROSSINK_HREF_MAX for h in hrefs), hrefs)
        self.assertTrue(all(h.startswith("../../feed_") for h in hrefs), hrefs)

    def test_section_pages_are_dividers(self):
        path, report = self.build_book()
        book = build.Epub(path)
        self.assertEqual(report["dividers"], 3)
        for f in (2, 3, 4):                                  # Politics, Play, Financial
            root = book.xml(f"feed_{f}/index.html")
            self.assertTrue(root.xpath('//x:div[@class="pn-banner"]/x:img', namespaces=NS))
            self.assertFalse(root.xpath("//x:a | //x:li | //x:ul", namespaces=NS))
        # Still in the reading order, with a chapter entry nesting its articles.
        spine = [p for _, p in book.spine_paths()]
        self.assertEqual(spine.index("feed_2/index.html") + 1, spine.index("feed_2/article_0/index.html"))
        tops = book.ncx.find("ncx:navMap", NS).findall("ncx:navPoint", NS)
        politics = next(n for n in tops if "".join(n.find("ncx:navLabel/ncx:text", NS).itertext()) == "Politics")
        self.assertEqual(politics.find("ncx:content", NS).get("src"), "feed_2/index.html")
        self.assertEqual(len(politics.findall("ncx:navPoint", NS)), 3)

    def test_a_single_article_section(self):
        path, _ = self.build_book()
        book = build.Epub(path)
        tops = book.ncx.find("ncx:navMap", NS).findall("ncx:navPoint", NS)
        play = next(n for n in tops if "".join(n.find("ncx:navLabel/ncx:text", NS).itertext()) == "Play")
        self.assertEqual(play.find("ncx:content", NS).get("src"), "feed_3/index.html")
        self.assertEqual([k.find("ncx:content", NS).get("src") for k in play.findall("ncx:navPoint", NS)],
                         ["feed_3/article_0/index.html"])

    def test_a_trimmed_article_leaves_no_entry_and_no_link(self):
        plan = make_plan()
        trimmed = plan["sections"][0]["articles"].pop(2)          # Politics trimmed after the last pass
        plan["article_count"] = 5
        path, _ = self.build_book(final_plan=plan, remove_urls={trimmed["url"]})
        book = build.Epub(path)
        _, entries, edition = self.summary(book)
        self.assertNotIn(trimmed["title"], entries)
        self.assertEqual(len(entries), 5)
        self.assertIn("5 articles", edition)
        self.assertNotIn("feed_2/article_2/index.html", book.files)
        self.assert_clean(path)

    def test_an_article_lost_on_the_last_pass(self):
        """Its page isn't in the book. drop_missing takes it out of the final plan; the entry goes."""
        lost = make_plan()["sections"][0]["articles"][0]
        plan = make_plan()
        plan["sections"][0]["articles"].pop(0)
        plan["article_count"] = 5
        path, _ = self.build_book(final_plan=plan, missing={lost["url"]})
        _, entries, edition = self.summary(build.Epub(path))
        self.assertNotIn(lost["title"], entries)
        self.assertIn("5 articles", edition)
        self.assert_clean(path)

    def test_an_entry_without_its_article_is_removed_even_if_the_plan_has_it(self):
        lost = make_plan()["sections"][0]["articles"][0]
        path, report = self.build_book(missing={lost["url"]})     # the final plan still lists it
        _, entries, edition = self.summary(build.Epub(path))
        self.assertNotIn(lost["title"], entries)
        self.assertEqual(report["summary_linked"], 5)
        self.assertIn("5 articles", edition)
        self.assert_clean(path)

    def test_an_empty_section_leaves_the_book(self):
        plan = make_plan()
        money = plan["sections"].pop(2)["articles"][0]
        plan["article_count"] = 5
        path, report = self.build_book(final_plan=plan, remove_urls={money["url"]})
        book = build.Epub(path)
        self.assertEqual(report["empty_sections_removed"], 1)
        self.assertNotIn("feed_4/index.html", book.files)
        labels = ["".join(n.find("ncx:navLabel/ncx:text", NS).itertext())
                  for n in book.ncx.find("ncx:navMap", NS).findall("ncx:navPoint", NS)]
        self.assertNotIn("Financial", labels)
        _, entries, _ = self.summary(book)
        self.assertNotIn("A money story", entries)
        self.assert_clean(path)

    # verify catches a broken front page

    def tampered(self, change):
        path, _ = self.build_book()
        book = build.Epub(path)
        p, root = build.summary_root(book)
        change(book, p, root)
        book.put_xml(p, root)
        book.save(path)
        problems, _ = build.verify_layout(build.Epub(path))
        return problems

    def links(self, root):
        return root.xpath('//x:span[@class="pn-summary-head"]/x:a', namespaces=NS)

    def test_verify_dead_link(self):
        def change(book, p, root):
            self.links(root)[0].set("href", "../../feed_9/article_0/index.html")
        self.assertTrue(any("isn't an article in the book" in m for m in self.tampered(change)))

    def test_verify_two_entries_one_target(self):
        def change(book, p, root):
            a = self.links(root)
            a[2].set("href", a[1].get("href"))
        problems = self.tampered(change)
        self.assertTrue(any("link to the same article" in m for m in problems), problems)
        self.assertTrue(any("another headline" in m for m in problems), problems)

    def test_verify_missing_link(self):
        def change(book, p, root):
            a = self.links(root)[0]
            a.getparent().text = a.text
            a.getparent().remove(a)
        self.assertTrue(any("has 0 links, not 1" in m for m in self.tampered(change)))

    def test_verify_href_too_long_for_crossink(self):
        def change(book, p, root):
            a = self.links(root)[0]
            a.set("href", "./" * 40 + a.get("href"))
        self.assertTrue(any("longer than 95 bytes" in m for m in self.tampered(change)))

    def test_verify_a_section_page_with_its_list(self):
        def change(book, p, root):
            page = "feed_2/index.html"
            menu = book.xml(page)
            body = menu.find("x:body", NS)
            ul = book.etree.SubElement(body, f"{{{NS['x']}}}ul")
            li = book.etree.SubElement(ul, f"{{{NS['x']}}}li")
            book.etree.SubElement(li, f"{{{NS['x']}}}a", {"href": "article_0/index.html"}).text = "x"
            book.put_xml(page, menu)
        self.assertTrue(any("feed_2/index.html: a section page with an article list or links" in m
                            for m in self.tampered(change)))

    def test_verify_a_divider_without_articles(self):
        def change(book, p, root):
            nav_map = book.ncx.find("ncx:navMap", NS)
            play = next(n for n in nav_map.findall("ncx:navPoint", NS)
                        if "".join(n.find("ncx:navLabel/ncx:text", NS).itertext()) == "Play")
            play.remove(play.find("ncx:navPoint", NS))
        problems = self.tampered(change)
        self.assertTrue(any("feed_3/index.html: the chapter entry nests 0 article(s), the section has 1" in m
                            for m in problems), problems)


if __name__ == "__main__":
    unittest.main()
