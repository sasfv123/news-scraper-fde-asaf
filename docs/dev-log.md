# Development log

A running record of decisions, prompts and problems, used to write the final documentation.

## 2026-12-21 — Planning

- Asked the AI to plan first and write no code: "First, help me plan the project structure. Do not write any code yet."
- First plan used RSS feeds; changed to scraping web pages after the rule "RSS is not allowed".
- Added AI summarization and full-article reading; then the brief added accounts, error messages, .env and GitHub.
- Chose free tools only: Python, Flask, requests + BeautifulSoup, SQLite, Google Gemini free tier (to be confirmed).

## 2026-12-21 — Setup

- Installed Python 3.13 with winget.
- **Problem:** Git installation failed twice ("You cancelled the installation").
  **Cause:** the Git installer needs administrator approval, and the approval window was not confirmed when the AI ran it in the background.
  **Fix:** ran the install command manually in PowerShell and approved the Windows prompt.
- Created the project folders, a Git repository and a `.gitignore` that keeps `.env` (secrets) and the virtual environment out of GitHub.
- Created a virtual environment (`.venv`) and installed `requests` and `beautifulsoup4`.
- **Problem:** `python -m venv` failed right after installing Python: the command opened the Microsoft Store placeholder, not the real Python.
  **Cause:** the open shell had not picked up the new PATH yet. **Fix:** used Python's full path (new terminals work normally).

## 2026-12-21 — Choosing a news site

Wrote a small test script that checks, for each candidate site: robots.txt permission, whether headlines appear in the raw HTML, whether a politics section exists, and whether an article's full text is in the raw HTML.

| Site | robots.txt allows | Headlines in HTML | Politics section links | Article text in `<p>` |
|---|---|---|---|---|
| Israel Hayom | yes | yes | 56 | full (18 paragraphs) |
| N12 (mako) | yes | yes | 19 | partial (6 paragraphs) |
| Maariv | yes | yes | 17 | short (3 paragraphs) |
| ynet | yes | yes | 16 | none (text in other tags) |
| Davar, Zman | — | blocked (403) | — | — |

## 2026-12-21 — Terms of use change the choice

- **Problem:** Israel Hayom was chosen first, but its terms of use (clause 27) forbid running any software to scan or collect content from the site. robots.txt allowed it, but the written terms did not.
- **Lesson:** robots.txt is not enough; the written terms of use must also be checked.
- Checked the other candidates' terms with a script that finds the terms page and searches it for words such as "scraping", "robot", "automatic":
  - ynet: explicitly forbids crawlers, web scraping and use by AI platforms.
  - Maariv: forbids automatic search, scanning or retrieval.
  - Walla: terms are a PDF that the script could not read. N12: terms page loads by JavaScript, not readable.
  - **Kan (public broadcaster):** no clause against automated access (only against hacking); content is allowed for personal and home use. Its robots.txt allows the news pages, the politics and sports sections list 26–30 articles each, and article text is in plain `<p>` paragraphs.
- New choice: **Kan News**. The app shows short AI summaries and links, not full articles, for a personal/educational project.

## 2026-12-21 — First scraper

- Wrote `scrapers/kan.py` with two recipes: find article links on a section page, and read one article (title, date, text).
- Topic handling: known topics (politics, sport, defense) map to a Kan section; any other topic is searched in the headlines.
- Built in politeness: one request per second, a clear User-Agent, 15-second timeout.
- Errors: any network problem or non-200 answer becomes `SiteUnavailableError`, so the app can show "the news site cannot be reached".
- Wrote 6 offline tests (`tests/test_kan.py`) with small fake pages, so tests never contact the real site. All pass.
- **Problem:** the live test failed with HTTP 403. Kan's protection service (Cloudflare) answered with a "Just a moment..." check page.
  **Cause:** most likely the burst of exploration requests sent while choosing a site (dozens in a few minutes).
  **Decision:** do not try to bypass the protection. Wait for the block to expire, and keep the request rate low from now on.

## 2026-12-21 — AI summary (Gemini)

- Checked Google's current docs before coding: the docs had moved to aistudio.google.com, model names had changed, and the free tier lists e.g. `gemini-3.8-flash`. Free-tier content may be used by Google to improve its products, so the app only sends public news articles, never user data.
- **Not trusting memory:** instead of guessing how the SDK works, inspected the installed `google-genai` package to confirm the real function names (`client.models.generate_content`, `GenerateContentConfig`, `errors.APIError`).
- Wrote `summarizer.py`:
  - System instruction: use ONLY the provided articles, say so if they don't cover the topic, write in Hebrew, cite article numbers.
  - Low temperature (0.2) so the model sticks to the text.
  - Asks for JSON, then checks it: source numbers that don't match a real article are removed.
  - Friendly error messages for: missing key, rejected key, usage limit reached (429), wrong model name, network failure.
- Settings live in `.env` (read by python-dotenv in `config.py`); `.env.example` lists them without values. Confirmed with `git status --ignored` that `.env` is not tracked.
- 7 offline tests with a fake AI client (13 tests in total, all pass).

## 2026-12-21 — Accounts and web pages (Flask)

- `db.py`: SQLite `users` table. Passwords go through Werkzeug `generate_password_hash` (scrypt + random salt); only the hash is stored. Usernames are unique and not case-sensitive.
- `app.py`: pages for register, login, logout and search. `login_required` sends visitors who are not logged in to the login page.
- Security extras: a CSRF token in every form (other sites can't submit our forms), the session is cleared on login, logout is a POST, the same "wrong username or password" message for both cases, a random `SECRET_KEY` in `.env`, and Jinja escapes everything users type.
- Hebrew right-to-left pages (`templates/`) and simple CSS (`static/style.css`). Error messages for: nothing found, site unreachable, AI failed (articles are still shown when only the AI fails).
- 14 app tests with a temporary database and fake scraper/summarizer (27 tests in total).
- **Problem:** tests crashed on Windows with "file is being used by another process".
  **Cause:** `with sqlite3.connect(...)` saves changes but does not close the connection, so the database file stayed locked.
  **Fix:** a `connect()` helper that always closes the connection; tests now also run with warnings about unclosed resources treated as errors.
- **Live check in the browser:** registered a test user, logged in and searched "פוליטיקה". Kan's block had expired: 8 real politics articles with dates were scraped and read. With no Gemini key yet, the page correctly showed the AI error message plus the article links.

## 2026-12-21/22 — Problem: Kan blocks searches; redesign with a background archive

- **Problem:** after the first successful search, the user's next search ("עימות בין ישראל לאיראן") showed "could not reach the news site". The server log showed HTTP 403 from Cloudflare again.
  **Cause:** each search sent up to 9 requests to Kan within seconds; Cloudflare blocks such bursts for a while.
  **Not done:** bypassing the protection (fake browser identity, rotating addresses, using a real browser to fetch pages). The block is the site saying "slower", and bypassing bot protection is not acceptable.
  **Decision:** change the architecture so searches never contact Kan:
  1. A background **collector** (`collector.py`) reads Kan's sections every 20 minutes, one request every 5 seconds, and downloads only articles it doesn't have yet. On a block it stops at once and waits 45 minutes.
  2. Articles are stored in an **archive** (`news_store.py`, SQLite `data/news.db`) covering the last 7 days.
  3. A **search** reads only the local archive: fast, never blocked, and searches the full article text, not only headlines.
- Also checked N12 (blocks bots outright, "we think you are a bot") and Walla (terms PDF came out garbled; no explicit scraping clause found, not confirmed). Stayed with Kan.
- Considered and rejected: Kan's XML sitemap. It is not RSS, but it is a machine feed, and the brief asks to scrape web pages; section pages are used instead.

### User requirements for data collection
- Archive covers one week back from the search.
- Search works on the article text itself (a sports article about Iran–Israel must appear for "יחסי ישראל איראן").
- Free-form search, fast and smooth.
- Each result shows its Kan category.
- Collect as much data per article as possible: title, subtitle, category, author, date, image, full text.

### How free-form search works
- SQLite **FTS5** full-text index with the **trigram** tokenizer: matches any 3+ letter sequence, so "איראן" also finds "לאיראן" (Hebrew glues prefixes to words).
- The question is turned into terms: stop words removed ("מה", "קורה", "בין"...), and each word searched in a few spellings (with/without a prefix letter, singular/plural): "ביחסים" → ביחסים / יחסים / יחס.
- Ranking: more of the question's words matched → words in the headline → text relevance (bm25) → newer.
- Planned for the AI stage: let Gemini rephrase the question into extra search words (synonyms, related names).

### Problems found while building
- **Category was wrong** for most articles: the breadcrumb's last item is the article's own title (HTML-escaped, `&quot;`), and it was saved as the category. Fixed: drop the last breadcrumb item, unescape, and prefer the section name from Kan's menu matched by the article URL. Added a test with an escaped title.
- **Name clash:** a function parameter called `html` hid Python's `html` module → crash. Renamed the import.
- First live run: 10 sections discovered (politic, defense, arabworld, local, global, economic, law, culture, opinions, newstv; Hebrew names taken from Kan's menu, e.g. politic = "פוליטי מדיני"), articles saved with full text (~1,000 characters each), author, subtitle and image.
- 42 tests in total, all pass.
- **Search quality:** a sports-or-politics article showed up only because it contained "ישראל", which appears in most articles. Fix: a word found in more than 30% of the archive counts as "common"; if the question also has rarer words, a result must contain at least one of them. Also stopped cutting short plurals ("יחסים" → "יחס" also matched "התייחס").
- **Kan blocked again** after ~70 requests in ~10 minutes at one request per 5 seconds. The design worked as intended: the round stopped, the page showed "could not update from Kan in the last round", and searches kept working on the 73 saved articles. Made the collector gentler: 8 seconds between requests and at most 50 new articles per round, so the first fill is spread over several rounds.
- Section pages list about 20–26 articles each, reaching back about 5–7 days. Known limitation: very busy sections may not reach a full week back.
- Rounds interrupted by stopping the app are now marked "interrupted" at the next start.
- **Question from the user:** "If someone opens the app on another device, is the archive kept?" No: `data/` (articles and user accounts) is never uploaded, on purpose. Publishing hundreds of full Kan articles in a public repository would be republishing their content (their terms allow personal use only), and the user database is private. A new install builds its own archive.
- **Fresh install made useful sooner:** the collector now takes turns between sections (newest article of each section, then the second of each...), so after the first round (~10 minutes) every section has recent articles; later rounds fill in the rest of the week.
- **Wasted requests fixed:** articles that were too old, empty or missing were downloaded again every round, because they were never saved. A `skipped_urls` table now remembers them. 45 tests pass.
