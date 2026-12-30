#!/usr/bin/env python3
"""Local editing/report workflow: all deliverables or an explicit incomplete result."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import sys
from datetime import datetime
from pathlib import Path

from aigc_detox_lcw_scan import detect, ensure_local_path, write_json, PRIVACY_NOTICE
from lcw_io import require_distinct_output
from lcw_review import snapshot, compare, verdict_of


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report_root(root, *protected):
    root = ensure_local_path(root)
    for path in protected:
        if path is not None and (root == path or path in root.parents):
            raise ValueError("报告目录不能占用文稿、计划或输出文件路径")
    if root.exists() and not root.is_dir():
        raise ValueError("报告位置必须是目录")
    folder = root / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def verified_report(path, folder, expected_sha, state, key):
    result = detect(path, folder)
    state[key] = {k: result[k] for k in (
        "htmlPath", "pdfPath", "summaryPath", "pdfError", "sourceSha256",
        "styleScore", "flaggedRatio", "totalChars", "fragmentCount", "coverage", "evidenceScope")}
    if result["sourceSha256"] != expected_sha or sha(path) != expected_sha:
        raise ValueError("检测时文稿发生变化，不能将报告用于本次复检")
    for k in ("htmlPath", "pdfPath", "summaryPath"):
        if not result[k] or not Path(result[k]).is_file() or not Path(result[k]).stat().st_size:
            raise ValueError("缺少 " + k + "；" + result.get("pdfError", ""))
    if result["pdfError"]:
        raise ValueError(result["pdfError"])
    return result


def compare_documents(before, after, protect):
    a, aa = snapshot(before)
    b, bb = snapshot(after)
    data = compare(a, b, protect, all_before=aa, all_after=bb)
    verdict, problems = verdict_of(data)
    return data | {"verdict": verdict, "problems": problems,
        "note": "本地提示分不是 AI 率；事实护栏不证明事实真伪，需作者通读并核实。"}


def changed_paragraphs_html(before_lines, after_lines, alignment):
    """Local-only readable change list, with all content escaped and no raw text in JSON."""
    blocks = []
    for row in alignment:
        i, j = row["beforeId"], row["afterId"]
        old = before_lines[i-1] if i else ""
        new = after_lines[j-1] if j else ""
        if old == new:
            continue
        a, b = [], []
        # Bound the cost of character-level diffs on pathological very long
        # paragraphs; still display their complete text in both columns.
        if max(len(old), len(new)) > 4000:
            a.append("<del>"+html.escape(old)+"</del>")
            b.append("<ins>"+html.escape(new)+"</ins>")
        else:
            for op,x,y,u,v in difflib.SequenceMatcher(None,old,new,autojunk=True).get_opcodes():
                s,t=html.escape(old[x:y]),html.escape(new[u:v])
                a.append(s if op=="equal" else "<del>"+s+"</del>" if s else "")
                b.append(t if op=="equal" else "<ins>"+t+"</ins>" if t else "")
        head=f"正文段 {i if i else '新增'} → {j if j else '删除'}"
        blocks.append(f'<details class="change"><summary>{head}</summary><div class="pair"><div><b>改前</b><p>{"".join(a) or "（无）"}</p></div><div><b>改后</b><p>{"".join(b) or "（无）"}</p></div></div></details>')
    return f'<h2>实际正文修改（{len(blocks)} 组）</h2><p>按非空正文段顺序近似对齐；展开查看删改和新增文字。表格默认不在此逐段对照范围内，但仍参与事实核对。</p>' + ("".join(blocks) or "<p>未发现提取正文文字变化。</p>")


def comparison_scope(before, after):
    """Warn when the analyzed ranges differ; a score change is not a quality verdict."""
    warnings = []
    for name, report in (("改前", before), ("改后", after)):
        scope = report.get("evidenceScope")
        if scope is None:
            warnings.append(name + "未提供证据范围，需核对报告版本")
        elif scope["status"] == "limited":
            warnings.extend(name + "：" + reason for reason in scope["reasons"])
    a,b = before["coverage"].get("coverageRatio"), after["coverage"].get("coverageRatio")
    if a is None or b is None or abs(a-b) >= 0.10 - 1e-12:
        warnings.append("改前与改后检测覆盖率差异达到 10 个百分点或覆盖率未知，不宜直接比较提示分")
    return {"status": "limited_comparison" if warnings else "style_review_only",
            "warnings": warnings, "authorshipInference": False}


def comparison_html(folder, before, after, diff, before_lines=(), after_lines=()):
    esc = html.escape
    def href(report, name):
        return esc(Path(report[name]).relative_to(folder).as_posix(), quote=True)
    def metric(name, field, fmt):
        return "<tr><th>" + name + "</th><td>" + fmt(before[field]) + "</td><td>" + fmt(after[field]) + "</td></tr>"
    def coverage_text(report):
        value = report["coverage"].get("coverageRatio")
        return "未知" if value is None else f"{value:.1%}"
    metrics = "".join((
        metric("本地风格提示分 / 100", "styleScore", lambda x: f"{100*x:.1f}"),
        metric("中高提示字符占比", "flaggedRatio", lambda x: f"{100*x:.1f}%"),
        metric("纳入正文字符", "totalChars", str),
        metric("片段数", "fragmentCount", str),
        f'<tr><th>检测覆盖率（已提取字符）</th><td>{coverage_text(before)}</td><td>{coverage_text(after)}</td></tr>'))
    review_scope = comparison_scope(before, after)
    scope_warning = "".join("<li>"+esc(p)+"</li>" for p in review_scope["warnings"])
    problems = "".join("<li>"+esc(p)+"</li>" for p in diff["problems"]) or "<li>当前护栏未提示需额外核对的变化。</li>"
    def show(items):
        return "、".join(esc(str(item)) for item in items) or "无"
    fact_rows = "".join(
        f"<tr><th>{label}</th><td>{show(diff['facts']['lost'+key])}</td>"
        f"<td>{show(diff['facts']['added'+key])}</td></tr>"
        for key, label in (("Numbers", "数字"), ("Quantities", "数值与单位"),
                           ("Citations", "引用"), ("Models", "模型及保护词")))
    moved = show(diff["facts"]["movedFacts"])
    semantic_rows = "".join(f"<tr><td>{row['beforeId']} → {row['afterId']}</td>"
                            f"<td>{esc(w['category'])}</td><td>{w['before']} → {w['after']}</td></tr>"
                            for row in diff["alignment"] for w in row.get("semanticWarnings", []))
    semantic_table = ("<h2>表达含义复核线索</h2><p>下表是词语出现次数变化，不是语义错误的证明。</p>"
                      "<table><thead><tr><th>正文段号（改前 → 改后）</th><th>线索</th><th>次数</th></tr></thead>"
                      "<tbody>" + semantic_rows + "</tbody></table>") if semantic_rows else ""
    associations = diff.get("quantityAssociationWarnings", [])
    association_rows = "".join(
        f"<tr><td>{w['beforeParagraph']} → {w['afterParagraph']}</td>"
        f"<td>{w['beforeClause']} → {w['afterClause']}</td>"
        f"<td>{esc(w['beforeQuantity'])}</td><td>{esc(w['afterQuantity'])}</td></tr>"
        for w in associations)
    association_table = ("<h2>对象与数值的对应关系复核</h2>"
                         "<p>同一段的数值虽保留，但在可匹配分句中的分配发生变化。"
                         "段号包含表格；分句号为标点切分位置。仅供人工核对，不证明事实错误。</p>"
                         "<table><thead><tr><th>提取段号（改前 → 改后）</th><th>分句号（改前 → 改后）</th>"
                         "<th>改前数值</th><th>改后数值</th></tr></thead>"
                         "<tbody>" + association_rows + "</tbody></table>") if associations else ""
    changes=changed_paragraphs_html(before_lines,after_lines,diff["alignment"]) if before_lines or after_lines else ""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>橘子中文写作自检 · 前后对比</title><style>
body{{font:16px/1.7 'Microsoft YaHei',sans-serif;color:#182439;background:#f4f7fc;margin:0}}
main{{max-width:920px;margin:36px auto;padding:30px;background:white;border:1px solid #d9e2f0}}
h1{{color:#194aca}} table{{border-collapse:collapse;width:100%}} th,td{{text-align:left;border:1px solid #d9e2f0;padding:12px}}
thead{{background:#edf2ff}} td{{overflow-wrap:anywhere}} a{{color:#194aca}} .note{{background:#f3f6fd;padding:16px}}
.change{{border:1px solid #d9e2f0;margin:10px 0;padding:12px;border-radius:6px}} summary{{cursor:pointer;color:#194aca;font-weight:bold}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:10px 0}} .pair div{{min-width:0;background:#f7f9fc;padding:12px}} .pair p{{white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0}}
del{{background:#ffdfdf;color:#8c2424}} ins{{background:#d8f3e0;color:#17582e;text-decoration:none}}
@media(max-width:640px){{main{{margin:6px;padding:14px}}.pair{{grid-template-columns:1fr}}}}
</style><main><h1>橘子中文写作自检 · 前后对比</h1>
<p class="note">本地规则提示不是 AI 写作率、身份鉴定或任何平台的检测结论。分数变化不是通过标准；请自行阅读全文、核对事实。</p>
{"<p><b>对比范围有限</b></p><ul>"+scope_warning+"</ul>" if scope_warning else ""}
<table><thead><tr><th>指标</th><th>改前</th><th>改后</th></tr></thead><tbody>{metrics}</tbody></table>
<p>覆盖范围以各报告为准，未纳入的文字不等于低提示；低分不证明人工写作，高分不证明 AI 写作。覆盖变化时不能只比较分数。</p>
<p>改前：<a href="{href(before, "htmlPath")}">逐段 HTML 报告</a> · <a href="{href(before, "pdfPath")}">PDF 报告</a></p>
<p>改后：<a href="{href(after, "htmlPath")}">逐段 HTML 报告</a> · <a href="{href(after, "pdfPath")}">PDF 报告</a></p>
<h2>事实及内容复核：{esc(diff["verdict"])}</h2><ul>{problems}</ul>
<p>以下为规则识别到的文本差异；可能受格式、重复次数或语境影响，不代表事实一定错误。</p>
<table><thead><tr><th>保护内容</th><th>改后缺少</th><th>改后新增</th></tr></thead><tbody>{fact_rows}</tbody></table>
<p>可能跨段移动的保护内容：{moved}</p>{association_table}{semantic_table}
{changes}
<p>详细数据见 <a href="前后对比.json">前后对比.json</a>。报告可能含私人内容，请仅保存在本机。</p></main></html>"""


def finish_pair(before, after, folder, state, before_result, before_hash, after_hash, protect):
    state["stage"] = "改后检测及 HTML/PDF 报告"
    after_result = verified_report(after, folder / "改后报告", after_hash, state, "afterReport")
    state["stage"] = "前后对比"
    diff = compare_documents(before, after, protect)
    diff["comparisonScope"] = comparison_scope(before_result, after_result)
    old_lines, _ = snapshot(before)
    new_lines, _ = snapshot(after)
    if sha(before) != before_hash or sha(after) != after_hash:
        raise ValueError("文稿在前后对比期间发生变化，请重新检测")
    json_path = folder / "前后对比.json"
    html_path = folder / "前后对比.html"
    write_json(json_path, diff)
    with html_path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(comparison_html(folder, before_result, after_result, diff, old_lines, new_lines))
    state.update(comparisonHtml=str(html_path), comparisonJson=str(json_path),
                 verdict=diff["verdict"], problems=diff["problems"], comparisonScope=diff["comparisonScope"],
                 quantityAssociationWarningCount=len(diff["quantityAssociationWarnings"]),
                 stage="全部报告与对比已生成", workflowStatus="COMPLETE")


def finalize(folder, state):
    path = folder / "流程结果.json"
    state["workflowPath"] = str(path)
    write_json(path, state)
    return state


def run_confirmed(source, plan, output, *, confirmed, track_changes=False, protect=(),
                  source_hash=None, plan_hash=None, reports_dir=None):
    from lcw_edit import dry_run, apply_replacements, read_inputs
    source, plan, output = map(ensure_local_path, (source, plan, output))
    if not confirmed:
        raise ValueError("必须先确认具体修改计划")
    require_distinct_output(output, source, plan, fresh=True)
    if output.suffix.lower() != ".docx":
        raise ValueError("新副本必须为 DOCX")
    pre = dry_run(source, plan, protect)
    if pre["applicable"] != pre["total"]:
        raise ValueError("修改预检未通过，未写出副本")
    if source_hash is not None and source_hash.lower() != pre["sourceSha256"]:
        raise ValueError("原稿 SHA256 已变化，须重新预检和确认")
    if plan_hash is not None and plan_hash.lower() != pre["planSha256"]:
        raise ValueError("修改计划 SHA256 已变化，须重新预检和确认")
    _, items, checked_source, checked_plan = read_inputs(source, plan, protect)
    if (checked_source, checked_plan) != (pre["sourceSha256"], pre["planSha256"]):
        raise ValueError("预检后的文件已变化，请重新确认")
    all_protect = items[0].protectTerms
    before_hash = pre["sourceSha256"]
    folder = report_root(reports_dir or output.parent / "report", source, plan, output)
    state = {"workflowStatus":"INCOMPLETE", "stage":"改前检测及 HTML/PDF 报告",
             "outputPath":None, "reportFolder":str(folder)}
    try:
        a = verified_report(source, folder / "改前报告", before_hash, state, "beforeReport")
        state["stage"] = "已确认的修改"
        applied = apply_replacements(source, plan, output, confirmed=True,
            track_changes=track_changes, protect=protect, source_hash=before_hash,
            plan_hash=pre["planSha256"])
        state.update(applied)
        finish_pair(source, output, folder, state, a, before_hash, sha(output), all_protect)
    except Exception as exc:
        state["error"] = str(exc)
    return finalize(folder, state)


def report_pair(before, after, reports_dir=None, protect=()):
    """For an existing modified document; never reapply the edit or overwrite either input."""
    before, after = map(ensure_local_path, (before, after))
    if any(p.suffix.lower() != ".docx" or not p.is_file() for p in (before, after)):
        raise ValueError("请选择存在的本机 DOCX 原稿和修改稿")
    require_distinct_output(after, before)
    before_hash, after_hash = sha(before), sha(after)
    folder = report_root(reports_dir or after.parent / "report", before, after)
    state = {"workflowStatus":"INCOMPLETE", "stage":"改前检测及 HTML/PDF 报告",
             "outputPath":str(after), "reportFolder":str(folder), "existingCopy":True}
    try:
        a = verified_report(before, folder / "改前报告", before_hash, state, "beforeReport")
        finish_pair(before, after, folder, state, a, before_hash, after_hash, protect)
    except Exception as exc:
        state["error"] = str(exc)
    return finalize(folder, state)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="为已有修改稿补齐改前、改后 HTML/PDF 和可阅读前后对比，不修改文稿")
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--reports-dir", type=Path)
    p.add_argument("--protect-terms", nargs="+", default=[])
    args = p.parse_args(argv)
    print(PRIVACY_NOTICE, file=sys.stderr)
    try:
        result = report_pair(args.before, args.after, args.reports_dir, args.protect_terms)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["workflowStatus"] == "COMPLETE" else 1
    except Exception as exc:
        print(f"流程未完成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
