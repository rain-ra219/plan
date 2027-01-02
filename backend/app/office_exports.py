"""Local deterministic Office exports. No model, network or shared asset history."""

from decimal import Decimal
from io import BytesIO
import re
from unicodedata import east_asian_width
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

NS = "http://schemas.openxmlformats.org"
DOC = NS + "/officeDocument/2006/relationships"
MAIN = NS + "/spreadsheetml/2006/main"
P = NS + "/presentationml/2006/main"
A = NS + "/drawingml/2006/main"


def rels(rows):
    return (
        f'<Relationships xmlns="{NS}/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="{DOC}/{kind}" Target="{path}"/>'
            for i, (kind, path) in enumerate(rows, 1)
        )
        + "</Relationships>"
    )


def office(main, parts, types):
    data = BytesIO()
    parts["_rels/.rels"] = rels([("officeDocument", main)])
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{NS}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(
            f'<Override PartName="/{name}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'
            for name, kind in types.items()
        )
        + "</Types>"
    )
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as z:
        for name, body in parts.items():
            z.writestr(name, body)
    return data.getvalue()


def quotation(q):
    price = Decimal(q["price"])
    total = (price * q["quantity"]).quantize(Decimal("0.01"))
    assert int(total * 100) == int(price * 100) * q["quantity"]
    summary = f"{q['name']}　{q['quantity']} 件 × {price:.2f} 元 = {total:.2f} 元\n核准版 v{q['version']}　{q['by']}　{q['at'][:16].replace('T', ' ')}"

    def cell(addr, txt, style=0):
        return f'<c r="{addr}" s="{style}" t="inlineStr"><is><t>{escape(str(txt))}</t></is></c>'

    rows = [
        cell("A1", "渠道报价单", 1),
        cell(
            "A2",
            f"人民币（元）        核准版 v{q['version']}        {q['at'][:16].replace('T', ' ')}",
        ),
        "".join(
            cell(col + "3", label, 2)
            for col, label in zip(
                "ABCD", ["产品名称", "数量（件）", "单价（元）", "总金额（元）"]
            )
        ),
        cell("A4", q["name"])
        + f'<c r="B4"><v>{q["quantity"]}</v></c><c r="C4" s="3"><v>{price:.2f}</v></c><c r="D4" s="4"><f>ROUND(B4*C4,2)</f><v>{total:.2f}</v></c>',
        cell("A5", "核准人　" + q["by"] + "       来源　组织任务核准记录"),
    ]
    sheet = (
        f'<worksheet xmlns="{MAIN}"><sheetViews><sheetView workbookViewId="0" showGridLines="0"/></sheetViews><cols><col min="1" max="1" width="40" customWidth="1"/><col min="2" max="4" width="21" customWidth="1"/></cols><sheetData>'
        + "".join(
            f'<row r="{i}" ht="{50 if i == 4 else 32}" customHeight="1">{value}</row>'
            for i, value in enumerate(rows, 1)
        )
        + '</sheetData><mergeCells count="3"><mergeCell ref="A1:D1"/><mergeCell ref="A2:D2"/><mergeCell ref="A5:D5"/></mergeCells></worksheet>'
    )
    styles = f'''<styleSheet xmlns="{MAIN}"><fonts count="3"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="16"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FF095D62"/><sz val="12"/><name val="Microsoft YaHei"/></font></fonts>
    <fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF163957"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE0F3F1"/></patternFill></fill></fills>
    <borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
    <cellXfs count="5"><xf xfId="0" fontId="0"><alignment wrapText="1" vertical="center"/></xf><xf xfId="0" fontId="1" fillId="2"/><xf xfId="0" fontId="2" fillId="3"/><xf xfId="0" numFmtId="4" applyNumberFormat="1"/><xf xfId="0" fontId="2" numFmtId="4" applyNumberFormat="1"/></cellXfs>
    <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''
    book = f'<workbook xmlns="{MAIN}" xmlns:r="{DOC}"><sheets><sheet name="渠道报价" sheetId="1" r:id="rId1"/></sheets></workbook>'
    return summary, office(
        "xl/workbook.xml",
        {
            "xl/workbook.xml": book,
            "xl/styles.xml": styles,
            "xl/worksheets/sheet1.xml": sheet,
            "xl/_rels/workbook.xml.rels": rels(
                [("worksheet", "worksheets/sheet1.xml"), ("styles", "styles.xml")]
            ),
        },
        {
            "xl/workbook.xml": "spreadsheetml.sheet.main",
            "xl/styles.xml": "spreadsheetml.styles",
            "xl/worksheets/sheet1.xml": "spreadsheetml.worksheet",
        },
    )


def paragraphs(text, width):
    result = []
    for p in text.splitlines():
        current = ""
        length = 0
        for word in re.findall(
            r"\d+(?:\.\d+)?\s*(?:mL|ml|克|千克|毫升)|[a-zA-Z0-9][a-zA-Z0-9_-]*|.",
            p.strip(),
        ):
            size = sum(2 if east_asian_width(c) in "WF" else 1 for c in word)
            if (
                current
                and length + size > 2 * width
                and word not in "。，、；：”？！）"
            ):
                result.append(current.strip())
                current = ""
                length = 0
            current += word
            length += size
        if current.strip():
            result.append(current.strip())
    return result


def pdf(title, text, cover=None):
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (
        DictionaryObject as D,
        NameObject as N,
        ArrayObject,
        NumberObject,
        TextStringObject,
        DecodedStreamObject,
    )

    writer = PdfWriter()

    def obj(**opts):
        return D(
            {N("/" + k): N("/" + v) if type(v) is str else v for k, v in opts.items()}
        )

    cid = obj(
        Type="Font",
        Subtype="CIDFontType0",
        BaseFont="STSong-Light",
        CIDSystemInfo=obj(
            Registry=TextStringObject("Adobe"),
            Ordering=TextStringObject("GB1"),
            Supplement=NumberObject(4),
        ),
    )
    font = obj(
        Type="Font",
        Subtype="Type0",
        BaseFont="STSong-Light",
        Encoding="UniGB-UCS2-H",
        DescendantFonts=ArrayObject([cid]),
    )
    lines = paragraphs(text, 36)
    scale = 13 if cover else 28
    for i in range(0, len(lines), scale):
        page = writer.add_blank_page(width=595, height=842)
        resources = obj(Font=obj(F1=font))
        page[N("/Resources")] = resources
        if cover:
            from PIL import Image
            from pypdf.generic import EncodedStreamObject

            with Image.open(BytesIO(cover)) as im:
                im.thumbnail((1250, 1250))
                jpg = BytesIO()
                im.convert("RGB").save(jpg, "JPEG", quality=94)
                x = EncodedStreamObject()
                x._data = jpg.getvalue()
                x.update(
                    obj(
                        Type="XObject",
                        Subtype="Image",
                        Width=NumberObject(im.width),
                        Height=NumberObject(im.height),
                        BitsPerComponent=NumberObject(8),
                        ColorSpace="DeviceRGB",
                        Filter="DCTDecode",
                    )
                )
                resources[N("/XObject")] = obj(Cover=writer._add_object(x))
        stream = DecodedStreamObject()

        def line(s, y, size):
            return f"BT /F1 {size} Tf 56 {y} Td <{s.encode('utf-16-be').hex()}> Tj ET\n"

        cmds = (
            "0.09 0.21 0.34 rg\n"
            + line(title[:22], 764, 20)
            + "0.08 0.52 0.50 rg 56 741 476 2 re f\n0.14 0.22 0.31 rg\n"
        )
        if cover:
            cmds += "q 350 0 0 350 122 365 cm /Cover Do Q\n"
        cmds += "".join(
            line(v, (327 if cover else 704) - 20 * j, 12)
            for j, v in enumerate(lines[i : i + scale])
        )
        cmds += line(f"{i // 28 + 1:02d}", 45, 10)
        stream.set_data(cmds.encode())
        page[N("/Contents")] = writer._add_object(stream)
    out = BytesIO()
    writer.write(out)
    assert len(PdfReader(out).pages) > 0
    return out.getvalue()


def slides(title, text):
    common = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{DOC}"'
    tree = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'

    def shape(i, y, h, sz, color, lines):
        body = "".join(
            f'<a:p><a:pPr><a:lnSpc><a:spcPct val="125000"/></a:lnSpc></a:pPr><a:r><a:rPr lang="zh-CN" sz="{sz}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Aptos"/><a:ea typeface="Microsoft YaHei"/></a:rPr><a:t>{escape(v)}</a:t></a:r></a:p>'
            for v in lines
        )
        return f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="文本 {i}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="710000" y="{y}"/><a:ext cx="10800000" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="none"/><a:lstStyle/>{body}</p:txBody></p:sp>'

    chunks = re.split(r"(?m)^(?=[一二三四五六七八九十]+、)", text.strip())
    pages = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        first, _, body = chunk.partition("\n")
        heading = first if body and len(first) <= 22 else title[:22]
        lines = paragraphs(body if heading == first else chunk, 32)
        if len(chunks) > 1 and not body and len(first) < 24:
            continue
        for j in range(0, len(lines), 6):
            pages.append((heading, lines[j : j + 6]))
    if not pages:
        pages = [(title[:22], paragraphs(text, 32)[:6])]
    parts = {}
    types = {"ppt/presentation.xml": "presentationml.presentation.main"}
    relations = [
        ("slideMaster", "slideMasters/slideMaster1.xml"),
        ("theme", "theme/theme1.xml"),
    ]
    ids = []
    master = "ppt/slideMasters/slideMaster1.xml"
    layout = "ppt/slideLayouts/slideLayout1.xml"
    theme = "ppt/theme/theme1.xml"
    types.update(
        {
            master: "presentationml.slideMaster",
            layout: "presentationml.slideLayout",
            theme: "theme",
        }
    )
    parts[master] = (
        f'<p:sldMaster {common}><p:cSld><p:spTree>{tree}</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'
    )
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = rels(
        [
            ("slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("theme", "../theme/theme1.xml"),
        ]
    )
    parts[layout] = (
        f'<p:sldLayout {common} type="blank" preserve="1"><p:cSld name="空白"><p:spTree>{tree}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
    )
    parts["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = rels(
        [("slideMaster", "../slideMasters/slideMaster1.xml")]
    )
    colors = "".join(
        f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>'
        for k, v in zip(
            "dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5 accent6 hlink folHlink".split(),
            "142E46 FFFFFF 1A426A F6FAFB 0D746D 1769A1 675583 1A856F 9B4B1E 23537A 00549A 634780".split(),
        )
    )
    fonts = "".join(
        f'<a:{k}><a:latin typeface="Arial"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/></a:{k}>'
        for k in ("majorFont", "minorFont")
    )
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    linespec = '<a:ln w="12700">' + fill + '<a:prstDash val="solid"/></a:ln>'
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>"
    parts[theme] = (
        f'<a:theme xmlns:a="{A}" name="Plan"><a:themeElements><a:clrScheme name="Plan">{colors}</a:clrScheme><a:fontScheme name="Plan">{fonts}</a:fontScheme><a:fmtScheme name="Plan"><a:fillStyleLst>{fill * 3}</a:fillStyleLst><a:lnStyleLst>{linespec * 3}</a:lnStyleLst><a:effectStyleLst>{effect * 3}</a:effectStyleLst><a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>'
    )
    for heading, block in pages:
        i = len(ids) + 1
        path = f"slides/slide{i}.xml"
        body = shape(
            2, 430000, 460000, 1450, "0D746D", [f"{title[:20]}     /     {i:02d}"]
        )
        body += shape(3, 1120000, 870000, 3000, "133956", [heading])
        body += shape(4, 2330000, 4150000, 2350, "234561", block)
        parts["ppt/" + path] = (
            f'<p:sld {common}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="F6FAFB"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree>{tree}{body}</p:spTree></p:cSld></p:sld>'
        )
        types["ppt/" + path] = "presentationml.slide"
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = rels(
            [("slideLayout", "../slideLayouts/slideLayout1.xml")]
        )
        relations.append(("slide", path))
        ids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>')
    parts["ppt/presentation.xml"] = (
        f'<p:presentation {common}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>{"".join(ids)}</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
    )
    parts["ppt/_rels/presentation.xml.rels"] = rels(relations)
    return office("ppt/presentation.xml", parts, types)
