"""Tests for the background collector with a fake scraper and a temporary database."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collector import Collector
from news_store import NewsStore
from scrapers.kan import Article, PageNotFoundError, SiteUnavailableError


def iso_days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat(timespec="seconds")


def url(n, section="politic"):
    return f"https://www.kan.org.il/content/kan-news/{section}/{n}/"


class FakeScraper:
    def __init__(self, sections, links, articles, block_on=None):
        self.sections, self.links, self.articles, self.block_on = sections, links, articles, block_on
        self.fetched = []

    def discover_sections(self):
        return self.sections

    def list_articles(self, slug):
        if slug not in self.links:
            raise PageNotFoundError("missing", 404)
        return self.links[slug]

    def fetch_article(self, u):
        if u == self.block_on:
            raise SiteUnavailableError("HTTP 403", 403)
        self.fetched.append(u)
        if u not in self.articles:
            raise PageNotFoundError("missing", 404)
        return self.articles[u]


def art(u, age_days=1, text="טקסט מלא", category_name="פוליטי"):
    return Article(url=u, title="כותרת", text=text, published=iso_days_ago(age_days),
                   category=u.split("/")[-3], category_name=category_name)


class TestCollector(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = NewsStore(str(Path(self.tmp.name) / "news.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_collects_new_articles_from_all_sections(self):
        scraper = FakeScraper(
            {"politic": "פוליטי", "sport": "ספורט", "gone": "ישן"},
            {"politic": {url(1): "a", url(2): "b"}, "sport": {url(3, "sport"): "c"}},
            {url(1): art(url(1)), url(2): art(url(2)), url(3, "sport"): art(url(3, "sport"), category_name="")},
        )
        self.assertEqual(Collector(self.store, scraper).run_once(), "ok")
        self.assertEqual(self.store.status()["article_count"], 3)
        # the category name comes from the section menu, matched by the article's URL
        names = {r["url"]: r["category_name"] for r in self.store.search("טקסט", limit=10)}
        self.assertEqual(names[url(3, "sport")], "ספורט")

    def test_second_round_downloads_only_new_articles(self):
        links = {"politic": {url(1): "a"}}
        articles = {url(1): art(url(1)), url(2): art(url(2))}
        Collector(self.store, FakeScraper({"politic": "פוליטי"}, links, articles)).run_once()
        links["politic"][url(2)] = "b"
        scraper = FakeScraper({"politic": "פוליטי"}, links, articles)
        Collector(self.store, scraper).run_once()
        self.assertEqual(scraper.fetched, [url(2)])

    def test_skips_old_empty_and_missing_articles(self):
        scraper = FakeScraper(
            {"politic": "פוליטי"},
            {"politic": {url(1): "old", url(2): "empty", url(3): "missing", url(4): "ok"}},
            {url(1): art(url(1), age_days=9), url(2): art(url(2), text=""), url(4): art(url(4))},
        )
        Collector(self.store, scraper).run_once()
        self.assertEqual(self.store.status()["article_count"], 1)

    def test_takes_turns_between_sections_newest_first(self):
        scraper = FakeScraper(
            {"politic": "פוליטי", "sport": "ספורט"},
            {"politic": {url(1): "a", url(2): "b", url(3): "c"}, "sport": {url(4, "sport"): "d", url(5, "sport"): "e"}},
            {u: art(u) for u in [url(1), url(2), url(3), url(4, "sport"), url(5, "sport")]},
        )
        Collector(self.store, scraper, max_new=3).run_once()
        self.assertEqual(scraper.fetched, [url(1), url(4, "sport"), url(2)])

    def test_skipped_links_are_not_downloaded_again(self):
        links = {"politic": {url(1): "old", url(2): "missing"}}
        articles = {url(1): art(url(1), age_days=9)}
        Collector(self.store, FakeScraper({"politic": "פוליטי"}, links, articles)).run_once()
        scraper = FakeScraper({"politic": "פוליטי"}, links, articles)
        Collector(self.store, scraper).run_once()
        self.assertEqual(scraper.fetched, [])

    def test_block_stops_round_and_keeps_what_was_saved(self):
        scraper = FakeScraper(
            {"politic": "פוליטי"},
            {"politic": {url(1): "a", url(2): "blocked", url(3): "never"}},
            {url(1): art(url(1)), url(3): art(url(3))},
            block_on=url(2),
        )
        self.assertEqual(Collector(self.store, scraper).run_once(), "blocked")
        self.assertNotIn(url(3), scraper.fetched)
        status = self.store.status()
        self.assertEqual((status["article_count"], status["last_status"]), (1, "blocked"))


if __name__ == "__main__":
    unittest.main()
