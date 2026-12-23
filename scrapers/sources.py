"""Site id -> scraper class. Kan is the main source; ynet fills gaps."""
from scrapers.kan import KanScraper
from scrapers.ynet import YnetScraper

SCRAPERS = {"kan": KanScraper, "ynet": YnetScraper}
