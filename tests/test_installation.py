"""Validate public entry points without reading an actual user's skill roots."""
from pathlib import Path
import json
import re
import subprocess
import sys

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))
import lcw_doctor
import release


def test_doctor_only_checks_known_names(tmp_path):
    legacy = tmp_path / ".agents" / "skills" / lcw_doctor.OLD
    legacy.mkdir(parents=True)
    (legacy / "SKILL.md").write_text("---\nname: aigc-detox-lcw\n---\n", encoding="utf8")
    (legacy.parent / "other-skill").mkdir()
    entries = list(lcw_doctor.installed(tmp_path))
    assert len(entries) == 1 and not entries[0]["currentSource"]
    assert entries[0]["skill"] == lcw_doctor.OLD
    assert not lcw_doctor.inspect(tmp_path)["ok"]


def test_version_and_skill_links():
    report = lcw_doctor.inspect()
    assert report["ok"] and report["clientRecognition"] == "unverified"
    assert report["version"] in (ROOT / "README.md").read_text("utf8")
    skill = (ROOT / "SKILL.md").read_text("utf8")
    assert report["skill"] == "lcw-writing-check"
    for ref in re.findall(r"\]\(([^)]+)\)", skill):
        assert (ROOT / ref).is_file()


@pytest.mark.parametrize("name", ["private/draft.md", "新论文.docx", "examples/报告.html",
                                  "tests/output.json", "docs/../private.md", ".env"])
def test_disallow_nonrelease_material(name):
    assert not release.allowed(name)


def test_release_detects_modified_file(tmp_path):
    f = tmp_path / "README.md"
    f.write_bytes(b"")
    import hashlib
    line = hashlib.sha256(b"").hexdigest() + "  README.md"
    assert release.verify(tmp_path, line) == {"README.md"}
    f.write_bytes(b"changed")
    with pytest.raises(ValueError):
        release.verify(tmp_path, line)


def test_documented_preflight_and_apply(tmp_path):
    docs = [(ROOT / p).read_text("utf8") for p in ("README.md", "docs/editing.md")]
    samples = [re.findall(r"python -B scripts/lcw_edit\.py .*", text) for text in docs]
    assert samples[0] == samples[1] and len(samples[0]) == 2
    import shlex
    def invoke(example, pinned=None):
        args = shlex.split(example.split(" | ")[0])[1:]
        args[1] = str(ROOT / args[1])
        if pinned:
            assert args[-1] == "$pre.preflightSha256"
            args[-1] = pinned
        proc = subprocess.run([sys.executable, *args], cwd=tmp_path, capture_output=True,
                              encoding="utf8", timeout=60)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)
    plan = json.loads(re.search(r"```json\n(.*?)\n```", docs[0], re.S)[1])
    (tmp_path / "修改计划.json").write_text(json.dumps(plan), encoding="utf8")
    d = Document()
    d.add_paragraph(plan[0]["sourceText"] + "该合成记录专门用于核对文档中的命令，未使用个人文稿。")
    d.save(tmp_path / "原稿.docx")
    pre = invoke(samples[0][0])
    out = invoke(samples[0][1], pre["preflightSha256"])
    assert out["workflowStatus"] == "COMPLETE" and out["preflightPinned"] and out["preflightVerified"]
    assert out["appliedCount"] == 1 and out["trackChanges"]
