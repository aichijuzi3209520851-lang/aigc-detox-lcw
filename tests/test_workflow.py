"""End-to-end report workflow, including hard failure and read-only recovery."""
import json
import hashlib
import sys
import subprocess
from pathlib import Path

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from lcw_edit import dry_run, main as edit_main
import lcw_workflow as flow


def files(tmp):
    before, plan, after = tmp / "原稿.docx", tmp / "计划.json", tmp / "修订.docx"
    text = "这是一份虚构的记录说明。纸片的质量为 18 mg [1]，实验结果需要复核。"
    replacement = "这是一份虚构记录。纸片质量为 18 mg [1]，实验结果需要复核。"
    doc = Document()
    doc.add_paragraph(text)
    doc.add_paragraph("该段仅用于验证本地报告。所有数字均为合成示例。")
    doc.save(before)
    plan.write_text(json.dumps([{"sourceText":text, "replacementText":replacement}], ensure_ascii=False), encoding="utf-8")
    return before, plan, after


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_complete(result, before, after):
    assert result["workflowStatus"] == "COMPLETE"
    assert Path(result["workflowPath"]).is_file()
    for key, doc in (("beforeReport", before), ("afterReport", after)):
        part = result[key]
        assert part["sourceSha256"] == digest(doc)
        assert part["fragmentCount"] > 0
        assert not part["pdfError"]
        assert "橘子中文写作自检" in Path(part["htmlPath"]).read_text("utf-8")
        assert Path(part["pdfPath"]).read_bytes().startswith(b"%PDF")
        summary = json.loads(Path(part["summaryPath"]).read_text("utf-8"))
        assert len(summary["segments"]) == part["fragmentCount"]
        assert summary["evidenceScope"] == part["evidenceScope"]
        assert part["evidenceScope"]["authorshipInference"] is False
    page = Path(result["comparisonHtml"]).read_text("utf-8")
    assert "改前报告/" in page and "改后报告/" in page
    assert "本地风格提示分" in page
    diff = json.loads(Path(result["comparisonJson"]).read_text("utf-8"))
    assert diff["verdict"] == result["verdict"]
    assert diff["comparisonScope"] == result["comparisonScope"]
    assert not diff["comparisonScope"]["authorshipInference"]
    assert "对比范围有限" in page


@pytest.mark.parametrize("track", [False, True])
def test_real_cli_produces_complete_deliverables(tmp_path, track):
    before, plan, after = files(tmp_path)
    inputs = digest(before), digest(plan)
    pre = dry_run(before, plan)
    args = [sys.executable, "-B", str(ROOT/"scripts"/"lcw_edit.py"), "apply", str(before),
            str(plan), "--out", str(after), "--confirmed", "--reports-dir", str(tmp_path/"reports"),
            "--expected-source-sha256", pre["sourceSha256"], "--expected-plan-sha256", pre["planSha256"]]
    if track:
        args.append("--track-changes")
    run = subprocess.run(args, capture_output=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    check_complete(result, before, after)
    assert result["verdict"] == "REVIEW"
    assert (digest(before), digest(plan)) == inputs


@pytest.mark.parametrize("reason", ["unconfirmed", "stale_hash", "output_conflict"])
def test_preconditions_stop_before_reports_or_edits(tmp_path, reason):
    before, plan, after = files(tmp_path)
    root = tmp_path/"reports"
    kwargs = {"confirmed":True,"reports_dir":root}
    if reason == "unconfirmed":
        kwargs["confirmed"] = False
    elif reason == "stale_hash":
        kwargs["source_hash"] = "0"*64
    else:
        kwargs["reports_dir"] = after
    with pytest.raises(ValueError):
        flow.run_confirmed(before, plan, after, **kwargs)
    assert not root.exists() and not after.exists()


def test_before_pdf_failure_blocks_copy(tmp_path, monkeypatch):
    before, plan, after = files(tmp_path)
    real = flow.detect
    def fail_pdf(path, folder):
        result = real(path, folder)
        result.update(pdfPath="", pdfError="synthetic PDF failure")
        return result
    monkeypatch.setattr(flow, "detect", fail_pdf)
    result = flow.run_confirmed(before, plan, after, confirmed=True)
    assert result["workflowStatus"] == "INCOMPLETE"
    assert result["stage"].startswith("改前") and not after.exists()
    assert "PDF" in result["error"]


def test_after_failure_is_nonzero_and_recoverable_without_reedit(tmp_path, monkeypatch, capsys):
    before, plan, after = files(tmp_path)
    real = flow.detect
    def fail_pdf(path, folder):
        result = real(path, folder)
        if Path(path) == after:
            result.update(pdfPath="", pdfError="synthetic PDF failure")
        return result
    monkeypatch.setattr(flow, "detect", fail_pdf)
    pre = dry_run(before, plan)
    code = edit_main(["apply", str(before), str(plan), "--out", str(after), "--confirmed",
                      "--expected-source-sha256", pre["sourceSha256"],
                      "--expected-plan-sha256", pre["planSha256"]])
    result = json.loads(capsys.readouterr().out)
    assert code != 0 and after.is_file()
    assert result["workflowStatus"] == "INCOMPLETE" and result["stage"].startswith("改后")
    assert not result.get("comparisonHtml")
    old, new = digest(before), digest(after)
    monkeypatch.setattr(flow, "detect", real)
    result = flow.report_pair(before, after)
    check_complete(result, before, after)
    assert (digest(before), digest(after)) == (old, new)


def test_existing_copy_fact_warning_and_no_overwrite(tmp_path):
    before, plan, after = files(tmp_path)
    doc = Document()
    doc.add_paragraph("这是一份虚构的记录说明。纸片的质量为 18 g [1]，实验结果需要复核。")
    doc.save(after)
    old, new = digest(before), digest(after)
    result = flow.report_pair(before, after)
    check_complete(result, before, after)
    assert result["verdict"] == "FACT_CHANGE"
    page = Path(result["comparisonHtml"]).read_text("utf-8")
    assert "改后缺少" in page and "18mg" in page
    assert (digest(before), digest(after)) == (old, new)
    with pytest.raises(ValueError):
        flow.report_pair(before, before)


def test_comparison_failure_cannot_be_called_complete(tmp_path, monkeypatch):
    before, plan, after = files(tmp_path)
    def fail(*args):
        raise ValueError("synthetic comparison failure")
    monkeypatch.setattr(flow, "compare_documents", fail)
    result = flow.run_confirmed(before, plan, after, confirmed=True)
    assert result["workflowStatus"] == "INCOMPLETE"
    assert result["stage"] == "前后对比"
    assert Path(result["afterReport"]["htmlPath"]).is_file()
    assert not result.get("comparisonHtml")
