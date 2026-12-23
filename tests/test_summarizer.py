"""Tests for the summarizer with a fake AI client, so they never call Gemini or use the quota."""
import json
import unittest

from google.genai import errors

from scrapers.kan import Article
from summarizer import SummaryError, Summarizer, build_prompt, parse_answer

ARTICLES = [
    Article(url="https://a/1/", title="כותרת ראשונה", published="2026-12-21", text="טקסט ראשון"),
    Article(url="https://a/2/", title="כותרת שנייה", text="טקסט שני"),
]


class FakeModels:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.error:
            raise self.error
        return type("Response", (), {"text": self.answer})()


class FakeClient:
    def __init__(self, **kwargs):
        self.models = FakeModels(**kwargs)


GOOD = json.dumps({"summary": "סיכום", "key_points": [
    {"text": "נקודה", "sources": [1, 2, 7]},  # 7 does not exist and must be dropped
    {"text": "", "sources": [1]},              # empty point must be dropped
]})


class TestSummarizer(unittest.TestCase):
    def test_prompt_contains_numbered_articles(self):
        prompt = build_prompt("פוליטיקה", ARTICLES)
        self.assertIn("[1] Title: כותרת ראשונה", prompt)
        self.assertIn("[2] Title: כותרת שנייה", prompt)
        self.assertIn("טקסט שני", prompt)

    def test_invalid_sources_and_empty_points_are_removed(self):
        result = parse_answer(GOOD, article_count=2)
        self.assertEqual(result, {"summary": "סיכום", "key_points": [{"text": "נקודה", "sources": [1, 2]}]})

    def test_summarize_sends_model_and_rules(self):
        client = FakeClient(answer=GOOD)
        result = Summarizer(api_key=None, model="test-model", client=client).summarize("פוליטיקה", ARTICLES)
        call = client.models.calls[0]
        self.assertEqual(call["model"], "test-model")
        self.assertIn("ONLY", call["config"].system_instruction)
        self.assertEqual(result["summary"], "סיכום")

    def test_bad_json_raises_summary_error(self):
        with self.assertRaises(SummaryError):
            Summarizer(None, "m", client=FakeClient(answer="not json")).summarize("x", ARTICLES)

    def test_quota_error_gives_friendly_message(self):
        error = errors.APIError(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})
        with self.assertRaises(SummaryError) as ctx:
            Summarizer(None, "m", client=FakeClient(error=error)).summarize("x", ARTICLES)
        self.assertIn("מכסת", str(ctx.exception))

    def test_network_error_gives_friendly_message(self):
        with self.assertRaises(SummaryError):
            Summarizer(None, "m", client=FakeClient(error=ConnectionError("down"))).summarize("x", ARTICLES)

    def test_missing_key_is_reported(self):
        with self.assertRaises(SummaryError):
            Summarizer(api_key="", model="m")


if __name__ == "__main__":
    unittest.main()
