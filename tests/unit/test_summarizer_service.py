import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

PASSAGES = [
    {"text": "Honda India chief says resale value and battery costs hold back EV adoption.", "source": "Telegraph"},
    {"text": "Hyundai will debut a new electric SUV in January 2027.", "source": "Gaadiwaadi"},
]


def fake_llm(reply):
    return lambda **kw: SimpleNamespace(invoke=lambda prompt: SimpleNamespace(content=reply))


def test_bullets_get_citations_and_markers_are_stripped(summarizer, monkeypatch):
    reply = "- Battery costs and resale value hold back EV adoption [1]\n- A new Hyundai electric SUV arrives in 2027 [2]"
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(reply))
    body = TestClient(summarizer.app).post(
        "/summarize", json={"topic": "EVs", "passages": PASSAGES, "bullets": 2}).json()
    assert body["grounded"] is True
    assert body["bullets"] == ["Battery costs and resale value hold back EV adoption.",
                               "A new Hyundai electric SUV arrives in 2027."]
    assert body["citations"] == [[1], [2]]


def test_missing_or_invalid_markers_are_attributed_by_word_overlap(summarizer, monkeypatch):
    reply = "- Hyundai plans a new electric SUV debut [7]\n- Resale value worries slow EV adoption"
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(reply))
    body = TestClient(summarizer.app).post(
        "/summarize", json={"topic": "EVs", "passages": PASSAGES, "bullets": 2}).json()
    assert body["citations"] == [[2], [1]]


def test_unrelated_bullet_gets_no_citation(summarizer):
    bullets, citations = summarizer.split_citations(
        ["Cricket world cup final tonight"], [summarizer.Passage(**p) for p in PASSAGES])
    assert citations == [[]]


def test_headlines_only_mode_still_works(summarizer, monkeypatch):
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm("- One\u2026 two three\n- Another bullet here"))
    body = TestClient(summarizer.app).post(
        "/summarize", json={"topic": "x", "headlines": ["H1", "H2"], "bullets": 2}).json()
    assert body["grounded"] is False and body["citations"] == [[], []]


def test_requires_headlines_or_passages(summarizer):
    r = TestClient(summarizer.app).post("/summarize", json={"topic": "x"})
    assert r.status_code == 422


def test_returns_503_when_model_is_down(summarizer, monkeypatch):
    def down(**kw):
        raise ConnectionError("model server down")
    monkeypatch.setattr(summarizer, "get_chat_model", down)
    r = TestClient(summarizer.app).post("/summarize", json={"topic": "x", "headlines": ["H1"]})
    assert r.status_code == 503 and "SLM unavailable" in r.json()["detail"]


def test_removing_markers_leaves_clean_punctuation(summarizer):
    tidy = summarizer.tidy
    assert tidy("Prices fell sharply, [1].".replace(" [1]", "")) == "Prices fell sharply."
    assert tidy("Prices fell sharply,") == "Prices fell sharply."
    assert tidy("Prices fell sharply .") == "Prices fell sharply."
    assert tidy("Is it over?") == "Is it over?"
    bullets, _ = summarizer.split_citations(["Battery costs hold back adoption, [1]."], [summarizer.Passage(text="battery costs adoption")])
    assert bullets == ["Battery costs hold back adoption."]


def test_translation_keeps_citations_and_the_marked_phrase(summarizer, monkeypatch):
    reply = json.dumps({"1": "बिक्री <m>तेज़ी से बढ़ी</m>", "2": "लागत घटी [2][1]"})
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(f"```json\n{reply}\n```"))
    r = TestClient(summarizer.app).post(
        "/translate", json={"texts": ["Sales <m>rose fast</m>", "Costs fell [1][2]"]})
    assert r.json()["texts"] == ["बिक्री <m>तेज़ी से बढ़ी</m>", "लागत घटी [2][1]"]


def test_translation_that_loses_a_citation_is_rejected(summarizer, monkeypatch):
    reply = json.dumps({"1": "लागत घटी", "2": "बिक्री <m>बढ़ी", "3": ""})
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(reply))
    r = TestClient(summarizer.app).post(
        "/translate", json={"texts": ["Costs fell [1]", "Sales <m>rose</m>", "x", "missing"]})
    assert r.json()["texts"] == [None, "बिक्री बढ़ी", None, None]


def test_translation_drops_a_citation_the_source_never_had(summarizer, monkeypatch):
    monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(json.dumps({"1": "बिक्री <m>बढ़ी</m> [2]।"})))
    r = TestClient(summarizer.app).post("/translate", json={"texts": ["Sales <m>rose</m>."]})
    assert r.json()["texts"] == ["बिक्री <m>बढ़ी</m>।"]
    assert "citation" not in summarizer.build_prompt(["Sales rose"], "hi")
    assert "citation" in summarizer.build_prompt(["Sales rose [1]"], "hi")


def test_translate_reports_bad_replies_and_bad_requests(summarizer, monkeypatch):
    client = TestClient(summarizer.app)
    for reply in ("Sorry, no.", "{broken}"):
        monkeypatch.setattr(summarizer, "get_chat_model", fake_llm(reply))
        assert client.post("/translate", json={"texts": ["a"]}).status_code == 502
    assert client.post("/translate", json={"texts": []}).status_code == 422
    assert client.post("/translate", json={"texts": ["a"], "language": "xx"}).status_code == 422
