"""Optional confirmed editing is transactional, offline and separate from detection."""
import json
from pathlib import Path
import sys
import zipfile
import hashlib
from docx import Document
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import lcw_edit as edit
import lcw_review as review
from aigc_detox_lcw_scan import scan_docx

SOURCE="这是一条虚构验收记录中的记录说明。仪器在 9:00 回报 4 mg [1]，Qwen 只是保护词测试。"
EDITED="这是一条虚构验收记录。仪器在 9:00 回报 4 mg [1]，Qwen 只是保护词测试。"

def fixture(tmp,source=SOURCE,revised=EDITED,second=None):
    doc=tmp/"source.docx"
    d=Document();p=d.add_paragraph();p.add_run(source[:8]).bold=True;p.add_run(source[8:]); d.save(doc)
    plan=tmp/"plan.json";rows=[{"sourceText":source,"replacementText":revised,"protectTerms":["虚构验收"]}]
    if second:rows.append(second)
    plan.write_text(json.dumps(rows,ensure_ascii=False),"utf8")
    return doc,plan,tmp/"copy.docx"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("track",[False,True])
def test_approved_copy_and_fact_review(tmp_path,track):
    source,plan,out=fixture(tmp_path)
    original=sha(source)
    preview=edit.dry_run(source,plan)
    assert preview["applicable"]==1 and SOURCE not in str(preview)
    result=edit.apply_replacements(source,plan,out,confirmed=True,track_changes=track,
        source_hash=preview["sourceSha256"],plan_hash=preview["planSha256"])
    assert result["appliedCount"]==1 and sha(source)==original
    with zipfile.ZipFile(out) as z:
        xml=z.read("word/document.xml")
        assert (b"<w:ins " in xml or b"<w:del " in xml)==track  # deletion-only edits need no insertion
        assert b"<w:b" in xml
    source_body,source_all=review.snapshot(source)
    after_body,after_all=review.snapshot(out)
    assert after_body==[EDITED]
    diff=review.compare(source_body,after_body,all_before=source_all,all_after=after_all)
    assert review.verdict_of(diff)[0]=="REVIEW"
    assert diff["style"]["before"] is not None and diff["style"]["after"] is not None
    assert not any(v for k,v in diff["facts"].items() if isinstance(v,list))
    # A changed local style score is not an approval/failure condition.
    for delta in (-.3,0,.3):
        diff["style"]["delta"]=delta
        assert review.verdict_of(diff)[0]=="REVIEW"


@pytest.mark.parametrize("revised",[EDITED.replace("4 mg","4 g"),EDITED.replace("9:00","10:00"),
                                    EDITED.replace("[1]",""),EDITED.replace("Qwen","Llama")])
def test_fact_changes_rejected_before_write(tmp_path,revised):
    source,plan,out=fixture(tmp_path,revised=revised)
    before=sha(source)
    assert edit.dry_run(source,plan)["applicable"]==0
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,out,confirmed=True)
    assert sha(source)==before and not out.exists()


def test_confirmation_fresh_outputs_and_plan_binding(tmp_path):
    source,plan,out=fixture(tmp_path);before=sha(source)
    with pytest.raises(ValueError,match="confirmed"):edit.apply_replacements(source,plan,out)
    pre=edit.dry_run(source,plan)
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,source,confirmed=True)
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,plan,confirmed=True)
    plan.write_text(plan.read_text("utf8")+" ","utf8")
    with pytest.raises(ValueError,match="SHA256"):
        edit.apply_replacements(source,plan,out,confirmed=True,plan_hash=pre["planSha256"])
    assert not out.exists()
    out.write_bytes(b"existing copy")
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,out,confirmed=True)
    assert out.read_bytes()==b"existing copy" and sha(source)==before


def test_entire_plan_rejected_not_partially_written(tmp_path):
    source,plan,out=fixture(tmp_path,second={"sourceText":"不可找到的句子","replacementText":"其他句子"})
    assert edit.dry_run(source,plan)["applicable"]==1
    with pytest.raises(ValueError,match="部分修改"):
        edit.apply_replacements(source,plan,out,confirmed=True)
    assert not out.exists()


def test_duplicate_within_paragraph_rejected(tmp_path):
    source,plan,out=fixture(tmp_path)
    d=Document();d.add_paragraph(SOURCE+SOURCE);d.save(source)
    assert edit.dry_run(source,plan)["applicable"]==0
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,out,confirmed=True)
    assert not out.exists()


def test_ambiguous_paragraphs_require_occurrence(tmp_path):
    source,plan,out=fixture(tmp_path)
    d=Document();d.add_paragraph(SOURCE);d.add_paragraph(SOURCE);d.save(source)
    assert edit.dry_run(source,plan)["applicable"]==0
    rows=json.loads(plan.read_text("utf8"));rows[0]["occurrence"]=2;plan.write_text(json.dumps(rows,ensure_ascii=False),"utf8")
    edit.apply_replacements(source,plan,out,confirmed=True)
    assert review.snapshot(out)[0]==[SOURCE,EDITED]


def test_review_actual_changed_fact_and_output_safety(tmp_path):
    source,plan,out=fixture(tmp_path)
    d=Document();d.add_paragraph(EDITED.replace("4 mg","4 g"));d.save(out)
    old,new=sha(source),sha(out)
    assert review.main([str(source),str(out),"--json",str(source)])==3
    j=tmp_path/"review.json"
    assert review.main([str(source),str(out),"--json",str(j)])==2
    r=json.loads(j.read_text("utf8"))
    assert r["facts"]["lostQuantities"]==["4mg"]
    assert sha(source)==old and sha(out)==new


@pytest.mark.parametrize("old,new", [("mm","cm"),("[","(")])
def test_partial_edit_cannot_change_adjacent_protected_fact(tmp_path,old,new):
    source,plan,out=fixture(tmp_path,source="虚构验收记录为12.5 mm，记录来自纸册[1]。")
    plan.write_text(json.dumps([{"sourceText":old,"replacementText":new}]),"utf8")
    before=sha(source)
    assert edit.dry_run(source,plan)["applicable"]==0
    with pytest.raises(ValueError):edit.apply_replacements(source,plan,out,confirmed=True)
    assert not out.exists() and sha(source)==before
