from __future__ import annotations

from pathlib import Path
from typing import Any


class DocumentParseError(RuntimeError):
    pass


def parse_document(path: str | Path) -> list[dict[str, Any]]:
    document_path = Path(path)
    suffix = document_path.suffix.lower()
    if suffix in (".xlsx", ".csv"):
        return parse_table(document_path)
    if suffix == ".pdf":
        return parse_pdf(document_path)
    if suffix == ".docx":
        return parse_docx(document_path)
    if suffix == ".txt":
        return parse_txt(document_path)
    raise DocumentParseError("仅支持 PDF、DOCX、TXT、CSV 和 XLSX 文件")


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
        from docx.table import Table
    except ImportError as exc:
        raise DocumentParseError("缺少 Word 解析依赖 python-docx") from exc

    try:
        document = Document(str(path))
        blocks = []
        for block in document.iter_inner_content():
            if isinstance(block, Table):
                blocks.extend(
                    " | ".join(normalize_text(cell.text) for cell in row.cells)
                    for row in block.rows
                )
            else:
                blocks.append(normalize_text(block.text))
        text = "\n".join(item for item in blocks if item)
    except Exception as exc:
        raise DocumentParseError(f"Word解析失败：{exc}") from exc
    if not text:
        raise DocumentParseError("Word文档中没有可提取文字")
    return [{"page": 1, "text": text}]


def parse_txt(path: Path) -> list[dict[str, Any]]:
    try:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = path.read_text(encoding="gb18030")
        text = normalize_text(text)
    except Exception as exc:
        raise DocumentParseError(f"TXT解析失败：{exc}") from exc
    if not text:
        raise DocumentParseError("TXT文件中没有可提取文字")
    return [{"page": 1, "text": text}]


def normalize_text(value: str) -> str:
    lines = [" ".join(line.split()) for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


def parse_table(path):
    from app.product_archive import tables, xlsx
    from types import SimpleNamespace

    try:
        if path.stat().st_size > 5 * 1024**2:
            raise ValueError("表格最大 5 MB")
        pages = []
        with path.open("rb") as stream:
            sheets = (
                xlsx(stream.read(), knowledge=True)
                if path.suffix.lower() == ".xlsx"
                else tables(SimpleNamespace(filename=path.name, file=stream))
            )
            for name, rows in sheets:
                headers = [h.strip() for h in rows[0][1]]
                if (
                    not headers
                    or len(headers) > 26
                    or not all(headers)
                    or len(set(headers)) != len(headers)
                ):
                    raise ValueError("首行需有非空且不重复的列名，最多 26 列")
                if len(rows) < 2:
                    raise ValueError("表格没有数据行")
                for n, row in rows[1:]:
                    if len(row) != len(headers):
                        raise ValueError(f"第 {n} 行列数与表头不符")
                    fields = " ｜ ".join(
                        f"{k}={v.strip() or '（空）'}" for k, v in zip(headers, row)
                    )
                    text = f"【{name} · 第 {n} 行】" + fields
                    if len(text) > 4000 or len(pages) >= 2000:
                        raise ValueError("每行最多 4000 字，每批最多 2000 行")
                    pages.append({"page": int(n), "text": text})
        if not pages:
            raise ValueError("没有可读取的表格")
        return pages
    except Exception as exc:
        raise DocumentParseError(
            "表格解析失败，请检查格式、表头、公式和文件大小"
        ) from exc
