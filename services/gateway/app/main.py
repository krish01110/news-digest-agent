"""gateway: the single public entry point. Routes requests, caches responses, rate-limits, aggregates health."""
import asyncio
import os
import time

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from .cache import Cache

app = FastAPI(title="News Digest API Gateway", version="0.2.0")

AGENT_URL = os.getenv("AGENT_SERVICE_URL", "http://localhost:8101")
RAG_URL = os.getenv("RAG_SERVICE_URL", "http://localhost:8106")
SERVICES = {
    "agent-service": AGENT_URL,
    "news-service": os.getenv("NEWS_SERVICE_URL", "http://localhost:8102"),
    "summarizer-service": os.getenv("SUMMARIZER_SERVICE_URL", "http://localhost:8103"),
    "sentiment-service": os.getenv("SENTIMENT_SERVICE_URL", "http://localhost:8104"),
    "rag-service": RAG_URL,
}
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "300"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))  # per client IP; 0 turns it off

cache = Cache()
_cache = cache.memory  # in-process fallback store (also what the unit tests clear)


class DigestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100, examples=["electric vehicles"])


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=300, examples=["What is holding back EV adoption?"])
    topic: str | None = Field(None, max_length=100, examples=["electric vehicles"])


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(request: Request) -> None:
    if RATE_LIMIT_PER_MINUTE <= 0:
        return
    if await cache.hit(client_ip(request)) > RATE_LIMIT_PER_MINUTE:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded ({RATE_LIMIT_PER_MINUTE} requests/minute). Try again shortly.",
            headers={"Retry-After": "60"},
        )


def _downstream_error(r: httpx.Response) -> HTTPException:
    try:
        detail = r.json().get("detail", r.text)
    except ValueError:
        detail = r.text
    return HTTPException(status_code=r.status_code, detail=detail)


@app.post("/api/digest")
async def digest(req: DigestRequest, request: Request):
    """Build a 5-bullet news digest with sentiment and citations for a topic."""
    await enforce_rate_limit(request)
    topic = req.topic.strip()
    key = f"digest:{topic.lower()}"

    started = time.perf_counter()
    cached = await cache.get(key)
    if cached:
        latency = round((time.perf_counter() - started) * 1000)
        return {**cached, "cached": True, "latency_ms": latency}

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(f"{AGENT_URL}/digest", json={"topic": topic})
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="agent-service is unreachable") from exc

    if r.status_code != 200:
        raise _downstream_error(r)

    data = r.json()
    data["latency_ms"] = round((time.perf_counter() - started) * 1000)
    if data.get("digest"):
        await cache.set(key, data, CACHE_TTL)
    return {**data, "cached": False}


@app.post("/api/ask")
async def ask(req: AskRequest, request: Request):
    """Answer a question from the indexed news (RAG), with citations to the source articles."""
    await enforce_rate_limit(request)
    question = " ".join(req.question.split())
    topic = req.topic.strip() if req.topic else None
    key = f"ask:{(topic or '').lower()}:{question.lower()}"

    started = time.perf_counter()
    cached = await cache.get(key)
    if cached:
        return {**cached, "cached": True, "latency_ms": round((time.perf_counter() - started) * 1000)}

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(f"{RAG_URL}/ask", json={"question": question, "topic": topic})
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="rag-service is unreachable") from exc
    if r.status_code != 200:
        raise _downstream_error(r)

    data = r.json()
    data["latency_ms"] = round((time.perf_counter() - started) * 1000)
    if data.get("citations"):
        await cache.set(key, data, CACHE_TTL)
    return {**data, "cached": False}


async def _check(client: httpx.AsyncClient, url: str) -> str:
    try:
        r = await client.get(url)
        return "up" if r.status_code == 200 else f"error {r.status_code}"
    except httpx.RequestError:
        return "down"


@app.get("/api/health")
async def health():
    """Health of the gateway, every downstream service, the cache and (for Ollama) the model server."""
    targets = {name: f"{url}/health" for name, url in SERVICES.items()}
    if LLM_PROVIDER == "ollama":
        targets["ollama"] = f"{OLLAMA_BASE_URL}/api/tags"
    async with httpx.AsyncClient(timeout=3) as client:
        results = await asyncio.gather(*(_check(client, url) for url in targets.values()))
    statuses = dict(zip(targets, results))
    if cache.redis is not None:
        statuses["redis"] = "up" if await cache.ping() else "down"
    overall = "ok" if all(s == "up" for s in statuses.values()) else "degraded"
    return {"status": overall, "gateway": "up", "llm_provider": LLM_PROVIDER, "cache": cache.backend, "services": statuses}


@app.get("/health")
def self_health():
    return {"status": "ok", "service": "gateway"}
