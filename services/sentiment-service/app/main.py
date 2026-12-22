"""sentiment-service: tags each digest bullet positive/neutral/negative with a supporting phrase."""
import json
import re
from collections import Counter

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .llm import MODEL_NAME, PROVIDER, get_chat_model, reply_text, safe_error, with_rate_limit_retry

app = FastAPI(title="sentiment-service", version="0.1.0")

LABELS = {"positive", "neutral", "negative"}
JSON_OBJECT_RE = re.compile(r"\{.*?\}", re.DOTALL)
JSON_OUTER_RE = re.compile(r"\{.*\}", re.DOTALL)
# Hosted models label all sentences in one call (free tiers limit calls per minute). The small local
# model has no such limit and is more reliable with one sentence at a time.
BATCH = PROVIDER != "ollama"
FALLBACK_PHRASE_WORDS = 5

PROMPT = """Classify the sentiment of this news sentence as positive, neutral or negative.
Also copy the short phrase (2-6 words) from the sentence that best supports your label.
Return only JSON like {{"sentiment": "neutral", "phrase": "..."}}.

Sentence: {text}"""

BATCH_PROMPT = """Classify the sentiment of each numbered news sentence as positive, neutral or negative.
For each, also copy the short phrase (2-6 words) from that sentence that best supports your label.
Return only JSON with one entry per sentence, in this form:
{{"results": [{{"n": 1, "sentiment": "neutral", "phrase": "..."}}]}}

Sentences:
{sentences}"""


class SentimentRequest(BaseModel):
    texts: list[str]


class SentimentResult(BaseModel):
    text: str
    sentiment: str
    phrase: str


class SentimentResponse(BaseModel):
    results: list[SentimentResult]
    overall: str


def parse_json(raw: str) -> dict:
    """Read the model's JSON, tolerating code fences or text around the object."""
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        pass
    for pattern in (JSON_OUTER_RE, JSON_OBJECT_RE):
        match = pattern.search(raw)
        if match:
            try:
                data = json.loads(match.group(0))
                return data if isinstance(data, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def grounded_phrase(phrase: str, text: str) -> str:
    """Return the phrase as it appears in the sentence, or the sentence's opening words.

    The phrase is meant to be copied from the sentence, so a phrase the model made up
    (or paraphrased) is replaced rather than shown as supporting evidence.
    """
    phrase = phrase.strip().strip("\"'.,;:")
    if phrase:
        start = text.lower().find(phrase.lower())
        if start != -1:
            return text[start : start + len(phrase)]
    return " ".join(text.split()[:FALLBACK_PHRASE_WORDS])


def to_result(data: dict, text: str) -> SentimentResult:
    label = str(data.get("sentiment", "")).lower().strip()
    if label not in LABELS:
        label = "neutral"
    phrase = grounded_phrase(str(data.get("phrase", "")), text)
    return SentimentResult(text=text, sentiment=label, phrase=phrase)


def ask_model(llm, prompt: str) -> dict:
    return parse_json(reply_text(with_rate_limit_retry(lambda: llm.invoke(prompt))))


def classify(llm, text: str) -> SentimentResult:
    return to_result(ask_model(llm, PROMPT.format(text=text)), text)


def classify_all(llm, texts: list[str]) -> list[SentimentResult]:
    """One call for all sentences; any the model left out or mislabelled is classified on its own."""
    if not BATCH or len(texts) == 1:
        return [classify(llm, text) for text in texts]
    sentences = "\n".join(f"{n}. {text}" for n, text in enumerate(texts, 1))
    entries = ask_model(llm, BATCH_PROMPT.format(sentences=sentences)).get("results")
    by_number = {
        str(e.get("n")): e
        for e in (entries if isinstance(entries, list) else [])
        if isinstance(e, dict) and str(e.get("sentiment", "")).lower().strip() in LABELS
    }
    return [
        to_result(by_number[str(n)], text) if str(n) in by_number else classify(llm, text)
        for n, text in enumerate(texts, 1)
    ]


def overall_label(results: list[SentimentResult]) -> str:
    counts = Counter(r.sentiment for r in results)
    if counts["positive"] > counts["negative"]:
        return "positive"
    if counts["negative"] > counts["positive"]:
        return "negative"
    return "neutral"


@app.get("/health")
def health():
    return {"status": "ok", "service": "sentiment-service", "model": MODEL_NAME}


@app.post("/sentiment", response_model=SentimentResponse)
def sentiment(req: SentimentRequest):
    if not req.texts:
        raise HTTPException(status_code=422, detail="No texts to classify")

    try:
        llm = get_chat_model(json_mode=True)
        results = classify_all(llm, req.texts)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"SLM unavailable: {safe_error(exc)}") from exc

    return SentimentResponse(results=results, overall=overall_label(results))
