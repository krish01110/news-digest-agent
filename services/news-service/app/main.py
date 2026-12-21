"""news-service: fetches live headlines for a topic from public RSS feeds."""
import logging

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from .rss import fetch_headlines

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = FastAPI(title="news-service", version="0.1.0")


class Headline(BaseModel):
    title: str
    source: str | None = None
    link: str
    published: str | None = None
    summary: str | None = None


@app.get("/health")
def health():
    return {"status": "ok", "service": "news-service"}


@app.get("/news", response_model=list[Headline])
def news(
    topic: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(10, ge=1, le=30),
):
    """Return cleaned, de-duplicated headlines. An empty list means no news found."""
    try:
        return fetch_headlines(topic, limit)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"RSS feed unavailable: {exc}") from exc
