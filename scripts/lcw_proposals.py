"""Conservative, paragraph-level suggestions. No file access or score inputs."""
from __future__ import annotations

import re
from collections import defaultdict

from lcw_facts import CITATION_RE, NARRATIVE_RE, PAREN_RE, facts, quantity_association_warnings
from lcw_strategy import semantic_warnings
from lcw_relations import clarify_relations


_SUBJECT = r"本研究|本文|本章|本节|研究人员|研究者|研究团队|课题组"
_ACTION = re.compile(
    r"对(?P<object>[^，。；！？：]{2,60}?)进行(?P<aspect>了?)"
    r"(?:(?P<modifier>详细|深入|系统|进一步|全面|定量|定性)的?)?"
    r"(?P<verb>分析|比较|测量|测定|记录|核对|检验|整理|编码|调查|测试|考察|讨论|"
    r"对比|归纳|梳理|提取|描述|标注|汇总|计算|筛选|评估|观察|访谈|统计|监测|复核|核查)(?=[，。；]|$)"
)
_RESEARCH = re.compile(
    rf"^(?P<subject>{_SUBJECT})(?P<method>(?:采用|使用|利用)[^，。；！？]{{2,35}}，)?"
    r"(?P<main>的主要研究内容是)?(?=对)"
)
_QUOTED = re.compile(r'[“”‘’「」『』"《》]')
_QUOTATION = re.compile(r'“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|‘[^’]*(?:’|$)|"[^"]*(?:"|$)|《[^》]*(?:》|$)')
_MATERIAL = r"(?:数据|结果|来源|引用|样本量|样本数|文献|实验记录|置信区间|检验方法|统计量|[pP]\s*值)"
_PLACEHOLDER = re.compile(
    rf"{_MATERIAL}\s*(?:为|是|[:：=])?\s*(?:待(?:补|填)|[_＿]{{2,}})|"
    rf"待(?:补充?|填){_MATERIAL}|[【\[]待(?:补充?|填)[】\]]")
_EMPTY_END = re.compile(r"(?:综上所述，)?以上(?:内容)?(?:就是|即为|是)(?:本文|本章|本节)的主要(?:研究)?内容。")
_VALUE = re.compile(r"(?:具有|有着)(?:十分|非常)?重要的?(?:理论(?:价值|意义)?(?:和|与|及))?(?:现实|实践|实际|理论)?(?:意义|价值)(?=[。；]|$)|具有广阔的应用前景")
_ATTRIBUTION = re.compile(r"(?:有(?:关)?|已有|相关|大量|国内外)研究(?:表明|指出|发现|显示)|(?:有关|有|一些)?(?:专家|学者)(?:普遍)?(?:认为|指出)")
# A citation on the next independent claim does not support this attribution.
# Keep the introductory comma in “已有研究表明，……[2]”.
_NEW_CLAIM = re.compile(r"[；;]|[，,]\s*(?=(?:但(?:是)?|然而|不过|另外|另据|另一方面|与此相反|"
                        r"(?:而|另|同时|此外)?(?:本文|本次研究|本研究|本试验|本实验|我们|研究团队|课题组)))")
_EFFECT = re.compile(r"(?:显著|大幅|明显)(?:提高|提升|改善|降低|减少|优于|增加)|(?:提高|提升|改善|降低|减少)(?:的?幅度)?显著|具有统计学意义")
_TEST = re.compile(r"(?i)(?<![a-z])p\s*(?:值\s*)?[为=<>≤≥＜＞]\s*(?:0?\.\d+|1\b)|置信区间")
_FIGURE = re.compile(r"[图表]\s*\d+(?:[.\-－]\d+)*")
_FIGURE_INTRO = re.compile(rf"^从({_FIGURE.pattern})(\s*)中?可以(?:清楚地)?看出，")
_FIGURE_DUPLICATION = re.compile(
    rf"^(?:由|根据|从)({_FIGURE.pattern})(?:中|所示的?(?:数据|结果)?|的数据|的结果)?可(?:以)?(?:清晰地|明显地|清楚地)?(?:看出|发现|得知|知)，")


def _report_observation(sentence, prior, reasons):
    """Shorten a duplicated reading instruction, never the interpretation."""
    intro = _FIGURE_DUPLICATION.match(sentence)
    if not intro or not (_FIGURE_DUPLICATION.match(prior) or "所示" in intro[0]):
        return sentence
    observation = sentence[intro.end():]
    if (not re.search(r"(?:分别为|为|占|达到|约为|等于|占比为)\s*\d", observation)
            or re.search(r"推断|可能|可见|说明|趋势|由于|因此|显著|原因|表明|导致|意味着|证明|认为|应当|[\[\]［］]", observation)):
        return sentence
    reasons.append(f"把重复的读图提示缩为“{intro[1]}显示”，保留原指标、数值和比较对象。")
    return intro[1] + "显示，" + observation

# Name both referents only when their order and roles are explicit. Never
# search a neighbouring paragraph for a convenient pair of nouns.
_PAIR = re.compile(
    rf"^(?:(?:{_SUBJECT})(?:比较|考察|选取|设置|采用)了?|(?:研究对象|比较对象|研究方法|样本|受试者)(?:分为|为|包括))"
    r"(?P<a>[\u4e00-\u9fff]{1,8}(?P<kind>组|班|法|模型|方案|模式|样本|学校|地区|企业|平台))"
    r"[和与及、](?P<b>[\u4e00-\u9fff]{1,8}(?P=kind))。$")
_ROLES = re.compile(r"^前者(?P<one>[^。；]{8,105})[，；]后者(?P<two>[^。；]{8,105}。)$")
_METRIC = re.compile(
    r"^[\u4e00-\u9fff]{1,10}[与和、][\u4e00-\u9fff]{1,10}的"
    r"(?P<name>[\u4e00-\u9fff]{1,10}(?:率|量|时间|时长|分数|得分|次数|浓度|速度|成本|温度|误差))"
    r"分别为\s*(?P<x>\d+(?:\.\d+)?)\s*(?P<unit>[%％分秒米克]|分钟|小时|毫秒|次|人|元|℃|ms)"
    r"\s*[和与、]\s*(?P<y>\d+(?:\.\d+)?)\s*(?P=unit)。$")


def _name_difference(window, reasons):
    if len(window) != 3 or not re.match(r"^(?:该|此|这一|这个)差异(?:只|仅|未|在|可能|主要)", window[2]):
        return window[-1]
    comparison, context, conclusion = window
    metric = _METRIC.fullmatch(comparison)
    if (not metric or float(metric["x"]) == float(metric["y"])
            or not re.fullmatch(r"[^，。；]{0,16}(?:只记录|仅记录|只统计|仅统计|采用|使用)[^，。；]{6,35}。", context)
            or re.search(r"差异|变化|相差|比较|分别|[高低大小]于|不同|对照|[与和、]|[“”《》]", context)
            or re.search(r"[与和、]|及|分别|不同|[各该其]", metric["name"])
            or re.search(r"引用|指出|假设|认为|可能|以及|或者|[\[\]［］]|[“”《》]", comparison+context)
            or metric["name"] in conclusion):
        return conclusion
    reasons.append(f"中间插入了记录或测量说明，将差异明确为前文比较的“{metric['name']}”，请核对是否确指该项。")
    return re.sub(r"^(?:该|此|这一|这个)差异", metric["name"]+"的差异", conclusion)
_DEPENDENT = re.compile(
    r"如果|只有|由于|因为|为了|虽然|尽管|即使|一旦|除非|若|当(?!日|天|地|年|前|月)|无论|只要|不论|即便|要么|"
    r"未能|假(?:定|设|如)|据称|是否|能否|倘|难以|尚未|不能|可能|推测|认为|提到|声称|例如|比如|引述|"
    r"不仅|不但|在[^，。]+(?:时|下)，|认为|指出|已有研究|据[^，]+，|[\[\]［］（）()：:]")
_RESULT = re.compile(r"，(?=(?:研究|调查|分析|实验|试验|测量|统计|计算|模拟|仿真|回归|检验)?结果(?:表明|显示|说明|发现))")
_METHOD = re.compile(r"^(?:本研究|本文|笔者|我们|研究人员|研究团队|课题组|本次研究|本实验|本试验)")
_PARALLEL = (("一方面", "另一方面"), ("一是", "二是", "三是", "四是"),
             ("其一", "其二", "其三", "其四"), ("首先，", "其次，", "最后，"))


def _structure(sentence, reasons):
    """Mark only boundaries supported by the author's own discourse markers."""
    if len(sentence) < 54 or _DEPENDENT.search(sentence) or not sentence.endswith("。"):
        return sentence
    if _METHOD.match(sentence) and "；" not in sentence:
        cut = _RESULT.search(sentence)
        if cut and cut.start() >= 22 and len(sentence) - cut.end() >= 14:
            left = sentence[:cut.start()]
            if (not re.search(r"(?:后|前|时|下|上|中|之后|期间|以来|基础上|过程中|的情况下|以来)$", left)
                    and re.search(r"调查了|分析了|比较了|测定了|检验了|构建了|研究了|进行了|记录了|测量了|评估了|开展了|计算了", left)):
                reasons.append("研究过程与结果连在同一句，按原有的结果提示语断开，保留比较条件和结论。")
                return left + "。" + sentence[cut.end():]
    for markers in _PARALLEL:
        if not sentence.startswith(markers[0]):
            continue
        cuts = [sentence.find("，" + marker) for marker in markers[1:]]
        while cuts and cuts[-1] == -1:
            cuts.pop()
        if (not cuts or cuts != sorted(set(cuts)) or cuts[0] < 14
                or any(sentence.count(marker) != 1 for marker in markers[1:len(cuts)+1])):
            return sentence
        parts = [sentence[i+1:j] for i, j in zip([-1]+cuts, cuts+[len(sentence)])]
        if min(map(len, parts)) >= 12 and all("，" in part for part in parts) and "；" not in sentence:
            reasons.append("并列各项内部已有逗号，按原文列举次序用分号区分各项。")
            return "；".join(parts)
    return sentence


def _resolve_pair(prior, sentence, reasons):
    match = _ROLES.fullmatch(sentence)
    pair = _PAIR.fullmatch(prior) if match else None
    if not pair or len(sentence) < 44 or sentence.count("前者") + sentence.count("后者") != 2:
        return sentence
    a, b = pair["a"], pair["b"]
    if (a == b or any(x in sentence for x in (a, b))
            or re.search(r"[和与及或的为是了将把按由在]|分别|两|各|前者|后者|其中|不同|其他|另一|所有|一个|某|该|本次|主要", a+b)
            or _DEPENDENT.search(sentence)):
        return sentence
    reasons.append(f"依据上句的列举次序，将长句的“前者”“后者”分别写明为“{a}”“{b}”。")
    return a + match["one"] + "；" + b + match["two"]


# Keep an open list open. Do not infer an exhaustive list from examples.
_LIST = re.compile(
    r"^(?P<topic>[^，；。！？：]{2,22}?(?:问题|因素|指标|原因|措施|特征|特点|内容|方法|方式|途径|表现|功能))"
    r"(?:有以下几个方面|有以下几点|有以下几种|有如下几种|有以下几类)[。，]"
    r"(?:具体(?:来说|而言|来讲)，)?(?:这些(?:问题|因素|指标|原因|措施|特征|特点|内容|方法|方式|途径|表现|功能))?"
    r"(?P<predicate>主要包括|具体包括|主要有|包括|主要表现为|具体表现为)"
    r"(?P<items>[^。；！？：]{2,100}。)$")


def _name_items(first, second, reasons):
    match = _LIST.fullmatch(first + second)
    if (not match or "、" not in match["items"] or "在内" in match["items"]
            or _DEPENDENT.search(first + second)):
        return None
    topic = match["topic"]
    repeated = re.search(r"这些(..)", first + second)
    if (repeated and not topic.endswith(repeated[1])) or re.search(
            r"并非|不|未|可能|认为|仅|或许|了|据|有很多|有多种", topic):
        return None
    reasons.append(f"把后文已列出的具体内容直接接到“{topic}”后，保留原有列举范围。")
    return topic + match["predicate"] + match["items"]

# Whole constructions only. Keep modality, negation and qualification outside matches.
_CONSTRUCTIONS = (
    (r"^(本文|本研究)的(?:研究)?目的是为了(?=.{4,})", r"\1旨在", "“目的是”和“为了”重复表达研究目的。"),
    (r"^从((?:本次|本研究的)?(?:问卷)?(?:调查|实验|测试|访谈|分析|研究|测量|统计)结果)中?(表明|显示)，",
     r"\1\2，", "删去句首多余的“从”，让结果直接作主语。"),
    (r"^通过([^，。；]{2,35})，使(我们|研究人员|课题组|研究者|受访者|学生|教师)(?=了解了|发现了|掌握了|认识到)",
     r"通过\1，\2", "“通过”和“使”连用掩盖了动作主体，保留原有途径和执行者。"),
    (r"^从((?:部分|多数|受访)?(?:受访者|教师|学生|用户|参与者))反馈的信息中可以(发现|看出)，",
     r"从\1的反馈中可以\2，", "用“反馈”指明信息来源，保留原有判断语气。"),
    (r"^((?:部分|一些|少数|多数|个别|这些|受访|该)?(?:学生|教师|受访者|学校|高校|企业|样本|系统|模型))"
     r"存在着([^，。；]{2,18}?(?:不足|偏低|较低|不高|不一致|较多|较长|缺失|不完整|不准确|不均衡))的情况(?=。|$)",
     r"\1\2", "直接说明原对象的具体状况，省去“存在着……的情况”的外层表述。"),
    (r"^((?:该|这种|这一|上述)(?:措施|方法|策略|机制|方案|制度|政策|模型|设计))对([^，。；]{1,22}?(?:发展|增长|传播|扩散|学习|运行|行为|改善|恢复|修复|调控|保护|转化|形成))"
     r"起到了(促进|抑制|调节|保护|推动)的?作用(?=。|$)",
     r"\1\3了\2", "把作用方向直接写成动词，保留原有施动者和受影响对象。"),
    (r"^((?:本研究|本文|上述|这些|调查|实验|研究)(?:的)?(?:结果|结论|发现)?)可(?:以)?为([^，。；]{2,20})提供参考依据(?=。|$)",
     r"\1可供\2参考", "压缩“提供参考依据”，保留原有使用范围和可能性。"),
    (r"^(?:目前现阶段|现阶段目前)，", "目前，", "句首两次限定同一时间范围。"),
)


def _clarify(sentence, reasons):
    structured = _structure(sentence, reasons)
    if structured != sentence:
        return structured
    # A new subject can warrant a full stop, but never separate a condition
    # from its consequence or split an attribution from a source reference.
    if (len(sentence) >= 85 and not re.search(
            r"如果|只有|由于|因为|为了|为此|虽然|尽管|即使|当|一旦|除非|若|在.+时，|[\[\]（）()；]", sentence)):
        boundary = re.search(
            r"，(?P<topic>本文|文章|本研究|笔者|研究团队|课题组)(?:同时|还|另|进一步)(?:以|采用|考察|分析|调查|比较|提出|讨论|结合)",
            sentence)
        if boundary and boundary.start() >= 35 and len(sentence)-boundary.start() >= 16:
            reasons.append(f"长句在“{boundary['topic']}”处转入另一项研究工作，分句交代，保留原先顺序。")
            return sentence[:boundary.start()] + "。" + sentence[boundary.start()+1:]
    for pattern, replacement, reason in _CONSTRUCTIONS:
        rewritten, count = re.subn(pattern, replacement, sentence)
        if count:
            reasons.append(reason)
            return rewritten
    intro = _FIGURE_INTRO.match(sentence)
    if intro and re.search(r"(?:分别为|为|达到|约占|占比为)\s*\d", sentence[intro.end():]):
        reasons.append(f"直接标明数值来自{intro[1]}，省去读图过程的描述。")
        return intro[1] + intro[2] + "显示，" + sentence[intro.end():]
    return sentence


def _sentences(text):
    # Preserve offsets and mask cited speech only, keeping nearby claims visible.
    masked = _QUOTATION.sub(lambda m: " " * len(m[0]), text)
    offset = 0
    for part in re.split(r"(?<=[。！？])(?!$)", masked):
        yield text[offset:offset+len(part)], part
        offset += len(part)


def _direct_action(sentence):
    """Move a transitive research verb before its object, keeping actor and aspect."""
    head = _RESEARCH.match(sentence)
    if not head:
        return sentence
    result = head["subject"] + (head["method"] or "") + ("主要" if head["main"] else "")
    pos = head.end()
    while True:
        action = _ACTION.match(sentence, pos)
        if not action or (head["main"] and action["aspect"]):
            return sentence
        obj = action["object"]
        # Trailing adverbs may qualify the action, rather than belong to the object.
        if obj != obj.strip() or re.search(
            r"进行|分别|逐一|逐项|仅|均|已经|未|并且|同时|再次|多次|进一步|[\[［]|按|依据|通过|采用|利用|使用|结合|借助|根据|以|基于|"
            r"不|没有|并非|无法|无须|无需|难以|不得|未能|每[天周月日年季次隔]|定期|不定期|分批|同期|轮流|统一|在.+|于.+|"
            r"(?:必须|需要|可以|能够|计划|准备|可能|应当|事先|随后|随机|单独|重复|同步|集中|直接|另行|仍然|[可须要能会])$|"
            r"(?:[先后地时再下也还已共曾都各又另将拟需应才则暂]|主要|重点|详细|反复|独立|依次|深入|定量|定性|单独|分组|重新|全面|分别|开展|预先|首次|专门|持续|连续)$", obj
        ):
            return sentence
        if action["verb"] == "编码":
            # In qualitative research 对…进行编码 is an established collocation.
            result += action[0]
        else:
            result += (action["modifier"] or "") + action["verb"] + action["aspect"] + obj
        pos = action.end()
        if not sentence.startswith("，并对", pos):
            return result + sentence[pos:]
        result += "，并"
        pos += 2


def _revise(sentences, previous, following, index):
    reasons, output = [], []
    prior = previous[-1] if previous else ""
    last_action = None
    for i, source in enumerate(sentences):
        sentence = source
        if not _QUOTED.search(source):
            if len(source) >= 9 and source.endswith("。") and source == prior and (output or i+1 < len(sentences)):
                reasons.append(f"开头与同章第 {index-1} 段末句逐字重复，只保留一次。" if not i else "相邻两句逐字重复，只保留一次。")
                continue
            if output and i == len(sentences)-1 and _EMPTY_END.fullmatch(source) and not following.startswith(("以上", "这些", "上述")):
                reasons.append("段末只宣告本节内容结束，没有补充论点。")
                continue
            if output and output[-1] == prior and not _QUOTED.search(prior):
                combined = _name_items(prior, source, reasons)
                if combined:
                    output[-1] = combined
                    last_action, prior = None, source
                    continue
            compact = _name_items(source, "", reasons)
            if compact:
                output.append(compact)
                last_action, prior = None, source
                continue
            sentence = _name_difference(sentences[i-2:i+1], reasons) if i >= 2 else source
            if sentence == source:
                sentence = _report_observation(source, prior, reasons)
            if sentence == source and i:
                sentence = _resolve_pair(prior, source, reasons)
            if sentence == source:
                sentence = _clarify(source, reasons)
            if sentence == source:
                sentence = clarify_relations(source, prior, reasons)
            direct = _direct_action(sentence)
            match = _RESEARCH.match(sentence) if direct != sentence else None
            if match:
                subject = match["subject"]
                reasons.append("将可以直接陈述的研究动作写在对象前，减少“对……进行”的套叠。")
                if (last_action == (subject, "进行了" in source)
                        and re.fullmatch(r"[^，；。]+。", direct) and len(output[-1]+direct) <= 65):
                    output[-1] = output[-1][:-1] + "，并" + direct[len(subject):]
                    reasons.append("合并同一主体的相邻研究动作，保留原顺序。")
                    last_action = None
                    prior = source
                    continue
                sentence = direct
        last_action = None
        if sentence != source and re.fullmatch(r"[^，；。]+。", sentence) and not _QUOTED.search(source):
            head = _RESEARCH.match(source)
            if head and not head["main"]:
                last_action = (head["subject"], "进行了" in source)
        output.append(sentence)
        prior = source
    return "".join(output), list(dict.fromkeys(reasons))


def _gaps(text, sentences, records):
    spans = []
    for row in records:
        claim = row["claim"]
        if text.count(claim) == 1:
            pos = text.index(claim)
            spans.append((pos, pos+len(claim)))
    offset = 0
    for ordinal, sentence in enumerate(sentences, 1):
        for pattern, question in (
            (_PLACEHOLDER, "请补充该处所需的真实资料，核定内容后由作者填写。"),
            (_ATTRIBUTION, "请给出对应文献、页码或原文位置，核对引文实际支持的观点。"),
            (_EFFECT, "请提供比较对象、指标及原始记录，若指统计显著性，还需给出检验方法和结果。"),
            (_VALUE, "请指出具体受益对象、作用及其依据，或确认是否保留这一评价。"),
        ):
            for hit in pattern.finditer(sentence):
                if pattern is not _PLACEHOLDER:
                    left = re.split(r"[，；。]", sentence[:hit.start()])[-1]
                    right = re.split(r"[，；。]", sentence[hit.end():], maxsplit=1)[0]
                    if re.search(r"(?:并不|不|未能|未|没有|能否|是否|尚待|可能)(?:达到|出现|表现出|观察到|发现|显示出)?$", left):
                        continue
                    if pattern is _ATTRIBUTION:
                        context = left + _NEW_CLAIM.split(sentence[hit.start():], maxsplit=1)[0]
                        if any(p.search(context) for p in (CITATION_RE, PAREN_RE, NARRATIVE_RE)):
                            continue
                    if pattern is _EFFECT and not re.search(r"但|而|且|同时|另外", right) and (
                        (_TEST.search(right) and re.search(r"\d", right)) or CITATION_RE.search(right) or PAREN_RE.search(right)
                    ):
                        continue
                    if any(start <= offset+hit.start() and offset+hit.end() <= end for start, end in spans):
                        continue
                yield f"第 {ordinal} 句“{hit[0]}”的依据在哪里？{question}"
        offset += len(sentence)


def unresolved(text, records=()):
    return list(dict.fromkeys(_gaps(text, [masked for _, masked in _sentences(text)], records)))


def wording_risks(source, target, warnings=None):
    """Do not replace an exact quotation or discard a material qualifier."""
    if _QUOTATION.findall(source) != _QUOTATION.findall(target):
        yield "引号内的文字或作品名发生变化，请逐字核对原文并保留引文。"
    # Quotes, parallel clauses and lexical cancellation make general semantic
    # entailment impossible here. Hold clear paired changes for author review.
    warnings = semantic_warnings(source, target) if warnings is None else warnings
    delta = {w["category"]: w["after"] - w["before"] for w in warnings if w.get("kind") != "association"}
    reassigned = sorted({w["category"] for w in warnings if w.get("kind") == "association"})
    if reassigned:
        yield "拟改可能改变了" + "、".join(reassigned) + "，请作者逐项对照原论断后再处理。"
    causal = r"证实|验证了|证明|(?:直接|主要|根本|唯一)原因|造成|决定了|使得"

    if ((delta.get("相关关系", 0) < 0 or delta.get("不确定及待核实", 0) < 0) and
            (delta.get("因果关系", 0) > 0 or delta.get("确定性及强结论", 0) > 0
             or len(re.findall(causal, target)) > len(re.findall(causal, source)))):
        yield "拟稿可能把观察、相关或推测改成了因果或实证结论。请保留原判断，或由作者核实支持该判断的研究设计与证据。"
    for term in ("必要的", "至少", "至多", "不超过", "仅限于", "尚不能", "初步", "未必"):
        if source.count(term) > target.count(term):
            yield f"拟稿减少了“{term}”这一限定，请核实适用范围或保留原文。"


def _local_previews(pieces, masked, protect):
    """Read-only, sentence-local hints. Never construct a selectable target."""
    for n, (source, visible) in enumerate(zip(pieces, masked), 1):
        if (source != visible or not source.endswith("。")
                or list(_gaps(source, [visible], []))):
            continue
        # No cross-sentence context or assumption about an unresolved claim.
        target, reasons = _revise([source], [], "", n)
        if (target and target != source and reasons and facts(source, protect) == facts(target, protect)
                and not semantic_warnings(source, target) and not list(wording_risks(source, target))
                and not quantity_association_warnings(source, target)):
            yield dict(sentence=n, source=source, suggestion=target, reason="".join(reasons))


def propose(paragraphs, sections, *, evidence=(), protect=()):
    """Input positions are 1-based in the original non-table body, including headings."""
    records, figures = defaultdict(list), defaultdict(list)
    for entry in evidence:
        records[entry["paragraphId"]].append(entry)
    pieces, masked = {}, {}
    for index in sections:
        text = paragraphs[index-1]
        pieces[index], masked[index] = zip(*_sentences(text))
        for label in dict.fromkeys(_FIGURE.findall(text)):
            figures[label.replace(" ", "")].append(index)

    proposals = {}
    for index, section in sections.items():
        text = paragraphs[index-1]
        previous = pieces[index-1] if sections.get(index-1) == section else []
        following = pieces[index+1][0] if sections.get(index+1) == section else ""
        questions = list(dict.fromkeys(_gaps(text, masked[index], records[index])))
        revised, reasons = _revise(pieces[index], previous, following, index)
        if not questions and revised == text:
            continue
        checks = [f"请核对《{row['source']}》{row['locator']} 的摘录是否支持“{row['claim']}”。"
                  for row in records[index]]
        if _EFFECT.search(text) and _TEST.search(text):
            checks.append("请逐项核对统计结果对应的指标、比较对象及检验条件。邻近数值不能直接证明本段结论。")
        for label in dict.fromkeys(_FIGURE.findall(text)):
            related = [i for i in figures[label.replace(" ", "")] if i != index]
            if related:
                checks.append(f"第 {'、'.join(map(str, related))} 段也提及{label}，请核对图表与论断是否对应。")
        if previous and _TEST.search(previous[-1]) and _EFFECT.search(text):
            checks.append(f"同章第 {index-1} 段末有统计线索，请核对指标、样本和比较条件是否相同。")
        if following and _TEST.search(following) and _EFFECT.search(text):
            checks.append(f"同章第 {index+1} 段开头有统计线索，请核对是否支持本段判断。")
        if questions:
            reasons = ["当前论断需要作者补充或指明依据，暂时保留整段。"]
            checks.append("请把待核论断对应到具体的原始记录、数据表或文献位置。")
            revised = ""
        elif facts(text, protect) != facts(revised, protect) or semantic_warnings(text, revised):
            continue
        else:
            checks.append("核对研究对象、动作顺序、条件与结论力度，确认删去的内容没有独立含义。")
        proposals[index] = dict(replacementText=revised, reason="".join(reasons), checks=checks, questions=questions)
        if questions:
            previews = list(_local_previews(pieces[index], masked[index], protect))
            if previews:
                proposals[index]["previewOnly"] = previews
    return proposals
