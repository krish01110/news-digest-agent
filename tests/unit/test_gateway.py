import httpx
from fastapi.testclient import TestClient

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
    assert body["services"]["ollama"] == "up"
