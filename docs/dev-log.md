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

## 2026-12-23 — Connecting Gemini for real

- The user created a free key in Google AI Studio and saved it in `.env` (never pasted in the chat). Checked it without printing it: Google listed 34 models for it.
- **Problem:** the first real summary request hung for more than 4 minutes with no answer and no error.
  **Cause:** the free models were overloaded (Google answered "503 high demand" and "504 deadline exceeded"; `gemini-3.8-flash` did not answer even a one-word question within 90 seconds), and our code had no time limit, so a search would have frozen the page.
  **How it was found:** tested each model with a tiny question, a 30–90 second limit and no automatic retries. Only `gemini-3.5-flash-lite` answered (in about 1 second).
  **Fix (approved by the user):** a time limit per model (30 seconds), a backup model (`gemini-3.5-flash-lite`) tried when the main one is busy, slow or missing, and a Hebrew "the AI service is busy" message when both fail. A rejected key does not try the backup. 5 new tests (50 in total).
- **First real search with a summary:** "מה קורה ביחסים בין ישראל לאיראן?" → a Hebrew summary with 5 key points, each pointing to its articles, plus 8 articles. **Checked the AI's work:** a surprising point (Trump on stopping US aid) was traced back to the source article and found there word for word.
- Meanwhile the collector's new order worked: the archive grew from 73 articles in 3 sections to 120 in 7 sections before Kan blocked it again.

## 2026-12-23 — The user's summary rules: two search modes

**The user's instructions (paraphrased):** if the search is one topic (e.g. sport, security), scan that section, choose the 5 most recent and interesting articles, summarize each and combine them into one continuous, readable text. If it is a free question, find articles that contain all its keywords, choose the 4 most recent and relevant, and summarize them into one continuous text. Never invent information or articles; every fact must appear in an article. End with a short analysis and assessment of the future, clearly marked as an assessment only.
**The user's choices:** keep sport; when no article has all the keywords, show a message; no source numbers inside the text; list only the summarized articles.

What was built:
- `news_store.detect_category()`: a query that is only a topic name ("ביטחון", "הביטחון", "חדשות ספורט") maps to a Kan section; anything else is a free question.
- Free question: the search now requires ALL keywords (FTS5 `AND` between keyword groups); headline matches first, then newer. The 4 best go to the AI.
- Category: the section's 12 newest articles. **Step 1:** the AI sees only titles/subtitles and chooses 5. **Step 2:** it gets the full text of those 5 only and summarizes them, one paragraph per article.
- Shared accuracy rules in the prompt: facts only from the articles, never invent an article, attribute every claim ("לדברי..."), never turn "discussed/proposed/claimed" into "agreed/decided", keep who said what, leave out what is unclear (lessons from the "aid" mistake).
- Page: continuous summary, a separate yellow box "ניתוח והערכת מצב — הערכת מצב בלבד, אינה מידע מהכתבות", and only the summarized articles.

Problems found while testing with real data, and fixes:
- **The AI used an article it did not report.** Asked to choose 5 of 12 and summarize them in one step, it summarized 6: a fact about a $7 billion arms deal came from an article not on its list, so the reader had no link to the source. Found by checking each fact against the 5 shown articles. **Fix:** the two-step design above; the AI never sees the text of articles it did not choose.
- **The weak backup model mixed up people:** in one answer `gemini-3.5-flash-lite` wrote that PM Eisenkot ordered the strike preparation (the article says Netanyahu). **Fix:** a chain of backup models, strongest first (3.7-flash → 3.5-flash → lite); lite is only the last resort. A model that was busy is skipped for 10 minutes so searches don't wait for it again.
- **"Answer we couldn't read":** Hebrew abbreviations written with a plain quote (רמטכ"ל) break JSON. **Fix:** Gemini's strict answer shape (`response_json_schema`), an instruction to use ״, and a repair step. The strict shape then split paragraphs at the quote ("רמטכ" / "ל ..."): the code now joins such pieces back.
- **Checked by meaning, not only words:** for both modes, every specific fact in the summary was looked up in the summarized articles. All were found; one small exception: the AI called Netanyahu "former PM", which is true in context but not written in that article.
- **Effect of "all keywords":** "מה קורה ביחסים בין ישראל לאיראן?" now finds 2 articles (the word "יחסים" must appear), "מה קורה עם איראן?" finds 20.
- **Sport:** Kan's news menu has no sport section (sport is probably a separate Kan site). robots.txt allows content pages; the next request (the home page, to find the sport address) was blocked with 403, so the check waits for the block to lift.
- 67 tests pass.

## 2026-12-23 — The user refined the security briefing

**The user's request (paraphrased):** the security summary covered mostly the political side; they want a professional view of Israel's security developments against its enemies, significant events, and fewer quarrels between politicians. Wording may differ from the article, but the meaning must stay the same and names of people and places must stay accurate.

- `CATEGORY_FOCUS["defense"]` in `summarizer.py`: extra instructions for both steps (choosing and summarizing): operations, attacks and thwarted attacks, fronts, intelligence, weapons and procurement; political articles only when they report a real security decision. Other sections get no special focus.
- Shared accuracy rules: own wording allowed, meaning must stay the same; names of people, places, organizations and units, numbers and dates exactly as in the article; no added titles (fixes the "former PM" slip found earlier).
- The choosing step now sees the section's 25 newest articles instead of 12, because significant events (the thwarted attack, the Hamas network) were older than the 12 newest, which were mostly political.
- **Problem:** the summary was cut after two paragraphs at the abbreviation רק"ם: in strict JSON mode a plain quote ends the text. **Root fix:** summaries now come back as plain text with section marks (`===ARTICLES===`, `===SUMMARY===`, `===ANALYSIS===`), so quotes are no problem at all; only the choosing step (numbers) stays JSON.
- **Problem:** the AI wrote an Arabic letter inside a Hebrew name (סאלح). Fix: Arabic letters inside Hebrew words are replaced with the matching Hebrew letter.
- **Result:** "ביטחון" now gives arms shipments, the explosion near Tehran, the thwarted attack in Judea and Samaria and the exposed Hamas network. 32 names and numbers were checked against the 5 articles: all found (one phrase reworded with the same meaning). 72 tests pass.

## בדיקה של כל המדורים ובדיקה שנייה לסיכום

**הבעיה:** בדיקה של כל מדורי האתר מצאה שינויי משמעות (טעות "הסיוע" חזרה, ציטוט שאיבד את עיקרו), אותיות מכתב זר בתוך מילים, ניתוח שהוצג בתוך הסיכום כי ה-AI שינה שם של כותרת, ופסקאות ארוכות מאוד. כל הסיכומים נכתבו על ידי המודל החלש (lite).

**הפתרון:**
- בדיקה שנייה: מודל נוסף משווה כל משפט בסיכום לכתבות ומתקן או מוחק משפט שהמשמעות שלו השתנתה.
- זמן המנוחה של מודל עמוס קוצר מ-10 דקות ל-2.
- אותיות זרות מוסרות מתוך מילים עבריות; כותרות בשם אחר מזוהות; פסקה ארוכה מתפצלת בסוף משפט.

**מה למדנו:** בהרצה החוזרת הבודק (גם הוא lite) הוסיף טעות משלו: הערה בסוגריים שטענה בטעות שהכתבה לא מזכירה את ראש הממשלה. לכן, לפי החלטת המשתמש, הבדיקה השנייה רצה רק על מודל חזק. כשאין מודל חזק פנוי, הסיכום מוצג עם הערה לקורא שהוא לא נבדק.

## האוסף ניסה שוב מהר מדי אחרי חסימה

**הבעיה:** אחרי חסימה האוסף אמור לחכות 45 דקות. בפועל נרשמו 6 ניסיונות תוך 16 דקות. הסיבה: זמן ההמתנה נשמר רק בזיכרון של התוכנה, ולכן כל הפעלה מחדש של האפליקציה שלחה מיד בקשה חדשה לאתר. ניסיונות תכופים כאלה עלולים להאריך את החסימה.

**הפתרון:** בהפעלה האוסף קורא מהמאגר את הסבב האחרון. אם הוא נחסם לפני פחות מ-45 דקות, או הצליח לפני פחות מ-20 דקות, האוסף מחכה את הזמן שנשאר. נבדק בהפעלה אמיתית: 35 דקות אחרי החסימה האוסף חיכה עוד 10 דקות, בדיוק כמו שצריך.

## חסימה ארוכה של האתר: האטנו את האוסף

**הבעיה:** אחרי סבבים גדולים בבוקר (עד 50 כתבות בסבב, סבב כל 20 דקות, בקשה כל 8 שניות) האתר של כאן חסם אותנו לכמה שעות ברצף (שגיאה 403 מ-Cloudflare).

**ההחלטה:** לא לעקוף את ההגנה (התחזות לדפדפן, החלפת כתובות IP, פתרון בדיקות "אתה רובוט?"). זה מנוגד לתנאי השימוש של האתר ולכללים שקבענו. במקום זה האוסף נראה עכשיו כמו קורא רגיל ולא כמו רובוט שמוריד הכול.

**הפתרון:** בקשה כל 15 שניות (במקום 8), לכל היותר 10 כתבות חדשות בסבב (במקום 50), וסבב כל 30 דקות (במקום 20). המחיר: הארכיון מתמלא לאט יותר בהפעלה הראשונה, אבל החיפוש עובד כבר מהכתבות הראשונות.

## מקור שני: ynet

**הבעיה:** כשכאן חוסם, המאגר מפסיק להתמלא לשעות. המשתמש רצה עוד אתרים כדי שהמאגר יתמלא מהר יותר.

**הבדיקה:** נבדקו 19 אתרי חדשות: קובץ robots.txt, חסימת רובוטים ותנאי השימוש הכתובים. רוב האתרים (ynet, i24NEWS, גלובס, סרוגים, JDN, ערוץ 7, כיכר השבת, כיפה, ישראל היום, מעריב) אוסרים במפורש איסוף אוטומטי. ICE אוסר לשמור את התכנים במאגר. בחדרי חרדים ודבר חוסמים רובוטים. בתנאים של ערוץ 14 לא נמצא סעיף כזה, ואת התנאים של וואלה (קובץ PDF) לא הצלחנו לקרוא.

**ההחלטה (של המשתמש):** להוסיף את ynet, למרות שתנאי השימוש שלו אוסרים רובוטים וסריקה, לשימוש אישי. ההסבר שניתן למשתמש לפני ההחלטה: האיסור הוא על עצם האיסוף ולא רק על הפרסום; הקוד יהיה ציבורי ב-GitHub; הסיכון המשפטי בהיקף קטן נמוך, אבל לא אפס. ההחלטה נרשמת כאן בגלוי, ואפשר לכבות את ynet בהגדרה `NEWS_SOURCES=kan`.

**איך זה עובד:**
- אוסף נפרד לכל אתר, עם סבבים, השהיות וחסימות משלו. חסימה של כאן לא עוצרת את ynet.
- אותו קצב עדין: בקשה כל 15 שניות, עד 10 כתבות בסבב, סבב כל 30 דקות. אין שום עקיפה של הגנות.
- המדור של כתבת ynet נקבע לפי "פירורי הלחם" בכתבה (למשל: פוליטי מדיני > צבא וביטחון), ומותאם למדורים שלנו.
- **כאן קודם:** בחיפוש לפי מדור, המודל מקבל 20 כתבות של כאן ו-10 של ynet, עם שם האתר ליד כל כתבה, והוראה לבחור קודם מכאן ולהשתמש ב-ynet רק כדי להשלים. בשאלה חופשית, כתבות של כאן עומדות ראשונות.
- **אותו אירוע:** כתבת ynet שהכותרת שלה דומה לכתבה של כאן (לפחות 3 מילים משותפות, וחצי מהמילים) מוסרת עוד לפני ה-AI. בנוסף, המודל מקבל הוראה להשתמש רק בכתבה של כאן כששתיהן מדווחות על אותו אירוע.
- ליד כל כתבה בתוצאות מוצג שם האתר.


## 2026-12-23 — בדיקה: כמה זמן לוקח למאגר ריק להתמלא

**המטרה:** לדעת כמה זמן עובר מהרגע שמפעילים את האפליקציה בפעם הראשונה, עם מאגר ריק, עד שהחיפוש עובד.

**איך:** הפעלנו את האפליקציה על מאגר בדיקה נפרד (`data/news-test.db`), בלי לגעת במאגר האמיתי, ורשמנו כל 30 שניות כמה כתבות יש בכל מדור.

**מה נמדד (עם כאן ו-ynet):**
- כאן חסם כבר בדקה הראשונה, ולכן רק ynet מילא את המאגר.
- הכתבה הראשונה נשמרה אחרי כ-2.5 דקות.
- הסבב הראשון של ynet הסתיים אחרי כ-4.5 דקות, עם 10 כתבות מ-7 מדורים.
- חיפוש ראשון ("ביטחון") עבד אחרי כ-6 דקות, מ-2 כתבות של ynet, והדף הציג נכון את האזהרה שכאן חסום.

**הבדיקה נעצרה באמצע**, כי המשתמש החליט שהבעיה המרכזית היא החסימות, ולכן כדאי להוסיף עוד אתרים. אחר כך מחקנו את מאגר הבדיקה.

## 2026-12-23 — עוד אתרים: ישראל היום ומעריב (ו-N12 שהוסר)

**הבעיה:** כשכאן חוסם לשעות, אתר אחד נוסף (ynet) לא מספיק כדי למלא את המאגר מהר.

**ההחלטה (של המשתמש):** להוסיף את ישראל היום, מעריב ו-N12, גם אם תנאי השימוש שלהם אוסרים סריקה, לשימוש אישי. ה-robots.txt שלהם מתיר את הדפים שבהם משתמשים. ההחלטה כתובה בגלוי ב-README ובקוד, ואפשר לכבות כל אתר בהגדרה `NEWS_SOURCES`.

**איך זה עובד:**
- שלושת האתרים שמים בכל כתבה בלוק נתונים מוסתר (JSON-LD) עם הכותרת, התאריך, הכותב והטקסט המלא. לכן נכתב קוד קריאה אחד משותף (`scrapers/jsonld.py`), וכל אתר רק מגדיר את המדורים שלו ואת צורת הכתובות שלו.
- המדור נקבע לפי הכתובת של הכתבה (למשל `news/military` ← צבא וביטחון).
- הספורט של מעריב נמצא בכתובת נפרדת (`sport1.maariv.co.il`), והוא חובר בנפרד.
- כמו קודם: אוסף נפרד לכל אתר, אותו קצב עדין, ועצירה מיידית בחסימה.

**כלל הבחירה החדש (בקשת המשתמש):** כאן קודם. את המקומות שנשארים עד 5 ממלאים מהאתרים האחרים, עד 5 כתבות מועמדות מכל אתר, ואף פעם לא שתי כתבות על אותו אירוע, מאף אתר. הכלל נכתב גם בהוראות למודל.

**N12:** כבר בבדיקות הראשונות, מערכת הגנה מפני רובוטים (Radware) התחילה להחזיר "דף חסימה". הדף נראה רגיל, אבל אין בו כתבה. הוספנו לקוד זיהוי של דף כזה כחסימה, כדי שהאוסף ייעצור ולא ישמור דפים ריקים. מאחר שלא עוקפים הגנות, **המשתמש החליט להוריד את N12.** גם הודעת האזהרה בדף תוקנה, כך שתציג רק אתרים שעדיין פעילים.

**תוצאה:** תוך 4 דקות נשמרו 19 כתבות מישראל היום וממעריב, מכל המדורים.

## 2026-12-23 — פרסום ב-GitHub

- **לפני הפרסום** נבדקו כל השמירות בגיט, מההתחלה: אף פעם לא נכנס מפתח, סיסמה, קובץ `.env` או מאגר נתונים.
- **השם על השמירות** שונה לשם המשתמש ב-GitHub, עם כתובת ה-noreply של GitHub, כדי שהמייל האמיתי לא ייחשף. הקוד עצמו לא השתנה.
- **המאגר פרטי**, עם הזמנה לאנשים ספציפיים. המטלה ביקשה מאגר ציבורי, ולכן כדאי לוודא מול נותני המטלה שזה מקובל. **עדכון 23.12:** המאגר הועבר לציבורי, כפי שהמטלה מבקשת.
- **בעיה:** ההתחברות ל-GitHub בדפדפן לא הגיעה לפקודת השליחה שרצה ברקע. **פתרון:** השליחה הורצה בחלון טרמינל רגיל, וההתחברות עברה.

## 2026-12-23 — טופס שפג תוקפו: הודעה בעברית

**הבעיה:** כשהקוד הסודי של טופס (CSRF) לא תאם, למשל כשדף נשאר פתוח זמן רב, הופיע דף "Bad Request" באנגלית. זה היה המקום היחיד באפליקציה בלי הודעה בעברית.

**הפתרון:** דף "הטופס פג תוקף" בעברית, עם הסבר וקישור חזרה לאותו טופס.

## 2026-12-23 — בדיקה עצמאית של סוכן AI נוסף

**מה עשינו:** הפעלנו סשן נפרד של Claude, שלא ראה את השיחה, וביקשנו ממנו לעבור על כל הקוד מול דרישות המטלה, בקריאה בלבד, בלי לשנות דבר ובלי לפנות לאתרים או ל-AI.

**התוצאה:** 107 בדיקות עברו, ולא נמצאה בעיה חמורה. נמצאו 3 ממצאים בינוניים ו-7 נמוכים. את חלקם אימתנו בעצמנו לפני התיקון.

**מה תוקן:**
- **שגיאה לא צפויה** הציגה "Internal Server Error". עכשיו מופיע דף "משהו השתבש" בעברית, והפרטים נכתבים רק ביומן השרת.
- **קוד טופס עם אותיות עבריות** הקריס את הדף. עכשיו הוא נדחה כמו כל קוד לא תקין.
- **הזרקת הוראות:** נוסף לכל ההוראות למודל (בחירה, סיכום ובדיקה שנייה) כלל שהטקסט של השאלה ושל הכתבות הוא חומר לעבודה ולא הוראות.
- **תשובת AI במבנה מוזר** (למשל מספר במקום רשימה) כבר לא מקריסה.
- **במדור** מוצגות רק הכתבות שהמודל באמת סיכם.
- **הודעות על מאגר ריק:** הודעה נפרדת כשהאיסוף כבוי, ובדיקה של חסימה בכל אתר בנפרד.
- **כתבה בלי תאריך** לא נשמרת, כי אי אפשר לדעת אם היא חדשה.
- **נתיבים ב-`.env`** נקראים תמיד מתיקיית הפרויקט.
- **ניסיונות כניסה:** אחרי 5 סיסמאות שגויות ברצף, שם המשתמש ננעל ל-15 דקות מאותו מחשב.

**מה לא שונה:** איסוף מאתרים שתנאי השימוש שלהם אוסרים. זו החלטה מכוונת של המשתמש, וכתובה בגלוי.

**בדיקות:** 118 בדיקות אוטומטיות עוברות. בנוסף נבדקו בדפדפן דף "הטופס פג תוקף" ונעילת הכניסה.

## צעדים הבאים אפשריים

- **השלמה לפי דרישה:** כשיש מעט כתבות על נושא, לחפש עוד כמה באתרים ברגע השאלה. זה ייתן מידע עדכני יותר, אבל יאט את התשובה ויסבך את הקוד.
- **מדידה מלאה** של זמן ההפעלה הראשונה עם ארבעת האתרים.
- **נעילת כניסה שנשמרת במאגר,** כך שהפעלה מחדש לא תאפס אותה.
