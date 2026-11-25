"""sentiment-service: tags each digest bullet positive/neutral/negative with a supporting phrase."""
import json
import os
from collections import Counter

from fastapi import FastAPI, HTTPException
from langchain_ollama import ChatOllama
from pydantic import BaseModel

app = FastAPI(title="sentiment-service", version="0.1.0")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("MODEL_NAME", "llama3.2:3b")
LABELS = {"positive", "neutral", "negative"}

PROMPT = """Classify the sentiment of this news sentence as positive, neutral or negative.
Also copy the short phrase (2-6 words) from the sentence that best supports your label.
Return only JSON like {{"sentiment": "neutral", "phrase": "..."}}.

Sentence: {text}"""


class SentimentRequest(BaseModel):
    texts: list[str]


class SentimentResult(BaseModel):
    text: str
    sentiment: str
    phrase: str


class SentimentResponse(BaseModel):
    results: list[SentimentResult]
    overall: str


def classify(llm: ChatOllama, text: str) -> SentimentResult:
    raw = llm.invoke(PROMPT.format(text=text)).content
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    label = str(data.get("sentiment", "")).lower().strip()
    phrase = str(data.get("phrase", "")).strip()
    if label not in LABELS:
        label = "neutral"
    if not phrase:
        phrase = " ".join(text.split()[:5])
    return SentimentResult(text=text, sentiment=label, phrase=phrase)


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

    llm = ChatOllama(base_url=OLLAMA_BASE_URL, model=MODEL_NAME, temperature=0, format="json")
    try:
        results = [classify(llm, text) for text in req.texts]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"SLM unavailable: {exc}") from exc

    return SentimentResponse(results=results, overall=overall_label(results))
