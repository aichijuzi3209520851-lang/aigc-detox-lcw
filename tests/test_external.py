"""Synthetic values exercise transcription only. No third-party service is contacted."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import lcw_edit as edit
import lcw_workflow as flow


@pytest.fixture
def pair(tmp_path):
    before, after = tmp_path / "原稿.docx", tmp_path / "新稿.docx"
    for path, kind in ((before, "原始"), (after, "修订")):
        doc = Document()
        doc.add_paragraph(f"这是虚构的{kind}记录，用于检查第三方数据的记录方式，不是实际检测结果。")
        doc.save(path)
    fields = dict(platform="合成平台", version="测试版", metric="合成指标", unit="%")
    data = {"before": dict(fields, sourceSha256=flow.sha(before), value=0, reportRef="甲 <script>"),
            "after": dict(fields, outputSha256=flow.sha(after), value=12.5, reportRef="乙 第1页")}
    return before, after, data


def test_external_cli_keeps_local_metrics_and_escapes_report_refs(pair, tmp_path):
    before, after, data = pair
    local = flow.report_pair(before, after)
    assert local["externalStatus"] == "NOT_PROVIDED"
    path = tmp_path / "外部.json"
    path.write_text(json.dumps(data), encoding="utf-8-sig")
    proc = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/lcw_workflow.py"),
                           str(before), str(after), "--external", str(path)],
                          capture_output=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["workflowStatus"] == "COMPLETE" and result["externalStatus"] == "RECORDED"
    assert result["authorReviewStatus"] == "AUTHOR_REVIEW_REQUIRED"
    diff = json.loads(Path(result["comparisonJson"]).read_text("utf-8"))
    record = diff.pop("external")
    baseline = json.loads(Path(local["comparisonJson"]).read_text("utf-8"))
    baseline.pop("external")
    assert baseline == diff
    assert not record["verified"] and record["transcriptionSha256"] == flow.sha(path)
    for side in data:
        assert record[side] == data[side]
    html = Path(result["comparisonHtml"]).read_text("utf-8")
    assert "第三方检测记录" in html and "&lt;script&gt;" in html and "<script>" not in html
    assert "0 %" in html and "12.5 %" in html
    assert flow.sha(before) == data["before"]["sourceSha256"]
    assert flow.sha(after) == data["after"]["outputSha256"]


@pytest.mark.parametrize("field,value", [
    ("platform", "另一平台"), ("version", "另一版"), ("metric", "另一指标"), ("unit", "分"),
    ("reportRef", "  "), ("outputSha256", "0" * 64), ("value", True), ("value", float("nan")),
    ("value", -0.1), ("value", 101), ("value", "12.5%"),
])
def test_invalid_or_different_measures_never_comparable(pair, tmp_path, field, value):
    before, after, data = pair
    data["after"][field] = value
    path = tmp_path / "转录.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    record = flow.external_record(path, flow.sha(before), flow.sha(after))
    assert record["status"] == "INCOMPLETE" and record["issues"]
    assert record["before"] == data["before"]
    json.dumps(record, allow_nan=False)


@pytest.mark.parametrize("side", ["before", "after"])
def test_missing_side_preserves_valid_side_without_claiming_completion(pair, tmp_path, capsys, side):
    before, after, data = pair
    data.pop(side)
    path = tmp_path / "转录.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert flow.main([str(before), str(after), "--external", str(path)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["workflowStatus"] == result["externalStatus"] == "INCOMPLETE"
    record = json.loads(Path(result["comparisonJson"]).read_text("utf-8"))["external"]
    assert side not in record and record[next(iter(data))] == next(iter(data.values()))
    assert "记录不完整" in Path(result["comparisonHtml"]).read_text("utf-8")
    assert Path(result["afterReport"]["pdfPath"]).stat().st_size > 0


@pytest.mark.parametrize("missing", ["改前", "对比", "结果"])
def test_late_empty_artifacts_fail_closed(pair, monkeypatch, missing):
    before, after, _ = pair
    render, write = flow.comparison_html, flow.write_json

    def interrupted_render(folder, report, *args, **kwargs):
        if missing == "改前":
            Path(report["pdfPath"]).write_bytes(b"")
        return "" if missing == "对比" else render(folder, report, *args, **kwargs)

    def interrupted_write(path, obj):
        if missing == "结果" and path.name == "流程结果.json":
            path.write_bytes(b"")
        else:
            write(path, obj)

    monkeypatch.setattr(flow, "comparison_html", interrupted_render)
    monkeypatch.setattr(flow, "write_json", interrupted_write)
    result = flow.report_pair(before, after)
    assert result["workflowStatus"] == "INCOMPLETE" and result["error"]


@pytest.fixture
def chapter(tmp_path):
    before = tmp_path / "原稿.docx"
    text = "这是一份虚构的原始记录，多处完全相同，用于核对选择的段号。"
    doc = Document()
    doc.add_paragraph(text)
    doc.add_paragraph("")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = text
    doc.add_paragraph(text)
    doc.add_paragraph("这条记录缺少材料，暂时不改。")
    doc.save(before)
    plan = tmp_path / "计划.json"
    review = dict(reviewSha256="a" * 64, accepted=[2], rejected=[1], questions=[])
    payload = dict(sourceSha256=flow.sha(before), chapterReview=review,
                   replacements=[dict(paragraphId=2, sourceText=text, occurrence=3,
                                      replacementText=text.replace("原始记录", "修订记录"))])
    return before, plan, payload


@pytest.mark.parametrize("questions", [[], [3]])
def test_chapter_plan_source_binding_and_materials_status(chapter, tmp_path, questions):
    before, plan, payload = chapter
    review = payload["chapterReview"]
    review["questions"] = questions
    plan.write_text(json.dumps(payload), encoding="utf-8")
    pre = edit.dry_run(before, plan)
    assert pre["chapterReview"] == review
    receipt = tmp_path / "预检.json"
    edit.write_json(receipt, pre)
    out = tmp_path / "副本.docx"
    with pytest.raises(ValueError, match="expected-preflight-sha256"):
        flow.run_confirmed(before, plan, out, confirmed=True, preflight=receipt)
    assert not out.exists()
    result = flow.run_confirmed(before, plan, out, confirmed=True,
                                preflight=receipt, preflight_hash=pre["preflightSha256"])
    assert result["workflowStatus"] == "COMPLETE" and result["chapterReview"] == review
    assert result["authorReviewStatus"] == ("MATERIALS_PENDING" if questions else "AUTHOR_REVIEW_REQUIRED")
    copied = Document(out)
    assert "原始记录" in copied.paragraphs[0].text and "原始记录" in copied.tables[0].cell(0, 0).text
    assert "修订记录" in copied.paragraphs[2].text
    doc = Document(before)
    doc.add_paragraph("原文仍能匹配，但这已经是另一版本。")
    doc.save(before)
    with pytest.raises(ValueError, match="sourceSha256"):
        edit.dry_run(before, plan)


@pytest.mark.parametrize("occurrence", [1, 2])
def test_wrong_occurrence_cannot_target_rejected_paragraph_or_table(chapter, occurrence):
    before, plan, payload = chapter
    payload["replacements"][0]["occurrence"] = occurrence
    plan.write_text(json.dumps(payload), encoding="utf-8")
    pre = edit.dry_run(before, plan)
    assert pre["applicable"] == 0 and pre["items"][0]["issues"] == ["chapter_paragraph_mismatch"]


@pytest.mark.parametrize("change", [{"accepted": [3]}, {"rejected": [2]}, {"questions": [1]}])
def test_contradictory_decisions_are_blocked(chapter, change):
    before, plan, payload = chapter
    payload["chapterReview"].update(change)
    plan.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="章节决定"):
        edit.dry_run(before, plan)


def test_duplicate_json_fields_are_not_silently_overwritten(chapter):
    before, plan, payload = chapter
    plan.write_text('{"sourceSha256": "wrong",' + json.dumps(payload)[1:], encoding="utf-8")
    with pytest.raises(ValueError, match="重复字段"):
        edit.dry_run(before, plan)
