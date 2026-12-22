"""The RAG pipeline: ingest (fetch -> extract -> chunk -> embed -> store), retrieve, answer."""
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .chunking import chunk_text
from .embeddings import get_embeddings
from .extract import fetch_article_text
from .llm import get_chat_model, reply_text, with_rate_limit_retry
from .store import VectorStore, chunk_id

log = logging.getLogger("rag.pipeline")

NEWS_URL = os.getenv("NEWS_SERVICE_URL", "http://localhost:8102")
MAX_CHUNKS_PER_DOC = int(os.getenv("MAX_CHUNKS_PER_DOC", "6"))
EXTRACT_WORKERS = int(os.getenv("EXTRACT_WORKERS", "6"))
CITATION_RE = re.compile(r"\[(\d+)\]")

ANSWER_PROMPT = """Answer the question using ONLY the numbered passages below.
Write one to three complete sentences, and cite the passages you use inline like [1] or [2][3].
Do not invent facts. A reply made only of citation numbers is not an answer.
If the passages do not contain the answer, reply exactly: I don't know based on the indexed news.

Passages:
{passages}

Question: {question}
Answer:"""

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
WORD_RE = re.compile(r"[^\W_]+")
STOPWORDS = {"a", "an", "and", "the", "of", "on", "in", "at", "to", "for", "from", "with", "by", "as",
             "is", "are", "was", "were", "be", "its", "it", "this", "that", "after", "over", "into"}
MIN_OVERLAP_WORDS = 2
DONT_KNOW = "i don't know"

NO_KNOWLEDGE = "I don't have any indexed news about that yet. Try a topic first, or ingest one."

_store: VectorStore | None = None


def get_store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore(get_embeddings)
    return _store


def normalize_topic(topic: str) -> str:
    return " ".join(topic.lower().split())


def ingest(topic: str, limit: int = 10) -> dict:
    """Fetch headlines for a topic, extract article text, chunk, embed and store. Idempotent."""
    topic = normalize_topic(topic)
    store = get_store()
    started = time.perf_counter()
    store.collection  # fail now, not after downloading articles, if the embedding model is unavailable

    r = httpx.get(f"{NEWS_URL}/news", params={"topic": topic, "limit": limit}, timeout=30)
    r.raise_for_status()
    headlines = [h for h in r.json() if h.get("link")]

    # Skip articles already indexed for this topic (their first chunk exists).
    first_ids = {h["link"]: chunk_id(topic, h["link"], 0) for h in headlines}
    already = store.existing(list(first_ids.values()))
    todo = [h for h in headlines if first_ids[h["link"]] not in already]

    with ThreadPoolExecutor(max_workers=EXTRACT_WORKERS) as pool:
        texts = list(pool.map(lambda h: fetch_article_text(h["link"]), todo))

    items: list[dict] = []
    full_text = 0
    for headline, text in zip(todo, texts):
        if text:
            full_text += 1
            body, content_type = f"{headline['title']}. {text}", "full_text"
        else:
            body = f"{headline['title']}. {headline.get('summary') or ''}".strip()
            content_type = "snippet"
        for index, piece in enumerate(chunk_text(body)[:MAX_CHUNKS_PER_DOC]):
            items.append(
                {
                    "id": chunk_id(topic, headline["link"], index),
                    "text": piece,
                    "payload": {
                        "topic": topic,
                        "title": headline["title"],
                        "source": headline.get("source"),
                        "link": headline["link"],
                        "published": headline.get("published"),
                        "chunk_index": index,
                        "content_type": content_type,
                        "ingested_at": int(time.time()),
                    },
                }
            )
    stored = store.upsert(items)
    result = {
        "topic": topic,
        "headlines": len(headlines),
        "new_documents": len(todo),
        "full_text_documents": full_text,
        "snippet_documents": len(todo) - full_text,
        "chunks_stored": stored,
        "seconds": round(time.perf_counter() - started, 2),
    }
    log.info("ingest %s", result)
    return result


def retrieve(query: str, topic: str | None = None, k: int = 6) -> list[dict]:
    return get_store().search(query, topic=normalize_topic(topic) if topic else None, k=k)


def citations_for(answer: str, passages: list[dict]) -> list[dict]:
    """Map [n] markers in an answer back to their source passages (ignoring invalid numbers)."""
    used = sorted({int(n) for n in CITATION_RE.findall(answer) if 1 <= int(n) <= len(passages)})
    return [
        {
            "n": n,
            "title": passages[n - 1]["title"],
            "source": passages[n - 1].get("source"),
            "link": passages[n - 1]["link"],
        }
        for n in used
    ]


def has_text(answer: str) -> bool:
    """False for empty replies and replies that are only [n] markers and punctuation."""
    return len(WORD_RE.findall(CITATION_RE.sub("", answer))) >= 3


def extractive_answer(question: str, passages: list[dict]) -> str | None:
    """Last resort: the passage sentence that shares the most words with the question, with its citation."""
    wanted = {w.lower() for w in WORD_RE.findall(question)} - STOPWORDS
    best, best_overlap = None, 0
    for i, passage in enumerate(passages, 1):
        for sentence in SENTENCE_RE.split(passage["text"]):
            overlap = len(wanted & ({w.lower() for w in WORD_RE.findall(sentence)} - STOPWORDS))
            if overlap > best_overlap and len(sentence) > 30:
                best, best_overlap = f"{sentence.strip()} [{i}]", overlap
    return best if best_overlap >= MIN_OVERLAP_WORDS else None


def attribute_answer(answer: str, passages: list[dict]) -> str:
    """Small models often skip the [n] markers. Add one to each sentence that clearly comes from a passage.

    A sentence is matched to the passage sharing the most content words with it (at least two);
    sentences that match nothing stay uncited rather than being given a made-up source.
    """
    passage_words = [
        {w.lower() for w in WORD_RE.findall(p["text"])} - STOPWORDS for p in passages
    ]
    out = []
    for sentence in SENTENCE_RE.split(answer):
        words = {w.lower() for w in WORD_RE.findall(sentence)} - STOPWORDS
        best, best_overlap = 0, 0
        for i, pw in enumerate(passage_words, 1):
            overlap = len(words & pw)
            if overlap > best_overlap:
                best, best_overlap = i, overlap
        if best_overlap >= MIN_OVERLAP_WORDS:
            stripped = sentence.rstrip()
            end = stripped[-1] if stripped[-1] in ".!?" else ""
            sentence = f"{stripped[:-1] if end else stripped} [{best}]{end}"
        out.append(sentence)
    return " ".join(out)


def answer_question(question: str, topic: str | None = None, k: int = 6) -> dict:
    store = get_store()
    scoped = normalize_topic(topic) if topic else None
    if scoped and store.count(scoped) == 0:
        ingest(scoped)  # first question about a topic indexes it on demand
    passages = store.search(question, topic=scoped, k=k)
    if not passages:
        return {"question": question, "topic": scoped, "answer": NO_KNOWLEDGE, "citations": [], "passages": []}

    context = "\n\n".join(
        f"[{i}] ({p.get('source') or 'unknown source'}) {p['text']}" for i, p in enumerate(passages, 1)
    )
    llm = get_chat_model()
    prompt = ANSWER_PROMPT.format(passages=context, question=question)
    answer = reply_text(with_rate_limit_retry(lambda: llm.invoke(prompt))).strip()
    if not has_text(answer):  # small models sometimes reply with only "[1][2]"; retry once, then extract
        answer = reply_text(with_rate_limit_retry(lambda: llm.invoke(prompt + " (Write the full sentence first, then the citation.)"))).strip()
    method = "model"
    if not has_text(answer):
        answer = extractive_answer(question, passages) or "I don't know based on the indexed news."
        method = "extractive"
    elif not citations_for(answer, passages) and not answer.lower().startswith(DONT_KNOW):
        answer = attribute_answer(answer, passages)
        method = "overlap"
    return {
        "citation_method": method,
        "question": question,
        "topic": scoped,
        "answer": answer,
        "citations": citations_for(answer, passages),
        "passages": passages,
    }
