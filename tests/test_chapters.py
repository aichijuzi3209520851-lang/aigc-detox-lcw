"""Synthetic author review and Word round-trip, including rejected and unresolved items."""
import json
import sys
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lcw_chapters import author_input, packets, prepare, read_json, select
from lcw_edit import dry_run, write_json
from lcw_workflow import run_confirmed, sha


FIRST = "本研究对样品颜色进行了记录。"
RESULT = "两组温度分别为 18 ℃ 和 20 ℃"
TEXT = FIRST + RESULT + "[1]。"
PENDING = "调整顺序后，登记效率显著提高，原始测量记录保存在档案室。"


def test_notes_only_separates_methods_without_bypassing_gaps(tmp_path):
    doc = Document()
    sample = "问卷的“参与频次”一项由研究人员核对，填写前需提供必要的说明。"
    for text in (TEXT, PENDING, sample):
        doc.add_paragraph(text)
    source = tmp_path / "原稿.docx"
    doc.save(source)
    row = dict(paragraphId=3, sourceText=sample, checks=["核对题项"],
               replacementText=sample.replace("填写前", "填写问卷前"), reason="明确对象", anchors=["参与频次"])
    data = dict(sourceSha256=sha(source), suggestions=[row])
    path = tmp_path / "notes.json"
    write_json(path, data)
    with pytest.raises(ValueError, match="段号"):
        prepare(source, tmp_path, notes_only=True)
    with pytest.raises(ValueError, match="范围"):
        prepare(source, tmp_path, notes=path, notes_only=True)
    data["reviewedParagraphs"] = [1, 2, 3]
    path = tmp_path / "all.json"
    write_json(path, data)
    info = prepare(source, tmp_path, notes=path, notes_only=True)
    assert info["suggest"] == [3] and info["ask"] == [2] and info["retain"] == [1]
    assert prepare(source, tmp_path, notes=path)["suggest"] == [1, 3]
    assert "原文与拟改均有" in Path(info["reviewPath"]).read_text("utf8")
    assert select(source, Path(info["folder"]), tmp_path / "选定.json", accept_all=True,
                  expected=info["reviewSha256"])["accepted"] == [3]
    row["anchors"] = ["响应时间"]
    path = tmp_path / "bad.json"
    write_json(path, data)
    with pytest.raises(ValueError, match="措辞"):
        prepare(source, tmp_path, notes=path, notes_only=True)
    del row["anchors"]
    for term in ("必要的", "参与频次"):
        row["replacementText"] = sample.replace(term, "")
        path = tmp_path / (term + ".json")
        write_json(path, data)
        result = prepare(source, tmp_path, notes=path, notes_only=True)
        assert result["ask"] == [2, 3] and not result["suggest"]


@pytest.fixture
def review(tmp_path):
    source = tmp_path / "原稿.docx"
    doc = Document()
    doc.add_heading("方法", 1)
    doc.add_paragraph(TEXT)
    doc.add_paragraph()
    doc.add_table(1, 1).cell(0, 0).text = TEXT
    doc.add_heading("复测", 1)
    p = doc.add_paragraph(FIRST)
    p.paragraph_format.space_after = Pt(9)
    p.add_run(RESULT).bold = True
    p.add_run("[1]").font.superscript = True
    p.add_run("。")
    doc.add_paragraph(PENDING)
    doc.add_paragraph(FIRST + "\n" + RESULT + "，本段保留手动换行。")
    doc.save(source)
    digest = sha(source)
    info = prepare(source, tmp_path / "报告", comments=True)
    assert info["sourceSha256"] == sha(source) == digest
    assert info["suggest"] == [2, 4] and info["ask"] == [5, 6]
    return source, Path(info["folder"]), info


def test_batch_review_preserves_table_empty_paragraph_and_format(review, tmp_path):
    source, folder, info = review
    original = Document(source)
    annotated = Document(folder / "审阅批注.docx")
    assert info["comments"] == {"annotated": [2, 4, 5], "skipped": [6]}
    assert all(c.author == "小橘" for c in annotated.comments)
    assert len(annotated.comments) == 3 and len(original.comments) == 0
    expected = [p.text for p in original.paragraphs]
    assert [p.text for p in annotated.paragraphs] == expected
    plan, receipt, after = (tmp_path / name for name in ("计划.json", "预检.json", "新稿.docx"))
    selection = select(source, folder, plan, expected=info["reviewSha256"], accept_all=True, reject=[2])
    assert selection["accepted"] == [4] and selection["questions"] == [5, 6]
    payload = read_json(plan)
    item, = payload["replacements"]
    assert item["occurrence"] == 3  # Word matching includes the identical table cell.
    pre = dry_run(source, plan)
    assert pre["applicable"] == 1 and not after.exists()
    write_json(receipt, pre)
    with pytest.raises(ValueError):
        run_confirmed(source, plan, after, confirmed=True)
    result = run_confirmed(source, plan, after, confirmed=True,
                           preflight=receipt, preflight_hash=pre["preflightSha256"])
    assert result["workflowStatus"] == "COMPLETE" and result["preflightPinned"]
    assert result["chapterReview"] == payload["chapterReview"] == pre["chapterReview"]
    assert result["authorReviewStatus"] == "MATERIALS_PENDING"
    assert sha(source) == info["sourceSha256"] and not result["tableChangeCount"]
    copy = Document(after)
    expected[4] = TEXT.replace(FIRST, "本研究记录了样品颜色。")
    assert [p.text for p in copy.paragraphs] == expected
    assert copy.tables[0].cell(0, 0).text == TEXT and not len(copy.comments)
    p = copy.paragraphs[4]
    assert p.paragraph_format.space_after == Pt(9)
    assert any(r.bold and r.text == RESULT for r in p.runs)
    assert any(r.font.superscript and r.text == "[1]" for r in p.runs)
    item["occurrence"] = 1
    wrong = tmp_path / "错位.json"
    write_json(wrong, payload)
    assert "chapter_paragraph_mismatch" in dry_run(source, wrong)["items"][0]["issues"]


def test_decisions_are_complete_unique_and_bound_to_review(review, tmp_path):
    source, folder, info = review
    output = tmp_path / "计划.json"
    for i, (yes, no, digest) in enumerate([
        ([2], [], info["reviewSha256"]), ([2, 4], [4], info["reviewSha256"]),
        ([2, 4, 5], [], info["reviewSha256"]), ([2, 4], [], "0"*64),
    ]):
        decisions = tmp_path / f"错误决定-{i}.json"
        write_json(decisions, dict(accepted=yes, rejected=no, reviewSha256=digest))
        with pytest.raises(ValueError):
            select(source, folder, output, decisions=decisions)
        assert not output.exists()
    decisions = tmp_path / "决定.json"
    write_json(decisions, dict(accepted=[], rejected=[2, 4], reviewSha256=info["reviewSha256"]))
    assert select(source, folder, output, decisions=decisions)["stage"] == "NO_EDITS"
    assert read_json(output)["replacements"] == []
    with pytest.raises(ValueError, match="为空"):
        dry_run(source, output)


def test_packets_cannot_be_missing_or_rewritten(review, tmp_path):
    source, folder, info = review
    assert info["packetCount"] == 2
    packet = folder / "章节-002.json"
    assert [row["paragraphId"] for row in read_json(packet)["rows"]] == [4, 5, 6]
    saved = packet.rename(tmp_path / "暂存.json")
    output = tmp_path / "计划.json"
    for missing in (True, False):
        if not missing:
            packet.write_bytes(saved.read_bytes() + b" ")
        with pytest.raises(ValueError, match="章节-002"):
            select(source, folder, output, expected=info["reviewSha256"], accept_all=True)
        assert not output.exists()


def test_changed_display_cannot_authorize_hidden_plan(review, tmp_path):
    source, folder, info = review
    page = Path(info["reviewPath"])
    original = page.read_text("utf8")
    changed = original.replace("本研究记录了样品颜色。", "本研究记录了样品质量。")
    assert changed != original and info["reviewSha256"] in changed
    page.write_text(changed, encoding="utf8")
    output = tmp_path / "计划.json"
    with pytest.raises(ValueError, match="审阅页"):
        select(source, folder, output, expected=info["reviewSha256"], accept_all=True)
    assert not output.exists()


def test_long_paragraphs_never_split_or_change_order():
    rows = [dict(section="一", sourceText=s) for s in ("首段", "长段" * 3000, "末段")]
    assert list(packets(rows)) == [[r] for r in rows]


def test_evidence_is_text_only_and_html_is_escaped(tmp_path, monkeypatch):
    source, notes = tmp_path / "原稿.docx", tmp_path / "材料.json"
    doc = Document()
    paragraph = FIRST + PENDING + "记录标签为 <img src=x>。"
    doc.add_paragraph(paragraph)
    doc.save(source)
    private = tmp_path / "禁止读取.txt"
    private.write_text("合成的无关内容", encoding="utf8")
    real_open = Path.open

    def guarded_open(path, *args, **kwargs):
        assert path != private
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    row = dict(paragraphId=1, claim="登记效率显著提高", source=str(private),
               locator="记录 A&B", excerpt="</script><script>示例</script>")
    write_json(notes, dict(sourceSha256=sha(source), evidence=[row]))
    info = prepare(source, tmp_path / "报告", notes=notes)
    page = Path(info["reviewPath"]).read_text("utf8")
    assert info["suggest"] == [1] and not info["ask"]
    assert "connect-src 'none'" in page and "&lt;img src=x&gt;" in page
    assert "合成的无关内容" not in page
    assert "&lt;/script&gt;&lt;script&gt;" in page and "记录 A&amp;B" in page
    assert row["excerpt"] not in page and "登记效率" not in json.dumps(info, ensure_ascii=False)
    wrong = tmp_path / "错段.json"
    write_json(wrong, dict(sourceSha256=sha(source), evidence=[dict(row, claim="另一个结论")]))
    with pytest.raises(ValueError, match="论断"):
        author_input(wrong, sha(source), [paragraph], {1: "结果"})


def test_manual_reconstruction_does_not_create_evidence(tmp_path):
    source = tmp_path / "稿.docx"
    doc = Document()
    text = "图书馆部署了一套登记软件。管理员依次核对每本书的归还日期与原有登记记录。"
    doc.add_paragraph(text)
    doc.save(source)
    base = dict(sourceSha256=sha(source), reviewedParagraphs=[1])
    for n, (target, expected) in enumerate([
        (text.replace("一套", ""), "数字"),
        (text + "该软件显著提高了登记效率。", "缺少依据"),
    ]):
        note = tmp_path / f"{n}.json"
        write_json(note, dict(base, suggestions=[dict(paragraphId=1, sourceText=text,
                   replacementText=target, reason="复核登记过程", checks=["核对投入数量"])]))
        with pytest.raises(ValueError, match=expected):
            prepare(source, tmp_path, notes=note)
    note = tmp_path / "缺项.json"
    write_json(note, dict(base, reviewedParagraphs=[]))
    with pytest.raises(ValueError, match="范围"):
        author_input(note, sha(source), [text], {1: "正文"})
    note = tmp_path / "提问.json"
    write_json(note, dict(base, questions=[dict(paragraphId=1, sourceText=text,
              reason="存在两个版本", question="请说明记录对应的版本。")]))
    result = prepare(source, tmp_path, notes=note)
    assert not result["suggest"] and result["ask"] == [1]
    assert read_json(Path(result["folder"]) / "审阅索引.json")["pending"][0]["paragraphId"] == 1


def test_short_material_questions_are_included_without_a_score(tmp_path):
    source = tmp_path / "短段.docx"
    doc = Document()
    doc.add_heading("结果", 1)
    doc.add_paragraph("样本量待补。")
    doc.add_paragraph("课程成绩显著提高。")
    doc.add_paragraph("图 2 对比了受访者在两次测量期间的作答时长分布情况。")
    doc.save(source)
    result = prepare(source, tmp_path)
    folder = Path(result["folder"])
    assert result["ask"] == [2, 3] and result["retain"] == [4]
    assert read_json(folder / "摘要.json")["paragraphCount"] == 1
    assert select(source, folder, tmp_path / "计划.json",
                  expected=result["reviewSha256"])["questions"] == [2, 3]


def test_qualifiers_and_statistical_negation():
    from lcw_strategy import semantic_warnings
    for a, b in [("观察组无显著差异。", "观察组有显著差异。"),
                 ("目前经费呈快速增长趋势。", "经费快速增长。")]:
        assert semantic_warnings(a, b)


def test_new_universal_claim_is_not_batch_accepted(tmp_path):
    source = tmp_path / "article.docx"
    doc = Document()
    text = "研究团队对课程设置、实习安排及评价结果的关注明显不足，相关访谈记录存档备查。"
    target = text.replace("的关注明显不足", "都明显关注不足")
    doc.add_paragraph(text)
    doc.save(source)
    note = tmp_path / "notes.json"
    write_json(note, dict(sourceSha256=sha(source), suggestions=[dict(paragraphId=1,
               sourceText=text, replacementText=target, reason="梳理列举", checks=["适用范围"])]))
    receipt = prepare(source, tmp_path, notes=note)
    assert receipt["ask"] == [1] and receipt["suggest"] == []
    chosen = select(source, Path(receipt["folder"]), tmp_path/"selection.json",
                    expected=receipt["reviewSha256"], accept_all=True)
    assert chosen["accepted"] == [] and chosen["stage"] == "NO_EDITS"


@pytest.mark.parametrize("a,b,changed", [
    ("两组的结果未达到阈值", "两组的结果均未达到阈值", True),
    ("流程明显不适用", "流程都明显不适用", True),
    ("两组均未达到阈值", "两组都未达到阈值", False),
    ("首都有记录", "成都有记录", False),
    ("对均值进行比较", "比较平均值", False),
])
def test_universal_claim_signal(a, b, changed):
    from lcw_strategy import semantic_warnings
    labels = {w["category"] for w in semantic_warnings(a, b)}
    assert ("逐项全称判断" in labels) is changed
