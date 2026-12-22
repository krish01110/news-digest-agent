"""ReAct agent (LangChain create_agent, built on LangGraph) that builds a news digest by calling the other microservices as tools.

Each tool is a thin HTTP client for one microservice:
    fetch_news          -> news-service
    retrieve_context    -> rag-service (index the articles in the vector DB, retrieve the best passages)
    summarize_headlines -> summarizer-service (grounded in the retrieved passages, with citations)
    tag_sentiment       -> sentiment-service

Tools share a per-request `state` dict, so the small model never has to copy long
text between tool calls; it only has to decide WHICH tool to call next. If the model
skips a step (small models sometimes do), a deterministic fallback completes it, and
the response says which steps were chosen by the agent and which by the fallback.
"""
import logging
import os
import time
from collections.abc import Callable

import httpx
from langchain.agents import create_agent
from langchain_core.tools import tool

from .llm import MODEL_NAME, get_chat_model, safe_error

log = logging.getLogger("agent")

NEWS_URL = os.getenv("NEWS_SERVICE_URL", "http://localhost:8102")
SUMMARIZER_URL = os.getenv("SUMMARIZER_SERVICE_URL", "http://localhost:8103")
SENTIMENT_URL = os.getenv("SENTIMENT_SERVICE_URL", "http://localhost:8104")
RAG_URL = os.getenv("RAG_SERVICE_URL", "http://localhost:8106")
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "6"))
NEWS_LIMIT = int(os.getenv("NEWS_LIMIT", "10"))
DIGEST_BULLETS = 5

SYSTEM_PROMPT = """You are a news digest agent. You MUST use your tools in this order:
1. fetch_news with the user's topic
2. retrieve_context
3. summarize_headlines
4. tag_sentiment
Call exactly one tool at a time. If fetch_news finds no headlines, stop and reply NO_NEWS.
After tag_sentiment succeeds, reply with the single word DONE."""

NO_NEWS_MESSAGE = "I couldn't find any recent news on that topic. Try a broader or different keyword."


def run_digest(topic: str, emit: Callable[[dict], None] | None = None) -> dict:
    """Build a digest. `emit`, if given, receives an event when each step starts and finishes."""
    run_started = time.perf_counter()
    step_started: dict[str, float] = {}
    state: dict = {
        "caller": "agent", "fetched": False, "retrieved": False, "headlines": [], "passages": [],
        "bullets": [], "citations": [], "grounded": False, "sentiment": None, "steps": [],
    }

    def begin(tool_name: str) -> None:
        step_started[tool_name] = time.perf_counter()
        if emit:
            emit({"type": "step_started", "tool": tool_name, "called_by": state["caller"]})

    def record(tool_name: str, detail: str, **data) -> None:
        """Log a finished step with its timing; `data` is the partial result sent to a live client."""
        started = step_started[tool_name]
        step = {
            "tool": tool_name, "called_by": state["caller"], "detail": detail,
            "started_ms": round((started - run_started) * 1000),
            "ms": round((time.perf_counter() - started) * 1000),
        }
        state["steps"].append(step)
        log.info("[%s] %s: %s (%d ms)", state["caller"], tool_name, detail, step["ms"])
        if emit:
            emit({"type": "step_finished", **step, **data})

    def fetch_news(topic: str) -> str:
        """Fetch the latest news headlines about a topic. Always call this first."""
        begin("fetch_news")
        r = httpx.get(f"{NEWS_URL}/news", params={"topic": topic, "limit": NEWS_LIMIT}, timeout=20)
        r.raise_for_status()
        state["headlines"] = r.json()
        state["fetched"] = True
        record("fetch_news", f"topic={topic!r}, {len(state['headlines'])} headlines", headlines=state["headlines"])
        if not state["headlines"]:
            return "No headlines found for this topic."
        return f"Fetched {len(state['headlines'])} headlines. Next, call retrieve_context."

    def retrieve_context() -> str:
        """Index the fetched articles in the vector database and retrieve the most relevant passages. Call after fetch_news."""
        if not state["headlines"]:
            return "No headlines yet. Call fetch_news first."
        begin("retrieve_context")
        state["retrieved"] = True
        try:
            r = httpx.post(f"{RAG_URL}/ingest", json={"topic": topic, "limit": NEWS_LIMIT}, timeout=240)
            r.raise_for_status()
            ingested = r.json()
            r = httpx.post(
                f"{RAG_URL}/search",
                json={"query": f"latest news about {topic}", "topic": topic, "k": RAG_TOP_K},
                timeout=150,  # may wait out an embedding rate limit
            )
            r.raise_for_status()
            state["passages"] = r.json()["results"]
        except httpx.HTTPError as exc:  # RAG is an enhancement: degrade to headlines-only
            reason = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                try:
                    reason = str(exc.response.json().get("detail", reason))
                except ValueError:
                    pass
            log.warning("RAG unavailable, using headlines only: %s", reason)
            record("retrieve_context", f"unavailable ({reason[:160]}); using headlines only", passages=[])
            return "Retrieval unavailable. Next, call summarize_headlines."
        full = sum(1 for p in state["passages"] if p.get("content_type") == "full_text")
        record(
            "retrieve_context",
            f"{len(state['passages'])} passages ({full} from full article text), "
            f"{ingested['chunks_stored']} new chunks indexed",
            passages=_passages(state),
        )
        return f"Retrieved {len(state['passages'])} passages. Next, call summarize_headlines."

    def summarize_headlines() -> str:
        """Summarize the retrieved passages (or headlines) into a 5-bullet digest. Call after retrieve_context."""
        if not state["headlines"]:
            return "No headlines yet. Call fetch_news first."
        begin("summarize_headlines")
        payload = {
            "topic": topic,
            # Include the source so the model has context (e.g. which country/region).
            "headlines": [
                f"{h['title']} ({h['source']})" if h.get("source") else h["title"]
                for h in state["headlines"]
            ],
            "passages": [
                {"text": p["text"], "title": p.get("title"), "source": p.get("source"), "link": p.get("link")}
                for p in state["passages"]
            ],
            "bullets": DIGEST_BULLETS,
        }
        r = httpx.post(f"{SUMMARIZER_URL}/summarize", json=payload, timeout=180)
        r.raise_for_status()
        body = r.json()
        state["bullets"], state["citations"], state["grounded"] = body["bullets"], body["citations"], body["grounded"]
        cited = sum(1 for c in state["citations"] if c)
        record(
            "summarize_headlines",
            f"{len(state['bullets'])} bullets"
            + (f", {cited} cited to retrieved passages" if state["grounded"] else " (from headlines)"),
            points=[{"bullet": b, "citations": _citations(state, i)} for i, b in enumerate(state["bullets"])],
        )
        return "Digest written. Next, call tag_sentiment."

    def tag_sentiment() -> str:
        """Tag each digest bullet as positive, neutral or negative. Call after summarize_headlines."""
        if not state["bullets"]:
            return "No digest yet. Call summarize_headlines first."
        begin("tag_sentiment")
        r = httpx.post(f"{SENTIMENT_URL}/sentiment", json={"texts": state["bullets"]}, timeout=180)
        r.raise_for_status()
        state["sentiment"] = r.json()
        record("tag_sentiment", f"overall={state['sentiment']['overall']}")
        return "Sentiment tagged. Reply DONE."

    # 1. Let the agent plan and call the tools.
    agent = create_agent(
        get_chat_model(),
        [
            tool(fetch_news),
            tool(retrieve_context),
            tool(summarize_headlines),
            tool(tag_sentiment, return_direct=True),  # last step: no extra model call to say "done"
        ],
        system_prompt=SYSTEM_PROMPT,
    )
    try:
        agent.invoke(
            {"messages": [("user", f"Make a news digest about: {topic}")]},
            config={"recursion_limit": 12},
        )
    except Exception as exc:  # model error, recursion limit, tool failure...
        log.warning("Agent loop stopped early: %s", safe_error(exc))

    # 2. Deterministic fallback for any step the agent skipped.
    state["caller"] = "fallback"
    if not state["fetched"]:
        fetch_news(topic)
    if not state["headlines"]:
        return _response(topic, state, message=NO_NEWS_MESSAGE)
    if not state["retrieved"]:
        retrieve_context()
        if state["passages"] and state["bullets"] and not state["grounded"]:
            # The agent wrote the digest from headlines before retrieval ran: redo it grounded.
            state["bullets"], state["citations"], state["sentiment"] = [], [], None
    if not state["bullets"]:
        summarize_headlines()
    if state["sentiment"] is None:
        tag_sentiment()

    return _response(topic, state, message="ok")


def _citations(state: dict, bullet_index: int) -> list[dict]:
    """Source articles behind one bullet (passage numbers are 1-based)."""
    numbers = state["citations"][bullet_index] if bullet_index < len(state["citations"]) else []
    return [
        {"n": n, "title": state["passages"][n - 1].get("title"), "source": state["passages"][n - 1].get("source"),
         "link": state["passages"][n - 1].get("link")}
        for n in numbers
        if 1 <= n <= len(state["passages"])
    ]


def _passages(state: dict) -> list[dict]:
    """Retrieved passages as shown to the user: numbered from 1, long text trimmed."""
    return [
        {
            "n": i,
            "title": p.get("title"),
            "source": p.get("source"),
            "link": p.get("link"),
            "content_type": p.get("content_type"),
            "score": p.get("score"),
            "text": p["text"] if len(p["text"]) <= 300 else p["text"][:300].rsplit(" ", 1)[0] + "\u2026",
        }
        for i, p in enumerate(state["passages"], 1)
    ]


def _response(topic: str, state: dict, message: str) -> dict:
    callers = {s["called_by"] for s in state["steps"]}
    mode = "agent" if callers == {"agent"} else "fallback" if callers == {"fallback"} else "agent+fallback"
    sentiment = state["sentiment"] or {"results": [], "overall": None}
    return {
        "topic": topic,
        "message": message,
        "mode": mode,
        "overall_sentiment": sentiment["overall"],
        "digest": [
            {
                "bullet": r["text"],
                "sentiment": r["sentiment"],
                "phrase": r["phrase"],
                "citations": _citations(state, i),
            }
            for i, r in enumerate(sentiment["results"])
        ],
        "grounded": state["grounded"],
        "passages": _passages(state),
        "headlines": state["headlines"],
        "steps": state["steps"],
    }
