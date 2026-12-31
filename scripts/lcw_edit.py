#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply explicitly approved LCW editing plans to a new DOCX copy.

The script does not call AI. It only validates and applies replacement JSON
containing exact revisions independently authored/approved by the user. No text is generated.

Replacements are applied as a character-level diff inside the matched paragraph:
unchanged characters keep their original runs, so formatting (bold, superscript
citation marks, fonts), equations, images, fields and bookmarks elsewhere in the
paragraph survive. With ``--track-changes`` the edits are written as Word
revisions (w:ins / w:del) that can be accepted or rejected in Word.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import copy
import difflib
import json
import io
import hashlib
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from aigc_detox_lcw_scan import iter_body_paragraph_elements, paragraph_units, w_tag, ensure_local_path, VERSION, PRIVACY_NOTICE  # noqa: E402

from lcw_facts import difference, quantity_association_warnings
from lcw_io import require_distinct_output, unique_fields

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
IGNORABLE_RE = re.compile(r"(?:\s| |​|‌|‍|⁠|⁣)")
MIN_EQUAL_RUN = 3  # equal stretches shorter than this between two edits are folded into one edit
REVISION_AUTHOR = "橘子中文写作自检"


@dataclass
class Replacement:
    sourceText: str
    replacementText: str
    chunkId: str = ""
    reason: str = ""
    occurrence: int | None = None
    protectTerms: tuple[str, ...] = ()


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def normalize_replacements(payload: Any) -> list[Replacement]:
    raw = payload.get("replacements", payload) if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        raise ValueError("replacements JSON must be a list or an object with a replacements list")
    replacements: list[Replacement] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"replacement #{index} must be an object")
        source = item.get("sourceText",item.get("source"))
        replacement = item.get("replacementText",item.get("replacement"))
        if not isinstance(source,str) or not source.strip():
            raise ValueError(f"replacement #{index} missing sourceText")
        if not isinstance(replacement,str) or not replacement.strip():
            raise ValueError(f"replacement #{index} missing replacementText")
        terms = item.get("protectTerms", [])
        if not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
            raise ValueError("protectTerms must be a list of strings")
        if item.get("allowNumberChange"):
            raise ValueError("公开版不自动改动数字或单位；实际事实更正请作者亲自修改")
        occurrence = item.get("occurrence")
        if occurrence is not None and (type(occurrence) is not int or occurrence < 1):
            raise ValueError("occurrence 必须为从1开始的整数")
        replacements.append(
            Replacement(
                sourceText=source,
                replacementText=replacement,
                chunkId=str(item.get("chunkId") or "").strip(),
                reason=str(item.get("reason") or "").strip(),
                occurrence=occurrence,
                protectTerms=tuple(terms),
            )
        )
    return replacements


def normalize_for_match(text: str) -> str:
    return IGNORABLE_RE.sub("", text or "")


def replacement_check(item: Replacement) -> dict:
    diff=difference(item.sourceText,item.replacementText,item.protectTerms)
    return {k:v for k,v in diff.items() if k.startswith(("lost","added")) and isinstance(v,list) and v}


# ---------------------------------------------------------------------------
# paragraph matching
# ---------------------------------------------------------------------------


def all_paragraphs(document: Any) -> list[Any]:
    return list(iter_body_paragraph_elements(document, include_tables=True))


def units_text(units: list[tuple[str, Any, int]]) -> str:
    return "".join(char for char, _element, _offset in units)


def locate_span(units: list[tuple[str, Any, int]], source: str) -> tuple[int, int] | None:
    """Return the [start, end) unit range matching ``source`` (exact first, then whitespace-insensitive)."""
    text = units_text(units)
    start = text.find(source)
    if start >= 0:
        return start, start + len(source)
    normalized_source = normalize_for_match(source)
    if not normalized_source:
        return None
    kept = [index for index, (char, _element, _offset) in enumerate(units) if not IGNORABLE_RE.match(char)]
    compact = "".join(units[index][0] for index in kept)
    found = compact.find(normalized_source)
    if found < 0:
        return None
    return kept[found], kept[found + len(normalized_source) - 1] + 1


class ParagraphIndex:
    """Index candidate prefixes once, then verify exact spans only where needed."""

    def __init__(self, doc, replacements):
        self.paragraphs = all_paragraphs(doc)
        self.texts = []
        self.postings = defaultdict(list)
        prefixes = {normalize_for_match(item.sourceText)[:3] for item in replacements}
        sizes = {len(key) for key in prefixes if key}
        for i, paragraph in enumerate(self.paragraphs):
            text = units_text(paragraph_units(paragraph))
            compact = normalize_for_match(text)
            self.texts.append((text, compact))
            for size in sizes:
                found = {compact[j:j+size] for j in range(len(compact)-size+1)}
                for key in found & prefixes:
                    self.postings[key].append(i)

        # Word fields can span paragraphs. An edit cannot alter a field marker.
        self.depth = {}
        depth = 0
        for node in doc.element.iter(w_tag("p"), w_tag("fldChar")):
            if node.tag == w_tag("p"):
                self.depth[node] = depth
            elif node.get(w_tag("fldCharType")) == "begin":
                depth += 1
            elif node.get(w_tag("fldCharType")) == "end":
                depth = max(0, depth - 1)

    def matches(self, source):
        needle = normalize_for_match(source)
        for i in self.postings[needle[:3]]:
            text, compact = self.texts[i]
            first = compact.find(needle)
            if first < 0:
                continue
            start = text.find(source)
            if start < 0:
                kept = [j for j, ch in enumerate(text) if not IGNORABLE_RE.match(ch)]
                start, end = kept[first], kept[first + len(needle) - 1] + 1
            else:
                end = start + len(source)
            yield {"paragraphIndex": i, "start": start, "end": end,
                   "ambiguousWithinParagraph": compact.find(needle, first+1) >= 0}


# ---------------------------------------------------------------------------
# run-level editing
# ---------------------------------------------------------------------------


def make_run(rpr: Any, text: str) -> Any:
    """A w:r with a copy of ``rpr`` holding ``text`` (tabs and line breaks become w:tab / w:br)."""
    from docx.oxml import OxmlElement  # type: ignore

    run = OxmlElement("w:r")
    if rpr is not None:
        run.append(copy.deepcopy(rpr))
    for piece in re.split(r"([\t\n])", text):
        if not piece:
            continue
        if piece == "\t":
            run.append(OxmlElement("w:tab"))
        elif piece == "\n":
            run.append(OxmlElement("w:br"))
        else:
            t = OxmlElement("w:t")
            t.text = piece
            t.set(XML_SPACE, "preserve")
            run.append(t)
    return run


def run_of(element: Any) -> Any:
    parent = element
    while parent is not None and parent.tag != w_tag("r"):
        parent = parent.getparent()
    return parent


def explode_run(run: Any, created: list[Any]) -> None:
    """Split a run into one run per visible character / non-text child so edits can address single characters."""
    parent = run.getparent()
    position = parent.index(run)
    rpr = run.find(w_tag("rPr"))
    pieces = []
    for child in list(run):
        if child.tag == w_tag("rPr"):
            continue
        if child.tag == w_tag("t"):
            pieces.extend(make_run(rpr, char) for char in (child.text or ""))
        else:
            piece = make_run(rpr, "")
            piece.append(copy.deepcopy(child))
            pieces.append(piece)
    parent.remove(run)
    for offset, piece in enumerate(pieces):
        parent.insert(position + offset, piece)
    created.extend(pieces)


def is_plain_run(run: Any, paragraph: Any) -> bool:
    """Ordinary body text: not a superscript/subscript mark and not inside a hyperlink or field wrapper."""
    rpr = run.find(w_tag("rPr"))
    if rpr is not None and rpr.find(w_tag("vertAlign")) is not None:
        return False
    return run.getparent() is paragraph


def structure_conflict(paragraph, units, start, end, replacement_text, field_depth=None):
    """Guard Word-managed data, revisions and formatted references, not ordinary prose."""
    protected = set()
    unit_indices = {}
    for i, (_, element, _) in enumerate(units):
        unit_indices.setdefault(element, []).append(i)
    if field_depth is None:
        field_depth = 0
        # Complex Word fields can begin in one paragraph and end in another (TOC,
        # REF, etc.). Determine depth at the selected paragraph's start.
        for prior in paragraph.getroottree().getroot().iter(w_tag("p"), w_tag("fldChar")):
            if prior is paragraph:
                break
            if prior.tag == w_tag("fldChar"):
                mode = prior.get(w_tag("fldCharType"))
                field_depth = field_depth + 1 if mode == "begin" else max(0, field_depth - 1) if mode == "end" else field_depth
    offset = 0
    anchors = set()
    protected_wrappers = {w_tag(k) for k in ("hyperlink", "fldSimple", "ins", "del", "moveFrom", "moveTo", "sdt")}
    ordinary = {w_tag(k) for k in ("rPr", "t", "tab", "br", "cr", "noBreakHyphen")}
    anchor_tags = {w_tag(k) for k in ("fldChar", "instrText", "bookmarkStart", "bookmarkEnd",
                   "commentRangeStart", "commentRangeEnd", "footnoteReference", "endnoteReference",
                   "commentReference", "drawing", "object", "pict")}
    for element in paragraph.iter():
        if element is paragraph:
            continue
        # Do not inspect a nested text-box paragraph as part of the host text.
        parent = element.getparent()
        while parent is not None and parent.tag != w_tag("p"):
            parent = parent.getparent()
        if parent is not paragraph:
            continue
        if element.tag == w_tag("fldChar"):
            mode = element.get(w_tag("fldCharType"))
            if mode == "begin":
                field_depth += 1
            elif mode == "end":
                field_depth = max(0, field_depth - 1)
        if element.tag in anchor_tags or element.tag.endswith(("}oMath", "}oMathPara")):
            anchors.add(offset)
        if element not in unit_indices:
            continue
        run = run_of(element)
        special = run is None or not is_plain_run(run, paragraph) or any(
            child.tag not in ordinary for child in run)
        if field_depth or special or any(a.tag in protected_wrappers for a in element.iterancestors()):
            protected.update(unit_indices[element])
        offset += len(unit_indices[element])
    original = units_text(units[start:end])
    edits = coalesce_opcodes(difflib.SequenceMatcher(None, original, replacement_text, autojunk=False).get_opcodes())
    for kind, a, b, _, _ in edits:
        if kind == "equal":
            continue
        left, right = start+a, start+b
        if any(i in protected for i in range(left,right)) or any(left < pos < right for pos in anchors):
            return True
        if kind == "insert":
            prev = run_of(units[left-1][1]) if a > 0 else None
            next_ = run_of(units[left][1]) if a < end-start else None
            prefer_prev = prev is not None and (next_ is None or is_plain_run(prev, paragraph) or not is_plain_run(next_, paragraph))
            if left in anchors or (left-1 if prefer_prev else left) in protected:
                return True
    return False


def coalesce_opcodes(opcodes: list[tuple[str, int, int, int, int]]) -> list[tuple[str, int, int, int, int]]:
    """Fold tiny unchanged stretches (a lone 的 or ，) between two edits into one edit, so the
    result reads as phrase-level changes instead of character confetti in Word's revision view."""
    merged: list[tuple[str, int, int, int, int]] = []
    index = 0
    while index < len(opcodes):
        tag, i1, i2, j1, j2 = opcodes[index]
        if tag == "equal":
            merged.append(opcodes[index])
            index += 1
            continue
        end_i, end_j = i2, j2
        cursor = index + 1
        while cursor < len(opcodes):
            next_tag, n_i1, n_i2, _n_j1, n_j2 = opcodes[cursor]
            if next_tag != "equal":
                end_i, end_j = n_i2, n_j2
                cursor += 1
            elif n_i2 - n_i1 < MIN_EQUAL_RUN and cursor + 1 < len(opcodes) and opcodes[cursor + 1][0] != "equal":
                end_i, end_j = opcodes[cursor + 1][2], opcodes[cursor + 1][4]
                cursor += 2
            else:
                break
        kind = "insert" if i1 == end_i else "delete" if j1 == end_j else "replace"
        merged.append((kind, i1, end_i, j1, end_j))
        index = cursor
    return merged


class RevisionIds:
    def __init__(self, document: Any) -> None:
        ids = [0]
        for element in document.element.iter():
            value = element.get(w_tag("id"))
            if value is not None and value.lstrip("-").isdigit():
                ids.append(int(value))
        self.next_id = max(ids) + 1
        self.date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def wrapper(self, kind: str) -> Any:
        from docx.oxml import OxmlElement  # type: ignore

        element = OxmlElement(f"w:{kind}")
        element.set(w_tag("id"), str(self.next_id))
        element.set(w_tag("author"), REVISION_AUTHOR)
        element.set(w_tag("date"), self.date)
        self.next_id += 1
        return element


def mark_deleted(runs: list[Any], revisions: RevisionIds) -> Any:
    """Wrap runs in w:del (grouping adjacent siblings), turn their w:t into w:delText, return the last wrapper."""
    groups: list[list[Any]] = []
    for run in runs:
        if groups and groups[-1][-1].getnext() is run:
            groups[-1].append(run)
        else:
            groups.append([run])
    wrapper = None
    for group in groups:
        parent = group[0].getparent()
        wrapper = revisions.wrapper("del")
        parent.insert(parent.index(group[0]), wrapper)
        for run in group:
            wrapper.append(run)  # lxml moves the element
            for t in run.findall(w_tag("t")):
                t.tag = w_tag("delText")
            for instr in run.findall(w_tag("instrText")):
                instr.tag = w_tag("delInstrText")
    return wrapper


def merge_created_runs(paragraph: Any, created: list[Any]) -> None:
    """Re-join the single-character runs created during editing when their formatting is identical."""
    from lxml import etree  # type: ignore

    ours = set(created)  # holding the elements keeps their lxml proxies (and identities) alive

    def text_tag(run: Any) -> str | None:
        tags = {child.tag for child in run if child.tag != w_tag("rPr")}
        if len(tags) == 1 and tags <= {w_tag("t"), w_tag("delText")}:
            return tags.pop()
        return None

    def rpr_key(run: Any) -> bytes:
        rpr = run.find(w_tag("rPr"))
        return etree.tostring(rpr) if rpr is not None else b""

    for parent in [paragraph, *paragraph.iter()]:
        previous = None
        for child in list(parent):
            tag = text_tag(child) if child.tag == w_tag("r") and child in ours else None
            if tag and previous is not None and text_tag(previous) == tag and rpr_key(previous) == rpr_key(child):
                target = previous.findall(tag)[-1]
                for piece in child.findall(tag):
                    target.text = (target.text or "") + (piece.text or "")
                parent.remove(child)
                continue
            previous = child if tag else None


def apply_to_paragraph(
    paragraph: Any,
    source_text: str,
    replacement_text: str,
    revisions: RevisionIds | None = None,
    *, span=None, field_depth=None,
) -> bool:
    units = paragraph_units(paragraph)
    if span is None:
        span = locate_span(units, source_text)
    if span is None:
        return False
    start, end = span

    if normalize_for_match(units_text(units[start:end])) != normalize_for_match(source_text):
        return False
    if structure_conflict(paragraph, units, start, end, replacement_text, field_depth):
        return False
    created: list[Any] = []
    affected = []
    # Split only runs used by an actual edit. Unchanged fields, hyperlinks,
    # drawings, bookmarks and existing revision nodes remain untouched.
    original = units_text(units[start:end])
    edits = coalesce_opcodes(difflib.SequenceMatcher(None, original, replacement_text, autojunk=False).get_opcodes())
    touched = set()
    for kind, a, b, _, _ in edits:
        if kind == "equal":
            continue
        touched.update(range(start+a,start+b))
        if kind == "insert":
            if a > 0:
                prev = run_of(units[start+a-1][1])
                next_ = run_of(units[start+a][1]) if a < end-start else None
                if next_ is None or is_plain_run(prev, paragraph) or not is_plain_run(next_, paragraph):
                    touched.add(start+a-1)
                else:
                    touched.add(start+a)
            else:
                touched.add(start+a)
    for index in sorted(touched):
        run = run_of(units[index][1])
        if run is not None and all(run is not seen for seen in affected):
            affected.append(run)
    for run in affected:
        explode_run(run, created)
    units = paragraph_units(paragraph)  # same text, now one run per character inside the span
    span_runs = [run_of(units[index][1]) for index in range(start, end)]
    original = units_text(units[start:end])

    def new_node(style_run: Any, text: str) -> Any:
        run = make_run(style_run.find(w_tag("rPr")) if style_run is not None else None, text)
        created.append(run)
        if revisions is None:
            return run
        wrapper = revisions.wrapper("ins")
        wrapper.append(run)
        return wrapper

    # Apply from the end so the runs before each edit are still untouched when it is applied.
    for kind, i1, i2, j1, j2 in reversed(edits):
        if kind == "equal":
            continue
        new_text = replacement_text[j1:j2]
        if kind == "insert":
            prev_run = span_runs[i1 - 1] if i1 > 0 else None
            next_run = span_runs[i1] if i1 < len(span_runs) else None
            prefer_prev = prev_run is not None and (next_run is None or is_plain_run(prev_run, paragraph) or not is_plain_run(next_run, paragraph))
            node = new_node(prev_run if prefer_prev else next_run, new_text)
            if prefer_prev:
                prev_run.addnext(node)
            else:
                next_run.addprevious(node)
            continue
        doomed = span_runs[i1:i2]
        node = new_node(doomed[0], new_text) if kind == "replace" else None
        if revisions is not None:
            last_wrapper = mark_deleted(doomed, revisions)
            if node is not None:
                last_wrapper.addnext(node)  # deleted text first, then the inserted text
        else:
            if node is not None:
                doomed[0].addprevious(node)
            for run in doomed:
                run.getparent().remove(run)

    merge_created_runs(paragraph, created)
    return True


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------



def chapter_decisions(payload):
    if not isinstance(payload, dict) or "chapterReview" not in payload:
        return None
    review = payload["chapterReview"]
    fields = ("accepted", "rejected", "questions")
    if ("sourceSha256" not in payload or not isinstance(review, dict)
            or not isinstance(review.get("reviewSha256"), str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", review["reviewSha256"])
            or any(not isinstance(review.get(k), list)
                   or any(type(n) is not int or n <= 0 for n in review[k]) for k in fields)):
        raise ValueError("章节计划须包含原稿及审阅记录的 SHA256 和接受、拒绝、待核段号列表")
    ids = [n for k in fields for n in review[k]]
    targets = [item.get("paragraphId") for item in payload["replacements"]]
    if (len(set(ids)) != len(ids) or any(type(n) is not int for n in targets)
            or targets != review["accepted"]):
        raise ValueError("章节决定重复或与实际替换段号不一致，请重新选择")
    return {k: review[k] for k in ("reviewSha256", *fields)}


def read_inputs(source: Path, plan: Path, protect=(), *, include_review=False):
    from docx import Document
    source,plan=ensure_local_path(source),ensure_local_path(plan)
    if source.suffix.lower()!=".docx" or plan.suffix.lower()!=".json":
        raise ValueError("只接受本地 DOCX 原稿和明确的 JSON 修改计划")
    source_bytes,plan_bytes=source.read_bytes(),plan.read_bytes()
    source_sha=hashlib.sha256(source_bytes).hexdigest()
    payload=json.loads(plan_bytes.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    if isinstance(payload, dict) and "sourceSha256" in payload:
        expected=payload["sourceSha256"]
        if not isinstance(expected, str) or expected.lower()!=source_sha:
            raise ValueError("修改计划中的 sourceSha256 与当前原稿不一致，请重新审阅原稿和计划")
    items=normalize_replacements(payload)
    if not items:
        raise ValueError("修改计划为空")
    all_terms=tuple(sorted(set(protect).union(*(item.protectTerms for item in items))))
    for item in items:
        item.protectTerms=all_terms
    review=chapter_decisions(payload)
    inputs=Document(io.BytesIO(source_bytes)),items,source_sha,hashlib.sha256(plan_bytes).hexdigest()
    return (*inputs, review) if include_review else inputs


def preview_plan(doc, replacements, *, track_changes=False, stage=False, chapter_review=None):
    """Simulate all eligible edits. Stage only on a private, freshly loaded document."""
    from lcw_strategy import semantic_warnings

    if not stage:
        doc = copy.deepcopy(doc)
    index = ParagraphIndex(doc, replacements)
    if chapter_review:
        # Review IDs exclude empty and table paragraphs. The editing index includes both.
        body = [i for i, p in enumerate(index.paragraphs)
                if index.texts[i][0].strip() and next(p.iterancestors(w_tag("tbl")), None) is None]
        if any(pid > len(body) for k in ("accepted", "rejected", "questions") for pid in chapter_review[k]):
            raise ValueError("章节决定含超出原稿范围的段号")
    schedule = defaultdict(list)
    rows = []
    for number, item in enumerate(replacements, 1):
        matches = list(index.matches(item.sourceText))
        issues = list(replacement_check(item))
        row = {"index": number, "matchCount": len(matches), "selected": None,
               "issues": issues, "semanticWarnings": [], "quantityAssociationWarnings": []}
        rows.append(row)
        if not matches:
            issues.append("source_not_found")
        elif item.occurrence is None and len(matches) > 1:
            issues.append("multiple_paragraphs")
        elif item.occurrence is not None and item.occurrence > len(matches):
            issues.append("occurrence_out_of_range")
        if issues:
            continue
        chosen = row["selected"] = matches[(item.occurrence or 1) - 1]
        if chosen["ambiguousWithinParagraph"]:
            issues.append("ambiguous_within_paragraph")
            continue

        i = chosen["paragraphIndex"]
        start, end = chosen["start"], chosen["end"]
        full = index.texts[i][0]
        if chapter_review:
            pid = chapter_review["accepted"][number-1]
            if i != body[pid-1] or full.strip() != item.sourceText:
                issues.append("chapter_paragraph_mismatch")
                continue
        actual = full[start:end]
        expected = full[:start] + item.replacementText + full[end:]
        if actual == item.replacementText:
            issues.append("no_visible_change")
        # The unit of a protected number may lie just beyond the selection.
        for old, new in ((actual, item.replacementText), (full, expected)):
            check = replacement_check(Replacement(old, new, protectTerms=item.protectTerms))
            issues.extend(k for k in check if k not in issues)
        row["semanticWarnings"] = semantic_warnings(full, expected)
        row["quantityAssociationWarnings"] = quantity_association_warnings(full, expected)
        if any(max(start, a) < min(end, b) for a, b, _, _ in schedule[i]):
            issues.append("overlapping_revisions")
        if not issues:
            schedule[i].append((start, end, item, row))

    revisions = RevisionIds(doc) if track_changes else None
    combined = []
    for i, group in schedule.items():
        if not group:
            continue
        paragraph = index.paragraphs[i]
        original = current = index.texts[i][0]
        # Original offsets of edits on the left survive every edit on the right.
        # Never re-search for a source string inside newly inserted text.
        for start, end, item, row in sorted(group, reverse=True, key=lambda change: change[0]):
            expected = current[:start] + item.replacementText + current[end:]
            check = replacement_check(Replacement(current, expected, protectTerms=item.protectTerms))
            if check:
                row["issues"].extend(check)
                break
            if not apply_to_paragraph(paragraph, item.sourceText, item.replacementText,
                                      revisions, span=(start, end), field_depth=index.depth[paragraph]):
                row["issues"].append("protected_word_structure")
                break
            if units_text(paragraph_units(paragraph)) != expected:
                row["issues"].append("visible_text_mismatch")
                break
            current = expected
        else:
            if len(group) > 1:
                if current == original:
                    for _, _, _, row in group:
                        row["issues"].append("no_visible_change")
                combined.append({"paragraphIndex": i,
                                 "semanticWarnings": semantic_warnings(original, current),
                                 "quantityAssociationWarnings": quantity_association_warnings(original, current)})
            continue
        # A partial in-memory simulation cannot certify the remaining edits.
        for _, _, _, member in group:
            if not member["issues"]:
                member["issues"].append("paragraph_simulation_incomplete")

    for row in rows:
        row["willApply"] = not row["issues"]
    return {"total": len(rows), "applicable": sum(r["willApply"] for r in rows),
            "items": rows, "combinedParagraphs": combined}


def json_digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf8")).hexdigest()


@dataclass
class PreparedEdit:
    document: Any
    source: Path
    plan: Path
    terms: tuple[str, ...]
    receipt: dict
    preflight: Path | None


def prepare_edit(source, plan, protect=(), *, track_changes=False, for_save=False,
                 source_hash=None, plan_hash=None, preflight=None, preflight_hash=None):
    """The receipt describes the same simulation that will be saved if approved."""
    source, plan = map(ensure_local_path, (source, plan))
    doc, items, source_sha, plan_sha, review = read_inputs(source, plan, protect, include_review=True)
    if for_save and review and (preflight is None or not preflight_hash):
        raise ValueError("另存章节计划必须提供 --preflight 及确认前的 --expected-preflight-sha256")
    if source_hash is not None and source_hash.lower() != source_sha:
        raise ValueError("原稿与已核对预览的 SHA256 不一致，请重新预检和确认")
    if plan_hash is not None and plan_hash.lower() != plan_sha:
        raise ValueError("修改计划与已核对预览的 SHA256 不一致，请重新预检和确认")
    terms = items[0].protectTerms
    receipt = preview_plan(doc, items, track_changes=track_changes, stage=True, chapter_review=review)
    receipt.update(schemaVersion=1, toolVersion=VERSION, sourceSha256=source_sha, planSha256=plan_sha,
                   trackChanges=track_changes, protectTermsSha256=json_digest(terms),
                   protectTermCount=len(terms),
                   note="已在内存中预演修改，仍需作者复核事实、语义和实际计划。预检记录不代替作者确认。")
    if review is not None:
        receipt["chapterReview"] = review
    # Pin this value from the original dry-run stdout, independently of the file.
    receipt["preflightSha256"] = json_digest(receipt)
    if preflight_hash is not None:
        if preflight is None:
            raise ValueError("--expected-preflight-sha256 需要同时提供 --preflight")
        if preflight_hash.lower() != receipt["preflightSha256"]:
            raise ValueError("预检结果与已批准的摘要不一致，请重新预检和确认")
    if preflight is not None:
        preflight = ensure_local_path(preflight)
        verify_receipt(preflight, receipt)
    return PreparedEdit(doc, source, plan, terms, receipt, preflight)


def verify_receipt(path, receipt):
    if path.suffix.lower() != ".json" or not path.is_file():
        raise ValueError("请提供 dry-run --out-json 生成的本机 JSON 预检记录")
    saved = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    if json_digest(saved) != json_digest(receipt):
        raise ValueError("预检记录不匹配，原稿、计划、保护词、修订设置或预检结果有变化，请重新预检和确认")


def dry_run(source: Path, plan: Path, protect=(), *, track_changes=False):
    return prepare_edit(source, plan, protect, track_changes=track_changes).receipt


def save_prepared(prepared, output, *, confirmed):
    if not confirmed:
        raise ValueError("必须先人工确认每项修改，并使用 --confirmed 才能另存副本")
    output = ensure_local_path(output)
    if output.suffix.lower() != ".docx":
        raise ValueError("新副本必须为 DOCX")
    require_distinct_output(output, prepared.source, prepared.plan, prepared.preflight, fresh=True)
    pre = prepared.receipt
    if pre["applicable"] != pre["total"]:
        raise ValueError("部分修改无法安全匹配或改变了受保护事实；未写出副本，请先查看 dry-run")
    if prepared.preflight is not None:
        verify_receipt(prepared.preflight, pre)
    for path, field in ((prepared.source, "sourceSha256"), (prepared.plan, "planSha256")):
        if hashlib.sha256(ensure_local_path(path).read_bytes()).hexdigest() != pre[field]:
            raise ValueError("预检后的文件已变化，请重新预检和确认")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = output.open("xb")
    except FileExistsError:
        raise ValueError("新副本路径已存在，请另取文件名")
    try:
        with handle:
            prepared.document.save(handle)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return {"appliedCount": pre["total"], "skippedCount": 0, "outputPath": str(output),
            "sourceSha256": pre["sourceSha256"], "planSha256": pre["planSha256"],
            "trackChanges": pre["trackChanges"], "preflightSha256": pre["preflightSha256"],
            "protectTermsSha256": pre["protectTermsSha256"],
            "preflightVerified": prepared.preflight is not None,
            "note": "仅应用已确认的具体文字，不生成内容、不保证分数变化；请阅读全文并核对事实。"}


def apply_replacements(source: Path, plan: Path, output: Path, *, confirmed=False,
                       track_changes=False, protect=(), source_hash=None, plan_hash=None, preflight=None, preflight_hash=None):
    """Compatibility API for trusted in-process callers. The CLI requires a prior binding."""
    if not confirmed:
        raise ValueError("必须先人工确认每项修改，并使用 --confirmed 才能另存副本")
    prepared = prepare_edit(source, plan, protect, track_changes=track_changes, for_save=True, source_hash=source_hash,
                            plan_hash=plan_hash, preflight=preflight, preflight_hash=preflight_hash)
    return save_prepared(prepared, output, confirmed=confirmed)


def force_utf8_stdout():
    for stream in (sys.stdout,sys.stderr):
        try:stream.reconfigure(encoding="utf-8",errors="replace")
        except Exception:pass


def main(argv=None):
    force_utf8_stdout()
    parser=argparse.ArgumentParser(description="预览及另存作者批准的具体表述修改；不自动写作或优化检测分数")
    subs=parser.add_subparsers(dest="command",required=True)
    for name in ("dry-run","apply"):
        cmd=subs.add_parser(name)
        cmd.add_argument("docx",type=Path);cmd.add_argument("plan",type=Path)
        cmd.add_argument("--protect-terms",nargs="+",default=[])
        cmd.add_argument("--out-json",type=Path)
        cmd.add_argument("--track-changes",action="store_true")
        if name=="apply":
            cmd.add_argument("--out",type=Path,required=True)
            cmd.add_argument("--confirmed",action="store_true")
            cmd.add_argument("--preflight",type=Path,help="dry-run --out-json 保存的预检记录，须使用相同保护词和修订设置")
            cmd.add_argument("--expected-preflight-sha256", help="从作者确认前的 dry-run 结果保留的 preflightSha256")
            cmd.add_argument("--expected-source-sha256")
            cmd.add_argument("--expected-plan-sha256")
            cmd.add_argument("--reports-dir",type=Path,help="改前、改后和对比报告的本机目录")
    args=parser.parse_args(argv)
    print("可选编辑辅助只执行你批准的具体替换；不代写、不担保检测结果。请先阅读全文并核对事实。",file=sys.stderr)
    print(PRIVACY_NOTICE,file=sys.stderr)
    try:
        source,plan=map(ensure_local_path,(args.docx,args.plan))
        out_json=ensure_local_path(args.out_json) if args.out_json else None
        if args.command=="dry-run":
            require_distinct_output(out_json,source,plan,fresh=True)
            if out_json and out_json.suffix.lower() != ".json":
                raise ValueError("预检记录须使用 .json 扩展名")
            result=dry_run(source,plan,args.protect_terms,track_changes=args.track_changes)
        else:
            out=ensure_local_path(args.out)
            preflight = ensure_local_path(args.preflight) if args.preflight else None
            require_distinct_output(out_json, source, plan, out, preflight, fresh=True)
            if not args.confirmed:
                raise ValueError("必须先人工确认每项修改，并使用 --confirmed 才能另存副本")
            if preflight is None:
                if not (args.expected_source_sha256 and args.expected_plan_sha256):
                    raise ValueError("请用 dry-run --out-json 保存预检记录，核对并确认后在 apply 传入 --preflight")
                print("旧版双指纹模式仅绑定原稿和计划。请改用 --preflight 绑定保护词和修订设置。", file=sys.stderr)

            from lcw_workflow import run_confirmed
            result=run_confirmed(source,plan,out,confirmed=args.confirmed,
                track_changes=args.track_changes,protect=args.protect_terms,
                source_hash=args.expected_source_sha256,plan_hash=args.expected_plan_sha256,
                reports_dir=args.reports_dir, preflight=preflight,
                preflight_hash=args.expected_preflight_sha256)
        if out_json:
            write_json(out_json,result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if args.command=="dry-run":
            return 1 if result["applicable"]!=result["total"] else 0
        return 0 if result["workflowStatus"]=="COMPLETE" else 1
    except Exception as exc:
        print(f"未完成：{exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
