"""Best-effort article text extraction for news links.

Google News RSS links are encoded redirects, so they are decoded first. Many publishers
block bots, so every failure degrades quietly to "snippet only" (the headline text) and the
chunk is labelled so. Links are checked against private/loopback addresses before any
request, including after each redirect (SSRF guard).
"""
import ipaddress
import logging
import socket
from urllib.parse import parse_qs, urlparse

import httpx

log = logging.getLogger("rag.extract")

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; news-digest-agent/0.2)"}
MAX_BYTES = 1_500_000
MAX_REDIRECTS = 5
MIN_TEXT_CHARS = 300
BLOCK_MARKERS = ("enable javascript", "security service", "access denied", "are you a robot", "captcha")


def is_public_url(url: str) -> bool:
    """True only for http(s) URLs whose host resolves exclusively to public addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False
    return all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def resolve_link(link: str) -> str | None:
    """Turn a feed link into the publisher URL, or None if it can't be resolved."""
    host = (urlparse(link).hostname or "").lower()
    if host.endswith("news.google.com"):
        try:
            from googlenewsdecoder import gnewsdecoder

            result = gnewsdecoder(link, interval=0.5)
            return result.get("decoded_url") if result.get("success") else None
        except Exception as exc:  # network error, Google changed its format...
            log.info("google link decode failed: %s", exc)
            return None
    if host.endswith("bing.com"):
        target = parse_qs(urlparse(link).query).get("url")
        return target[0] if target else None
    return link


def looks_blocked(text: str) -> bool:
    head = text[:600].lower()
    return len(text) < MIN_TEXT_CHARS or any(marker in head for marker in BLOCK_MARKERS)


def fetch_article_text(link: str) -> str | None:
    """Return the main article text for a feed link, or None when it can't be had."""
    import trafilatura

    url = resolve_link(link)
    try:
        with httpx.Client(headers=HEADERS, timeout=8, follow_redirects=False) as client:
            for _ in range(MAX_REDIRECTS + 1):
                if not url or not is_public_url(url):
                    return None
                response = client.get(url)
                if response.is_redirect and response.next_request is not None:
                    url = str(response.next_request.url)
                    continue
                if response.status_code != 200 or len(response.content) > MAX_BYTES:
                    return None
                text = trafilatura.extract(response.text, include_comments=False, include_tables=False)
                return text if text and not looks_blocked(text) else None
    except Exception as exc:
        log.info("article fetch failed for %s: %s", link, exc)
    return None
