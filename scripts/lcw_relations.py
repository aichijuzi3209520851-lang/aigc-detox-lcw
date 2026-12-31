"""Local edits of explicit relationships. Do not infer subjects from word proximity."""
import re

# Offsets are in the original sentence. Only edit a top-level boundary, never
# punctuation in a paper title, reported speech, an equation or a reference.
_OPEN = dict(zip("（(［[【“‘「『《", "）)］]】”’」』》"))
_BOUND = re.compile(
    r"如果|尽管|由于|因为|假设|除非|只有|是否|能否|若|只要|倘|一旦|尚未|未能|难以确定|"
    r"无法确认|据称|曾指出|有人认为|例如|举例|以便|为了|当[^，]*时|在[^，]*情况下")
_FIG = r"[图表]\s*\d+(?:[.－-]\d+)*"
_REPORT = re.compile(
    rf"^(?:由|根据|通过|从)(?P<label>{_FIG})(?:中|中的数据|的数据|的结果|所示|所列数据)?"
    r"(?:可以|可|能够|能)(?:清楚地?|直观地?|明显地?)?(?:看出|得出|发现|知道|知)，")
_DOUBLE = re.compile(
    rf"^如(?P<label>{_FIG})\s*所示，从(?P<aspect>[^。，；]{{2,16}}?)(?:来看|看)，")
_MEASURE = re.compile(r"分别为|分别是|为\s*[+−-]?\d|高于|低于|大于|小于|占比|达到|超过|升至|降至|呈.{0,10}趋势")
_INFER = re.compile(r"证明|因此|说明|导致|可能|推断|应该|表明|引起|原因|由于|影响了|可见|不能|必须|认为")
_METRIC = r"(?:平均|最高|最低|净|总|单位|相对)?(?:效率|速度|时间|质量|比例|浓度|数量|产量|强度|载荷|得分|成本|收益|温度|含量|误差|指数|系数|水平|增长率|利用率|响应时间)"
_SIGNIFICANCE = re.compile(
    r"^(?P<a>[一-鿿A-Za-z]{2,18})以(?P<x>\d+(?:\.\d+)?[%％])的显著(?:性)?水平通过检验，"
    r"(?P<b>[一-鿿A-Za-z]{2,18})以(?P<y>\d+(?:\.\d+)?[%％])的显著(?:性)?水平通过检验(?P<rest>[，。].*)$")
_VALUES = re.compile(
    r"^(?P<a>[A-Za-z一-鿿]{1,18})的(?P<m>[一-鿿]{2,10})为(?P<x>\s*[-+]?\d+(?:\.\d+)?\s*(?P<u>[%％℃]|[a-zA-Z]{1,5}|[分秒米克元人次]))，"
    r"(?P<b>[A-Za-z一-鿿]{1,18})的(?P=m)为(?P<y>\s*[-+]?\d+(?:\.\d+)?\s*(?P=u))(?P<rest>[，。].*)$")
_LIMITED = re.compile(r"不|未|可能|仅|约|或|无|也|则|均|都|共|分别|其中|而|但|只|各|[和与及]|若|从|通过|当|总体上")
_REPEATED = re.compile(
    r"(?P<topic>因素|问题|指标|原因|措施|特征|变量|项目|参数)(?P<scope>主要)?包括了?"
    r"(?P<items>[^，。；：]{2,64}、[^，。；：]{2,64})等(?P=topic)(?=[，。；])")
# An explicit grammatical subject prevents widening a prior negation.
_PARALLEL_HEAD = re.compile(r"^(?:本文|本研究|研究团队|课题组|现有研究|既有研究|该研究|该模型|该方法|本次调查)$")
_SCOPE = re.compile(r"如果|即使|尽管|虽然|以便|因为|由于|只有|除非|若|只要|当|条件下|相反|并非|而非|不是|无论|假如|假设|或许|可能|至少|至多|以外|据称|声称|表示|提到|指出|认为|建议|本应|似乎")
_PARALLEL = re.compile(
    r"对(?P<a>[^，。；、：]{2,18})关注不够，对(?P<b>[^，。；、：]{2,18})关注不够(?=(?:[［\[].+?[］\]])?。$)")


def _surface(sentence):
    stack, out = [], []
    for char in sentence:
        if char in _OPEN:
            stack.append(_OPEN[char])
        elif char in _OPEN.values():
            if not stack or stack.pop() != char:
                return ""
            out.append("\0")
            continue
        out.append("\0" if stack else char)
    return "" if stack else "".join(out)


def _aligned(sentence, reasons):
    for pattern in (_SIGNIFICANCE, _VALUES):
        pair = pattern.fullmatch(sentence)
        if not pair or pair["a"] == pair["b"] or _LIMITED.search(pair["a"]+pair["b"]):
            continue
        if pattern is _VALUES and (not re.fullmatch(_METRIC, pair["m"]) or len(sentence) < 46):
            continue
        names = pair["a"] + "和" + pair["b"]
        values = pair["x"] + "和" + pair["y"]
        reasons.append(f"按原序并列“{pair['a']}”和“{pair['b']}”，请核对{pair['x']}、{pair['y']}的对应关系。")
        if pattern is _SIGNIFICANCE:
            return names + "分别在" + values + "的显著性水平上通过检验" + pair["rest"]
        return names + "的" + pair["m"] + "分别为" + values + pair["rest"]
    return sentence


def _separate(sentence, surface, reasons):
    if len(sentence) < 62 or _BOUND.search(surface) or "：" in surface:
        return sentence
    # A new, named subject follows a complete description or an observation.
    for cut in re.finditer(r"，(?=(?:这些|上述|这类|此类|这种)(?:方法|研究|算法|模型|措施|结果|数据|现象|差异|变化|特征|指标|因素|问题|地区|区域))", surface):
        left, right = surface[:cut.start()], surface[cut.end():]
        if len(left) < 24 or len(right) < 20 or re.search(r"在.+(?:后|前|时|中|下)$|不仅|不但|而且|虽然|指出|认为", left):
            continue
        if not re.search(r"包括|主要是|分为|采用了|主要有|表现为|分别为|高于|低于|达到|占比|主要基于|呈现", left):
            continue
        if not re.match(r".{2,4}(?:虽然|在|具有|仍|反映|表明|显示|主要|可|存在|均|都|对|有|还|也|的)", right):
            continue
        reasons.append("前文已交代对象或结果，另起一句讨论其表现、局限或解释。")
        sentence = sentence[:cut.start()] + "。" + sentence[cut.end():]
        break
    # Keep the lead-in attached to the list, without altering the references.
    label = re.search(r"(?:局限性日益凸显|存在以下(?:问题|不足)|体现在以下方面|主要有以下几点|主要表现为)，(?=一方面，|一是)", surface)
    if label and re.search(r"[，；](?:另一方面，|二是)", surface[label.end():]):
        reasons.append("把问题总述与下文分项说明的界限标清。")
        sentence = sentence[:label.end()-1] + "：" + sentence[label.end():]
    return sentence


def _figure(sentence, prior, reasons):
    double = _DOUBLE.match(sentence)
    labels = {re.sub(r"\s", "", x) for x in re.findall(_FIG + r"(?![\dA-Za-z.－\-(（])", prior)}
    if (double and re.sub(r"\s", "", double["label"]) in labels
            and not _SCOPE.search(prior) and re.search(r"展示|显示|给出|列出|反映", prior)):
        tail = sentence[double.end():]
        # Keep the perspective unless the same information is explicit nearby.
        aspect = double["aspect"]
        if (len(tail) >= 24 and aspect in prior and aspect in tail
                and _MEASURE.search(tail) and not _INFER.search(tail)):
            reasons.append("前句已介绍同一图表，去掉重复的观察角度，保留图号与原文趋势。")
            return double["label"] + "显示，" + tail
    intro = _REPORT.match(sentence)
    if intro:
        body = sentence[intro.end():]
        if (len(body) >= 34 and _MEASURE.search(body) and not _INFER.search(body)
                and not _BOUND.search(body) and not re.search(r"我们|作者|笔者|初步|似乎|推测|值得|建议", body)
                and re.search(r"[，；]", body) and re.search(r"\d", body)):
            reasons.append(f"直接以{intro['label']}引出具体观测值，保留各对象、数值与限定。")
            return intro["label"] + "显示，" + body
    return sentence


def clarify_relations(sentence, prior, reasons):
    """Edit only a complete relationship, keeping unsupported claims separate."""
    if not sentence.endswith("。"):
        return sentence
    surface = _surface(sentence)
    if not surface:
        return sentence
    # A conditional or attributed observation must not become a direct claim.
    if any(c in sentence for c in (*"“”‘’「」『』《》〈〉【】（）()", chr(34), chr(39))):
        return sentence
    if _BOUND.search(surface) or _SCOPE.search(surface):
        return sentence
    divided = _separate(sentence, surface, reasons)
    if divided != sentence:
        return divided
    paired = _aligned(sentence, reasons)
    if paired != sentence:
        return paired
    figure = _figure(sentence, prior, reasons)
    if figure != sentence:
        return figure
    repeated = _REPEATED.search(sentence)
    if repeated and repeated[0] in surface and not _BOUND.search(surface[:repeated.start()]):
        reasons.append("列举前后重复中心词，保留“等”以及原有列举范围。")
        sentence = sentence[:repeated.start()] + repeated["topic"] + (repeated["scope"] or "") + "包括" + repeated["items"] + "等" + sentence[repeated.end():]
        return sentence
    parallel = _PARALLEL.search(sentence)
    if (parallel and _PARALLEL_HEAD.fullmatch(sentence[:parallel.start()]) and parallel[0] in surface
            and not _LIMITED.search(parallel["a"] + parallel["b"])):
        reasons.append("同一来源评价两个对象，合并重复的评价谓语，保留引文和评价范围。")
        return sentence[:parallel.start()] + "对" + parallel["a"] + "和" + parallel["b"] + "的关注不够" + sentence[parallel.end():]
    return sentence
