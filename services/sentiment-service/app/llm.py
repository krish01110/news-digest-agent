"""Provider-agnostic chat model factory.

The same code runs against a local SLM (Ollama, the default) or a hosted / scaled model
server, selected by environment variables, so the project is not tied to one machine:

    LLM_PROVIDER=ollama     (default) local Ollama, OLLAMA_BASE_URL
    LLM_PROVIDER=openai     any OpenAI-compatible server: OpenAI, vLLM, Groq, Together,
                            LM Studio...  (OPENAI_BASE_URL, OPENAI_API_KEY)
    LLM_PROVIDER=anthropic  Claude via the Anthropic API (ANTHROPIC_API_KEY)

MODEL_NAME is the model id for whichever provider is selected.
"""
import os

PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
MODEL_NAME = os.getenv("MODEL_NAME", "llama3.2:3b")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")


def get_chat_model(json_mode: bool = False):
    """Return a LangChain chat model for the configured provider (temperature 0)."""
    if PROVIDER == "ollama":
        from langchain_ollama import ChatOllama

        extra = {"format": "json"} if json_mode else {}
        return ChatOllama(base_url=OLLAMA_BASE_URL, model=MODEL_NAME, temperature=0, **extra)
    if PROVIDER == "openai":
        from langchain_openai import ChatOpenAI

        extra = {"model_kwargs": {"response_format": {"type": "json_object"}}} if json_mode else {}
        return ChatOpenAI(
            model=MODEL_NAME,
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key=os.getenv("OPENAI_API_KEY", "not-needed"),
            temperature=0,
            **extra,
        )
    if PROVIDER == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=MODEL_NAME, temperature=0, max_tokens=1024)
    raise ValueError(f"Unknown LLM_PROVIDER {PROVIDER!r} (use ollama, openai or anthropic)")
