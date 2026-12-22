"""agent-service: runs the ReAct agent that orchestrates the other microservices."""
import json
import logging
import queue
import threading
from collections.abc import Iterator

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .agent import MODEL_NAME, run_digest
from .llm import LLMConfigError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

log = logging.getLogger("agent.api")
HEARTBEAT_SECONDS = 15  # keeps proxies from closing a quiet stream

app = FastAPI(title="agent-service", version="0.1.0")


class DigestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100)


class Citation(BaseModel):
    n: int
    title: str | None = None
    source: str | None = None
    link: str | None = None


class DigestItem(BaseModel):
    bullet: str
    sentiment: str
    phrase: str
    citations: list[Citation] = []


class PassageOut(BaseModel):
    n: int
    title: str | None = None
    source: str | None = None
    link: str | None = None
    content_type: str | None = None
    score: float | None = None
    text: str


class Headline(BaseModel):
    title: str
    source: str | None = None
    link: str
    published: str | None = None
    summary: str | None = None


class Step(BaseModel):
    tool: str
    called_by: str
    detail: str
    started_ms: int | None = None  # offset from the start of the run
    ms: int | None = None


class DigestResponse(BaseModel):
    topic: str
    message: str
    mode: str
    overall_sentiment: str | None
    digest: list[DigestItem]
    grounded: bool = False
    passages: list[PassageOut] = []
    headlines: list[Headline]
    steps: list[Step]


@app.get("/health")
def health():
    return {"status": "ok", "service": "agent-service", "model": MODEL_NAME}


def _failure(exc: Exception) -> HTTPException:
    """The HTTP error a failed run should produce."""
    if isinstance(exc, LLMConfigError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, httpx.HTTPStatusError):
        # Pass on the downstream service's own message (e.g. "SLM unavailable: ...").
        service = exc.request.url.path.strip("/") or str(exc.request.url)
        try:
            reason = exc.response.json().get("detail", exc.response.text)
        except ValueError:
            reason = exc.response.text
        return HTTPException(status_code=503, detail=f"{reason} (from /{service})")
    if isinstance(exc, httpx.HTTPError):
        return HTTPException(status_code=503, detail=f"A downstream service is unreachable: {exc}")
    log.error("digest failed", exc_info=exc)
    return HTTPException(status_code=500, detail="The digest could not be built")


@app.post("/digest", response_model=DigestResponse)
def digest(req: DigestRequest):
    try:
        return run_digest(req.topic.strip())
    except (LLMConfigError, httpx.HTTPError) as exc:
        raise _failure(exc) from exc


@app.post("/digest/stream")
def digest_stream(req: DigestRequest):
    """The same digest as Server-Sent Events: each step as it starts and finishes, then the result."""
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            result = run_digest(req.topic.strip(), emit=events.put)
            events.put({"type": "result", "data": DigestResponse(**result).model_dump()})
        except Exception as exc:
            failure = _failure(exc)
            events.put({"type": "error", "status": failure.status_code, "detail": failure.detail})
        finally:
            events.put(None)

    def stream() -> Iterator[str]:
        threading.Thread(target=work, daemon=True).start()
        while True:
            try:
                event = events.get(timeout=HEARTBEAT_SECONDS)
            except queue.Empty:
                yield ": still working\n\n"
                continue
            if event is None:
                return
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
