"""Predefined synthetic editorial scenarios; no external detector or generated replacement."""
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

import pytest
import pymupdf
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from aigc_detox_lcw_scan import scan_trace_features, detect, scan_docx
from lcw_scoring import score_chunks
from lcw_strategy import recommend, semantic_warnings
from lcw_edit import dry_run, apply_replacements
from lcw_review import compare, verdict_of


# Cases are fictitious and deliberately varied; this is not a representative corpus.
ROUTES = [
    ("wording", "值得注意的是，第三次记录使用手动计时器，工作人员先检查插头，再登记电源状态。读数写在当天的纸质记录上，并由另一名工作人员核对。"),
    ("structure", "首先，测试者将纸片放入盒中。其次，记录纸片的颜色和重量。最后，检查每份记录是否完整。所有样本均由同一人编号。"),
    ("clarity", "测试完成后，管理员将记录移交给复核人员。测试完成后，管理员将记录移交给复核人员。纸质档案按照日期存放，电子文件由管理员保存。"),
    ("argument", "本研究旨在构建智能化系统，具有重要理论价值和现实意义。该系统为后续研究奠定坚实基础，并具有广阔的应用前景。"),
    ("retain", "在室温为 23 ℃ 的房间中，研究人员将 18 mg 的纸片放在托盘上，记录编号与质量。实验结束后，将称量记录交给第二位记录员复核。"),
    ("review", "综上所述，实验结果仍需核实。"),
    ("clarity", "该流程能够为档案管理提供有力支撑。工作人员在 20 ms 内完成回读，实验结果显示该值满足既定条件；其他场景尚未测试。"),
    ("structure", "在一个由多个不同岗位共同参与的虚构实验中，测试人员先按照记录表逐项检查每个样本的准备状态及保存方法，在确认所有输入数据已经由另外一名负责核对的工作人员完成独立复核以后，才开始按照已有记录所明确规定的顺序操作设备并逐项保存结果。"),
    ("wording", "It is worth noting that the records were kept in a paper notebook and checked against the original log before the supervisor signed them."),
    ("retain", "The technician weighed the sample at 18 mg, wrote the value in the notebook, and asked the second operator to check the measurement [1]."),
]


@pytest.mark.parametrize("expected,text", ROUTES)
def test_predefined_route(expected,text):
    chunk={"text":text,"traceFeatures":dataclasses.asdict(scan_trace_features(text)),"sectionType":"body"}
    plan=recommend(chunk)
    assert plan["primary"]["id"]==expected
    assert plan["primary"]["action"] and plan["primary"]["verify"]
    assert plan==recommend(chunk)
    assert plan["guard"] and "作者" in plan["guard"]
    assert plan["secondary"] is None or plan["secondary"]["id"] != expected
    assert "text" not in plan


def test_protection_counts_and_fragment_context():
    text="值得注意的是，STM32 模块在 18 mg 的合成测试记录 [1] 中只作为标识，工作人员随后核对纸质记录中的数据。"
    c={"text":text,"traceFeatures":dataclasses.asdict(scan_trace_features(text)),"sectionType":"body"}
    r=recommend(c,context_limited=True)
    assert r["contextLimited"] and "完整段落" in r["guard"]
    assert r["protectedCounts"]["citations"]==1 and r["protectedCounts"]["quantities"]==1
    assert r["protectedCounts"]["models"]>=1
    assert "STM32" not in json.dumps(r,ensure_ascii=False)
    assert recommend(dict(c,sectionType="chapter_title"))["primary"]["id"]=="review"


@pytest.mark.parametrize("before,after,expected", [
    ("本试验尚未验证是否支持远程控制。","本试验已经证实支持远程控制。","确定性及强结论"),
    ("数据下降，但原因尚待核实。","数据提高，但原因尚待核实。","上行及增加"),
    ("仅在试验条件下，设备可连续工作。","设备可连续工作。","适用条件及范围"),
    ("该参数无法稳定读取。","该参数稳定读取。","否定及不可用"),
    ("The result may indicate a connection.","The result proves a connection.","不确定及待核实"),
    ("测试结果与温度相关。","温度导致测试结果变化。","因果关系"),
])
def test_meaning_change_prompt(before,after,expected):
    result=semantic_warnings(before,after)
    assert expected in {w["category"] for w in result}
    assert all(w["before"]!=w["after"] for w in result)


def test_equivalent_expression_does_not_trigger_direction_change():
    assert not semantic_warnings("测得效率提高 2%，仍需进一步核实。","测得效率提升 2%，仍需进一步核实。")


def test_semantic_review_not_a_hard_rejection(tmp_path):
    before,plan,after=(tmp_path/x for x in ("原稿.docx","计划.json","修订.docx"))
    old="该虚构记录中，仪器尚未验证能否持续读取数据。实际结果仍待作者核查。"
    new="该虚构记录中，仪器已经证实能够持续读取数据。实际结果仍待作者核查。"
    document=Document();document.add_paragraph(old);document.save(before)
    plan.write_text(json.dumps([{"sourceText":old,"replacementText":new}],ensure_ascii=False),encoding="utf8")
    pre=dry_run(before,plan)
    assert pre["applicable"]==1 and pre["items"][0]["semanticWarnings"]
    assert not after.exists()
    report=compare([old],[new])
    assert verdict_of(report)[0]=="CHECK"
    assert report["alignment"][0]["semanticWarnings"]


def test_html_pdf_and_json_share_routing_without_changing_score(tmp_path):
    d=tmp_path/"fixture.docx"
    doc=Document()
    for _,text in ROUTES:
        doc.add_paragraph(text)
    doc.save(d)
    old=hashlib.sha256(d.read_bytes()).hexdigest()
    scan=scan_docx(d)
    expected=score_chunks(scan["chunks"])
    result=detect(d,tmp_path/"report")
    assert len(result["segments"])==len(expected)
    for r,e in zip(result["segments"],expected):
        assert (r["chunkId"],r["styleScore"],r["risk"])==(e["chunkId"],e["styleScore"],e["risk"])
        assert "strategy" in r and "text" not in r
    assert sum(result["strategyCounts"].values())==result["fragmentCount"]
    page=Path(result["htmlPath"]).read_text("utf8")
    assert "润色建议" in page and "修改后核查" in page and "保护项" in page
    assert "connect-src 'none'" in page
    with pymupdf.open(result["pdfPath"]) as pdf:
        all_text="".join(pg.get_text() for pg in pdf)
        assert "润色建议" in all_text and "措辞精炼" in all_text
    assert hashlib.sha256(d.read_bytes()).hexdigest()==old


EDIT_EXAMPLES = [
    (ROUTES[0][1], "第三次记录使用手动计时器，工作人员先检查插头，再登记电源状态。读数写在当天的纸质记录上，并由另一名工作人员核对。"),
    (ROUTES[1][1], "测试者将纸片放入盒中，记录其颜色和重量，再检查每份记录是否完整。所有样本均由同一人编号。"),
    (ROUTES[2][1], "测试完成后，管理员将记录移交给复核人员。纸质档案按照日期存放，电子文件由管理员保存。"),
    ("本研究旨在构建智能化系统，具有重要理论价值和现实意义。固定样本中，设备完成温度读取，记录员将数据保存在本地。本次实验仅在室内完成。",
     "本研究的目标是构建智能化系统。固定样本中，设备完成温度读取，记录员将数据保存在本地。本次实验仅在室内完成。"),
]


@pytest.mark.parametrize("before_text,after_text", EDIT_EXAMPLES)
def test_manual_synthetic_edit_examples(tmp_path,before_text,after_text):
    before,plan,after=(tmp_path/x for x in ("原稿.docx","计划.json","修订.docx"))
    doc=Document();doc.add_paragraph(before_text);doc.save(before)
    plan.write_text(json.dumps([{"sourceText":before_text,"replacementText":after_text}],ensure_ascii=False),encoding="utf8")
    old=hashlib.sha256(before.read_bytes()).hexdigest()
    pre=dry_run(before,plan)
    assert pre["applicable"]==1 and not pre["items"][0]["semanticWarnings"]
    apply_replacements(before,plan,after,confirmed=True,source_hash=pre["sourceSha256"],plan_hash=pre["planSha256"])
    assert Document(after).paragraphs[0].text==after_text
    assert verdict_of(compare([before_text],[after_text]))[0]=="REVIEW"
    assert hashlib.sha256(before.read_bytes()).hexdigest()==old
