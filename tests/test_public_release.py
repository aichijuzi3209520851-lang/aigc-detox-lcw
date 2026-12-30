"""Public release regression: detection-only, selected input, offline report path."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import pymupdf
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/aigc_detox_lcw_scan.py"
sys.path.insert(0,str(ROOT/"scripts"))
from aigc_detox_lcw_scan import detect, ensure_local_path, main
from lcw_scoring import CONFIG

BODY="这是虚构的软件检验记录。测量量为12.5 MHz，条件写在纸上。<script>测试标记</script>应作为原文显示，不得执行。"
HEADING="第一章 记录"

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def create(path):
    if path.suffix==".docx":
        d=Document()
        d.add_heading(HEADING,1)
        for _ in range(3):d.add_paragraph(BODY)
        # A DOCX may contain external relationships. The detector must not fetch them.
        d.part.relate_to("https://example.invalid/never-fetch",RT.HYPERLINK,is_external=True)
        d.save(path)
    else:
        path.write_text(HEADING+"\n"+"\n".join([BODY]*3),"utf8")
    return path

def norm(s):
    return re.sub(r"\s+","",s)


def check_report(out, summary):
    assert set(p.name for p in out.iterdir())=={"写作自检报告.html","写作自检报告.pdf","摘要.json"}
    assert summary["method"]=="local-rules" and "platforms" not in summary and "modelSha256" not in summary
    assert summary["totalChars"]==sum(summary["riskChars"].values())>0
    assert summary["fragmentCount"]==len(summary["segments"])
    assert all("text" not in f for f in summary["segments"])
    h=Path(summary["htmlPath"]).read_text("utf8")
    assert "&lt;script&gt;测试标记&lt;/script&gt;" in h
    assert "connect-src 'none'" in h and "default-src 'none'" in h
    assert not re.search(r'(?:src|href)\s*=\s*["\'](?:https?:|//)',h,re.I)
    assert "低分不证明人工写作" in h and "高分不证明 AI 写作" in h
    assert summary["assessmentScope"]=="writing-style-only"
    assert "维护者" in h and "自行阅读全文" in h and "不担保" in h and "不自动代写" in h
    with pymupdf.open(summary["pdfPath"]) as pdf:
        text=norm("".join(p.get_text() for p in pdf))
        assert norm(BODY) in text and "作者" in text and "不担保" in text
        assert "不上传" in text and "自主修改" in text
        assert all(not p.get_links() for p in pdf)
        assert len(pdf)>=1
    assert "知网" not in h and "万方" not in h and "格子达" not in h


# A separate clean process installs an audit trap before importing the actual
# CLI. Unexpected network or child-process activity is denied and counted.
AUDITED=r"""
import os,sys,runpy,pathlib,json
cli,inp,out,decoy,receipt=sys.argv[1:]
events=[];unexpected=[]
def audit(event,args):
    forbidden=event.startswith("socket.") or event in (
        "urllib.Request","subprocess.Popen","os.system","os.startfile","os.startfile/2")
    if forbidden:
        events.append(event)
        raise PermissionError("audit trap blocked: "+event)
    if event=="open" and args and isinstance(args[0],(str,bytes,os.PathLike)):
        path=os.fsdecode(args[0])
        if pathlib.Path(path).name in (".reportlab_mods",".reportlab_settings",pathlib.Path(decoy).name):
            unexpected.append(pathlib.Path(path).name)
            raise PermissionError("unexpected unrelated file")
sys.addaudithook(audit)
sys.argv=[cli,"detect",inp,"--out-dir",out]
try:
    runpy.run_path(cli,run_name="__main__")
except SystemExit as e:
    code=e.code
else:
    code=0
pathlib.Path(receipt).write_text(json.dumps(dict(events=events,unrelated=unexpected,code=code)),encoding="utf8")
raise SystemExit(code)
"""

@pytest.mark.parametrize("ext",[".docx",".txt",".md"])
def test_complete_cli_with_network_and_file_traps(tmp_path,ext):
    path=create(tmp_path/("合成样稿"+ext)); before=digest(path)
    decoy=tmp_path/"never-open-this-file.txt";decoy.write_text("unrelated sentinel",encoding="utf8")
    out=tmp_path/"output"; receipt=tmp_path/"audit.json"
    proc=subprocess.run([sys.executable,"-B","-c",AUDITED,str(SCRIPT),str(path),str(out),str(decoy),str(receipt)],
        env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONIOENCODING":"utf-8"},capture_output=True,timeout=45)
    assert proc.returncode==0,proc.stderr.decode("utf8","replace")
    proof=json.loads(receipt.read_text("utf8"))
    assert proof=={"events":[],"unrelated":[],"code":0},proof
    assert digest(path)==before
    assert "不会自动代写" in proc.stderr.decode("utf8") and "维护者" in proc.stderr.decode("utf8")
    summary_path=next(out.rglob("摘要.json"))
    summary=json.loads(summary_path.read_text("utf8"))
    assert not summary["pdfError"]
    check_report(summary_path.parent,summary)


@pytest.mark.parametrize("args",[
    ["rewrite"],["apply"],["compare"],["score"],["scan"],["report"],["features"],
    ["detect","fake.docx","--profile","fake.json"],["detect","fake.docx","--mode","bert"],
    ["detect","fake.docx","--open"]
])
def test_only_detection_command(args):
    with pytest.raises(SystemExit) as exc:main(args)
    assert exc.value.code!=0


def test_selected_paths_and_fresh_output(tmp_path):
    f=create(tmp_path/"source.txt");before=digest(f)
    with pytest.raises(ValueError,match="输出位置"):detect(f,f)
    assert digest(f)==before
    a=detect(f,tmp_path/"report"); b=detect(f,tmp_path/"report")
    assert a["styleScore"]==b["styleScore"] and a["segments"]==b["segments"]
    assert a["htmlPath"]!=b["htmlPath"] and digest(f)==before


@pytest.mark.skipif(os.name!="nt",reason="Windows network path policy")
def test_unc_rejected_before_any_read(tmp_path):
    with pytest.raises(ValueError,match="网络"):
        ensure_local_path(Path(r"\\example.invalid\private\doc.txt"))


def test_invalid_or_empty_input_generates_no_report(tmp_path):
    p=tmp_path/"empty.txt";p.write_text("",encoding="utf8")
    assert main(["detect",str(p),"--out-dir",str(tmp_path/"r")])!=0
    assert not (tmp_path/"r").exists()
    p.write_bytes(b"\xff\xfe\x00")
    assert main(["detect",str(p),"--out-dir",str(tmp_path/"r")])!=0
    assert not (tmp_path/"r").exists()


def test_long_pdf_positions_and_page_bounds(tmp_path):
    p=tmp_path/"long.txt"
    texts=[f"第{i+1}条虚构记录。"+BODY for i in range(23)]
    p.write_text(HEADING+"\n"+"\n".join(texts),"utf8")
    summary=detect(p,tmp_path/"report")
    assert summary["pdfPath"]
    with pymupdf.open(summary["pdfPath"]) as pdf:
        assert len(pdf)>2
        text=norm("".join(pg.get_text() for pg in pdf))
        for s in texts:assert norm(s) in text
        for pg in pdf:
            assert norm("风格提示分不是 AI 生成概率") in norm(pg.get_text())
            for block in pg.get_text("dict")["blocks"]:
                if "lines" in block:
                    for line in block["lines"]:
                        for span in line["spans"]:
                            x0,y0,x1,y1=span["bbox"]
                            # The intentionally restored original 8.5mm page-head
                            # banner places only its brand/page-number closer to
                            # the top edge. All actual report content retains the
                            # normal safe margins; nothing may cross the banner.
                            if y0 < 15:
                                assert (norm(span["text"]) == "橘子中文写作自检" or
                                        re.fullmatch(r"第\d+页",norm(span["text"])))
                                assert y0>=5 and y1<=26
                            else:
                                assert y0>=15
                            assert x0>=40 and x1<=pg.rect.width-40 and y1<=pg.rect.height-8


def test_pdf_failure_retains_html(tmp_path,monkeypatch):
    import lcw_pdf
    f=create(tmp_path/"test.txt")
    def fail(*args,**kwargs):
        raise RuntimeError("test dependency failure")
    monkeypatch.setattr(lcw_pdf,"render_local_pdf",fail)
    result=detect(f,tmp_path/"report")
    assert not result["pdfPath"] and "test dependency failure" in result["pdfError"]
    assert Path(result["htmlPath"]).is_file()
