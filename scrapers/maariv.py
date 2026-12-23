"""Maariv (https://www.maariv.co.il), a source that fills gaps when Kan is short or blocks us.

Article addresses look like /news/military/article-1401604; the part before /article- tells the
section. Sport is on its own address: sport1.maariv.co.il/israeli-soccer/article/2029386/. The reading itself is shared (scrapers/jsonld.py). Its terms of use forbid scraping:
see the note in jsonld.py and docs/dev-log.md.
"""
import re

from scrapers.jsonld import JsonLdScraper, try_site


class MaarivScraper(JsonLdScraper):
    SOURCE = "maariv"
    SECTIONS = {
        "politic":  ("פוליטי מדיני", "https://www.maariv.co.il/news/politics"),
        "defense":  ("צבא וביטחון", "https://www.maariv.co.il/news/military"),
        "local":    ("בארץ", "https://www.maariv.co.il/news/israel"),
        "global":   ("עולם", "https://www.maariv.co.il/news/world"),
        "law":      ("משפט", "https://www.maariv.co.il/news/law"),
        "economic": ("כלכלה", "https://www.maariv.co.il/economy"),
        "sport":    ("ספורט", "https://sport1.maariv.co.il/"),
        "culture":  ("תרבות", "https://www.maariv.co.il/culture"),
    }
    ARTICLE_LINK = re.compile(r"^https://(?:www|(?P<sport>sport1))\.maariv\.co\.il/"
                              r"(?P<path>[a-z\-]+(?:/[a-z\-]+)*)/article[-/]\d+/?$")
    PATH_SECTIONS = (
        ("news/politics", "politic"), ("news/military", "defense"), ("news/israel", "local"),
        ("news/world", "global"), ("news/law", "law"), ("economy", "economic"), ("sport", "sport"),
        ("culture", "culture"),
    )

    @classmethod
    def section_of(cls, url):
        match = cls.ARTICLE_LINK.match(url)
        if match and match.group("sport"):
            return "sport"
        return super().section_of(url)


if __name__ == "__main__":
    #   .venv\Scripts\python.exe -m scrapers.maariv defense
    import sys

    try_site(MaarivScraper, sys.argv[1] if len(sys.argv) > 1 else "politic")
