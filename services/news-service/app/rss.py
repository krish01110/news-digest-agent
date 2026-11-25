"""Fetch and clean news headlines from public RSS feeds (no API key needed).

Google News is the primary feed. If it fails or rate-limits us (HTTP 429), Bing News RSS
is used as a backup. Results are cached briefly so repeated demo queries don't hammer
the feeds.
"""
import html
import logging
import re
import time

import feedparser
import httpx

log = logging.getLogger("news")

FEEDS = [
    ("google-news", "https://news.google.com/rss/search", {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"}),
    ("bing-news", "https://www.bing.com/news/search", {"format": "rss"}),
]
HEADERS = {"User-Agent": "news-digest-agent/0.1 (student project)"}
CACHE_TTL = 120  # seconds

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")

_cache: dict[tuple[str, int], tuple[float, list[dict]]] = {}


def clean_text(text: str | None) -> str:
    """Strip HTML tags/entities and collapse whitespace."""
    text = TAG_RE.sub(" ", text or "")
    return SPACE_RE.sub(" ", html.unescape(text)).strip()


def _source_of(entry) -> str | None:
    source = entry.get("source") or entry.get("news_source")
    if isinstance(source, dict):  # Google News: <source url="...">Name</source>
        source = source.get("title")
    return clean_text(source) or None


def parse_entries(entries, limit: int) -> list[dict]:
    """Clean and de-duplicate feed entries."""
    seen: set[str] = set()
    headlines: list[dict] = []
    for entry in entries:
        title = clean_text(entry.get("title"))
        source = _source_of(entry)

        # Google News titles look like "Headline - Source"; drop the suffix.
        if source and title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")].strip()

        key = title.lower()
        if not title or key in seen:
            continue
        seen.add(key)

        headlines.append(
            {
                "title": title,
                "source": source,
                "link": entry.get("link", ""),
                "published": entry.get("published"),
            }
        )
        if len(headlines) >= limit:
            break
    return headlines


def fetch_headlines(topic: str, limit: int = 10) -> list[dict]:
    """Return up to `limit` cleaned headlines for a topic. Raises httpx.HTTPError if all feeds fail."""
    key = (topic.lower(), limit)
    cached = _cache.get(key)
    if cached and time.time() - cached[0] < CACHE_TTL:
        return cached[1]

    last_error: Exception | None = None
    any_feed_ok = False
    for name, url, params in FEEDS:
        try:
            response = httpx.get(
                url, params={"q": topic, **params}, headers=HEADERS, timeout=10, follow_redirects=True
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("%s failed (%s), trying next feed", name, exc)
            last_error = exc
            continue

        any_feed_ok = True
        headlines = parse_entries(feedparser.parse(response.content).entries, limit)
        log.info("%s returned %d headlines for %r", name, len(headlines), topic)
        if headlines:
            _cache[key] = (time.time(), headlines)
            return headlines
        # Empty result: try the next feed before concluding there is no news.

    if any_feed_ok:
        return []  # feeds answered but found nothing: a genuine "no news" result
    raise last_error or httpx.HTTPError("No feeds configured")
