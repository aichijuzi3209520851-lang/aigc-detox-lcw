#!/usr/bin/env python3
"""Local editing/report workflow: all deliverables or an explicit incomplete result."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

from aigc_detox_lcw_scan import VERSION, Analysis, detect_with_analysis, ensure_local_path, write_json, PRIVACY_NOTICE
from lcw_html import comparison_html, comparison_scope, changed_paragraphs_html
from lcw_io import require_distinct_output, unique_fields
from lcw_review import snapshot, analysis_metrics, compare_snapshots, read_snapshot, verdict_of


class _PairReport(dict):
    """Keep raw snapshot data out of the report mapping and serialized receipts."""
    def __init__(self, report, analysis):
        super().__init__(report)
        self.analysis = analysis


def detect(path, folder):
    return _PairReport(*detect_with_analysis(path, folder))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def external_record(path, source_sha, output_sha):
    """Read only the author's transcription. Report references are labels, never paths."""
    if path is None:
        return {"status": "NOT_PROVIDED"}
    errors = []
    record = {"status": "INCOMPLETE", "origin": "author_transcription", "verified": False,
              "issues": errors}
    try:
        path = ensure_local_path(path)
        if path.suffix.lower() != ".json" or not path.is_file():
            raise ValueError
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        errors.append("请提供本机 UTF-8 JSON 第三方报告转录文件")
        return record
    record["transcriptionSha256"] = hashlib.sha256(raw).hexdigest()
    fields = ("platform", "version", "metric", "unit")
    for side, label, key, digest in (("before", "改前", "sourceSha256", source_sha),
                                     ("after", "改后", "outputSha256", output_sha)):
        item = data.get(side)
        if not isinstance(item, dict):
            errors.append(f"缺少{label}第三方报告记录")
            continue
        if not isinstance(item.get(key), str) or item[key].lower() != digest:
            errors.append(f"{label}第三方记录的 {key} 与文稿不匹配")
            continue
        names = (*fields, "reportRef")
        if not all(isinstance(item.get(k), str) and item[k].strip() for k in names):
            errors.append(f"{label}第三方记录缺少平台、版本、指标、单位或报告出处")
            continue
        row = {k: item[k].strip() for k in names}
        value = item.get("value")
        if (type(value) not in (float, int) or (isinstance(value, float) and not math.isfinite(value))
                or (row["unit"] in ("%", "％", "百分比") and not 0 <= value <= 100)):
            errors.append(f"{label}第三方指标数值无效，百分比应在 0 到 100 之间")
            continue
        record[side] = row | {key: digest, "value": value}
    if not errors and any(record["before"][k] != record["after"][k] for k in fields):
        errors.append("两份第三方报告的平台、版本、指标或单位不一致，不可直接比较")
    if not errors:
        record["status"] = "RECORDED"
    return record


def report_root(root, *protected):
    root = ensure_local_path(root)
    for path in protected:
        if path is not None and (root == path or path in root.parents):
            raise ValueError("报告目录不能占用文稿、计划或输出文件路径")
    if root.exists() and not root.is_dir():
        raise ValueError("报告位置必须是目录")
    folder = root / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def checkpoint(folder, state, completed):
    """Atomically update recovery metadata in this run's fresh private folder."""
    keys = ("outputPath", "plannedOutputPath", "sourceSha256", "planSha256",
            "outputSha256", "preflightSha256", "existingCopy")
    progress = {k: state[k] for k in keys if k in state}
    progress.update(version=VERSION, workflowStatus="INCOMPLETE", lastCompleted=completed,
                    recovery="先核对预定输出路径。若已有副本，核对其完整性后只读补检，不重复应用编辑。")
    for name in ("beforeReport", "afterReport"):
        if name in state:
            progress[name] = {k: state[name][k] for k in
                              ("sourceSha256", "summaryPath", "htmlPath", "pdfPath")}
    pending = folder / ".progress.tmp"
    write_json(pending, progress)
    os.replace(pending, folder / "流程进度.json")


def check_files(report, *keys):
    for key in keys:
        if not report.get(key) or not Path(report[key]).is_file() or not Path(report[key]).stat().st_size:
            raise ValueError(f"缺少或空白的报告文件 {key} " + report.get("pdfError", ""))


def verified_report(path, folder, expected_sha, state, key):
    result = detect(path, folder)
    state[key] = {k: result[k] for k in (
        "htmlPath", "pdfPath", "summaryPath", "pdfError", "sourceSha256",
        "styleScore", "flaggedRatio", "totalChars", "fragmentCount", "coverage", "evidenceScope")}
    if result["sourceSha256"] != expected_sha or sha(path) != expected_sha:
        raise ValueError("检测时文稿发生变化，不能将报告用于本次复检")
    check_files(result, "htmlPath", "pdfPath", "summaryPath")
    if result["pdfError"]:
        raise ValueError(result["pdfError"])
    return result


def compare_documents(before, after, protect):
    if isinstance(before, Analysis) and isinstance(after, Analysis):
        metrics = tuple(analysis_metrics(a.chunks, a.scores) for a in (before, after))
        data = compare_snapshots(before.document, after.document, protect, metrics=metrics)
    else:
        data = compare_snapshots(read_snapshot(before), read_snapshot(after), protect)
    verdict, problems = verdict_of(data)
    return data | {"verdict": verdict, "problems": problems,
        "note": "本地提示分不是 AI 率；事实护栏不证明事实真伪，需作者通读并核实。"}


def finish_pair(before, after, folder, state, before_result, before_hash, after_hash, protect, external=None):
    state["stage"] = "改后检测及 HTML/PDF 报告"
    after_result = verified_report(after, folder / "改后报告", after_hash, state, "afterReport")
    checkpoint(folder, state, "AFTER_REPORT")
    state["stage"] = "前后对比"
    diff = compare_documents(before_result.analysis, after_result.analysis, protect)
    if any(diff["style"][side] != report["styleScore"]
           for side, report in (("before", before_result), ("after", after_result))):
        raise ValueError("报告与复检的计分不一致，请核对文稿版本和分析范围")
    diff["comparisonScope"] = comparison_scope(before_result, after_result)
    diff["external"] = external_record(external, before_hash, after_hash)
    state["externalStatus"] = diff["external"]["status"]
    old = before_result.analysis.document
    new = after_result.analysis.document
    json_path = folder / "前后对比.json"
    html_path = folder / "前后对比.html"
    write_json(json_path, diff)
    with html_path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(comparison_html(folder, before_result, after_result, diff, old.body, new.body,
                                all_before=old.paragraphs, all_after=new.paragraphs))
    state.update(comparisonHtml=str(html_path), comparisonJson=str(json_path),
                 verdict=diff["verdict"], problems=diff["problems"], comparisonScope=diff["comparisonScope"],
                 tableChangeCount=len(diff["tableChanges"]), semanticWarningCount=diff["semanticWarningCount"],
                 quantityAssociationWarningCount=len(diff["quantityAssociationWarnings"]),
                 stage="交付文件核对")
    for key in ("beforeReport", "afterReport"):
        check_files(state[key], "htmlPath", "pdfPath", "summaryPath")
    check_files(state, "comparisonJson", "comparisonHtml")
    if sha(before) != before_hash or sha(after) != after_hash:
        raise ValueError("文稿在前后对比期间发生变化，请重新检测")
    if state["externalStatus"] == "INCOMPLETE":
        state["stage"] = "第三方报告核对"
        raise ValueError("。".join(diff["external"]["issues"]))
    state.update(stage="全部报告与对比已生成", workflowStatus="COMPLETE")


def finalize(folder, state):
    path = folder / "流程结果.json"
    state["workflowPath"] = str(path)
    state["version"] = VERSION
    try:
        write_json(path, state)
        check_files(state, "workflowPath")
    except (OSError, ValueError) as exc:
        state.update(stage="流程结果写入", workflowStatus="INCOMPLETE", error=str(exc))
        return state
    (folder / "流程进度.json").unlink(missing_ok=True)
    return state


def run_confirmed(source, plan, output, *, confirmed, track_changes=False, protect=(),
                  source_hash=None, plan_hash=None, reports_dir=None, preflight=None, preflight_hash=None):
    from lcw_edit import prepare_edit, save_prepared
    source, plan, output = map(ensure_local_path, (source, plan, output))
    if not confirmed:
        raise ValueError("必须先确认具体修改计划")
    require_distinct_output(output, source, plan, fresh=True)
    if output.suffix.lower() != ".docx":
        raise ValueError("新副本必须为 DOCX")
    prepared = prepare_edit(source, plan, protect, track_changes=track_changes, for_save=True,
                            source_hash=source_hash, plan_hash=plan_hash, preflight=preflight,
                            preflight_hash=preflight_hash)
    pre = prepared.receipt
    if pre["applicable"] != pre["total"]:
        raise ValueError("修改预检未通过，未写出副本")
    all_protect = prepared.terms
    before_hash = pre["sourceSha256"]
    folder = report_root(reports_dir or output.parent / "report", source, plan, output)
    state = {"workflowStatus":"INCOMPLETE", "stage":"改前检测及 HTML/PDF 报告",
             "outputPath":None, "reportFolder":str(folder), "plannedOutputPath":str(output),
             "sourceSha256":before_hash, "planSha256":pre["planSha256"]}
    review = pre.get("chapterReview")
    if review is not None:
        state["chapterReview"] = review
    state["authorReviewStatus"] = "MATERIALS_PENDING" if review and review["questions"] else "AUTHOR_REVIEW_REQUIRED"
    try:
        a = verified_report(source, folder / "改前报告", before_hash, state, "beforeReport")
        checkpoint(folder, state, "BEFORE_REPORT")
        state["stage"] = "已确认的修改"
        applied = save_prepared(prepared, output, confirmed=confirmed)
        state.update(applied, preflightPinned=preflight_hash is not None)
        state["outputSha256"] = sha(output)
        checkpoint(folder, state, "COPY_WRITTEN")
        finish_pair(source, output, folder, state, a, before_hash, state["outputSha256"], all_protect)
    except Exception as exc:
        state["error"] = str(exc)
    return finalize(folder, state)


def report_pair(before, after, reports_dir=None, protect=(), *, external=None):
    """For an existing modified document; never reapply the edit or overwrite either input."""
    before, after = map(ensure_local_path, (before, after))
    if any(p.suffix.lower() != ".docx" or not p.is_file() for p in (before, after)):
        raise ValueError("请选择存在的本机 DOCX 原稿和修改稿")
    require_distinct_output(after, before)
    before_hash, after_hash = sha(before), sha(after)
    if external is not None:
        external = ensure_local_path(external)
    folder = report_root(reports_dir or after.parent / "report", before, after, external)
    state = {"workflowStatus":"INCOMPLETE", "stage":"改前检测及 HTML/PDF 报告",
             "outputPath":str(after), "reportFolder":str(folder), "existingCopy":True,
             "sourceSha256":before_hash, "outputSha256":after_hash,
             "authorReviewStatus":"AUTHOR_REVIEW_REQUIRED"}
    try:
        a = verified_report(before, folder / "改前报告", before_hash, state, "beforeReport")
        checkpoint(folder, state, "BEFORE_REPORT")
        finish_pair(before, after, folder, state, a, before_hash, after_hash, protect, external)
    except Exception as exc:
        state["error"] = str(exc)
    return finalize(folder, state)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="为已有修改稿补齐改前、改后 HTML/PDF 和可阅读前后对比，不修改文稿")
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--reports-dir", type=Path)
    p.add_argument("--external", type=Path, help="可选的第三方改前、改后报告人工转录 JSON，不自动送检")
    p.add_argument("--protect-terms", nargs="+", default=[])
    args = p.parse_args(argv)
    print(PRIVACY_NOTICE, file=sys.stderr)
    try:
        result = report_pair(args.before, args.after, args.reports_dir, args.protect_terms, external=args.external)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["workflowStatus"] == "COMPLETE" else 1
    except Exception as exc:
        print(f"流程未完成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
