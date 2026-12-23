"""Israel Hayom (https://www.israelhayom.co.il), a source that fills gaps when Kan is short or blocks us.

Article addresses look like /news/politics/article/22122893; the part before /article/ tells the
section. The reading itself is shared (scrapers/jsonld.py). Its terms of use forbid scraping:
see the note in jsonld.py and docs/dev-log.md.
"""
import re

from scrapers.jsonld import JsonLdScraper, try_site


class IsraelHayomScraper(JsonLdScraper):
    SOURCE = "israelhayom"
    SECTIONS = {
        "politic":  ("פוליטי מדיני", "https://www.israelhayom.co.il/news/politics"),
        "defense":  ("צבא וביטחון", "https://www.israelhayom.co.il/news/defense"),
        "local":    ("בארץ", "https://www.israelhayom.co.il/news/local"),
        "global":   ("עולם", "https://www.israelhayom.co.il/news/world-news"),
        "law":      ("משפט", "https://www.israelhayom.co.il/news/law"),
        "opinions": ("דעות ופרשנויות", "https://www.israelhayom.co.il/opinions"),
        "economic": ("כלכלה", "https://www.israelhayom.co.il/economy"),
        "sport":    ("ספורט", "https://www.israelhayom.co.il/sport"),
        "culture":  ("תרבות", "https://www.israelhayom.co.il/culture"),
    }
    ARTICLE_LINK = re.compile(r"^https://www\.israelhayom\.co\.il/(?P<path>[a-z\-]+(?:/[a-z\-]+)*)/article/\d+$")
    PATH_SECTIONS = (
        ("news/politics", "politic"), ("news/geopolitics", "politic"), ("news/defense", "defense"),
        ("news/local", "local"), ("news/world-news", "global"), ("news/law", "law"), ("news/crime", "law"),
        ("opinions", "opinions"), ("economy", "economic"), ("sport", "sport"), ("culture", "culture"),
    )


if __name__ == "__main__":
    #   .venv\Scripts\python.exe -m scrapers.israelhayom defense
    import sys

    try_site(IsraelHayomScraper, sys.argv[1] if len(sys.argv) > 1 else "politic")
