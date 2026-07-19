from __future__ import annotations

from typing import Any


def chunk_pages(
    pages: list[dict[str, Any]],
    *,
    chunk_size: int = 800,
    overlap: int = 120,
) -> list[dict[str, Any]]:
    if chunk_size < 100:
        raise ValueError("chunk_size must be at least 100")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be between 0 and chunk_size")

    chunks: list[dict[str, Any]] = []
    for page in pages:
        text = str(page.get("text") or "").strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(len(text), start + chunk_size)
            if end < len(text):
                boundary = max(text.rfind("\n", start, end), text.rfind("。", start, end))
                if boundary >= start + chunk_size // 2:
                    end = boundary + 1
            content = text[start:end].strip()
            if content:
                chunks.append(
                    {
                        "index": len(chunks),
                        "page": int(page.get("page") or 1),
                        "text": content,
                    }
                )
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks

