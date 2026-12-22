"""Embedding providers behind one tiny interface: embed_documents / embed_query.

    EMBEDDING_PROVIDER=gemini  (default) gemini-embedding-001
    EMBEDDING_PROVIDER=openai  text-embedding-3-small, or any OpenAI-compatible endpoint
    EMBEDDING_PROVIDER=ollama  nomic-embed-text, runs locally
    EMBEDDING_PROVIDER=hash    dependency-free hashed bag-of-words; used by tests and CI
                               so the pipeline can run without a model server

EMBEDDING_MODEL is optional; left empty, it is the provider's default above.
"""
import hashlib
import math
import os
import re

from .llm import OLLAMA_BASE_URL, OPENAI_BASE_URL, gemini_api_key, openai_api_key

DEFAULT_MODELS = {
    "gemini": "gemini-embedding-001",
    "openai": "text-embedding-3-small",
    "ollama": "nomic-embed-text",
}
PROVIDER = (os.getenv("EMBEDDING_PROVIDER") or "gemini").lower()
MODEL = os.getenv("EMBEDDING_MODEL") or DEFAULT_MODELS.get(PROVIDER, "")
WORD_RE = re.compile(r"[^\W_]+")


class HashEmbeddings:
    """Hashing-trick bag of words (unigrams + bigrams), L2-normalised. Deterministic."""

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        words = [w.lower() for w in WORD_RE.findall(text)]
        grams = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
        vec = [0.0] * self.dim
        for gram in grams:
            h = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def get_embeddings():
    if PROVIDER == "hash":
        return HashEmbeddings()
    if PROVIDER == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(model=MODEL, google_api_key=gemini_api_key())
    if PROVIDER == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(model=MODEL, base_url=OLLAMA_BASE_URL)
    if PROVIDER == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(
            model=MODEL,
            base_url=OPENAI_BASE_URL,
            api_key=openai_api_key(),
            timeout=60,
            # Chunks are far below the token limit; send plain text, which every server accepts.
            check_embedding_ctx_length=False,
        )
    raise ValueError(f"Unknown EMBEDDING_PROVIDER {PROVIDER!r} (use gemini, openai, ollama or hash)")
