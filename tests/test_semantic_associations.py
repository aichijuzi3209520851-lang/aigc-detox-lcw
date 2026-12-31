"""Thirty paired synthetic controls. These are regression tests, not an accuracy study."""

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lcw_facts import quantity_association_warnings
from lcw_strategy import semantic_warnings
from lcw_review import compare, verdict_of


# group, expected alert (empty for unchanged relationships), before, after
CASES = [
    ("quantity", "量值", "甲、乙两模块的启动延时分别为 20 ms 和 80 ms。", "甲、乙两模块的启动延时分别为 80 ms 和 20 ms。"),
    ("quantity", "量值", "两路读数分别是 -1.2 mV、3.4 mV。", "两路读数分别是 3.4 mV、-1.2 mV。"),
    ("quantity", "量值", "两组时长分别为 1,200 ms 与 50 ms。", "两组时长分别为 50 ms 和 1200 ms。"),
    ("quantity", "", "甲、乙分别为 1 g 和 2 g。", "乙、甲分别为 2 g 和 1 g。"),
    ("quantity", "", "两路读数分别为 3 μA 与 4 µA。", "两路读数分别为 3µA 和 4 μA。"),
    ("quantity", "", "接收端为 5 ms，发送端为 8 ms。", "发送端为 8 ms，接收端为 5 ms。"),
    ("polarity", "否定对象", "接收模块通过测试，发送模块未通过测试。", "接收模块未通过测试，发送模块通过测试。"),
    ("polarity", "否定对象", "控制器不支持休眠；终端支持休眠。", "控制器支持休眠；终端不支持休眠。"),
    ("polarity", "否定对象", "设备甲未启动。设备乙启动。", "设备乙未启动。设备甲启动。"),
    ("polarity", "", "接收模块通过测试，发送模块未通过测试。", "发送模块未通过测试。接收模块通过测试。"),
    ("polarity", "", "仿真通过测试，硬件未通过测试。", "仿真通过测试。 硬件未通过测试。"),
    ("polarity", "", "模块未启动，模块启动。", "模块启动，模块未启动。"),
    ("logic", "因果方向", "温升导致负载变化。", "负载变化导致温升。"),
    ("logic", "条件与结论", "若位置有效则记录坐标。", "若位置无效则记录坐标。"),
    ("logic", "限定范围", "仅在甲组允许切换，乙组保持静默。", "甲组允许切换，仅在乙组保持静默。"),
    ("logic", "", "温升导致负载变化。", "温升引起负载变化。"),
    ("logic", "", "若降温则停机，若升温则启动。", "若升温则启动；若降温则停机。"),
    ("logic", "", "仅在甲组允许切换，乙组保持静默。", "乙组保持静默。仅在甲组允许切换。"),
    ("citation", "引用归属", "原型支持离线计算[1]，服务端支持同步[2]。", "原型支持离线计算[2]，服务端支持同步[1]。"),
    ("citation", "引用归属", "低温导致漂移[1,2]；另一组未见变化[3]。", "低温导致漂移[3]；另一组未见变化[1-2]。"),
    ("citation", "引用归属", "甲组检测到噪声[8]。乙组没有异常。", "甲组检测到噪声。乙组没有异常[8]。"),
    ("citation", "", "甲组检测到噪声[8]。乙组没有异常[9]。", "乙组没有异常[9]，甲组检测到噪声[8]。"),
    ("citation", "", "实验结果见文献[1,2,3]。", "实验结果见文献［1-3］。"),
    ("citation", "", "检测到微弱信号[1][2]。", "检测到微弱信号[2,1]。"),
    ("wording", "不确定及待核实", "记录可能存在偏差。", "记录存在偏差。"),
    ("wording", "上行及增加", "效率增加。", "效率降低。"),
    ("wording", "因果关系", "变化与温度相关。", "温度导致变化。"),
    ("wording", "", "控制单元支持本地回读。", "控制单元 支持本地回读。"),
    ("wording", "", "有效负载提高 2%。", "有效负载提升 2%。"),
    ("wording", "", "综上所述，本次检查使用记录仪。", "本次检查使用记录仪。"),
]


def test_balanced_controls():
    counts = Counter((group, bool(alert)) for group, alert, _, _ in CASES)
    assert len(counts) == 10 and set(counts.values()) == {3}


@pytest.mark.parametrize("group,expected,old,new", CASES, ids=[f"{row[0]}-{i}" for i, row in enumerate(CASES)])
def test_relation_changes(group, expected, old, new):
    quantities = quantity_association_warnings(old, new)
    semantics = semantic_warnings(old, new)
    if expected == "量值":
        assert [(w["beforeSlot"], w["afterSlot"]) for w in quantities] == [(1, 1), (2, 2)]
    elif expected:
        assert expected in {w["category"] for w in semantics}
        if group != "wording":
            assert all(w["beforeClause"] and w["afterClause"] for w in semantics if w["category"] == expected)
    else:
        assert not semantics and not quantities
    for text in (old, new):
        assert text not in json.dumps(semantics, ensure_ascii=False)
    report = compare([old], [new])
    assert verdict_of(report)[0] == ("CHECK" if expected else "REVIEW")
