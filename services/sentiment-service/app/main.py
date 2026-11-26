"""sentiment-service: tags each digest bullet positive/neutral/negative with a supporting phrase."""
import json
import os
import re
from collections import Counter

from fastapi import FastAPI, HTTPException
from langchain_ollama import ChatOllama
from pydantic import BaseModel

app = FastAPI(title="sentiment-service", version="0.1.0")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("MODEL_NAME", "llama3.2:3b")
LABELS = {"positive", "neutral", "negative"}
JSON_OBJECT_RE = re.compile(r"\{.*?\}", re.DOTALL)
FALLBACK_PHRASE_WORDS = 5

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


def parse_json(raw: str) -> dict:
    """Read the model's JSON, tolerating code fences or text around the object."""
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        pass
    match = JSON_OBJECT_RE.search(raw)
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


def classify(llm: ChatOllama, text: str) -> SentimentResult:
    data = parse_json(str(llm.invoke(PROMPT.format(text=text)).content))
    label = str(data.get("sentiment", "")).lower().strip()
    if label not in LABELS:
        label = "neutral"
    phrase = grounded_phrase(str(data.get("phrase", "")), text)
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
