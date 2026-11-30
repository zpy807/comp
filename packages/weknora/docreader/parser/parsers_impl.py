"""多格式解析器：能力面对齐 WeKnora builtin/markitdown 引擎（自行实现，不拷贝其私有逻辑）。"""

from __future__ import annotations

import csv
import io
import re
from html.parser import HTMLParser as StdHTMLParser

from weknora.docreader.models import Document
from weknora.docreader.parser.base_parser import BaseParser


def _decode(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


class TextParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        return Document(content=_decode(content))


class MarkdownParser(BaseParser):
    """对齐 MarkdownParser 对外行为：输出 markdown 正文。"""

    def parse_into_text(self, content: bytes) -> Document:
        text = _decode(content)
        # 去掉 front matter
        if text.startswith("---"):
            parts = text.split("---", 2)
            if len(parts) >= 3:
                text = parts[2].lstrip("\n")
        return Document(content=text)


def _excel_to_text(content: bytes) -> str:
    """Excel 抽文本：优先 openpyxl，否则从 xlsx zip 里读共享字符串与单元格。"""
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        parts: list[str] = []
        for sheet in wb.worksheets:
            parts.append(f"## sheet {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                vals = ["" if v is None else str(v) for v in row]
                if any(vals):
                    parts.append(" | ".join(vals))
        return "\n".join(parts)
    except ImportError:
        pass
    except Exception:
        # 损坏或不兼容的表，继续走 zip 兜底
        pass

    import zipfile
    import xml.etree.ElementTree as ET

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                for si in root.findall("m:si", ns):
                    texts = [t.text or "" for t in si.findall(".//m:t", ns)]
                    shared.append("".join(texts))
            parts = []
            for name in sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
                parts.append(f"## sheet {name.rsplit('/', 1)[-1]}")
                root = ET.fromstring(zf.read(name))
                ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                for row in root.findall("m:sheetData/m:row", ns):
                    cells = []
                    for c in row.findall("m:c", ns):
                        v = c.find("m:v", ns)
                        if v is None or v.text is None:
                            cells.append("")
                            continue
                        if c.attrib.get("t") == "s":
                            try:
                                cells.append(shared[int(v.text)])
                            except (ValueError, IndexError):
                                cells.append(v.text)
                        else:
                            cells.append(v.text)
                    if any(cells):
                        parts.append(" | ".join(cells))
            return "\n".join(parts) if parts else "[xlsx]"
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"xlsx parse failed: {exc}") from exc


class MarkitdownParser(BaseParser):
    """对齐 markitdown 引擎入口：优先走 markitdown，否则按类型回退。"""

    def parse_into_text(self, content: bytes) -> Document:
        ft = (self.file_type or "").lower()
        try:
            from markitdown import MarkItDown  # type: ignore

            md = MarkItDown()
            result = md.convert_stream(io.BytesIO(content), file_extension=f".{ft}")
            return Document(content=result.text_content or "")
        except Exception:
            if ft in ("md", "markdown", "txt"):
                return MarkdownParser(self.file_name, ft).parse_into_text(content)
            if ft == "csv":
                return CsvParser(self.file_name, ft).parse_into_text(content)
            if ft in ("docx",):
                return Docx2Parser(self.file_name, ft).parse_into_text(content)
            if ft in ("pdf",):
                return PDFParser(self.file_name, ft).parse_into_text(content)
            if ft in ("pptx", "ppt"):
                return PptxParser(self.file_name, ft).parse_into_text(content)
            if ft in ("xlsx", "xls"):
                # 不回调 ExcelParser，避免与 Markitdown 相互回退成死循环
                return Document(content=_excel_to_text(content))
            return TextParser(self.file_name, ft).parse_into_text(content)


class CsvParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        text = _decode(content)
        reader = csv.reader(io.StringIO(text))
        rows = [" | ".join(row) for row in reader]
        return Document(content="\n".join(rows))


class Docx2Parser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        from docx import Document as DocxDocument  # type: ignore

        doc = DocxDocument(io.BytesIO(content))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return Document(content="\n".join(parts))


class DocParser(BaseParser):
    """旧版 .doc：无专用库时给出明确错误（与 WeKnora 需专用引擎一致）。"""

    def parse_into_text(self, content: bytes) -> Document:
        if content.startswith(b"PK"):
            return Docx2Parser(self.file_name, "docx").parse_into_text(content)
        raise RuntimeError("legacy .doc requires dedicated converter; rename or convert to .docx")


class PDFParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(content))
        pages = []
        for i, page in enumerate(reader.pages):
            pages.append(f"## page {i + 1}\n{page.extract_text() or ''}")
        return Document(content="\n\n".join(pages))


class PptxParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        from pptx import Presentation  # type: ignore

        prs = Presentation(io.BytesIO(content))
        parts = []
        for idx, slide in enumerate(prs.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    texts.append(shape.text.strip())
            if texts:
                parts.append(f"## slide {idx}\n" + "\n".join(texts))
        return Document(content="\n\n".join(parts))


class ExcelParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        return Document(content=_excel_to_text(content))


class _HTMLTextExtractor(StdHTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = False
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data)


class HTMLParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        extractor = _HTMLTextExtractor()
        extractor.feed(_decode(content))
        text = re.sub(r"\n{3,}", "\n\n", "".join(extractor.parts)).strip()
        return Document(content=text)


class ImageParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        # 无 OCR/VLM 时返回占位（对齐「图片交给上层」的边界）
        return Document(
            content=f"[image:{self.file_name or 'unnamed'} size={len(content)}]",
            images={self.file_name or "image": ""},
        )


class EPUBParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        # 轻量：当 zip 里的 xhtml 抽文本
        import zipfile

        parts = []
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            for name in zf.namelist():
                if name.endswith((".xhtml", ".html", ".htm")):
                    html = zf.read(name)
                    parts.append(HTMLParser(name, "html").parse_into_text(html).content)
        return Document(content="\n\n".join(parts))


class XMindParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        import json
        import zipfile

        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            if "content.json" in zf.namelist():
                data = json.loads(zf.read("content.json"))
                return Document(content=json.dumps(data, ensure_ascii=False, indent=2)[:20000])
        return Document(content="[xmind]")


class MHTMLParser(BaseParser):
    def parse_into_text(self, content: bytes) -> Document:
        text = _decode(content)
        # 粗提 HTML 部分
        m = re.search(r"(?is)<html.*?</html>", text)
        if m:
            return HTMLParser(self.file_name, "html").parse_into_text(m.group(0).encode("utf-8"))
        return Document(content=text)
