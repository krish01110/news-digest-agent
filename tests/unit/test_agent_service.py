"""The agent loop is faked, so these tests cover the tool order, RAG degradation and the fallback."""
from types import SimpleNamespace

import httpx
import pytest

HEADLINES = [{"title": f"Headline {i}", "source": "Src", "link": f"https://x.example/{i}", "published": None}
             for i in range(3)]
PASSAGES = [
    {"text": "EV battery costs are falling.", "title": "Battery costs fall", "source": "Mint",
     "link": "https://x.example/0", "content_type": "full_text", "score": 0.9},
    {"text": "Charging networks expand.", "title": "Charging grows", "source": "HT",
     "link": "https://x.example/1", "content_type": "snippet", "score": 0.8},
]


@pytest.fixture
def world(agent_module, monkeypatch):
    """Fake downstream services; `calls` records which endpoints were hit, in order."""
    calls, flags = [], {"rag_down": False}

    def respond(method, url, **kw):
        path = url.split("8", 1)[-1]  # only used for logging
        calls.append(url.rsplit("/", 1)[-1])
        req = httpx.Request(method, url)
        if url.endswith("/news"):
            return httpx.Response(200, json=HEADLINES, request=req)
        if "/ingest" in url or "/search" in url:
            if flags["rag_down"]:
                raise httpx.ConnectError("rag-service down")
            body = {"chunks_stored": 4} if "/ingest" in url else {"results": PASSAGES}
            return httpx.Response(200, json=body, request=req)
        if url.endswith("/summarize"):
            grounded = bool(kw["json"]["passages"])
            return httpx.Response(200, json={"topic": "t", "bullets": ["b1", "b2"],
                                             "citations": [[1], [2]] if grounded else [[], []],
                                             "grounded": grounded}, request=req)
        if url.endswith("/sentiment"):
            results = [{"text": t, "sentiment": "neutral", "phrase": t} for t in kw["json"]["texts"]]
            return httpx.Response(200, json={"results": results, "overall": "neutral"}, request=req)
        raise AssertionError(url)

    monkeypatch.setattr(agent_module.httpx, "get", lambda url, **kw: respond("GET", url, **kw))
    monkeypatch.setattr(agent_module.httpx, "post", lambda url, **kw: respond("POST", url, **kw))
    monkeypatch.setattr(agent_module, "get_chat_model", lambda: None)
    return SimpleNamespace(calls=calls, flags=flags, module=agent_module, monkeypatch=monkeypatch)


def use_agent(world, plan):
    """Fake create_agent: the 'model' calls the named tools, in order, or crashes."""
    def fake_create_agent(llm, tools, system_prompt=None):
        by_name = {t.name: t for t in tools}

        def invoke(inputs, config=None):
            for name in plan:
                if name == "CRASH":
                    raise RuntimeError("model blew up")
                by_name[name].invoke({"topic": "ev"} if name == "fetch_news" else {})
        return SimpleNamespace(invoke=invoke)
    world.monkeypatch.setattr(world.module, "create_agent", fake_create_agent)


FULL_PLAN = ["fetch_news", "retrieve_context", "summarize_headlines", "tag_sentiment"]


def test_agent_follows_the_rag_pipeline_order(world):
    use_agent(world, FULL_PLAN)
    out = world.module.run_digest("ev")
    assert out["mode"] == "agent" and out["grounded"] is True
    assert [s["tool"] for s in out["steps"]] == FULL_PLAN
    assert world.calls == ["news", "ingest", "search", "summarize", "sentiment"]
    assert len(out["passages"]) == 2 and out["passages"][0]["content_type"] == "full_text"


def test_bullets_carry_citations_to_source_articles(world):
    use_agent(world, FULL_PLAN)
    digest = world.module.run_digest("ev")["digest"]
    assert digest[0]["citations"] == [{"n": 1, "title": "Battery costs fall", "source": "Mint", "link": "https://x.example/0"}]
    assert digest[1]["citations"][0]["n"] == 2


def test_fallback_completes_a_run_where_the_agent_stops_early(world):
    use_agent(world, ["fetch_news"])
    out = world.module.run_digest("ev")
    assert out["mode"] == "agent+fallback"
    assert [(s["tool"], s["called_by"]) for s in out["steps"]] == [
        ("fetch_news", "agent"), ("retrieve_context", "fallback"),
        ("summarize_headlines", "fallback"), ("tag_sentiment", "fallback")]


def test_fallback_runs_everything_when_the_agent_crashes(world):
    use_agent(world, ["CRASH"])
    out = world.module.run_digest("ev")
    assert out["mode"] == "fallback" and len(out["digest"]) == 2


def test_skipping_retrieval_still_gives_a_grounded_cited_digest(world):
    use_agent(world, ["fetch_news", "summarize_headlines", "tag_sentiment"])
    out = world.module.run_digest("ev")
    # the agent summarized from headlines first; the fallback retrieved, then redid summary + sentiment
    assert out["grounded"] is True and out["digest"][0]["citations"]
    assert [(s["tool"], s["called_by"]) for s in out["steps"]] == [
        ("fetch_news", "agent"), ("summarize_headlines", "agent"), ("tag_sentiment", "agent"),
        ("retrieve_context", "fallback"), ("summarize_headlines", "fallback"), ("tag_sentiment", "fallback")]


def test_rag_outage_degrades_to_headlines_only(world):
    world.flags["rag_down"] = True
    use_agent(world, FULL_PLAN)
    out = world.module.run_digest("ev")
    assert out["grounded"] is False and out["passages"] == []
    assert out["digest"] and "using headlines only" in out["steps"][1]["detail"]
    assert "ConnectError" in out["steps"][1]["detail"]  # the reason is shown, not hidden
    assert all(item["citations"] == [] for item in out["digest"])


def test_rag_error_detail_is_passed_into_the_step(world):
    fake_post = world.module.httpx.post

    def post(url, **kw):
        if "/ingest" in url:
            return httpx.Response(503, json={"detail": "ingestion failed: model \"nomic-embed-text\" not found, try pulling it first"},
                                  request=httpx.Request("POST", url))
        return fake_post(url, **kw)

    world.monkeypatch.setattr(world.module.httpx, "post", post)
    use_agent(world, ["fetch_news", "retrieve_context"])
    out = world.module.run_digest("ev")
    detail = [s for s in out["steps"] if s["tool"] == "retrieve_context"][0]["detail"]
    assert "nomic-embed-text" in detail and "pulling" in detail


def test_live_events_follow_each_step_with_partial_results(world):
    use_agent(world, FULL_PLAN)
    events = []
    out = world.module.run_digest("ev", emit=events.append)
    assert [(e["type"], e["tool"]) for e in events] == [
        (kind, tool) for tool in FULL_PLAN for kind in ("step_started", "step_finished")]
    finished = {e["tool"]: e for e in events if e["type"] == "step_finished"}
    assert len(finished["fetch_news"]["headlines"]) == 3
    assert finished["retrieve_context"]["passages"] == out["passages"]
    assert finished["summarize_headlines"]["points"][0]["citations"][0]["n"] == 1
    assert all(s["ms"] >= 0 and s["started_ms"] >= 0 for s in out["steps"])


def stream_events(topic="ev"):
    import json
    import sys

    from fastapi.testclient import TestClient

    r = TestClient(sys.modules["app.main"].app).post("/digest/stream", json={"topic": topic})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]


def test_stream_ends_with_the_full_result(world):
    use_agent(world, FULL_PLAN)
    events = stream_events()
    assert len(events) == 9 and events[-1]["type"] == "result"
    assert events[-1]["data"]["grounded"] is True and len(events[-1]["data"]["digest"]) == 2


def test_stream_reports_a_failed_run_as_an_error_event(world):
    def down(url, **kw):
        raise httpx.ConnectError("news-service down")

    world.monkeypatch.setattr(world.module.httpx, "get", down)
    use_agent(world, ["CRASH"])
    last = stream_events()[-1]
    assert last["type"] == "error" and last["status"] == 503 and "unreachable" in last["detail"]
