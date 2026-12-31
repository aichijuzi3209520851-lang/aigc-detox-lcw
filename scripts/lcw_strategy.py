"""Advisory editing strategy router, independent of the numerical scoring model."""
from __future__ import annotations

import re
from collections import Counter

from lcw_facts import facts
from lcw_semantics import association_warnings

VERSION = "1"
LABELS = {
    "wording": "措辞精炼",
    "structure": "句式结构梳理",
    "clarity": "自然清晰表达",
    "argument": "论证关系重组",
    "retain": "保持原文",
    "review": "先核对上下文",
}

# Fixed editorial instructions, not replacement text or score optimization.
METHODS = {
    "wording": (
        "只核对标记到的套语或重复修饰；如无独立含义可精简，保留专业术语和必要的学术连接。",
        "核对精简前后限定词、语气强弱和含义一致，不做机械同义词替换。"),
    "structure": (
        "先确认因果、并列和转折，再拆分难读长句或合并冗余短句；按信息关系安排语序。",
        "逐项核对主语、条件、时间顺序及因果方向；不为变化而强行改变句长。"),
    "clarity": (
        "找出重复主语、重复陈述或缺少明确指代的位置；仅在确实冗余时合并，优先直白准确。",
        "确保删除的是重复表达而非新证据、数值、约束或结论，不因简洁而省略必要细节。"),
    "argument": (
        "先列原文已有的观点、证据、条件、推理与结论，再据这些信息整理段落；证据不足则请作者核实。",
        "核对每项主张有原文或作者真实记录支持；不新增实验、引用、效果、理由或扩大结论。"),
    "retain": (
        "未发现需要采取具体润色策略的充分线索；保留原文，正常通读即可。",
        "低提示不代表内容正确，仍核对事实和论证。"),
    "review": (
        "片段较短、结构特殊或上下文有限，先查看整段及前后文；不要直接改写片段。",
        "由作者确认实际表达问题后再决定是否修改。"),
}


def _option(key, evidence):
    action, check = METHODS[key]
    return {"id":key, "label":LABELS[key], "evidence":list(dict.fromkeys(evidence)),
            "action":action, "verify":check}


def _sentence_observations(text):
    # Use only observable length/repetition; protect numeric decimals and abbreviations.
    pieces = [re.sub(r"\s+", " ", s).strip() for s in
              re.split(r"[。！？!?；;]+|(?<!\d)\.(?=\s+[A-Z]|$)", text)]
    pieces = [s for s in pieces if len(s) >= 6]
    repetitions = sum(n-1 for s,n in Counter(pieces).items() if n>1)
    long_sentence = any(len(re.findall(r"[\u4e00-\u9fff]", s)) >= 90
                        or len(re.findall(r"\b[A-Za-z]+\b",s)) >= 45 for s in pieces)
    return repetitions, long_sentence


def recommend(chunk, *, context_limited=False):
    """Map actual evidence to at most two manual review methods. Never change the score."""
    text = chunk["text"]
    t = chunk["traceFeatures"]
    h = t["hitCounts"]
    protected = {k:sum(v.values()) for k,v in facts(text).items()}
    signals = t.get("allRiskSignals", [])
    options = {}
    wording = [x for x in signals if x.startswith("模板表达:")]
    if wording:
        options["wording"] = wording[:3]
    structure = [x for x in signals if x in (
        "句式节奏过于均匀", "小句节奏过于均匀", "连接词密集", "破折号偏多")]
    repeats, long_sentence = _sentence_observations(text)
    if long_sentence:
        structure.append("存在较长英文句或中文句，需核对可读性")
    if structure:
        options["structure"] = structure
    if repeats:
        options["clarity"] = [f"发现 {repeats} 处完全重复的句子，请核实是否有必要"]
    generic = [x for x in signals if x.startswith("泛化套话:") or x in ("贡献罗列结构", "目标表述泛化")]
    if generic:
        if h.get("goal") or h.get("contribution") or not t.get("evidenceMarkers"):
            options["argument"] = generic[:3]
            if not t.get("evidenceMarkers"):
                options["argument"].append("片段未识别具体证据标记；不等于没有证据，须查上下文")
        elif "clarity" not in options:
            options["clarity"] = generic[:3] + ["已识别具体证据标记，优先保留证据并核对泛化表述"]
    # Do not prescribe edits for a standalone fragment or text too short to interpret.
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"\b[A-Za-z]+\b", text))
    short = (han < 35 if han else words < 12)
    if chunk.get("sectionType") in ("keywords","chapter_title","references") or short:
        primary = _option("review", ["需阅读全文或完整段落，暂不直接给出修改策略"])
        secondary = None
        decision = "review"
    elif not options:
        primary = _option("retain", [])
        secondary = None
        decision = "retain"
    else:
        # Deep semantic issues take precedence; a clear duplication takes precedence
        # over purely rhythmic cues. No permanent priority by risk score.
        selected = [k for k in ("argument", "clarity", "structure", "wording") if k in options]
        primary = _option(selected[0], options[selected[0]])
        secondary = _option(selected[1], options[selected[1]]) if len(selected)>1 else None
        decision = "targeted_review"
    return {"version":VERSION, "decision":decision, "primary":primary, "secondary":secondary,
            "protectedCounts":protected,
            "contextLimited":context_limited,
            "guard":("该片段属于较长段落，请先回到完整段落和前后文。" if context_limited else "") +
            "以整段原文与真实记录为准；核对数字、单位、引用、术语、主语、条件、否定词、结论及逻辑关系。建议须由作者判断与确认，禁止自动改稿。"}


def compact_advice(plan):
    first = plan["primary"]
    text = first["label"] + "：" + first["action"]
    if plan["secondary"]:
        text += "；辅助核对：" + plan["secondary"]["label"]
    if plan["contextLimited"]:
        text += "。先核对完整段落及前后文。"
    return text


# Lexical meaning-change flags are advisory, deliberately not semantic equivalence.
# Group synonyms so ordinary wording changes in the same category do not warn.
_SEMANTIC_MARKERS = {
    "统计差异否定": r"(?:并无|未见|未发现|没有|无|不存在)(?:统计学)?显著(?:性)?差异|差异(?:并)?不显著|不具有统计学意义",
    "时间限定": r"目前来看，当前|目前现阶段|现阶段目前|现今|目前|当前|现阶段|迄今|截至|此前|至今",
    "趋势与范围": r"呈.{0,10}趋势|主要存在|部分样本|仅适用于|不代表",
    "否定及不可用": r"未能|未发现|未达到|尚未验证|未验证|未通过|[未不](?=启动|执行|运行|完成|满足|允许|接收|发送|成功|合格|可用|稳定)|不支持|不适用|不能|无法|没有|并非|\b(?:not|cannot|never|no longer)\b",
    "不确定及待核实": r"可能|或许|初步|推测|尚待|有待|不确定|\b(?:may|might|possibly|preliminary|uncertain)\b",
    "确定性及强结论": r"必然|一定|已经证实|证明了|完全解决|\b(?:definitely|always|proves?|confirmed)\b",
    "上行及增加": r"增加|增长|提高|提升|上升|\b(?:increase[sd]?|increasing|improve[sd]?|rise[sn]?)\b",
    "下行及减少": r"降低|减少|下降|衰减|\b(?:decrease[sd]?|reduce[sd]?|reduction|decline[sd]?)\b",
    # A conservative signal, not full semantic entailment. Match an adverb before
    # a predicate, not lexical components such as 首都、成都、均值、平均.
    "逐项全称判断": r"(?<![首成京古定])(?:都|(?<!平)均)(?=(?:明显|显著|较少|更|不|未|是|有|能|可|应|会|需|缺|具|表明|显示|观察|出现|达到|满足|呈|增加|减少|提高|降低|完成|参与|支持|适用|采用|使用|认为|关注|接受))",
    "适用条件及范围": r"仅在|只有|仅限|除非|前提|限制条件|\b(?:only if|unless|limited to|provided that)\b",
    "因果关系": r"导致|由于|引起|因此|\b(?:causes?|due to)\b",
    "相关关系": r"相关性|与.{0,12}相关|\b(?:associated with|correlat(?:es?|ion))\b",
}


def semantic_warnings(before, after):
    if before == after:
        return []
    warnings = []
    for label, pattern in _SEMANTIC_MARKERS.items():
        old = len(re.findall(pattern, before, re.I))
        new = len(re.findall(pattern, after, re.I))
        if old != new:
            warnings.append({"category":label, "before":old, "after":new,
                             "message":"表达线索出现次数变化，需人工核对实际含义；不是语义错误的证明。"})
    warnings.extend(association_warnings(before, after))
    return warnings
