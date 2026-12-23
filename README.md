# News Summary (תקציר חדשות)

A web application that saves you from reading article after article. Log in, type a topic or a free-form question in Hebrew (for example *"מה קורה ביחסים בין ישראל לאיראן?"*), and get a short AI summary of what [Kan News](https://www.kan.org.il/content/kan-news/) (the main source), [ynet](https://www.ynet.co.il/), [Israel Hayom](https://www.israelhayom.co.il/) and [Maariv](https://www.maariv.co.il/) (which fill gaps) reported in the last 7 days, with every summarized article listed with its site, its category, and a link to check it yourself.

Built through vibe coding: an AI assistant wrote the code; the planning, decisions, testing and direction were mine. The development documentation is in the [docs](docs/) folder.

## What it does

- **Accounts:** register, log in, log out. Only logged-in users can search. Passwords are stored only as salted hashes, never as plain text. After 5 wrong passwords in a row, that username is locked for 15 minutes from that computer.
- **Web scraping:** background collectors (one per site, working at the same time) scrape the web pages of Kan News, ynet, Israel Hayom and Maariv (no RSS, no news API) and keep a local archive of the last 7 days: title, subtitle, category, authors, date, image and full text of each article.
- **Two kinds of search:**
  - **A section name** (for example *ביטחון*, *ספורט*, *כלכלה*): the AI picks the 5 most recent and interesting articles of that section and summarizes them into one briefing.
  - **A free question** (for example *מה קורה עם איראן?*): only articles that contain **all** the question's keywords are used, in any section; the best 4 are summarized. Hebrew prefixes (ל, ב, ה, ו...) and plurals are handled.
- **Kan first:** Kan articles are chosen first; the other sites fill the places left, never with two articles about the same event, and when another site reports the same event as Kan, Kan's article is used.
- **AI summary:** Google Gemini writes one continuous summary based **only** on the chosen articles, followed by a short analysis that is clearly marked as an assessment, not fact. A second AI check compares the summary with the articles and fixes changes of meaning (when a strong model is free; otherwise the page says the summary was not double-checked).
- **Results:** the summary, the assessment, and only the summarized articles, each with its site, section, date, authors, subtitle and a link to the original.
- **Clear failure messages:** nothing found, the news site cannot be reached, the archive is still being built, or the AI service failed (the articles are still shown). An unexpected error shows a short Hebrew page instead of a technical one.

## Install and run from scratch

You need **Python 3.11 or newer** and an internet connection. Everything used is free.

### 1. Get the code

```bash
git clone https://github.com/sasfv123/news-scraper-fde-asaf.git
cd news-scraper-fde-asaf
```

(Or download the repository as a ZIP from GitHub and unzip it.) The repository is private: you need an invitation from its owner to see it.

### 2. Create a virtual environment and install the packages

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 3. Create a free Google Gemini API key

1. Go to <https://aistudio.google.com/apikey> and sign in with a Google account.
2. Accept the terms if asked, then click **Create API key** (create it in a new project if asked).
3. Copy the key. The free tier needs no payment; if you are asked for billing details, you do not need to continue.

### 4. Create your `.env` settings file

Copy the example file:

```powershell
copy .env.example .env        # Windows
```

```bash
cp .env.example .env          # macOS / Linux
```

Open `.env` in a text editor and fill in:

- `GEMINI_API_KEY=` your key from step 3
- `SECRET_KEY=` a long random text. Create one with:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```

`.env` holds your secrets and is never uploaded (it is listed in `.gitignore`).

### 5. Start the application

```powershell
.venv\Scripts\python.exe app.py      # Windows
```

```bash
.venv/bin/python app.py              # macOS / Linux
```

Open <http://127.0.0.1:5000>, register a user, log in and search.

**First run:** the app starts with an empty archive and fills it in the background. To be polite to the sites' servers each collector sends one request every 15 seconds, downloads at most 10 new articles per round and takes turns between sections, so the first round (about 5 minutes) gives most sections a recent article; the archive keeps filling over the next rounds (every 30 minutes). The search page shows how many articles are in the archive and when it was last updated. Each site has its own collector, so if one site blocks automated requests for a while (Kan's protection service sometimes does), only that collector pauses and tries again later; the others keep collecting, and searches keep working on the articles already saved.

You can also run one collection round by hand: `.venv\Scripts\python.exe collector.py kan` (or `ynet`, `israelhayom`, `maariv`).

## Run the tests

```powershell
.venv\Scripts\python.exe -m unittest discover tests
```

The tests use fake web pages and a fake AI client, so they never contact the news sites or use your Gemini quota.

## Settings

All settings are in `.env` (see `.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | (required) | Free Gemini API key |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Main Gemini model (free tier) |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.7-flash,gemini-3.5-flash,gemini-3.5-flash-lite` | Backup models, tried in order when the main one is busy or too slow |
| `AI_TIMEOUT_SECONDS` | `30` | How long to wait for each model |
| `AI_VERIFY` | `true` | Second AI check of every summary against the articles |
| `SECRET_KEY` | (required) | Protects login sessions |
| `SCRAPE_DELAY_SECONDS` | `15` | Pause between requests to a news site |
| `NEWS_SOURCES` | `kan,ynet,israelhayom,maariv` | News sites to collect from (Kan is the main source) |
| `COLLECTOR_ENABLED` | `true` | Run the background collectors with the app |
| `DATABASE_PATH`, `NEWS_DATABASE_PATH` | `data/app.db`, `data/news.db` | Where the user database and the article archive are stored (a relative path is read from the project folder) |

## Project structure

```
app.py            Web app (Flask): pages, login, search flow
db.py             User accounts (SQLite + Werkzeug password hashing)
scrapers/         One scraper per site (Requests + BeautifulSoup): kan.py, ynet.py, israelhayom.py, maariv.py (the last two share jsonld.py), and common.py for shared parts
collector.py      Background collectors (one per site) that keep the 7-day archive up to date
news_store.py     Article archive (SQLite) and free-text search (FTS5)
summarizer.py     AI summary with Google Gemini
config.py         Settings from .env (python-dotenv)
templates/        HTML pages (Hebrew, right-to-left)
static/           CSS
tests/            Automated tests
docs/             Development documentation
```

## About the news sources

Kan News is the main source: its `robots.txt` allows its news pages and its terms of use do not forbid automated access. Articles are chosen from Kan first; the other sites only fill the places left, and when another site reports the same event as Kan, Kan's article is used.

ynet, Israel Hayom and Maariv were added later so the archive fills faster when Kan blocks for hours. Their `robots.txt` files allow these pages, but **their terms of use forbid crawlers and scraping**. This was a deliberate decision for personal use; you can turn any site off, for example `NEWS_SOURCES=kan` for Kan only. Every collector stops and waits as soon as its site refuses (an error code or a bot-protection page); none tries to get around any protection. N12 was tried too, but its bot protection blocked the collector, so it was removed.

All collectors identify themselves, request slowly, stop when the site refuses, and never try to get around any protection. The article archive stays on your own computer and is never published; the app shows summaries and links back to the original articles.
