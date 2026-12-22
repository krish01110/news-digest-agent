"""Qdrant-backed vector store for news chunks (cosine similarity, payload filter by topic)."""
import logging
import os
import threading
import uuid
from functools import cached_property

from qdrant_client import QdrantClient, models

from .llm import with_rate_limit_retry

log = logging.getLogger("rag.store")

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
COLLECTION_PREFIX = "news_chunks"


def chunk_id(topic: str, link: str, index: int) -> str:
    """Deterministic id, so re-ingesting the same article never duplicates it."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{topic}|{link}|{index}"))


class VectorStore:
    def __init__(self, load_embeddings, url: str = QDRANT_URL):
        self._load_embeddings = load_embeddings
        self.client = QdrantClient(":memory:") if url == ":memory:" else QdrantClient(url=url, timeout=20)
        self._collection: str | None = None
        self._lock = threading.Lock()

    @cached_property
    def embeddings(self):
        """Built on first use, so the service starts and reports health without an API key."""
        return self._load_embeddings()

    @property
    def collection(self) -> str:
        """Collection named after the embedding dimension, so switching models can't corrupt it."""
        if self._collection is None:
            with self._lock:
                if self._collection is None:
                    dim = len(with_rate_limit_retry(lambda: self.embeddings.embed_query("dimension probe")))
                    name = f"{COLLECTION_PREFIX}_{dim}"
                    if not self.client.collection_exists(name):
                        try:
                            self.client.create_collection(
                                name,
                                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
                            )
                        except Exception as exc:  # another replica created it first
                            log.info("create_collection: %s", exc)
                    try:
                        self.client.create_payload_index(name, "topic", models.PayloadSchemaType.KEYWORD)
                    except Exception as exc:
                        log.info("payload index: %s", exc)
                    self._collection = name
        return self._collection

    def ping(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:
            return False

    def existing(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        try:
            found = self.client.retrieve(self.collection, ids=ids, with_payload=False, with_vectors=False)
        except Exception:  # collection not there yet
            return set()
        return {str(p.id) for p in found}

    def upsert(self, items: list[dict]) -> int:
        """items: [{"id", "text", "payload"}]. Embeds the text and stores it."""
        if not items:
            return 0
        vectors = with_rate_limit_retry(lambda: self.embeddings.embed_documents([i["text"] for i in items]))
        points = [
            models.PointStruct(id=i["id"], vector=v, payload={**i["payload"], "text": i["text"]})
            for i, v in zip(items, vectors, strict=True)  # one vector per chunk, or fail
        ]
        self.client.upsert(self.collection, points=points)
        return len(points)

    def search(self, query: str, topic: str | None = None, k: int = 5, per_doc: int = 2) -> list[dict]:
        """Top-k chunks by similarity; at most `per_doc` chunks per article for diverse context."""
        query_filter = None
        if topic:
            query_filter = models.Filter(
                must=[models.FieldCondition(key="topic", match=models.MatchValue(value=topic))]
            )
        vector = with_rate_limit_retry(lambda: self.embeddings.embed_query(query))
        hits = self.client.query_points(
            self.collection,
            query=vector,
            query_filter=query_filter,
            limit=max(k * 3, k),
            with_payload=True,
        ).points
        results: list[dict] = []
        per_link: dict[str, int] = {}
        for hit in hits:
            payload = hit.payload or {}
            link = payload.get("link", "")
            if per_link.get(link, 0) >= per_doc:
                continue
            per_link[link] = per_link.get(link, 0) + 1
            results.append({"score": round(float(hit.score), 4), **payload})
            if len(results) >= k:
                break
        return results

    def count(self, topic: str | None = None) -> int:
        query_filter = None
        if topic:
            query_filter = models.Filter(
                must=[models.FieldCondition(key="topic", match=models.MatchValue(value=topic))]
            )
        return self.client.count(self.collection, count_filter=query_filter, exact=True).count
