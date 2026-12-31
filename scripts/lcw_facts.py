"""Count occurrences rather than distinct labels; do not count citations as measurements."""

import re
from collections import Counter

CITATION_RE = re.compile(r"[\[［]\s*(\d+(?:\s*[,，、;；\-–—~～]\s*\d+)*)\s*[\]］]")
YEAR = r"(?:19|20)\d{2}[a-z]?"
AUTHOR = r"(?:[A-Z][A-Za-z'’-]+(?:\s+et\s+al\.?)?|[一-鿿]{2,4}(?:等)?)"
AUTHORS = AUTHOR + r"(?:\s*(?:&|and|和|、)\s*" + AUTHOR + r")*"
PAREN_RE = re.compile(
    r"[（(](" + AUTHORS + r"[,，\s]+" + YEAR + r"(?:[;；]\s*" + AUTHORS + r"[,，\s]+" + YEAR + r")*)[)）]"
)
NARRATIVE_RE = re.compile(r"(" + AUTHOR + r")\s*[（(](" + YEAR + r")[）)]")
NUMBER = r"(?<![\d.])[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?"
NUMBER_RE = re.compile(NUMBER)
# Match the number *together* with a recognized unit. This is a conservative
# audit, not a unit converter: rewriting 1000 mg as 1 g still requires review.
_COUNTERS = "套 台 位 名 组 例 份 次 批 项 所 个 种 班 年 天 小时".split()
_UNITS = ("百分点 微克 毫克 千克 公斤 克 千米 公里 厘米 毫米 微米 纳米 米 毫秒 微秒 分钟 秒 "
          "千赫兹 兆赫兹 吉赫兹 赫兹 摄氏度 % ％ ‰ °C ℃ kg mg µg μg ug g km cm mm µm μm nm m "
          "GHz MHz kHz Hz dBm dB mV kV V mA µA μA A mW kW W ms µs μs ns s "
          "kPa MPa Pa mL µL μL L Mbps Gbps KB MB GB km² m² m³ mg/L m/s").split() + _COUNTERS
CN_QUANTITY_RE = re.compile(
    r"(?<![零〇一二两三四五六七八九十百千万亿])([零〇一二两三四五六七八九十百千万亿]{1,16})\s*("
    + "|".join(_COUNTERS + ["分钟", "秒", "毫秒", "毫克", "千克", "厘米", "毫米", "米", "克"]) + ")")
QUANTITY_RE = re.compile("(" + NUMBER + r")\s*(" +
                         "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True)) +
                         r")(?![A-Za-zµμ])")


def normalized_number(value):
    return value.replace(",", "").replace("−", "-")


def _quantity(number, unit):
    return normalized_number(number) + unit.replace("％", "%").replace("℃", "°C").replace("μ", "µ")


def _measurements(text):
    # In 图7所示 the numeral is audited separately. Keep 7所示范学校.
    for m in QUANTITY_RE.finditer(text):
        if (m[2] == "所" and re.search(r"[图表]\s*(?:\d+[.－-])*$", text[max(0, m.start()-28):m.start()])
                and re.match(r"\s*所(?:示(?!范)|列|载|呈现|展示|给出)", text[m.end(1):m.end()+8])):
            continue
        yield m


MODEL_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:Qwen|Llama|LLaMA|Mistral|Kimi|ChatGLM|DeepSeek|GLM|Claude|Gemini|BERT|GPT|"
    r"ResNet|U-?Net|Transformer|XGBoost|SVM|LSTM|ViT|CNN|RNN|GRU|YOLO|MFCC|CQT|LoRA|"
    r"(?:[A-Z][a-z]*){2,}[A-Z][a-z]*|[A-Z]{3,})"
    r"(?:-?\d+(?:\.\d+)*)?(?:-[a-zA-Z0-9]+(?:\.\d+)*)*(?![A-Za-z0-9])"
)


def facts(text, protect=()):
    citations = Counter()

    def numbered(m):
        for item in re.split("[,，、;；]", m[1]):
            values = [int(n) for n in re.findall(r"\d+", item)]
            if len(values) == 2 and values[0] <= values[1] <= values[0] + 1000:
                citations.update(f"[{i}]" for i in range(values[0], values[1] + 1))
            else:
                citations[f"[{item.strip()}]"] += 1
        return " "

    def author_year(m):
        body = "".join(m.groups())
        for part in re.split("[;；]", body):
            citations[re.sub(r"[\s,，.]", "", part)] += 1
        return " "

    body = CITATION_RE.sub(numbered, text)
    body = PAREN_RE.sub(author_year, body)
    body = NARRATIVE_RE.sub(author_year, body)
    numbers = Counter(normalized_number(n) for n in NUMBER_RE.findall(body))
    quantities = Counter(_quantity(*m.groups()) for m in _measurements(body))
    quantities.update(n + u for n, u in CN_QUANTITY_RE.findall(body))
    models = Counter(MODEL_RE.findall(body))
    for term in set(protect):
        if term and term in text:
            models[term] = text.count(term)
    return {"citations": citations, "numbers": numbers, "models": models, "quantities": quantities}


def difference(before, after, protect=()):
    old, new = facts(before, protect), facts(after, protect)
    diff = {}
    for name in old:
        diff["lost" + name.title()] = sorted((old[name] - new[name]).elements())
        diff["added" + name.title()] = sorted((new[name] - old[name]).elements())
        singular = "Quantity" if name == "quantities" else name.title()[:-1]
        diff["lost" + singular + "Count"] = len(diff["lost" + name.title()])
    return diff


# Keep decimal numbers, thousands groups and list items in one clause. The
# semantic checks use the same boundary so their clause numbers agree.
CLAUSE_BOUNDARY = re.compile(r"[，。；！？;!?\n]|[,.](?!\d)")


def _parallel_quantities(clause):
    """Slots under a stable 'respectively' cue. Never infer the subject names."""
    if "分别" not in clause:
        return []
    matches = list(_measurements(clause))
    if len(matches) != 2:
        return []
    first, second = matches
    prefix = re.sub(r"\s+", "", clause[:first.start()])
    join = clause[first.end():second.start()].strip()
    if not re.search(r"(?<=.)分别(?:为|是|达到|约为|测得|为约|为：|为:)?$", prefix):
        return []
    if join not in ("和", "与", "及", "、"):
        return []
    suffix = re.sub(r"\s+", "", clause[second.end():])
    return [((prefix, suffix, slot), _quantity(*match.groups()))
            for slot, match in enumerate(matches, 1)]


def _quantity_contexts(text):
    body = NARRATIVE_RE.sub(" ", PAREN_RE.sub(" ", CITATION_RE.sub(" ", text)))
    found = {}
    for ordinal, clause in enumerate(CLAUSE_BOUNDARY.split(body), 1):
        parallel = _parallel_quantities(clause)
        if parallel:
            for key, value in parallel:
                found.setdefault(key, []).append((ordinal, value))
            continue
        # An enumeration may also consist of separate subject/value pairs.
        for item in clause.split("、"):
            matches = list(_measurements(item))
            if len(matches) != 1:
                continue
            m = matches[0]
            prefix = re.sub(r"\s+", "", item[:m.start()])
            suffix = re.sub(r"\s+", "", item[m.end():])
            if len(prefix) < 2 or not any(c.isalpha() for c in prefix):
                continue
            found.setdefault((prefix, suffix), []).append((ordinal, _quantity(*m.groups())))
    return {k: v[0] for k, v in found.items() if len(v) == 1}


def quantity_association_warnings(before, after):
    if before == after:
        return []
    old, new = _quantity_contexts(before), _quantity_contexts(after)
    # Only flag a redistribution among stable contexts when the same quantities
    # are retained within those contexts; ordinary changed values are handled
    # by the existing occurrence audit.
    changed = [k for k in old if k in new and old[k][1] != new[k][1]]
    if len(changed) < 2 or Counter(old[k][1] for k in changed) != Counter(new[k][1] for k in changed):
        return []
    return [{"beforeClause": old[k][0], "afterClause": new[k][0],
             "beforeQuantity": old[k][1], "afterQuantity": new[k][1],
             **({"beforeSlot": k[2], "afterSlot": k[2]} if len(k) == 3 else {})}
            for k in changed]
