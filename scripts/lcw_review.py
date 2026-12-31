#!/usr/bin/env python3
"""Read-only fact comparison and before/after observations. Never judge success by a lower score."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from itertools import zip_longest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from aigc_detox_lcw_scan import (  # noqa: E402
    build_chunks,
    chunk_to_dict,
    count_chars,
    ensure_local_path,
    PRIVACY_NOTICE,
    scan_trace_features,
    split_sentences,
)
from lcw_document import DocumentSnapshot, extract_docx
from lcw_io import require_distinct_output
from lcw_facts import CITATION_RE, difference, facts, quantity_association_warnings
from lcw_scoring import CONFIG, normalize_style, score_chunks
from lcw_strategy import semantic_warnings


def read_snapshot(path: Path) -> DocumentSnapshot:
    path = ensure_local_path(path)
    if path.suffix.lower() != ".docx":
        raise ValueError("复检只支持本地 DOCX 原稿和副本")
    return extract_docx(path.read_bytes())


def snapshot(path: Path) -> tuple[list[str], list[str]]:
    doc = read_snapshot(path)
    return doc.body, list(doc.paragraphs)


def aligned(before, after):
    def anchors(lines):
        return [CITATION_RE.sub("", text).strip() or text for text in lines]

    matcher = difflib.SequenceMatcher(None, anchors(before), anchors(after), autojunk=False)
    for op, i, j, a, b in matcher.get_opcodes():
        if op != "replace" or j - i == b - a:
            yield from zip_longest(range(i, j), range(a, b))
            continue
        # Keep order but let an insertion/deletion next to an edit take its own row.
        left, right = i, a
        while left < j and right < b:

            def similarity(x, y):
                return difflib.SequenceMatcher(None, before[x][:350], after[y][:350]).ratio()

            if b - right > j - left and similarity(left, right + 1) > similarity(left, right) + 0.1:
                yield None, right
                right += 1
            elif j - left > b - right and similarity(left + 1, right) > similarity(left, right) + 0.1:
                yield left, None
                left += 1
            else:
                yield left, right
                left += 1
                right += 1
        yield from zip_longest(range(left, j), range(right, b))


def analyze(lines, *, roles=None):
    chunks = [chunk_to_dict(c) for c in build_chunks("\n".join(lines), roles=roles)]
    scores = score_chunks(chunks) if chunks else []
    return analysis_metrics(chunks, scores)


def analysis_metrics(chunks, scores):
    per = defaultdict(list)
    for c, r in zip(chunks, scores, strict=True):
        per[c["paragraphId"] - 1].append((c["charCount"], r["styleScore"]))

    def average(parts):
        return sum(n * v for n, v in parts) / sum(n for n, v in parts) if parts else None

    values = {i: average(items) for i, items in per.items()}
    total = average([pair for pairs in per.values() for pair in pairs])
    traces = [c["traceFeatures"] for c in chunks]
    all_lengths = [count_chars(s) for c in chunks for s in split_sentences(normalize_style(c["text"]))]
    cv = [t["sentenceLengthCV"] for t in traces if t["sentenceCount"] >= 4]
    return {
        "scores": values,
        "style": round(total, 6) if total is not None else None,
        "lengths": all_lengths,
        "cv": round(sum(cv) / len(cv), 3) if cv else None,
        "risk": sum(t["riskHitCount"] for t in traces),
        "signals": sorted({s for t in traces for s in t["allRiskSignals"]}),
        "mitigating": sum(len(t["allMitigatingSignals"]) for t in traces),
        "templatePhrases": sum(t["hitCounts"]["template"] for t in traces),
        "genericClaims": sum(t["genericClaimCount"] for t in traces),
        "connectorDensity": round(sum(t["connectorCount"] for t in traces) / max(1, len(all_lengths)), 3),
    }


def _table_changes(original, rewritten, left, right):
    """Compare matching cell locations independently of prose sequence alignment."""
    def keyed(positions):
        # Unknown row/column coordinates use the extraction ordinal as fallback.
        return {(pos if pos[0] is not None else (*pos, i)): i
                for i, pos in positions.items()}

    a, b = keyed(left), keyed(right)
    rows = []
    for key in dict.fromkeys((*a, *b)):
        i, j = a.get(key), b.get(key)
        old = original[i] if i is not None else ""
        new = rewritten[j] if j is not None else ""
        if old != new:
            table, row, column, paragraph = key[:4]
            rows.append({"table": table, "row": row, "column": column, "paragraph": paragraph,
                         "beforeId": i+1 if i is not None else None,
                         "afterId": j+1 if j is not None else None,
                         "semanticWarnings": semantic_warnings(old, new)})
    return rows


def _extra_positions(body, lines):
    # Legacy compare(..., all_before=...) callers do not supply XML coordinates.
    positions = {}
    cursor = 0
    for i, line in enumerate(lines):
        if cursor < len(body) and line == body[cursor]:
            cursor += 1
        else:
            positions[i] = (None, None, None, len(positions) + 1)
    return positions


def compare_snapshots(left, right, protect=(), *, metrics=None):
    if metrics is None:
        metrics = tuple(analyze(doc.body, roles=doc.paragraph_roles()) for doc in (left, right))
    return compare(left.body, right.body, protect,
                   all_before=left.paragraphs, all_after=right.paragraphs,
                   positions=(left.table_positions, right.table_positions), metrics=metrics)


def compare(before, after, protect=(), *, all_before=None, all_after=None,
            positions=None, metrics=None):
    original = before if all_before is None else all_before
    rewritten = after if all_after is None else all_after
    changes = difference("\n".join(original), "\n".join(rewritten), protect)
    a, b = metrics if metrics is not None else (analyze(before), analyze(after))
    if positions is None:
        positions = _extra_positions(before, original), _extra_positions(after, rewritten)
    table_changes = _table_changes(original, rewritten, *positions)
    rows = []
    regression = flattened = False
    for i, j in aligned(before, after):
        old = before[i] if i is not None else ""
        new = after[j] if j is not None else ""
        v, w = a["scores"].get(i), b["scores"].get(j)
        issues = []
        if v is not None and w is None:
            issues.append("原正文段落删除或不再可评分")
        if w is not None and w >= CONFIG["high"] and (v is None or v < CONFIG["high"]):
            issues.append("新增高风险段")
        if old != new and new and w is not None:
            t, u = scan_trace_features(old), scan_trace_features(new)
            if t.sentenceCount >= 4 and u.sentenceCount >= 4:
                if not t.uniformSentenceRhythm and u.uniformSentenceRhythm:
                    regression = True
                    issues.append("节奏变得过于均匀")
                if u.sentenceLengthCV < 0.6 * t.sentenceLengthCV:
                    flattened = True
                    issues.append("句长变化低于原来的六成")
            if u.uniformClauseRhythm and not t.uniformClauseRhythm:
                regression = True
                issues.append("小句节奏趋同")

            def tiny(s):
                return sum(0 < count_chars(x) <= 5 for x in re.split(r"[。！？!?；;]", s))

            if tiny(new) >= tiny(old) + 2:
                issues.append("新增多个极短句，需确认语义")
        rows.append(
            {
                "beforeId": None if i is None else i + 1,
                "afterId": None if j is None else j + 1,
                "before": v,
                "after": w,
                "delta": None if v is None or w is None else w - v,
                "issues": issues,
                "semanticWarnings": semantic_warnings(old, new) if old and new else [],
            }
        )

    losses, gains = Counter(), Counter()
    associations = []
    for i, j in aligned(original, rewritten):
        old = original[i] if i is not None else ""
        new = rewritten[j] if j is not None else ""
        if old == new:
            continue
        if old and new:
            associations.extend(dict(w, beforeParagraph=i+1, afterParagraph=j+1)
                                for w in quantity_association_warnings(old, new))
        old_facts, new_facts = facts(old, protect), facts(new, protect)
        for key in old_facts:
            losses.update(old_facts[key] - new_facts[key])
            gains.update(new_facts[key] - old_facts[key])
    changes["movedFacts"] = sorted((losses & gains).elements())
    report = {
        "paragraphs": {"before": len(before), "after": len(after)},
        "alignment": rows,
        "tableChanges": table_changes,
        "semanticWarningCount": sum(len(row["semanticWarnings"]) for row in (*rows, *table_changes)),
        "chars": {"before": sum(map(count_chars, before)), "after": sum(map(count_chars, after))},
        "facts": changes,
        "quantityAssociationWarnings": associations,
        "sentenceRhythm": {
            "beforeCV": a["cv"],
            "afterCV": b["cv"],
            "lengthsBefore": a["lengths"],
            "lengthsAfter": b["lengths"],
            "regression": regression,
            "flattened": flattened,
        },
    }
    for key in ("style", "risk", "mitigating", "templatePhrases", "genericClaims", "connectorDensity"):
        report[key] = {
            "before": a[key],
            "after": b[key],
            "delta": None if None in (a[key], b[key]) else b[key] - a[key],
        }
    start, end = set(a["signals"]), set(b["signals"])
    report["risk"].update(fixed=sorted(start - end), kept=sorted(start & end), introduced=sorted(end - start))
    return report


def verdict_of(report):
    data=report["facts"]
    issues=[]
    for key,label in (("Citations","引用"),("Numbers","数字"),("Models","模型或保护词"),("Quantities","数值与单位组合")):
        if data["lost"+key]:
            issues.append(f"丢失{label}，请核对")
    lost=bool(issues)
    if any(data["added"+k] for k in ("Citations","Numbers","Models","Quantities")):
        issues.append("检测到新增受保护内容，请核对真实来源")
    if data["movedFacts"]:
        issues.append("识别到受保护内容跨段位置变化，需核对关联")
    if report.get("quantityAssociationWarnings"):
        issues.append("对象与数值的对应关系可能变了，请人工核对")
    if report.get("tableChanges"):
        issues.append("表格文字或位置有变化，请按单元格核对")
    if report.get("semanticWarningCount") or any(row.get("semanticWarnings") for row in report["alignment"]):
        issues.append("否定、方向、确定性、条件或引文归属等表达线索有变化，请逐段核实含义")
    if any(row["beforeId"] is not None and row["afterId"] is None for row in report["alignment"]):
        issues.append("原文段落减少，请核对是否遗漏信息")
    if any(row["beforeId"] is None and row["afterId"] is not None for row in report["alignment"]):
        issues.append("新增正文段落，请核对其内容来源")
    if any(issue != "新增高风险段" for row in report["alignment"] for issue in row["issues"]):
        issues.append("正文范围或表达节奏出现变化，请结合上下文复核")
    # Style values and differences are observations, never the approval criterion.
    return ("FACT_CHANGE" if lost else "CHECK" if issues else "REVIEW"),issues


def force_utf8_stdout() -> None:
    """Windows 控制台默认 GBK，中文报告会变乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def main(argv=None):
    force_utf8_stdout()
    parser=argparse.ArgumentParser(description="只读比较原稿与修订副本：事实保护和风格提示变化，不以降分作为通过标准")
    parser.add_argument("before",type=Path)
    parser.add_argument("after",type=Path)
    parser.add_argument("--json",dest="json_path",type=Path)
    parser.add_argument("--protect-terms",nargs="+",default=[])
    args=parser.parse_args(argv)
    print("复检不是事实真伪证明、作者鉴定或检测担保；请自行阅读全文并核实修改。",file=sys.stderr)
    print(PRIVACY_NOTICE,file=sys.stderr)
    try:
        before,after=map(ensure_local_path,(args.before,args.after))
        out=ensure_local_path(args.json_path) if args.json_path else None
        require_distinct_output(out,before,after,fresh=True)
        report = compare_snapshots(read_snapshot(before), read_snapshot(after), args.protect_terms)
        verdict,problems=verdict_of(report)
        report.update(verdict=verdict,problems=problems,
            note="提示分前后变化仅为本地观察；不要求下降，不判断文章优劣。人工审阅是最终步骤。")
        if out:
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("x",encoding="utf8",newline="\n") as f:
                json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
        # Print useful status only; fact details and locations remain in optional local JSON.
        print(json.dumps({"verdict":verdict,"notes":problems,"styleObservation":report["style"],
                          "factsChanged":any(v for k,v in report["facts"].items() if isinstance(v,list)),
                          "semanticWarningCount":report["semanticWarningCount"],
                          "tableChangeCount":len(report["tableChanges"]),
                          "quantityAssociationWarningCount":len(report["quantityAssociationWarnings"]),
                          "jsonPath":str(out) if out else None,"note":report["note"]},ensure_ascii=False,indent=2))
        return {"REVIEW":0,"CHECK":1,"FACT_CHANGE":2}[verdict]
    except Exception as exc:
        print(f"复检未完成：{exc}",file=sys.stderr)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
