"""Snapshot regression tests using only synthetic Word documents."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

import docx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import aigc_detox_lcw_scan as scanner
import lcw_review as review
import lcw_workflow as workflow


BODY = "台架记录由观察员整理，文中的内容均为复核软件而设计，不代表实际设备的性能。"


def sample(path, cell="", suffix=""):
    d = docx.Document()
    d.add_paragraph("综上所述，众所周知，显而易见，\n值得注意的是，这一结果具有重要意义。")
    d.add_paragraph("")
    t = d.add_table(rows=2, cols=3)
    t.cell(1, 0).merge(t.cell(1, 1))
    t.cell(1, 2).text = cell
    d.add_paragraph(BODY + suffix + "。")
    d.save(path)
    return path


def test_same_view_for_manual_break_and_two_real_paragraphs(tmp_path):
    src = sample(tmp_path / "input.docx", "样本表格", "甲")
    a, all_lines = review.snapshot(src)
    assert len(a) == 2 and "\n" not in a[0] and "， 值得" in a[0]
    assert len(all_lines) == 3
    scan = scanner.scan_docx(src)
    assert [row["paragraphId"] for row in scan["chunks"]] == [1, 2]
    assert review.analyze(a)["style"] == 0.356065
    assert scan["coverage"]["excludedTableChars"] == 4


def test_backslash_n_is_literal(tmp_path):
    src = sample(tmp_path / "input.docx", suffix=r"保留\n文本")
    assert r"保留\n文本" in review.snapshot(src)[0][-1]


def test_pair_analyzes_each_source_once(tmp_path):
    src = sample(tmp_path / "source.docx", suffix="甲")
    dst = sample(tmp_path / "copy.docx", suffix="乙")
    with patch.object(docx, "Document", wraps=docx.Document) as parse, \
         patch.object(scanner, "build_chunks", wraps=scanner.build_chunks) as split, \
         patch.object(review, "analyze", side_effect=AssertionError("duplicate scoring")):
        result = workflow.report_pair(src, dst)
    assert result["workflowStatus"] == "COMPLETE"
    assert parse.call_count == split.call_count == 2
    diff = json.loads(Path(result["comparisonJson"]).read_text("utf8"))
    for key in ("before", "after"):
        assert diff["style"][key] == result[key+"Report"]["styleScore"]
    assert len(diff["alignment"]) == 2
    assert all(row["before"] is not None for row in diff["alignment"])
    assert result["tableChangeCount"] == 0


@pytest.mark.parametrize("old,new", [
    ("接收模块未通过<script>测试", "接收模块通过<script>测试"),
    ("接收模块未通过<script>测试", ""),
    ("", "接收模块未通过<script>测试"),
])
def test_cell_changes_are_visible_without_scoring_table(tmp_path, old, new):
    src = sample(tmp_path/"source.docx", old)
    dst = sample(tmp_path/"copy.docx", new)
    result = workflow.report_pair(src, dst)
    assert result["workflowStatus"] == "COMPLETE"
    assert result["verdict"] == "CHECK"
    assert result["tableChangeCount"] == result["semanticWarningCount"] == 1
    assert result["beforeReport"]["totalChars"] == result["afterReport"]["totalChars"]
    detail = Path(result["comparisonJson"]).read_text("utf8")
    assert "接收模块" not in detail
    rows = json.loads(detail)["tableChanges"]
    assert len(rows) == 1 and len(rows[0]["semanticWarnings"]) == 1
    assert [rows[0][k] for k in ("table", "row", "column", "paragraph")] == [1, 2, 3, 1]
    html = Path(result["comparisonHtml"]).read_text("utf8")
    assert "表 1 · 第 2 行第 3 列" in html and "实际表格修改（1 组）" in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "否定" in html
    direct = workflow.compare_documents(src, dst, ())
    assert direct["tableChanges"] == rows
    before, a = review.snapshot(src)
    after, b = review.snapshot(dst)
    assert review.verdict_of(review.compare(before, after, all_before=a, all_after=b))[0] == "CHECK"


@pytest.mark.parametrize("stop", ["BEFORE_REPORT", "COPY_WRITTEN", "AFTER_REPORT", None])
def test_interrupted_progress_is_private_and_resumable(tmp_path, monkeypatch, stop):
    import lcw_edit

    src = sample(tmp_path/"source.docx", "表格里的私有材料")
    dst = tmp_path/"copy.docx"
    plan = tmp_path/"plan.json"
    plan.write_text(json.dumps([{"sourceText": "观察员", "replacementText": "值班员"}]),
                    encoding="utf8")
    root = tmp_path/"report"
    pre = lcw_edit.dry_run(src, plan)
    original = workflow.checkpoint

    def interrupt(folder, state, completed):
        original(folder, state, completed)
        if completed == stop:
            raise KeyboardInterrupt

    monkeypatch.setattr(workflow, "checkpoint", interrupt)

    def execute():
        return workflow.run_confirmed(src, plan, dst, confirmed=True, reports_dir=root,
                                      source_hash=pre["sourceSha256"], plan_hash=pre["planSha256"])

    if not stop:
        result = execute()
        assert result["workflowStatus"] == "COMPLETE"
        assert len([p for p in root.rglob("*") if p.is_file()]) == 9
        assert not list(root.rglob("流程进度.json"))
        return
    with pytest.raises(KeyboardInterrupt):
        execute()
    path, = root.rglob("流程进度.json")
    text = path.read_text("utf8")
    assert not any(word in text for word in ("观察员", "值班员", "私有材料", "台架记录"))
    state = json.loads(text)
    assert state["lastCompleted"] == stop and state["workflowStatus"] == "INCOMPLETE"
    assert state["plannedOutputPath"] == str(dst)
    assert ("afterReport" in state) == (stop == "AFTER_REPORT")
    if stop == "BEFORE_REPORT":
        assert state["outputPath"] is None and not dst.exists()
    else:
        assert state["outputPath"] == str(dst) and state["outputSha256"] == workflow.sha(dst)
        monkeypatch.setattr(workflow, "checkpoint", original)
        resumed = workflow.report_pair(src, dst)
        assert resumed["workflowStatus"] == "COMPLETE"
        assert workflow.sha(dst) == state["outputSha256"]
