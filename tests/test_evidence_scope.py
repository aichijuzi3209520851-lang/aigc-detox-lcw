"""Evidence-scope notices must survive normal reports and the comparison workflow."""
from pathlib import Path
import sys
import pytest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from aigc_detox_lcw_scan import evidence_scope, detect
from lcw_workflow import comparison_scope

@pytest.mark.parametrize('language,length,ratio,status,expected', [
    ('zh','normal',.9,'style_review_only',0),
    ('zh','insufficient_text',.9,'limited',1),
    ('zh','short',.9,'limited',1),
    ('mixed','normal',.9,'limited',1),
    ('en','short',.3,'limited',3),
    ('zh','normal',None,'limited',1),
])
def test_scope(language,length,ratio,status,expected):
    data=evidence_scope({'language':language,'lengthStatus':length},{'coverageRatio':ratio})
    assert data['status']==status and len(data['reasons'])==expected
    assert data['authorshipInference'] is False

def test_comparison_scope_both_limited_and_coverage_delta():
    a={'evidenceScope':evidence_scope({'language':'zh','lengthStatus':'short'},{'coverageRatio':.95}),'coverage':{'coverageRatio':.95}}
    b={'evidenceScope':evidence_scope({'language':'zh','lengthStatus':'normal'},{'coverageRatio':.70}),'coverage':{'coverageRatio':.70}}
    result=comparison_scope(a,b)
    assert result['status']=='limited_comparison' and len(result['warnings'])==2
    assert result['authorshipInference'] is False

def test_comparison_scope_equal_coverage():
    a={'evidenceScope':evidence_scope({'language':'zh','lengthStatus':'normal'},{'coverageRatio':.9}),'coverage':{'coverageRatio':.9}}
    assert comparison_scope(a,a)=={'status':'style_review_only','warnings':[],'authorshipInference':False}

def test_short_document_reports_and_source_unchanged(tmp_path):
    import pymupdf
    src=tmp_path/'short.txt'
    original='这是一份用于软件验证的虚构测试材料，其中包含多项独立记录，需要作者核对并确认。'
    src.write_text(original,encoding='utf8')
    result=detect(src,tmp_path/'out')
    assert result['evidenceScope']['status']=='limited' and result['evidenceScope']['authorshipInference'] is False
    assert '证据范围有限' in Path(result['htmlPath']).read_text('utf8')
    assert not result['pdfError'] and result['pdfPath']
    with pymupdf.open(result['pdfPath']) as pdf:
        assert '证据范围有限' in ''.join(p.get_text() for p in pdf).replace(' ','').replace('\n','')
    assert src.read_text('utf8')==original


def test_coverage_exact_boundary():
    base={'status':'style_review_only','reasons':[]}
    a={'evidenceScope':base,'coverage':{'coverageRatio':.95}}
    b={'evidenceScope':base,'coverage':{'coverageRatio':.85}}
    assert comparison_scope(a,b)['status']=='limited_comparison'
