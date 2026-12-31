#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""橘子中文写作自检 | local, read-only rule-based writing review.
Derived scanner includes MIT-licensed code; see LICENSE and NOTICE.
Only the explicitly selected document is opened for analysis.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Literal


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from lcw_scoring import CONFIG, language_info, normalize_style, score_chunks
from lcw_strategy import recommend, LABELS, VERSION as STRATEGY_VERSION

from lcw_document import (
    DocumentSnapshot, count_chars, ensure_local_path, extract_docx, read_docx_text,
    iter_body_paragraph_elements, paragraph_element_text, paragraph_units, w_tag,
    W_NS, MC_FALLBACK, owning_paragraph,
)
from lcw_html import (
    DETECTION_SCOPE, REPORT_NOTICE, REPORT_PRIVACY, local_html, percent,
    section_name, report_reason,
)

SectionType = Literal[
    "abstract",
    "keywords",
    "chapter_title",
    "body",
    "conclusion",
    "references",
    "other",
]
Importance = Literal["high", "medium", "low"]
Sensitivity = Literal["high", "medium", "low"]


MAX_CHARS_PER_CHUNK = CONFIG['max_chars']
REPORT_FRAGMENT_MIN_CHARS = CONFIG['min_fragment']
USE_NOTICE = ("本工具仅在本机检查写作风格，提示可能需要复核的部分；不是作者身份鉴定，"
              "低分不证明人工写作，高分不证明 AI 写作；不认定学术不端，不担保检测、学业或其他结果。"
              "请阅读全文、核对事实，并由你自己修改；本次检测不会修改原稿；工具不会自动代写文章。另存编辑仅执行你明确批准的具体修改。")
PRIVACY_NOTICE = ("默认检测不上传文稿、不向维护者发送数据、无遥测。"
                  "报告含原文，请保存在本地；第三方 Agent、浏览器、系统同步及云盘行为不受本工具控制。")
VERSION = "1.0.0-public-rc10-dev1"


TEMPLATE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("首先其次最后模板", re.compile(r"首先[\s\S]{0,120}其次[\s\S]{0,120}(?:最后|最终)")),
    ("一是二是三是罗列", re.compile(r"一是[\s\S]{0,120}二是[\s\S]{0,120}三是")),
    ("此外同时另外堆叠", re.compile(r"此外[\s\S]{0,120}同时[\s\S]{0,120}另外")),
    ("一方面另一方面对称句", re.compile(r"一方面[\s\S]{0,120}另一方面")),
    ("不仅而且对称句", re.compile(r"不仅[\s\S]{0,120}(?:而且|更|还|也)")),
    ("综上所述", re.compile(r"综上所述")),
    ("总而言之类收束", re.compile(r"总而言之|总的来说|综合来看|简而言之")),
    ("由此可见", re.compile(r"由此可见")),
    ("值得注意的是", re.compile(r"值得(?:注意|一提|关注)的是|需要指出的是|不难发现")),
    ("不可否认", re.compile(r"不可否认")),
    ("毋庸置疑", re.compile(r"毋庸置疑")),
    ("显而易见", re.compile(r"显而易见")),
    ("众所周知", re.compile(r"众所周知")),
    ("不言而喻", re.compile(r"不言而喻")),
    ("随着发展开头", re.compile(r"随着.{0,24}?的?(?:快速|飞速|迅猛|迅速|不断|持续|蓬勃)发展")),
    ("背景浪潮套语", re.compile(r"在.{0,20}?(?:大背景|背景|浪潮|时代)下")),
    # English academic prose
    ("In conclusion/summary", re.compile(r"\b(?:in conclusion|in summary|to sum up|all in all)\b", re.I)),
    ("It is worth noting", re.compile(r"\bit is (?:worth noting|important to note|noteworthy) that\b", re.I)),
    ("not only…but also", re.compile(r"\bnot only\b[\s\S]{0,120}\bbut also\b", re.I)),
    ("Firstly/Secondly/Finally", re.compile(r"\bfirst(?:ly)?,[\s\S]{0,240}\bsecond(?:ly)?,[\s\S]{0,240}\b(?:finally|lastly|third(?:ly)?),", re.I)),
    ("In today's… opener", re.compile(r"\bin (?:today's|the modern|an era of|the rapidly evolving|the ever-evolving)\b", re.I)),
]

CONNECTORS = (
    "因此",
    "然而",
    "同时",
    "此外",
    "另外",
    "由此可见",
    "综上",
    "进一步",
    "相较之下",
    "具体而言",
    "首先",
    "其次",
    "最后",
    "一方面",
    "另一方面",
)

EN_CONNECTOR_RE = re.compile(
    r"\b(?:moreover|furthermore|additionally|in addition|however|therefore|consequently|thus|hence|"
    r"nevertheless|notably|importantly|overall|specifically)\b",
    re.I,
)

GENERIC_CLAIM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("重要意义套话", re.compile(r"(?:具有|具备).{0,12}(?:重要|重大).{0,12}(?:意义|价值)")),
    ("广阔前景套话", re.compile(r"(?:广阔|良好).{0,8}(?:应用)?前景|前景(?:十分|非常)?广阔")),
    ("理论实践价值套话", re.compile(r"理论价值.{0,12}现实意义|现实意义.{0,12}理论价值")),
    ("高效可靠可信泛化目标", re.compile(r"(?:高效|可靠|可信|智能化|实用化).{0,18}(?:系统|框架|方案)")),
    ("深入全面研究", re.compile(r"(?:深入|全面).{0,8}研究")),
    ("一系列问题挑战", re.compile(r"一系列.{0,8}(?:问题|挑战)")),
    ("赋能助力流行语", re.compile(r"赋能|助力|深度融合|全方位|多维度|新范式|新路径|新思路")),
    ("关键作用套话", re.compile(r"发挥(?:着)?.{0,6}(?:重要|关键|不可替代|积极)(?:的)?作用|至关重要|举足轻重")),
    ("支撑基础套话", re.compile(r"(?:提供|奠定)(?:了)?.{0,6}(?:有力|坚实|重要)(?:的)?(?:支撑|基础|保障)")),
    ("日益凸显套话", re.compile(r"日益(?:增长|突出|凸显|重要|广泛|迫切)|愈发(?:重要|突出)")),
    # English LLM-flavoured vocabulary; each hit is weak evidence only
    (
        "LLM 高频词",
        re.compile(
            r"\b(?:delve[sd]?|delving|tapestry|testament to|pivotal|underscor(?:e|es|ed|ing)|showcas(?:e|es|ed|ing)|"
            r"intricate|multifaceted|realm|seamless(?:ly)?|cutting-edge|ever-evolving|paving the way|"
            r"shed(?:s|ding)? light on|navigat(?:e|es|ing) the complexities|game[- ]changer)\b",
            re.I,
        ),
    ),
    ("crucial role", re.compile(r"\bplay(?:s|ing)? an? (?:crucial|pivotal|vital|key|significant|important) role\b", re.I)),
    ("significant implications", re.compile(r"\b(?:significant|profound|far-reaching) (?:implications|potential)\b|\bbroad (?:application )?prospects\b", re.I)),
]

METHOD_NAME_RE = re.compile(
    r"\b(?:CNN|RNN|LSTM|GRU|Transformer|BERT|GPT-?\d*|ResNet-?\d*|U-?Net|YOLO\w*|ViT|Grad-CAM|XGBoost|SVM|CQT|MFCC|"
    r"BSCQT|DCAM|DCAMNet|AB-CQT|DFAM|DFAMNet)\b"
    # generic CamelCase / acronym model names with >=3 chars, e.g. BiLSTM, EfficientNet-B0, LoRA
    r"|\b(?=[A-Za-z0-9-]{3,}\b)[A-Z][A-Za-z]*[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)?\b"
)

EVIDENCE_MARKER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("引用编号", re.compile(r"\[\d+(?:\s*[-–,，、]\s*\d+)*\]|\([A-Z][A-Za-z-]+(?: et al\.)?,? \d{4}[a-z]?\)")),
    (
        "实验指标",
        re.compile(
            r"\d+(?:\.\d+)?\s*(?:%|％|G\s*FLOPs?|FLOPs?|MB|GB|ms|s|Hz|kHz|MHz|dB|mAP|AUC|F1|BLEU|ROUGE|mIoU|PSNR|SSIM)(?![A-Za-z])",
            re.I,
        ),
    ),
    ("统计量", re.compile(r"\bp\s*[<=>≤]\s*0?\.\d+|±|95\s*%\s*CI|\bn\s*=\s*\d+|标准差|置信区间")),
    ("模型或方法名", METHOD_NAME_RE),
    (
        "实验结果表述",
        re.compile(r"实验结果(?:表明|显示|验证)|准确率|召回率|计算复杂度|消融|对比实验|数据集|\b(?:ablation|baseline|dataset|benchmark)s?\b", re.I),
    ),
    (
        "限定或取舍",
        re.compile(
            r"在.{0,18}(?:条件|场景|约束|限制)下|针对.{0,24}(?:问题|场景|任务)|本文(?:聚焦|采用|选取|限定)"
            r"|\b(?:under the (?:condition|assumption)|limited to|we (?:restrict|focus on|chose|choose|adopt))\b",
            re.I,
        ),
    ),
]


@dataclass
class TraceFeatures:
    riskSignals: list[str]
    mitigatingSignals: list[str]
    templatePhrases: list[str]
    connectorCount: int
    connectorDensity: float
    sentenceCount: int
    sentenceLengthVariance: float | None
    sentenceLengthCV: float | None
    uniformSentenceRhythm: bool
    genericClaimCount: int
    evidenceMarkers: list[str]
    # Clause-level fallback. The sentence-level check needs >= 4 sentences, but Chinese
    # academic paragraphs frequently contain only 2-3 。-terminated sentences, so that
    # check never even runs on them. This field covers exactly that blind spot and is
    # reported under its own label so the user can tell which layer fired.
    uniformClauseRhythm: bool = False
    clauseCount: int = 0
    clauseCV: float | None = None
    sentenceMean: float | None = None
    sentenceStd: float | None = None
    allRiskSignals: list[str] = field(default_factory=list)
    allMitigatingSignals: list[str] = field(default_factory=list)
    hitCounts: dict[str, int] = field(default_factory=dict)
    riskHitCount: int = 0


@dataclass
class Chunk:
    chunkId: str
    sectionType: SectionType
    sectionTitle: str | None
    text: str
    charCount: int
    importance: Importance
    traceFeatures: TraceFeatures
    paragraphId: int = 0
    start: int = 0
    end: int = 0


@dataclass
class Result:
    chunkId: str
    sensitivity: Sensitivity
    styleScore: float
    reason: str
    signals: list[str]


def unique_limited(values: Iterable[str], limit: int = 8) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        item = str(value).strip()
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def normalize_paragraphs(text: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", line).strip()
        for line in re.split(r"\n+", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
        if re.sub(r"\s+", " ", line).strip()
    ]


SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|(?<=[.])\s+(?=[A-Z0-9\"“(\[])")


def join_sentences(left: str, right: str) -> str:
    """Re-join split sentences: CJK needs no separator, Latin text needs the space back."""
    if not left:
        return right
    if re.search(r"[A-Za-z0-9.,;:!?)\]\"”]$", left) and re.match(r"[A-Za-z0-9\"“(\[]", right):
        return f"{left} {right}"
    return f"{left}{right}"


def split_sentences(text: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", item).strip()
        for item in SENTENCE_SPLIT_RE.split(text or "")
        if count_chars(item) > 5
    ]


def pattern_count(text: str, pattern: re.Pattern[str]) -> int:
    return len(pattern.findall(text or ""))


CLAUSE_SPLIT_RE = re.compile(r"[^，、；。：！？,;:!?]+")


def split_clauses(text: str) -> list[str]:
    """Split Chinese/English prose into clauses on , 、 ; 。 ： as well as ASCII equivalents.

    Sentence-level statistics are starved on Chinese academic prose because a whole
    paragraph often carries only 2-3 full stops. Clauses give a usable sample.
    """
    return [
        re.sub(r"\s+", " ", item).strip()
        for item in CLAUSE_SPLIT_RE.findall(text or "")
        if count_chars(item) >= 2
    ]


def clause_rhythm_features(text: str) -> tuple[bool, float | None, int]:
    """Clause-level rhythm for paragraphs the sentence-level check cannot see.

    Returns (uniform, clause_cv, clause_count). Emits True only when the
    sentence-level check is blind (2-3 sentences) AND the clause lengths are
    tightly clustered. Chinese-only: CJK prose is where the blind spot lives, and
    char-counted English clauses have an entirely different scale.
    """
    normalized = re.sub(r"\s+", " ", text or "").strip()
    sentences = split_sentences(normalized)
    clause_count_check = len(split_clauses(normalized))
    if not 2 <= len(sentences) <= 3:
        return False, None, clause_count_check
    if count_chars(normalized) < 150:
        return False, None, clause_count_check
    cjk = len(re.findall(r"[\u4e00-\u9fff]", normalized))
    if cjk < len(re.findall(r"[A-Za-z]", normalized)):
        return False, None, clause_count_check
    lengths = [count_chars(clause) for clause in split_clauses(normalized)]
    if len(lengths) < 8:
        return False, None, len(lengths)
    avg = sum(lengths) / len(lengths)
    if not avg:
        return False, None, len(lengths)
    variance = sum((length - avg) ** 2 for length in lengths) / len(lengths)
    clause_cv = math.sqrt(variance) / avg
    return clause_cv < 0.45, clause_cv, len(lengths)


def scan_trace_features(text: str) -> TraceFeatures:
    normalized = normalize_style(text)
    sentences = split_sentences(normalized)
    sentence_lengths = [count_chars(sentence) for sentence in sentences]
    variance: float | None = None
    cv: float | None = None
    if sentence_lengths:
        avg = sum(sentence_lengths) / len(sentence_lengths)
        variance = sum((length - avg) ** 2 for length in sentence_lengths) / len(sentence_lengths)
        cv = math.sqrt(variance) / avg if avg else None
    # Coefficient of variation instead of raw variance so the same rule works for Chinese
    # (short sentences) and English (long sentences counted in letters).
    uniform = len(sentences) >= 4 and cv is not None and cv < 0.3
    uniform_clause, clause_cv, clause_count = clause_rhythm_features(normalized)

    template_counts = {label: n for label, pattern in TEMPLATE_PATTERNS
                       if (n := pattern_count(normalized, pattern))}
    template_phrases = list(template_counts)
    connector_count = sum(normalized.count(connector) for connector in CONNECTORS) + pattern_count(normalized, EN_CONNECTOR_RE)
    connector_density = round(connector_count / len(sentences), 3) if sentences else 0.0
    # Chinese "——" pairs and English em dashes used as clause glue.
    dash_count = normalized.count("——") + len(re.findall(r"(?<!—)—(?!—)", normalized))

    generic_labels: list[str] = []
    generic_count = 0
    for label, pattern in GENERIC_CLAIM_PATTERNS:
        count = pattern_count(normalized, pattern)
        if count:
            generic_count += count
            generic_labels.append(label)

    evidence_markers = unique_limited(
        label for label, pattern in EVIDENCE_MARKER_PATTERNS if pattern.search(normalized)
    )
    method_names = {match.group(0) for match in METHOD_NAME_RE.finditer(normalized)}

    risk_signals = [
        *(f"模板表达:{label}" for label in template_phrases),
        "句式节奏过于均匀" if uniform else "",
        "小句节奏过于均匀" if uniform_clause else "",
        "连接词密集" if connector_density >= 0.45 and connector_count >= 3 else "",
        "破折号偏多" if dash_count >= 2 else "",
        f"泛化套话:{'/'.join(unique_limited(generic_labels, 3))}" if generic_count else "",
        "贡献罗列结构"
        if re.search(
            r"主要研究工作如下|具体研究内容如下|本文(?:提出|构建|设计).{0,80}(?:方法|框架).{0,80}(?:实验结果|结果表明)"
            r"|\b(?:our|the main) contributions (?:are|of this (?:paper|work))\b",
            normalized,
            re.I,
        )
        else "",
        "目标表述泛化" if re.search(r"(?:旨在|力求|致力于).{0,40}(?:高效|可靠|可信|智能化|实用化)", normalized) else "",
    ]

    mitigating = [
        *(f"具体证据:{label}" for label in evidence_markers),
        "领域方法细节" if len(method_names) >= 2 else "",
        "定量结果支撑"
        if re.search(r"\d+(?:\.\d+)?\s*[%％]", normalized)
        and re.search(r"准确率|提升|降低|复杂度|FLOPs?|\b(?:improv|reduc|outperform|accuracy)", normalized, re.I)
        else "",
        "限制条件说明"
        if re.search(r"(?:但|然而|不过).{0,40}(?:限制|不足|难以|约束|挑战)", normalized)
        or re.search(r"\b(?:however|but|although)\b.{0,80}\b(?:limit(?:ation|ed|s)?|cannot|fails?|constraints?|drawbacks?)\b", normalized, re.I)
        else "",
    ]

    hits = {
        "template": sum(template_counts.values()), "connector": connector_count,
        "dash": dash_count, "generic": generic_count,
        "uniform": int(uniform), "uniformClause": int(uniform_clause),
        "contribution": len(re.findall(
            r"主要研究工作如下|具体研究内容如下|本文(?:提出|构建|设计).{0,80}(?:方法|框架).{0,80}(?:实验结果|结果表明)"
            r"|\b(?:our|the main) contributions (?:are|of this (?:paper|work))\b", normalized, re.I)),
        "goal": len(re.findall(r"(?:旨在|力求|致力于).{0,40}(?:高效|可靠|可信|智能化|实用化)", normalized)),
    }
    active = sum(hits.values()) - (connector_count if not (connector_density >= 0.45 and connector_count >= 3) else 0)
    if dash_count < 2:
        active -= dash_count
    features = TraceFeatures(
        riskSignals=unique_limited(risk_signals),
        mitigatingSignals=unique_limited(mitigating),
        templatePhrases=unique_limited(template_phrases),
        connectorCount=connector_count,
        connectorDensity=connector_density,
        sentenceCount=len(sentences),
        sentenceLengthVariance=round(variance, 3) if variance is not None else None,
        sentenceLengthCV=round(cv, 3) if cv is not None else None,
        uniformSentenceRhythm=uniform,
        genericClaimCount=generic_count,
        evidenceMarkers=evidence_markers,
        uniformClauseRhythm=uniform_clause,
        clauseCount=clause_count,
        clauseCV=clause_cv,
        sentenceMean=avg if sentence_lengths else None,
        sentenceStd=math.sqrt(variance) if variance is not None else None,
        allRiskSignals=list(filter(None, risk_signals)),
        allMitigatingSignals=list(filter(None, mitigating)),
        hitCounts=hits,
        riskHitCount=active,
    )
    return features


SENTENCE_END_RE = re.compile(r"[。！？!?；;]")
CN_NUMBER = r"[一二三四五六七八九十百千万零〇两]+"
ORDINAL = rf"第\s*(?:{CN_NUMBER}|\d+)\s*"
CHAPTER = rf"{ORDINAL}(?:章|篇|部分)"
CN_LIST = rf"(?:{CN_NUMBER}、|[（(]{CN_NUMBER}[）)])"
NUMBERED_HEADING_RE = re.compile(
    rf"^(?:{CHAPTER}|{ORDINAL}节|{CN_LIST}|Chapter\s+\d+\b|"
    r"\d+(?:[.．]\d+){0,4}(?:\s+|[、.．]\s*)?[一-鿿A-Za-z])", re.I)
# "2019年以来……"、"3种方法……"、"20%的样本……" are sentences that merely start with a number.
NUMBER_STARTS_SENTENCE_RE = re.compile(
    r"^\d+(?:\.\d+)?(?:年|月|日|%|％|个|种|项|名|人|次|倍|篇|组|类|位|家|台|款|条|株|只|例|天|小时|分钟|秒|"
    r"\s*(?:mg|kg|mm|cm|ml|km|ms|Hz|MHz|kHz|g|m|s|V|W)(?![A-Za-z]))", re.I)
CAPTION_RE = re.compile(r"^(?:图|表|Fig\.?|Figure|Table)\s*\d+(?:[.\-－–]\d+)*(?:\s+|[:：.．]\s*|$)", re.I)
TAIL_HEADING = re.compile(
    rf"^(?:(?:{CHAPTER}|{CN_LIST}|\d+(?:\.\d+)*[.、]?)\s*)?"
    r"(致\s*谢|Acknowledg[e]?ments?|"
    r"附\s*录(?:\s*[A-Z一二三四五六七八九十\d]+)?(?:[\s：:].*)?|Appendix(?:\s+.*)?|"
    r"攻读.{0,16}期间.{0,16}(?:成果|论文|专利))[:：]?$", re.I)


def looks_like_numbered_heading(text: str) -> bool:
    """A numbered heading such as "1 绪论" or "第二章 方法": short, no sentence punctuation."""
    normalized = re.sub(r"\s+", " ", text or "").strip()
    if not NUMBERED_HEADING_RE.match(normalized) or NUMBER_STARTS_SENTENCE_RE.match(normalized):
        return False
    return count_chars(normalized) <= 60 and not re.search(r"[。！？!?；;，,]|\.\s*$", normalized)


def heading_level(title: str, path: dict[int, str]) -> int:
    if re.match(rf"{ORDINAL}节", title):
        return 2
    if re.match(CN_LIST, title):
        # 一、 and （一） can be journal headings or subordinate thesis headings.
        base = 0
        if re.match(CHAPTER, path.get(1, "")):
            base = 2 if re.match(rf"{ORDINAL}节", path.get(2, "")) else 1
        return base + (2 if title.startswith(("（", "(")) else 1)
    if number := re.match(r"\d+(?:[.．]\d+)+", title):
        return 1 + len(re.findall("[.．]", number[0]))
    if re.match(r"\d+[、.．]", title):
        parents = [k for k, label in path.items() if re.match(rf"(?:{CN_LIST}|{CHAPTER}|{ORDINAL}节)", label)]
        return 1 + max(parents, default=0)
    return 1


def looks_like_caption(text: str) -> bool:
    """Figure/table captions like "表3.2 实验参数". Body sentences such as "表2给出了……" are kept."""
    normalized = re.sub(r"\s+", " ", text or "").strip()
    if not CAPTION_RE.match(normalized):
        return False
    tail = CAPTION_RE.sub("", normalized).strip()
    if re.match(r"(?:中|所示|给出|显示|表明|反映|列出|展示|说明|可见|可以看出|对比了|比较了|呈现了|记录了|shows?\b)", tail, re.I):
        return False
    return count_chars(normalized) <= 60 and not re.search(r"[。！？!?；;，,]", normalized[:-1])


def infer_section_type(text: str) -> SectionType:
    compact = re.sub(r"\s+", "", text or "")
    if re.fullmatch(r"目录|目次|TableofContents", compact, re.I):
        return "other"
    if re.match(r"^(摘要|中文摘要|Abstract)([:：].*)?$", compact, re.I):
        return "abstract"
    if re.match(r"^(关键词|关键字|Keywords?)(?:[:：]|$)", compact, re.I) or re.match(
        r"^(关键词|关键字|Keywords?)\s+.*[；;、]", text, re.I):
        return "keywords"
    if re.match(r"^(结论|总结|结束语|展望|Conclusion)([:：].*)?$", compact, re.I):
        return "conclusion"
    if re.fullmatch(rf"(?:{CHAPTER}|{CN_LIST}|\d+(?:\.\d+)*[.、]?)?(参考文献|References|Bibliography)[:：]?", compact, re.I):
        return "references"
    if looks_like_numbered_heading(text) or re.fullmatch(
        r"绪论|引言|前言|研究背景|文献综述|研究设计|研究方法|材料与方法|方法|实验设计|结果|研究结果|结果与讨论|讨论|结论与展望|Introduction|Methods|Results|Discussion",
        compact, re.I
    ):
        return "chapter_title"
    return "body"


def is_standalone_heading(text: str, section_type: SectionType) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    if section_type == "abstract":
        return bool(re.fullmatch(r"(?:摘要|中文摘要|Abstract)[:：]?", compact, re.I))
    if section_type == "keywords":
        return bool(re.fullmatch(r"关键词|关键字|Keywords?[:：]?", compact, re.I))
    if section_type == "conclusion":
        return bool(re.fullmatch(r"(?:结论|总结|结束语|展望|Conclusion)[:：]?", compact, re.I))
    if section_type == "references":
        return True
    return False


def importance_for(section_type: SectionType) -> Importance:
    if section_type in ("abstract", "conclusion"):
        return "high"
    if section_type in ("references", "keywords", "chapter_title"):
        return "low"
    return "medium"


def is_detectable(section_type: SectionType) -> bool:
    return section_type in ("abstract", "body", "conclusion")


def is_toc_entry(text: str, in_toc=False) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    if not compact:
        return False
    if re.fullmatch(r"目录|目次|TableofContents", compact, re.I):
        return True
    if len(compact) > 200 or SENTENCE_END_RE.search(compact):
        return False
    if re.search(r"(?:\.{3,}|…{2,}|·{3,}|⋯+)(?:[ivxlcdm]+|\d+)$", compact, re.I):
        return True
    if re.match(r"^(目录|目次)", compact) and re.search(r"(?:摘要|Abstract|第[一二三四五六七八九十百千万\d]+章|[0-9]+(?:\.[0-9]+){1,4})", compact, re.I):
        return True
    return in_toc and bool(re.search(r"(?:\s+[ivxlcdm]+|\d+)$", text, re.I))


def is_cover_or_metadata(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    if not compact or len(compact) <= 2:
        return True
    if re.match(r"^(本人郑重声明|本人声明|本人承诺|本学位论文|原创性声明|学位论文使用授权)", compact):
        return True
    if re.search(r"[。！？!?；;]|[a-zA-Z]\.($|\s)", normalize_style(text)) and len(compact) >= 24:
        return False
    if re.search(r"原创性声明|授权声明|使用授权|版权|学位论文|毕业论文|学校代码|分类号|密级|学号|作者签名|导师签名|指导教师|学院|专业|研究方向|答辩委员会|论文题目|英文题目", compact):
        return True
    if len(compact) <= 260 and not re.search(r"[。！？!?；;]", text or ""):
        return True
    return bool(re.fullmatch(r"摘要|中文摘要|Abstract|关键词|关键字|Keywords?|目录|目次|参考文献|References", compact, re.I))


def strip_section_label(text: str, section_type: SectionType) -> str:
    normalized = (text or "").strip()
    if section_type == "abstract":
        return re.sub(r"^(?:摘\s*要|中文摘要|Abstract)\s*[:：]?\s*", "", normalized, flags=re.I).strip() or normalized
    if section_type == "conclusion":
        return re.sub(r"^(?:结论|总结|结束语|展望|Conclusion)\s*[:：]?\s*", "", normalized, flags=re.I).strip() or normalized
    return normalized


def is_non_content_text(text: str, section_type: SectionType | None = None) -> bool:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    compact = re.sub(r"\s+", "", normalized)
    if not compact:
        return True
    if section_type and not is_detectable(section_type):
        return True
    if is_toc_entry(normalized):
        return True
    if re.match(r"^(?:关键词|关键字|Keywords?)(?:[:：]|$)", compact, re.I):
        return True
    if re.fullmatch(r"参考文献|References", compact, re.I):
        return True
    if looks_like_numbered_heading(normalized):
        return True
    if looks_like_caption(normalized):
        return True
    return False


def split_paragraph(paragraph: str, max_chars: int = MAX_CHARS_PER_CHUNK) -> list[str]:
    """Prefer sentence boundaries. Keep every character, including a short final tail."""
    if max_chars < REPORT_FRAGMENT_MIN_CHARS:
        raise ValueError(f"max_chars 至少 {REPORT_FRAGMENT_MIN_CHARS}")
    positions = [m.start() for m in re.finditer(r"\S", paragraph)]
    ends = set("。？！!?；;")
    boundaries = normalize_style(paragraph)
    if len(boundaries) != len(paragraph):
        boundaries = paragraph
    start = 0
    parts = []
    while len(positions) - start > max_chars:
        end = min(start + max_chars, len(positions) - REPORT_FRAGMENT_MIN_CHARS)
        end = max(end, start + min(max_chars, REPORT_FRAGMENT_MIN_CHARS))
        for i in range(end, start + max(max_chars // 2, REPORT_FRAGMENT_MIN_CHARS) - 1, -1):
            if boundaries[positions[i - 1]] in ends or paragraph[positions[i - 1]:positions[i - 1]+2] == ". ":
                end = i
                break
        parts.append(paragraph[positions[start]:positions[end]].strip())
        start = end
    if start < len(positions):
        parts.append(paragraph[positions[start]:].strip())
    return parts


def segment_prose(text: str, max_chars: int) -> list[str]:
    """Keep short paragraphs intact. Find coherent sentence windows for unusually long paragraphs."""
    n = count_chars(text)
    upper = CONFIG["window_max"]
    if n <= CONFIG["long_paragraph"] or max_chars < upper or len(re.findall("[一-鿿]", text)) < n * .4:
        return split_paragraph(text, max_chars)
    # Bound work on lists full of punctuation. build_chunks already normalized whitespace.
    ends = [0]
    for m in SENTENCE_SPLIT_RE.finditer(normalize_style(text)):
        if m.end()-ends[-1] >= 24 and m.end() < len(text):
            ends.append(m.end())
    ends.append(len(text))
    # Dynamic programming: each reachable boundary keeps the best complete prefix.
    # Sum confidence symmetrically for both classes; charge a fixed cost per extra cut.
    best = {0: (0.0, None)}
    for i in range(1, len(ends)):
        end = ends[i]
        for j in range(i-1, -1, -1):
            start = ends[j]
            piece = text[start:end].strip()
            size = count_chars(piece)
            if size > upper:
                break
            if size < CONFIG["window_min"] or start not in best:
                continue
            item = {"text":piece, "chunkId":"candidate", "traceFeatures":vars(scan_trace_features(piece))}
            value = score_chunks([item])[0]["styleScore"]
            objective = best[start][0] + size*abs(value-.5) - CONFIG["boundary_penalty"]
            if end not in best or objective > best[end][0]:
                best[end] = (objective,start)
    end = len(text)
    if end not in best:
        return split_paragraph(text, upper)
    result = []
    while end:
        start = best[end][1]
        result.append(text[start:end].strip())
        end = start
    return result[::-1]


def build_chunks(text: str, max_chars: int = MAX_CHARS_PER_CHUNK, *, adaptive: bool = True,
                 roles=None, markdown=False, excluded=None, short_sections=None) -> list[Chunk]:
    paragraphs = normalize_paragraphs(text)
    chunks: list[Chunk] = []
    path = {}
    current_type: SectionType = "body"
    expect_keyword_payload = False
    before_main = True
    in_toc = False
    declaration = False
    tail = fence = ""
    roles = roles or {}

    def skip(reason):
        if excluded is not None:
            excluded[paragraph_id] = reason

    for paragraph_id, paragraph in enumerate(paragraphs, 1):
        role = roles.get(paragraph_id)
        if markdown:
            if fence:
                if re.fullmatch(re.escape(fence[0]) + "{%d,}" % len(fence), paragraph):
                    fence = ""
                skip("Markdown 代码块")
                continue
            if marker := re.match(r"^\x60{3,}|^~{3,}", paragraph):
                fence = marker[0]
                skip("Markdown 代码块")
                continue
            if paragraph.startswith("|") and paragraph.count("|") >= 2:
                skip("Markdown 表格行")
                continue
            if marked := re.match(r"^(#{1,6})\s+(.+?)(?:\s+#+)?$", paragraph):
                role, paragraph = len(marked[1]), marked[2]

        if role in ("toc", "caption", "title"):
            skip({"toc":"目录条目", "caption":"图表题注", "title":"论文题名"}[role])
            continue
        in_table = role == "table"
        inferred = "body" if in_table else infer_section_type(paragraph)
        compact = re.sub(r"\s+", "", paragraph)
        heading = isinstance(role, int) or inferred == "chapter_title"
        standalone = is_standalone_heading(paragraph, inferred)

        if inferred == "other":
            in_toc = True
            expect_keyword_payload = False
            path.clear()
            current_type = "body"
            skip("目录标题")
            continue
        if not in_table and not isinstance(role, int) and is_toc_entry(paragraph, in_toc):
            skip("目录条目")
            continue
        if in_toc:
            if inferred == "references" or TAIL_HEADING.fullmatch(paragraph) or (
                    not heading and inferred == "body" and not re.search(r"[。！？!?；;]|\.(?:\s|$)", paragraph)):
                skip("目录条目")
                continue
            # Plain-text contents can list several headings without page numbers.
            if isinstance(role, int) or (not heading and not standalone):
                in_toc = False
        if not in_table and not SENTENCE_END_RE.search(paragraph) and not paragraph.endswith("."):
            if inferred == "references":
                tail = "参考文献"
            elif match := TAIL_HEADING.fullmatch(paragraph):
                tail = "附录" if re.match(r"附\s*录|Appendix", match[1], re.I) else "致谢或文末成果"
        if tail:
            skip(tail)
            continue
        if not in_table and re.fullmatch(r".{0,32}(?:原创性声明|独创性声明|使用授权书|版权授权书)", compact):
            declaration = True
            skip("声明或授权书")
            continue
        if declaration and not heading and inferred == "body":
            skip("声明或授权书")
            continue
        declaration = False
        if inferred == "keywords" or (expect_keyword_payload and inferred == "body" and not heading):
            expect_keyword_payload = standalone
            current_type = "body"
            path.clear()
            skip("关键词")
            continue
        expect_keyword_payload = False
        if not in_table and not isinstance(role, int) and looks_like_caption(paragraph):
            skip("图表题注")
            continue

        if heading or standalone:
            level = role if isinstance(role, int) else heading_level(paragraph, path)
            path = {k:v for k,v in path.items() if k < level}
            path[level] = paragraph[:120]
            current_type = "abstract" if inferred == "abstract" else (
                "conclusion" if re.search(r"结论|总结|展望|Conclusion", paragraph, re.I) else "body")
            before_main = False
            skip("章节标题")
            continue
        if before_main and inferred == "body" and not in_table and is_cover_or_metadata(paragraph):
            skip("封面或元数据")
            continue
        if inferred in ("abstract", "conclusion"):
            current_type = inferred
            path = {1:"摘要" if inferred == "abstract" else "结论"}
        section_type = current_type
        stripped = strip_section_label(paragraph, inferred)
        before_main = False

        if count_chars(stripped) < REPORT_FRAGMENT_MIN_CHARS:
            if short_sections is not None:
                short_sections[paragraph_id] = " › ".join(path.values()) or "正文"
            skip(f"短段（少于 {REPORT_FRAGMENT_MIN_CHARS} 个非空字符）")
            continue
        offset = count_chars(paragraph) - count_chars(stripped)
        split = segment_prose if adaptive else split_paragraph
        pieces = split(stripped, max_chars=max_chars)
        if re.sub(r"\s+", "", "".join(pieces)) != re.sub(r"\s+", "", stripped):
            raise ValueError(f"第 {paragraph_id} 段分片与原文不一致")
        for piece in pieces:
            char_count = count_chars(piece)
            chunks.append(
                Chunk(
                    chunkId=f"chunk-{len(chunks) + 1:04d}",
                    sectionType=section_type,
                    sectionTitle=" › ".join(path.values()) or None,
                    text=piece,
                    charCount=char_count,
                    importance=importance_for(section_type),
                    traceFeatures=scan_trace_features(piece),
                    paragraphId=paragraph_id, start=offset, end=offset + char_count,
                )
            )

            offset += char_count
    return chunks


def is_probable_document_title(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    compact = re.sub(r"\s+", "", normalized)
    if not (4 <= count_chars(normalized) <= 80):
        return False
    if infer_section_type(normalized) != "body":
        return False
    if is_toc_entry(normalized) or is_non_content_text(normalized):
        return False
    if re.search(r"[。！？!?；;]", normalized):
        return False
    if re.search(
        r"原创性声明|授权声明|使用授权|版权|学位论文|毕业论文|学校代码|分类号|密级|学号|"
        r"作者签名|导师签名|指导教师|学院|专业|研究方向|答辩委员会|论文题目|英文题目",
        compact,
    ):
        return False
    return True


def summarize_title(path: Path, text: str, explicit_title: str | None = None, metadata_title: str | None = None) -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:120]
    if metadata_title and metadata_title.strip():
        return metadata_title.strip()[:120]
    for line in normalize_paragraphs(text):
        inferred = infer_section_type(line)
        if inferred in ("abstract", "chapter_title", "conclusion", "references"):
            break
        if is_probable_document_title(line):
            return line[:120]
    return path.stem or "untitled"


def scan_docx(
    path: Path,
    title: str | None = None,
    author: str | None = None,
    max_chars: int = MAX_CHARS_PER_CHUNK,
    include_tables: bool = False,
) -> dict[str, Any]:
    scan, _ = _scan_source(path, title, author, max_chars, include_tables)
    return scan


def _scan_source(
    path: Path,
    title: str | None = None,
    author: str | None = None,
    max_chars: int = MAX_CHARS_PER_CHUNK,
    include_tables: bool = False,
) -> tuple[dict[str, Any], DocumentSnapshot | None]:
    path=ensure_local_path(path)
    # Read the selected file once. Both analysis and hash describe the same bytes.
    raw = path.read_bytes()
    document = None
    if path.suffix.lower() in (".txt", ".md"):
        text, metadata = raw.decode("utf-8-sig"), {}
    elif path.suffix.lower() == ".docx":
        document = extract_docx(raw)
        text, metadata = document.view(include_tables)
    else:
        raise ValueError("仅支持 DOCX、UTF-8 TXT 或 Markdown 文件")
    reasons, short_sections = {}, {}
    chunks = build_chunks(text, max_chars=max_chars, markdown=path.suffix.lower() == ".md",
                          roles=document.paragraph_roles(include_tables) if document else None,
                          excluded=reasons, short_sections=short_sections)
    paragraphs = normalize_paragraphs(text)
    by_paragraph = {}
    for c in chunks:
        by_paragraph[c.paragraphId] = by_paragraph.get(c.paragraphId, 0) + c.charCount
    exclusions = []
    for i, paragraph in enumerate(paragraphs, 1):
        n = count_chars(paragraph)
        included = by_paragraph.get(i, 0)
        if included > n:
            raise ValueError("分段字符统计超出来源段落")
        if included < n:
            exclusions.append({"paragraphId": i, "excludedChars": n - included,
                "reason": "段内标题标签" if included else reasons[i]})
            if i in short_sections:
                exclusions[-1]["shortSection"] = short_sections[i]
    table_chars = metadata.get("excludedTableChars", 0)
    total = sum(map(count_chars, paragraphs)) + table_chars
    analyzed = sum(by_paragraph.values())
    coverage = {
        "extractedChars": total, "analyzedChars": analyzed, "excludedChars": total - analyzed,
        "coverageRatio": analyzed / total if total else None,
        "extractedParagraphs": len(paragraphs) + metadata.get("excludedTableParagraphs", 0),
        "analyzedParagraphs": len(by_paragraph), "excludedTableChars": table_chars,
        "excludedTableParagraphs": metadata.get("excludedTableParagraphs", 0),
        "excludedSections": exclusions,
        "scope": "已提取的正文区域文字（含默认排除的表格）；页眉页脚、批注、脚注及非文字图片不在统计分母内。参考文献、附录、致谢等文末部分默认排除。",
    }
    if total - analyzed != table_chars + sum(x["excludedChars"] for x in exclusions):
        raise ValueError("纳入与排除字符统计不一致")
    return {
        "schemaVersion": 1,
        "tool": "lcw-writing-check",
        "documentTitle": summarize_title(path, text, explicit_title=title, metadata_title=metadata.get("title")),
        "author": author or metadata.get("author") or "unknown",
        "createdAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "totalChars": sum(chunk.charCount for chunk in chunks),
        "sourceSha256": hashlib.sha256(raw).hexdigest(),
        "includeTables": include_tables,
        "coverage": coverage,
        "languageInfo": language_info("\n".join(c.text for c in chunks)),
        "chunking": {"maxCharsPerChunk": max_chars, "minReportChars": REPORT_FRAGMENT_MIN_CHARS,
                     "longParagraph": CONFIG["long_paragraph"], "windowMax": CONFIG["window_max"]},
        "chunks": [chunk_to_dict(chunk) for chunk in chunks],
    }, document


def chunk_to_dict(chunk: Chunk) -> dict[str, Any]:
    return asdict(chunk)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def cjk_font_candidates() -> list[str]:
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    ]
    return [candidate for candidate in candidates if candidate and Path(candidate).exists()]


def force_utf8_stdout() -> None:
    """Windows 控制台默认 GBK，中文报告会变乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def evidence_scope(language: dict, coverage: dict) -> dict:
    """Describe review scope, never estimate authorship or classifier confidence."""
    reasons = []
    if language["lengthStatus"] == "insufficient_text":
        reasons.append("正文过短，仅适合局部逐段检查")
    elif language["lengthStatus"] == "short":
        reasons.append("正文较短，分值容易波动")
    if language["language"] != "zh":
        reasons.append("含较多其他语言，本工具主要面向中文学术写作")
    ratio = coverage.get("coverageRatio")
    if ratio is None:
        reasons.append("无法核实提取文字覆盖率")
    elif ratio < 0.5:
        reasons.append("已纳入不足一半提取文字，不能代表全文")
    return {"status": "limited" if reasons else "style_review_only",
            "label": "证据范围有限，仅供局部复核" if reasons else "仅供写作风格复核",
            "reasons": reasons, "authorshipInference": False}


def summarize_local(scan: dict, results: list[dict]) -> tuple[list[dict], dict]:
    chunks = scan["chunks"]
    total = sum(c["charCount"] for c in chunks)
    if not total or total != scan["totalChars"] or len(chunks) != len(results):
        raise ValueError("没有可分析正文，或片段统计不一致")
    counts = {k:0 for k in ("low", "medium", "high")}
    rows, entries, sections = [], [], {}
    score = 0.0
    strategy_counts = {key:0 for key in LABELS}
    paragraph_counts = {}
    for c in chunks:
        paragraph_counts[c["paragraphId"]] = paragraph_counts.get(c["paragraphId"],0)+1
    for c, r in zip(chunks, results, strict=True):
        n, value, risk = c["charCount"], r["styleScore"], r["risk"]
        if c["chunkId"] != r["chunkId"] or not 0 <= value <= 1 or risk not in counts:
            raise ValueError("无效片段结果")
        counts[risk] += n
        score += n*value
        r_obj=Result(c["chunkId"], risk, value, r["reason"], r["signals"])
        strategy = recommend(c, context_limited=paragraph_counts[c["paragraphId"]]>1)
        strategy_counts[strategy["primary"]["id"]]+=1
        rows.append(dict(chunk=c,result=r_obj,text=c["text"],strategy=strategy))
        section = section_name(c)
        s = sections.setdefault(section, {"chars":0,"sum":0.0})
        s["chars"]+=n; s["sum"]+=n*value
        entries.append({k:c[k] for k in ("chunkId","paragraphId","start","end","charCount","sectionTitle","sectionType")} |
                       {"styleScore":value,"risk":risk,"signals":r["signals"],"strategy":strategy})
    for s in sections.values():
        s["styleScore"]=round(s.pop("sum")/s["chars"],6)
    flagged=counts["medium"]+counts["high"]
    return rows,{"schemaVersion":1,"version":VERSION,"method":"local-rules","scoreSource":"local-style-rules",
                 "assessmentScope":"writing-style-only",
                 "evidenceScope":evidence_scope(scan["languageInfo"],scan["coverage"]),
                 "interpretation":"低分不证明人工写作，高分不证明 AI 写作；分数不能换算为来源概率。",
                 "sourceSha256":scan["sourceSha256"],"styleScore":round(score/total,6),
                 "riskChars":counts,"flaggedRatio":flagged/total,"remainingRatio":counts["low"]/total,
                 "flaggedChars":flagged,"totalChars":total,"fragmentCount":len(rows),
                 "paragraphCount":len({c["paragraphId"] for c in chunks}),"languageInfo":scan["languageInfo"],
                 "coverage":scan["coverage"],"sections":sections,"thresholds":{"medium":CONFIG["medium"],"high":CONFIG["high"]},
                 "segments":entries,"strategyVersion":STRATEGY_VERSION,"strategyCounts":strategy_counts,
                 "notice":USE_NOTICE,"privacy":PRIVACY_NOTICE}


@dataclass(frozen=True)
class Analysis:
    document: DocumentSnapshot | None
    chunks: list[dict]
    scores: list[dict]


def detect(path: Path, out_dir: Path, include_tables=False):
    result, _ = detect_with_analysis(path, out_dir, include_tables)
    return result


def detect_with_analysis(path: Path, out_dir: Path, include_tables=False):
    """Return the persisted report and its in-memory inputs separately."""

    path=ensure_local_path(path)
    out=ensure_local_path(out_dir)
    if path.suffix.lower() not in (".docx",".txt",".md") or not path.is_file():
        raise ValueError("请选择存在的 DOCX、UTF-8 TXT 或 Markdown 本机文件")
    if out.exists() and not out.is_dir():
        raise ValueError("输出位置必须是目录")
    scan, document = _scan_source(path, include_tables=include_tables)
    analysis = Analysis(document, scan["chunks"], score_chunks(scan["chunks"]))
    rows, summary = summarize_local(scan, analysis.scores)
    folder=out/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    # Each run creates a fresh report folder; never overwrite existing input/output.
    folder.mkdir(parents=True,exist_ok=False)
    html_path=folder/"写作自检报告.html"
    pdf_path=folder/"写作自检报告.pdf"
    summary_path=folder/"摘要.json"
    with html_path.open("x",encoding="utf8",newline="\n") as f:
        f.write(local_html(scan,rows,summary))
    pdf_error=""
    try:
        from lcw_pdf import render_local_pdf
        render_local_pdf(pdf_path,scan,rows,summary,font_candidates=cjk_font_candidates,
                         section_name=section_name,report_reason=report_reason,
                         use_notice=REPORT_NOTICE,privacy_notice=REPORT_PRIVACY,scope_text=DETECTION_SCOPE)
    except Exception as exc:
        # Remove only the incomplete output created in this fresh private run folder.
        if pdf_path.is_file():
            pdf_path.unlink()
        pdf_error=str(exc)
        pdf_path=None
    output=summary | {"htmlPath":str(html_path),"pdfPath":str(pdf_path) if pdf_path else "",
                      "pdfError":pdf_error,"summaryPath":str(summary_path)}
    write_json(summary_path,output)
    return output, analysis


def main(argv=None):
    force_utf8_stdout()
    parser=argparse.ArgumentParser(prog="lcw-writing-check",
        description="只读、本地中文写作自检。不是 AI 生成概率，不替你改写，不担保检测结果。")
    parser.add_argument("--version",action="version",version=VERSION)
    commands=parser.add_subparsers(dest="command",required=True)
    cmd=commands.add_parser("detect",help="选取一份本地文稿并生成只读检查报告")
    cmd.add_argument("document",nargs="?",help="省略时使用本机文件选择框")
    cmd.add_argument("--out-dir",default="report",help="本地报告目录")
    cmd.add_argument("--include-tables",action="store_true",help="明确需要时将表格文本纳入")
    args=parser.parse_args(argv)
    # Every actual use shows the reminders. No persistent user or installation ID.
    print(USE_NOTICE+"\n"+PRIVACY_NOTICE,file=sys.stderr,flush=True)
    try:
        if not args.document:
            from tkinter import Tk,filedialog
            window=Tk()
            window.withdraw()
            try:
                args.document=filedialog.askopenfilename(parent=window,title="选择本地文稿（只读自检）",
                    filetypes=[("支持的文稿","*.docx *.txt *.md")])
            finally:
                window.destroy()
            if not args.document:return 0
        result=detect(Path(args.document),Path(args.out_dir),args.include_tables)
        print(json.dumps({k:result[k] for k in ("styleScore","evidenceScope","totalChars","fragmentCount","htmlPath","pdfPath","pdfError","summaryPath")},ensure_ascii=False,indent=2))
        if result["pdfError"] or not result["pdfPath"]:
            print("报告仅部分生成：HTML 和摘要保留，请按 PDF 错误提示修复后重新检测。", file=sys.stderr)
            return 2
        return 0
    except Exception as exc:
        print(f"本地检测未完成：{exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
