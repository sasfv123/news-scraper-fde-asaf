"""Tests for the Israel Hayom and Maariv scrapers with small fake pages (no real requests)."""
import json
import unittest

from scrapers.common import SiteUnavailableError
from scrapers.israelhayom import IsraelHayomScraper
from scrapers.maariv import MaarivScraper

from tests.test_kan import FakeSession

BODY = "זהו משפט ארוך בעברית שמספיק כדי להיחשב פסקה אמיתית של כתבה חדשותית מלאה. " * 4


def article_html(body=BODY, extra=""):
    data = {"@type": "NewsArticle", "headline": "כותרת מהנתונים | חדשות", "description": "תקציר הכתבה",
            "datePublished": "2026-12-23T06:58:00+0200", "author": [{"@type": "Person", "name": "ירון אברהם"}],
            "image": {"url": "https://img.example/x.jpg"}, "articleBody": body}
    return (f'<html><head><script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'
            f'</head><body><h1>הכותרת בדף</h1>{extra}</body></html>')


class TestLinksAndSections(unittest.TestCase):
    def test_israel_hayom(self):
        html = """<a href="/news/politics/article/22122893">ברגע האחרון: כך הממשלה פתרה את משבר התקציב</a>
                  <a href="/news/geopolitics/article/1">איזנקוט עבר את מבחן טראמפ הראשון אך המוקשים לפניו</a>
                  <a href="/writer/someone">דני זקן שליח היום בפלורידה ארוך מספיק</a>"""
        links = IsraelHayomScraper.parse_article_links(html, "https://www.israelhayom.co.il/news")
        self.assertEqual(len(links), 2)
        self.assertEqual([IsraelHayomScraper.section_of(u) for u in links], ["politic", "politic"])

    def test_maariv(self):
        html = """<a href="https://www.maariv.co.il/news/military/article-1401604">כ"ץ מספר על ההצעה שהעביר לאיזנקוט</a>
                  <a href="/news/health/article-1">קטלני יותר מקורונה: נגיף מסוכן גרם למותה של אישה</a>"""
        links = MaarivScraper.parse_article_links(html, "https://www.maariv.co.il/news")
        self.assertEqual({MaarivScraper.section_of(u) for u in links}, {"defense", ""})  # health is not ours


class TestArticle(unittest.TestCase):
    def test_fields_from_the_data_block(self):
        url = "https://www.israelhayom.co.il/news/defense/article/123"
        art = IsraelHayomScraper.parse_article(article_html(), url)
        self.assertEqual(art.title, "הכותרת בדף")                     # the page's own headline
        self.assertEqual(art.published, "2026-12-23T06:58:00+02:00")  # "+0200" is read correctly
        self.assertEqual((art.category, art.category_name), ("defense", "צבא וביטחון"))
        self.assertEqual(art.author, "ירון אברהם")
        self.assertEqual(art.image_url, "https://img.example/x.jpg")
        self.assertEqual(art.source, "israelhayom")
        self.assertIn("משפט ארוך", art.text)

    def test_page_paragraphs_when_the_data_block_has_only_a_part(self):
        paragraphs = "".join(f"<p>{BODY} {n}</p>" for n in range(3)) + "<p>• כתבה קשורה עם קישור שאינה חלק מהטקסט של הכתבה</p>"
        art = MaarivScraper.parse_article(article_html(body="קצר", extra=paragraphs),
                                          "https://www.maariv.co.il/news/politics/article-1")
        self.assertEqual(len(art.text.splitlines()), 3)  # the bullet link is not part of the text

    def test_block_raises_site_unavailable(self):
        with self.assertRaises(SiteUnavailableError):
            IsraelHayomScraper(session=FakeSession(status=403), delay=0).list_articles("politic")

    def test_bot_protection_page_counts_as_a_block(self):
        page = "<html><title>Radware Block Page</title>We are sorry... we think you are a bot</html>"
        session = FakeSession(pages={"https://www.israelhayom.co.il/sport": page})
        with self.assertRaises(SiteUnavailableError):
            IsraelHayomScraper(session=session, delay=0).list_articles("sport")

    def test_maariv_sport_is_on_its_own_address(self):
        html = '<a href="https://sport1.maariv.co.il/israeli-soccer/article/2029386/">בית"ר ירושלים מעוניינת לצרף בלם מליגת העל</a>'
        links = MaarivScraper.parse_article_links(html, "https://sport1.maariv.co.il/")
        self.assertEqual([MaarivScraper.section_of(u) for u in links], ["sport"])


if __name__ == "__main__":
    unittest.main()
