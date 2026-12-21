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
WORD_RE = re.compile(r"[^\W_]+(?:[.'][^\W_]+)*")

# Two headlines count as the same story when this share of the shorter one's
# content words also appear in the other (topic words are ignored, since every
# headline for a topic shares them).
NEAR_DUP_OVERLAP = 0.6
MIN_WORDS_FOR_NEAR_DUP = 4
STOPWORDS = {
    "a", "an", "and", "the", "of", "on", "in", "at", "to", "for", "from", "with", "by", "as",
    "is", "are", "was", "were", "be", "its", "it", "this", "that", "after", "over", "into",
}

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


def snippet_of(entry, title: str, source: str | None) -> str:
    """The feed's own description, minus the headline/source it often just repeats."""
    snippet = clean_text(entry.get("summary") or entry.get("description"))
    if snippet.lower().startswith(title.lower()):
        snippet = snippet[len(title):].strip(" -:\u00a0")
    if not snippet or (source and snippet.lower() == source.lower()):
        return ""
    return snippet


def content_words(title: str, ignore: set[str] = frozenset()) -> set[str]:
    """Lower-cased words of a title, minus stopwords and `ignore` (the topic's words)."""
    words = {w.lower() for w in WORD_RE.findall(title)}
    return {w for w in words if w not in STOPWORDS and w not in ignore}


def is_near_duplicate(words: set[str], seen: list[set[str]]) -> bool:
    """True if `words` mostly overlaps the words of a headline we already kept."""
    if len(words) < MIN_WORDS_FOR_NEAR_DUP:
        return False
    for other in seen:
        if len(other) < MIN_WORDS_FOR_NEAR_DUP:
            continue
        if len(words & other) / min(len(words), len(other)) >= NEAR_DUP_OVERLAP:
            return True
    return False


def parse_entries(entries, limit: int, topic: str = "") -> list[dict]:
    """Clean and de-duplicate feed entries (exact and near-duplicate titles)."""
    topic_words = content_words(topic)
    seen: set[str] = set()
    seen_words: list[set[str]] = []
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
        words = content_words(title, topic_words)
        if is_near_duplicate(words, seen_words):
            log.debug("dropping near-duplicate headline: %s", title)
            continue
        seen.add(key)
        seen_words.append(words)

        headlines.append(
            {
                "title": title,
                "source": source,
                "link": entry.get("link", ""),
                "published": entry.get("published"),
                "summary": snippet_of(entry, title, source) or None,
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
        headlines = parse_entries(feedparser.parse(response.content).entries, limit, topic)
        log.info("%s returned %d headlines for %r", name, len(headlines), topic)
        if headlines:
            _cache[key] = (time.time(), headlines)
            return headlines
        # Empty result: try the next feed before concluding there is no news.

    if any_feed_ok:
        return []  # feeds answered but found nothing: a genuine "no news" result
    raise last_error or httpx.HTTPError("No feeds configured")
