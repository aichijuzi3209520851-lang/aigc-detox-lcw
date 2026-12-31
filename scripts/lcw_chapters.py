"""Prepare local chapter packets and turn explicit selections into an editing plan."""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

from docx import Document
from docx.text.paragraph import Paragraph

from aigc_detox_lcw_scan import VERSION, PRIVACY_NOTICE, detect_with_analysis
from lcw_document import (ensure_local_path, iter_body_paragraph_elements,
                          paragraph_element_text, count_chars, w_tag)
from lcw_edit import (ParagraphIndex, Replacement, force_utf8_stdout, json_digest,
                      replacement_check, write_json)
from lcw_facts import facts, quantity_association_warnings
from lcw_html import section_name
from lcw_io import unique_fields
from lcw_proposals import propose, unresolved, wording_risks
from lcw_strategy import semantic_warnings
from lcw_workflow import sha
from lcw_sheet import review_html


def read_json(path):
    return json.loads(ensure_local_path(path).read_text("utf-8-sig"), object_pairs_hook=unique_fields)


def require_text(value):
    return isinstance(value, str) and bool(value.strip())


def author_input(path, digest, paragraphs, sections, *, notes_only=False):
    if not path:
        if notes_only:
            raise ValueError("单独审阅助手意见须提供 --notes 和已通读段号")
        return [], {}
    data = read_json(path)
    if data.get("sourceSha256") != digest:
        raise ValueError("研究材料或建议与当前文稿不匹配")
    if data.keys() - {"sourceSha256", "evidence", "suggestions", "questions", "reviewedParagraphs"}:
        raise ValueError("仅接受当前论文的材料摘录与逐段建议")
    if (notes_only or "reviewedParagraphs" in data) and (data.get("reviewedParagraphs") != list(sections)
                                        or any(type(i) is not int for i in data["reviewedParagraphs"])):
        raise ValueError("逐段复核范围不符，请核对遗漏、顺序或重复段号")
    additions = {}
    for key, fields in (("evidence", ("claim", "source", "locator", "excerpt")),
                        ("questions", ("sourceText", "reason", "question")),
                        ("suggestions", ("sourceText", "reason", "replacementText"))):
        entries = data.get(key, [])
        if not isinstance(entries, list):
            raise ValueError(f"{key} 应为列表")
        for row in entries:
            pid = row["paragraphId"]
            if type(pid) is not int or pid not in sections or not all(require_text(row.get(k)) for k in fields):
                raise ValueError(f"{key} 的段号未纳入或字段缺失")
            text = paragraphs[pid-1]
            if key == "evidence":
                if text.count(row["claim"]) != 1:
                    raise ValueError(f"材料对应的论断须在第 {pid} 段唯一定位")
            elif key == "questions":
                if pid in additions or row["sourceText"] != text:
                    raise ValueError(f"第 {pid} 段提问重复或原文不符")
                additions[pid] = dict(reason=row["reason"], questions=[row["question"]])
            else:
                if pid in additions or row["sourceText"] != text or row["replacementText"] == text:
                    raise ValueError(f"第 {pid} 段建议重复、原文不符或没有改动")
                checks = row.get("checks")
                if not isinstance(checks, list) or not checks or not all(map(require_text, checks)):
                    raise ValueError(f"第 {pid} 段须明确事实核查项")
                additions[pid] = {k: row[k] for k in ("replacementText", "reason", "checks")}
                if "anchors" in row:
                    anchors = row["anchors"]
                    if not isinstance(anchors, list) or not anchors or not all(
                            require_text(a) and len(a.strip()) >= 2 and a in text and a in row["replacementText"]
                            for a in anchors):
                        raise ValueError(f"第 {pid} 段的具体措辞须逐字见于本段原文和拟改稿")
                    additions[pid]["checks"] = checks + ["原文与拟改均有的措辞，请核对指向和范围：" + "、".join(anchors)]
    return data.get("evidence", []), additions


def locate(document, paragraphs):
    positions = {}
    for index, p in enumerate(iter_body_paragraph_elements(document)):
        if next(p.iterancestors(w_tag("tbl")), None) is not None:
            continue
        text = paragraph_element_text(p).strip()
        if text:
            pid = len(positions) + 1
            if text.replace("\n", " ") != paragraphs[pid-1]:
                raise ValueError("检测与 Word 的段落位置不一致")
            positions[pid] = (index, p, text)
    if len(positions) != len(paragraphs):
        raise ValueError("Word 正文段数与检测不一致")
    return positions


def make_rows(document, paragraphs, sections, evidence, additions, protect, short, *, notes_only=False):
    positions = locate(document, paragraphs)
    proposals = propose(paragraphs, sections, evidence=evidence, protect=protect)
    by_paragraph = {}
    for record in evidence:
        by_paragraph.setdefault(record["paragraphId"], []).append(record)
    rows = []
    for pid, section in sections.items():
        text = paragraphs[pid-1]
        records = by_paragraph.get(pid, [])
        local = proposals.get(pid, {})
        edit = additions.get(pid, local if not notes_only or local.get("questions") else {})
        questions = list(local.get("questions", []))
        target = edit.get("replacementText", "")
        checks = list(edit.get("checks", []))
        if pid in additions and questions and target:
            raise ValueError(f"第 {pid} 段仍有待补材料，请先核实原始记录")
        if pid in additions:
            questions.extend(edit.get("questions", []))
        if pid in short:
            target = ""
            checks.append("短段不计分，仅读取材料缺口，不作替换。")
        if target:
            if target == text or not require_text(target) or "\n" in target or "\r" in target:
                raise ValueError(f"第 {pid} 段候选必须是有改动的单个完整段落")
            change = Replacement(text, target, protectTerms=tuple(protect))
            if replacement_check(change) or quantity_association_warnings(text, target):
                raise ValueError(f"第 {pid} 段存在数字、单位、引用、术语或对应关系变化")
            if pid in additions and unresolved(target, records):
                raise ValueError(f"第 {pid} 段拟改稿含缺少依据的论断，请先核实材料")
            if "\n" in positions[pid][2] or "\t" in text or "\t" in target:
                questions.append("段内含手动换行或制表符，请作者在 Word 中核对版式并处理。")
            warnings = semantic_warnings(text, target)
            checks.extend("含义变化提醒 · " + w["category"] for w in warnings)
            if any(w["category"] == "逐项全称判断" and w["after"] > w["before"] for w in warnings):
                questions.append("拟改新增逐项全称判断。请保留原文的适用范围；若确有依据，请先由作者核实各项。")
            questions.extend(wording_risks(text, target, warnings))
        if questions:
            target = ""
        row = dict(paragraphId=pid, section=section, sourceText=text, replacementText=target,
                   action="ask" if questions else "suggest" if target else "retain",
                   reason=edit.get("reason", ""), checks=checks, questions=questions,
                   evidence=records)
        if questions and not notes_only and pid not in short and pid not in additions and local.get("previewOnly"):
            row["previewOnly"] = local["previewOnly"]
        if edit:
            row["origin"] = "提供的逐段建议" if pid in additions else "本地规则"
            row["protected"] = {k: list(v.elements()) for k, v in facts(text, protect).items() if v}
        rows.append(row)
    candidates = [r for r in rows if r["replacementText"]]
    if candidates:
        index = ParagraphIndex(document, [Replacement(r["sourceText"], r["replacementText"]) for r in candidates])
        for r in candidates:
            slot = positions[r["paragraphId"]][0]
            matches = [m["paragraphIndex"] for m in index.matches(r["sourceText"])]
            r["occurrence"] = matches.index(slot) + 1
    return rows, positions


def annotate(doc, rows, positions, path):
    added, skipped = [], []
    for row in rows:
        if row["action"] == "retain":
            continue
        pid = row["paragraphId"]
        _, p, _ = positions[pid]
        runs = Paragraph(p, doc).runs
        if (p.getparent() is not doc.element.body or not runs
                or any(c.tag not in (w_tag("r"), w_tag("pPr")) for c in p)
                or any(c.tag not in (w_tag("rPr"), w_tag("t")) for run in runs for c in run._r)):
            skipped.append(pid)
            continue
        note = "\n".join([f"第 {pid} 段 · {row['reason']}",
                          "拟改：" + (row["replacementText"] or "保留原文，待核实"),
                          *row["checks"], *row["questions"]])
        doc.add_comment(runs, text=note, author="小橘", initials="LCW")
        added.append(pid)
    with path.open("xb") as handle:
        doc.save(handle)
    return {"annotated": added, "skipped": skipped}


def packets(rows, limit=4000):
    # A paragraph is indivisible even when it exceeds a package's target length.
    batch, size = [], 0
    for row in rows:
        n = count_chars(row["sourceText"])
        if batch and (row["section"] != batch[0]["section"] or size + n > limit):
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += n
    if batch:
        yield batch


def prepare(source, out_dir, *, notes=None, protect=(), comments=False, notes_only=False):
    source = ensure_local_path(source)
    if source.suffix.lower() != ".docx":
        raise ValueError("章节改稿仅支持 DOCX")
    report, analysis = detect_with_analysis(source, out_dir)
    folder = Path(report["summaryPath"]).parent
    if report["pdfError"] or not report["pdfPath"]:
        raise ValueError(f"改前 PDF 未生成，请查看 {folder} 中的摘要")
    paragraphs = analysis.document.body
    sections = {c["paragraphId"]: section_name(c) for c in analysis.chunks}
    short = {e["paragraphId"]: e["shortSection"] for e in report["coverage"]["excludedSections"]
             if "shortSection" in e and unresolved(paragraphs[e["paragraphId"]-1])}
    sections = dict(sorted((sections | short).items()))
    digest = report["sourceSha256"]
    evidence, additions = author_input(notes, digest, paragraphs, sections, notes_only=notes_only)
    doc = Document(io.BytesIO(source.read_bytes()))
    if any(additions.get(i, {}).get("replacementText") for i in short):
        raise ValueError("待补短段仅作核实，请勿提交替换")
    rows, positions = make_rows(doc, paragraphs, sections, evidence, additions, protect, short, notes_only=notes_only)
    files = ["写作自检报告.html", "写作自检报告.pdf", "摘要.json"]
    index = dict(version=VERSION, sourceSha256=digest, protectTerms=list(protect), notesOnly=notes_only,
                 paragraphIds=list(sections), shortReview=list(short), packetCount=0, evidenceCount=len(evidence),
                 materials=[{k: e[k] for k in ("paragraphId", "claim", "source", "locator")} for e in evidence],
                 pending=[dict(paragraphId=r["paragraphId"], questions=r["questions"]) for r in rows if r["questions"]])
    for i, batch in enumerate(packets(rows), 1):
        name = f"章节-{i:03}.json"
        first, last = batch[0]["paragraphId"], batch[-1]["paragraphId"]
        write_json(folder / name, dict(sourceSha256=digest, packet=i, rows=batch,
                   preceding=paragraphs[first-2] if first > 1 else "",
                   following=paragraphs[last] if last < len(paragraphs) else ""))
        files.append(name)
        index["packetCount"] = i
    if comments:
        files.append("审阅批注.docx")
        index["comments"] = annotate(doc, rows, positions, folder / files[-1])
    index["files"] = {name: sha(folder / name) for name in files}
    if sha(source) != digest:
        raise ValueError("改前检测期间原稿已变，请重新准备")
    review = json_digest(index)
    write_json(folder / "审阅索引.json", index)
    sheet = folder / "章节审阅.html"
    with sheet.open("x", encoding="utf8", newline="\n") as handle:
        handle.write(review_html(rows, review, index))
    return dict(stage="REVIEW_REQUIRED", folder=str(folder), reviewPath=str(sheet),
                sourceSha256=digest, reviewSha256=review, packetCount=index["packetCount"],
                comments=index.get("comments"), **{key: [r["paragraphId"] for r in rows if r["action"] == key]
                                                for key in ("suggest", "ask", "retain")})


def select(source, folder, output, *, decisions=None, accept_all=False, accept=(), reject=(), expected=None):
    source, folder, output = map(ensure_local_path, (source, folder, output))
    if output.suffix.lower() != ".json":
        raise ValueError("请指定新的计划 JSON 路径")
    index = read_json(folder / "审阅索引.json")
    page = ensure_local_path(folder / "章节审阅.html")
    if not page.is_file() or not page.stat().st_size:
        raise ValueError("章节审阅页缺失")
    digest, review = sha(source), json_digest(index)
    if decisions:
        if accept_all or accept or reject or expected:
            raise ValueError("下载的决定与命令行选择不能混用")
        decision = read_json(decisions)
        expected, accept, reject = (decision[k] for k in ("reviewSha256", "accepted", "rejected"))
    if expected != review or index["sourceSha256"] != digest or index["version"] != VERSION:
        raise ValueError("审阅索引、工具或文稿版本不符，请重新准备")
    files = ["写作自检报告.html", "写作自检报告.pdf", "摘要.json"]
    if "comments" in index:
        files.append("审阅批注.docx")
    names = [f"章节-{i:03}.json" for i in range(1, index["packetCount"] + 1)]
    for name in files + names:
        path = ensure_local_path(folder / name)
        if not path.is_file() or not path.stat().st_size or sha(path) != index["files"][name]:
            raise ValueError(f"{name} 缺失或内容已变")
    rows = []
    for i, name in enumerate(names, 1):
        packet = read_json(folder / name)
        if packet["packet"] != i or packet["sourceSha256"] != digest:
            raise ValueError("章节包错位或来自不同文稿")
        rows.extend(packet["rows"])
    ids = [r["paragraphId"] for r in rows]
    summary = read_json(folder / "摘要.json")
    covered = sorted({c["paragraphId"] for c in summary["segments"]} | set(index["shortReview"]))
    if not ids or ids != covered or ids != index["paragraphIds"] or summary["sourceSha256"] != digest:
        raise ValueError("正文覆盖不完整或存在重复段号")
    if page.read_text("utf8") != review_html(rows, review, index):
        raise ValueError("章节审阅页内容已变，请重新准备并核对")
    available = {r["paragraphId"] for r in rows if r["action"] == "suggest"}
    if accept_all:
        if accept:
            raise ValueError("批量与逐项接受不能混用")
        accept = sorted(available - set(reject))
    if not isinstance(accept, (list, tuple)) or not isinstance(reject, (list, tuple)):
        raise ValueError("接受和拒绝均须为段号列表")
    choices = [*accept, *reject]
    if (any(type(i) is not int for i in choices) or len(choices) != len(set(choices))
            or set(choices) != available):
        raise ValueError("每个可改段必须且只能决定一次，不能选择保留或待补段")
    selected = set(accept)
    history = dict(reviewSha256=review, accepted=sorted(selected), rejected=sorted(reject),
                   questions=[r["paragraphId"] for r in rows if r["questions"]])
    edits = [{k: r[k] for k in ("sourceText", "replacementText", "reason", "occurrence")}
             | {"protectTerms": index["protectTerms"], "paragraphId": r["paragraphId"]}
             for r in rows if r["paragraphId"] in selected]
    write_json(output, dict(sourceSha256=digest, chapterReview=history, replacements=edits))
    return dict(stage="PREFLIGHT_REQUIRED" if edits else "NO_EDITS", plan=str(output), **history)


def main(argv=None):
    force_utf8_stdout()
    parser = argparse.ArgumentParser(description="按章审阅指定论文，保留原稿。选择仅产生待预检计划。")
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("prepare", help="生成改前报告和章节建议")
    p.add_argument("source", type=Path)
    p.add_argument("--out-dir", type=Path, default=Path("report"))
    p.add_argument("--notes", type=Path, help="作者指定的材料摘录和逐段建议 JSON")
    p.add_argument("--notes-only", action="store_true", help="只展示所提供的拟改，保留本地待核问题，须提交完整通读段号")
    p.add_argument("--protect-terms", dest="protect", nargs="+", default=[])
    p.add_argument("--comments", action="store_true", help="另存批注审阅副本")
    p.set_defaults(run=prepare)
    p = sub.add_parser("select", help="将已审阅的选择编成计划，不修改 Word")
    p.add_argument("source", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", dest="output", type=Path, required=True)
    p.add_argument("--decisions", type=Path)
    p.add_argument("--expected-review-sha256", dest="expected")
    p.add_argument("--accept-all", action="store_true")
    p.add_argument("--accept", type=int, nargs="+", default=[])
    p.add_argument("--reject", type=int, nargs="+", default=[])
    p.set_defaults(run=select)
    print(PRIVACY_NOTICE, file=sys.stderr)
    args = vars(parser.parse_args(argv))
    run = args.pop("run")
    try:
        result = run(**args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"章节审阅未完成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
