"""Regression fixtures for scope omissions, Word-managed content and partial reports."""
import json
import sys
import hashlib
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import aigc_detox_lcw_scan as scan
import lcw_edit as edit
import lcw_workflow as flow
import lcw_review as review

def make(tag, text=None, attrs=None):
    e=OxmlElement("w:"+tag)
    if text is not None:
        e.text=text
    for key,value in (attrs or {}).items():
        e.set(qn("w:"+key),value)
    return e

def put_wrapper(p,tag,text,attrs=None):
    w=make(tag,attrs=attrs); r=make("r")
    r.append(make("t",text)); w.append(r); p._p.append(w)
    return w

def mark(p,kind):
    r=make("r"); r.append(make("fldChar",attrs={"fldCharType":kind}))
    p._p.append(r)

@pytest.mark.parametrize("kind",["hyperlink","fldSimple","ins","complex-field","cross-paragraph-field","superscript","footnote"])
def test_managed_text_rejected_but_nearby_plain_prose_editable(tmp_path,kind):
    d=Document(); p=d.add_paragraph()
    if kind=="cross-paragraph-field":
        mark(p,"begin"); p=d.add_paragraph()
    else:
        p.add_run("这是一段虚构的记录说明。")
    if kind in ("hyperlink","fldSimple","ins"):
        attrs={"instr":" DATE "} if kind=="fldSimple" else {}
        put_wrapper(p,kind,"关联说明",attrs)
    elif kind in ("complex-field","cross-paragraph-field"):
        if kind=="complex-field":
            mark(p,"begin")
        mark(p,"separate");p.add_run("关联说明");mark(p,"end")
    elif kind=="superscript":
        p.add_run("关联说明").font.superscript=True
    else:
        r=p.add_run("关联说明");r._r.append(make("footnoteReference",attrs={"id":"2"}))
    p.add_run("。这是另外一条重复的记录说明。")
    source=tmp_path/"source.docx";plan=tmp_path/"plan.json";out=tmp_path/"copy.docx";d.save(source)
    h=hashlib.sha256(source.read_bytes()).hexdigest()
    def set_plan(a,b):
        plan.write_text(json.dumps([{"sourceText":a,"replacementText":b}],ensure_ascii=False),"utf8")
    set_plan("关联说明","替换文字")
    pre=edit.dry_run(source,plan)
    assert pre["applicable"]==0 and "protected_word_structure" in pre["items"][0]["issues"]
    with pytest.raises(ValueError):
        edit.apply_replacements(source,plan,out,confirmed=True)
    assert not out.exists()
    set_plan("这是另外一条重复的记录说明。","这是另外一条记录。")
    assert edit.dry_run(source,plan)["applicable"]==1
    edit.apply_replacements(source,plan,out,confirmed=True)
    doc=Document(out)
    result=review.snapshot(out)[0]
    assert "关联说明" in "".join(result) and "这是另外一条记录。" in "".join(result)
    assert hashlib.sha256(source.read_bytes()).hexdigest()==h
    # Relevant structure count unchanged, including existing revisions.
    for tag in ("fldChar","fldSimple","hyperlink","ins","vertAlign","footnoteReference"):
        assert len(list(d.element.iter(qn("w:"+tag))))==len(list(doc.element.iter(qn("w:"+tag))))

def test_full_span_keeps_unchanged_link_and_edits_plain_text(tmp_path):
    d=Document();p=d.add_paragraph("这是重复的说明。")
    w=put_wrapper(p,"hyperlink","链接内容")
    p.add_run("。记录无误。")
    original=scan.paragraph_element_text(p._p)
    from lxml import etree
    old=etree.tostring(w)
    assert edit.apply_to_paragraph(p._p,original,original.replace("重复的",""))
    assert scan.paragraph_element_text(p._p)==original.replace("重复的","")
    assert etree.tostring(w)==old

def test_hidden_move_and_deleted_text_not_counted():
    d=Document();p=d.add_paragraph("现在的文字。")
    put_wrapper(p,"moveFrom","旧位置内容")
    put_wrapper(p,"del","已删除内容")
    put_wrapper(p,"moveTo","新位置内容")
    assert scan.paragraph_element_text(p._p)=="现在的文字。新位置内容"

def test_coverage_counts_and_report(tmp_path):
    source=tmp_path/"scope.docx";d=Document()
    d.add_heading("第一章 工作记录",1)
    body="这是正常的虚构工作记录。按照要求完成检查，记录内容以实际结果为准。"
    d.add_paragraph(body)
    t=d.add_table(rows=1,cols=1);t.cell(0,0).text="这是表格内的虚构记录，默认排除但仍应计入覆盖范围。"
    d.add_paragraph("短段")
    d.add_paragraph("参考文献")
    d.add_paragraph("此处参考文献默认排除。")
    d.add_paragraph("附录 A 测试")
    d.add_paragraph("这里是附录中的正文，参考文献后默认不分析。")
    d.save(source)
    result=scan.detect(source,tmp_path/"report")
    c=result["coverage"]
    assert c["analyzedChars"]==result["totalChars"]==scan.count_chars(body)
    assert c["excludedTableChars"]==scan.count_chars(t.cell(0,0).text)
    expected=sum(scan.count_chars(x) for x in review.snapshot(source)[1])
    assert c["extractedChars"]==expected
    assert c["excludedChars"]+c["analyzedChars"]==expected
    assert sum(x["excludedChars"] for x in c["excludedSections"])+c["excludedTableChars"]==c["excludedChars"]
    page=Path(result["htmlPath"]).read_text("utf8")
    assert "未检测不等于低风险" in page and "查看未纳入的段落编号" in page
    import pymupdf
    with pymupdf.open(result["pdfPath"]) as pdf:
        text="".join(p.get_text() for p in pdf)
        assert "检测覆盖" in text
    with_table=scan.scan_docx(source,include_tables=True)["coverage"]
    assert with_table["extractedChars"]==expected and with_table["excludedTableChars"]==0

def test_pdf_failure_is_nonzero_at_public_cli(tmp_path,monkeypatch,capsys):
    source=tmp_path/"text.txt"
    source.write_text("这是一段虚构的工作说明。纸片质量和观测记录均由作者核对。","utf8")
    import lcw_pdf
    def fail(*args,**kwargs):
        raise RuntimeError("mock PDF failure")
    monkeypatch.setattr(lcw_pdf,"render_local_pdf",fail)
    code=scan.main(["detect",str(source),"--out-dir",str(tmp_path/"reports")])
    out=capsys.readouterr()
    status=json.loads(out.out)
    assert code==2 and Path(status["htmlPath"]).is_file()
    assert status["pdfPath"]=="" and "部分生成" in out.err

def test_comparison_highlights_actual_changes_and_escapes_markup(tmp_path):
    before=tmp_path/"before.docx";after=tmp_path/"after.docx"
    d=Document();d.add_paragraph("这是一份虚构记录。旧说明 <script>文本</script> 仅用于测试。");d.save(before)
    d=Document();d.add_paragraph("这是一份虚构记录。新说明 <script>文本</script> 仅用于测试。");d.save(after)
    result=flow.report_pair(before,after,tmp_path/"reports")
    assert result["workflowStatus"]=="COMPLETE"
    page=Path(result["comparisonHtml"]).read_text("utf8")
    assert "实际正文修改（1 组）" in page and "<del>旧</del>" in page and "<ins>新</ins>" in page
    assert "&lt;script&gt;" in page and "<script>" not in page
    assert "原文" not in json.loads(Path(result["comparisonJson"]).read_text("utf8"))

def test_new_body_not_silently_marked_review():
    old=["这是虚构的文本说明。按照纸册记录开展复核。"]
    new=old+["这是添加的一段未经核实的说明。需要作者检查是否属于其原始资料。"]
    assert review.verdict_of(review.compare(old,new))[0]=="CHECK"

@pytest.mark.skipif(sys.platform!="win32",reason="Windows launcher")
def test_windows_launcher_prefers_installed_environment(tmp_path):
    import os, shutil, subprocess
    local=tmp_path/"isolated project"; local.mkdir()
    for name in ("scripts","configs"):
        shutil.copytree(ROOT/name,local/name,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    shutil.copyfile(ROOT/"本地检测.cmd",local/"launch.cmd")
    shutil.copyfile(ROOT/"examples"/"合成演示文稿.docx",local/"sample.docx")
    # Create a real offline venv using the already present test dependencies.
    subprocess.run([sys.executable,"-B","-m","venv","--without-pip","--system-site-packages",str(local/".venv")],check=True,timeout=60)
    trap=tmp_path/"trap";trap.mkdir()
    (trap/"python.cmd").write_text("@exit /b 99\n",encoding="ascii")
    env=dict(os.environ,PATH=str(trap)+os.pathsep+os.environ["PATH"])
    proc=subprocess.run([os.environ["COMSPEC"],"/d","/c","launch.cmd","sample.docx"],cwd=local,env=env,input=b"\n",capture_output=True,timeout=60)
    assert proc.returncode==0,(proc.stdout,proc.stderr)
    result=json.loads(next((local/"report").rglob("摘要.json")).read_text("utf8"))
    assert result["version"]=="1.0.0-public-rc3" and result["fragmentCount"]==7
    assert Path(result["pdfPath"]).is_file()
    bad=subprocess.run([os.environ["COMSPEC"],"/d","/c","launch.cmd","missing.docx"],cwd=local,env=env,input=b"\n",capture_output=True,timeout=60)
    assert bad.returncode==1
