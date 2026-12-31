"""Synthetic fact-association regression tests; no real documents or detector data."""
import hashlib
import json
import sys
from pathlib import Path

import pytest
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lcw_facts import facts, quantity_association_warnings
from lcw_review import compare, verdict_of
from lcw_edit import dry_run
from lcw_workflow import report_pair


@pytest.mark.parametrize("label", ["图7 所示", "表 7 所列", "图7所载", "表7所给出"])
def test_figure_particle_is_not_school_counter(label):
    assert facts(label)["quantities"] == {}
    assert facts(label)["numbers"] == {"7": 1}
    assert facts(label + "的7所示范学校和七所中学")["quantities"] == {"7所": 1, "七所": 1}
    assert facts("学校数量为7 所。")["quantities"] == {"7所": 1}

A = "模块甲的启动延时为 20 ms，模块乙的启动延时为 80 ms。"
B = "模块甲的启动延时为 80 ms，模块乙的启动延时为 20 ms。"

@pytest.mark.parametrize("old,new,count", [
    (A,B,2),
    (A,"模块乙的启动延时为80 ms；模块甲的启动延时为20 ms。",0),
    (A,"模块甲的启动延时为20 ms，模块乙的启动延时为80 ms。记录需人工核对。",0),
    (A,"模块甲的启动延时为 21 ms，模块乙的启动延时为 80 ms。",0),
    ("甲的读数为 -1.5 mV；乙的读数为 2.5 mV。","甲的读数为 2.5 mV；乙的读数为 -1.5 mV。",2),
    ("甲的计时为 1,200 ms，乙的计时为 100 ms。","甲的计时为 100 ms，乙的计时为 1,200 ms。",2),
    ("甲的读数为 1 mg，乙的读数为 2 mg，丙的读数为 3 mg。","甲的读数为 2 mg，乙的读数为 3 mg，丙的读数为 1 mg。",3),
    ("该项的读数为 20 ms，该项的读数为 80 ms。","该项的读数为 80 ms，该项的读数为 20 ms。",0),
    ("甲的读数为 20 ms [1]，乙的读数为 80 ms [2]。","甲的读数为 80 ms [1]，乙的读数为 20 ms [2]。",2),
    ("The first interval was 20 ms; the second interval was 80 ms.","The first interval was 80 ms; the second interval was 20 ms.",2),
    ("甲的读数为 20 ms，乙的读数为 80 ms。","甲的读数为 20 ms，乙的读数为 80 ms。",0),
])
def test_stable_contexts(old,new,count):
    assert len(quantity_association_warnings(old,new)) == count

def test_rc5_blind_spot():
    report=compare([A],[B])
    assert not any(v for v in report["facts"].values())
    assert len(report["quantityAssociationWarnings"])==2
    assert verdict_of(report)[0]=="CHECK"
    assert report["style"]["before"] == report["style"]["after"]

def test_lost_value_not_downgraded():
    report=compare([A],[B.replace("20 ms", "30 ms")])
    assert verdict_of(report)[0]=="FACT_CHANGE"

@pytest.mark.parametrize("table",[False,True])
def test_docx_preview_and_reports(tmp_path,table):
    old, new, plan = (tmp_path/n for n in ("原稿.docx","修订.docx","计划.json"))
    for path,text in [(old,A),(new,B)]:
        d=Document()
        if table:
            d.add_paragraph("本合成记录用于验证文稿前后事实关系。记录来自模拟测试，并非真实测量结果。")
            d.add_table(rows=1,cols=1).cell(0,0).text=text
        else:
            d.add_paragraph(text)
        d.save(path)
    hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in (old,new)]
    plan.write_text(json.dumps([{"sourceText":A,"replacementText":B}],ensure_ascii=False),encoding="utf8")
    pre=dry_run(old,plan)
    assert pre["applicable"]==1
    assert len(pre["items"][0]["quantityAssociationWarnings"])==2
    result=report_pair(old,new)
    assert result["workflowStatus"]=="COMPLETE" and result["verdict"]=="CHECK"
    assert result["quantityAssociationWarningCount"]==2
    diff=json.loads(Path(result["comparisonJson"]).read_text("utf8"))
    assert len(diff["quantityAssociationWarnings"])==2
    assert diff["quantityAssociationWarnings"][0]["beforeParagraph"] == (2 if table else 1)
    page=Path(result["comparisonHtml"]).read_text("utf8")
    assert "对象与数值的对应关系复核" in page and "20ms" in page and "80ms" in page
    for key in ("beforeReport","afterReport"):
        assert Path(result[key]["pdfPath"]).read_bytes().startswith(b"%PDF")
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in (old,new)]==hashes
