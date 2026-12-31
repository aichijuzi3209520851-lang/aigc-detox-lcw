"""Replay only the synthetic examples below. No user manuscript or external service."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lcw_chapters import prepare, select
from lcw_document import ensure_local_path, extract_docx
from lcw_edit import dry_run, write_json
from lcw_facts import difference
from lcw_workflow import run_confirmed, sha


CASES = {
    "计算机": [
        "第一章 运行环境",
        "本研究对两种算法的运行时间进行了测量。本研究对两种算法的内存占用进行了比较。测试在同一台设备上进行。",
        "从表2中可以看出，甲、乙两组的平均响应时间分别为 18 ms 和 23 ms。该结果仅适用于本次测试的输入规模[2]。",
        "第二章 结果的适用范围",
        "该方法显著降低了检索延迟，因而适合部署在不同规模的服务器上。实验记录待补。",
        "先固定输入顺序，再将缓存清空。实验过程中未启用并发请求，也没有采集网络传输时间。",
    ],
    "教育学": [
        "第一章 研究设计",
        "本研究的目的是为了考察不同年级学生在同伴互评中如何使用教师反馈。样本来自同一所学校的两个班级。",
        "本文采用主题分析法，对访谈记录进行了编码，并对各主题的出现次数进行了统计。每份记录仅编码一次。",
        "第二章 结果与讨论",
        "教师的提问集中在作业订正环节。教师的提问集中在作业订正环节。学生则较多地谈到课后互评。",
        "访谈时，一名学生说：“首先要看老师的批注，其次要核对例题，最后再修改答案。”这段话仅代表该生的经历。",
    ],
    "环境工程": [
        "第一章 监测方法",
        "首先，检查流量计的零点。其次，记录进水口和出水口的温度。最后，核对采样瓶编号与记录表是否一致。",
        "本节对过滤前后水样的浊度进行了比较。两次采样间隔为 3 小时，采样期间没有降雨。以上就是本节的主要内容。",
        "第二章 结果分析",
        "采样时水温为 21.5 ℃，流量计读数在采样前后均未改变[3]。仅凭这两次采样还不能判断季节变化。",
        "已有研究表明，滤料粒径会影响出水浊度，但本次观察未记录粒径分布，无法检验这一解释。",
    ],
}


def make_sample(name, path):
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    for line in CASES[name]:
        if line.startswith("第") and "章 " in line:
            doc.add_heading(line, 1)
        else:
            p = doc.add_paragraph()
            p.paragraph_format.first_line_indent = Pt(22)
            p.add_run(line)
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "仅用于检查排版的合成表格"
    doc.sections[0].header.paragraphs[0].text = "软件验收用合成稿"
    doc.save(path)


def replay(root):
    root = ensure_local_path(root)
    root.mkdir(parents=True, exist_ok=False)
    results = {}
    for name in [*CASES, "合成演示文稿"]:
        folder = root / name
        folder.mkdir()
        source = folder / "原稿.docx"
        if name in CASES:
            make_sample(name, source)
        else:
            source.write_bytes((ROOT / "examples" / (name + ".docx")).read_bytes())
        receipt = prepare(source, folder, comments=True)
        review = Path(receipt["folder"])
        plan = folder / "模拟选择.json"
        select(source, review, plan, accept_all=True, expected=receipt["reviewSha256"])
        result = results[name] = {"review": receipt, "stage": "NO_EDITS"}
        if not receipt["suggest"]:
            continue
        pre = dry_run(source, plan, track_changes=True)
        write_json(folder / "预检.json", pre)
        output = folder / "模拟接受.docx"
        state = run_confirmed(source, plan, output, confirmed=True, track_changes=True,
                              preflight=folder / "预检.json", preflight_hash=pre["preflightSha256"])
        result["stage"] = state["workflowStatus"]
        result["workflow"] = state["workflowPath"]
        if state["workflowStatus"] != "COMPLETE":
            raise ValueError(state)
        before, after = (extract_docx(p.read_bytes()) for p in (source, output))
        if sha(source) != receipt["sourceSha256"] or before.table_positions != after.table_positions:
            raise ValueError("原稿或表格位置发生异常变化")
        changed = []
        for i, (a, b) in enumerate(zip(before.body, after.body, strict=True), 1):
            if a != b:
                changed.append(i)
                if any(difference(a, b).values()):
                    raise ValueError(f"{name} 第 {i} 段保护项改变")
        if changed != receipt["suggest"]:
            raise ValueError("实际变化与模拟选择不一致")
        result["localScores"] = [state[k]["styleScore"] for k in ("beforeReport", "afterReport")]
    write_json(root / "合成结果.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="以新目录复验合成稿，模拟选择全部可改项，不接收实际论文。")
    parser.add_argument("output", type=Path)
    replay(parser.parse_args().output)
