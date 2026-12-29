"""Reject output paths that point to inputs, including hard links on Windows."""
from pathlib import Path


def require_distinct_output(output, *protected, fresh=False):
    if output is None:
        return
    path = Path(output)
    for other in protected:
        if other is None:
            continue
        other = Path(other)
        if path.resolve() == other.resolve() or (path.exists() and other.exists() and path.samefile(other)):
            raise ValueError("输出文件与输入或其他输出重名，已停止以保护原件")
    if fresh and path.exists():
        raise ValueError("输出文件已存在，请另取新文件名以保留现有文稿")
