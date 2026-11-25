"""ReAct agent (LangChain create_agent, built on LangGraph) that builds a news digest by calling the other microservices as tools.

Each tool is a thin HTTP client for one microservice:
    fetch_news          -> news-service
    summarize_headlines -> summarizer-service
    tag_sentiment       -> sentiment-service

Tools share a per-request `state` dict, so the small model never has to copy long
text between tool calls; it only has to decide WHICH tool to call next. If the model
skips a step (small models sometimes do), a deterministic fallback completes it, and
the response says which steps were chosen by the agent and which by the fallback.
"""
import logging
import os

import httpx
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_ollama import ChatOllama

log = logging.getLogger("agent")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("MODEL_NAME", "llama3.2:3b")
NEWS_URL = os.getenv("NEWS_SERVICE_URL", "http://localhost:8102")
SUMMARIZER_URL = os.getenv("SUMMARIZER_SERVICE_URL", "http://localhost:8103")
SENTIMENT_URL = os.getenv("SENTIMENT_SERVICE_URL", "http://localhost:8104")
NEWS_LIMIT = int(os.getenv("NEWS_LIMIT", "10"))
DIGEST_BULLETS = 5

SYSTEM_PROMPT = """You are a news digest agent. You MUST use your tools in this order:
1. fetch_news with the user's topic
2. summarize_headlines
3. tag_sentiment
Call exactly one tool at a time. If fetch_news finds no headlines, stop and reply NO_NEWS.
After tag_sentiment succeeds, reply with the single word DONE."""

NO_NEWS_MESSAGE = "I couldn't find any recent news on that topic. Try a broader or different keyword."


def run_digest(topic: str) -> dict:
    state: dict = {
        "caller": "agent", "fetched": False, "headlines": [], "bullets": [], "sentiment": None, "steps": []
    }

    def record(tool_name: str, detail: str) -> None:
        state["steps"].append({"tool": tool_name, "called_by": state["caller"], "detail": detail})
        log.info("[%s] %s: %s", state["caller"], tool_name, detail)

    def fetch_news(topic: str) -> str:
        """Fetch the latest news headlines about a topic. Always call this first."""
        r = httpx.get(f"{NEWS_URL}/news", params={"topic": topic, "limit": NEWS_LIMIT}, timeout=20)
        r.raise_for_status()
        state["headlines"] = r.json()
        state["fetched"] = True
        record("fetch_news", f"topic={topic!r}, {len(state['headlines'])} headlines")
        if not state["headlines"]:
            return "No headlines found for this topic."
        return f"Fetched {len(state['headlines'])} headlines. Next, call summarize_headlines."

    def summarize_headlines() -> str:
        """Summarize the fetched headlines into a 5-bullet digest. Call after fetch_news."""
        if not state["headlines"]:
            return "No headlines yet. Call fetch_news first."
        payload = {
            "topic": topic,
            # Include the source so the model has context (e.g. which country/region).
            "headlines": [
                f"{h['title']} ({h['source']})" if h.get("source") else h["title"]
                for h in state["headlines"]
            ],
            "bullets": DIGEST_BULLETS,
        }
        r = httpx.post(f"{SUMMARIZER_URL}/summarize", json=payload, timeout=180)
        r.raise_for_status()
        state["bullets"] = r.json()["bullets"]
        record("summarize_headlines", f"{len(state['bullets'])} bullets")
        return "Digest written. Next, call tag_sentiment."

    def tag_sentiment() -> str:
        """Tag each digest bullet as positive, neutral or negative. Call after summarize_headlines."""
        if not state["bullets"]:
            return "No digest yet. Call summarize_headlines first."
        r = httpx.post(f"{SENTIMENT_URL}/sentiment", json={"texts": state["bullets"]}, timeout=180)
        r.raise_for_status()
        state["sentiment"] = r.json()
        record("tag_sentiment", f"overall={state['sentiment']['overall']}")
        return "Sentiment tagged. Reply DONE."

    # 1. Let the agent plan and call the tools.
    llm = ChatOllama(base_url=OLLAMA_BASE_URL, model=MODEL_NAME, temperature=0)
    agent = create_agent(
        llm, [tool(fetch_news), tool(summarize_headlines), tool(tag_sentiment)], system_prompt=SYSTEM_PROMPT
    )
    try:
        agent.invoke(
            {"messages": [("user", f"Make a news digest about: {topic}")]},
            config={"recursion_limit": 12},
        )
    except Exception as exc:  # model error, recursion limit, tool failure...
        log.warning("Agent loop stopped early: %s", exc)

    # 2. Deterministic fallback for any step the agent skipped.
    state["caller"] = "fallback"
    if not state["fetched"]:
        fetch_news(topic)
    if not state["headlines"]:
        return _response(topic, state, message=NO_NEWS_MESSAGE)
    if not state["bullets"]:
        summarize_headlines()
    if state["sentiment"] is None:
        tag_sentiment()

    return _response(topic, state, message="ok")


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
            {"bullet": r["text"], "sentiment": r["sentiment"], "phrase": r["phrase"]}
            for r in sentiment["results"]
        ],
        "headlines": state["headlines"],
        "steps": state["steps"],
    }
