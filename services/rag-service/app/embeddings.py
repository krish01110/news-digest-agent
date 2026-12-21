"""Embedding providers behind one tiny interface: embed_documents / embed_query.

    EMBEDDING_PROVIDER=ollama  (default) EMBEDDING_MODEL=nomic-embed-text, runs locally
    EMBEDDING_PROVIDER=openai  OpenAI-compatible /embeddings endpoint
    EMBEDDING_PROVIDER=hash    dependency-free hashed bag-of-words; used by tests and CI
                               so the pipeline can run without a model server
"""
import hashlib
import math
import os
import re

PROVIDER = os.getenv("EMBEDDING_PROVIDER", "ollama").lower()
MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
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
    if PROVIDER == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(model=MODEL, base_url=OLLAMA_BASE_URL)
    if PROVIDER == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(
            model=MODEL,
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key=os.getenv("OPENAI_API_KEY", "not-needed"),
        )
    raise ValueError(f"Unknown EMBEDDING_PROVIDER {PROVIDER!r} (use ollama, openai or hash)")
