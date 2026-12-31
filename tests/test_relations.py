"""RC10 development regressions: invented text, not holdout papers."""
import sys
from pathlib import Path

import pytest
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lcw_chapters import make_rows
from lcw_relations import clarify_relations
from lcw_proposals import propose
from lcw_sheet import review_html


def change(source, prior=""):
    return clarify_relations(source, prior, [])


@pytest.mark.parametrize("s", [
    "如果甲指标以5%的显著水平通过检验，乙指标以1%的显著水平通过检验。",
    "尽管甲指标以5%的显著水平通过检验，乙指标以1%的显著水平通过检验。",
    "并非对调度成本关注不够，对维护成本关注不够。",
    "如果对调度成本关注不够，对维护成本关注不够。",
    "他指出：对调度成本关注不够，对维护成本关注不够。",
    "老师建议对调度成本关注不够，对维护成本关注不够。",
    "实验的风险提示为“判断因素包括昼夜温差、地表积水等因素”。",
    "需重点关注制动模块，可能会导致的停机风险。",
    "部分意见认为因素包括昼夜温差、地表积水等因素。",
    "若甲先达标，因素包括昼夜温差、地表积水等因素。",
    "甲以5%的显著水平通过检验，甲以1%的显著水平通过检验。",
])
def test_abstain(s):
    assert change(s) == s


@pytest.mark.parametrize("label", ["图10", "图1-2", "图1.2", "图1a", "表1", "图1(a)"])
def test_no_label_prefix_match(label):
    s = "如图1所示，从空间分布来看，空间分布的误差仍大于时间分布的误差，各对象均按原有采样条件分别记录。"
    assert change(s, label + "展示空间分布特征。") == s


@pytest.mark.parametrize("a,b", [
    ("现有研究对调度成本关注不够，对维护成本关注不够。", "现有研究对调度成本和维护成本的关注不够。"),
    ("判断因素主要包括昼夜温差、地表积水等因素。", "判断因素主要包括昼夜温差、地表积水等。"),
    ("甲指标以5%的显著水平通过检验，乙指标以1%的显著水平通过检验。",
     "甲指标和乙指标分别在5%和1%的显著性水平上通过检验。"),
    ("由表2可以看出，甲组和乙组分别为20%和22%，两组第二次记录的相应读数为24%和26%。",
     "表2显示，甲组和乙组分别为20%和22%，两组第二次记录的相应读数为24%和26%。"),
])
def test_unchanged_relationships(a, b):
    assert change(a) == b
    assert propose([a], {1:"A"})[1]["replacementText"] == b


@pytest.mark.parametrize("a,b", [
    ("连续观察表明，训练频率与测试成绩相关。", "连续观察表明，提高训练频率导致测试成绩提高。"),
    ("研究期间，载荷与输出相关。", "研究期间，载荷是输出变化的直接原因。"),
    ("温度导致形变。", "形变导致温度。"),
    ("测站甲记录温度[1]，测站乙记录风速[2]。", "测站甲记录温度[2]，测站乙记录风速[1]。"),
    ("甲组满足阈值，乙组未满足阈值。", "甲组未满足阈值，乙组满足阈值。"),
])
def test_host_relation_warning_blocks_batch(a,b):
    doc = Document()
    doc.add_paragraph(a)
    items, _ = make_rows(doc, [a], {1:"A"}, [], {1:{"replacementText": b}}, [], {}, notes_only=True)
    assert items[0]["action"] == "ask" and not items[0]["replacementText"]


@pytest.mark.parametrize("notes_only", [True,False])
def test_pending_never_selectable(notes_only):
    s = "已有研究表明，现行处理更优。现有研究对调度成本关注不够，对维护成本关注不够。"
    doc = Document()
    doc.add_paragraph(s)
    rows, _ = make_rows(doc,[s],{1:"A"}, [],{}, [],{}, notes_only=notes_only)
    row = rows[0]
    assert row["action"] == "ask" and not row["replacementText"]
    page = review_html(rows,"synthetic",{"notesOnly":notes_only})
    assert ('data-id="1"' not in page) and ("局部预览，不可接受" in page) == (not notes_only)
    if notes_only:
        assert "previewOnly" not in row
    else:
        assert [p["sentence"] for p in row["previewOnly"]] == [2]
        assert "现有研究对调度成本和维护成本的关注不够。" in page
