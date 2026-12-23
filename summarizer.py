"""AI summary: sends the scraped articles to Google Gemini and gets back a short summary.

The model is told to use ONLY the articles we send, and to point to the article numbers it used.
We then check its answer: source numbers that do not match a real article are removed.
"""
import json

from google import genai
from google.genai import errors, types

MAX_CHARS_PER_ARTICLE = 6000  # keeps requests small enough for the free tier

SYSTEM_INSTRUCTION = """You summarize Hebrew news articles for a busy reader.

Rules:
- Use ONLY the information in the articles provided below. Do not add facts, background or
  opinions from your own knowledge, even if you know them.
- If the articles do not really cover the topic, say so in the summary instead of guessing.
- Write in Hebrew, in neutral and simple language.
- Every key point must list the numbers of the articles it is based on.

Answer with JSON only, in this exact shape:
{"summary": "2-4 sentences overview",
 "key_points": [{"text": "one point", "sources": [1, 2]}]}
Give 3 to 6 key points."""


class SummaryError(Exception):
    """The AI service could not produce a summary. The message (in Hebrew) is safe to show to users."""


def build_prompt(topic, articles):
    parts = [f"Topic searched by the user: {topic}", "", "Articles:"]
    for number, article in enumerate(articles, start=1):
        text = article.text[:MAX_CHARS_PER_ARTICLE]
        parts.append(
            f"\n[{number}] Title: {article.title}\nPublished: {article.published or 'unknown'}\n"
            f"Text:\n{text}"
        )
    return "\n".join(parts)


def parse_answer(raw, article_count):
    """Turn the model's JSON text into a clean dict, dropping invalid source numbers."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise SummaryError("שירות ה-AI החזיר תשובה שלא הצלחנו לקרוא. נסו שוב.") from exc

    summary = str(data.get("summary", "")).strip()
    points = []
    for point in data.get("key_points", []) or []:
        if not isinstance(point, dict) or not str(point.get("text", "")).strip():
            continue
        sources = sorted({int(s) for s in point.get("sources", []) if str(s).isdigit()
                          and 1 <= int(s) <= article_count})
        points.append({"text": str(point["text"]).strip(), "sources": sources})

    if not summary:
        raise SummaryError("שירות ה-AI החזיר סיכום ריק. נסו שוב.")
    return {"summary": summary, "key_points": points}


class Summarizer:
    def __init__(self, api_key, model, client=None):
        if not api_key and client is None:
            raise SummaryError("שירות ה-AI לא מוגדר: חסר GEMINI_API_KEY בקובץ .env.")
        self.model = model
        self.client = client or genai.Client(api_key=api_key)

    def summarize(self, topic, articles):
        if not articles:
            raise ValueError("summarize() needs at least one article")
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.2,  # low = stick closely to the text, less "creativity"
            response_mime_type="application/json",
        )
        try:
            response = self.client.models.generate_content(
                model=self.model, contents=build_prompt(topic, articles), config=config
            )
        except errors.APIError as exc:
            raise SummaryError(friendly_message(exc)) from exc
        except Exception as exc:  # network problems and anything unexpected
            raise SummaryError("לא הצלחנו להתחבר לשירות ה-AI. נסו שוב מאוחר יותר.") from exc
        return parse_answer(getattr(response, "text", None), len(articles))


if __name__ == "__main__":
    # Manual check of the API key and model:  .venv\Scripts\python.exe summarizer.py
    import sys

    import config
    from scrapers.kan import Article

    sys.stdout.reconfigure(encoding="utf-8")
    sample = [Article(url="https://example/1/", title="בדיקה",
                      text="עיריית תל אביב הודיעה היום על פתיחת שלושה גנים ציבוריים חדשים בדרום העיר.")]
    try:
        print(Summarizer(config.GEMINI_API_KEY, config.GEMINI_MODEL).summarize("עירוני", sample))
    except SummaryError as exc:
        print("AI ERROR:", exc)
        sys.exit(1)


def friendly_message(exc):
    code = getattr(exc, "code", None)
    if code == 429:
        return "נגמרה מכסת השימוש החינמית של שירות ה-AI. נסו שוב בעוד זמן מה."
    if code in (400, 401, 403) and "key" in str(exc).lower():
        return "שירות ה-AI דחה את המפתח. בדקו את GEMINI_API_KEY בקובץ .env."
    if code == 404:
        return "שם מודל ה-AI לא נמצא. בדקו את GEMINI_MODEL בקובץ .env."
    return "שירות ה-AI לא הצליח ליצור סיכום. נסו שוב מאוחר יותר."
