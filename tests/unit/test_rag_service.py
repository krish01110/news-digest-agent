import sys
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

HEADLINES = [
    {"title": "Honda India chief says battery costs hold back EV adoption", "source": "Telegraph",
     "link": "https://a.example/ev-adoption", "published": None, "summary": "Resale value and charging worries remain."},
    {"title": "Hyundai to debut new electric SUV in January", "source": "Gaadiwaadi",
     "link": "https://b.example/hyundai-suv", "published": None, "summary": None},
    {"title": "Government extends subsidy for solar rooftop panels", "source": "Mint",
     "link": "https://c.example/solar", "published": None, "summary": "Households get a bigger rebate."},
]
ARTICLE = (
    "Vehicle ownership concerns such as resale value, battery replacement and charging infrastructure "
    "remain key hurdles to faster electric vehicle adoption in India. " * 6
)


@pytest.fixture
def pipeline(rag, monkeypatch):
    pl = rag.pipeline
    monkeypatch.setattr(pl.httpx, "get", lambda *a, **k: httpx.Response(
        200, json=HEADLINES, request=httpx.Request("GET", "http://news")))
    # only the first article has extractable full text; the rest fall back to snippets
    monkeypatch.setattr(pl, "fetch_article_text", lambda link: ARTICLE if "ev-adoption" in link else None)
    return pl


def test_ingest_stores_full_text_and_snippets(pipeline):
    result = pipeline.ingest("Electric Vehicles")
    assert result["topic"] == "electric vehicles"
    assert result["new_documents"] == 3
    assert result["full_text_documents"] == 1 and result["snippet_documents"] == 2
    assert result["chunks_stored"] >= 3


def test_ingest_is_idempotent(pipeline):
    first = pipeline.ingest("electric vehicles")
    second = pipeline.ingest("electric vehicles")
    assert second["new_documents"] == 0 and second["chunks_stored"] == 0
    assert pipeline.get_store().count("electric vehicles") == first["chunks_stored"]


def test_search_returns_relevant_chunk_first_and_marks_content_type(pipeline):
    pipeline.ingest("electric vehicles")
    hits = pipeline.retrieve("battery resale value charging worries", topic="electric vehicles", k=3)
    assert hits[0]["link"] == "https://a.example/ev-adoption"
    assert hits[0]["content_type"] == "full_text"
    assert {h["content_type"] for h in hits} <= {"full_text", "snippet"}


def test_search_caps_chunks_per_document(pipeline):
    pipeline.ingest("electric vehicles")
    hits = pipeline.retrieve("electric vehicle adoption", topic="electric vehicles", k=10)
    per_link = [h["link"] for h in hits]
    assert all(per_link.count(link) <= 2 for link in set(per_link))


def test_search_is_scoped_to_topic(pipeline):
    pipeline.ingest("electric vehicles")
    assert pipeline.retrieve("battery", topic="cricket") == []


def test_ask_answers_with_citations_and_ignores_invalid_ones(pipeline, monkeypatch):
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(content="Resale value and charging worries [1] hold back adoption [99].")))
    out = pipeline.answer_question("What holds back EV adoption?", topic="electric vehicles")
    assert out["answer"].startswith("Resale value")
    assert [c["n"] for c in out["citations"]] == [1]
    assert out["citations"][0]["link"] == out["passages"][0]["link"]


def test_ask_indexes_the_topic_on_first_question(pipeline, monkeypatch):
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(content="Answer [1].")))
    out = pipeline.answer_question("battery costs?", topic="electric vehicles")
    assert out["passages"] and pipeline.get_store().count("electric vehicles") > 0


def test_ask_without_indexed_news_says_so(rag, monkeypatch):
    out = rag.pipeline.answer_question("anything?")
    assert out["citations"] == [] and "don't have any indexed news" in out["answer"]


def test_endpoints_and_health(rag, pipeline, monkeypatch):
    client = TestClient(rag.app)
    assert client.get("/health").json()["vector_store"] == "up"
    assert client.post("/ingest", json={"topic": "electric vehicles"}).json()["new_documents"] == 3
    results = client.post("/search", json={"query": "battery costs", "topic": "electric vehicles"}).json()["results"]
    assert results and "text" in results[0]
    assert client.get("/stats").json()["chunks"] > 0


def test_ingest_reports_503_when_news_service_is_down(rag, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(rag.pipeline.httpx, "get", boom)
    r = TestClient(rag.app).post("/ingest", json={"topic": "electric vehicles"})
    assert r.status_code == 503 and "news-service unavailable" in r.json()["detail"]


def test_safe_url_guard_blocks_private_addresses(rag):
    extract = sys.modules["app.extract"]
    assert not extract.is_public_url("http://127.0.0.1/admin")
    assert not extract.is_public_url("http://localhost:6333/collections")
    assert not extract.is_public_url("file:///etc/passwd")
    assert extract.resolve_link("http://www.bing.com/news/apiclick.aspx?x=1&url=https%3A%2F%2Fexample.com%2Fa") == "https://example.com/a"


def test_answer_without_markers_is_attributed_by_word_overlap(pipeline, monkeypatch):
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(invoke=lambda prompt: SimpleNamespace(
        content="Resale value and charging worries hold back battery adoption. Cricket is popular.")))
    out = pipeline.answer_question("What holds back EVs?", topic="electric vehicles")
    first, second = out["answer"].split(". ", 1)
    assert "[" in first and "[" not in second  # the unrelated sentence stays uncited
    assert out["citation_method"] == "overlap" and out["citations"]


def test_dont_know_answers_are_never_given_citations(pipeline, monkeypatch):
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(invoke=lambda prompt: SimpleNamespace(
        content="I don't know based on the indexed news.")))
    out = pipeline.answer_question("Who won the match?", topic="electric vehicles")
    assert out["citations"] == [] and out["answer"].endswith("indexed news.")


def test_marker_only_answer_is_retried_then_replaced_by_an_extractive_answer(pipeline, monkeypatch):
    replies = iter(["[1][2]", "[1]"])
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(content=next(replies))))
    out = pipeline.answer_question("What worries hold back EV adoption?", topic="electric vehicles")
    assert out["citation_method"] == "extractive"
    assert "hold back" in out["answer"].lower() and out["answer"].rstrip().endswith("]")
    assert out["citations"] and out["citations"][0]["link"].startswith("https://")


def test_marker_only_answer_succeeds_on_retry(pipeline, monkeypatch):
    replies = iter(["[3]", "Charging worries hold back battery adoption [1]."])
    monkeypatch.setattr(pipeline, "get_chat_model", lambda: SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(content=next(replies))))
    out = pipeline.answer_question("What holds back EVs?", topic="electric vehicles")
    assert out["citation_method"] == "model" and out["answer"].startswith("Charging")
