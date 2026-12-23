"""Background collector: keeps the article archive (news_store.py) filled with the last 7 days of news.

Each site (Kan, ynet) has its own collector thread, with its own rounds and pauses, so a block on one
site does not stop the other. Every round it:
  1. finds the site's sections,
  2. reads each section page to find article links,
  3. downloads only articles it does not have yet (one request every few seconds), taking turns
     between sections: the newest article of each section, then the second of each, and so on.
     So a fresh install has recent news from every section after a few minutes,
     and later rounds fill in the rest of the week,
  4. deletes articles older than the archive window.
If a site blocks us (HTTP 403 etc.), its round stops at once and its next round waits longer.
Searches never wait for this: they only read the local database.

Run one round by hand:  .venv\\Scripts\\python.exe collector.py [kan|ynet]
"""
import logging
import threading
from datetime import datetime, timedelta, timezone

from news_store import ARCHIVE_DAYS, to_utc_iso
from scrapers.kan import PageNotFoundError, SiteUnavailableError

log = logging.getLogger(__name__)

ROUND_INTERVAL_SECONDS = 30 * 60   # normal pause between rounds (gentle: look like a reader, not a crawler)
BLOCKED_PAUSE_SECONDS = 45 * 60    # longer pause after the site blocked us
MAX_NEW_PER_ROUND = 10             # few articles per round: Kan blocked us after rounds of 50


class Collector:
    def __init__(self, store, scraper, max_new=MAX_NEW_PER_ROUND, archive_days=ARCHIVE_DAYS):
        self.store = store
        self.scraper = scraper
        self.max_new = max_new
        self.archive_days = archive_days
        self.source = getattr(scraper, "SOURCE", "") or "kan"

    def run_once(self):
        """Run one collection round. Returns 'ok', 'blocked' or 'error'."""
        run_id = self.store.start_run(self.source)
        self._new_in_run = 0
        try:
            new = self._collect()
        except SiteUnavailableError as exc:
            log.warning("Collector %s stopped, site unavailable: %s (saved %d new articles)",
                        self.source, exc, self._new_in_run)
            self.store.finish_run(run_id, "blocked", self._new_in_run, str(exc))
            return "blocked"
        except Exception as exc:  # a bug should not kill the background thread
            log.exception("Collector %s failed", self.source)
            self.store.finish_run(run_id, "error", self._new_in_run, f"{type(exc).__name__}: {exc}")
            return "error"
        removed = self.store.prune()
        log.info("Collector %s round done: %d new articles, %d old removed", self.source, new, removed)
        self.store.finish_run(run_id, "ok", new)
        return "ok"

    def _collect(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.archive_days)).isoformat(timespec="seconds")
        sections = self.scraper.discover_sections()
        log.info("Collector %s: %d sections: %s", self.source, len(sections), ", ".join(sections))

        # Step 1: read every section page and keep the links we have never seen.
        queues = []
        for slug in sections:
            try:
                links = self.scraper.list_articles(slug)
            except PageNotFoundError:
                continue
            new_links = [url for url in links if not self.store.is_known(url)]
            if new_links:
                queues.append((slug, new_links))

        # Step 2: take turns between sections (1st of each, then 2nd of each, ...).
        for url, slug in interleave(queues):
            if self._new_in_run >= self.max_new:
                break
            if self.store.is_known(url):  # the same article can be listed in two sections
                continue
            try:
                article = self.scraper.fetch_article(url)
            except PageNotFoundError:
                self.store.mark_skipped(url, "not found")
                continue
            if not article.text:
                self.store.mark_skipped(url, "no text")
                continue
            published = to_utc_iso(article.published)
            if not published:  # without a date we can't tell if it is new, so it is not kept
                self.store.mark_skipped(url, "no date")
                continue
            if published < cutoff:
                self.store.mark_skipped(url, "older than archive")
                continue
            # The section's name as shown in the site's menu is the most reliable category name.
            # (An article listed on one section page can belong to another: the article says which.)
            if not article.category:
                article.category = slug
            if article.category in sections:
                article.category_name = sections[article.category]
            elif not article.category_name:
                article.category_name = sections.get(slug, slug)
            if self.store.save_article(article):
                self._new_in_run += 1
        return self._new_in_run


def interleave(queues):
    """[(a, [1, 2, 3]), (b, [4])] -> (1, a), (4, b), (2, a), (3, a)"""
    longest = max((len(links) for _, links in queues), default=0)
    for i in range(longest):
        for slug, links in queues:
            if i < len(links):
                yield links[i], slug


def first_wait(store, now=None, source="kan"):
    """Seconds to wait before a site's first round after the app starts.

    The pause between rounds used to live only in memory, so every restart of the app sent a new
    request at once, even minutes after Kan had blocked us (a test found 6 tries in 16 minutes).
    Now the last round in the database decides: 45 minutes after a block, 30 after a good round."""
    last = store.last_round(source)
    if not last:
        return 0
    status, finished = last
    pause = BLOCKED_PAUSE_SECONDS if status == "blocked" else ROUND_INTERVAL_SECONDS
    passed = ((now or datetime.now(timezone.utc)) - finished).total_seconds()
    return max(0, pause - passed)


def start_background(store, scraper_factories, stop_event=None):
    """Start one background collector thread per site; they run while the web app runs.

    scraper_factories: {"kan": make_kan_scraper, "ynet": make_ynet_scraper}"""
    stop_event = stop_event or threading.Event()

    def loop(source, factory):
        wait = first_wait(store, source=source)
        if wait:
            log.info("Collector %s: last round was recent, first round in %d minutes", source, round(wait / 60))
            stop_event.wait(wait)
        while not stop_event.is_set():
            status = Collector(store, factory()).run_once()
            pause = BLOCKED_PAUSE_SECONDS if status == "blocked" else ROUND_INTERVAL_SECONDS
            stop_event.wait(pause)

    threads = []
    for source, factory in scraper_factories.items():
        thread = threading.Thread(target=loop, args=(source, factory), name=f"collector-{source}", daemon=True)
        thread.start()
        threads.append(thread)
    return threads, stop_event


if __name__ == "__main__":
    import sys

    import config
    from news_store import NewsStore
    from scrapers.sources import SCRAPERS

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    store = NewsStore(config.NEWS_DATABASE_PATH)
    source = sys.argv[1] if len(sys.argv) > 1 else "kan"
    result = Collector(store, SCRAPERS[source](delay=config.SCRAPE_DELAY_SECONDS)).run_once()
    print("Result:", result, store.status())
