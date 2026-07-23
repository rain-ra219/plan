from __future__ import annotations

from typing import Any


def chunk_pages(
    pages: list[dict[str, Any]],
    *,
    chunk_size: int = 800,
    overlap: int = 120,
    strategy: str = "fixed_size",
) -> list[dict[str, Any]]:
    strategy, chunk_size, overlap = normalize_chunk_settings(strategy, chunk_size, overlap)

    chunks: list[dict[str, Any]] = []
    for page in pages:
        text = str(page.get("text") or "").strip()
        if not text:
            continue
        page_number = int(page.get("page") or 1)
        page_chunks = (
            structure_aware_chunks(text, chunk_size, overlap)
            if strategy == "structure_aware"
            else fixed_size_chunks(text, chunk_size, overlap)
        )
        for content in page_chunks:
            chunks.append({"index": len(chunks), "page": page_number, "text": content})
    return chunks


def normalize_chunk_settings(strategy: str, chunk_size: int, overlap: int) -> tuple[str, int, int]:
    normalized_strategy = str(strategy or "fixed_size").strip().lower()
    if normalized_strategy not in {"fixed_size", "structure_aware"}:
        raise ValueError("切块方式仅支持 fixed_size 或 structure_aware")
    normalized_size = int(chunk_size)
    normalized_overlap = int(overlap)
    if normalized_size < 100 or normalized_size > 4000:
        raise ValueError("切块长度必须在100到4000之间")
    if normalized_overlap < 0 or normalized_overlap >= normalized_size:
        raise ValueError("重叠长度必须大于等于0并小于切块长度")
    return normalized_strategy, normalized_size, normalized_overlap


def fixed_size_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        if end < len(text):
            boundary = max(text.rfind("\n", start, end), text.rfind("。", start, end))
            if boundary >= start + chunk_size // 2:
                end = boundary + 1
        content = text[start:end].strip()
        if content:
            chunks.append(content)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def structure_aware_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    units = [line.strip() for line in text.splitlines() if line.strip()]
    if not units:
        return []

    packed: list[str] = []
    current = ""
    for unit in units:
        if len(unit) > chunk_size:
            if current:
                packed.append(current)
                current = ""
            packed.extend(fixed_size_chunks(unit, chunk_size, 0))
            continue
        candidate = f"{current}\n{unit}" if current else unit
        if current and len(candidate) > chunk_size:
            packed.append(current)
            current = unit
        else:
            current = candidate
    if current:
        packed.append(current)

    minimum = max(100, chunk_size // 3)
    if len(packed) > 1 and len(packed[-1]) < minimum:
        merged = f"{packed[-2]}\n{packed[-1]}"
        if len(merged) <= int(chunk_size * 1.5):
            packed[-2:] = [merged]

    if overlap <= 0 or len(packed) < 2:
        return packed
    overlapped = [packed[0]]
    for index in range(1, len(packed)):
        tail = packed[index - 1][-overlap:]
        overlapped.append(f"{tail}\n{packed[index]}".strip())
    return overlapped
