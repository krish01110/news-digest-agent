import httpx
from fastapi.testclient import TestClient


def entry(title, source=None, link="https://example.com/a"):
    e = {"title": title, "link": link, "published": "Thu, 26 Nov 2026 06:14:16 GMT"}
    if source:
        e["source"] = {"title": source}
    return e


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>ISRO launches new satellite - The Hindu</title><link>https://x/1</link>
<source url="https://thehindu.com">The Hindu</source></item>
</channel></rss>"""
EMPTY_RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>"""


def test_clean_text_strips_html_and_entities(news):
    _, rss = news
    assert rss.clean_text("<b>EVs</b> &amp;   batteries\n rise") == "EVs & batteries rise"
    assert rss.clean_text(None) == ""


def test_parse_entries_strips_source_suffix(news):
    _, rss = news
    [h] = rss.parse_entries([entry("EV sales jump 20% - Reuters", "Reuters")], 10)
    assert h["title"] == "EV sales jump 20%"
    assert h["source"] == "Reuters"


def test_parse_entries_drops_exact_duplicates_case_insensitively(news):
    _, rss = news
    out = rss.parse_entries([entry("EV sales jump"), entry("ev SALES jump"), entry("")], 10)
    assert [h["title"] for h in out] == ["EV sales jump"]


def test_parse_entries_drops_near_duplicates_from_other_outlets(news):
    _, rss = news
    entries = [
        entry("Ultraviolette breaks ground on ₹779 crore Hosur factory, targets 2.5 lakh units annually"),
        entry("Ultraviolette breaks ground on ₹779 crore electric vehicle plant in Hosur"),
        entry("Royal Enfield signs ₹1,000 crore MoU with Tamil Nadu government for EV expansion"),
    ]
    out = rss.parse_entries(entries, 10, topic="electric vehicles")
    assert len(out) == 2
    assert out[1]["title"].startswith("Royal Enfield")


def test_parse_entries_keeps_different_stories_on_the_same_topic(news):
    _, rss = news
    entries = [
        entry("Tata electric vehicles sales rise in October"),
        entry("Ola electric vehicles recall announced over battery fires"),
    ]
    assert len(rss.parse_entries(entries, 10, topic="electric vehicles")) == 2


def test_parse_entries_respects_limit(news):
    _, rss = news
    words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima".split()
    entries = [entry(f"{w} {w}2 {w}3 {w}4 headline") for w in words]
    assert len(rss.parse_entries(entries, 5)) == 5


def test_fetch_falls_back_to_bing_when_google_rate_limits(news, monkeypatch):
    _, rss = news
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        status = 429 if "google" in url else 200
        return httpx.Response(status, content=RSS, request=httpx.Request("GET", url))

    monkeypatch.setattr(rss.httpx, "get", fake_get)
    out = rss.fetch_headlines("ISRO", 5)
    assert [h["title"] for h in out] == ["ISRO launches new satellite"]
    assert len(calls) == 2 and "bing" in calls[1]


def test_fetch_returns_empty_list_when_feeds_find_nothing(news, monkeypatch):
    _, rss = news
    monkeypatch.setattr(
        rss.httpx, "get", lambda url, **kw: httpx.Response(200, content=EMPTY_RSS, request=httpx.Request("GET", url))
    )
    assert rss.fetch_headlines("qwxzplk", 5) == []


def test_news_endpoint_returns_502_when_every_feed_fails(news, monkeypatch):
    main, rss = news

    def boom(url, **kwargs):
        raise httpx.ConnectError("offline", request=httpx.Request("GET", url))

    monkeypatch.setattr(rss.httpx, "get", boom)
    r = TestClient(main.app).get("/news", params={"topic": "ISRO"})
    assert r.status_code == 502
    assert "RSS feed unavailable" in r.json()["detail"]


def test_news_endpoint_validates_topic(news):
    main, _ = news
    client = TestClient(main.app)
    assert client.get("/news", params={"topic": "a"}).status_code == 422
    assert client.get("/news").status_code == 422
    assert client.get("/health").json() == {"status": "ok", "service": "news-service"}
