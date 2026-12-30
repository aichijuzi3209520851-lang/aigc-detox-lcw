"""Metrics and production-rule equivalence, using only synthetic text."""
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"benchmarks"))
from evaluate_rc3 import auc, binary, describe, document_score, sort_key, wilson
from aigc_detox_lcw_scan import scan_docx, summarize_local
from lcw_scoring import score_chunks

def make(score,label):
    return {"score":score,"label":label,"coverage":1.0 if score is not None else 0.0,
            "lengthStatus":"normal" if score is not None else "unscored"}

@pytest.mark.parametrize("pos,neg,expected",[
    ([.9,.7],[.2,.4],1.0),([.2,.4],[.9,.7],0.0),([.5],[.5],.5),([], [.5],None),
    ([.1,.7],[.1,.5],.625)])
def test_auroc(pos,neg,expected):
    assert auc(pos,neg)==expected

def test_fixed_thresholds_and_abstentions():
    rows=[make(.8,"human"),make(.1,"human"),make(None,"human"),make(.65,"generated"),
          make(.4,"generated"),make(.0,"generated"),make(None,"generated"),make(.9,"refined")]
    report=binary(rows)
    h=report["human"]; g=report["generated"]
    assert (h["n"],h["scored"],h["unscored"])==(3,2,1)
    assert (g["n"],g["scored"],g["unscored"])==(4,3,1)
    hi=report["thresholds"]["0.65"]
    assert (hi["tp"],hi["fp"],hi["tn"],hi["fn"])==(1,1,1,2)
    assert hi["fpr"]==.5 and hi["tpr"]==.333333
    assert report["thresholds"]["0.3"]["tp"]==2
    assert describe([make(None,"refined")])["thresholds"]["0.65"]["rate"] is None

def test_wilson_and_id_selection():
    assert wilson(0,0) is None
    assert wilson(0,100)[0]==0
    assert wilson(100,100)[1]==1
    assert sort_key({"id":"a","text":"first"},"paper","human")==sort_key({"id":"a","text":"other"},"paper","human")
    assert sort_key({"id":"a"},"paper","human")!=sort_key({"id":"b"},"paper","human")

def test_production_equivalence(tmp_path):
    text=("第一章 工作记录\n"
          "这是用于测试的虚构材料。首先我们检查记录，其次进行核对，最后由作者确认。\n"
          "参考文献\n此处不纳入正文分数。")
    p=tmp_path/"input.txt";p.write_text(text,encoding="utf8")
    scan=scan_docx(p)
    _,summary=summarize_local(scan,score_chunks(scan["chunks"]))
    score,coverage,status=document_score(text)
    assert score==summary["styleScore"]
    assert coverage==summary["coverage"]["coverageRatio"]
    assert status==summary["languageInfo"]["lengthStatus"]
    assert document_score("短段")== (None,0.0,"unscored")

@pytest.mark.parametrize("valid",[True,False])
def test_fetch_checks_pinned_data_before_write(tmp_path,monkeypatch,valid):
    import io,hashlib
    import fetch_sources
    expected=b"synthetic local test"
    payload=expected if valid else b"x"*len(expected)
    source={"repo":"HeraldofLight/C-ReD","commit":fetch_sources.COMMITS["HeraldofLight/C-ReD"],
            "source":"benchmark data/paper/test.csv","local":"cred/paper/test.csv","size":len(expected),
            "sha256":hashlib.sha256(expected).hexdigest(),
            "gitBlob":hashlib.sha1(b"blob "+str(len(expected)).encode()+b"\0"+expected).hexdigest()}
    def response(req,timeout):
        assert req.full_url.startswith("https://raw.githubusercontent.com/HeraldofLight/C-ReD/")
        return io.BytesIO(payload)
    monkeypatch.setattr(fetch_sources,"urlopen",response)
    if valid:
        fetch_sources.fetch(tmp_path,source)
        assert (tmp_path/"cred/paper/test.csv").read_bytes()==expected
    else:
        with pytest.raises(ValueError,match="fingerprints"):
            fetch_sources.fetch(tmp_path,source)
        assert not (tmp_path/"cred").exists()
