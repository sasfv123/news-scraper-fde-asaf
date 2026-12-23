"""A shared scraper for news sites that put each article's data in a JSON-LD block.

Israel Hayom and Maariv both embed a hidden <script type="application/ld+json"> block with the
article's headline, date, authors, image and full text ("articleBody"). One class reads them all;
each site only describes its section pages and its article addresses (israelhayom.py, maariv.py).

Note on permission: these sites' robots.txt allow the pages used here, but their written terms of
use forbid crawlers and scraping. The user decided to add them anyway for personal use, to fill
gaps when Kan blocks; this is recorded openly in docs/dev-log.md. The scrapers are as gentle as
Kan's: one request every few seconds, few articles per round, they stop as soon as a site refuses,
and they never try to get around any protection.
"""
import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from scrapers.common import HEBREW, Article, PoliteScraper, clean, israel_time


class JsonLdScraper(PoliteScraper):
    SOURCE = ""
    # Our section id -> (Hebrew name, page that lists that section's articles).
    SECTIONS = {}
    # Matches an article address; group "path" is the part that tells the section.
    ARTICLE_LINK = re.compile(r"^$")
    # Start of the "path" group -> our section id, checked in order.
    PATH_SECTIONS = ()

    # ---------- recipe 1: sections ----------

    def discover_sections(self):
        return {slug: name for slug, (name, _) in self.SECTIONS.items()}

    # ---------- recipe 2: article links in a section ----------

    @classmethod
    def parse_article_links(cls, html, page_url):
        """Return {article_url: headline} for every article link on a page."""
        soup = BeautifulSoup(html, "html.parser")
        found = {}
        for a in soup.find_all("a", href=True):
            url = urljoin(page_url, a["href"]).split("#")[0].split("?")[0]
            if not cls.ARTICLE_LINK.match(url):
                continue
            text = clean(a.get_text(" "))
            if len(HEBREW.findall(text)) > 10 and len(text) > len(found.get(url, "")):
                found[url] = text
        return found

    def list_articles(self, section_slug):
        page = self.SECTIONS[section_slug][1]
        return self.parse_article_links(self._get(page), page)

    # ---------- recipe 3: one article ----------

    @classmethod
    def section_of(cls, url):
        match = cls.ARTICLE_LINK.match(url)
        path = match.group("path") if match else ""
        for start, slug in cls.PATH_SECTIONS:
            if path == start or path.startswith(start + "/"):
                return slug
        return ""

    @classmethod
    def parse_article(cls, html, url):
        soup = BeautifulSoup(html, "html.parser")
        data = {}
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                parsed = json.loads(script.string or "", strict=False)
            except (json.JSONDecodeError, TypeError):
                continue
            items = parsed if isinstance(parsed, list) else parsed.get("@graph", [parsed])
            for item in items:
                kind = item.get("@type") if isinstance(item, dict) else None
                if kind in ("NewsArticle", "Article", "ReportageNewsArticle") and not data:
                    data = item

        def meta(prop):
            tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            return clean(tag.get("content", "")) if tag else ""

        h1 = soup.find("h1")
        title = clean(h1.get_text(" ")) if h1 else ""
        title = title or clean(data.get("headline", "")) or meta("og:title")

        subtitle = clean(data.get("description", "")) or meta("og:description")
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

        # Full text: the data block's articleBody; if it is missing or short, the page's paragraphs.
        body = clean(data.get("articleBody", "")) if isinstance(data.get("articleBody"), str) else ""
        paragraphs = []
        for p in soup.find_all("p"):
            text = clean(p.get_text(" "))
            # Skip "related articles" bullet links and short captions.
            if len(HEBREW.findall(text)) > 30 and not text.startswith("•") and text not in paragraphs:
                paragraphs.append(text)
        text = body if len(body) >= len(" ".join(paragraphs)) * 0.8 else "\n".join(paragraphs)
        if len(HEBREW.findall(text)) < 100:
            text = ""

        category = cls.section_of(url)
        return Article(
            url=url,
            title=title,
            published=israel_time(data.get("datePublished", "") or meta("article:published_time")),
            text=text,
            subtitle=subtitle,
            category=category,
            category_name=cls.SECTIONS[category][0] if category in cls.SECTIONS else "",
            author=clean(author) if isinstance(author, str) else "",
            image_url=image if isinstance(image, str) and urlparse(image).scheme == "https" else "",
            source=cls.SOURCE,
        )

    def fetch_article(self, url):
        return self.parse_article(self._get(url), url)


def try_site(scraper_class, slug):
    """Manual test of one section (sends a few slow requests)."""
    import sys

    from scrapers.common import SiteUnavailableError

    sys.stdout.reconfigure(encoding="utf-8")
    scraper = scraper_class(delay=8)
    try:
        links = scraper.list_articles(slug)
        print(f"{len(links)} article links in '{slug}'")
        for url in list(links)[:2]:
            art = scraper.fetch_article(url)
            print("-", art.published[:16], f"[{art.category_name}]", art.title, f"({len(art.text)} chars)")
    except SiteUnavailableError as exc:
        print("SITE UNAVAILABLE:", exc)
        sys.exit(1)
