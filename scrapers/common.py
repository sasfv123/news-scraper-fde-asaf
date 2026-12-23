"""What every news-site scraper shares: the Article record, the error types, and polite downloading.

Each site has its own scraper (kan.py, ynet.py) with the same three "recipes":
discover_sections(), list_articles(section), fetch_article(url).
"""
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

USER_AGENT = "Mozilla/5.0 (compatible; NewsSummaryStudentProject/0.1)"
TIMEOUT_SECONDS = 20
DEFAULT_DELAY_SECONDS = 5.0
HEBREW = re.compile(r"[\u0590-\u05FF]")

# Site id -> name shown to readers. Kan is the main source; the others only fill gaps.
SOURCE_NAMES = {"kan": "כאן חדשות", "ynet": "ynet", "israelhayom": "ישראל היום", "maariv": "מעריב"}
PRIMARY_SOURCE = "kan"


def source_name(source):
    return SOURCE_NAMES.get(source or PRIMARY_SOURCE, source)


class SiteUnavailableError(Exception):
    """The site could not be reached, or refused us (for example Cloudflare's 403 block)."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class PageNotFoundError(SiteUnavailableError):
    """One page is missing (404). The site itself works, so the collector just skips it."""


@dataclass
class Article:
    url: str
    title: str
    published: str = ""        # as written on the site, e.g. 2026-12-21T19:30:00+02:00
    text: str = ""
    subtitle: str = ""
    category: str = ""         # our section id, e.g. "politic"
    category_name: str = ""    # the section's Hebrew name, e.g. "פוליטי"
    author: str = ""
    image_url: str = ""
    source: str = PRIMARY_SOURCE  # which site: "kan" or "ynet"


def clean(text):
    return " ".join((text or "").split())


ISRAEL = ZoneInfo("Asia/Jerusalem")


def israel_time(value):
    """'2026-12-23T05:57:14.154168Z' or '...+0200' -> '2026-12-23T07:57:14+02:00' (Israel time)."""
    try:
        moment = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ISRAEL).isoformat(timespec="seconds")


class PoliteScraper:
    """Base class: downloads pages never faster than one request every `delay` seconds."""

    SOURCE = ""

    def __init__(self, session=None, delay=DEFAULT_DELAY_SECONDS):
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.delay = delay
        self._last_request = 0.0

    def _get(self, url):
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
        try:
            response = self.session.get(url, timeout=TIMEOUT_SECONDS)
        except requests.RequestException as exc:
            raise SiteUnavailableError(f"Could not reach {url}: {exc}") from exc
        if response.status_code == 404:
            raise PageNotFoundError(f"{url} was not found", 404)
        if response.status_code != 200:
            raise SiteUnavailableError(f"{url} answered with HTTP {response.status_code}", response.status_code)
        # Some sites answer a suspected bot with a normal-looking "block page" (for example Radware's).
        # That is a refusal: stop and try again later, never try to get around it.
        if "perfdrive.com" in (getattr(response, "url", "") or "") or b"Radware Block Page" in response.content[:5000]:
            raise SiteUnavailableError(f"{url} answered with a bot-protection block page", 403)
        return response.content
