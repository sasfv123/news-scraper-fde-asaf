"""Tests for the article archive and its free-text search, on a temporary database."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from news_store import NewsStore, query_terms
from scrapers.kan import Article


def days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat(timespec="seconds")


def article(n, title, text, category="politic", category_name="פוליטי", age_days=1, subtitle=""):
    return Article(url=f"https://www.kan.org.il/content/kan-news/{category}/{n}/", title=title, text=text,
                   subtitle=subtitle, category=category, category_name=category_name, published=days_ago(age_days))


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = NewsStore(str(Path(self.tmp.name) / "news.db"))

    def tearDown(self):
        self.tmp.cleanup()


class TestQueryTerms(unittest.TestCase):
    def test_free_question_keeps_only_topic_words(self):
        groups = query_terms("מה קורה ביחסים בין ישראל לאיראן?")
        self.assertEqual([g[0] for g in groups], ["ביחסים", "ישראל", "לאיראן"])
        self.assertIn("איראן", groups[2])  # prefix removed
        self.assertIn("יחסים", groups[0])  # prefix removed
        self.assertIn("פגינ", query_terms("מפגינים")[0])  # plural ending removed (long words only)

    def test_short_word_not_over_cut(self):
        self.assertEqual(query_terms("מלחמה"), [["מלחמה", "לחמה"]])

    def test_only_stopwords_gives_nothing(self):
        self.assertEqual(query_terms("מה קורה היום?"), [])


class TestStore(StoreTestCase):
    def test_save_is_idempotent(self):
        a = article(1, "כותרת", "טקסט")
        self.assertTrue(self.store.save_article(a))
        self.assertFalse(self.store.save_article(a))
        self.assertTrue(self.store.has_url(a.url))

    def test_search_finds_words_inside_the_text_in_any_category(self):
        self.store.save_article(article(1, "גמר הגביע בכדורגל", "המשחק נדחה בגלל המתיחות מול איראן",
                                        category="sport", category_name="ספורט"))
        self.store.save_article(article(2, "מזג האוויר", "גשם צפוי מחר"))
        results = self.store.search("יחסי ישראל איראן")
        self.assertEqual([r["category_name"] for r in results], ["ספורט"])

    def test_prefixed_query_word_matches(self):
        self.store.save_article(article(1, "דיון בכנסת", "שר החוץ דיבר על איראן"))
        self.assertEqual(len(self.store.search("לאיראן")), 1)

    def test_more_matched_words_ranks_first(self):
        self.store.save_article(article(1, "ישראל", "ידיעה על ישראל בלבד"))
        self.store.save_article(article(2, "ישראל ואיראן", "ישראל ואיראן בעימות"))
        results = self.store.search("ישראל איראן")
        self.assertEqual(results[0]["url"].rstrip("/").split("/")[-1], "2")

    def test_common_word_alone_is_not_enough(self):
        for n in range(20):
            self.store.save_article(article(n, f"ידיעה {n}", "ידיעה כללית על ישראל"))
        self.store.save_article(article(100, "הכנסת", "דיון על ישראל ואיראן"))
        self.store.save_article(article(101, "כדורגל", "המשחק נדחה בגלל איראן", category="sport"))
        found = {r["title"] for r in self.store.search("יחסי ישראל איראן")}
        self.assertEqual(found, {"הכנסת", "כדורגל"})

    def test_older_than_seven_days_is_not_found_and_is_pruned(self):
        self.store.save_article(article(1, "איראן ישן", "איראן", age_days=10))
        self.store.save_article(article(2, "איראן חדש", "איראן", age_days=2))
        self.assertEqual([r["title"] for r in self.store.search("איראן")], ["איראן חדש"])
        self.assertEqual(self.store.prune(), 1)

    def test_status_reports_counts_and_last_run(self):
        self.store.save_article(article(1, "א", "טקסט", category="politic"))
        self.store.save_article(article(2, "ב", "טקסט", category="sport"))
        run = self.store.start_run()
        self.store.finish_run(run, "blocked", 0, "HTTP 403")
        status = self.store.status()
        self.assertEqual((status["article_count"], status["category_count"]), (2, 2))
        self.assertEqual(status["last_status"], "blocked")
        self.assertIsNone(status["last_success"])


if __name__ == "__main__":
    unittest.main()
