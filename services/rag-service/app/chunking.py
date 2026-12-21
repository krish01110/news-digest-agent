"""Split article text into overlapping, sentence-aligned chunks for embedding."""
import re

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“(])")
SPACE_RE = re.compile(r"\s+")


def chunk_text(text: str, max_chars: int = 700, overlap: int = 120) -> list[str]:
    """Greedy sentence packing up to `max_chars`, carrying `overlap` chars into the next chunk.

    Short text becomes a single chunk. A sentence longer than `max_chars` is hard-split.
    """
    text = SPACE_RE.sub(" ", text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    for sentence in SENTENCE_RE.split(text):
        while len(sentence) > max_chars:
            pieces.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if sentence:
            pieces.append(sentence)

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 1 + len(piece) > max_chars:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            # start the next chunk at a word boundary inside the overlap
            tail = tail[tail.find(" ") + 1 :] if " " in tail else ""
            current = f"{tail} {piece}".strip()
        else:
            current = f"{current} {piece}".strip()
    if current:
        chunks.append(current)
    return chunks
