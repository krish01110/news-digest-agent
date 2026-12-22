from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


class FakeLLM:
    """Stands in for the chat model: returns canned replies in order."""

    def __init__(self, replies):
        self.replies = list(replies)

    def __call__(self, *args, **kwargs):  # used as get_chat_model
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
    monkeypatch.setattr(sentiment, "BATCH", False)  # what the local Ollama provider does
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


BATCH_TEXTS = ["EVs reach record 31% share", "Automaker recalls 10,000 scooters", "Officials review charging rules"]


def label_all(sentiment, monkeypatch, replies):
    fake = FakeLLM(replies)
    monkeypatch.setattr(sentiment, "get_chat_model", fake)
    r = TestClient(sentiment.app).post("/sentiment", json={"texts": BATCH_TEXTS})
    assert r.status_code == 200
    return [(x["sentiment"], x["phrase"]) for x in r.json()["results"]], fake.replies


def test_hosted_models_label_all_sentences_in_one_call(sentiment, monkeypatch):
    reply = """```json
    {"results": [{"n": 3, "sentiment": "neutral", "phrase": "review charging rules"},
                 {"n": 1, "sentiment": "Positive", "phrase": "record 31% share"},
                 {"n": "2", "sentiment": "negative", "phrase": "recalls"}]}
    ```"""
    results, unused = label_all(sentiment, monkeypatch, [reply, "unused"])
    assert results == [("positive", "record 31% share"), ("negative", "recalls"), ("neutral", "review charging rules")]
    assert unused == ["unused"]


@pytest.mark.parametrize("batch_reply", [
    '{"results": [{"n": 1, "sentiment": "positive", "phrase": "record"}, {"n": 2, "sentiment": "angry"}, "junk"]}',
    '{"results": [{"n": 1, "sentiment": "positive", "phrase": "record"}]}',
])
def test_sentences_missing_from_the_batch_are_labelled_one_by_one(sentiment, monkeypatch, batch_reply):
    single = ['{"sentiment": "negative", "phrase": "recalls"}', '{"sentiment": "neutral", "phrase": "review"}']
    results, unused = label_all(sentiment, monkeypatch, [batch_reply, *single])
    assert [label for label, _ in results] == ["positive", "negative", "neutral"] and unused == []


def test_content_blocks_are_read_as_text(sentiment, monkeypatch):
    blocks = [{"type": "text", "text": '{"results": [' + ", ".join(
        f'{{"n": {n}, "sentiment": "positive", "phrase": "x"}}' for n in (1, 2, 3)) + "]}", "extras": {"signature": "abc"}}]
    results, _ = label_all(sentiment, monkeypatch, [blocks])
    assert [label for label, _ in results] == ["positive"] * 3
