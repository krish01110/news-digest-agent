import asyncio

import httpx
from fastapi.testclient import TestClient

from test_gateway import DIGEST, mock_upstream

ASK = {"question": "q", "topic": "t", "answer": "A [1]", "citations": [{"n": 1, "title": "T", "source": "S", "link": "l"}],
       "passages": []}


def test_ask_is_proxied_and_cached(gateway, monkeypatch):
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=ASK))
    client = TestClient(gateway.app)
    body = {"question": "What  holds back EVs?", "topic": "EVs"}
    first = client.post("/api/ask", json=body).json()
    second = client.post("/api/ask", json={"question": "what holds back evs?", "topic": "evs"}).json()
    assert first["cached"] is False and second["cached"] is True and len(calls) == 1
    assert calls[0].endswith("/ask")


def test_ask_without_citations_is_not_cached(gateway, monkeypatch):
    calls = mock_upstream(monkeypatch, lambda req: httpx.Response(200, json={**ASK, "citations": []}))
    client = TestClient(gateway.app)
    for _ in range(2):
        client.post("/api/ask", json={"question": "anything?"})
    assert len(calls) == 2


def test_ask_passes_downstream_errors_through(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(503, json={"detail": "SLM unavailable"}))
    r = TestClient(gateway.app).post("/api/ask", json={"question": "anything?"})
    assert r.status_code == 503 and r.json()["detail"] == "SLM unavailable"


def test_rate_limit_returns_429_after_the_limit(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=DIGEST))
    monkeypatch.setattr(gateway, "RATE_LIMIT_PER_MINUTE", 3)
    gateway.cache.windows.clear()
    client = TestClient(gateway.app)
    codes = [client.post("/api/digest", json={"topic": f"topic {i}"}).status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    limited = client.post("/api/digest", json={"topic": "again"})
    assert limited.headers["retry-after"] == "60"


def test_rate_limit_is_per_client_ip(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=DIGEST))
    monkeypatch.setattr(gateway, "RATE_LIMIT_PER_MINUTE", 1)
    gateway.cache.windows.clear()
    client = TestClient(gateway.app)
    a = {"x-forwarded-for": "1.1.1.1"}
    b = {"x-forwarded-for": "2.2.2.2"}
    assert client.post("/api/digest", json={"topic": "one"}, headers=a).status_code == 200
    assert client.post("/api/digest", json={"topic": "two"}, headers=a).status_code == 429
    assert client.post("/api/digest", json={"topic": "three"}, headers=b).status_code == 200


def test_rate_limit_can_be_turned_off(gateway, monkeypatch):
    mock_upstream(monkeypatch, lambda req: httpx.Response(200, json=DIGEST))
    monkeypatch.setattr(gateway, "RATE_LIMIT_PER_MINUTE", 0)
    client = TestClient(gateway.app)
    assert all(client.post("/api/digest", json={"topic": f"t{i}"}).status_code == 200 for i in range(5))


def test_cache_falls_back_to_memory_when_redis_is_down(gateway):
    cache = gateway.Cache("redis://127.0.0.1:1/0")  # nothing listens here
    async def scenario():
        await cache.set("k", {"v": 1}, 60)
        return await cache.get("k"), await cache.hit("ip"), await cache.ping()
    value, count, ok = asyncio.run(scenario())
    assert value == {"v": 1} and count == 1 and ok is False
