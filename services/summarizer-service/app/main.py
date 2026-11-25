"""summarizer-service: turns a list of headlines into an N-bullet digest using the SLM."""
import os
import re

from fastapi import FastAPI, HTTPException
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field

app = FastAPI(title="summarizer-service", version="0.1.0")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("MODEL_NAME", "llama3.2:3b")

PROMPT = """You are a news editor. Using ONLY the headlines below about "{topic}", \
write exactly {n} short bullet points (one sentence each) that together summarize the news.
Do not invent facts that are not in the headlines.
Output only the bullets, one per line, each starting with "- ".

Headlines:
{headlines}"""

BULLET_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")


class SummarizeRequest(BaseModel):
    topic: str
    headlines: list[str] = Field(..., description="Headline titles to summarize")
    bullets: int = Field(5, ge=1, le=10)


class SummarizeResponse(BaseModel):
    topic: str
    bullets: list[str]


def parse_bullets(text: str, n: int, headlines: list[str]) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Prefer lines the model marked as bullets; this drops preambles like "Here you go:".
    marked = [line for line in lines if BULLET_PREFIX.match(line)]
    bullets = [BULLET_PREFIX.sub("", line).strip() for line in (marked or lines)]
    bullets = [b for b in bullets if len(b) > 3][:n]
    # If the model returned too few bullets, top up with raw headlines.
    for headline in headlines:
        if len(bullets) >= n:
            break
        if headline not in bullets:
            bullets.append(headline)
    return bullets


@app.get("/health")
def health():
    return {"status": "ok", "service": "summarizer-service", "model": MODEL_NAME}


@app.post("/summarize", response_model=SummarizeResponse)
def summarize(req: SummarizeRequest):
    if not req.headlines:
        raise HTTPException(status_code=422, detail="No headlines to summarize")

    numbered = "\n".join(f"{i}. {h}" for i, h in enumerate(req.headlines, 1))
    llm = ChatOllama(base_url=OLLAMA_BASE_URL, model=MODEL_NAME, temperature=0)
    try:
        output = llm.invoke(PROMPT.format(topic=req.topic, n=req.bullets, headlines=numbered)).content
    except Exception as exc:  # Ollama down, model not pulled, etc.
        raise HTTPException(status_code=503, detail=f"SLM unavailable: {exc}") from exc

    return {"topic": req.topic, "bullets": parse_bullets(output, req.bullets, req.headlines)}
