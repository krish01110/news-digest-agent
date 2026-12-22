"""summarizer-service: turns retrieved passages (or plain headlines) into an N-bullet digest.

With RAG passages the model must base every bullet on them and the response says which
passage each bullet came from, so the UI can show citations.
"""
import re
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .llm import MODEL_NAME, get_chat_model, reply_text, safe_error, with_rate_limit_retry
from .translate import build_prompt, parse_reply

app = FastAPI(title="summarizer-service", version="0.2.0")

HEADLINES_PROMPT = """You are a news editor. Using ONLY the headlines below about "{topic}", \
write exactly {n} short bullet points (one sentence each) that together summarize the news.
Do not invent facts that are not in the headlines.
Output only the bullets, one per line, each starting with "- ".

Headlines:
{headlines}"""

RAG_PROMPT = """You are a news editor. Using ONLY the numbered passages below about "{topic}", \
write exactly {n} short bullet points (one sentence each) that together summarize the news.
End each bullet with the number of the passage it is based on, like [2].
Do not invent facts that are not in the passages.
Output only the bullets, one per line, each starting with "- ".

Passages:
{passages}"""

BULLET_PREFIX = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*")
CITATION_RE = re.compile(r"\s*\[(\d+)\]")
WORD_RE = re.compile(r"[^\W_]+")
STOPWORDS = {"a", "an", "and", "the", "of", "on", "in", "at", "to", "for", "from", "with", "by", "as",
             "is", "are", "was", "were", "be", "its", "it", "this", "that", "after", "over", "into"}
MIN_OVERLAP_WORDS = 2


class Passage(BaseModel):
    text: str
    title: str | None = None
    source: str | None = None
    link: str | None = None


class SummarizeRequest(BaseModel):
    topic: str
    headlines: list[str] = Field(default_factory=list, description="Headline titles (used when no passages)")
    passages: list[Passage] = Field(default_factory=list, description="Retrieved RAG passages")
    bullets: int = Field(5, ge=1, le=10)


class SummarizeResponse(BaseModel):
    topic: str
    bullets: list[str]
    citations: list[list[int]] = Field(description="1-based passage numbers behind each bullet")
    grounded: bool = Field(description="True when the digest was written from retrieved passages")


class TranslateRequest(BaseModel):
    texts: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=40)
    language: Literal["hi"] = "hi"


class TranslateResponse(BaseModel):
    texts: list[str | None] = Field(description="Translations in order; null where one could not be trusted")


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


def _words(text: str) -> set[str]:
    return {w.lower() for w in WORD_RE.findall(text)} - STOPWORDS


def attribute(bullet: str, passages: list[Passage]) -> list[int]:
    """Fallback attribution: the passage sharing the most content words with the bullet."""
    words = _words(bullet)
    best, best_overlap = 0, 0
    for i, passage in enumerate(passages, 1):
        overlap = len(words & _words(passage.text))
        if overlap > best_overlap:
            best, best_overlap = i, overlap
    return [best] if best_overlap >= MIN_OVERLAP_WORDS else []


def tidy(text: str) -> str:
    """Clean up punctuation left behind by removing [n] markers ("faster, [1]." -> "faster.")."""
    text = re.sub(r"\s+([.,;:!?])", r"\1", text).strip()
    text = re.sub(r"[,;:]+(?=[.!?]?$)", "", text).strip()
    return text if not text or text[-1] in ".!?" else text + "."


def split_citations(raw_bullets: list[str], passages: list[Passage]) -> tuple[list[str], list[list[int]]]:
    """Strip [n] markers from bullets; keep valid numbers, else attribute by word overlap."""
    bullets, citations = [], []
    for raw in raw_bullets:
        numbers = []
        for n in (int(m) for m in CITATION_RE.findall(raw)):
            if 1 <= n <= len(passages) and n not in numbers:
                numbers.append(n)
        clean = tidy(CITATION_RE.sub("", raw))
        bullets.append(clean)
        citations.append(numbers or attribute(clean, passages))
    return bullets, citations


@app.get("/health")
def health():
    return {"status": "ok", "service": "summarizer-service", "model": MODEL_NAME}


@app.post("/summarize", response_model=SummarizeResponse)
def summarize(req: SummarizeRequest):
    if not req.passages and not req.headlines:
        raise HTTPException(status_code=422, detail="No headlines or passages to summarize")

    if req.passages:
        context = "\n\n".join(
            f"[{i}] ({p.source or 'unknown source'}) {p.text}" for i, p in enumerate(req.passages, 1)
        )
        prompt = RAG_PROMPT.format(topic=req.topic, n=req.bullets, passages=context)
    else:
        numbered = "\n".join(f"{i}. {h}" for i, h in enumerate(req.headlines, 1))
        prompt = HEADLINES_PROMPT.format(topic=req.topic, n=req.bullets, headlines=numbered)

    try:
        output = reply_text(with_rate_limit_retry(lambda: get_chat_model().invoke(prompt)))
    except Exception as exc:  # model server down, model not available, etc.
        raise HTTPException(status_code=503, detail=f"SLM unavailable: {safe_error(exc)}") from exc

    raw = parse_bullets(str(output), req.bullets, req.headlines)
    if req.passages:
        bullets, citations = split_citations(raw, req.passages)
    else:
        bullets, citations = raw, [[] for _ in raw]
    return {"topic": req.topic, "bullets": bullets, "citations": citations, "grounded": bool(req.passages)}


@app.post("/translate", response_model=TranslateResponse)
def translate(req: TranslateRequest):
    """Translate finished text in one model call, keeping [n] citations and <m> marks."""
    prompt = build_prompt(req.texts, req.language)
    try:
        output = reply_text(with_rate_limit_retry(lambda: get_chat_model(json_mode=True).invoke(prompt)))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"SLM unavailable: {safe_error(exc)}") from exc
    try:
        return {"texts": parse_reply(output, req.texts)}
    except ValueError as exc:  # includes invalid JSON
        raise HTTPException(status_code=502, detail="The model returned an unusable translation") from exc
