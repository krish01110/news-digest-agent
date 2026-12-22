"""agent-service: runs the ReAct agent that orchestrates the other microservices."""
import logging

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import MODEL_NAME, run_digest
from .llm import LLMConfigError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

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


@app.post("/digest", response_model=DigestResponse)
def digest(req: DigestRequest):
    try:
        return run_digest(req.topic.strip())
    except LLMConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        # Pass on the downstream service's own message (e.g. "SLM unavailable: ...").
        service = exc.request.url.path.strip("/") or str(exc.request.url)
        try:
            reason = exc.response.json().get("detail", exc.response.text)
        except ValueError:
            reason = exc.response.text
        raise HTTPException(status_code=503, detail=f"{reason} (from /{service})") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"A downstream service is unreachable: {exc}") from exc
