"""The web application: pages for register / login / logout and the topic search.

Flow of a search:
  (in the background, collector.py keeps data/news.db filled with the last 7 days of news from
   Kan, the main source, and ynet, Israel Hayom and Maariv, which fill gaps)
  user types a topic name ("ביטחון") -> the section's newest articles, Kan first -> Gemini picks 5
      (Kan first; the other sites only to fill the places left, never two on the same event)
  user types a free question -> articles containing all its keywords, Kan first -> the best 4 are summarized
  In both modes an article about the same event as one already kept is dropped (Kan's is kept).
  -> page shows one continuous summary, a short "assessment only" analysis, and the summarized articles.

Run:  .venv\\Scripts\\python.exe app.py   then open http://127.0.0.1:5000
"""
import logging
import re
import secrets
import threading
import time
from datetime import datetime
from functools import wraps
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

import collector
import config
import db
from news_store import ARCHIVE_DAYS, HEBREW_PREFIXES, STOPWORDS, NewsStore, category_label, detect_category
from scrapers.common import PRIMARY_SOURCE, Article, source_name
from scrapers.sources import SCRAPERS
from summarizer import CATEGORY_FOCUS, Summarizer, SummaryError

log = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 8
# Against guessing passwords: after this many wrong logins for one username from one address,
# that username is locked for that address for a while.
MAX_FAILED_LOGINS = 5
LOGIN_LOCK_SECONDS = 15 * 60
MAX_TOPIC_LENGTH = 200
ISRAEL = ZoneInfo("Asia/Jerusalem")


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        DATABASE_PATH=config.DATABASE_PATH,
        NEWS_DATABASE_PATH=config.NEWS_DATABASE_PATH,
        COLLECTOR_ENABLED=config.COLLECTOR_ENABLED,
        SESSION_COOKIE_HTTPONLY=True,   # page scripts cannot read the login cookie
        SESSION_COOKIE_SAMESITE="Lax",  # other sites cannot send forms with it
        # Factories make it easy to swap in fake versions in tests.
        SCRAPER_FACTORIES={source: (lambda cls=SCRAPERS[source]: cls(delay=config.SCRAPE_DELAY_SECONDS))
                           for source in config.NEWS_SOURCES if source in SCRAPERS},
        SUMMARIZER_FACTORY=lambda: Summarizer(
            config.GEMINI_API_KEY, config.GEMINI_MODEL,
            fallback_model=config.GEMINI_FALLBACK_MODEL, timeout_seconds=config.AI_TIMEOUT_SECONDS,
            verify=config.AI_VERIFY),
    )
    if overrides:
        app.config.update(overrides)
    if not app.config["SECRET_KEY"]:
        # Still works, but everyone is logged out whenever the app restarts.
        log.warning("SECRET_KEY is missing in .env; using a temporary one.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)

    app.config["LOGIN_GUARD"] = LoginGuard()
    db.init_db(app.config["DATABASE_PATH"])
    app.config["NEWS_STORE"] = NewsStore(app.config["NEWS_DATABASE_PATH"])
    if app.config["COLLECTOR_ENABLED"] and not app.config.get("TESTING"):
        collector.start_background(app.config["NEWS_STORE"], app.config["SCRAPER_FACTORIES"])
    register_routes(app)
    return app


# ---------- helpers ----------


class LoginGuard:
    """Remembers recent wrong logins (in memory: a restart clears it, which is fine for this app)."""

    def __init__(self, limit=MAX_FAILED_LOGINS, window=LOGIN_LOCK_SECONDS):
        self.limit, self.window = limit, window
        self.failures = {}  # (address, username) -> times of recent wrong logins
        self.lock = threading.Lock()

    def _recent(self, key, now):
        times = [t for t in self.failures.get(key, []) if now - t < self.window]
        self.failures[key] = times
        return times

    def is_locked(self, key):
        with self.lock:
            return len(self._recent(key, time.monotonic())) >= self.limit

    def failed(self, key):
        with self.lock:
            self._recent(key, time.monotonic()).append(time.monotonic())

    def succeeded(self, key):
        with self.lock:
            self.failures.pop(key, None)

def login_required(view):
    """Send visitors who are not logged in to the login page."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("יש להתחבר כדי לחפש.", "info")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def csrf_token():
    """A secret per-session value placed in every form, so other websites cannot submit our forms."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    sent = request.form.get("csrf", "")
    # Compared as bytes: a code with non-English letters must be refused, not crash the page.
    if not sent or not secrets.compare_digest(sent.encode(), session.get("csrf", "").encode()):
        abort(400)


def israel_time(value):
    """'2026-12-21T17:30:00+00:00' -> '21.12 19:30' (Israel time)."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo:
        moment = moment.astimezone(ISRAEL)
    return moment.strftime("%d.%m %H:%M")


QUESTION_ARTICLES = 4     # free question: summarize the 4 best articles with all the keywords
QUESTION_CANDIDATES = 20  # ...looked for among this many matches (Kan first)
CATEGORY_ARTICLES = 5     # category: the AI picks 5 articles (from their titles)...
PRIMARY_CANDIDATES = 20   # ...out of the section's 20 newest Kan articles
OTHER_PER_SITE = 5        # ...and the 5 newest of each other site (used only to fill gaps)


def to_article(row):
    return Article(url=row["url"], title=row["title"], published=row["published_local"] or row["published_at"],
                   text=row["text"], subtitle=row["subtitle"], category=row["category"],
                   category_name=row["category_name"], author=row["author"], image_url=row["image_url"],
                   source=row.get("source") or PRIMARY_SOURCE)


def primary_first(rows):
    """Kan articles first (keeping their order), then the other sites'."""
    return sorted(rows, key=lambda row: (row.get("source") or PRIMARY_SOURCE) != PRIMARY_SOURCE)


def title_words(title):
    """Meaningful words of a headline, also without a glued prefix letter (לאיראן -> איראן)."""
    words = set()
    for word in re.findall(r"[\w\"'״׳]+", title or ""):
        word = word.strip("\"'״׳")
        if len(word) < 3 or word in STOPWORDS:
            continue
        words.add(word)
        if len(word) >= 4 and word[0] in HEBREW_PREFIXES:
            words.add(word[1:])
    return words


def same_event(title_a, title_b):
    """A rough check that two headlines report the same event: they share at least 3 meaningful
    words, and at least half of the shorter headline's words."""
    a, b = title_words(title_a), title_words(title_b)
    shared = len(a & b)
    return shared >= 3 and shared >= 0.5 * min(len(a), len(b))


def drop_same_event(rows):
    """Drop another site's article when an article already kept reports the same event.
    Rows must be Kan first, so Kan's article is the one that stays."""
    kept = []
    for row in rows:
        is_primary = (row.get("source") or PRIMARY_SOURCE) == PRIMARY_SOURCE
        if not is_primary and any(same_event(row["title"], other["title"]) for other in kept):
            continue
        kept.append(row)
    return kept


def run_search(app, topic):
    """Search the local archive and summarize.

    Returns a dict: articles (only the ones summarized), summary, error, mode, category_name.
    """
    store = app.config["NEWS_STORE"]
    result = {"articles": [], "summary": None, "error": None, "mode": "question", "category_name": None}
    status = store.status()
    if status["article_count"] == 0:
        blocked = [s for s in status["blocked_sources"] if s in app.config["SCRAPER_FACTORIES"]]
        if not app.config["COLLECTOR_ENABLED"]:
            result["error"] = ("מאגר הכתבות ריק, והאיסוף האוטומטי כבוי. "
                               "כדי להפעיל אותו, יש לשנות את COLLECTOR_ENABLED ל-true בקובץ .env.")
        elif blocked:
            result["error"] = ("לא הצלחנו להתחבר לאתרי החדשות, ומאגר הכתבות עדיין ריק. "
                               "האפליקציה תנסה שוב אוטומטית בעוד זמן מה.")
        else:
            result["error"] = "מאגר הכתבות עדיין נבנה: האפליקציה אוספת כתבות ברקע. נסו שוב בעוד כמה דקות."
        return result

    category = detect_category(topic)
    if category:
        # Category mode: the section's newest articles (Kan first, other sites to fill gaps);
        # the AI chooses the most interesting ones.
        newest = store.latest_in_category(category, limit=200)
        primary = [r for r in newest if (r.get("source") or PRIMARY_SOURCE) == PRIMARY_SOURCE]
        others, per_site = [], {}
        for r in newest:  # newest first, at most OTHER_PER_SITE from each other site
            source = r.get("source") or PRIMARY_SOURCE
            if source != PRIMARY_SOURCE and per_site.get(source, 0) < OTHER_PER_SITE:
                per_site[source] = per_site.get(source, 0) + 1
                others.append(r)
        rows = drop_same_event(primary[:PRIMARY_CANDIDATES] + others)
        name = (rows[0]["category_name"] if rows else "") or category_label(category)
        result.update(mode="category", category_name=name)
        if not rows:
            result["error"] = (f"אין כרגע במאגר כתבות מהמדור \"{name}\" מ-{ARCHIVE_DAYS} הימים האחרונים. "
                               "ייתכן שהמדור עדיין לא נאסף. נסו שוב מאוחר יותר.")
            return result
        candidates = [to_article(r) for r in rows]

        def summarize(summarizer):
            # Step 1: choose 5 from the titles. Step 2: summarize only those 5 (full text).
            focus = CATEGORY_FOCUS.get(category, "")
            chosen = [candidates[n - 1] for n in summarizer.choose(candidates, CATEGORY_ARTICLES, name, focus)]
            return chosen, summarizer.summarize(topic, chosen, category_name=name, focus=focus)
        fallback_articles = candidates[:CATEGORY_ARTICLES]
    else:
        # Free question: only articles that contain all the keywords; the 4 best are summarized,
        # Kan's first, and another site's article about the same event as a Kan article is dropped.
        rows = drop_same_event(primary_first(store.search(topic, limit=QUESTION_CANDIDATES)))[:QUESTION_ARTICLES]
        if not rows:
            result["error"] = (f"לא נמצאו כתבות שמכילות את כל מילות החיפוש ב-{ARCHIVE_DAYS} הימים האחרונים. "
                               "נסו לנסח אחרת, למשל עם פחות מילים או מילים כלליות יותר.")
            return result
        candidates = [to_article(r) for r in rows]

        def summarize(summarizer):
            return candidates, summarizer.summarize(topic, candidates)
        fallback_articles = candidates

    try:
        candidates, summary = summarize(app.config["SUMMARIZER_FACTORY"]())
    except SummaryError as exc:
        log.warning("Summary failed: %s", exc.__cause__ or exc)
        # Still show the articles, so the search is not wasted.
        result.update(articles=fallback_articles, error=f"{exc} בינתיים, אלה הכתבות שנמצאו:")
        return result
    # Show only the articles the summary is based on, in the summary's order.
    result.update(summary=summary, articles=[candidates[n - 1] for n in summary["used_articles"]])
    return result


# ---------- pages ----------

def register_routes(app):
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.filters["israel_time"] = israel_time
    app.jinja_env.globals["source_name"] = source_name

    @app.context_processor
    def archive_status():
        if "user_id" not in session:
            return {}
        status = app.config["NEWS_STORE"].status()
        # Warn only about sites that are still collected (a site that was turned off may have an old block).
        status["blocked_sources"] = [s for s in status["blocked_sources"] if s in app.config["SCRAPER_FACTORIES"]]
        return {"archive": status, "archive_days": ARCHIVE_DAYS}

    @app.errorhandler(400)
    def bad_request(error):
        # Mostly a form whose hidden CSRF code no longer matches (the page was open a long time, or the
        # app restarted). Explain in Hebrew instead of Flask's English "Bad Request" page.
        pages = {"/login": "login", "/register": "register", "/search": "search"}
        back_url = url_for(pages.get(request.path, "index"))
        return render_template("bad_request.html", back_url=back_url), 400

    @app.errorhandler(500)
    def server_error(error):
        # Any unexpected failure: a clear Hebrew page instead of "Internal Server Error".
        # The technical details go to the server log only.
        log.error("Unexpected error on %s: %r", request.path, getattr(error, "original_exception", error))
        return render_template("server_error.html"), 500

    @app.route("/")
    def index():
        return redirect(url_for("search" if "user_id" in session else "login"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            check_csrf()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")
            if not (3 <= len(username) <= 30):
                flash("שם המשתמש צריך להיות באורך 3 עד 30 תווים.", "error")
            elif len(password) < MIN_PASSWORD_LENGTH:
                flash(f"הסיסמה צריכה להיות באורך {MIN_PASSWORD_LENGTH} תווים לפחות.", "error")
            elif password != confirm:
                flash("הסיסמאות אינן תואמות.", "error")
            else:
                try:
                    db.create_user(app.config["DATABASE_PATH"], username, password)
                except db.UsernameTakenError:
                    flash("שם המשתמש הזה כבר תפוס.", "error")
                else:
                    flash("נרשמת בהצלחה. אפשר להתחבר.", "success")
                    return redirect(url_for("login"))
            return render_template("register.html", username=username), 400
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            check_csrf()
            username = request.form.get("username", "").strip()
            guard = app.config["LOGIN_GUARD"]
            key = (request.remote_addr, username.lower())
            if guard.is_locked(key):
                flash(f"יותר מדי ניסיונות כניסה שגויים. נסו שוב בעוד {LOGIN_LOCK_SECONDS // 60} דקות.", "error")
                return render_template("login.html", username=username), 429
            user_id = db.check_login(app.config["DATABASE_PATH"], username, request.form.get("password", ""))
            if user_id is None:
                guard.failed(key)
                # Same message for unknown user and wrong password, so attackers can't guess usernames.
                flash("שם משתמש או סיסמה שגויים.", "error")
                return render_template("login.html", username=username), 401
            guard.succeeded(key)
            session.clear()  # start a fresh session after login
            session["user_id"] = user_id
            session["username"] = db.get_username(app.config["DATABASE_PATH"], user_id)
            return redirect(url_for("search"))
        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        check_csrf()
        session.clear()
        flash("התנתקת בהצלחה.", "success")
        return redirect(url_for("login"))

    @app.route("/search", methods=["GET", "POST"])
    @login_required
    def search():
        if request.method == "GET":
            return render_template("search.html")
        check_csrf()
        topic = " ".join(request.form.get("topic", "").split())
        if not topic:
            flash("נא להקליד נושא לחיפוש.", "error")
            return render_template("search.html"), 400
        if len(topic) > MAX_TOPIC_LENGTH:
            flash(f"הנושא ארוך מדי (עד {MAX_TOPIC_LENGTH} תווים).", "error")
            return render_template("search.html", topic=topic[:MAX_TOPIC_LENGTH]), 400
        return render_template("search.html", topic=topic, **run_search(app, topic))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    create_app().run(debug=False)
