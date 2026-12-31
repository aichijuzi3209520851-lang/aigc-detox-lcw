"""Shared validation for local JSON and output paths."""
from pathlib import Path


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 有重复字段")
    return result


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
