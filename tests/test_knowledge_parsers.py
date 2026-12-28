from __future__ import annotations

from io import BytesIO

from docx import Document

import pytest

from tools.knowledge_base.chunking import chunk_pages
from tools.knowledge_base.parsers import parse_document


def test_parse_docx_and_chunk(tmp_path):
    path = tmp_path / "product.docx"
    document = Document()
    document.add_heading("产品说明", level=1)
    document.add_paragraph("食品级硅胶垫片适合密封和耐高温场景。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "风险等级"
    table.cell(0, 1).text = "响应时限"
    table.cell(1, 0).text = "P0 食品安全"
    table.cell(1, 1).text = "10 分钟内升级"
    document.save(path)

    pages = parse_document(path)
    chunks = chunk_pages(pages, chunk_size=100, overlap=20)

    assert "食品级硅胶垫片" in pages[0]["text"]
    assert "P0 食品安全 | 10 分钟内升级" in pages[0]["text"]
    assert chunks[0]["page"] == 1
    assert "耐高温" in chunks[0]["text"]


def test_parse_pdf_extracts_text(tmp_path):
    path = tmp_path / "policy.pdf"
    path.write_bytes(minimal_pdf("Return policy within 7 days"))

    pages = parse_document(path)

    assert len(pages) == 1
    assert "Return policy within 7 days" in pages[0]["text"]


def test_parse_txt_supports_utf8_and_gb18030(tmp_path):
    utf8_path = tmp_path / "guide.txt"
    utf8_path.write_text("知识库每天02:30自动更新。", encoding="utf-8")
    gb_path = tmp_path / "legacy.txt"
    gb_path.write_bytes("升级群组是CX-Aurora。".encode("gb18030"))

    assert "02:30" in parse_document(utf8_path)[0]["text"]
    assert "CX-Aurora" in parse_document(gb_path)[0]["text"]


def test_chunk_pages_keeps_overlap():
    text = "A" * 150 + "。" + "B" * 150
    chunks = chunk_pages([{"page": 3, "text": text}], chunk_size=180, overlap=30)

    assert len(chunks) == 2
    assert chunks[0]["page"] == 3
    assert chunks[1]["page"] == 3
    assert chunks[0]["text"][-30:] == chunks[1]["text"][:30]


def test_structure_aware_chunking_keeps_paragraphs_together():
    paragraphs = ["A" * 140, "B" * 140, "C" * 140]
    chunks = chunk_pages(
        [{"page": 1, "text": "\n\n".join(paragraphs)}],
        strategy="structure_aware",
        chunk_size=300,
        overlap=0,
    )

    assert chunks[0]["text"] == f"{paragraphs[0]}\n{paragraphs[1]}"
    assert chunks[1]["text"] == paragraphs[2]


def test_chunk_settings_are_validated():
    with pytest.raises(ValueError, match="100到4000"):
        chunk_pages([{"page": 1, "text": "test"}], chunk_size=99)
    with pytest.raises(ValueError, match="重叠长度"):
        chunk_pages([{"page": 1, "text": "test"}], chunk_size=100, overlap=100)


def minimal_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    output = BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for index, value in enumerate(objects, 1):
        offsets.append(output.tell())
        output.write(f"{index} 0 obj\n".encode("ascii"))
        output.write(value)
        output.write(b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return output.getvalue()


def test_table_sources(tmp_path):
    from zipfile import ZipFile
    from tools.knowledge_base.parsers import DocumentParseError

    csv = tmp_path / "demo.csv"
    csv.write_text("编号,规格\n001,软袋\n", encoding="utf-8-sig")
    assert parse_document(csv)[0]["text"] == "【CSV · 第 2 行】编号=001 ｜ 规格=软袋"
    csv.write_text("编号,编号\n001,1", encoding="utf8")
    with pytest.raises(DocumentParseError):
        parse_document(csv)
    book = tmp_path / "demo.xlsx"

    def make(extra="", hidden=""):
        with ZipFile(book, "w") as z:
            z.writestr(
                "xl/workbook.xml",
                '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheet name="样品" r:id="r1"/></workbook>',
            )
            z.writestr(
                "xl/_rels/workbook.xml.rels",
                '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>',
            )
            z.writestr(
                "xl/worksheets/sheet1.xml",
                f'<sheet><row r="1"><c r="A1" t="inlineStr"><is><t>库存</t></is></c></row><row r="5" {hidden}><c r="A5">{extra}<v>18</v></c></row></sheet>',
            )

    make()
    assert parse_document(book)[0]["text"] == "【样品 · 第 5 行】库存=18"
    for extra, hidden in [("<f>9+9</f>", ""), ("", 'hidden="1"')]:
        make(extra, hidden)
        with pytest.raises(DocumentParseError):
            parse_document(book)
