"""Site id -> scraper class. Kan is the main source; the others fill gaps."""
from scrapers.israelhayom import IsraelHayomScraper
from scrapers.kan import KanScraper
from scrapers.maariv import MaarivScraper
from scrapers.ynet import YnetScraper

SCRAPERS = {"kan": KanScraper, "ynet": YnetScraper, "israelhayom": IsraelHayomScraper,
            "maariv": MaarivScraper}
