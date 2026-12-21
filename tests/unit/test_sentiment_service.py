from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


class FakeLLM:
    """Stands in for ChatOllama: returns canned replies in order."""

    def __init__(self, replies):
        self.replies = list(replies)

    def __call__(self, *args, **kwargs):  # used as the ChatOllama constructor
        return self

    def invoke(self, prompt):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(content=reply)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ('{"sentiment": "positive", "phrase": "record sales"}', {"sentiment": "positive", "phrase": "record sales"}),
        ('```json\n{"sentiment": "negative", "phrase": "x"}\n```', {"sentiment": "negative", "phrase": "x"}),
        ('Sure! {"sentiment": "neutral", "phrase": "y"} Hope that helps.', {"sentiment": "neutral", "phrase": "y"}),
        ("not json at all", {}),
        ('["positive"]', {}),
    ],
)
def test_parse_json(sentiment, raw, expected):
    assert sentiment.parse_json(raw) == expected


def test_grounded_phrase_keeps_phrase_found_in_sentence(sentiment):
    text = "EVs reach a Record Share of global car sales"
    assert sentiment.grounded_phrase('"record share."', text) == "Record Share"


def test_grounded_phrase_replaces_invented_phrase(sentiment):
    text = "Floods displace thousands across Assam after heavy rain"
    assert sentiment.grounded_phrase("terrible disaster", text) == "Floods displace thousands across Assam"
    assert sentiment.grounded_phrase("", text) == "Floods displace thousands across Assam"


def test_overall_label(sentiment):
    R = sentiment.SentimentResult
    mk = lambda *labels: [R(text="t", sentiment=l, phrase="p") for l in labels]
    assert sentiment.overall_label(mk("positive", "positive", "negative")) == "positive"
    assert sentiment.overall_label(mk("negative", "neutral")) == "negative"
    assert sentiment.overall_label(mk("positive", "negative", "neutral")) == "neutral"


def test_sentiment_endpoint_labels_every_text(sentiment, monkeypatch):
    fake = FakeLLM(
        [
            '{"sentiment": "positive", "phrase": "record 31% share"}',
            '{"sentiment": "Negative", "phrase": "recall"}',
            '{"sentiment": "angry", "phrase": "made up words"}',
        ]
    )
    monkeypatch.setattr(sentiment, "get_chat_model", fake)
    texts = [
        "EVs reach record 31% share of global sales",
        "Automaker announces recall of 10,000 scooters",
        "Government reviews EV charging rules",
    ]
    r = TestClient(sentiment.app).post("/sentiment", json={"texts": texts})
    assert r.status_code == 200
    body = r.json()
    assert [x["sentiment"] for x in body["results"]] == ["positive", "negative", "neutral"]
    assert [x["phrase"] for x in body["results"]] == ["record 31% share", "recall", "Government reviews EV charging rules"]
    assert body["overall"] == "neutral"


def test_sentiment_endpoint_returns_503_when_slm_is_down(sentiment, monkeypatch):
    monkeypatch.setattr(sentiment, "get_chat_model", FakeLLM([ConnectionError("Ollama not running")]))
    r = TestClient(sentiment.app).post("/sentiment", json={"texts": ["anything"]})
    assert r.status_code == 503
    assert r.json()["detail"].startswith("SLM unavailable")


def test_sentiment_endpoint_rejects_empty_input(sentiment):
    assert TestClient(sentiment.app).post("/sentiment", json={"texts": []}).status_code == 422
