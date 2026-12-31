"""Synthetic section boundaries, positions and independent Word re-checks."""
import sys
from pathlib import Path

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import aigc_detox_lcw_scan as scan
import lcw_review


BODY = "对照表中只登记了纸片的编号和称量时间，缺失的读数需由作者核实。"


def test_word_outline_inherited_style_and_table_offsets(tmp_path):
    source = tmp_path / "sample.docx"
    doc = Document()
    doc.add_heading("这是一个有意加长到超过短段筛选长度的论文题名用于检验章节排除", 0)
    doc.styles.add_style("TOC 1", WD_STYLE_TYPE.PARAGRAPH)
    doc.add_paragraph("参考文献", "TOC 1")
    doc.add_heading("纸片记录", 1)
    doc.add_paragraph("")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "参考文献"
    table.cell(0, 1).text = BODY
    custom = doc.styles.add_style("试验分组", WD_STYLE_TYPE.PARAGRAPH)
    custom.base_style = doc.styles["Heading 2"]
    doc.add_paragraph("称量", custom)
    doc.add_paragraph(BODY, "Caption")
    explicit = doc.add_paragraph("按编号核对")
    level = OxmlElement("w:outlineLvl")
    level.set(qn("w:val"), "2")
    explicit._p.get_or_add_pPr().append(level)
    doc.add_paragraph(BODY)
    doc.save(source)

    result, analysis = scan.detect_with_analysis(source, tmp_path / "reports")
    row, = result["segments"]
    assert row["sectionTitle"] == "纸片记录 › 称量 › 按编号核对"
    assert row["paragraphId"] == 7
    assert analysis.document.body[6] == analysis.chunks[0]["text"] == BODY
    assert result["coverage"]["excludedTableParagraphs"] == 2
    assert row["sectionTitle"] in Path(result["htmlPath"]).read_text("utf8")
    assert result["pdfPath"] and not result["pdfError"]
    snapshot = lcw_review.read_snapshot(source)
    diff = lcw_review.compare_snapshots(snapshot, snapshot)
    assert diff["style"]["before"] == result["styleScore"]
    assert [x["beforeId"] for x in diff["alignment"] if x["before"] is not None] == [7]
    with_tables = scan.scan_docx(source, include_tables=True)
    assert [c["paragraphId"] for c in with_tables["chunks"]] == [5, 9]
    assert with_tables["chunks"][1]["sectionTitle"] == row["sectionTitle"]


def test_markdown_fences_and_tail_do_not_create_false_chapters(tmp_path):
    source = tmp_path / "article.md"
    lines = ["# 采样", "## 编号", "~~~text", "# 参考文献", BODY, "~~~", f"|{BODY}|",
             BODY, "## 核对", BODY, "# 附录 A 记录", BODY]
    source.write_text("\n".join(lines), encoding="utf8")
    data = scan.scan_docx(source)
    assert [(c["paragraphId"], c["sectionTitle"]) for c in data["chunks"]] == [
        (8, "采样 › 编号"), (10, "采样 › 核对")]
    covered = data["coverage"]
    reasons = {r["paragraphId"]: r["reason"] for r in covered["excludedSections"]}
    assert reasons[4] == "Markdown 代码块"
    assert reasons[7] == "Markdown 表格行"
    assert reasons[12] == "附录"
    assert covered["extractedChars"] == covered["excludedChars"] + 2*scan.count_chars(BODY)


def test_chinese_headings_and_toc_without_page_numbers():
    lines = ["目录", "第一章 研究方法", "参考文献", "致谢", "第 1 章 研究方法", "第一节 记录",
             "一、称量", "（一）缺项", BODY, "二、编号", BODY, "第二章 数据", "2.1 组间比较", BODY,
             "2.2 年龄组成", BODY, "致 谢", BODY]
    assert [c.sectionTitle for c in scan.build_chunks("\n".join(lines))] == [
        "第 1 章 研究方法 › 第一节 记录 › 一、称量 › （一）缺项",
        "第 1 章 研究方法 › 第一节 记录 › 二、编号",
        "第二章 数据 › 2.1 组间比较",
        "第二章 数据 › 2.2 年龄组成",
    ]


def test_english_abstract_after_toc():
    paragraph = "We measured each sample at room temperature and recorded the readings."
    chunk, = scan.build_chunks("目录\n第一章 绪论 …… 1\nAbstract\n" + paragraph)
    assert (chunk.paragraphId, chunk.sectionType, chunk.text) == (4, "abstract", paragraph)


def test_inline_labels_and_precise_exclusions(tmp_path):
    source = tmp_path / "article.txt"
    lines = ["原创性声明", BODY, "目录", "第一章 绪论 …… 1", "参考文献......32",
             "摘要：" + BODY, "关键词", "文献；实验；登记", "第一章 绪论", "图 2 采样步骤",
             "图 2 显示了两批纸片的登记顺序及各次称量时采用的记录方式。",
             "关键词提取时只使用摘要中的术语，并保留原记录中的英文缩写。",
             "结论", "结论尚需重复试验验证，尤其要核对两批纸片的登记顺序是否一致。",
             "参考文献", BODY]
    source.write_text("\n".join(lines), encoding="utf8")
    data = scan.scan_docx(source)
    assert [(c["paragraphId"], c["start"]) for c in data["chunks"]] == [(6,3), (11,0), (12,0), (14,0)]
    assert [c["sectionType"] for c in data["chunks"]] == ["abstract", "body", "body", "conclusion"]
    for chunk in data["chunks"]:
        line = lines[chunk["paragraphId"] - 1]
        assert "".join(line.split())[chunk["start"]:chunk["end"]] == "".join(chunk["text"].split())
    reasons = {r["paragraphId"]: r["reason"] for r in data["coverage"]["excludedSections"]}
    assert [reasons[i] for i in (2,4,6,8,10,16)] == [
        "声明或授权书", "目录条目", "段内标题标签", "关键词", "图表题注", "参考文献"]


@pytest.mark.parametrize("prefix", ["2.5 mg", "3种", "2020年", "第一章介绍了方法，第二章分析结果。"])
def test_numbered_prose_is_not_a_heading(prefix):
    text = prefix + "样品的具体分组、采集时间和处理过程均需结合实验记录核实"
    chunk, = scan.build_chunks("一、研究方法\n" + text)
    assert (chunk.sectionTitle, chunk.text) == ("一、研究方法", text)


def test_long_section_keeps_every_character_and_rejects_equal_length_swaps(monkeypatch):
    text = BODY * 140 + "短尾。"
    source = "一、记录\n（一）原始资料\n1. 记录核对\n" + text
    chunks = scan.build_chunks(source)
    assert len(chunks) > 1
    assert {c.sectionTitle for c in chunks} == {"一、记录 › （一）原始资料 › 1. 记录核对"}
    assert all(c.paragraphId == 4 and text[c.start:c.end] == c.text for c in chunks)
    assert chunks[-1].end == len(text)
    monkeypatch.setattr(scan, "segment_prose", lambda text, max_chars: [text[-1], text[:-1]])
    with pytest.raises(ValueError, match="第 4 段分片"):
        scan.build_chunks(source)
