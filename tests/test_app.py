"""Tests for accounts and search pages, using a temporary database and fake scraper/summarizer."""
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from datetime import datetime, timedelta, timezone

from app import create_app
from scrapers.kan import Article
from summarizer import SummaryError

SUMMARY = {"summary": "זה הסיכום", "key_points": [{"text": "נקודה חשובה", "sources": [1]}]}


def recent_article():
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")
    return Article(url="https://www.kan.org.il/content/kan-news/sport/1/", title="משחק הכדורגל נדחה",
                   text="המשחק נדחה בגלל המתיחות מול איראן", subtitle="תקציר הכתבה",
                   category="sport", category_name="ספורט", published=published)


class FakeSummarizer:
    error = None

    def summarize(self, topic, articles):
        if self.error:
            raise self.error
        return SUMMARY


class AppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        FakeSummarizer.error = None
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test",
            "DATABASE_PATH": self.db_path,
            "NEWS_DATABASE_PATH": str(Path(self.tmp.name) / "news.db"),
            "SUMMARIZER_FACTORY": FakeSummarizer,
        })
        self.store = self.app.config["NEWS_STORE"]
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def csrf(self, path):
        html = self.client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)

    def register(self, username="dana", password="password123", confirm=None):
        return self.client.post("/register", data={
            "csrf": self.csrf("/register"), "username": username,
            "password": password, "confirm": confirm or password})

    def login(self, username="dana", password="password123"):
        return self.client.post("/login", data={
            "csrf": self.csrf("/login"), "username": username, "password": password})

    def search(self, topic="פוליטיקה"):
        return self.client.post("/search", data={"csrf": self.csrf("/search"), "topic": topic})


class TestAccounts(AppTestCase):
    def test_register_then_login(self):
        self.assertEqual(self.register().status_code, 302)
        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/search"))

    def test_password_is_not_stored_as_plain_text(self):
        self.register(password="my-secret-pass")
        conn = sqlite3.connect(self.db_path)
        stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        conn.close()
        self.assertNotIn("my-secret-pass", stored)
        self.assertTrue(stored.startswith("scrypt:"))

    def test_wrong_password_is_rejected(self):
        self.register()
        response = self.login(password="wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertIn("שם משתמש או סיסמה שגויים", response.get_data(as_text=True))

    def test_duplicate_username_is_rejected(self):
        self.register()
        response = self.register(username="DANA")  # usernames are not case-sensitive
        self.assertIn("כבר תפוס", response.get_data(as_text=True))

    def test_short_password_and_mismatch_are_rejected(self):
        self.assertIn("8 תווים", self.register(password="short").get_data(as_text=True))
        self.assertIn("אינן תואמות", self.register(confirm="different123").get_data(as_text=True))

    def test_logout(self):
        self.register()
        self.login()
        self.client.post("/logout", data={"csrf": self.csrf("/search")})
        self.assertEqual(self.client.get("/search").status_code, 302)

    def test_form_without_csrf_token_is_refused(self):
        response = self.client.post("/register", data={"username": "x", "password": "y"})
        self.assertEqual(response.status_code, 400)


class TestSearch(AppTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.login()
        self.store.save_article(recent_article())

    def test_search_requires_login(self):
        self.client.post("/logout", data={"csrf": self.csrf("/search")})
        response = self.client.get("/search")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_free_text_search_shows_summary_category_and_link(self):
        html = self.search("מה קורה ביחסים בין ישראל לאיראן?").get_data(as_text=True)
        self.assertIn("זה הסיכום", html)
        self.assertIn("נקודה חשובה", html)
        self.assertIn('<span class="badge">ספורט</span>', html)
        self.assertIn('href="https://www.kan.org.il/content/kan-news/sport/1/"', html)
        self.assertIn("תקציר הכתבה", html)

    def test_status_line_shows_archive_size(self):
        self.assertIn("במאגר 1 כתבות", self.client.get("/search").get_data(as_text=True))

    def test_nothing_found_message(self):
        self.assertIn("לא נמצאו כתבות", self.search("טניס שולחן").get_data(as_text=True))

    def test_empty_archive_after_block_says_site_unreachable(self):
        self.store.prune(days=-1)  # empty the archive
        run = self.store.start_run()
        self.store.finish_run(run, "blocked", 0, "HTTP 403")
        self.assertIn("לא הצלחנו להתחבר לאתר החדשות", self.search().get_data(as_text=True))

    def test_block_with_saved_articles_shows_warning_but_still_works(self):
        run = self.store.start_run()
        self.store.finish_run(run, "blocked", 0, "HTTP 403")
        html = self.search("איראן").get_data(as_text=True)
        self.assertIn("לא הצלחנו להתחבר לאתר כאן חדשות בסבב העדכון האחרון", html)
        self.assertIn("זה הסיכום", html)

    def test_ai_failure_message_still_shows_articles(self):
        FakeSummarizer.error = SummaryError("שירות ה-AI לא הצליח ליצור סיכום.")
        html = self.search("איראן").get_data(as_text=True)
        self.assertIn("שירות ה-AI לא הצליח", html)
        self.assertIn("משחק הכדורגל נדחה", html)

    def test_empty_topic_is_rejected(self):
        self.assertEqual(self.search(topic="   ").status_code, 400)

    def test_topic_is_escaped_in_page(self):
        html = self.search(topic="<script>alert(1)</script>").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)


if __name__ == "__main__":
    unittest.main()
