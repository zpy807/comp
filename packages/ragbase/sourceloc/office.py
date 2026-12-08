"""从 Office/EPUB 原文件抽出结构单元并对齐（对齐 Go sourceloc/office.go）。"""

from __future__ import annotations

import csv
import io
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import PurePosixPath

from ragbase.sourceloc.align import align
from ragbase.sourceloc.types import (
    SOURCE_LOCATOR_DOCX,
    SOURCE_LOCATOR_SECTION,
    SOURCE_LOCATOR_SHEET,
    SOURCE_LOCATOR_SLIDE,
    Unit,
)

MAX_UNITS = 200000
MAX_ZIP_ENTRY_BYTES = 64 << 20


def _local(tag: str) -> str:
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def supports_structure(file_type: str) -> bool:
    return normalize_type(file_type) in {
        "docx",
        "docm",
        "pptx",
        "pptm",
        "xlsx",
        "xlsm",
        "csv",
        "epub",
    }


def align_structure(file_type: str, data: bytes, markdown: str) -> list[dict]:
    units = structure_units(file_type, data)
    if not units:
        return []
    return align(markdown, units)


def structure_units(file_type: str, data: bytes) -> list[Unit]:
    ft = normalize_type(file_type)
    if ft in ("docx", "docm"):
        return docx_units(data)
    if ft in ("pptx", "pptm"):
        return pptx_units(data)
    if ft in ("xlsx", "xlsm"):
        return xlsx_units(data)
    if ft == "csv":
        return csv_units(data)
    if ft == "epub":
        return epub_units(data)
    return []


def normalize_type(file_type: str) -> str:
    return (file_type or "").strip().lstrip(".").lower()


# ---- docx ------------------------------------------------------------------


def docx_units(data: bytes) -> list[Unit]:
    doc = _read_zip_file(data, "word/document.xml")
    if doc is None:
        return []
    units: list[Unit] = []
    depth = 0
    in_body = False
    block = 0
    tbl_depth = 0
    text_parts: list[str] = []
    in_text = False
    skip_text = 0

    def flush() -> None:
        t = "".join(text_parts).strip()
        text_parts.clear()
        if t and len(units) < MAX_UNITS:
            units.append(
                Unit(text=t, locator={"type": SOURCE_LOCATOR_DOCX, "block": block})
            )

    # 用 iterparse 流式扫描
    for event, elem in ET.iterparse(io.BytesIO(doc), events=("start", "end")):
        name = _local(elem.tag)
        if event == "start":
            if not in_body:
                if name == "body":
                    in_body = True
                continue
            if name in ("sdt", "sdtContent", "sdtPr", "sdtEndPr"):
                if name in ("sdtPr", "sdtEndPr"):
                    skip_text += 1
                continue
            depth += 1
            if depth == 1 and name in ("p", "tbl"):
                block += 1
                text_parts.clear()
            if name == "tbl":
                tbl_depth += 1
            elif name == "t":
                in_text = True
            elif name == "tab":
                text_parts.append(" ")
            elif name in ("br", "cr"):
                text_parts.append(" ")
            elif name in ("delText", "instrText"):
                skip_text += 1
        else:  # end
            if not in_body:
                elem.clear()
                continue
            if name == "body":
                in_body = False
                elem.clear()
                continue
            if name in ("sdt", "sdtContent", "sdtPr", "sdtEndPr"):
                if name in ("sdtPr", "sdtEndPr"):
                    skip_text -= 1
                elem.clear()
                continue
            if name == "t":
                if in_text and skip_text == 0 and elem.text:
                    text_parts.append(elem.text)
                in_text = False
            elif name in ("delText", "instrText"):
                skip_text -= 1
            elif name == "tr":
                if tbl_depth == 1:
                    flush()
            elif name == "tc":
                text_parts.append(" ")
            elif name == "tbl":
                tbl_depth -= 1
            if depth == 1 and name == "p" and tbl_depth == 0:
                flush()
            depth -= 1
            elem.clear()
    return units


# ---- pptx ------------------------------------------------------------------


def pptx_units(data: bytes) -> list[Unit]:
    try:
        zr = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return []
    try:
        pres_xml = _zip_read(zr, "ppt/presentation.xml")
        if pres_xml is None:
            return []
        root = ET.fromstring(pres_xml)
        slide_ids = []
        for el in root.iter():
            if _local(el.tag) == "sldId":
                rid = (
                    el.get(
                        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                    )
                    or el.get("id")
                    or ""
                )
                if rid:
                    slide_ids.append(rid)
        rels = _read_rels(zr, "ppt/_rels/presentation.xml.rels")
        units: list[Unit] = []
        for i, rid in enumerate(slide_ids):
            target = rels.get(rid)
            if not target:
                continue
            slide_path = _resolve_part("ppt", target["target"])
            slide_xml = _zip_read(zr, slide_path)
            if slide_xml is None:
                continue
            loc = {"type": SOURCE_LOCATOR_SLIDE, "slide": i + 1}
            for p in _drawing_paragraphs(slide_xml):
                units.append(Unit(text=p, locator=dict(loc)))
            slide_rels = _read_rels(zr, _rels_path_for(slide_path))
            for rel in slide_rels.values():
                if rel["type"].endswith("/notesSlide"):
                    notes_path = _resolve_part(str(PurePosixPath(slide_path).parent), rel["target"])
                    notes_xml = _zip_read(zr, notes_path)
                    if notes_xml:
                        for p in _drawing_paragraphs(notes_xml):
                            units.append(Unit(text=p, locator=dict(loc)))
            if len(units) >= MAX_UNITS:
                break
        return units
    finally:
        zr.close()


def _drawing_paragraphs(doc: bytes) -> list[str]:
    out: list[str] = []
    text_parts: list[str] = []
    in_text = False
    for event, elem in ET.iterparse(io.BytesIO(doc), events=("start", "end")):
        name = _local(elem.tag)
        if event == "start":
            if name == "t":
                in_text = True
            elif name == "br":
                text_parts.append(" ")
        else:
            if name == "t":
                if in_text and elem.text:
                    text_parts.append(elem.text)
                in_text = False
            elif name == "p":
                s = "".join(text_parts).strip()
                if s:
                    out.append(s)
                text_parts.clear()
            elem.clear()
    return out


# ---- xlsx / csv ------------------------------------------------------------


def xlsx_units(data: bytes) -> list[Unit]:
    try:
        import openpyxl
    except ImportError:
        return []
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return []
    units: list[Unit] = []
    try:
        for sheet in wb.sheetnames:
            ws = wb[sheet]
            for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = ["" if c is None else str(c) for c in row]
                text = " ".join(cells).strip()
                if not text:
                    continue
                units.append(
                    Unit(
                        text=text,
                        locator={
                            "type": SOURCE_LOCATOR_SHEET,
                            "sheet": sheet,
                            "row_start": row_idx,
                            "row_end": row_idx,
                        },
                    )
                )
                if len(units) >= MAX_UNITS:
                    break
            if len(units) >= MAX_UNITS:
                break
    finally:
        wb.close()
    return units


def csv_units(data: bytes) -> list[Unit]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1", errors="replace")
    reader = csv.reader(io.StringIO(text))
    units: list[Unit] = []
    for row_idx, rec in enumerate(reader, start=1):
        t = " ".join(rec).strip()
        if not t:
            continue
        units.append(
            Unit(
                text=t,
                locator={"type": SOURCE_LOCATOR_SHEET, "row_start": row_idx, "row_end": row_idx},
            )
        )
        if len(units) >= MAX_UNITS:
            break
    return units


# ---- epub ------------------------------------------------------------------


def epub_units(data: bytes) -> list[Unit]:
    try:
        zr = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return []
    try:
        container = _zip_read(zr, "META-INF/container.xml")
        if not container:
            return []
        root = ET.fromstring(container)
        opf_path = ""
        for el in root.iter():
            if _local(el.tag) == "rootfile":
                opf_path = el.get("full-path") or ""
                if opf_path:
                    break
        if not opf_path:
            return []
        opf = _zip_read(zr, opf_path)
        if not opf:
            return []
        pkg = ET.fromstring(opf)
        hrefs: dict[str, str] = {}
        spine: list[str] = []
        for el in pkg.iter():
            name = _local(el.tag)
            if name == "item":
                iid = el.get("id") or ""
                href = el.get("href") or ""
                if iid and href:
                    hrefs[iid] = href
            elif name == "itemref":
                idref = el.get("idref") or ""
                if idref:
                    spine.append(idref)
        units: list[Unit] = []
        opf_dir = str(PurePosixPath(opf_path).parent)
        if opf_dir == ".":
            opf_dir = ""
        for i, idref in enumerate(spine):
            href = hrefs.get(idref)
            if not href:
                continue
            doc = _zip_read(zr, _resolve_part(opf_dir, _strip_fragment(href)))
            if not doc:
                continue
            title, blocks = _html_blocks(doc)
            loc = {"type": SOURCE_LOCATOR_SECTION, "section": i + 1}
            if title:
                loc["title"] = title
            for b in blocks:
                units.append(Unit(text=b, locator=dict(loc)))
            if len(units) >= MAX_UNITS:
                break
        return units
    finally:
        zr.close()


class _BlockHTMLParser(HTMLParser):
    BLOCK_TAGS = {
        "p",
        "div",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "section",
        "article",
        "table",
        "dt",
        "dd",
        "br",
        "figcaption",
    }

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.blocks: list[str] = []
        self._text: list[str] = []
        self._in_heading = False
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head"):
            self._skip += 1
            return
        if self._skip:
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            if len(tag) == 2 and tag.startswith("h"):
                self._in_heading = True

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head"):
            if self._skip > 0:
                self._skip -= 1
            return
        if self._skip:
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            if len(tag) == 2 and tag.startswith("h"):
                self._in_heading = False

    def handle_data(self, data: str) -> None:
        if self._skip == 0:
            self._text.append(data)
            self._text.append(" ")

    def _flush(self) -> None:
        s = " ".join("".join(self._text).split())
        self._text.clear()
        if s:
            self.blocks.append(s)
            if self._in_heading and not self.title:
                self.title = s


def _html_blocks(doc: bytes) -> tuple[str, list[str]]:
    try:
        text = doc.decode("utf-8")
    except UnicodeDecodeError:
        text = doc.decode("latin-1", errors="replace")
    parser = _BlockHTMLParser()
    try:
        parser.feed(text)
        parser.close()
    except Exception:
        pass
    parser._flush()
    return parser.title, parser.blocks


# ---- zip helpers -----------------------------------------------------------


def _read_zip_file(data: bytes, name: str) -> bytes | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zr:
            return _zip_read(zr, name)
    except zipfile.BadZipFile:
        return None


def _zip_read(zr: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = zr.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_ZIP_ENTRY_BYTES:
        raise ValueError(f"{name}: entry too large")
    with zr.open(info) as f:
        return f.read(MAX_ZIP_ENTRY_BYTES)


def _read_rels(zr: zipfile.ZipFile, name: str) -> dict[str, dict[str, str]]:
    raw = _zip_read(zr, name)
    if not raw:
        return {}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {}
    out: dict[str, dict[str, str]] = {}
    for el in root:
        if _local(el.tag) != "Relationship":
            continue
        rid = el.get("Id") or ""
        if rid:
            out[rid] = {"type": el.get("Type") or "", "target": el.get("Target") or ""}
    return out


def _rels_path_for(part: str) -> str:
    p = PurePosixPath(part)
    return str(p.parent / "_rels" / (p.name + ".rels"))


def _resolve_part(directory: str, target: str) -> str:
    if target.startswith("/"):
        return str(PurePosixPath(target.lstrip("/")))
    base = PurePosixPath(directory or ".")
    return str((base / target).as_posix()).lstrip("./")


def _strip_fragment(href: str) -> str:
    i = href.find("#")
    return href[:i] if i >= 0 else href
