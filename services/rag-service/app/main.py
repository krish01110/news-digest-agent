"""rag-service: indexes news into a vector database and answers questions with citations."""
import logging

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import pipeline
from .embeddings import MODEL as EMBEDDING_MODEL
from .embeddings import PROVIDER as EMBEDDING_PROVIDER
from .llm import safe_error

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = FastAPI(title="rag-service", version="0.1.0")


class IngestRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=100)
    limit: int = Field(10, ge=1, le=30)


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=300)
    topic: str | None = Field(None, max_length=100)
    k: int = Field(6, ge=1, le=20)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=300)
    topic: str | None = Field(None, max_length=100)
    k: int = Field(6, ge=1, le=20)


@app.get("/health")
def health():
    if not pipeline.get_store().ping():
        raise HTTPException(status_code=503, detail="vector database unreachable")
    return {
        "status": "ok",
        "service": "rag-service",
        "vector_store": "up",
        "embeddings": f"{EMBEDDING_PROVIDER}:{EMBEDDING_MODEL}",
    }


def _upstream_error(exc: Exception, what: str) -> HTTPException:
    return HTTPException(status_code=503, detail=f"{what}: {safe_error(exc)}")


@app.post("/ingest")
def ingest(req: IngestRequest):
    """Fetch, chunk, embed and store the news for a topic (safe to call repeatedly)."""
    try:
        return pipeline.ingest(req.topic, req.limit)
    except httpx.HTTPError as exc:
        raise _upstream_error(exc, "news-service unavailable") from exc
    except Exception as exc:  # embedding model down, Qdrant down...
        raise _upstream_error(exc, "ingestion failed") from exc


@app.post("/search")
def search(req: SearchRequest):
    """Top-k most similar chunks (optionally restricted to one topic)."""
    try:
        return {"query": req.query, "topic": req.topic, "results": pipeline.retrieve(req.query, req.topic, req.k)}
    except Exception as exc:
        raise _upstream_error(exc, "retrieval failed") from exc


@app.post("/ask")
def ask(req: AskRequest):
    """Retrieval-augmented answer with [n] citations to the source articles."""
    try:
        return pipeline.answer_question(req.question, req.topic, req.k)
    except Exception as exc:
        raise _upstream_error(exc, "SLM or vector store unavailable") from exc


@app.get("/stats")
def stats():
    store = pipeline.get_store()
    return {"chunks": store.count(), "embeddings": f"{EMBEDDING_PROVIDER}:{EMBEDDING_MODEL}"}
