"""Tests for the ynet scraper with small fake pages, so they never contact the real site."""
import unittest

from scrapers.common import SiteUnavailableError
from scrapers.ynet import YnetScraper, israel_time

from tests.test_kan import FakeSession

LONG = "זהו משפט ארוך בעברית שמספיק כדי להיחשב פסקה אמיתית של כתבה חדשותית מלאה"

SECTION_HTML = """
<html><body>
  <a href="https://www.ynet.co.il/news/article/hy11nl800wmx">"אנחנו עדיין בקרב": עם לוחמי השריון בלבנון</a>
  <a href="/news/article/hy11nl800wmx?utm=x">קצר</a>
  <a href="https://www.ynet.co.il/sport/israelisoccer/article/abc123">מכבי חיפה ניצחה במשחק הליגה אמש</a>
  <a href="https://www.ynet.co.il/news/blogs/article/blog1">בלוג אישי של כותב על נושא כלשהו</a>
  <a href="https://www.ynet.co.il/news/category/185">פוליטי מדיני</a>
  <a href="https://www.ynet.co.il/article/promo1">כתבה שיווקית בלי מדור בכתובת שלה</a>
</body></html>
"""

ARTICLE_HTML = f"""
<html><head>
<meta property="og:image" content="https://ynet-pic1.yit.co.il/x.jpg">
<script type="application/ld+json">{{"@type": "NewsArticle", "headline": "כותרת מהנתונים",
 "description": "תקציר מהנתונים", "datePublished": "2026-12-23T05:57:14.154168Z",
 "author": {{"@type": "Person", "name": "אלישע בן קימון"}}}}</script>
</head><body>
  <div class="category-breadcrumbs-1280">
    <a href="https://www.ynet.co.il/news">חדשות</a>
    <a href="https://www.ynet.co.il/news/category/185">פוליטי מדיני</a>
    <a href="https://www.ynet.co.il/news/category/344">צבא וביטחון</a>
  </div>
  <h1 class="mainTitle">"אנחנו עדיין בקרב"</h1>
  <div class="subTitle">כמעט 10 חודשים אחרי התמרון</div>
  <div class="text_editor_paragraph rtl">{LONG}</div>
  <div class="text_editor_paragraph rtl"></div>
  <div class="text_editor_paragraph rtl">{LONG} ועוד</div>
  <div class="text_editor_paragraph rtl">{LONG}</div>
</body></html>
"""


class TestParsing(unittest.TestCase):
    def test_sections_are_fixed_and_need_no_request(self):
        sections = YnetScraper(session=FakeSession(fail=True), delay=0).discover_sections()
        self.assertEqual(sections["defense"], "צבא וביטחון")
        self.assertIn("sport", sections)

    def test_article_links_keep_news_and_sport_but_not_blogs_or_promos(self):
        links = YnetScraper.parse_article_links(SECTION_HTML, "https://www.ynet.co.il/news/category/185")
        self.assertEqual(set(links), {"https://www.ynet.co.il/news/article/hy11nl800wmx",
                                      "https://www.ynet.co.il/sport/israelisoccer/article/abc123"})
        self.assertIn("לוחמי השריון", links["https://www.ynet.co.il/news/article/hy11nl800wmx"])

    def test_article_fields_and_deepest_known_section(self):
        art = YnetScraper.parse_article(ARTICLE_HTML, "https://www.ynet.co.il/news/article/hy11nl800wmx")
        self.assertEqual(art.title, '"אנחנו עדיין בקרב"')
        self.assertEqual(art.subtitle, "כמעט 10 חודשים אחרי התמרון")
        self.assertEqual(art.published, "2026-12-23T07:57:14+02:00")  # UTC -> Israel time
        self.assertEqual((art.category, art.category_name), ("defense", "צבא וביטחון"))
        self.assertEqual(art.author, "אלישע בן קימון")
        self.assertEqual(art.image_url, "https://ynet-pic1.yit.co.il/x.jpg")
        self.assertEqual(art.source, "ynet")
        self.assertEqual(len(art.text.splitlines()), 2)  # empty and repeated paragraphs are dropped

    def test_section_from_address_when_breadcrumb_is_unknown(self):
        html = ARTICLE_HTML.replace("category/344", "category/9999").replace("category/185", "category/9998")
        art = YnetScraper.parse_article(html, "https://www.ynet.co.il/sport/israelisoccer/article/abc123")
        self.assertEqual(art.category, "sport")

    def test_israel_time_handles_bad_values(self):
        self.assertEqual(israel_time("not a date"), "")


class TestRequests(unittest.TestCase):
    def test_block_raises_site_unavailable(self):
        scraper = YnetScraper(session=FakeSession(status=403), delay=0)
        with self.assertRaises(SiteUnavailableError) as ctx:
            scraper.list_articles("politic")
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
