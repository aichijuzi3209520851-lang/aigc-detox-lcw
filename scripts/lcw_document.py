"""One visible-text projection shared by detection, editing and comparison.
WordprocessingML helpers derived from the scanner. See LICENSE and NOTICE.
"""
from __future__ import annotations

import io
import os
import re
import stat
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


def ensure_local_path(path: Path) -> Path:
    """Reject UNC/network drives and existing symlink/reparse paths.

    This does not control OS sync, external agents or every filesystem driver.
    """
    expanded = path.expanduser()
    if os.name == "nt" and str(expanded).startswith(("\\\\", "//")):
        raise ValueError("请先将文稿复制到本机磁盘；不支持网络共享路径")
    absolute = Path(os.path.abspath(expanded))
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(absolute.anchor)) not in (2, 3, 5, 6):
            raise ValueError("不支持网络磁盘；请使用本机目录")
    # Walk from root downward: don't follow an existing link in a parent.
    for candidate in (*reversed(absolute.parents), absolute):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("为避免通过重定向或同步占位文件访问非本地数据，请使用普通本机文件夹")
    return absolute


def count_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def w_tag(name: str) -> str:
    return f"{{{W_NS}}}{name}"


def owning_paragraph(element: Any) -> Any:
    parent = element.getparent()
    while parent is not None and parent.tag != w_tag("p"):
        parent = parent.getparent()
    return parent


def paragraph_units(paragraph_element: Any) -> list[tuple[str, Any, int]]:
    """Visible characters of one paragraph as (char, element, offset).

    Shared by the scanner and the rewriter so both see exactly the same text. Unlike
    python-docx's ``Paragraph.text`` this also covers runs inside tracked insertions,
    smart tags, simple fields and inline content controls, and it never mixes in text
    from a text box anchored inside the paragraph.
    """
    units: list[tuple[str, Any, int]] = []
    for element in paragraph_element.iter(w_tag("t"), w_tag("tab"), w_tag("br"), w_tag("cr"), w_tag("noBreakHyphen")):
        if owning_paragraph(element) is not paragraph_element:
            continue
        if any(a.tag in (MC_FALLBACK, w_tag("del"), w_tag("moveFrom")) for a in element.iterancestors()):
            continue
        if element.tag == w_tag("t"):
            for offset, char in enumerate(element.text or ""):
                units.append((char, element, offset))
        elif element.getparent() is not None and element.getparent().tag == w_tag("r"):
            # w:tab can also be a tab-stop definition under w:pPr/w:tabs; only run content counts.
            char = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}[element.tag.rsplit("}", 1)[1]]
            units.append((char, element, -1))
    return units


def paragraph_element_text(paragraph_element: Any) -> str:
    return "".join(char for char, _element, _offset in paragraph_units(paragraph_element))


def iter_body_paragraph_elements(document: Any, include_tables: bool = True) -> Iterable[Any]:
    """Every body paragraph in document order: top level, content controls, tables, text boxes.

    Fallback copies of text boxes (mc:Fallback) are skipped so their text is not seen twice.
    """
    for paragraph_element in document.element.body.iter(w_tag("p")):
        ancestor = paragraph_element.getparent()
        skip = False
        while ancestor is not None:
            if ancestor.tag in (MC_FALLBACK, w_tag("del"), w_tag("moveFrom")) or (not include_tables and ancestor.tag == w_tag("tbl")):
                skip = True
                break
            ancestor = ancestor.getparent()
        if not skip:
            yield paragraph_element


@dataclass(frozen=True)
class DocumentSnapshot:
    # Nonempty extracted paragraphs, with indices into this same tuple for tables.
    paragraphs: tuple[str, ...]
    table_positions: dict[int, tuple[int, int, int, int]]
    metadata: dict[str, str]
    # Original tuple indices. Positive numbers are Word heading levels.
    styles: dict[int, int | str] = field(default_factory=dict)

    @property
    def body(self):
        return [text for i, text in enumerate(self.paragraphs) if i not in self.table_positions]

    def paragraph_roles(self, include_tables=False):
        """Map formatting to the same one-based, nonempty paragraphs as view()."""
        if include_tables:
            return {i+1: role for i, role in self.styles.items()} | {
                i+1: "table" for i in self.table_positions}
        indices = (i for i in range(len(self.paragraphs)) if i not in self.table_positions)
        return {n: self.styles[i] for n, i in enumerate(indices, 1) if i in self.styles}

    def view(self, include_tables=False):
        excluded = () if include_tables else self.table_positions
        meta = dict(self.metadata,
                    excludedTableChars=sum(count_chars(self.paragraphs[i]) for i in excluded),
                    excludedTableParagraphs=len(excluded))
        return "\n".join(self.paragraphs if include_tables else self.body), meta


def _table_locations(body):
    """Physical table order. Column numbers refer to the first grid column of a cell."""
    result = {}
    for table_no, table in enumerate(body.iter(w_tag("tbl")), 1):
        for row_no, row in enumerate(table.iterchildren(w_tag("tr")), 1):
            offset = row.find(f'{w_tag("trPr")}/{w_tag("gridBefore")}')
            column = 1 + (int(offset.get(w_tag("val"), "0")) if offset is not None else 0)
            for cell in row.iterchildren(w_tag("tc")):
                result[cell] = (table_no, row_no, column)
                span = cell.find(f'{w_tag("tcPr")}/{w_tag("gridSpan")}')
                column += int(span.get(w_tag("val"), "1")) if span is not None else 1
    return result


def _word_role(paragraph, styles):
    """An explicit paragraph outline overrides the style and its base styles."""
    def value(node, tag):
        item = node.find(tag)
        return item.get(w_tag("val"), "") if item is not None else ""

    outline = f'{w_tag("pPr")}/{w_tag("outlineLvl")}'
    level = value(paragraph, outline)
    if level.isdecimal():
        return int(level)+1 if int(level) < 9 else None
    style = value(paragraph, f'{w_tag("pPr")}/{w_tag("pStyle")}')
    seen = set()
    while style and style not in seen:
        seen.add(style)
        node = styles.get(style)
        name = (value(node, w_tag("name")) if node is not None else "") or style
        if re.fullmatch(r"(?:TOC|目录)\s*\d+", name, re.I):
            return "toc"
        if re.fullmatch(r"Caption|题注", name, re.I):
            return "caption"
        if re.fullmatch(r"Title|Subtitle|标题|副标题", name, re.I):
            return "title"
        level = value(node, outline) if node is not None else ""
        if level.isdecimal():
            return int(level)+1 if int(level) < 9 else None
        if match := re.fullmatch(r"(?:Heading|标题)\s*([1-9])", name, re.I):
            return int(match[1])
        style = value(node, w_tag("basedOn")) if node is not None else ""


def extract_docx(data: bytes) -> DocumentSnapshot:
    from docx import Document

    document = Document(io.BytesIO(data))
    cells = _table_locations(document.element.body)
    styles = {s.get(w_tag("styleId")): s for s in document.styles.element.iter(w_tag("style"))}
    roles = {}
    lines, positions = [], {}
    counts = Counter()
    for paragraph in iter_body_paragraph_elements(document, include_tables=True):
        text = paragraph_element_text(paragraph).strip().replace("\n", " ")
        if not text:
            continue
        cell = next(paragraph.iterancestors(w_tag("tc")), None)
        if cell is not None:
            counts[cell] += 1
            # Word may wrap a table row in a custom XML node. Do not include
            # such cells in prose or report invented row/column coordinates.
            positions[len(lines)] = (*cells.get(cell, (None, None, None)), counts[cell])
        elif role := _word_role(paragraph, styles):
            roles[len(lines)] = role
        lines.append(text)
    props = document.core_properties
    meta = {k: (getattr(props, k) or "").strip() for k in ("title", "author", "subject")}
    return DocumentSnapshot(tuple(lines), positions, meta, roles)


def read_docx_text(data: bytes, include_tables: bool = False) -> tuple[str, dict[str, Any]]:
    return extract_docx(data).view(include_tables)
