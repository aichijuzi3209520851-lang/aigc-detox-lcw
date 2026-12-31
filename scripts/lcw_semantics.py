"""Advisory comparisons of stable clause relationships. Never emit private text."""

from collections import Counter, defaultdict
import re

from lcw_facts import CITATION_RE, CLAUSE_BOUNDARY, facts


_NEGATION = re.compile(
    r"尚未|未能|无法|不能|没有|并非|"
    r"[未不](?=通过|支持|适用|完成|执行|运行|成功|达到|发现|验证|满足|启动|接收|发送|允许|合格|可用|稳定)"
)
_LIMIT = re.compile(r"仅在|仅限于?|只有|除非")
_CONDITION = re.compile(r"^(?:若|如果|当|仅在|只有)(.{1,70}?)(?:则|才|时|条件下)(.+)$")
_CAUSE = re.compile(r"导致|引起|造成")


def _clause_bindings(text):
    """Keep a punctuation-independent anchor and a role value per unique clause."""
    # Collapse each bracket to a local ordinal before splitting clauses.
    citations = []

    def hide(match):
        citations.append(tuple(sorted(facts(match[0])["citations"].elements())))
        return f"\0{len(citations)-1}\0"

    masked = CITATION_RE.sub(hide, text.replace("\0", ""))
    for ordinal, raw in enumerate(CLAUSE_BOUNDARY.split(masked), 1):
        references = re.findall("\0([0-9]+)\0", raw)
        clause = re.sub(r"\s+|\x00[0-9]+\x00", "", raw)
        if len(clause) < 2:
            continue
        if citations:
            labels = tuple(sorted(c for i in references for c in citations[int(i)]))
            yield ("引用归属", clause), ordinal, labels
        # Keep both marked and unmarked clauses, to see an unchanged number of
        # negatives move from one subject to another.
        for category, pattern in (("否定对象", _NEGATION), ("限定范围", _LIMIT)):
            anchor, count = pattern.subn("", clause)
            if len(anchor) >= 2 and count <= 1:
                yield (category, anchor), ordinal, count
        condition = _CONDITION.fullmatch(clause)
        if condition:
            yield ("条件与结论", condition[2]), ordinal, condition[1]
        pair = _CAUSE.split(clause)
        if len(pair) == 2 and all(pair) and pair[0] != pair[1]:
            yield ("因果方向", tuple(sorted(pair))), ordinal, pair[0]


def _unique_bindings(text):
    groups = defaultdict(list)
    for key, ordinal, value in _clause_bindings(text):
        groups[key].append((ordinal, value))
    return {k: items[0] for k, items in groups.items() if len(items) == 1}


def association_warnings(before, after):
    """Report shifts, not a semantic verdict. Complete clause reordering is fine."""
    old, new = _unique_bindings(before), _unique_bindings(after)
    changes = defaultdict(list)
    for key, (i, left) in old.items():
        if key in new:
            j, right = new[key]
            if left != right:
                changes[key[0]].append((i, j, left, right))

    for category, rows in changes.items():
        # Count changes have their own existing alerts. For polarity/limitation
        # and citations, require intact values reassigned among stable contexts.
        if category in ("否定对象", "限定范围", "引用归属"):
            if Counter(row[2] for row in rows) != Counter(row[3] for row in rows):
                continue
        for i, j, _, _ in rows:
            # before/after count occurrences of the ORIGINAL binding. Its raw
            # wording, references and conditions never enter the report JSON.
            yield {"kind": "association", "category": category,
                   "before": 1, "after": 0, "beforeClause": i, "afterClause": j,
                   "message": f"原第 {i} 分句与改后第 {j} 分句的{category}可能改变，请核对原文。"}
