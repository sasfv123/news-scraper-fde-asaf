"""Scraper for Kan News (https://www.kan.org.il/content/kan-news/).

Three "recipes":
1. discover_sections()  -> reads the news home page and finds the site's sections (politics, sport, ...).
2. list_articles(slug)  -> reads one section page and returns links to its recent articles.
3. fetch_article(url)   -> opens one article and pulls out title, subtitle, date, category, author,
                           image and full text.

Why Kan: its robots.txt allows the news pages and its terms of use do not forbid automated
access (ynet, Maariv and Israel Hayom do). Kan is protected by Cloudflare, which blocks
fast bursts of requests, so we wait several seconds between requests and stop when blocked.
"""
from html import unescape
import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

# Shared pieces, also imported from here by older code and tests.
from scrapers.common import (DEFAULT_DELAY_SECONDS, HEBREW, TIMEOUT_SECONDS, USER_AGENT,  # noqa: F401
                             Article, PageNotFoundError, PoliteScraper, SiteUnavailableError, clean)

BASE_URL = "https://www.kan.org.il/content/kan-news/"

# Used if the home page cannot be read; discover_sections() normally finds the full list.
DEFAULT_SECTIONS = {"politic": "פוליטי", "defense": "ביטחוני", "sport": "ספורט"}

ARTICLE_LINK = re.compile(r"^https://www\.kan\.org\.il/content/kan-news/([a-z\-]+)/(\d+)/?$")
SECTION_LINK = re.compile(r"^https://www\.kan\.org\.il/content/kan-news/([a-z\-]+)/?$")


class KanScraper(PoliteScraper):
    SOURCE = "kan"

    # ---------- recipe 1: sections ----------

    @staticmethod
    def parse_sections(html, page_url=BASE_URL):
        """Find section links (e.g. /content/kan-news/politic/) and their Hebrew names."""
        soup = BeautifulSoup(html, "html.parser")
        sections = {}
        for a in soup.find_all("a", href=True):
            match = SECTION_LINK.match(urljoin(page_url, a["href"]).split("?")[0].split("#")[0])
            name = clean(a.get_text(" "))
            if match and name and HEBREW.search(name) and len(name) <= 25:
                sections.setdefault(match.group(1), name)
        return sections

    def discover_sections(self):
        found = self.parse_sections(self._get(BASE_URL))
        return found or dict(DEFAULT_SECTIONS)

    # ---------- recipe 2: article links in a section ----------

    @staticmethod
    def parse_article_links(html, page_url):
        """Return {article_url: headline} for every article link on a page."""
        soup = BeautifulSoup(html, "html.parser")
        found = {}
        for a in soup.find_all("a", href=True):
            url = urljoin(page_url, a["href"]).split("#")[0].split("?")[0]
            if not url.endswith("/"):
                url += "/"
            text = clean(a.get_text(" "))
            if ARTICLE_LINK.match(url) and len(HEBREW.findall(text)) > 10:
                if len(text) > len(found.get(url, "")):
                    found[url] = text
        return found

    def list_articles(self, section_slug):
        page = urljoin(BASE_URL, section_slug + "/")
        return self.parse_article_links(self._get(page), page)

    # ---------- recipe 3: one article ----------

    @staticmethod
    def parse_article(html, url):
        soup = BeautifulSoup(html, "html.parser")
        data = {}
        crumbs = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                parsed = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            items = parsed if isinstance(parsed, list) else parsed.get("@graph", [parsed])
            for item in items:
                if not isinstance(item, dict):
                    continue
                if item.get("@type") == "NewsArticle" and not data:
                    data = item
                elif item.get("@type") == "BreadcrumbList":
                    for crumb in item.get("itemListElement", []):
                        name = crumb.get("name") or (crumb.get("item") or {}).get("name", "")
                        if isinstance(name, str) and name.strip():
                            crumbs.append(clean(name))

        def meta(prop):
            tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            return clean(tag.get("content", "")) if tag else ""

        h1 = soup.find("h1")
        title = clean(h1.get_text(" ")) if h1 else clean(data.get("headline", "")) or meta("og:title")

        subtitle = clean(data.get("description", "")) or meta("og:description") or meta("description")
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

        match = ARTICLE_LINK.match(url)
        category = match.group(1) if match else ""
        # The breadcrumb looks like: ראשי > כאן חדשות > פוליטי > [article title].
        # Drop the last item (the article itself) and the generic items; what is left is the section.
        crumbs = [unescape(c) for c in crumbs]
        if len(crumbs) > 1:
            crumbs = crumbs[:-1]
        section_crumbs = [c for c in crumbs if c not in (title, "ראשי", "כאן חדשות", "דף הבית")]
        category_name = section_crumbs[-1] if section_crumbs else DEFAULT_SECTIONS.get(category, category)

        paragraphs = []
        body = data.get("articleBody", "")
        if isinstance(body, str) and len(HEBREW.findall(body)) > 100:
            paragraphs = [clean(p) for p in body.split("\n") if clean(p)]
        else:
            for p in soup.find_all("p"):
                text = clean(p.get_text(" "))
                if len(HEBREW.findall(text)) > 30 and text not in paragraphs:
                    paragraphs.append(text)

        return Article(
            url=url,
            title=title,
            published=data.get("datePublished", "") or meta("article:published_time"),
            text="\n".join(paragraphs),
            subtitle=subtitle,
            category=category,
            category_name=category_name,
            author=clean(author) if isinstance(author, str) else "",
            image_url=image if isinstance(image, str) and urlparse(image).scheme == "https" else "",
            source="kan",
        )

    def fetch_article(self, url):
        return self.parse_article(self._get(url), url)


if __name__ == "__main__":
    # Manual test of one section (sends a few slow requests):
    #   .venv\Scripts\python.exe -m scrapers.kan politic
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    slug = sys.argv[1] if len(sys.argv) > 1 else "politic"
    scraper = KanScraper()
    try:
        links = scraper.list_articles(slug)
        print(f"{len(links)} article links in '{slug}'")
        for url in list(links)[:2]:
            art = scraper.fetch_article(url)
            print("-", art.published[:16], f"[{art.category_name}]", art.title, f"({len(art.text)} chars)")
    except SiteUnavailableError as exc:
        print("SITE UNAVAILABLE:", exc)
        sys.exit(1)
