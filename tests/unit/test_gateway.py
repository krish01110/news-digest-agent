import json

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import load_service

DIGEST = {
    "topic": "ISRO",
    "message": "ok",
    "mode": "agent",
    "overall_sentiment": "positive",
    "digest": [{"bullet": "b", "sentiment": "positive", "phrase": "p"}],
    "headlines": [],
    "steps": [],
}
NO_NEWS = {**DIGEST, "message": "I couldn't find any recent news", "digest": [], "overall_sentiment": None}


def mock_upstream(monkeypatch, handler):
    """Route the gateway's outgoing httpx.AsyncClient calls to `handler`."""
    real = httpx.AsyncClient
    calls = []

    def recording(request):
        calls.append(str(request.url))
        return handler(request)

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(recording), **kw)
    )
    return calls


def test_digest_is_cached_per_topic_case_insensitively(gateway, monkeypatch):
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=DIGEST))
    client = TestClient(gateway.app)

    first = client.post("/api/digest", json={"topic": "ISRO"}).json()
    second = client.post("/api/digest", json={"topic": "  isro "}).json()

    assert first["cached"] is False and second["cached"] is True
    assert len(calls) == 1
    assert isinstance(second["latency_ms"], int)


def test_no_news_result_is_not_cached(gateway, monkeypatch):
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=NO_NEWS))
    client = TestClient(gateway.app)
    for _ in range(2):
        assert client.post("/api/digest", json={"topic": "qwxzplk"}).json()["cached"] is False
    assert len(calls) == 2


def test_headlines_only_digest_is_not_cached(gateway, monkeypatch):
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json={**DIGEST, "grounded": False}))
    client = TestClient(gateway.app)
    for _ in range(2):
        assert client.post("/api/digest", json={"topic": "ISRO"}).json()["cached"] is False
    assert len(calls) == 2


def test_agent_errors_are_passed_through(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(503, json={"detail": "SLM unavailable: boom"}))
    r = TestClient(gateway.app).post("/api/digest", json={"topic": "ISRO"})
    assert r.status_code == 503
    assert r.json()["detail"] == "SLM unavailable: boom"


def test_unreachable_agent_returns_503(gateway, monkeypatch):
    def down(req):
        raise httpx.ConnectError("refused", request=req)

    mock_upstream(monkeypatch, down)
    r = TestClient(gateway.app).post("/api/digest", json={"topic": "ISRO"})
    assert r.status_code == 503
    assert r.json()["detail"] == "agent-service is unreachable"


def test_topic_validation(gateway):
    client = TestClient(gateway.app)
    assert client.post("/api/digest", json={"topic": "a"}).status_code == 422
    assert client.post("/api/digest", json={}).status_code == 422


def test_health_reports_each_service(gateway, monkeypatch):
    def handler(req):
        if req.url.port == 8104:
            raise httpx.ConnectError("refused", request=req)
        return httpx.Response(200, json={"status": "ok"})

    mock_upstream(monkeypatch, handler)
    body = TestClient(gateway.app).get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["services"]["sentiment-service"] == "down"
    assert body["services"]["news-service"] == "up"
    assert body["services"]["gemini"] == "no API key"
    assert "ollama" not in body["services"]


def provider_health(monkeypatch, name, status_code):
    """/api/health, asked twice, with the provider's API answering `status_code`."""
    monkeypatch.setenv("LLM_PROVIDER", name)
    monkeypatch.setenv("EMBEDDING_PROVIDER", name)
    monkeypatch.setenv(f"{name.upper()}_API_KEY", "test-key")
    gateway = load_service("gateway")
    calls = []

    def handler(req):
        if req.url.host != "localhost":
            calls.append(req)
            return httpx.Response(status_code, json={})
        return httpx.Response(200, json={"status": "ok"})

    mock_upstream(monkeypatch, handler)
    client = TestClient(gateway.app)
    return [client.get("/api/health").json()["services"][name] for _ in range(2)], calls


@pytest.mark.parametrize("name, url, header, value", [
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", "x-goog-api-key", "test-key"),
    ("openai", "https://api.openai.com/v1/models", "authorization", "Bearer test-key"),
])
def test_health_checks_the_provider_key_and_reuses_a_good_result(monkeypatch, name, url, header, value):
    states, calls = provider_health(monkeypatch, name, 200)
    assert states == ["up", "up"] and len(calls) == 1
    assert str(calls[0].url) == url and calls[0].headers[header] == value


@pytest.mark.parametrize("name, status_code", [("gemini", 400), ("openai", 401)])
def test_health_reports_a_rejected_key(monkeypatch, name, status_code):
    states, calls = provider_health(monkeypatch, name, status_code)
    assert states == ["invalid API key"] * 2 and len(calls) == 2


def test_health_checks_ollama_only_when_it_is_used(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    gateway = load_service("gateway")
    mock_upstream(monkeypatch, lambda req: httpx.Response(200, json={"status": "ok"}))
    services = TestClient(gateway.app).get("/api/health").json()["services"]
    assert services["ollama"] == "up" and "gemini" not in services


def stream(gateway, topic="ISRO"):
    r = TestClient(gateway.app).post("/api/digest/stream", json={"topic": topic})
    assert r.status_code == 200 and r.headers["x-accel-buffering"] == "no"
    return [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]


def test_stream_relays_steps_and_shares_the_cache_with_the_plain_endpoint(gateway, monkeypatch):
    step = {"type": "step_started", "tool": "fetch_news", "called_by": "agent"}
    body = f": still working\n\ndata: {json.dumps(step)}\n\ndata: {json.dumps({'type': 'result', 'data': DIGEST})}\n\n"
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, text=body))

    first = stream(gateway)
    assert first[0] == step
    assert first[1]["data"]["cached"] is False and isinstance(first[1]["data"]["latency_ms"], int)

    second = stream(gateway, " isro ")
    assert [e["type"] for e in second] == ["result"] and second[0]["data"]["cached"] is True
    assert TestClient(gateway.app).post("/api/digest", json={"topic": "ISRO"}).json()["cached"] is True
    assert len(calls) == 1 and calls[0].endswith("/digest/stream")


def test_stream_reports_agent_problems_as_error_events(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(503, json={"detail": "SLM unavailable: boom"}))
    assert stream(gateway) == [{"type": "error", "status": 503, "detail": "SLM unavailable: boom"}]


def test_stream_reports_an_unreachable_agent(gateway, monkeypatch):
    def down(req):
        raise httpx.ConnectError("refused", request=req)

    mock_upstream(monkeypatch, down)
    assert stream(gateway) == [{"type": "error", "status": 503, "detail": "agent-service is unreachable"}]


def test_trending_topics_come_from_the_news_service(gateway, monkeypatch):
    topics = [{"topic": "Supreme Court", "headline": "h"}]
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=topics))
    assert TestClient(gateway.app).get("/api/trending").json() == topics
    assert calls[0].endswith("/trending")


def test_trending_passes_on_a_feed_outage(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(502, json={"detail": "RSS feed unavailable"}))
    assert TestClient(gateway.app).get("/api/trending").status_code == 502


def test_translate_sends_only_new_texts_to_the_model(gateway, monkeypatch):
    sent = []

    def upstream(req):
        texts = json.loads(req.content)["texts"]
        sent.append(texts)
        return httpx.Response(200, json={"texts": [None if t == "bad" else f"hi:{t}" for t in texts]})

    mock_upstream(monkeypatch, upstream)
    client = TestClient(gateway.app)
    assert client.post("/api/translate", json={"texts": ["a", "b", "a"]}).json() == {"texts": ["hi:a", "hi:b", "hi:a"]}
    assert client.post("/api/translate", json={"texts": ["b", "c", "bad"]}).json() == {"texts": ["hi:b", "hi:c", None]}
    assert client.post("/api/translate", json={"texts": ["bad"]}).json() == {"texts": [None]}
    assert sent == [["a", "b"], ["c", "bad"], ["bad"]]


def test_translate_passes_on_a_model_failure(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(503, json={"detail": "SLM unavailable"}))
    r = TestClient(gateway.app).post("/api/translate", json={"texts": ["a"]})
    assert r.status_code == 503 and r.json()["detail"] == "SLM unavailable"
