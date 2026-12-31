"""Adversarial plan changes and in-memory simulation using synthetic documents."""
from pathlib import Path
import sys
import json

from docx import Document
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lcw_edit as edit
from lcw_review import snapshot

BODY = "维护小组先登记接收单元的离线记录，再登记发送单元的实测状态，最后统一本次记录的标记。"


def sample(folder, pairs=(("维护小组", "复核小组"),)):
    source, plan, out = (folder / n for n in ("原稿.docx", "计划.json", "副本.docx"))
    doc = Document()
    doc.add_paragraph(BODY)
    doc.save(source)
    plan.write_text(json.dumps([dict(sourceText=a, replacementText=b) for a, b in pairs],
                               ensure_ascii=False), encoding="utf8")
    return source, plan, out


@pytest.mark.parametrize("changed", [
    "source", "plan", "terms", "track", "receipt", "missing", "half-bound", "none"
])
def test_cli_requires_matching_preflight(tmp_path, changed, capsys):
    source, plan, out = sample(tmp_path)
    receipt = tmp_path / "预检.json"
    options = ["--track-changes", "--protect-terms", "接收单元"]
    assert edit.main(["dry-run", str(source), str(plan), "--out-json", str(receipt), *options]) == 0
    pre = json.loads(receipt.read_text("utf8"))
    capsys.readouterr()
    assert pre["trackChanges"] and pre["protectTermCount"] == 1
    assert "接收单元" not in str(pre) and "维护小组" not in str(pre)
    binding = ["--preflight", str(receipt)]
    if changed == "source":
        d = Document(source)
        d.add_paragraph("另增的一段说明文字。")
        d.save(source)
    elif changed == "plan":
        plan.write_text(plan.read_text("utf8").replace("复核小组", "审核小组"), encoding="utf8")
    elif changed == "track":
        options.pop(0)
    elif changed == "terms":
        options[-1] = "发送单元"
    elif changed == "receipt":
        pre["items"][0]["selected"]["start"] += 1
        receipt.write_text(json.dumps(pre), encoding="utf8")
    elif changed == "missing":
        binding = []
    elif changed == "half-bound":
        binding = ["--expected-source-sha256", pre["sourceSha256"]]
    prior = source.read_bytes(), plan.read_bytes()
    status = edit.main(["apply", str(source), str(plan), "--out", str(out),
                        "--confirmed", *binding, *options])
    assert (source.read_bytes(), plan.read_bytes()) == prior
    if changed != "none":
        assert status == 1 and not out.exists() and not (tmp_path / "report").exists()
    else:
        assert status == 0 and snapshot(out)[0] == [BODY.replace("维护小组", "复核小组")]
        result = json.loads(capsys.readouterr().out)
        assert result["preflightVerified"] and result["workflowStatus"] == "COMPLETE"


@pytest.mark.parametrize("track", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
def test_original_anchors_survive_inserted_duplicate(tmp_path, track, reverse):
    pairs = [("接收单元", "发送单元"), ("发送单元", "校验单元")]
    source, plan, out = sample(tmp_path, pairs[::-1] if reverse else pairs)
    receipt = tmp_path / "preview.json"
    pre = edit.dry_run(source, plan, track_changes=track)
    assert pre["applicable"] == pre["total"] == 2
    edit.write_json(receipt, pre)
    edit.apply_replacements(source, plan, out, confirmed=True, track_changes=track, preflight=receipt)
    assert snapshot(out)[0] == [BODY.replace("发送单元", "校验单元").replace("接收单元", "发送单元")]


def test_combined_protection_and_no_visible_change(tmp_path):
    # Together, these two edits would introduce a new protected term.
    source, plan, out = sample(tmp_path, [("维护", "审核"), ("小组", "小队")])
    pre = edit.dry_run(source, plan, protect=["审核小队"])
    assert pre["applicable"] < 2
    with pytest.raises(ValueError):
        edit.apply_replacements(source, plan, out, confirmed=True, protect=["审核小队"])
    assert not out.exists()
    source, plan, _ = sample(tmp_path, [("维护", "维护")])
    assert "no_visible_change" in edit.dry_run(source, plan)["items"][0]["issues"]


def test_plan_change_during_report_generation(tmp_path, monkeypatch):
    import lcw_workflow as workflow
    source, plan, out = sample(tmp_path)
    original = workflow.verified_report

    def change_after_report(*args, **kwargs):
        result = original(*args, **kwargs)
        plan.write_text("[]", encoding="utf8")
        return result

    monkeypatch.setattr(workflow, "verified_report", change_after_report)
    res = workflow.run_confirmed(source, plan, out, confirmed=True)
    assert not out.exists() and res["workflowStatus"] == "INCOMPLETE"
    assert "预检后" in res["error"]


def test_single_document_index(tmp_path, monkeypatch):
    source, plan, _ = sample(tmp_path, [("维护", "核验"), ("发送单元", "记录装置"), ("离线", "本地")])
    before = edit.all_paragraphs
    calls = []

    def count(doc):
        calls.append(1)
        return before(doc)

    monkeypatch.setattr(edit, "all_paragraphs", count)
    assert edit.dry_run(source, plan)["applicable"] == 3
    assert len(calls) == 1


def test_pinned_preflight_blocks_replaced_receipt_and_plan(tmp_path, capsys):
    source, plan, out = sample(tmp_path)
    receipt = tmp_path / "preview.json"
    assert edit.main(["dry-run", str(source), str(plan), "--out-json", str(receipt)]) == 0
    pin = json.loads(capsys.readouterr().out)["preflightSha256"]
    plan.write_text(plan.read_text("utf8").replace("复核小组", "审核小组"), encoding="utf8")
    changed = edit.dry_run(source, plan)
    receipt.write_text(json.dumps(changed), encoding="utf8")
    args = ["apply", str(source), str(plan), "--out", str(out), "--preflight", str(receipt),
            "--confirmed", "--expected-preflight-sha256"]
    assert edit.main([*args, pin]) == 1
    assert "已批准" in capsys.readouterr().err and not out.exists()
    assert edit.main([*args, changed["preflightSha256"]]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["preflightPinned"] and result["preflightSha256"] == changed["preflightSha256"]
    assert snapshot(out)[0] == [BODY.replace("维护小组", "审核小组")]


@pytest.mark.parametrize("track", [True, False])
def test_adjacent_edits_preserve_original_spans(tmp_path, track):
    source, plan, out = sample(tmp_path, [("维护", "现场复核"), ("小组", "员")])
    pre = edit.dry_run(source, plan, track_changes=track)
    receipt = tmp_path / "receipt.json"
    edit.write_json(receipt, pre)
    edit.apply_replacements(source, plan, out, confirmed=True, track_changes=track,
                            preflight=receipt, preflight_hash=pre["preflightSha256"])
    assert snapshot(out)[0] == [BODY.replace("维护小组", "现场复核员")]
