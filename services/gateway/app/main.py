"""gateway: the single public entry point. Routes requests, caches responses, rate-limits, aggregates health."""
import asyncio
import hashlib
import json
import os
import time
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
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
# `or` because Docker Compose passes unset variables as empty strings.
LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").lower()
MODEL_PROVIDERS = {LLM_PROVIDER, (os.getenv("EMBEDDING_PROVIDER") or "gemini").lower()}
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
OPENAI_URL = "https://api.openai.com/v1"
OPENAI_BASE_URL = (os.getenv("OPENAI_BASE_URL") or OPENAI_URL).rstrip("/")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
API_KEYS = {name: (os.getenv(f"{name.upper()}_API_KEY") or "").strip() for name in ("gemini", "openai")}
PROVIDER_CHECK_SECONDS = 60  # reuse a successful check, so page refreshes don't call the provider each time
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "300"))
TRANSLATION_TTL = 24 * 3600  # the translation of a text does not go stale
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))  # per client IP; 0 turns it off

cache = Cache()
_cache = cache.memory  # in-process fallback store (also what the unit tests clear)


class DigestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100, examples=["electric vehicles"])


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=300, examples=["What is holding back EV adoption?"])
    topic: str | None = Field(None, max_length=100, examples=["electric vehicles"])


class TranslateRequest(BaseModel):
    texts: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=40)
    language: Literal["hi"] = "hi"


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

    return await _finish_digest(key, r.json(), started)


async def _finish_digest(key: str, data: dict, started: float) -> dict:
    data["latency_ms"] = round((time.perf_counter() - started) * 1000)
    # A headlines-only digest is a degraded result (e.g. rate limit): don't serve it again from cache.
    if data.get("digest") and data.get("grounded", True):
        await cache.set(key, data, CACHE_TTL)
    return {**data, "cached": False}


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@app.post("/api/digest/stream")
async def digest_stream(req: DigestRequest, request: Request):
    """The digest as Server-Sent Events: every agent step live, then the same result as /api/digest."""
    await enforce_rate_limit(request)
    topic = req.topic.strip()
    key = f"digest:{topic.lower()}"
    started = time.perf_counter()
    cached = await cache.get(key)

    async def relay() -> AsyncIterator[str]:
        if cached:
            latency = round((time.perf_counter() - started) * 1000)
            yield _sse({"type": "result", "data": {**cached, "cached": True, "latency_ms": latency}})
            return
        try:
            async with (
                httpx.AsyncClient(timeout=300) as client,
                client.stream("POST", f"{AGENT_URL}/digest/stream", json={"topic": topic}) as r,
            ):
                if r.status_code != 200:
                    await r.aread()
                    failure = _downstream_error(r)
                    yield _sse({"type": "error", "status": failure.status_code, "detail": failure.detail})
                    return
                async for line in r.aiter_lines():
                    if line.startswith(":"):
                        yield f"{line}\n\n"  # heartbeat
                    elif line.startswith("data:"):
                        event = json.loads(line[5:])
                        if event["type"] == "result":
                            event["data"] = await _finish_digest(key, event["data"], started)
                        yield _sse(event)
        except httpx.RequestError:
            yield _sse({"type": "error", "status": 503, "detail": "agent-service is unreachable"})

    # X-Accel-Buffering tells nginx to pass each event on at once instead of buffering the response.
    return StreamingResponse(relay(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/trending")
async def trending():
    """Hot topics to suggest, from today's top stories (news-service caches them)."""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{SERVICES['news-service']}/trending")
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="news-service is unreachable") from exc
    if r.status_code != 200:
        raise _downstream_error(r)
    return r.json()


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


@app.post("/api/translate")
async def translate(req: TranslateRequest, request: Request):
    """Translate digest text. Each text is cached on its own, so only new ones reach the model."""
    await enforce_rate_limit(request)
    keys = {t: f"translate:{req.language}:{hashlib.sha256(t.encode()).hexdigest()}" for t in req.texts}
    hits = await asyncio.gather(*(cache.get(key) for key in keys.values()))
    done = {text: hit["text"] for text, hit in zip(keys, hits) if hit}
    missing = [text for text in keys if text not in done]
    if missing:
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                r = await client.post(f"{SERVICES['summarizer-service']}/translate",
                                      json={"texts": missing, "language": req.language})
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail="summarizer-service is unreachable") from exc
        if r.status_code != 200:
            raise _downstream_error(r)
        fresh = {text: new for text, new in zip(missing, r.json()["texts"]) if new}
        await asyncio.gather(*(cache.set(keys[t], {"text": new}, TRANSLATION_TTL) for t, new in fresh.items()))
        done |= fresh
    return {"texts": [done.get(text) for text in req.texts]}


async def _check(client: httpx.AsyncClient, url: str, headers: dict | None = None) -> str:
    try:
        r = await client.get(url, headers=headers)
        return "up" if r.status_code == 200 else f"error {r.status_code}"
    except httpx.RequestError:
        return "down"


_provider_ok_until: dict[str, float] = {}


async def _check_provider(client: httpx.AsyncClient, name: str) -> str:
    """Is a hosted model API reachable and the key accepted? Listing models is free (no tokens used)."""
    key = API_KEYS[name]
    if not key and (name == "gemini" or OPENAI_BASE_URL == OPENAI_URL):
        return "no API key"
    if time.monotonic() < _provider_ok_until.get(name, 0):
        return "up"
    if name == "gemini":
        status = await _check(client, f"{GEMINI_URL}/models?pageSize=1", {"x-goog-api-key": key})
        rejected = {"error 400", "error 401", "error 403"}  # Google answers 400 to an invalid key
    else:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        status = await _check(client, f"{OPENAI_BASE_URL}/models", headers)
        rejected = {"error 401"}
    if status == "up":
        _provider_ok_until[name] = time.monotonic() + PROVIDER_CHECK_SECONDS
    return "invalid API key" if status in rejected else status


@app.get("/api/health")
async def health():
    """Health of the gateway, every downstream service, the cache and the model provider."""
    async with httpx.AsyncClient(timeout=5) as client:
        checks = {name: _check(client, f"{url}/health") for name, url in SERVICES.items()}
        for name in API_KEYS:
            if name in MODEL_PROVIDERS:
                checks[name] = _check_provider(client, name)
        if "ollama" in MODEL_PROVIDERS:
            checks["ollama"] = _check(client, f"{OLLAMA_BASE_URL}/api/tags")
        results = await asyncio.gather(*checks.values())
    statuses = dict(zip(checks, results))
    if cache.redis is not None:
        statuses["redis"] = "up" if await cache.ping() else "down"
    overall = "ok" if all(s == "up" for s in statuses.values()) else "degraded"
    return {"status": overall, "gateway": "up", "llm_provider": LLM_PROVIDER, "cache": cache.backend, "services": statuses}


@app.get("/health")
def self_health():
    return {"status": "ok", "service": "gateway"}
