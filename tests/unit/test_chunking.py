import sys

from conftest import load_service


def chunker():
    load_service("rag-service")
    return sys.modules["app.chunking"].chunk_text


def test_short_text_is_one_chunk():
    assert chunker()("  Hello   world.  ") == ["Hello world."]


def test_empty_text_gives_no_chunks():
    assert chunker()("") == [] and chunker()(None) == []


def test_long_text_is_split_with_overlap_and_no_chunk_exceeds_limit():
    sentences = [f"Sentence number {i} talks about electric vehicles and batteries." for i in range(40)]
    chunks = chunker()(" ".join(sentences), max_chars=300, overlap=60)
    assert len(chunks) > 3
    assert all(len(c) <= 300 + 60 for c in chunks)
    # consecutive chunks share some words (overlap keeps context across the boundary)
    assert set(chunks[0].split()[-4:]) & set(chunks[1].split())


def test_single_giant_sentence_is_hard_split():
    chunks = chunker()("x" * 2000, max_chars=700)
    assert len(chunks) >= 3 and all(len(c) <= 700 + 120 for c in chunks)
