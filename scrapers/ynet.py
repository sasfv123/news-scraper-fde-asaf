"""Scraper for ynet (https://www.ynet.co.il), a second source that fills gaps when Kan is short or blocks us.

Note on permission: ynet's robots.txt allows these pages, but its written terms of use forbid
crawlers and scraping. The user decided to add it anyway for personal use; this is recorded openly
in docs/dev-log.md. The scraper is as gentle as Kan's: one request every few seconds, few articles
per round, it stops as soon as the site refuses, and it never tries to get around any protection.

Same three "recipes" as the Kan scraper:
1. discover_sections()  -> a fixed list of ynet section pages, mapped to our section ids
                           (no request needed).
2. list_articles(slug)  -> reads one section page and returns links to its recent articles.
3. fetch_article(url)   -> opens one article: title, subtitle, date, section, author, image, text.
"""
import json
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from scrapers.common import HEBREW, Article, PoliteScraper, clean

BASE_URL = "https://www.ynet.co.il/"
ISRAEL = ZoneInfo("Asia/Jerusalem")

# Our section id -> (Hebrew name, ynet page that lists that section's articles).
SECTIONS = {
    "politic":  ("פוליטי מדיני", "https://www.ynet.co.il/news/category/185"),
    "defense":  ("צבא וביטחון", "https://www.ynet.co.il/news/category/344"),
    "local":    ("בארץ", "https://www.ynet.co.il/news/category/187"),
    "global":   ("עולם", "https://www.ynet.co.il/news/category/192"),
    "opinions": ("דעות ופרשנויות", "https://www.ynet.co.il/news/category/194"),
    "economic": ("כלכלה", "https://www.ynet.co.il/economy"),
    "sport":    ("ספורט", "https://www.ynet.co.il/sport"),
    "culture":  ("תרבות", "https://www.ynet.co.il/entertainment"),
}

# An article's breadcrumb links to ynet section ids; the deepest one we know decides our section.
# Example: חדשות > פוליטי מדיני (185) > צבא וביטחון (344)  ->  "defense".
CATEGORY_IDS = {"185": "politic", "344": "defense", "187": "local", "192": "global",
                "194": "opinions", "4686": "opinions"}
# Otherwise the first part of the address decides: /sport/... -> "sport".
URL_AREAS = {"sport": "sport", "economy": "economic", "entertainment": "culture"}

# /news/article/abc123, /sport/israelisoccer/article/abc123 ... (not blogs or ads).
ARTICLE_LINK = re.compile(
    r"^https://www\.ynet\.co\.il/(news|sport|economy|entertainment)(?:/([A-Za-z]+))?/article/([A-Za-z0-9]+)$")
CATEGORY_LINK = re.compile(r"/category/(\d+)")


def israel_time(value):
    """'2026-12-23T05:57:14.154168Z' -> '2026-12-23T07:57:14+02:00' (shown to readers in Israel time)."""
    try:
        moment = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ISRAEL).isoformat(timespec="seconds")


class YnetScraper(PoliteScraper):
    SOURCE = "ynet"

    # ---------- recipe 1: sections ----------

    def discover_sections(self):
        return {slug: name for slug, (name, _) in SECTIONS.items()}

    # ---------- recipe 2: article links in a section ----------

    @staticmethod
    def parse_article_links(html, page_url):
        """Return {article_url: headline} for every article link on a page."""
        soup = BeautifulSoup(html, "html.parser")
        found = {}
        for a in soup.find_all("a", href=True):
            url = urljoin(page_url, a["href"]).split("#")[0].split("?")[0]
            match = ARTICLE_LINK.match(url)
            if not match or match.group(2) in ("blogs",):
                continue
            text = clean(a.get_text(" "))
            if len(HEBREW.findall(text)) > 10 and len(text) > len(found.get(url, "")):
                found[url] = text
        return found

    def list_articles(self, section_slug):
        page = SECTIONS[section_slug][1]
        return self.parse_article_links(self._get(page), page)

    # ---------- recipe 3: one article ----------

    @staticmethod
    def parse_article(html, url):
        soup = BeautifulSoup(html, "html.parser")
        data = {}
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                parsed = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            items = parsed if isinstance(parsed, list) else parsed.get("@graph", [parsed])
            for item in items:
                if isinstance(item, dict) and item.get("@type") == "NewsArticle" and not data:
                    data = item

        def meta(prop):
            tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            return clean(tag.get("content", "")) if tag else ""

        h1 = soup.find("h1")
        title = clean(h1.get_text(" ")) if h1 else clean(data.get("headline", "")) or meta("og:title")

        sub = soup.select_one(".subTitle")
        subtitle = clean(sub.get_text(" ")) if sub else ""
        subtitle = subtitle or clean(data.get("description", "")) or meta("og:description")
        if subtitle == title:
            subtitle = ""

        author = data.get("author", "")
        if isinstance(author, list):
            author = ", ".join(a.get("name", "") for a in author if isinstance(a, dict))
        elif isinstance(author, dict):
            author = author.get("name", "")

        image = data.get("image", "")
        if isinstance(image, list):
            image = image[0] if image else ""
        if isinstance(image, dict):
            image = image.get("url", "")
        image = image or meta("og:image")

        # Section: the deepest known breadcrumb link, else the address (/sport/...).
        category = ""
        crumbs = soup.select("[class*=readcrumb] a[href]")
        for a in reversed(crumbs):
            match = CATEGORY_LINK.search(a["href"])
            if match and match.group(1) in CATEGORY_IDS:
                category = CATEGORY_IDS[match.group(1)]
                break
        if not category:
            link = ARTICLE_LINK.match(url)
            category = URL_AREAS.get(link.group(1), "") if link else ""

        paragraphs = []
        for block in soup.select("div.text_editor_paragraph"):
            text = clean(block.get_text(" "))
            if len(HEBREW.findall(text)) > 15 and text not in paragraphs:
                paragraphs.append(text)

        return Article(
            url=url,
            title=title,
            published=israel_time(data.get("datePublished", "") or meta("article:published_time")),
            text="\n".join(paragraphs),
            subtitle=subtitle,
            category=category,
            category_name=SECTIONS[category][0] if category in SECTIONS else "",
            author=clean(author) if isinstance(author, str) else "",
            image_url=image if isinstance(image, str) and urlparse(image).scheme == "https" else "",
            source="ynet",
        )

    def fetch_article(self, url):
        return self.parse_article(self._get(url), url)


if __name__ == "__main__":
    # Manual test of one section (sends a few slow requests):
    #   .venv\Scripts\python.exe -m scrapers.ynet defense
    import sys

    from scrapers.common import SiteUnavailableError

    sys.stdout.reconfigure(encoding="utf-8")
    slug = sys.argv[1] if len(sys.argv) > 1 else "politic"
    scraper = YnetScraper(delay=8)
    try:
        links = scraper.list_articles(slug)
        print(f"{len(links)} article links in '{slug}'")
        for url in list(links)[:2]:
            art = scraper.fetch_article(url)
            print("-", art.published[:16], f"[{art.category_name}]", art.title, f"({len(art.text)} chars)")
    except SiteUnavailableError as exc:
        print("SITE UNAVAILABLE:", exc)
        sys.exit(1)
