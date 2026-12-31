"""Offline HTML renderers shared by the scanner and the comparison workflow."""
from __future__ import annotations

import difflib
import html
from pathlib import Path
from typing import Any

from lcw_scoring import CONFIG
from lcw_strategy import LABELS

REPORT_FRAGMENT_MIN_CHARS = CONFIG["min_fragment"]
DETECTION_SCOPE = "本公开版仅用本地规则检查写作特征；中文学术文本为主，英文和短文本证据有限。风格分不等于 AI 生成概率。"
REPORT_NOTICE = ("风格提示不是来源判断：低分不证明人工写作，高分不证明 AI 写作，不担保检测或学业结果。"
                 "请阅读全文、核实事实、自主判断与修改；本次检测不改原稿，不自动代写。")
REPORT_PRIVACY = ("默认检测不上传、不向维护者发数据、无遥测。报告含原文，请妥善保存；"
                  "第三方 Agent、浏览器、同步盘的行为不受本工具控制。")


def section_name(c: dict) -> str:
    return c.get("sectionTitle") or {"abstract":"摘要", "conclusion":"结论"}.get(c["sectionType"], "正文")


def report_reason(result: Any) -> str:
    reason = result.reason.strip()
    signals = [signal.strip() for signal in result.signals if signal.strip()]
    if not signals:
        return reason
    return f"{reason} 信号：{'、'.join(signals)}" if reason else f"信号：{'、'.join(signals)}"


def percent(value: float) -> str:
    return f"{round(max(0.0, min(1.0, value)) * 1000) / 10:.1f}%"


def local_html(scan: dict, rows: list[dict], summary: dict) -> str:
    esc = html.escape
    title = esc(scan["documentTitle"])
    info = summary["languageInfo"]
    evidence_scope_info = summary["evidenceScope"]
    scope_reasons = "；".join(evidence_scope_info["reasons"])
    labels = {"low": "低", "medium": "中", "high": "高"}
    bars, cards = [], []
    for row in rows:
        c, r = row["chunk"], row["result"]
        color = r.sensitivity
        anchor = c["chunkId"]
        loc = f'{esc(section_name(c))} · 第 {c["paragraphId"]} 段 · 字符 {c["start"]+1}–{c["end"]}'
        bars.append(f'<a class="{color}" href="#{anchor}" title="{loc}" style="flex:{c["charCount"]}"></a>')
        plan = row["strategy"]
        primary = plan["primary"]
        evidence = "、".join(primary["evidence"]) or "无明确线索"
        secondary = plan["secondary"]
        extra = ("<small>辅助策略：" + esc(secondary["label"] + "：" + secondary["action"] +
                 " 核对：" + secondary["verify"]) + "</small>") if secondary else ""
        counts = plan["protectedCounts"]
        protected = "、".join(f"{label} {counts[key]} 项" for key,label in
                    (("numbers","数字"),("quantities","数值单位"),("citations","引用"),("models","术语型号")))
        cards.append(f"""<article id="{anchor}" class="{color}">
<header><b>{labels[color]}提示 · {100*r.styleScore:.1f} 分</b> {loc}</header>
<p>{esc(row["text"])}</p><small>{esc(report_reason(r))}</small>
<details class="strategy" {"open" if plan["decision"] == "targeted_review" else ""}><summary>润色建议 · {esc(primary["label"])}</summary>
<small>依据：{esc(evidence)}</small><small>{esc(primary["action"])}</small>
<small>修改后核查：{esc(primary["verify"])}</small>{extra}
<small>识别到的保护项（按出现次数）：{esc(protected)}。{esc(plan["guard"])}</small></details></article>""")
    sections = "".join(f'<div>{esc(name)} · {sec["styleScore"]*100:.1f} 分 · {sec["chars"]} 字符</div>'
                       for name, sec in summary["sections"].items())
    counts = summary["riskChars"]
    strategy_overview = " · ".join(f"{LABELS[k]} {v} 段" for k,v in summary["strategyCounts"].items() if v)
    coverage = summary["coverage"]
    excluded_rows = "".join(f'<tr><td>{e["paragraphId"]}</td><td>{e["excludedChars"]}</td><td>{esc(e["reason"])}</td></tr>'
                            for e in coverage["excludedSections"])
    coverage_details = (
        f'<div><b>检测范围：{coverage["analyzedChars"]:,} / {coverage["extractedChars"]:,} 字符（{percent(coverage["coverageRatio"])}）</b></div>'
        f'<small>未纳入 {coverage["excludedChars"]:,} 字符，其中表格 {coverage["excludedTableChars"]:,}。未检测不等于低提示。{esc(coverage["scope"])}</small>'
        + ('<details><summary>查看未纳入的段落编号及字符数</summary><table><thead><tr><th>段号</th><th>未纳入字符</th><th>原因</th></tr></thead><tbody>'
           + excluded_rows + '</tbody></table></details>' if excluded_rows else '')
    )
    notes = {"insufficient_text":"可分析文字不足，仅供逐段检查。", "short":"短文本，结果容易波动。", "normal":""}
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · 橘子中文写作自检</title><style>
*{{box-sizing:border-box}} body{{margin:0;background:#f3f5f6;color:#172d33;font:16px/1.7 'Microsoft YaHei',sans-serif}}
main{{width:min(94%,940px);margin:36px auto 80px}} h1{{font-size:clamp(22px,4vw,34px);line-height:1.4;margin:8px 0 12px;overflow-wrap:anywhere}}
small,aside{{display:block;color:#51676e;font-size:14px}} .panel,article{{background:white;border:1px solid #dbe2e4;border-radius:10px;padding:20px;margin:12px 0}}
nav{{overflow-x:auto}}.metrics{{display:flex;justify-content:space-between;flex-wrap:wrap;gap:14px;margin-bottom:16px}}
strong{{font-size:27px;display:block;font-variant-numeric:tabular-nums}}
nav{{display:flex;gap:2px;height:16px;margin:14px 0}}nav a{{background:var(--line);min-width:1px}}
nav a:hover,article:target{{outline:2px solid #156795}}article{{border-left:5px solid var(--line);scroll-margin-top:12px}}
.low{{--line:#208161;--tint:#eef9f3}}.medium{{--line:#a0650b;--tint:#fff7e5}}.high{{--line:#bd3737;--tint:#fff1ef}}
b{{color:var(--line);padding-right:12px}}p{{background:var(--tint);padding:12px;overflow-wrap:anywhere;white-space:pre-wrap;margin:12px 0}}
button{{border:1px solid #b5c4c7;background:#fff;color:#284b55;border-radius:5px;padding:7px 12px;margin:6px 3px;cursor:pointer}}
button[aria-pressed=true]{{color:#fff;background:#204f5c}}header{{font-size:14px}}summary{{cursor:pointer}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border:1px solid #dbe2e4;padding:6px;text-align:left}}.strategy{{background:#f5f8fc;border:1px solid #dce4ef;border-radius:6px;padding:10px;margin-top:10px}}.strategy summary{{font-weight:bold;color:#284b55}}
@media print{{main{{width:100%;margin:0}}article,article[hidden]{{display:block;break-inside:avoid}}button{{display:none}}body{{background:white}}}}
</style><main><aside>橘子中文写作自检　·　规则提示 · 离线检测　·　{esc(scan["createdAt"][:10])}</aside>
<h1>{title}</h1><aside>{summary["totalChars"]:,} 个正文字符　·　{summary["paragraphCount"]} 个正文段落　·　{summary["fragmentCount"]} 个片段</aside>
<section class="panel"><div><b>{esc(evidence_scope_info["label"])}</b></div><small>{esc(scope_reasons)}</small><div class="metrics"><div>纳入正文风格提示分（仅参考）<strong>{summary["styleScore"]*100:.1f} / 100</strong></div>
<div>高提示字符占比<strong>{percent(counts["high"]/summary["totalChars"])}</strong></div>
<div>中提示字符占比<strong>{percent(counts["medium"]/summary["totalChars"])}</strong></div>
<div>低提示字符占比<strong>{percent(summary["remainingRatio"])}</strong></div></div>
<div><b>请自行阅读全文、核对事实并自主修改</b></div><small>{esc(REPORT_NOTICE)}</small><small>{esc(REPORT_PRIVACY)}</small><small>{notes[info["lengthStatus"]]}{DETECTION_SCOPE}</small>
{coverage_details}
<small>按非空白字符加权。中提示从 {CONFIG["medium"]*100:g} 分起，高提示从 {CONFIG["high"]*100:g} 分起。颜色仅表示本地风格特征提示，不代表文字创作来源。</small>
<small>润色策略（主策略分布，仅供人工复核）：{esc(strategy_overview)}。</small>
<nav aria-label="按原文顺序，点击定位片段">{"".join(bars)}</nav><details><summary>章节分数与统计范围</summary>
{sections}<small>段号按非空段落编号，包含标题。{"含表格" if scan.get("includeTables") else "默认不计表格"}，不计参考文献及其后内容与不足 {REPORT_FRAGMENT_MIN_CHARS} 字符的短段。</small></details></section>
<div id="choices"><button data-mode="all" aria-pressed="true">全部</button><button data-mode="high">高提示</button><button data-mode="medium">中提示</button><button data-mode="low">低提示</button> <small id="status" role="status"></small></div>
{"".join(cards)}<aside>本工具只提供本地写作特征提示；没有身份认定或结果担保，也不会自动代写、自动编辑或自动送检。</aside>
</main><script>
function show(mode) {{
 let n=0;
 for(const el of document.querySelectorAll("article")){{el.hidden=mode!=="all"&&!el.classList.contains(mode); if(!el.hidden)n++}}
 for(const b of document.querySelectorAll("button"))b.setAttribute("aria-pressed",b.dataset.mode===mode);
 document.getElementById("status").textContent="显示 "+n+" 个片段";
}}
for(const b of document.querySelectorAll("button"))b.onclick=()=>show(b.dataset.mode);
document.querySelector("nav").onclick=()=>show("all");
</script></html>"""


def table_location(row):
    if row["table"] is None:
        return f"表格提取段 {row['beforeId'] or row['afterId']}"
    return f"表 {row['table']} · 第 {row['row']} 行第 {row['column']} 列 · 段 {row['paragraph']}"


def changed_paragraphs_html(before_lines, after_lines, alignment, *, tables=False):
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
        head=table_location(row) if tables else f"正文段 {i if i else '新增'} → {j if j else '删除'}"
        blocks.append(f'<details class="change"><summary>{head}</summary><div class="pair"><div><b>改前</b><p>{"".join(a) or "（无）"}</p></div><div><b>改后</b><p>{"".join(b) or "（无）"}</p></div></div></details>')
    if tables:
        return (f'<h2>实际表格修改（{len(blocks)} 组）</h2>'
                '<p>按表格、行、列及单元格内段号近似对照。新增行列可能使后续位置偏移，请回到文稿核对。</p>'
                + "".join(blocks))
    return f'<h2>实际正文修改（{len(blocks)} 组）</h2><p>按非空正文段顺序近似对齐；展开查看删改和新增文字。表格不计入正文风格分，其文字变化另列。</p>' + ("".join(blocks) or "<p>未发现提取正文文字变化。</p>")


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


def external_html(record):
    title = "<h2>第三方检测记录</h2>"
    if not record or record["status"] == "NOT_PROVIDED":
        return title + "<p>未提供第三方报告。未自动送检，无法推断第三方结果。</p>"
    note = "<p>由作者从报告转录，工具未独立核验。以下数据与本地风格分分开记录，请核对原报告及检测范围。</p>"
    warning = ""
    if record["issues"]:
        warning = '<p class="note"><b>记录不完整</b>　' + html.escape("。".join(record["issues"])) + "</p>"
    rows = []
    for side, name in (("before", "改前"), ("after", "改后")):
        if side in record:
            row = record[side]
            cells = (name, row["platform"], row["version"], row["metric"],
                     f'{row["value"]} {row["unit"]}', row["reportRef"])
            rows.append("<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in cells) + "</tr>")
    if not rows:
        return title + note + warning
    return (title + note + warning + "<table><thead><tr><th>文稿</th><th>平台</th><th>版本</th>"
            "<th>指标</th><th>报告值</th><th>报告出处</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")


def comparison_html(folder, before, after, diff, before_lines=(), after_lines=(), *, all_before=(), all_after=()):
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
    def clause(w, side):
        slot = w.get(side + "Slot")
        return str(w.get(side + "Clause", "？")) + (f"（第 {slot} 项）" if slot else "")

    def meaning(row, warning):
        where = table_location(row) if "table" in row else f"正文 {row['beforeId']} → {row['afterId']}"
        if warning.get("kind") == "association":
            value = f"分句 {clause(warning, 'before')} → {clause(warning, 'after')}"
        else:
            value = f"{warning['before']} → {warning['after']}"
        return f"<tr><td>{esc(where)}</td><td>{esc(warning['category'])}</td><td>{esc(value)}</td></tr>"

    tables = diff.get("tableChanges", [])
    semantic_rows = "".join(meaning(row, w) for row in (*diff["alignment"], *tables)
                            for w in row.get("semanticWarnings", []))
    semantic_table = ("<h2>表达含义复核线索</h2><p>请核对词语出现次数或对应关系的变化。仅凭线索无法判定存在语义错误。</p>"
                      "<table><thead><tr><th>原文位置</th><th>线索</th><th>次数或分句（改前 → 改后）</th></tr></thead>"
                      "<tbody>" + semantic_rows + "</tbody></table>") if semantic_rows else ""
    associations = diff.get("quantityAssociationWarnings", [])
    association_rows = "".join(
        f"<tr><td>{w['beforeParagraph']} → {w['afterParagraph']}</td>"
        f"<td>{esc(clause(w, 'before'))} → {esc(clause(w, 'after'))}</td>"
        f"<td>{esc(w['beforeQuantity'])}</td><td>{esc(w['afterQuantity'])}</td></tr>"
        for w in associations)
    association_table = ("<h2>对象与数值的对应关系复核</h2>"
                         "<p>同一段的数值虽保留，但在可匹配分句中的分配发生变化。"
                         "段号包含表格；分句号为标点切分位置。仅供人工核对，不证明事实错误。</p>"
                         "<table><thead><tr><th>提取段号（改前 → 改后）</th><th>分句号（改前 → 改后）</th>"
                         "<th>改前数值</th><th>改后数值</th></tr></thead>"
                         "<tbody>" + association_rows + "</tbody></table>") if associations else ""
    changes=changed_paragraphs_html(before_lines,after_lines,diff["alignment"]) if before_lines or after_lines else ""
    if tables and (all_before or all_after):
        changes += changed_paragraphs_html(all_before, all_after, tables, tables=True)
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
{external_html(diff.get("external"))}
<h2>事实及内容复核：{esc(diff["verdict"])}</h2><ul>{problems}</ul>
<p>以下为规则识别到的文本差异；可能受格式、重复次数或语境影响，不代表事实一定错误。</p>
<table><thead><tr><th>保护内容</th><th>改后缺少</th><th>改后新增</th></tr></thead><tbody>{fact_rows}</tbody></table>
<p>可能跨段移动的保护内容：{moved}</p>{association_table}{semantic_table}
{changes}
<p>详细数据见 <a href="前后对比.json">前后对比.json</a>。报告可能含私人内容，请仅保存在本机。</p></main></html>"""
