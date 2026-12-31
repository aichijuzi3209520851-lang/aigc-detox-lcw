"""Synthetic cases for paragraph proposals, including explicit abstentions."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lcw_facts import facts
from lcw_proposals import propose


@pytest.mark.parametrize("source,expected", [
    ("本研究对两组样本的质量进行了测量。本研究对两组的结果进行了比较。"
     "甲、乙两组分别为 12 mg 和 16 mg，仅在室温下测量[1]。",
     "本研究测量了两组样本的质量，并比较了两组的结果。甲、乙两组分别为 12 mg 和 16 mg，仅在室温下测量[1]。"),
    ("本文采用主题分析法，对访谈记录进行了编码，并对各主题的出现次数进行了统计。"
     "该结果可能与抽样方式有关，不能据此推断因果关系。",
     "本文采用主题分析法，对访谈记录进行了编码，并统计了各主题的出现次数。该结果可能与抽样方式有关，不能据此推断因果关系。"),
    ("本文的主要研究内容是对样本村的用水状况进行调查。以上就是本文的主要研究内容。",
     "本文主要调查样本村的用水状况。"),
    ("本研究的目的是为了考察识字水平与阅读速度的关系。从表 3-1 中可以看出，甲乙两组的平均用时分别为 30 s 和 28 s。",
     "本研究旨在考察识字水平与阅读速度的关系。表 3-1 显示，甲乙两组的平均用时分别为 30 s 和 28 s。"),
    ("从表3-1中可以看出，甲乙两组的平均用时分别为 30 s 和 28 s。", "表3-1显示，甲乙两组的平均用时分别为 30 s 和 28 s。"),
    ("管理员复核入库信息。管理员复核入库信息。入库记录当日归档。", "管理员复核入库信息。入库记录当日归档。"),
    ("从调查结果表明，近半数受访者使用公交卡。", "调查结果表明，近半数受访者使用公交卡。"),
    ("通过参与观察，使研究人员了解了村民的日常作息。", "通过参与观察，研究人员了解了村民的日常作息。"),
    ("从受访者反馈的信息中可以发现，通勤距离可能影响择业。", "从受访者的反馈中可以发现，通勤距离可能影响择业。"),
    ("部分高校存在着资源配置不均衡的情况。", "部分高校资源配置不均衡。"),
    ("该政策对公共交通的发展起到了促进作用。", "该政策促进了公共交通的发展。"),
    ("研究结果可为教学安排提供参考依据。", "研究结果可供教学安排参考。"),
    ("目前现阶段，问卷仅在本地发放。", "目前，问卷仅在本地发放。"),
    ("本文对两个社区的人口变化进行了详细的分析。", "本文详细分析了两个社区的人口变化。"),
])
def test_revise_paragraph(source, expected):
    item = propose([source], {1: "正文"})[1]
    assert item["replacementText"] == expected
    assert facts(source) == facts(expected)
    assert item["reason"] and item["checks"] and not item["questions"]
    assert not propose([expected], {1: "正文"})


@pytest.mark.parametrize("source", [
    "首先，封存试管。其次，校准仪器。最后，记录读数。",
    "综上所述，在 25 ℃ 条件下，甲组的平均质量为 18 mg。",
    "值得注意的是，只有接通备用电源时，设备才能记录数据。",
    "本研究对两组样本分别进行了测量。",
    "本研究对所有满足入组研究条件的高龄志愿者不进行访谈。",
    "本研究对所有满足入组研究条件的高龄志愿者每周进行访谈。",
    "本研究对该组样本没有进行筛选。原始问卷的全部回答均纳入统计。",
    "本研究对样本并未进行测量。",
    "本研究对受访者共进行了访谈。",
    "本研究对两个班的学生按照年级进行了比较。",
    "本文对调查问卷主要进行了统计。",
    "问卷中的原句为“本研究对工作时间进行了调查”。",
    "问卷中的原句为“访谈分两轮。本研究对工作时间进行了调查。谢谢配合。”",
    "通过改善教学，使更多学生受益是该计划的目标。",
    "通过开放讨论，使学生能够写出论文是教师的目标。",
    "教育活动对学生成长可能起到了促进作用。",
    "研究结果尚不能为教学安排提供参考依据。",
    "结果不具有统计学意义。未显著改善。",
    "目前，患者的睡眠质量未能显著提高。",
    "该指标未观察到显著提高。",
    "已有研究表明，迁移距离与气温有关[3]。",
    "模型运行时间显著降低（p<0.01）。",
    "其他条件下能否显著改善仍待验证。",
    "从表3可以看出，整体趋势仍不确定。",
    "工作人员完成了 3 次核对。工作人员完成了 3 次核对。",
    "工作人员复核了相关记录[1]。工作人员复核了相关记录[1]。",
])
def test_retain(source):
    assert not propose([source], {1: "结果"})


def test_long_sentence_new_subject_and_quantities():
    first = "样本中涉及的学校在课程设置、实习安排、毕业设计评价以及教师参与企业实践的方式等方面存在差异"
    second = "研究团队还结合不同年级的访谈材料，分析了实习安排对课程选择的影响及其适用条件。"
    item = propose([first + "，" + second], {1: "结果"})[1]
    assert item["replacementText"] == first + "。" + second
    assert not propose(["虽然" + first + "，" + second], {1: "结果"})
    assert facts("学校有两套仪器和一套软件。")["quantities"] == {"两套": 1, "一套": 1}
    assert facts("测量了 3 组样品，水域面积为 12 km²。")["quantities"] == {"3组": 1, "12km²": 1}


def test_scope_and_protected_terminology():
    body = ["本章对资料进行了统计。", "归档前由管理员核对材料。", "归档前由管理员核对材料。记录当天归档。"]
    assert not propose(body, {2: "方法", 3: "结果"})
    item = propose(body, {2: "方法", 3: "方法"})[3]
    assert "第 2 段" in item["reason"] and item["replacementText"] == "记录当天归档。"
    assert not propose(body, {1: "正文"}, protect=["对资料进行"])


def test_ask_before_edit_and_bind_to_specific_claim():
    text = "本研究对两组成绩进行了比较。分层练习显著提高了识字率。"
    entry = dict(paragraphId=1, claim="分层练习显著提高了识字率", source="测验记录", locator="第 2 页", excerpt="配对检验结果")
    for records in ([], [dict(entry, claim="本研究对两组成绩进行了比较")]):
        item = propose([text], {1: "结果"}, evidence=records)[1]
        assert not item["replacementText"]
        assert "原始记录" in item["questions"][0]
    item = propose([text], {1: "结果"}, evidence=[entry])[1]
    assert item["replacementText"] == "本研究比较了两组成绩。分层练习显著提高了识字率。"
    assert not item["questions"] and "第 2 页" in item["checks"][0]
    assert entry["excerpt"] not in item["replacementText"]


def test_locate_context_without_inventing_evidence():
    body = ["表2列出了各组分数。", "组间比较的 p 值为 0.03。", "表2显示，复习后成绩显著提高。", "置信区间见附录。"]
    item = propose(body, {1: "方法", 2: "结果", 3: "结果", 4: "结果"})[3]
    assert item["questions"] and not item["replacementText"]
    for index in [1, 2, 4]:
        assert any(f"第 {index} 段" in check for check in item["checks"])


def test_evidence_cannot_clear_other_claims_with_the_same_marker():
    text = "听力显著提高。阅读显著提高。"
    first = dict(paragraphId=1, claim="听力显著提高", source="测评", locator="表 1", excerpt="测评结果")
    item = propose([text], {1: "结果"}, evidence=[first])[1]
    assert len(item["questions"]) == 1 and "第 2 句" in item["questions"][0]
    item = propose([text], {1: "结果"}, evidence=[dict(first, claim="显著提高")])[1]
    assert len(item["questions"]) == 2


@pytest.mark.parametrize("problem", [
    "有研究表明，阅读能够改善睡眠。",
    "这一做法具有重要的理论和现实意义。",
    "实验记录待补。",
    "干预后成绩显著提高（置信区间待补）。",
    "最终样本量为____人。",
    "睡眠时间有所增加（p=0.01），焦虑程度显著降低。",
    "课程成绩显著提高，身体素质未见变化（p=0.63）。",
    "已有研究表明迟到率有所下降；本研究参照文献[2]开展测量。",
    "采用“任务分组”方案后，识字率显著提高。",
])
def test_unsupported_claim_blocks_entire_paragraph(problem):
    source = "本研究对原始数据进行了分析。" + problem
    item = propose([source], {1: "摘要"})[1]
    assert item["questions"] and not item["replacementText"]


@pytest.mark.parametrize("second", ["但本文按标准[2]记录进水温度", "然而后者采用文献[2]的仪器", "本研究参照文献[2]测温"])
def test_separate_claim_cannot_lend_its_citation(second):
    text = f"已有研究表明膜污染会影响能耗，{second}。研究团队对采样记录进行了比较。"
    row = propose([text], {1: "讨论"})[1]
    assert not row["replacementText"] and any("文献" in q for q in row["questions"])


def test_citation_stays_on_supported_claim_across_introductory_comma():
    text = "已有研究表明，膜污染会影响能耗[2]，但本研究只记录进水温度。研究团队对采样记录进行了比较。"
    row = propose([text], {1: "讨论"})[1]
    assert not row["questions"] and "研究团队比较了采样记录" in row["replacementText"]


PAIR = "本研究比较了实验组和对照组。"
TASKS = "前者在讲解后独立标注论据，再与同伴互评并填写记录表，后者在讲解后独立标注论据，随后自行复核并填写记录表。"
METHOD = "研究团队比较了两批按相同程序完成基线测量的样本，结果显示两批样本在相同条件下的平均温度分别为 17 ℃ 和 18 ℃。"
PARALLEL = "一方面，值班员需核实当日的取样时间和保存状态，填写交接说明，另一方面，检测员需核实样品标签和批次信息，签字后交接。"


@pytest.mark.parametrize("source,target", [
    (PAIR + TASKS, PAIR + TASKS.replace("前者", "实验组").replace("，后者", "；对照组")),
    (METHOD, METHOD.replace("，结果", "。结果")),
    (PARALLEL, PARALLEL.replace("，另一方面", "；另一方面")),
    ("课程评价指标有以下几类。具体来说，这些指标主要包括出勤率、参与度和作业质量等。",
     "课程评价指标主要包括出勤率、参与度和作业质量等。"),
])
def test_explicit_relationships(source, target):
    row = propose([source], {1: "正文"})[1]
    assert row["replacementText"] == target
    assert facts(source) == facts(target)
    assert not propose([target], {1: "正文"})


@pytest.mark.parametrize("text", [
    "本研究比较了实验组、对照组和验证组。" + TASKS,
    "研究对象为实验组或对照组。" + TASKS,
    "研究对象为实验组和对照组。" + "前者每天练习，后者每周练习。",
    PAIR + "其他课程还设有预备班。" + TASKS,
    PAIR + TASKS.replace("前者", "如果前者"),
    "课程评价指标有以下几类。这些因素包括场地、人员与经费。",
    "课程评价指标有很多。主要包括出勤率、参与度和作业质量等。",
    "如果" + METHOD,
    METHOD.replace("结果显示", "结果显示[1]，"),
    "已有研究指出，" + PARALLEL[:-1] + "[2]。",
    "本研究采用的是问卷调查法和访谈法。" + TASKS,
    "施工安全问题有以下几种。包括设计、采购在内的所有环节均有违规现象。",
    "本研究在系统分析了所有学生第一学期的实验记录后，结果显示学生在各项练习中的参与程度均有变化，差异集中在讨论环节。",
    "本研究未能确认以下说法是否属实，即研究团队在试点学校开展了为期一学年的跟踪调查，结果显示毕业生的阅读兴趣有所提高。",
])
def test_no_speculative_resolutions(text):
    assert not propose([text], {1: "正文"}).get(1, {}).get("replacementText")


def test_no_cross_paragraph_guess_or_evidence_override():
    assert not propose([PAIR, TASKS], {1: "方法", 2: "方法"})
    row = propose([PAIR + TASKS + "数据来源待补。"], {1: "方法"})[1]
    assert row["questions"] and not row["replacementText"]


def test_duplicated_figure_intro_requires_a_direct_observation():
    lead = "根据表8所示的数据可以看出，"
    result = "两地受访学校分别为 9 所和 12 所。"
    item = propose([lead+result], {1: "结果"})[1]
    assert item["replacementText"] == "表8显示，" + result
    for sentence in ("如表8所示，"+result, "由表8可知，"+result,
                     lead+"两地受访学校可能为 9 所，尚待核实。",lead+"生产条件与参与率有关。"):
        assert not propose([sentence], {1: "结果"})


def test_recover_unique_metric_after_intervening_measurement_note():
    comparison = "东区和西区的平均等候时间分别为 12 分钟和 8 分钟。"
    context = "值班员只记录工作日的到场信息。"
    end = "该差异仅在早班出现。"
    result = propose([comparison + context + end], {1: "结果"})[1]
    assert result["replacementText"] == comparison + context + "平均等候时间的差异仅在早班出现。"
    for text in (comparison + end, comparison + "两区的拥挤程度也有差异。" + end,
                 comparison.replace("8 分钟", "12 分钟") + context + end,
                 comparison + "值班员只记录两区客流量的变化。" + end,
                 comparison + "两区使用不同的客流量统计方法。" + end):
        assert not propose([text], {1: "结果"})
