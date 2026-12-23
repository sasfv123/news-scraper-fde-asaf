"""Settings, read from the .env file (which is never uploaded to GitHub)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # copies the values in .env into environment variables

BASE_DIR = Path(__file__).parent

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Signs the login cookie so users cannot fake being logged in.
SECRET_KEY = os.getenv("SECRET_KEY", "")

DATABASE_PATH = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "app.db"))
NEWS_DATABASE_PATH = os.getenv("NEWS_DATABASE_PATH", str(BASE_DIR / "data" / "news.db"))

# How many of the best-matching articles are shown and sent to the AI.
MAX_ARTICLES = int(os.getenv("MAX_ARTICLES", "8"))

# Background collector: seconds between requests to Kan, and whether it runs with the app.
SCRAPE_DELAY_SECONDS = float(os.getenv("SCRAPE_DELAY_SECONDS", "8"))
COLLECTOR_ENABLED = os.getenv("COLLECTOR_ENABLED", "true").lower() == "true"
