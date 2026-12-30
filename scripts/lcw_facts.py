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
_UNITS = ("百分点 微克 毫克 千克 公斤 克 千米 公里 厘米 毫米 微米 纳米 米 毫秒 微秒 分钟 秒 "
          "千赫兹 兆赫兹 吉赫兹 赫兹 摄氏度 % ％ ‰ °C ℃ kg mg µg μg ug g km cm mm µm μm nm m "
          "GHz MHz kHz Hz dBm dB mV kV V mA µA μA A mW kW W ms µs μs ns s "
          "kPa MPa Pa mL µL μL L Mbps Gbps KB MB GB").split()
QUANTITY_RE = re.compile("(" + NUMBER + r")\s*(" +
                         "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True)) +
                         r")(?![A-Za-zµμ])")
def normalized_number(value):
    return value.replace(",", "").replace("−", "-")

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
    quantities = Counter(normalized_number(n) + u.replace("％", "%").replace("℃", "°C").replace("μ", "µ")
                         for n, u in QUANTITY_RE.findall(body))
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


# Match only stable, unique clause contexts containing one recognized quantity.
# Counts alone cannot distinguish a swap. This intentionally avoids guessing
# subjects, resolving pronouns, or asserting semantic equivalence.
_CLAUSE_RE = re.compile(r"[，。；！？、;!?]|\.(?!\d)|,(?!\d)|\n")


def quantity_association_warnings(before, after):
    if before == after:
        return []
    def contexts(text):
        body = NARRATIVE_RE.sub(" ", PAREN_RE.sub(" ", CITATION_RE.sub(" ", text)))
        found = {}
        for ordinal, clause in enumerate(_CLAUSE_RE.split(body), 1):
            matches = list(QUANTITY_RE.finditer(clause))
            if len(matches) != 1:
                continue
            m = matches[0]
            prefix = re.sub(r"\s+", "", clause[:m.start()])
            suffix = re.sub(r"\s+", "", clause[m.end():])
            if len(prefix) < 2 or not any(c.isalpha() for c in prefix):
                continue
            anchor = (prefix, suffix)
            quantity = normalized_number(m[1]) + m[2].replace("％", "%").replace("℃", "°C").replace("μ", "µ")
            found.setdefault(anchor, []).append((ordinal, quantity))
        return {k: v[0] for k, v in found.items() if len(v) == 1}

    old, new = contexts(before), contexts(after)
    shared = old.keys() & new.keys()
    # Only flag a redistribution among stable contexts when the same quantities
    # are retained within those contexts; ordinary changed values are handled
    # by the existing occurrence audit.
    changed = sorted((k for k in shared if old[k][1] != new[k][1]), key=lambda k: old[k][0])
    if len(changed) < 2 or Counter(old[k][1] for k in changed) != Counter(new[k][1] for k in changed):
        return []
    return [{"beforeClause": old[k][0], "afterClause": new[k][0],
             "beforeQuantity": old[k][1], "afterQuantity": new[k][1]} for k in changed]
