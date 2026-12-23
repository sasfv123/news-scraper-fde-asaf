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

def recent_article():
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")
    return Article(url="https://www.kan.org.il/content/kan-news/sport/1/", title="משחק הכדורגל נדחה",
                   text="המשחק נדחה בגלל המתיחות בין ישראל לאיראן", subtitle="תקציר הכתבה",
                   category="sport", category_name="ספורט", published=published)


class FakeSummarizer:
    error = None
    calls = []
    verified = None
    chosen = [2, 4, 6, 8, 10]

    def choose(self, articles, pick, category_name, focus=""):
        FakeSummarizer.calls.append({"step": "choose", "articles": articles, "category_name": category_name,
                                     "focus": focus})
        if self.error:
            raise self.error
        return [n for n in self.chosen if n <= len(articles)][:pick] or [1]

    def summarize(self, topic, articles, category_name=None, focus=""):
        FakeSummarizer.calls.append({"step": "summarize", "topic": topic, "articles": articles,
                                     "category_name": category_name, "focus": focus})
        if self.error:
            raise self.error
        return {"summary": "זה הסיכום", "paragraphs": ["זה הסיכום"], "analysis": "ייתכן שהמתיחות תימשך.",
                "used_articles": list(range(1, len(articles) + 1)), "verified": self.verified}


class AppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        FakeSummarizer.error = None
        FakeSummarizer.calls = []
        FakeSummarizer.verified = None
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

    def test_too_many_wrong_logins_lock_the_username_for_a_while(self):
        self.register()
        for _ in range(5):
            self.assertEqual(self.login(password="wrong-password").status_code, 401)
        response = self.login()  # even the right password is refused now
        self.assertEqual(response.status_code, 429)
        self.assertIn("יותר מדי ניסיונות כניסה שגויים", response.get_data(as_text=True))

    def test_a_good_login_clears_earlier_mistakes(self):
        self.register()
        for _ in range(4):
            self.login(password="wrong-password")
        self.assertEqual(self.login().status_code, 302)
        self.client.post("/logout", data={"csrf": self.csrf("/search")})
        for _ in range(4):
            self.login(password="wrong-password")
        self.assertEqual(self.login().status_code, 302)  # the count started again

    def test_form_code_with_hebrew_letters_is_refused_not_a_crash(self):
        self.csrf("/register")  # the session gets a real code
        response = self.client.post("/register", data={"csrf": "קוד", "username": "x", "password": "y"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("הטופס פג תוקף", response.get_data(as_text=True))

    def test_form_without_csrf_token_is_refused(self):
        response = self.client.post("/register", data={"username": "x", "password": "y"})
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn("הטופס פג תוקף", html)          # explained in Hebrew, not "Bad Request"
        self.assertIn('href="/register"', html)       # with a link back to the same form
        self.assertNotIn("Bad Request", html)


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
        html = self.search("מה קורה עם ישראל ואיראן?").get_data(as_text=True)
        self.assertIn("זה הסיכום", html)
        self.assertIn("הערכת מצב בלבד", html)
        self.assertIn("ייתכן שהמתיחות תימשך.", html)
        self.assertIn('<span class="badge">ספורט</span>', html)
        self.assertIn('href="https://www.kan.org.il/content/kan-news/sport/1/"', html)
        self.assertIn("תקציר הכתבה", html)

    def test_status_line_shows_archive_size(self):
        self.assertIn("במאגר 1 כתבות", self.client.get("/search").get_data(as_text=True))

    def test_nothing_found_message(self):
        self.assertIn("לא נמצאו כתבות שמכילות את כל מילות החיפוש",
                      self.search("איראן טניס").get_data(as_text=True))  # one word is missing

    def test_empty_archive_after_block_says_site_unreachable(self):
        self.store.prune(days=-1)  # empty the archive
        run = self.store.start_run()
        self.store.finish_run(run, "blocked", 0, "HTTP 403")
        self.assertIn("לא הצלחנו להתחבר לאתרי החדשות", self.search().get_data(as_text=True))

    def test_empty_archive_with_collector_off_says_so(self):
        self.store.prune(days=-1)
        self.app.config["COLLECTOR_ENABLED"] = False
        self.assertIn("האיסוף האוטומטי כבוי", self.search().get_data(as_text=True))

    def test_empty_archive_block_counts_even_if_another_site_failed_later(self):
        self.store.prune(days=-1)
        self.store.finish_run(self.store.start_run("kan"), "blocked", 0, "HTTP 403")
        self.store.finish_run(self.store.start_run("ynet"), "error", 0, "bug")
        self.assertIn("לא הצלחנו להתחבר לאתרי החדשות", self.search().get_data(as_text=True))

    def test_unexpected_error_shows_a_hebrew_page(self):
        self.app.config["SUMMARIZER_FACTORY"] = lambda: 1 / 0  # a bug that nobody expected
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        response = self.search("ספורט")
        self.assertEqual(response.status_code, 500)
        html = response.get_data(as_text=True)
        self.assertIn("משהו השתבש", html)
        self.assertNotIn("Internal Server Error", html)

    def test_block_with_saved_articles_shows_warning_but_still_works(self):
        run = self.store.start_run()
        self.store.finish_run(run, "blocked", 0, "HTTP 403")
        html = self.search("איראן").get_data(as_text=True)
        self.assertIn("לא הצלחנו להתחבר לכאן חדשות בסבב העדכון האחרון", html)
        self.assertIn("זה הסיכום", html)

    def test_ai_failure_message_still_shows_articles(self):
        FakeSummarizer.error = SummaryError("שירות ה-AI לא הצליח ליצור סיכום.")
        html = self.search("איראן").get_data(as_text=True)
        self.assertIn("שירות ה-AI לא הצליח", html)
        self.assertIn("משחק הכדורגל נדחה", html)

    def test_free_question_sends_at_most_4_articles(self):
        for n in range(2, 8):
            self.store.save_article(Article(url=f"https://www.kan.org.il/content/kan-news/politic/{n}/",
                                            title=f"איראן {n}", text="ידיעה על איראן", category="politic",
                                            published=recent_article().published))
        self.search("איראן")
        self.assertEqual(len(FakeSummarizer.calls[0]["articles"]), 4)
        self.assertEqual([c["step"] for c in FakeSummarizer.calls], ["summarize"])  # no choosing step

    def test_category_search_uses_newest_of_section_and_shows_5_chosen(self):
        for n in range(2, 32):
            published = (datetime.now(timezone.utc) - timedelta(hours=n)).isoformat(timespec="seconds")
            self.store.save_article(Article(url=f"https://www.kan.org.il/content/kan-news/defense/{n}/",
                                            title=f"ידיעה ביטחונית {n}", text="טקסט", category="defense",
                                            category_name="צבא וביטחון", published=published))
        html = self.search("ביטחון").get_data(as_text=True)
        choose, summarize = FakeSummarizer.calls
        self.assertEqual(choose["category_name"], "צבא וביטחון")
        self.assertEqual(len(choose["articles"]), 20)              # step 1 sees the section's 20 newest...
        self.assertIn("enemies", choose["focus"])                  # with the security focus...
        self.assertEqual(choose["focus"], summarize["focus"])
        self.assertEqual(choose["articles"][0].title, "ידיעה ביטחונית 2")
        chosen_titles = [choose["articles"][n - 1].title for n in FakeSummarizer.chosen]
        self.assertEqual([a.title for a in summarize["articles"]], chosen_titles)  # ...step 2 only the 5 chosen
        self.assertIn("תקציר המדור: צבא וביטחון", html)
        self.assertEqual(html.count('class="article-title"'), 5)    # and only those 5 are shown

    def test_other_sections_have_no_special_focus(self):
        self.store.save_article(Article(url="https://www.kan.org.il/content/kan-news/culture/9/", title="הצגה",
                                        text="טקסט", category="culture", published=recent_article().published))
        self.search("תרבות")
        self.assertEqual(FakeSummarizer.calls[0]["focus"], "")

    def test_category_without_articles_says_so(self):
        html = self.search("משפט").get_data(as_text=True)
        self.assertIn("אין כרגע במאגר כתבות מהמדור", html)

    def test_failed_second_check_is_shown_to_the_reader(self):
        FakeSummarizer.verified = False
        self.assertIn("לא עבר בדיקה שנייה מול הכתבות", self.search("איראן").get_data(as_text=True))
        FakeSummarizer.verified = True
        self.assertNotIn("בדיקה שנייה", self.search("איראן").get_data(as_text=True))

    def test_empty_topic_is_rejected(self):
        self.assertEqual(self.search(topic="   ").status_code, 400)

    def test_topic_is_escaped_in_page(self):
        html = self.search(topic="<script>alert(1)</script>").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)



def other_site(n, title, category="defense", hours=1):
    published = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    return Article(url=f"https://www.ynet.co.il/news/article/y{n}", title=title, text="טקסט מ-ynet על איראן",
                   category=category, category_name="צבא וביטחון", published=published, source="ynet")


def kan_article(n, title, category="defense", hours=2):
    published = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    return Article(url=f"https://www.kan.org.il/content/kan-news/{category}/{n}/", title=title,
                   text="טקסט מכאן על איראן", category=category, category_name="צבא וביטחון", published=published)


class TestKanFirst(AppTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.login()

    def test_category_candidates_are_kan_first_and_same_event_from_ynet_is_dropped(self):
        # ynet's articles are newer, but Kan's come first; ynet's copy of Kan's event is dropped.
        self.store.save_article(kan_article(1, "צה\"ל תקף מטרות של חיזבאללה בדרום לבנון"))
        self.store.save_article(kan_article(2, "הרמטכ\"ל ביקר בבסיס חיל האוויר"))
        self.store.save_article(other_site(1, "צה\"ל תקף מטרות חיזבאללה בדרום לבנון הלילה"))
        self.store.save_article(other_site(2, "תרגיל גדול של פיקוד העורף בצפון"))
        self.search("ביטחון")
        titles = [a.title for a in FakeSummarizer.calls[0]["articles"]]
        self.assertEqual(titles, ["הרמטכ\"ל ביקר בבסיס חיל האוויר", "צה\"ל תקף מטרות של חיזבאללה בדרום לבנון",
                                  "תרגיל גדול של פיקוד העורף בצפון"])
        self.assertEqual([a.source for a in FakeSummarizer.calls[0]["articles"]], ["kan", "kan", "ynet"])

    def test_free_question_puts_kan_articles_first(self):
        for n, title in enumerate(["שיחות הגרעין עם איראן נתקעו", "סנקציות חדשות נגד טהרן",
                                   "מטוס נוסעים נחת בשלום"], start=1):
            self.store.save_article(other_site(n, title, hours=n))
        self.store.save_article(kan_article(9, "ידיעה מכאן על איראן", hours=30))
        self.search("איראן")
        articles = FakeSummarizer.calls[0]["articles"]
        self.assertEqual(len(articles), 4)
        self.assertEqual(articles[0].source, "kan")

    def test_site_name_is_shown_next_to_each_article(self):
        self.store.save_article(other_site(1, "ידיעה על איראן מ-ynet"))
        self.store.save_article(kan_article(2, "שיחות הגרעין נתקעו"))
        html = self.search("איראן").get_data(as_text=True)
        self.assertIn('<span class="badge badge-source">ynet</span>', html)
        self.assertIn('<span class="badge badge-source">כאן חדשות</span>', html)


    def test_other_sites_fill_up_to_5_each_without_repeating_an_event(self):
        self.store.save_article(kan_article(1, "צה\"ל תקף מטרות של חיזבאללה בדרום לבנון"))
        titles = ["תרגיל גדול של פיקוד העורף בצפון", "הרמטכ\"ל ביקר בבסיס חיל האוויר", "מסוק ימי חדש הגיע לנמל חיפה",
                  "קורס טיס חדש הסתיים בחצרים", "שב\"כ סיכל חוליה בשכם", "יירוט רחפן מעל אילת", "סיור לוחמים ברמת הגולן"]
        for n, title in enumerate(titles, start=1):
            self.store.save_article(other_site(n, title))
        maariv = other_site(20, "צה\"ל תקף מטרות חיזבאללה בדרום לבנון הלילה")
        maariv.url, maariv.source = "https://www.maariv.co.il/news/military/article-20", "maariv"
        self.store.save_article(maariv)
        self.search("ביטחון")
        sources = [a.source for a in FakeSummarizer.calls[0]["articles"]]
        self.assertEqual(sources.count("kan"), 1)
        self.assertEqual(sources.count("ynet"), 5)     # at most 5 from each other site
        self.assertNotIn("maariv", sources)           # same event as Kan's article: dropped

class TestSameEvent(unittest.TestCase):
    def test_similar_headlines_are_the_same_event(self):
        from app import same_event
        self.assertTrue(same_event("צה\"ל תקף מטרות של חיזבאללה בדרום לבנון",
                                   "צה\"ל תקף מטרות חיזבאללה בדרום לבנון הלילה"))
        self.assertFalse(same_event("צה\"ל תקף בדרום לבנון", "מכבי חיפה ניצחה בליגה"))

if __name__ == "__main__":
    unittest.main()
