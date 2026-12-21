import importlib
import sys

import pytest

from conftest import SERVICES


def load_llm(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    sys.path.insert(0, str(SERVICES / "agent-service"))
    try:
        sys.modules.pop("app.llm", None)
        sys.modules.pop("app", None)
        return importlib.import_module("app.llm")
    finally:
        sys.path.remove(str(SERVICES / "agent-service"))


def test_default_provider_is_local_ollama(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    llm = load_llm(monkeypatch).get_chat_model()
    assert type(llm).__name__ == "ChatOllama" and llm.temperature == 0


def test_ollama_json_mode(monkeypatch):
    llm = load_llm(monkeypatch, LLM_PROVIDER="ollama").get_chat_model(json_mode=True)
    assert llm.format == "json"


def test_openai_compatible_provider_uses_base_url(monkeypatch):
    llm = load_llm(monkeypatch, LLM_PROVIDER="openai", OPENAI_BASE_URL="http://vllm:8000/v1",
                   MODEL_NAME="meta-llama/Llama-3.1-8B-Instruct").get_chat_model()
    assert type(llm).__name__ == "ChatOpenAI"
    assert str(llm.openai_api_base) == "http://vllm:8000/v1"


def test_anthropic_provider(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    llm = load_llm(monkeypatch, LLM_PROVIDER="anthropic", MODEL_NAME="claude-sonnet-5-5").get_chat_model()
    assert type(llm).__name__ == "ChatAnthropic"


def test_unknown_provider_is_rejected(monkeypatch):
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER"):
        load_llm(monkeypatch, LLM_PROVIDER="carrier-pigeon").get_chat_model()
