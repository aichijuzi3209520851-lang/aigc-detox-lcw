"""Verify the audited release list or regenerate it from the reviewed Git index."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
NAME = "RELEASE-MANIFEST.sha256"
FIXED = {".gitattributes", ".gitignore", ".github/workflows/check.yml", "LICENSE",
         "requirements.txt", "requirements-dev.txt", "本地检测.cmd", "configs/lcw_rules.json",
         "benchmarks/rc3-results.json", "examples/合成演示文稿.docx", "examples/合成演示报告.html",
         "docs/报告预览.png", "docs/paperpass-before-after.png", "tools/switch_skill.ps1"}


def allowed(name):
    return name in FIXED or bool(re.fullmatch(
        r"(?:(?:scripts|tests|tools|benchmarks)/[\w-]+\.py|(?:docs/|references/)?[\w-]+\.md)", name))


def tracked():
    return set(subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
               .decode("utf8").strip("\0").split("\0")) - {NAME}


def generate(names):
    rows = []
    for name in sorted(names):
        if not allowed(name):
            raise ValueError(f"不在发布范围内 {name}")
        blob = subprocess.check_output(["git", "show", ":" + name], cwd=ROOT)
        rows.append(f"{hashlib.sha256(blob).hexdigest()}  {name}\n")
    return "".join(rows)


def verify(root, manifest):
    names = set()
    for line in manifest.splitlines():
        digest, name = line.split("  ", 1)
        if not allowed(name) or name in names:
            raise ValueError(f"非法或重复文件 {name}")
        path = root / name
        if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"文件校验失败 {name}")
        names.add(name)
    if not names:
        raise ValueError("清单为空")
    return names


def main():
    p = argparse.ArgumentParser(description="核对发布文件及 Git 清单")
    p.add_argument("--write", action="store_true", help="从已审核的暂存区重新生成")
    args = p.parse_args()
    target = ROOT / NAME
    if args.write:
        content = generate(tracked())
        verify(ROOT, content)
        target.write_text(content, encoding="utf8", newline="\n")
    files = verify(ROOT, target.read_text("utf8"))
    if (ROOT / ".git").exists():
        delta = tracked() ^ files
        if delta:
            raise ValueError(f"清单与 Git 不符 {sorted(delta)}")
    print(f"{len(files)} files verified")


if __name__ == "__main__":
    main()
