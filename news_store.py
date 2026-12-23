"""The article archive: a SQLite database of news articles (Kan, plus ynet to fill gaps) from the last
7 days, with full-text search.

How search works (no AI needed for this part):
- Every article's title, subtitle and full text go into an FTS5 search index ("full-text search").
- The index uses "trigrams" (every 3 letters in a row), so a search for "איראן" also finds
  "לאיראן" and "באיראן": Hebrew glues small words like ל/ב/ה/ו to the front of words.
- A free-form question is broken into meaningful words: little words like "מה", "של", "בין" are dropped.
- A free question finds only articles that contain ALL its keywords; headline matches and newer come first.
- A query that is just a topic name ("ביטחון", "ספורט") is a category: see detect_category().
"""
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARCHIVE_DAYS = 7

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    url            TEXT NOT NULL UNIQUE,
    title          TEXT NOT NULL,
    subtitle       TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT '',   -- Kan section in the URL, e.g. "politic"
    category_name  TEXT NOT NULL DEFAULT '',   -- the section's Hebrew name, e.g. "פוליטי"
    author         TEXT NOT NULL DEFAULT '',
    image_url      TEXT NOT NULL DEFAULT '',
    published_at   TEXT NOT NULL,              -- UTC, for sorting and the 7-day window
    published_local TEXT NOT NULL DEFAULT '',  -- as written on the site (Israel time), for display
    text           TEXT NOT NULL,
    scraped_at     TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT 'kan'  -- which site: "kan" or "ynet"
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at);

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title, subtitle, text,
    content='articles', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, title, subtitle, text) VALUES (new.id, new.title, new.subtitle, new.text);
END;
CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, subtitle, text)
    VALUES ('delete', old.id, old.title, old.subtitle, old.text);
END;

-- Links checked but not kept (too old, no text, missing), so they are not downloaded again.
CREATE TABLE IF NOT EXISTS skipped_urls (
    url        TEXT PRIMARY KEY,
    reason     TEXT NOT NULL,
    skipped_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collector_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL DEFAULT 'running',  -- running / ok / blocked / error
    new_articles INTEGER NOT NULL DEFAULT 0,
    message      TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT 'kan'       -- each site has its own rounds and pauses
);
"""

# Small Hebrew words that carry no topic: dropped from free-form questions.
STOPWORDS = set("""
מה מי איך למה מדוע מתי איפה האם של על עם את זה זו זאת הוא היא הם הן אני אנחנו אתה את
יש אין כל גם או אם כי לא כן בין אל עד רק עוד אבל אך כמו לגבי בנושא נושא אודות
קורה קרה קורים יקרה היום אתמול השבוע עכשיו חדשות חדש חדשה כתבות כתבה ידיעות מידע
שלו שלה שלהם הזה הזאת האלה אלה אלו מאוד יותר פחות הרבה קצת כמה לי לך לו לה להם
תן תני תראה ספר ספרי רוצה רוצים מעניין אחרי לפני דרך בגלל כדי שם פה כאן
""".split())

HEBREW_PREFIXES = "והבלמשכ"

# Searching for just a topic name opens "category mode": the newest articles of that Kan section.
# Kan section (in the URL) -> words a user may type for it, and a Hebrew label.
CATEGORIES = {
    "politic":   ("פוליטי מדיני", ["פוליטיקה", "פוליטי", "מדיני", "פוליטי מדיני", "מדיניות"]),
    "defense":   ("צבא וביטחון", ["ביטחון", "בטחון", "ביטחוני", "בטחוני", "צבא", "צבא וביטחון", "צבא ובטחון"]),
    "sport":     ("ספורט", ["ספורט"]),
    "economic":  ("כלכלה", ["כלכלה", "כלכלי", "כסף"]),
    "global":    ("עולם", ["עולם", "בעולם", "חדשות העולם", "חו\"ל", "חו״ל"]),
    "arabworld": ("העולם הערבי", ["העולם הערבי", "עולם ערבי", "ערבי", "ערבים"]),
    "local":     ("בארץ", ["בארץ", "הארץ", "חדשות הארץ"]),
    "law":       ("משפט", ["משפט", "משפטים", "חוק"]),
    "culture":   ("תרבות", ["תרבות"]),
    "opinions":  ("דעות ופרשנויות", ["דעות", "פרשנות", "פרשנויות", "דעות ופרשנויות"]),
}


def utc_now():
    return datetime.now(timezone.utc)


def to_utc_iso(value):
    """'2026-12-21T19:30:00+02:00' -> '2026-12-21T17:30:00+00:00'. Returns '' if it can't be read."""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone(timedelta(hours=2)))  # Kan is Israel time
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def query_terms(query):
    """Turn a free-form question into search terms. Each term is a small group of spellings.

    'מה קורה ביחסים בין ישראל לאיראן?' ->
        [["ביחסים", "יחסים"], ["ישראל"], ["לאיראן", "איראן"]]
    An article "matches" a term if it contains any of its spellings.
    """
    groups = []
    for word in re.findall(r"[\w\"'״׳]+", query):
        word = word.strip("\"'״׳")
        if not word or word in STOPWORDS:
            continue
        variants = [word]
        stem = word
        # Glued prefixes (לאיראן -> איראן). A second prefix only for long words (ולאיראן -> איראן),
        # so that a word like "מלחמה" is not cut down to "חמה".
        if len(stem) >= 4 and stem[0] in HEBREW_PREFIXES:
            stem = stem[1:]
            variants.append(stem)
            if len(stem) >= 5 and stem[0] in HEBREW_PREFIXES:
                stem = stem[1:]
                variants.append(stem)
        # Plural endings on longer words (מפגינים -> מפגינ) so singular and plural both match.
        # Not on short words: "יחסים" -> "יחס" would also match "התייחס".
        if len(stem) >= 6 and stem.endswith(("ים", "ות")):
            variants.append(stem[:-2])
        # Trigram search needs at least 3 characters; drop stop words that appear after a prefix.
        variants = [v for v in dict.fromkeys(variants) if len(v) >= 3 and v not in STOPWORDS]
        if variants and variants not in groups:
            groups.append(variants)
    return groups[:8]


def detect_category(query):
    """'ביטחון' -> 'defense'. Returns None when the query is not just a topic name (a free question)."""
    words = [w.strip("\"'״׳") for w in re.findall(r"[\w\"'״׳]+", query)]
    words = [w for w in words if w and w not in STOPWORDS]
    if not words:
        return None
    text = " ".join(words)
    candidates = {text, text[1:] if text.startswith("ה") and len(text) > 3 else text}  # "הביטחון"
    for slug, (_, names) in CATEGORIES.items():
        if candidates & set(names):
            return slug
    return None


def category_label(slug):
    return CATEGORIES.get(slug, (slug, []))[0]


class NewsStore:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")  # lets the collector write while users search
            conn.executescript(SCHEMA)
            # Archives made before ynet was added have no "source" column: add it (old rows are Kan).
            for table in ("articles", "collector_runs"):
                columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                if "source" not in columns:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN source TEXT NOT NULL DEFAULT 'kan'")
            # A round that was still running when the app stopped will never finish: mark it.
            conn.execute("UPDATE collector_runs SET status='error', message='interrupted (app stopped)' "
                         "WHERE status='running'")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ---------- writing (used by the collector) ----------

    def has_url(self, url):
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM articles WHERE url = ?", (url,)).fetchone() is not None

    def is_known(self, url):
        """True if the article is saved, or was already checked and skipped."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT 1 FROM articles WHERE url = ? UNION SELECT 1 FROM skipped_urls WHERE url = ?", (url, url)
            ).fetchone() is not None

    def mark_skipped(self, url, reason):
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO skipped_urls (url, reason, skipped_at) VALUES (?, ?, ?)",
                         (url, reason, utc_now().isoformat(timespec="seconds")))

    def save_article(self, article):
        """Insert one article (an object with the fields below). Returns False if it was already saved."""
        published = to_utc_iso(article.published) or utc_now().isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO articles
                   (url, title, subtitle, category, category_name, author, image_url,
                    published_at, published_local, text, scraped_at, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (article.url, article.title, article.subtitle, article.category, article.category_name,
                 article.author, article.image_url, published, article.published, article.text,
                 utc_now().isoformat(timespec="seconds"), getattr(article, "source", "") or "kan"),
            )
            return cur.rowcount == 1

    def prune(self, days=ARCHIVE_DAYS + 1):
        """Delete articles older than the archive window (plus one spare day)."""
        cutoff = (utc_now() - timedelta(days=days)).isoformat(timespec="seconds")
        with self._connect() as conn:
            # Forget skipped links after a while too (an article without text may get it later).
            conn.execute("DELETE FROM skipped_urls WHERE skipped_at < ?", (cutoff,))
            return conn.execute("DELETE FROM articles WHERE published_at < ?", (cutoff,)).rowcount

    def start_run(self, source="kan"):
        with self._connect() as conn:
            return conn.execute(
                "INSERT INTO collector_runs (started_at, source) VALUES (?, ?)",
                (utc_now().isoformat(timespec="seconds"), source),
            ).lastrowid

    def finish_run(self, run_id, status, new_articles, message=""):
        with self._connect() as conn:
            conn.execute(
                "UPDATE collector_runs SET finished_at=?, status=?, new_articles=?, message=? WHERE id=?",
                (utc_now().isoformat(timespec="seconds"), status, new_articles, message[:500], run_id),
            )

    def last_round(self, source="kan"):
        """(status, finished time) of one site's last finished round that reached the site ('ok' or
        'blocked'), or None. The collector uses it after a restart, so it does not knock on a site's
        door again right after being blocked."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status, finished_at FROM collector_runs WHERE status IN ('ok', 'blocked') "
                "AND finished_at IS NOT NULL AND source = ? ORDER BY id DESC LIMIT 1", (source,)
            ).fetchone()
        if not row:
            return None
        return row["status"], datetime.fromisoformat(row["finished_at"])

    # ---------- reading (used by the web app) ----------

    def status(self):
        """Facts for the status line on the search page."""
        cutoff = (utc_now() - timedelta(days=ARCHIVE_DAYS)).isoformat(timespec="seconds")
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM articles WHERE published_at >= ?", (cutoff,)).fetchone()[0]
            categories = conn.execute(
                "SELECT COUNT(DISTINCT category) FROM articles WHERE published_at >= ?", (cutoff,)
            ).fetchone()[0]
            last_ok = conn.execute(
                "SELECT finished_at FROM collector_runs WHERE status='ok' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            last = conn.execute(
                "SELECT status, finished_at, message FROM collector_runs "
                "WHERE status != 'running' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            sources = [row[0] for row in conn.execute(
                "SELECT source, COUNT(*) FROM articles WHERE published_at >= ? GROUP BY source "
                "ORDER BY source != 'kan', source", (cutoff,))]
            # Sites whose latest round (that reached the site) was blocked.
            blocked = [row[0] for row in conn.execute(
                "SELECT source, status FROM collector_runs WHERE id IN ("
                "  SELECT MAX(id) FROM collector_runs WHERE status IN ('ok', 'blocked') GROUP BY source) "
                "ORDER BY source != 'kan', source") if row[1] == "blocked"]
        return {
            "sources": sources,
            "blocked_sources": blocked,
            "article_count": count,
            "category_count": categories,
            "last_success": last_ok["finished_at"] if last_ok else None,
            "last_status": last["status"] if last else None,
            "last_message": last["message"] if last else "",
        }

    def latest_in_category(self, category, limit=12, days=ARCHIVE_DAYS):
        """The newest articles of one section (all sites), newest first."""
        cutoff = (utc_now() - timedelta(days=days)).isoformat(timespec="seconds")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM articles WHERE category = ? AND published_at >= ? "
                "ORDER BY published_at DESC LIMIT ?", (category, cutoff, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def search(self, query, limit=10, days=ARCHIVE_DAYS):
        """Free-question search over the last `days` days.

        Only articles that contain ALL the question's keywords (in any of their spellings) are kept.
        Order: more keywords in the headline first, then newer first.
        """
        groups = query_terms(query)
        if not groups:
            return []
        # The index finds articles with each keyword; AND keeps only articles that have all of them.
        fts_query = " AND ".join(
            "(" + " OR ".join('"' + v.replace('"', '""') + '"' for v in group) + ")" for group in groups
        )
        cutoff = (utc_now() - timedelta(days=days)).isoformat(timespec="seconds")
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT a.* FROM articles_fts JOIN articles a ON a.id = articles_fts.rowid
                   WHERE articles_fts MATCH ? AND a.published_at >= ?""",
                (fts_query, cutoff),
            ).fetchall()

        results = []
        for row in rows:
            item = dict(row)
            title_part = f"{item['title']} {item['subtitle']}"
            item["title_matches"] = sum(1 for g in groups if any(v in title_part for v in g))
            results.append(item)
        results.sort(key=lambda r: (-r["title_matches"], _reverse(r["published_at"])))
        return results[:limit]


def _reverse(iso_text):
    """Sort key that puts newer dates first when sorting ascending."""
    return tuple(-ord(ch) for ch in iso_text)
