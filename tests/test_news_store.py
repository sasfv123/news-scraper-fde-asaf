"""Tests for the article archive and its free-text search, on a temporary database."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from news_store import NewsStore, detect_category, query_terms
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


class TestDetectCategory(unittest.TestCase):
    def test_topic_names_are_categories(self):
        self.assertEqual(detect_category("ביטחון"), "defense")
        self.assertEqual(detect_category("הביטחון"), "defense")
        self.assertEqual(detect_category("ספורט"), "sport")
        self.assertEqual(detect_category("חדשות ספורט"), "sport")  # "חדשות" is a stop word
        self.assertEqual(detect_category("פוליטיקה"), "politic")

    def test_free_questions_are_not_categories(self):
        self.assertIsNone(detect_category("מה קורה ביחסים בין ישראל לאיראן?"))
        self.assertIsNone(detect_category("ספורט ואיראן"))
        self.assertIsNone(detect_category("מה קורה?"))


class TestStore(StoreTestCase):
    def test_save_is_idempotent(self):
        a = article(1, "כותרת", "טקסט")
        self.assertTrue(self.store.save_article(a))
        self.assertFalse(self.store.save_article(a))
        self.assertTrue(self.store.has_url(a.url))

    def test_search_finds_words_inside_the_text_in_any_category(self):
        self.store.save_article(article(1, "גמר הגביע בכדורגל", "המשחק נדחה בגלל המתיחות בין ישראל לאיראן",
                                        category="sport", category_name="ספורט"))
        self.store.save_article(article(2, "מזג האוויר", "גשם צפוי מחר"))
        results = self.store.search("ישראל איראן")
        self.assertEqual([r["category_name"] for r in results], ["ספורט"])

    def test_prefixed_query_word_matches(self):
        self.store.save_article(article(1, "דיון בכנסת", "שר החוץ דיבר על איראן"))
        self.assertEqual(len(self.store.search("לאיראן")), 1)

    def test_only_articles_with_all_keywords_are_found(self):
        self.store.save_article(article(1, "ישראל", "ידיעה על ישראל בלבד"))
        self.store.save_article(article(2, "איראן", "ידיעה על איראן בלבד"))
        self.store.save_article(article(3, "עימות", "ישראל ואיראן בעימות"))
        self.assertEqual([r["title"] for r in self.store.search("ישראל איראן")], ["עימות"])

    def test_headline_matches_first_then_newer(self):
        self.store.save_article(article(1, "ידיעה ישנה", "ישראל ואיראן", age_days=1))
        self.store.save_article(article(2, "ידיעה חדשה", "ישראל ואיראן", age_days=0))
        self.store.save_article(article(3, "ישראל ואיראן בכותרת", "ישראל ואיראן", age_days=3))
        titles = [r["title"] for r in self.store.search("ישראל איראן")]
        self.assertEqual(titles, ["ישראל ואיראן בכותרת", "ידיעה חדשה", "ידיעה ישנה"])

    def test_latest_in_category_newest_first(self):
        self.store.save_article(article(1, "ישן", "טקסט", category="defense", age_days=3))
        self.store.save_article(article(2, "חדש", "טקסט", category="defense", age_days=1))
        self.store.save_article(article(3, "אחר", "טקסט", category="politic", age_days=1))
        self.store.save_article(article(4, "ישן מדי", "טקסט", category="defense", age_days=9))
        self.assertEqual([r["title"] for r in self.store.latest_in_category("defense")], ["חדש", "ישן"])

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



class TestSources(StoreTestCase):
    def test_old_archive_without_source_column_is_upgraded(self):
        path = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE articles (id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL, subtitle TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',
                category_name TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',
                image_url TEXT NOT NULL DEFAULT '', published_at TEXT NOT NULL,
                published_local TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, scraped_at TEXT NOT NULL);
            CREATE TABLE collector_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
                finished_at TEXT, status TEXT NOT NULL DEFAULT 'running',
                new_articles INTEGER NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '');
            INSERT INTO articles (url, title, published_at, text, scraped_at)
                VALUES ('https://www.kan.org.il/x/', 'ישן', '2026-12-22T10:00:00+00:00', 'טקסט', 'now');
        """)
        conn.commit()
        conn.close()
        store = NewsStore(str(path))
        with store._connect() as c:
            self.assertEqual(c.execute("SELECT source FROM articles").fetchone()[0], "kan")
        store.finish_run(store.start_run("ynet"), "ok", 0)
        self.assertIsNotNone(store.last_round("ynet"))

    def test_status_lists_sites_kan_first_and_blocked_sites(self):
        self.store.save_article(article(1, "כתבה מכאן", "טקסט"))
        ynet = article(2, "כתבה מ-ynet", "טקסט")
        ynet.url, ynet.source = "https://www.ynet.co.il/news/article/a1", "ynet"
        self.store.save_article(ynet)
        self.store.finish_run(self.store.start_run("kan"), "blocked", 0, "HTTP 403")
        self.store.finish_run(self.store.start_run("ynet"), "ok", 1)
        status = self.store.status()
        self.assertEqual(status["sources"], ["kan", "ynet"])
        self.assertEqual(status["blocked_sources"], ["kan"])
        self.store.finish_run(self.store.start_run("kan"), "ok", 0)
        self.assertEqual(self.store.status()["blocked_sources"], [])

    def test_last_round_is_per_site(self):
        self.store.finish_run(self.store.start_run("kan"), "blocked", 0)
        self.store.finish_run(self.store.start_run("ynet"), "ok", 0)
        self.assertEqual(self.store.last_round("kan")[0], "blocked")
        self.assertEqual(self.store.last_round("ynet")[0], "ok")

if __name__ == "__main__":
    unittest.main()
