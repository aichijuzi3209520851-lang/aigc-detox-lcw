"""Deterministic, inspectable writing-style rules, no learned weights or networking."""
import json
import math
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CONFIG=json.loads((ROOT/"configs/lcw_rules.json").read_text("utf8"))
CJK=re.compile(r"[一-鿿]")

def normalize_style(text):
    text = re.sub(r"\s+", " ", text).strip()
    if CJK.search(text):
        # One-for-one substitutions keep document offsets intact. Do not split 3.14 or e.g.
        text = re.sub(r"(?<=[一-鿿])\.|(?<=[0-9a-zA-Z%)％\]）”])\.(?=\s*(?:[一-鿿]|$))", "。", text)
        text = re.sub(
            r"(?<=[一-鿿])[,;:!?]|[,;:!?](?=\s*[一-鿿])",
            lambda m: m[0].translate(str.maketrans(",;:!?", "，；：！？")),
            text,
        )
    return text


def rule_score(trace):
    h = trace["hitCounts"]
    strength = (
        0.8 * h["template"]
        + 0.55 * h["generic"]
        + 0.65 * (h["goal"] + h["contribution"])
        + 0.25 * max(0, h["connector"] - 1)
        + 0.2 * max(0, h["dash"] - 1)
        + 0.9 * (h["uniform"] + h["uniformClause"])
    )
    return 1 - math.exp(-strength / (2.5 + 0.35 * len(trace["allMitigatingSignals"])))


def language_info(text):
    chars = len(re.sub(r"\s", "", text))
    han = len(CJK.findall(text))
    words = len(re.findall("[A-Za-z]+", text))
    language = "en" if not han else "mixed" if words >= 10 and words * 5 >= han / 3 else "zh"
    if language == "en":
        short = chars < CONFIG["min_en_chars"] and words < CONFIG["min_en_words"]
    else:
        short = chars < CONFIG["min_zh"]
    status = "insufficient_text" if short else "short" if chars <= CONFIG["short_zh"] else "normal"
    return dict(language=language, chars=chars, han=han, englishWords=words, lengthStatus=status)



def score_chunks(chunks):
    if not chunks:
        raise ValueError("未发现可分析正文，请检查文件格式、正文范围与文本长度")
    results=[]
    for c in chunks:
        trace=c["traceFeatures"]
        score=round(rule_score(trace),6)
        risk="high" if score>=CONFIG["high"] else "medium" if score>=CONFIG["medium"] else "low"
        reasons=trace["allRiskSignals"][:3]
        if not reasons:
            reasons=["未发现明显规则信号"]
        if language_info(c["text"])["lengthStatus"]=="insufficient_text":
            reasons.append("片段较短，证据有限")
        results.append(dict(chunkId=c["chunkId"],styleScore=score,risk=risk,signals=reasons,
                            reason="本地规则检查"))
    return results
