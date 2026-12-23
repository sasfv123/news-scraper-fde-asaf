"""Settings, read from the .env file (which is never uploaded to GitHub)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # copies the values in .env into environment variables

BASE_DIR = Path(__file__).parent

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
# Used in this order when the main model is busy or too slow (free models are sometimes overloaded).
# Strongest first; the "lite" model is fast but makes more mistakes, so it is the last resort.
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.7-flash,gemini-3.5-flash,gemini-3.5-flash-lite")
# How long to wait for each model before giving up.
AI_TIMEOUT_SECONDS = float(os.getenv("AI_TIMEOUT_SECONDS", "30"))
# Second check of every summary against the articles (slower, but catches meaning changes).
AI_VERIFY = os.getenv("AI_VERIFY", "true").lower() in ("1", "true", "yes")

# Signs the login cookie so users cannot fake being logged in.
SECRET_KEY = os.getenv("SECRET_KEY", "")



def project_path(value):
    """A path from .env, relative to the project folder (not to wherever the app was started)."""
    path = Path(value)
    return str(path if path.is_absolute() else BASE_DIR / path)


DATABASE_PATH = project_path(os.getenv("DATABASE_PATH", "data/app.db"))
NEWS_DATABASE_PATH = project_path(os.getenv("NEWS_DATABASE_PATH", "data/news.db"))

# Background collector: seconds between requests to Kan, and whether it runs with the app.
SCRAPE_DELAY_SECONDS = float(os.getenv("SCRAPE_DELAY_SECONDS", "15"))
COLLECTOR_ENABLED = os.getenv("COLLECTOR_ENABLED", "true").lower() == "true"
# News sites to collect from, comma separated. Kan is the main source; the others fill gaps.
NEWS_SOURCES = [s.strip() for s in
                os.getenv("NEWS_SOURCES", "kan,ynet,israelhayom,maariv").split(",") if s.strip()]
