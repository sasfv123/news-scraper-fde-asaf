"""Tests for the Kan scraper with small fake pages, so they never contact the real site.

Run all tests:  .venv\\Scripts\\python.exe -m unittest discover tests
"""
import unittest

import requests

from scrapers.kan import KanScraper, PageNotFoundError, SiteUnavailableError

LONG = "זהו משפט ארוך בעברית שמספיק כדי להיחשב פסקה אמיתית של כתבה חדשותית מלאה"

HOME_HTML = """
<html><body>
  <a href="/content/kan-news/politic/">פוליטי</a>
  <a href="https://www.kan.org.il/content/kan-news/sport/">ספורט</a>
  <a href="/content/kan-news/politic/1132549/">חרף הביקורת באוצר: אבישר גיבתה את מתווה הפטור</a>
  <a href="/tv-guide/">לוח שידורים</a>
</body></html>
"""

SECTION_HTML = """
<html><body>
  <a href="/content/kan-news/politic/1132549/">חרף הביקורת באוצר: אבישר גיבתה את מתווה הפטור</a>
  <a href="/content/kan-news/politic/1132549/?ref=x">קצר</a>
  <a href="https://www.kan.org.il/content/kan-news/sport/1131469/">ברצלונה משלמת לאוריין גורן שבעת אלפים יורו</a>
  <a href="/content/kan-news/politic/">פוליטי</a>
</body></html>
"""

ARTICLE_HTML = f"""
<html><head>
<meta property="og:image" content="https://img.kan.org.il/x.jpg">
<script type="application/ld+json">{{"@type": "NewsArticle", "headline": "כותרת מהנתונים",
 "description": "תקציר הכתבה", "datePublished": "2026-12-21T19:30:00+02:00",
 "author": {{"@type": "Person", "name": "גילי כהן"}}}}</script>
<script type="application/ld+json">{{"@type": "BreadcrumbList", "itemListElement": [
 {{"position": 1, "name": "ראשי"}}, {{"position": 2, "name": "כאן חדשות"}},
 {{"position": 3, "name": "פוליטי"}}, {{"position": 4, "name": "כותרת &quot;מצוטטת&quot;"}}]}}</script>
</head><body>
  <h1>כותרת הכתבה</h1>
  <p>קצר</p>
  <p>{LONG}</p>
  <p>{LONG} ועוד</p>
</body></html>
"""


class FakeResponse:
    def __init__(self, status, content):
        self.status_code = status
        self.content = content.encode("utf-8")


class FakeSession:
    def __init__(self, pages=None, fail=False, status=None):
        self.headers = {}
        self.pages = pages or {}
        self.fail = fail
        self.status = status

    def get(self, url, timeout):
        if self.fail:
            raise requests.ConnectionError("no network")
        if self.status:
            return FakeResponse(self.status, "blocked")
        if url in self.pages:
            return FakeResponse(200, self.pages[url])
        return FakeResponse(404, "not found")


class TestParsing(unittest.TestCase):
    def test_finds_sections_with_hebrew_names(self):
        self.assertEqual(KanScraper.parse_sections(HOME_HTML), {"politic": "פוליטי", "sport": "ספורט"})

    def test_finds_only_article_links(self):
        links = KanScraper.parse_article_links(SECTION_HTML, "https://www.kan.org.il/content/kan-news/politic/")
        self.assertEqual(sorted(links), [
            "https://www.kan.org.il/content/kan-news/politic/1132549/",
            "https://www.kan.org.il/content/kan-news/sport/1131469/",
        ])

    def test_reads_all_article_fields(self):
        url = "https://www.kan.org.il/content/kan-news/politic/1132549/"
        art = KanScraper.parse_article(ARTICLE_HTML, url)
        self.assertEqual(art.title, "כותרת הכתבה")
        self.assertEqual(art.subtitle, "תקציר הכתבה")
        self.assertEqual(art.published, "2026-12-21T19:30:00+02:00")
        self.assertEqual(art.category, "politic")
        self.assertEqual(art.category_name, "פוליטי")
        self.assertEqual(art.author, "גילי כהן")
        self.assertEqual(art.image_url, "https://img.kan.org.il/x.jpg")
        self.assertEqual(len(art.text.splitlines()), 2)  # the short "קצר" paragraph is ignored


class TestRequests(unittest.TestCase):
    def test_block_raises_site_unavailable_with_status(self):
        scraper = KanScraper(session=FakeSession(status=403), delay=0)
        with self.assertRaises(SiteUnavailableError) as ctx:
            scraper.list_articles("politic")
        self.assertEqual(ctx.exception.status_code, 403)

    def test_missing_page_is_page_not_found(self):
        scraper = KanScraper(session=FakeSession(), delay=0)
        with self.assertRaises(PageNotFoundError):
            scraper.fetch_article("https://www.kan.org.il/content/kan-news/politic/1/")

    def test_network_failure_raises_site_unavailable(self):
        with self.assertRaises(SiteUnavailableError):
            KanScraper(session=FakeSession(fail=True), delay=0).discover_sections()


if __name__ == "__main__":
    unittest.main()
