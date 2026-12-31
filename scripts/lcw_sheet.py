"""Offline chapter review. The downloaded decision list contains no manuscript text."""
from __future__ import annotations

from html import escape
from itertools import groupby


def review_html(rows, review, index):
    suggestions = sum(r["action"] == "suggest" for r in rows)
    pending = [r for r in rows if r["questions"]]
    page = [_HEAD, f'<main data-review="{review}"><header><small>橘子中文写作自检　/　作者审阅</small>'
            '<h1>按章核对修改意见</h1>'
            f'<b>{len(rows)} 段已检查　·　{suggestions} 段拟改　·　{len(pending)} 段待核实</b>'
            '<p>请核对论断和原始材料。未提议修改的段落保留原文。选择只用于生成计划，另存新稿前还需预检和确认。</p>'
            '<a href="写作自检报告.html">改前逐段报告</a>　<a href="写作自检报告.pdf">打印版 PDF</a>']
    if index.get("notesOnly"):
        page.append("<p>独立审阅所提供的意见。未混入本地替换，仍列出待核材料。</p>")
    if "comments" in index:
        skipped = "、".join(map(str, index["comments"]["skipped"])) or "无"
        page.append(f'　<a href="审阅批注.docx">Word 批注副本</a><p>特殊结构未加批注的段号　{skipped}</p>')
    page.append("</header>")
    if pending:
        page.append("<aside><b>需要作者核实的材料与问题</b>")
        for row in pending:
            pid = row["paragraphId"]
            page.append(f'<p><a href="#p{pid}">第 {pid} 段</a>　{escape(" ".join(row["questions"]))}</p>')
        page.append("</aside>")
    for section, group in groupby(rows, key=lambda r: r["section"]):
        batch = list(group)
        page.append(f'<section><h2>{escape(section)}</h2>')
        if any(r["action"] == "suggest" for r in batch):
            page.append('<button data-pick="yes">接受本节未决项</button> <button data-pick="no">拒绝本节未决项</button>')
        for row in batch:
            pid, action = row["paragraphId"], row["action"]
            label = {"ask": "待核实，保留原文", "suggest": "拟修改", "retain": "保持原文"}[action]
            title = f'第 {pid} 段　·　{label}'
            if action == "retain":
                page.append(f'<details id="p{pid}"><summary>{title}</summary>')
            else:
                page.append(f'<article id="p{pid}"><b>{title}　/　{escape(row["origin"])}</b>')
            page.append(f'<p><small>原文</small>{escape(row["sourceText"])}</p>')
            if action == "suggest":
                page.append(f'<p class="new"><small>拟改</small>{escape(row["replacementText"])}</p>')
            for hint in row.get("previewOnly", []):
                page.append(f'<blockquote><small>第 {int(hint["sentence"])} 句 · 局部预览，不可接受</small>'
                            + escape(hint["source"]) + '<br>可改为：' + escape(hint["suggestion"])
                            + '<br>' + escape(hint["reason"]) + '</blockquote>')
            if row["reason"]:
                page.append(f'<p><small>理由</small>{escape(row["reason"])}</p>')
            values = [v for group in row.get("protected", {}).values() for v in group]
            if values:
                page.append(f'<p><small>核对数字、单位、术语与引用</small>{escape("、".join(values))}</p>')
            for rec in row["evidence"]:
                page.append('<blockquote>作者提供，待核对　' + escape(rec["source"] + " · " + rec["locator"])
                            + '<br>对应论断　' + escape(rec["claim"]) + '<br>摘录　' + escape(rec["excerpt"]) + '</blockquote>')
            for msg in row["checks"] + row["questions"]:
                page.append(f'<p class="check">{escape(msg)}</p>')
            if action == "suggest":
                page.append(f'<label>第 {pid} 段　<select data-id="{pid}"><option value="">待决定</option>'
                            '<option value="yes">接受</option><option value="no">拒绝</option></select></label>')
            page.append('</details>' if action == 'retain' else '</article>')
        page.append('</section>')
    if suggestions:
        page.append('<footer><span aria-live="polite"></span> <button id="save" disabled>导出审阅决定</button></footer>')
    else:
        page.append('<p>暂无可应用的修改。请通读全文，核对以上记录。</p>')
    page.append('</main>' + _SCRIPT)
    return ''.join(page)


_HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>章节审阅 · 橘子中文写作自检</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f1f5fb;color:#152e4b;font:16px/1.8 'Microsoft YaHei',sans-serif}
main{width:min(94%,920px);margin:24px auto;overflow-wrap:anywhere}header,section,aside{padding:clamp(14px,3vw,32px);margin-bottom:18px;border:1px solid #dce5ef;background:white;border-radius:12px}
header{border-top:5px solid #175dab}h1,h2{font-size:clamp(20px,4vw,28px);margin:4px 0 12px}h2{font-size:21px}
small{display:block;color:#4b6584;font-size:14px}a,b{color:#135292}article,details{border-top:1px solid #dce5ef;padding:14px 0;margin-top:12px;scroll-margin:12px}
p{margin:10px 0;white-space:pre-wrap}.new,blockquote{margin:10px 0;background:#edf6ff;padding:14px;border-left:3px solid #3682ce}
aside{border-left:4px solid #a36a17}.check{font-size:15px;color:#475e76}button,select{font:inherit;font-size:15px;cursor:pointer;padding:6px 14px;color:#154f93;border:1px solid #adc7e1;border-radius:6px;background:white}
summary{cursor:pointer;color:#546984}footer{position:sticky;bottom:0;background:#12375e;color:white;text-align:right;padding:12px 18px;border-radius:10px}footer button{margin-left:12px}button:disabled{cursor:auto;opacity:.6}
@media print{footer,button{display:none}body{background:white}}
</style>"""

_SCRIPT = """<script>
const menus = [...document.querySelectorAll('select')], save = document.getElementById('save');
function update() {
    const n = menus.filter(m => !m.value).length;
    document.querySelector('footer span').textContent = n ? '还有 ' + n + ' 项待决定' : '已逐项选择，可导出决定文件';
    save.disabled = !!n;
}
if (save) {
    document.addEventListener('change', update);
    for (const b of document.querySelectorAll('button[data-pick]')) {
        b.onclick = () => {
            for (const m of b.closest('section').querySelectorAll('select')) if (!m.value) m.value = b.dataset.pick;
            update();
        };
    }
    save.onclick = () => {
        if (menus.some(m => !m.value)) return;
        const chosen = v => menus.filter(m => m.value === v).map(m => Number(m.dataset.id));
        const data = {reviewSha256: document.querySelector('main').dataset.review, accepted: chosen('yes'), rejected: chosen('no')};
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], {type: 'application/json'}));
        a.download = '审阅决定.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    update();
}
</script></html>"""
