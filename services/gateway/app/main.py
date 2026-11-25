"""gateway: the single public entry point. Routes requests, caches digests, aggregates health."""
import asyncio
import os
import time

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="News Digest API Gateway", version="0.1.0")

AGENT_URL = os.getenv("AGENT_SERVICE_URL", "http://localhost:8101")
SERVICES = {
    "agent-service": AGENT_URL,
    "news-service": os.getenv("NEWS_SERVICE_URL", "http://localhost:8102"),
    "summarizer-service": os.getenv("SUMMARIZER_SERVICE_URL", "http://localhost:8103"),
    "sentiment-service": os.getenv("SENTIMENT_SERVICE_URL", "http://localhost:8104"),
}
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "300"))

_cache: dict[str, tuple[float, dict]] = {}


class DigestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100, examples=["electric vehicles"])


@app.post("/api/digest")
async def digest(req: DigestRequest):
    """Build a 5-bullet news digest with sentiment for a topic."""
    topic = req.topic.strip()
    key = topic.lower()

    started = time.perf_counter()
    cached = _cache.get(key)
    if cached and time.time() - cached[0] < CACHE_TTL:
        latency = round((time.perf_counter() - started) * 1000)
        return {**cached[1], "cached": True, "latency_ms": latency}

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(f"{AGENT_URL}/digest", json={"topic": topic})
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="agent-service is unreachable") from exc

    if r.status_code != 200:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        raise HTTPException(status_code=r.status_code, detail=detail)

    data = r.json()
    data["latency_ms"] = round((time.perf_counter() - started) * 1000)
    if data.get("digest"):
        _cache[key] = (time.time(), data)
    return {**data, "cached": False}


async def _check(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url)
        return "up" if r.status_code == 200 else f"error {r.status_code}"
    except httpx.RequestError:
        return "down"


@app.get("/api/health")
async def health():
    """Health of the gateway and every downstream service (plus Ollama)."""
    targets = {name: f"{url}/health" for name, url in SERVICES.items()}
    targets["ollama"] = f"{OLLAMA_BASE_URL}/api/tags"
    async with httpx.AsyncClient(timeout=3) as client:
        results = await asyncio.gather(*(_check(client, url) for url in targets.values()))
    statuses = dict(zip(targets, results))
    overall = "ok" if all(s == "up" for s in statuses.values()) else "degraded"
    return {"status": overall, "gateway": "up", "services": statuses}


@app.get("/health")
def self_health():
    return {"status": "ok", "service": "gateway"}
