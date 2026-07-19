from __future__ import annotations

from pathlib import Path
from typing import Any


class DocumentParseError(RuntimeError):
    pass


def parse_document(path: str | Path) -> list[dict[str, Any]]:
    document_path = Path(path)
    suffix = document_path.suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(document_path)
    if suffix == ".docx":
        return parse_docx(document_path)
    raise DocumentParseError("仅支持 PDF 和 DOCX 文件")


def parse_pdf(path: Path) -> list[dict[str, Any]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise DocumentParseError("缺少 PDF 解析依赖 pypdf") from exc

    try:
        reader = PdfReader(str(path))
        pages = [
            {"page": index + 1, "text": normalize_text(page.extract_text() or "")}
            for index, page in enumerate(reader.pages)
        ]
    except Exception as exc:
        raise DocumentParseError(f"PDF 解析失败：{exc}") from exc
    pages = [page for page in pages if page["text"]]
    if not pages:
        raise DocumentParseError("PDF中没有可提取文字，扫描版PDF需要OCR")
    return pages


def parse_docx(path: Path) -> list[dict[str, Any]]:
    try:
        from docx import Document
    except ImportError as exc:
        raise DocumentParseError("缺少 Word 解析依赖 python-docx") from exc

    try:
        document = Document(str(path))
        paragraphs = [normalize_text(item.text) for item in document.paragraphs]
        text = "\n".join(item for item in paragraphs if item)
    except Exception as exc:
        raise DocumentParseError(f"Word解析失败：{exc}") from exc
    if not text:
        raise DocumentParseError("Word文档中没有可提取文字")
    return [{"page": 1, "text": text}]


def normalize_text(value: str) -> str:
    lines = [" ".join(line.split()) for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line).strip()

