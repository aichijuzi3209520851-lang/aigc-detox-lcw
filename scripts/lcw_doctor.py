"""Read-only installation checks. Never open a manuscript or start a client."""
from __future__ import annotations

import argparse
import ast
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
ID = "lcw-writing-check"
OLD = "aigc-detox-lcw"
CLIENTS = (".agents", ".codex", ".claude", ".dsh", ".trae-cn", ".trae",
           ".zcode", ".workbuddy", ".config/opencode", ".cursor")


def skill_id(root):
    text = (root / "SKILL.md").read_text("utf-8-sig")
    match = re.search(r"^name:\s*([\w-]+)\s*$", text.split("---", 2)[1], re.M)
    return match[1] if match else None


def installed(home):
    for name in CLIENTS:
        for identifier in (ID, OLD):
            folder = home / name / "skills" / identifier
            if not folder.exists() and not folder.is_symlink():
                continue
            result = {"client": name, "path": str(folder), "registeredAs": identifier}
            try:
                target = folder.resolve(strict=True)
                result.update(source=str(target), skill=skill_id(target),
                              currentSource=target == ROOT)
            except (OSError, ValueError, IndexError, RuntimeError) as exc:
                result.update(error=str(exc), currentSource=False)
            yield result


def inspect(root=ROOT):
    issues = []
    versions = {}
    if sys.version_info < (3, 11):
        issues.append("需要 Python 3.11 或更新版本")
    for package, module in (("python-docx", "docx"), ("reportlab", "reportlab")):
        try:
            versions[package] = importlib.metadata.version(package)
            if not importlib.util.find_spec(module):
                issues.append(f"无法定位 {module}")
        except importlib.metadata.PackageNotFoundError:
            issues.append(f"缺少 {package}")
    identifier = version = None
    try:
        identifier = skill_id(root)
        if identifier != ID:
            issues.append("技能 ID 不匹配")
        tree = ast.parse((root / "scripts/aigc_detox_lcw_scan.py").read_text("utf8"))
        version = next((ast.literal_eval(node.value) for node in tree.body
                        if isinstance(node, ast.Assign) and any(
                            isinstance(k, ast.Name) and k.id == "VERSION" for k in node.targets)), None)
        if not version:
            issues.append("缺少版本号")
        json.loads((root / "configs/lcw_rules.json").read_text("utf8"))
    except (OSError, IndexError, ValueError, SyntaxError) as exc:
        issues.append(str(exc))
    for file in ("lcw_chapters", "lcw_sheet", "lcw_proposals",
                 "lcw_edit", "lcw_review", "lcw_workflow", "lcw_scoring", "lcw_facts",
                 "lcw_strategy", "lcw_pdf", "lcw_io", "lcw_document", "lcw_html", "lcw_semantics"):
        if not (root / "scripts" / (file + ".py")).is_file():
            issues.append(f"缺少 {file}.py")
    return dict(ok=not issues, skill=identifier, version=version, source=str(root),
                python=sys.executable, pythonVersion=sys.version.split()[0],
                dependencies=versions, issues=issues, clientRecognition="unverified")


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核对安装来源、版本、解释器和依赖")
    parser.add_argument("--clients", action="store_true", help="仅检查约定目录下的新旧技能入口")
    args = parser.parse_args(argv)
    report = inspect()
    if args.clients:
        report["clients"] = list(installed(Path.home()))
        report["otherSources"] = sum(not c["currentSource"] or c.get("skill") != ID
                                     for c in report["clients"])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
