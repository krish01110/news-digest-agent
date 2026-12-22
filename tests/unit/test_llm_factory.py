import importlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_core.messages import ToolMessage

from conftest import SERVICES

SIGNATURE = "c2lnbmF0dXJl"
LLM_SERVICES = ["agent-service", "summarizer-service", "sentiment-service", "rag-service"]


def load(monkeypatch, module="app.llm", service="rag-service", **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    monkeypatch.syspath_prepend(str(SERVICES / service))
    return importlib.import_module(module)


@pytest.fixture
def model_server():
    """A local stand-in for the OpenAI and Gemini APIs that records what the real clients send."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, body))
            if self.path == "/v1/embeddings":
                reply = {"object": "list", "model": body["model"], "usage": {"prompt_tokens": 1, "total_tokens": 1},
                         "data": [{"object": "embedding", "index": i, "embedding": [0.1, 0.2]}
                                  for i in range(len(body["input"]))]}
            elif ":generateContent" in self.path:
                part = {"functionCall": {"name": "fetch_news", "args": {"topic": "EVs"}}, "thoughtSignature": SIGNATURE}
                reply = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}]}
            else:
                message = {"role": "assistant", "content": '{"sentiment": "neutral"}'}
                reply = {"id": "x", "object": "chat.completion", "created": 1, "model": body["model"],
                         "choices": [{"index": 0, "finish_reason": "stop", "message": message}]}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", requests
    server.shutdown()
    server.server_close()


def test_every_service_ships_the_same_factory():
    assert len({(SERVICES / s / "app" / "llm.py").read_text(encoding="utf-8") for s in LLM_SERVICES}) == 1


def test_default_provider_is_gemini(monkeypatch):
    """Also with the empty strings Docker Compose passes for unset variables."""
    env = dict(LLM_PROVIDER="", MODEL_NAME="", EMBEDDING_PROVIDER="", EMBEDDING_MODEL="", GEMINI_API_KEY="test-key")
    llm = load(monkeypatch, **env).get_chat_model(json_mode=True)
    assert type(llm).__name__ == "ChatGoogleGenerativeAI"
    assert llm.model.endswith("gemini-3.5-flash-lite") and llm.response_mime_type == "application/json"
    embeddings = load(monkeypatch, "app.embeddings", **env).get_embeddings()
    assert type(embeddings).__name__ == "GoogleGenerativeAIEmbeddings"
    assert embeddings.model.endswith("gemini-embedding-001")


def test_gemini_tool_calls_return_the_thought_signature(monkeypatch, model_server):
    """Gemini rejects the agent's second step if the signature from the first is not sent back."""
    url, requests = model_server
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", url.removesuffix("/v1"))
    llm = load(monkeypatch, GEMINI_API_KEY="test-key").get_chat_model()

    def fetch_news(topic: str) -> str:
        """Fetch news."""

    model = llm.bind_tools([fetch_news])
    first = model.invoke("news about EVs")
    assert first.tool_calls[0]["name"] == "fetch_news"
    model.invoke([("user", "news about EVs"), first, ToolMessage("10 headlines", tool_call_id=first.tool_calls[0]["id"])])
    sent = [part for turn in requests[1][1]["contents"] for part in turn["parts"] if "functionCall" in part]
    assert sent[0]["thoughtSignature"] == SIGNATURE
    assert "temperature" not in requests[0][1].get("generationConfig", {})


def test_openai_provider(monkeypatch):
    llm = load(monkeypatch, LLM_PROVIDER="openai", OPENAI_API_KEY="test-key").get_chat_model()
    assert type(llm).__name__ == "ChatOpenAI"
    payload = llm._get_request_payload("hi")
    assert payload["model"] == "gpt-6-luna"
    # Tool calls and temperature are rejected by OpenAI's current models unless reasoning is off.
    assert payload["reasoning_effort"] == "none" and payload["temperature"] == 0


def test_empty_openai_settings_mean_the_defaults(monkeypatch):
    module = load(monkeypatch, LLM_PROVIDER="openai", MODEL_NAME="", OPENAI_BASE_URL="", OPENAI_API_KEY="test-key")
    llm = module.get_chat_model()
    assert llm.model_name == "gpt-6-luna"
    assert str(llm.root_client.base_url) == "https://api.openai.com/v1/"


@pytest.mark.parametrize("provider", ["gemini", "openai"])
@pytest.mark.parametrize("key", ["", "  "])
def test_missing_key_is_explained(monkeypatch, provider, key):
    variable = f"{provider.upper()}_API_KEY"
    env = {variable: key, "LLM_PROVIDER": provider, "EMBEDDING_PROVIDER": provider}
    with pytest.raises(ValueError, match=f"{variable} is not set"):
        load(monkeypatch, **env).get_chat_model()
    with pytest.raises(ValueError, match=f"{variable} is not set"):
        load(monkeypatch, "app.embeddings", **env).get_embeddings()


def test_rejected_key_is_not_echoed_in_errors(monkeypatch):
    module = load(monkeypatch)
    text = module.safe_error(RuntimeError("Incorrect API key provided: sk-proj-abc***xyz. See the docs"))
    assert "abc" not in text and "xyz" not in text and text.endswith("See the docs")
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.some-newer-key-format")
    assert module.safe_error(RuntimeError("bad key AQ.some-newer-key-format!")) == "bad key ***!"


def test_openai_compatible_server_gets_plain_requests(monkeypatch, model_server):
    url, requests = model_server
    llm = load(monkeypatch, LLM_PROVIDER="openai", OPENAI_BASE_URL=url, MODEL_NAME="my-model").get_chat_model(json_mode=True)
    assert llm.invoke("Return JSON").content == '{"sentiment": "neutral"}'
    path, body = requests[0]
    assert path == "/v1/chat/completions" and body["model"] == "my-model" and body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in body


def test_openai_embeddings_send_text(monkeypatch, model_server):
    url, requests = model_server
    embeddings = load(monkeypatch, "app.embeddings", EMBEDDING_PROVIDER="openai", OPENAI_BASE_URL=url).get_embeddings()
    assert embeddings.embed_documents(["one", "two"]) == [[0.1, 0.2], [0.1, 0.2]]
    path, body = requests[0]
    assert path == "/v1/embeddings" and body["model"] == "text-embedding-3-small"
    assert body["input"] == ["one", "two"]


def test_ollama_is_two_settings_away(monkeypatch):
    llm = load(monkeypatch, LLM_PROVIDER="ollama").get_chat_model(json_mode=True)
    assert type(llm).__name__ == "ChatOllama"
    assert llm.model == "llama3.2:3b" and llm.format == "json" and llm.temperature == 0
    embeddings = load(monkeypatch, "app.embeddings", EMBEDDING_PROVIDER="ollama").get_embeddings()
    assert type(embeddings).__name__ == "OllamaEmbeddings" and embeddings.model == "nomic-embed-text"


def test_anthropic_provider(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    llm = load(monkeypatch, LLM_PROVIDER="anthropic").get_chat_model()
    assert type(llm).__name__ == "ChatAnthropic"


def test_unknown_provider_is_rejected(monkeypatch):
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER"):
        load(monkeypatch, LLM_PROVIDER="carrier-pigeon").get_chat_model()


@pytest.mark.parametrize("service, path, body", [
    ("agent-service", "/digest", {"topic": "electric vehicles"}),
    ("summarizer-service", "/summarize", {"topic": "ev", "headlines": ["EV sales rise"]}),
    ("sentiment-service", "/sentiment", {"texts": ["EV sales rise."]}),
    ("rag-service", "/ask", {"question": "What about EVs?", "topic": "ev"}),
])
def test_each_service_answers_503_without_a_key(monkeypatch, service, path, body):
    from fastapi.testclient import TestClient

    main = load(monkeypatch, "app.main", service)
    r = TestClient(main.app).post(path, json=body)
    assert r.status_code == 503 and "GEMINI_API_KEY is not set" in r.json()["detail"]


def test_rag_service_is_healthy_without_a_key(monkeypatch):
    """Compose waits for this check, so a missing key must not keep the stack from starting."""
    from fastapi.testclient import TestClient

    main = load(monkeypatch, "app.main", QDRANT_URL=":memory:")
    assert TestClient(main.app).get("/health").json()["status"] == "ok"


def test_ingest_without_a_key_fails_before_downloading(monkeypatch):
    main = load(monkeypatch, "app.main", QDRANT_URL=":memory:")
    monkeypatch.setattr(main.pipeline.httpx, "get", lambda *a, **k: pytest.fail("fetched news"))
    with pytest.raises(ValueError, match="GEMINI_API_KEY is not set"):
        main.pipeline.ingest("electric vehicles")


QUOTA = "429 RESOURCE_EXHAUSTED. Quota exceeded for metric x, limit: 15. Please retry in 12.5s."


def flaky(errors):
    queue = list(errors)

    def call():
        if queue:
            raise RuntimeError(queue.pop(0))
        return "ok"

    return call


def test_rate_limit_waits_as_long_as_the_provider_asks(monkeypatch):
    module = load(monkeypatch)
    waits = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    assert module.with_rate_limit_retry(flaky([QUOTA, QUOTA])) == "ok"
    assert waits == [13.5, 13.5]


@pytest.mark.parametrize("errors", [[QUOTA] * 3, ["API key not valid"], ["Please retry in 3600s."]])
def test_rate_limit_retry_gives_up(monkeypatch, errors):
    module = load(monkeypatch)
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        module.with_rate_limit_retry(flaky(errors))


def test_rate_limit_errors_are_readable(monkeypatch):
    text = load(monkeypatch).safe_error(RuntimeError(QUOTA))
    assert text == "The model provider's rate limit or quota was reached. Try again in about 12 s."
