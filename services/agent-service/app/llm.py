"""Provider-agnostic chat model factory.

The same code runs against a hosted model or a local one, selected by environment variables:

    LLM_PROVIDER=gemini     (default) Google Gemini, has a free tier (GEMINI_API_KEY)
    LLM_PROVIDER=openai     OpenAI, or any OpenAI-compatible server: vLLM, Groq, Together,
                            LM Studio...  (OPENAI_API_KEY, OPENAI_BASE_URL)
    LLM_PROVIDER=ollama     local Ollama, OLLAMA_BASE_URL
    LLM_PROVIDER=anthropic  Claude via the Anthropic API (ANTHROPIC_API_KEY)

MODEL_NAME is the model id for the selected provider; leave it empty for that provider's default.
"""
import os
import re
import time

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-6-luna",
    "ollama": "llama3.2:3b",
    "anthropic": "claude-sonnet-5-5",
}
OPENAI_URL = "https://api.openai.com/v1"

# `or` (not a getenv default) because Docker Compose passes unset variables as empty strings.
PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").lower()
MODEL_NAME = os.getenv("MODEL_NAME") or DEFAULT_MODELS.get(PROVIDER, "")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL") or OPENAI_URL

KEY_VARIABLES = ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")
RETRY_IN_RE = re.compile(r"retry in ([\d.]+)s", re.IGNORECASE)
MAX_WAIT_SECONDS = 60

KEY_RE = re.compile(r"\b(?:sk-|AIza)[^\s'\",]+")


class LLMConfigError(ValueError):
    """The model provider is not configured (unknown provider, missing API key)."""


def _api_key(variable: str) -> str:
    key = (os.getenv(variable) or "").strip()
    if not key:
        raise LLMConfigError(f"{variable} is not set. Add it to .env, then run: docker compose up -d")
    return key


def gemini_api_key() -> str:
    return _api_key("GEMINI_API_KEY")


def openai_api_key() -> str:
    """Only OpenAI itself insists on a key; other compatible servers may not need one."""
    if OPENAI_BASE_URL.rstrip("/") == OPENAI_URL:
        return _api_key("OPENAI_API_KEY")
    return (os.getenv("OPENAI_API_KEY") or "").strip() or "not-needed"


def safe_error(exc: Exception) -> str:
    """Error text for API responses: short for rate limits, and never containing an API key."""
    text = str(exc)
    if "RESOURCE_EXHAUSTED" in text or "Error code: 429" in text:
        wait = RETRY_IN_RE.search(text)
        when = f"in about {float(wait[1]):.0f} s" if wait else "later"
        return f"The model provider's rate limit or quota was reached. Try again {when}."
    for variable in KEY_VARIABLES:
        key = (os.getenv(variable) or "").strip()
        if len(key) > 8:
            text = text.replace(key, "***")
    return KEY_RE.sub("***", text)


def with_rate_limit_retry(call, attempts: int = 3):
    """Run call(). If the provider says "retry in Ns" (free-tier limits), wait that long and retry."""
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except Exception as exc:
            wait = RETRY_IN_RE.search(str(exc))
            if attempt == attempts or not wait or float(wait[1]) > MAX_WAIT_SECONDS:
                raise
            time.sleep(float(wait[1]) + 1)


def reply_text(message) -> str:
    """The text of a model reply. Some models (Gemini) return a list of content blocks, not a string."""
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b if isinstance(b, str) else b.get("text", "") for b in content)


def get_chat_model(json_mode: bool = False):
    """Return a LangChain chat model for the configured provider, as deterministic as it allows."""
    if PROVIDER == "gemini":
        # Google's own client, not its OpenAI-compatible endpoint: Gemini 3+ rejects a tool-calling
        # loop unless each "thought signature" is sent back, which only this client does.
        # No temperature: Gemini 3.5+ has deprecated it.
        from langchain_google_genai import ChatGoogleGenerativeAI

        extra = {"response_mime_type": "application/json"} if json_mode else {}
        return ChatGoogleGenerativeAI(
            model=MODEL_NAME, google_api_key=gemini_api_key(), timeout=60, max_retries=2, **extra
        )
    if PROVIDER == "openai":
        from langchain_openai import ChatOpenAI

        extra = {"model_kwargs": {"response_format": {"type": "json_object"}}} if json_mode else {}
        if OPENAI_BASE_URL.rstrip("/") == OPENAI_URL:
            # OpenAI's current models reject tool calls (on Chat Completions) and temperature
            # unless reasoning is off. Other servers may not know the parameter, so skip it there.
            extra["reasoning_effort"] = "none"
        return ChatOpenAI(
            model=MODEL_NAME,
            base_url=OPENAI_BASE_URL,
            api_key=openai_api_key(),
            temperature=0,
            timeout=60,
            use_responses_api=False,
            **extra,
        )
    if PROVIDER == "ollama":
        from langchain_ollama import ChatOllama

        extra = {"format": "json"} if json_mode else {}
        return ChatOllama(base_url=OLLAMA_BASE_URL, model=MODEL_NAME, temperature=0, **extra)
    if PROVIDER == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=MODEL_NAME, temperature=0, max_tokens=1024)
    raise LLMConfigError(f"Unknown LLM_PROVIDER {PROVIDER!r} (use gemini, openai, ollama or anthropic)")
