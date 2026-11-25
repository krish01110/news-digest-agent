"""agent-service: runs the ReAct agent that orchestrates the other microservices."""
import logging

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import MODEL_NAME, run_digest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = FastAPI(title="agent-service", version="0.1.0")


class DigestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100)


class DigestItem(BaseModel):
    bullet: str
    sentiment: str
    phrase: str


class Headline(BaseModel):
    title: str
    source: str | None = None
    link: str
    published: str | None = None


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
    headlines: list[Headline]
    steps: list[Step]


@app.get("/health")
def health():
    return {"status": "ok", "service": "agent-service", "model": MODEL_NAME}


@app.post("/digest", response_model=DigestResponse)
def digest(req: DigestRequest):
    try:
        return run_digest(req.topic.strip())
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"A downstream service failed: {exc}") from exc
