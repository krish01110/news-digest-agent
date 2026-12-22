"""Hot topics from today's top stories (no API key, no model call).

Google News groups each top story with the same story from other outlets. The phrase those
outlets have in common ("Crew-13 Dragon", "Supreme Court") names what the story is about.
"""
import logging
import re
import time
from collections import Counter, defaultdict

import feedparser
import httpx

from .rss import HEADERS, STOPWORDS, WORD_RE, clean_text

log = logging.getLogger("news.trending")

TOP_STORIES = ("https://news.google.com/rss", {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
CACHE_TTL = 600  # seconds
MIN_OUTLETS = 3  # a phrase must appear in this many headlines about the story
MAX_WORDS = 3
ENOUGH_PHRASES = 10  # single words are vaguer, so they only fill up a shorter list
LENGTH_BONUS = {1: 1.0, 2: 1.9, 3: 2.3}  # prefer "Supreme Court" over "Court" when both are common

LINK_RE = re.compile(r"<a[^>]*>(.*?)</a>", re.S)
# A topic never runs across punctuation, a dash between clauses, or a possessive.
CLAUSE_RE = re.compile(r"[:;,|!?()\"\u201c\u201d\u2018]|\s[-\u2013\u2014]\s|['\u2019]s\b|\.\s")
# Headline words that say nothing about the subject.
FILLER = STOPWORDS | set("""
    but not no or how why what who when where which will can could should would has have had do does did
    he she his her him they them their you your we our i my new latest live update updates today says said say
    news watch video photos here check list top first last big day days year years amid before during while up
    down out off about more than all may gets get make makes set key just now against under between back still
    only one two three four five six seven eight nine ten tells told calls called seeks asks warns details know
    everything explained full report reports see time date match highlights score so if then also being been via
    india indian government box office stock january february march april june july august september october
    november december monday tuesday wednesday thursday friday saturday sunday
""".split())

_cache: tuple[float, list[dict]] | None = None


def story_topic(headlines: list[str]) -> str | None:
    """The phrase most of a story's headlines share, or None if they share nothing specific."""
    outlets: Counter[str] = Counter()
    spellings: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for headline in headlines:
        found = set()
        for clause in CLAUSE_RE.split(headline):
            words = WORD_RE.findall(clause)
            for size in range(1, MAX_WORDS + 1):
                for i in range(len(words) - size + 1):
                    phrase = words[i:i + size]
                    if any(w.lower() in FILLER or w[0].isdigit() for w in phrase):
                        continue
                    key = " ".join(phrase).lower()
                    found.add(key)
                    spellings[key][" ".join(phrase)] += 1
        outlets.update(found)

    best, best_score = None, 0.0
    for key, count in outlets.items():
        spelling = spellings[key].most_common(1)[0][0]
        size = len(key.split())
        if count < MIN_OUTLETS or not any(c.isupper() for c in spelling) or len(key) < 4:
            continue
        score = count * LENGTH_BONUS[size]
        if score > best_score:
            best, best_score = spelling, score
    return best


def topics_from(entries, limit: int) -> list[dict]:
    """Topics in feed order (biggest story first), without repeats; single words only fill gaps."""
    phrases, words, seen = [], [], set()
    for entry in entries:
        headlines = [clean_text(t) for t in LINK_RE.findall(entry.get("summary") or "")]
        topic = story_topic(headlines)
        if not topic or topic.lower() in seen:
            continue
        seen.add(topic.lower())
        (phrases if " " in topic else words).append({"topic": topic, "headline": headlines[0]})
    return (phrases + words[:max(0, ENOUGH_PHRASES - len(phrases))])[:limit]


def trending_topics(limit: int = 15) -> list[dict]:
    """Current hot topics. Serves the last good list if the feed is down; raises httpx.HTTPError if there is none."""
    global _cache
    if _cache and time.time() - _cache[0] < CACHE_TTL:
        return _cache[1][:limit]
    url, params = TOP_STORIES
    try:
        response = httpx.get(url, params=params, headers=HEADERS, timeout=10, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        if _cache:
            log.warning("top stories unavailable (%s), serving the last list", exc)
            return _cache[1][:limit]
        raise
    topics = topics_from(feedparser.parse(response.content).entries, 30)
    log.info("found %d trending topics", len(topics))
    if topics:
        _cache = (time.time(), topics)
    return topics[:limit]
