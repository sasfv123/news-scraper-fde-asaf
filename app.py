"""The web application: pages for register / login / logout and the topic search.

Flow of a search:
  (in the background, collector.py keeps data/news.db filled with the last 7 days of Kan articles)
  user types a question -> free-text search in the local archive -> Gemini summarizes the best articles
  -> page shows the summary, key points and the articles with their Kan category and links.

Run:  .venv\\Scripts\\python.exe app.py   then open http://127.0.0.1:5000
"""
import logging
import secrets
from datetime import datetime
from functools import wraps
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

import collector
import config
import db
from news_store import ARCHIVE_DAYS, NewsStore
from scrapers.kan import Article, KanScraper
from summarizer import Summarizer, SummaryError

log = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 8
MAX_TOPIC_LENGTH = 200
ISRAEL = ZoneInfo("Asia/Jerusalem")


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        DATABASE_PATH=config.DATABASE_PATH,
        NEWS_DATABASE_PATH=config.NEWS_DATABASE_PATH,
        MAX_ARTICLES=config.MAX_ARTICLES,
        COLLECTOR_ENABLED=config.COLLECTOR_ENABLED,
        SESSION_COOKIE_HTTPONLY=True,   # page scripts cannot read the login cookie
        SESSION_COOKIE_SAMESITE="Lax",  # other sites cannot send forms with it
        # Factories make it easy to swap in fake versions in tests.
        SCRAPER_FACTORY=lambda: KanScraper(delay=config.SCRAPE_DELAY_SECONDS),
        SUMMARIZER_FACTORY=lambda: Summarizer(config.GEMINI_API_KEY, config.GEMINI_MODEL),
    )
    if overrides:
        app.config.update(overrides)
    if not app.config["SECRET_KEY"]:
        # Still works, but everyone is logged out whenever the app restarts.
        log.warning("SECRET_KEY is missing in .env; using a temporary one.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)

    db.init_db(app.config["DATABASE_PATH"])
    app.config["NEWS_STORE"] = NewsStore(app.config["NEWS_DATABASE_PATH"])
    if app.config["COLLECTOR_ENABLED"] and not app.config.get("TESTING"):
        collector.start_background(app.config["NEWS_STORE"], app.config["SCRAPER_FACTORY"])
    register_routes(app)
    return app


# ---------- helpers ----------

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
    if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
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


def run_search(app, topic):
    """Search the local archive and summarize. Returns (articles, summary, error_message)."""
    store = app.config["NEWS_STORE"]
    status = store.status()
    if status["article_count"] == 0:
        if status["last_status"] == "blocked":
            return [], None, ("לא הצלחנו להתחבר לאתר החדשות (כאן חדשות), ומאגר הכתבות עדיין ריק. "
                              "האפליקציה תנסה שוב אוטומטית בעוד זמן מה.")
        return [], None, "מאגר הכתבות עדיין נבנה: האפליקציה אוספת כתבות ברקע. נסו שוב בעוד כמה דקות."

    rows = store.search(topic, limit=app.config["MAX_ARTICLES"])
    if not rows:
        return [], None, (f"לא נמצאו כתבות על \"{topic}\" ב-{ARCHIVE_DAYS} הימים האחרונים. "
                          "נסו לנסח אחרת או להשתמש במילים כלליות יותר.")

    articles = [Article(url=r["url"], title=r["title"], published=r["published_local"] or r["published_at"],
                        text=r["text"], subtitle=r["subtitle"], category=r["category"],
                        category_name=r["category_name"], author=r["author"], image_url=r["image_url"])
                for r in rows]
    try:
        summary = app.config["SUMMARIZER_FACTORY"]().summarize(topic, articles)
    except SummaryError as exc:
        log.warning("Summary failed: %s", exc.__cause__ or exc)
        # Still show the articles, so the search is not wasted.
        return articles, None, f"{exc} בינתיים, אלה הכתבות שנמצאו:"
    return articles, summary, None


# ---------- pages ----------

def register_routes(app):
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.filters["israel_time"] = israel_time

    @app.context_processor
    def archive_status():
        if "user_id" not in session:
            return {}
        return {"archive": app.config["NEWS_STORE"].status(), "archive_days": ARCHIVE_DAYS}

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
            user_id = db.check_login(app.config["DATABASE_PATH"], username, request.form.get("password", ""))
            if user_id is None:
                # Same message for unknown user and wrong password, so attackers can't guess usernames.
                flash("שם משתמש או סיסמה שגויים.", "error")
                return render_template("login.html", username=username), 401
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
        articles, summary, error = run_search(app, topic)
        return render_template("search.html", topic=topic, articles=articles, summary=summary, error=error)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    create_app().run(debug=False)
