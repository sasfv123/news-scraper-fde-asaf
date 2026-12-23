"""Background collector: keeps the article archive (news_store.py) filled with the last 7 days of Kan news.

Every round it:
  1. reads the news home page to find all sections,
  2. reads each section page to find article links,
  3. downloads only articles it does not have yet (one request every few seconds), taking turns
     between sections: the newest article of each section, then the second of each, and so on.
     So a fresh install has recent news from every section after a few minutes,
     and later rounds fill in the rest of the week,
  4. deletes articles older than the archive window.
If Kan blocks us (HTTP 403 etc.), the round stops at once and the next round waits longer.
Searches never wait for this: they only read the local database.

Run one round by hand:  .venv\\Scripts\\python.exe collector.py
"""
import logging
import threading
from datetime import datetime, timedelta, timezone

from news_store import ARCHIVE_DAYS, to_utc_iso
from scrapers.kan import PageNotFoundError, SiteUnavailableError

log = logging.getLogger(__name__)

ROUND_INTERVAL_SECONDS = 20 * 60   # normal pause between rounds
BLOCKED_PAUSE_SECONDS = 45 * 60    # longer pause after the site blocked us
MAX_NEW_PER_ROUND = 50             # spread the first fill over several rounds (Kan blocks long bursts)


class Collector:
    def __init__(self, store, scraper, max_new=MAX_NEW_PER_ROUND, archive_days=ARCHIVE_DAYS):
        self.store = store
        self.scraper = scraper
        self.max_new = max_new
        self.archive_days = archive_days

    def run_once(self):
        """Run one collection round. Returns 'ok', 'blocked' or 'error'."""
        run_id = self.store.start_run()
        self._new_in_run = 0
        try:
            new = self._collect()
        except SiteUnavailableError as exc:
            log.warning("Collector stopped, site unavailable: %s (saved %d new articles)", exc, self._new_in_run)
            self.store.finish_run(run_id, "blocked", self._new_in_run, str(exc))
            return "blocked"
        except Exception as exc:  # a bug should not kill the background thread
            log.exception("Collector failed")
            self.store.finish_run(run_id, "error", self._new_in_run, f"{type(exc).__name__}: {exc}")
            return "error"
        removed = self.store.prune()
        log.info("Collector round done: %d new articles, %d old removed", new, removed)
        self.store.finish_run(run_id, "ok", new)
        return "ok"

    def _collect(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.archive_days)).isoformat(timespec="seconds")
        sections = self.scraper.discover_sections()
        log.info("Collector: %d sections: %s", len(sections), ", ".join(sections))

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
            if published and published < cutoff:
                self.store.mark_skipped(url, "older than archive")
                continue
            # The section's name as shown in Kan's menu is the most reliable category name.
            # (An article listed on one section page can belong to another: its URL says which.)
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


def start_background(store, scraper_factory, stop_event=None):
    """Start the collector in a background thread that runs while the web app runs."""
    stop_event = stop_event or threading.Event()

    def loop():
        while not stop_event.is_set():
            status = Collector(store, scraper_factory()).run_once()
            pause = BLOCKED_PAUSE_SECONDS if status == "blocked" else ROUND_INTERVAL_SECONDS
            stop_event.wait(pause)

    thread = threading.Thread(target=loop, name="collector", daemon=True)
    thread.start()
    return thread, stop_event


if __name__ == "__main__":
    import sys

    import config
    from news_store import NewsStore
    from scrapers.kan import KanScraper

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    store = NewsStore(config.NEWS_DATABASE_PATH)
    result = Collector(store, KanScraper(delay=config.SCRAPE_DELAY_SECONDS)).run_once()
    print("Result:", result, store.status())
